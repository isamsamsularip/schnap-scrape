from dotenv import load_dotenv
import requests
import mysql.connector
from bs4 import BeautifulSoup
from concurrent.futures import ThreadPoolExecutor, as_completed
import threading
import os
import re
import json
import base64
import time
import csv

# ======================================
# LOAD ENV
# ======================================

load_dotenv()

# ======================================
# CONFIG
# ======================================

BATCH_SIZE = 50
MAX_WORKERS = 2

TABLE_NAME = "certech_new"      # ganti sesuai nama tabel kamu
IMAGE_COLUMN = "images"
SOURCE_COLUMN = "source"

BASE_URL = "https://www.certech.com.au"
SEARCH_URL = BASE_URL + "/search"

# True = coba hapus resize (320x320) dari URL cloudfront supaya dapat gambar asli.
# Default False (pakai URL persis seperti di halaman). Tes dulu satu URL sebelum diaktifkan.
TRY_ORIGINAL_IMAGE = False

HEADERS = {
    "accept": (
        "text/html,application/xhtml+xml,application/xml;q=0.9,image/jxl,"
        "image/avif,image/webp,image/apng,*/*;q=0.8,"
        "application/signed-exchange;v=b3;q=0.7"
    ),
    "accept-language": "en,id;q=0.9",
    "cache-control": "no-cache",
    "pragma": "no-cache",
    "origin": BASE_URL,
    "referer": BASE_URL + "/",
    "sec-ch-ua": '"Google Chrome";v="155", "Chromium";v="155", "Not(A:Brand";v="24"',
    "sec-ch-ua-mobile": "?0",
    "sec-ch-ua-platform": '"Windows"',
    "sec-fetch-dest": "document",
    "sec-fetch-mode": "navigate",
    "sec-fetch-site": "same-origin",
    "sec-fetch-user": "?1",
    "upgrade-insecure-requests": "1",
    "user-agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/155.0.0.0 Safari/537.36"
    ),
}

start_time = time.time()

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

# ======================================
# CSV
# ======================================

def get_links_from_csv(path):
    with open(path, encoding="utf-8") as file:
        reader = csv.reader(file)
        return list(reader)[1:]

# ======================================
# SKU YANG ADA DI TABEL & images masih NULL
# ======================================

def get_matching_skus(sku_list):

    if not sku_list:
        return set()

    db = get_db_connection()
    cursor = db.cursor()

    placeholders = ",".join(["%s"] * len(sku_list))

    query = f"""
        SELECT sku
        FROM {TABLE_NAME}
        WHERE LOWER(sku) IN ({placeholders}) and images is null
    """

    cursor.execute(query, tuple(sku_list))
    results = cursor.fetchall()

    cursor.close()
    db.close()

    return set(r[0].strip().lower() for r in results)

# ======================================
# UPDATE images + source
# ======================================

def update_batch(products):

    if not products:
        return

    db = get_db_connection()
    cursor = db.cursor()

    query = f"""
        UPDATE {TABLE_NAME}
        SET {IMAGE_COLUMN} = %s,
            {SOURCE_COLUMN} = %s
        WHERE LOWER(sku) = %s
        and images is null
    """

    values = [(i["images"], i["source"], i["sku"]) for i in products]

    cursor.executemany(query, values)
    db.commit()

    cursor.close()
    db.close()

    print(f"✅ Updated {len(products)} records")

# ======================================
# SESSION + CSRF (satu session per thread)
# ======================================

_local = threading.local()

# Regex lama hanya cocok kalau urutan atribut persis name -> value.
# Dua pola ini menangani kedua urutan (name dulu / value dulu).
CSRF_PATTERNS = [
    re.compile(r'name=["\']_csrf_token["\'][^>]*?value=["\']([^"\']+)["\']', re.I),
    re.compile(r'value=["\']([^"\']+)["\'][^>]*?name=["\']_csrf_token["\']', re.I),
]


def extract_csrf(html):
    # 1) regex (dua urutan atribut)
    for pattern in CSRF_PATTERNS:
        m = pattern.search(html)
        if m:
            return m.group(1)

    # 2) BeautifulSoup: input hidden atau meta tag
    soup = BeautifulSoup(html, "html.parser")

    tag = soup.find("input", attrs={"name": "_csrf_token"})
    if tag and tag.get("value"):
        return tag["value"]

    for meta_name in ("csrf-token", "_csrf_token", "csrf_token"):
        meta = soup.find("meta", attrs={"name": meta_name})
        if meta and meta.get("content"):
            return meta["content"]

    return None


def new_session(max_tries=5):
    last_info = ""

    for attempt in range(max_tries):

        s = requests.Session()
        s.headers.update(HEADERS)

        try:
            r = s.get(BASE_URL + "/", timeout=30)
        except Exception as e:
            last_info = f"request error: {e}"
            time.sleep(3 * (attempt + 1))
            continue

        token = extract_csrf(r.text) if r.status_code == 200 else None

        if token:
            s.csrf = token
            return s

        # Biasanya ini rate limit / halaman blokir (Cloudflare dll), bukan HTML normal
        snippet = re.sub(r"\s+", " ", r.text[:150])
        last_info = f"status={r.status_code} len={len(r.text)} body='{snippet}'"
        print(f"⚠️  CSRF belum ketemu (percobaan {attempt+1}/{max_tries}) {last_info}")

        time.sleep(3 * (attempt + 1))   # backoff 3s, 6s, 9s, ...

    raise RuntimeError(f"CSRF token tidak ditemukan ({last_info})")


def get_session(force_new=False):
    if force_new or not hasattr(_local, "session"):
        _local.session = new_session()
    return _local.session

# ======================================
# SEARCH (POST /search) -> HTML
# ======================================

def search_html(sku, retries=3):

    need_new_session = False

    for attempt in range(retries):

        try:
            # Session dipakai ulang; hanya dibuat baru kalau sebelumnya
            # ditolak (403/419/dll) atau belum ada. Sebelumnya setiap retry
            # memukul homepage lagi -> memicu rate limit -> CSRF gagal.
            s = get_session(force_new=need_new_session)
            need_new_session = False

            response = s.post(
                SEARCH_URL,
                data={"_csrf_token": s.csrf, "keywords": sku},
                headers={"content-type": "application/x-www-form-urlencoded"},
                timeout=30,
            )

            if response.status_code == 200:
                return response.text

            print(f"Status Code: {response.status_code} - {sku}")
            need_new_session = True

        except Exception as e:
            print(f"Retry {attempt+1}/{retries} {sku}: {e}")
            need_new_session = True

        time.sleep(3 * (attempt + 1))

    return None

# ======================================
# IMAGE
# ======================================

def original_image_url(url):
    """Hapus 'edits' dari payload base64 cloudfront (best effort)."""
    try:
        token = url.rsplit("/", 1)[-1]
        payload = json.loads(base64.b64decode(token + "=" * (-len(token) % 4)))
        payload.pop("edits", None)
        payload.pop("version", None)
        new_token = base64.b64encode(
            json.dumps(payload, separators=(",", ":")).encode()
        ).decode()
        return url.rsplit("/", 1)[0] + "/" + new_token
    except Exception:
        return url

# ======================================
# PARSE HASIL SEARCH: ambil produk yang SKU-nya sama persis
# ======================================

def parse_exact_sku(html, sku_lower):

    soup = BeautifulSoup(html, "html.parser")

    for li in soup.select("ul.products li.product"):

        model = li.select_one("div.model a")

        if not model:
            continue

        if model.get_text(strip=True).lower() != sku_lower:
            continue

        href = (model.get("href") or "").strip()

        img = li.select_one("div.photo img")
        img_src = (img.get("src") or "").strip() if img else ""

        if not img_src:
            lazy = img.get("data-src") if img else ""
            img_src = (lazy or "").strip()

        if not href or not img_src:
            return None

        if TRY_ORIGINAL_IMAGE:
            img_src = original_image_url(img_src)

        return {"sku": sku_lower, "images": img_src, "source": href}

    return None

# ======================================
# SCRAPE
# ======================================

def scrape_product(sku_lower):

    html = search_html(sku_lower)

    if not html:
        print(f"❌ No Response: {sku_lower}")
        return None

    result = parse_exact_sku(html, sku_lower)

    if not result:
        print(f"❌ Not Found / SKU Not Matched: {sku_lower}")
        return None

    print(f"✅ Found: {sku_lower}")

    time.sleep(0.5)

    return result


def process_sku(sku_raw):
    return scrape_product(sku_raw.strip().lower())

# ======================================
# MAIN
# ======================================

if __name__ == "__main__":

    csv_path = "../assets/pre-processed.csv"

    rows = get_links_from_csv(csv_path)

    filtered_rows = [r for r in rows if len(r) >= 2]

    print(f"Total rows: {len(filtered_rows)}")

    total_rows = len(filtered_rows)

    for i in range(0, total_rows, BATCH_SIZE):

        batch_rows = filtered_rows[i:i + BATCH_SIZE]

        sku_list = [row[2].strip().lower() for row in batch_rows]

        print(f"\n🚀 Processing Batch {i // BATCH_SIZE + 1}")

        matching_skus = get_matching_skus(sku_list)

        rows_to_process = [
            row for row in batch_rows
            if row[2].strip().lower() in matching_skus
        ]

        print(f"Skip (sku tidak ada di tabel / sudah ada image): {len(sku_list) - len(rows_to_process)}")
        print(f"Will search: {len(rows_to_process)}")

        batch_results = []

        with ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:

            futures = {
                executor.submit(process_sku, row[2  ].strip()): row
                for row in rows_to_process
            }

            for future in as_completed(futures):

                try:
                    result = future.result()
                except Exception as e:
                    print(f"❌ Error: {e}")
                    continue

                if result:
                    batch_results.append(result)

        update_batch(batch_results)

        time.sleep(2)

    execution_time = time.time() - start_time

    print("\n===================")
    print("🎉 ALL DONE")
    print(f"Time: {execution_time:.2f}s")
    print("===================")