from dotenv import load_dotenv
from bs4 import BeautifulSoup
import mysql.connector
import requests
import random
import time
import csv
import re
import os

# Opsional: lebih tahan Cloudflare (pip install curl_cffi)
try:
    from curl_cffi import requests as cffi_requests
    USE_CFFI = True
except ImportError:
    USE_CFFI = False

load_dotenv()

# ======================================
# CONFIG
# ======================================

BASE_URL = "https://www.glolighting.co.za"
SUGGEST_URL = f"{BASE_URL}/searchautocomplete/ajax/suggest/"

DB_TABLE = "major_tech_com"
DB_IMAGE_COLUMN = "images"
DB_LINK_COLUMN = "source"      # <-- SESUAIKAN nama kolom link produk
UPDATE_LINK = True

CSV_PATH = "../assets/pre-processed.csv"

DELAY_MIN = 2.0              # jeda acak antar request (detik)
DELAY_MAX = 4.0
MAX_CANDIDATES = 2           # maksimal halaman produk yang dibuka per SKU

PROXY_URL = os.getenv("PROXY_URL", "")   # opsional, contoh: http://user:pass@host:port

COOKIES = {}
if os.getenv("CF_CLEARANCE"):
    COOKIES["cf_clearance"] = os.getenv("CF_CLEARANCE")

HEADERS = {
    "accept": "application/json, text/javascript, */*; q=0.01",
    "accept-language": "en,id;q=0.9",
    "cache-control": "no-cache",
    "pragma": "no-cache",
    "referer": f"{BASE_URL}/",
    "user-agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/153.0.0.0 Safari/537.36",
    "x-requested-with": "XMLHttpRequest",
}

start_time = time.time()

# ======================================
# HTTP
# ======================================

class BlockedError(Exception):
    pass


def sleep_random():
    time.sleep(random.uniform(DELAY_MIN, DELAY_MAX))


def http_get(url, params=None, headers=None, timeout=30):
    headers = headers or HEADERS
    proxies = {"http": PROXY_URL, "https": PROXY_URL} if PROXY_URL else None

    if USE_CFFI:
        resp = cffi_requests.get(
            url, params=params, headers=headers, cookies=COOKIES,
            timeout=timeout, impersonate="chrome", proxies=proxies,
        )
    else:
        resp = requests.get(
            url, params=params, headers=headers, cookies=COOKIES,
            timeout=timeout, proxies=proxies,
        )

    body_start = (resp.text or "")[:2000].lower()
    if resp.status_code in (403, 429) or "access denied" in body_start:
        raise BlockedError(f"Diblokir (status {resp.status_code})")

    return resp

# ======================================
# DB
# ======================================

def get_db_connection():
    return mysql.connector.connect(
        host=os.getenv("DB_HOST"),
        user=os.getenv("DB_USER"),
        password=os.getenv("DB_PASSWORD"),
        database=os.getenv("DB_DATABASE"),
        connection_timeout=6000
    )


def get_skus_need_images(db):
    """Ambil SKU yang kolom images-nya masih kosong."""
    cursor = db.cursor()
    cursor.execute(
        f"SELECT sku FROM {DB_TABLE} "
        f"WHERE {DB_IMAGE_COLUMN} IS NULL OR {DB_IMAGE_COLUMN} = ''"
    )
    result = {row[0] for row in cursor.fetchall() if row[0]}
    cursor.close()
    return result


def update_one(db, csv_sku, images, link):
    db.ping(reconnect=True, attempts=3, delay=2)
    cursor = db.cursor()

    if UPDATE_LINK:
        cursor.execute(
            f"""
            UPDATE {DB_TABLE}
            SET {DB_IMAGE_COLUMN} = %s, {DB_LINK_COLUMN} = %s
            WHERE sku = %s
              AND ({DB_IMAGE_COLUMN} IS NULL OR {DB_IMAGE_COLUMN} = '')
            """,
            (images, link, csv_sku),
        )
    else:
        cursor.execute(
            f"""
            UPDATE {DB_TABLE}
            SET {DB_IMAGE_COLUMN} = %s
            WHERE sku = %s
              AND ({DB_IMAGE_COLUMN} IS NULL OR {DB_IMAGE_COLUMN} = '')
            """,
            (images, csv_sku),
        )

    db.commit()
    affected = cursor.rowcount
    cursor.close()
    return affected

# ======================================
# CSV
# ======================================

def get_links_from_csv(path):
    with open(path, encoding="utf-8") as file:
        reader = csv.reader(file)
        return list(reader)[1:]

# ======================================
# NORMALISASI
# ======================================

def normalize(text):
    if not text:
        return ""
    return re.sub(r"[^A-Z0-9]", "", text.upper())

# ======================================
# SEARCH (1 request)
# ======================================

def search_candidates(sku):
    params = {
        "q": sku,
        "store_id": 1,
        "cat": "false",
        "_": int(time.time() * 1000),
    }

    resp = http_get(SUGGEST_URL, params=params)

    if resp.status_code != 200:
        print(f"   ❌ Search status {resp.status_code}")
        return []

    try:
        data = resp.json()
    except Exception:
        print("   ❌ Response search bukan JSON")
        return []

    key = normalize(sku)
    items = []

    for index in data.get("indices", []):
        if index.get("identifier") != "magento_catalog_product":
            continue
        for item in index.get("items", []):
            url = (item.get("url") or "").strip()
            if not url:
                continue
            name = item.get("name") or ""
            slug = url.rstrip("/").split("/")[-1]
            mentions_sku = key in normalize(name) or key in normalize(slug)
            items.append({"url": url, "mentions_sku": mentions_sku})

    # Yang namanya/slug-nya memuat SKU dibuka duluan
    items.sort(key=lambda x: not x["mentions_sku"])

    urls = []
    for it in items:
        if it["url"] not in urls:
            urls.append(it["url"])

    return urls[:MAX_CANDIDATES]

# ======================================
# PARSE HALAMAN PRODUK
# ======================================

def parse_product_page(html):
    soup = BeautifulSoup(html, "html.parser")

    original_skus = []
    for th in soup.find_all("th", class_="label"):
        if th.get_text(strip=True).lower() == "original skus":
            td = th.find_next_sibling("td")
            if td:
                raw = td.get_text(separator=",", strip=True)
                original_skus = [
                    s.strip() for s in re.split(r"[,/;\n]+", raw) if s.strip()
                ]
            break

    og = soup.find("meta", property="og:image")
    image = og.get("content", "").strip() if og else ""

    return original_skus, image


def find_match(csv_sku):
    key = normalize(csv_sku)
    if not key:
        return None

    urls = search_candidates(csv_sku)
    sleep_random()

    for url in urls:
        resp = http_get(url, headers={**HEADERS, "accept": "text/html,*/*"})

        if resp.status_code != 200:
            print(f"   ❌ Status {resp.status_code} untuk {url}")
            sleep_random()
            continue

        original_skus, image = parse_product_page(resp.text)

        for osku in original_skus:
            if normalize(osku) == key:
                return {"matched_sku": osku, "url": url, "images": image}

        sleep_random()

    return None

# ======================================
# HANDLE BLOKIR: tunggu user ganti VPN, lalu ulangi SKU yang sama
# ======================================

def find_match_with_retry(csv_sku):
    while True:
        try:
            return find_match(csv_sku)
        except BlockedError as e:
            print(f"\n🚫 {e} saat memproses {csv_sku}")
            print("   Ganti IP/VPN dulu.")
            new_cf = input(
                "   (Opsional) tempel cf_clearance baru lalu Enter, "
                "atau langsung Enter untuk lanjut: "
            ).strip()
            if new_cf:
                COOKIES["cf_clearance"] = new_cf
            print("   🔁 Mencoba lagi...\n")
        except Exception as e:
            print(f"   ❌ Error {csv_sku}: {e}")
            return None

# ======================================
# MAIN
# ======================================

if __name__ == "__main__":

    rows = get_links_from_csv(CSV_PATH)
    filtered_rows = [r for r in rows if len(r) >= 2]
    print(f"Total rows CSV: {len(filtered_rows)}")
    print(f"curl_cffi aktif: {USE_CFFI}")

    db = get_db_connection()

    # Lewati SKU yang images-nya sudah terisi
    need_images = get_skus_need_images(db)
    todo = [r for r in filtered_rows if r[2].strip() in need_images]
    print(f"Perlu diproses (images kosong): {len(todo)}")

    all_matched = []
    not_found = []
    updated_total = 0

    try:
        for i, row in enumerate(todo, 1):
            csv_sku = row[2].strip()
            print(f"\n[{i}/{len(todo)}] 🔎 {csv_sku}")

            result = find_match_with_retry(csv_sku)

            if result and result["images"]:
                print(f"   ✅ Match: {csv_sku} → {result['matched_sku']}")
                print(f"      URL  : {result['url']}")
                print(f"      Image: {result['images']}")

                try:
                    affected = update_one(
                        db, csv_sku, result["images"], result["url"]
                    )
                    updated_total += affected
                    print("   💾 DB ter-update" if affected else "   ⏭️  Dilewati (tidak ada baris yang berubah)")
                except Exception as e:
                    print(f"   ❌ Gagal update DB untuk {csv_sku}: {e}")

                all_matched.append({
                    "csv_sku": csv_sku,
                    "matched_sku": result["matched_sku"],
                    "url": result["url"],
                    "images": result["images"],
                })
            else:
                print(f"   ❌ Not found: {csv_sku}")
                not_found.append(csv_sku)

    except KeyboardInterrupt:
        print("\n⛔ Dihentikan manual...")

    finally:
        try:
            db.close()
        except Exception:
            pass

        if all_matched:
            with open("matched_skus.csv", "w", newline="", encoding="utf-8") as f:
                writer = csv.writer(f)
                writer.writerow(["csv_sku", "matched_sku", "url", "images"])
                for m in all_matched:
                    writer.writerow([m["csv_sku"], m["matched_sku"], m["url"], m["images"]])
            print("📝 Hasil match disimpan ke matched_skus.csv")

        if not_found:
            with open("not_found_skus.csv", "w", newline="", encoding="utf-8") as f:
                writer = csv.writer(f)
                writer.writerow(["sku"])
                for s in not_found:
                    writer.writerow([s])
            print("📝 SKU yang tidak ketemu disimpan ke not_found_skus.csv")

        print(f"\nTotal matched   : {len(all_matched)}")
        print(f"Total not found : {len(not_found)}")
        print(f"Baris ter-update: {updated_total}")
        print(f"\n🎉 ALL DONE — {time.time() - start_time:.2f}s")