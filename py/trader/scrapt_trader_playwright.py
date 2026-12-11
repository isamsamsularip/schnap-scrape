"""
Scraper GSME (versi pelan & aman)
- 1 request dalam satu waktu (tanpa thread)
- Jeda acak antar request
- Berhenti otomatis kalau kena 403/429 (tidak retry)
- Checkpoint: SKU yang sudah selesai disimpan ke done_skus.txt, bisa dilanjutkan besok
- Mode fetch: "playwright" (context baru = setara incognito) atau "curl" (curl_cffi)

Install:
    pip install python-dotenv mysql-connector-python beautifulsoup4 curl_cffi playwright
    playwright install chrome
"""

from dotenv import load_dotenv
import os
import csv
import time
import random
import mysql.connector
from bs4 import BeautifulSoup

# ===============================
# KONFIGURASI
# ===============================
load_dotenv()

FETCH_MODE = "playwright"      # "playwright" atau "curl"
HEADLESS = False               # False = jendela Chrome terlihat (lebih kecil kemungkinan diblokir)
DELAY = (5, 10)                # jeda acak sebelum tiap request (detik)
BATCH_SIZE = 50                # insert ke DB tiap 50 produk
MAX_SKU_PER_RUN = 200          # batasi jumlah SKU per sesi (None = semua)
DONE_FILE = "done_skus.txt"
CSV_PATH = "../assets/pre-processed.csv"

# Index kolom di CSV (sesuaikan kalau salah)
COL_SKU_SEARCH = 1             # SKU yang dipakai untuk search di website
COL_SKU_DB = 2                 # SKU yang dipakai untuk cek "sudah ada di DB"
COL_TITLE = 5                  # judul

BASE_URL = "https://www.gsme.com.au"

products = []          # hasil scrape yang belum di-insert
pending_done = []      # SKU yang selesai diproses, menunggu insert sukses
seen_urls = set()
stats = {"scans": 0, "skips": 0, "na": 0, "db_skips": 0}
start_time = time.time()


class Blocked(Exception):
    """Dilempar saat server membalas 403/429."""
    pass


# ===============================
# KONEKSI DATABASE
# ===============================
def get_db_connection():
    return mysql.connector.connect(
        host=os.getenv("DB_HOST"),
        user=os.getenv("DB_USER"),
        password=os.getenv("DB_PASSWORD"),
        database=os.getenv("DB_DATABASE"),
        connection_timeout=6000,
    )


def get_existing_skus():
    """Ambil semua SKU yang sudah ada di tabel trader_com_au2."""
    print("🔍 Mengecek SKU yang sudah ada di database...")
    conn = get_db_connection()
    cursor = conn.cursor()
    try:
        cursor.execute("SELECT sku FROM trader_com_au2")
        existing = {row[0].strip() for row in cursor.fetchall() if row[0]}
        print(f"✅ Ditemukan {len(existing)} SKU di database")
        return existing
    except Exception as e:
        print(f"❌ Error saat mengambil SKU dari database: {e}")
        return set()
    finally:
        cursor.close()
        conn.close()


# ===============================
# FETCH HTML (2 MODE)
# ===============================
_pw = None
_browser = None
_page = None
_curl_session = None


def init_fetcher():
    global _pw, _browser, _page, _curl_session

    if FETCH_MODE == "playwright":
        from playwright.sync_api import sync_playwright
        _pw = sync_playwright().start()
        try:
            _browser = _pw.chromium.launch(channel="chrome", headless=HEADLESS)
        except Exception:
            print("⚠️ Chrome asli tidak ditemukan, pakai Chromium bawaan Playwright")
            _browser = _pw.chromium.launch(headless=HEADLESS)

        # new_context() = setara mode incognito (bersih, tanpa cookie/ekstensi)
        context = _browser.new_context(
            locale="en-AU",
            viewport={"width": 1280, "height": 800},
        )
        _page = context.new_page()

        resp = _page.goto(BASE_URL + "/", wait_until="domcontentloaded", timeout=60000)
        _page.wait_for_timeout(4000)
        if resp and resp.status in (403, 429):
            raise Blocked(f"Homepage dibalas {resp.status}. IP/jaringan mungkin masih diblokir.")

    else:
        from curl_cffi import requests as cffi_requests
        _curl_session = cffi_requests.Session(impersonate="chrome124")
        _curl_session.headers.update({"Accept-Language": "en-AU,en;q=0.9"})
        r = _curl_session.get(BASE_URL + "/", timeout=30)
        if r.status_code in (403, 429):
            raise Blocked(f"Homepage dibalas {r.status_code}. IP/jaringan mungkin masih diblokir.")


def close_fetcher():
    try:
        if _browser:
            _browser.close()
        if _pw:
            _pw.stop()
    except Exception:
        pass


def fetch_html(url, retries=2):
    """Return HTML string, None kalau gagal biasa, raise Blocked kalau 403/429."""
    for attempt in range(retries):
        time.sleep(random.uniform(*DELAY))
        try:
            if FETCH_MODE == "playwright":
                resp = _page.goto(url, wait_until="domcontentloaded", timeout=60000)
                _page.wait_for_timeout(random.randint(800, 2000))
                status = resp.status if resp else 0
                if status in (403, 429):
                    raise Blocked(f"{status} di {url}")
                if status == 200:
                    return _page.content()
                print(f"⚠️ Status {status} untuk {url}")
            else:
                r = _curl_session.get(url, timeout=30)
                if r.status_code in (403, 429):
                    raise Blocked(f"{r.status_code} di {url}")
                if r.status_code == 200:
                    return r.text
                print(f"⚠️ Status {r.status_code} untuk {url}")
        except Blocked:
            raise
        except Exception as e:
            print(f"⚠️ Gagal akses ({attempt + 1}/{retries}): {e}")
    return None


# ===============================
# SCRAPER PRODUK
# ===============================
def scrape_product(product_url, sku, title, image_url=None, product_name=None):
    """Return True kalau halaman berhasil diproses, False kalau gagal akses."""
    if product_url in seen_urls:
        stats["skips"] += 1
        print(f"⏭️ Skip duplikat URL ({stats['skips']}): {product_url}")
        return True
    seen_urls.add(product_url)

    print(f"🔍 Scraping: {product_url}")
    html = fetch_html(product_url)
    if not html:
        print(f"❌ Gagal akses {product_url}")
        seen_urls.discard(product_url)
        return False

    soup = BeautifulSoup(html, "html.parser")

    # Judul
    title_el = soup.select_one(".prod_info h1, h1.product-title")
    title_new = title_el.get_text(strip=True) if title_el else (product_name or title)

    # SKU
    sku_el = soup.select_one(".prod_info .sku-display, .sku, .product_meta .sku")
    osku = None
    if sku_el:
        osku = sku_el.get_text(strip=True).replace("SKU:", "").replace("SKU", "").strip()

    # Gambar
    if image_url:
        img = image_url
    else:
        img_elem = soup.select_one(".add-to-wishlist-button[data-img], .product_image")
        if img_elem and img_elem.get("data-img"):
            img = BASE_URL + img_elem["data-img"]
        else:
            img_tag = soup.select_one(".prod_info img, .product-image img")
            if img_tag and img_tag.get("src"):
                src = img_tag["src"]
                img = BASE_URL + src if src.startswith("/") else src
            else:
                img = "N/A"

    # Deskripsi & spesifikasi
    desc = ""
    specs = ""
    desc_tab = soup.select_one(
        "#tab-description, .woocommerce-Tabs-panel--description, .tab-pane#description, .product-description"
    )
    if desc_tab:
        desc = desc_tab.get_text("\n", strip=True)

    spec_tab = soup.select_one(
        "#tab-specifications, .woocommerce-Tabs-panel--additional_information, .tab-pane#specifications, .product-specifications"
    )
    if spec_tab:
        specs = spec_tab.get_text("\n", strip=True)

    full_description = desc.strip()
    if specs:
        full_description += "\n\nSpecifications:\n" + specs.strip()

    # Harga
    price_el = soup.select_one(".price_main .new_price, .price, .product-price, .woocommerce-Price-amount")
    price = price_el.get_text(strip=True) if price_el else ""

    products.append({
        "title": title,
        "new_title": title_new,
        "source": product_url,
        "description": full_description,
        "images": img,
        "sku": sku,
        "osku": osku or sku,
        "brand": "GSME",
        "brand_id": 11162,
        "price": price,
        "attachments": "",
        "sub_category": "",
        "main_category": "",
    })
    stats["scans"] += 1
    print(f"✅ Berhasil scrape: {title_new} | SKU: {osku or sku}")
    return True


# ===============================
# SCRAPER VIA PENCARIAN SKU
# ===============================
def scrape_sub_category(sku, title):
    """Return True kalau SKU selesai diproses (ketemu / tidak ketemu), False kalau gagal akses."""
    search_url = f"{BASE_URL}/search?keywords={sku}"
    html = fetch_html(search_url)
    if not html:
        print(f"⚠️ SKU {sku}: gagal akses halaman pencarian.")
        return False

    soup = BeautifulSoup(html, "html.parser")
    for product in soup.select("li.product_list_item"):
        title_el = product.select_one("p.product_title")
        if not title_el:
            continue
        if title_el.get_text(strip=True).upper() != sku.upper():
            continue

        a_tag = product.select_one('a[href^="/products/"]')
        if not a_tag:
            continue
        product_url = BASE_URL + a_tag["href"]

        image_url = None
        img_tag = product.select_one("img.product_image")
        if img_tag and img_tag.get("src"):
            image_url = img_tag["src"]
            if not image_url.startswith("http"):
                image_url = BASE_URL + (image_url if image_url.startswith("/") else "/" + image_url)

        print(f"✅ Ditemukan produk untuk SKU {sku}: {product_url}")
        return scrape_product(product_url, sku, title, image_url=image_url)

    stats["na"] += 1
    print(f"❌ Tidak ditemukan produk untuk SKU: {sku}")
    return True


# ===============================
# INSERT KE DATABASE
# ===============================
def insert_products(items):
    if not items:
        return True

    db = get_db_connection()
    cursor = db.cursor()
    query = """
        INSERT INTO trader_com_au2
        (title, new_title, source, description, images, sku, osku, brand, brand_id, attachments, sub_category, main_category)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        ON DUPLICATE KEY UPDATE
            title = VALUES(title),
            new_title = VALUES(new_title),
            source = VALUES(source),
            description = VALUES(description),
            images = VALUES(images),
            sku = VALUES(sku),
            osku = VALUES(osku),
            brand = VALUES(brand),
            brand_id = VALUES(brand_id),
            attachments = VALUES(attachments),
            sub_category = VALUES(sub_category),
            main_category = VALUES(main_category)
    """
    try:
        values = [
            (
                i["title"], i["new_title"], i["source"], i["description"], i["images"],
                i["sku"], i["osku"], i["brand"], i["brand_id"], i["attachments"],
                i.get("sub_category", ""), i.get("main_category", ""),
            )
            for i in items
        ]
        cursor.executemany(query, values)
        db.commit()
        print(f"✅ Insert {len(items)} record ke database")
        return True
    except Exception as e:
        print(f"❌ Gagal insert ke database: {e}")
        return False
    finally:
        cursor.close()
        db.close()


# ===============================
# CHECKPOINT
# ===============================
def load_done():
    if os.path.exists(DONE_FILE):
        with open(DONE_FILE, encoding="utf-8") as f:
            return {line.strip() for line in f if line.strip()}
    return set()


def flush_batch():
    """Insert produk ke DB, lalu simpan checkpoint hanya jika insert sukses."""
    global products, pending_done
    if insert_products(products):
        if pending_done:
            with open(DONE_FILE, "a", encoding="utf-8") as f:
                for s in pending_done:
                    f.write(s + "\n")
        products = []
        pending_done = []
    else:
        print("⚠️ Batch belum tersimpan, akan dicoba lagi di batch berikutnya.")


# ===============================
# BACA CSV
# ===============================
def get_links_from_csv(path):
    with open(path, encoding="utf-8") as file:
        return list(csv.reader(file))[1:]  # skip header


# ===============================
# MAIN
# ===============================
if __name__ == "__main__":
    links = get_links_from_csv(CSV_PATH)
    need_cols = max(COL_SKU_SEARCH, COL_SKU_DB, COL_TITLE) + 1
    valid_links = [
        l for l in links
        if len(l) >= need_cols and l[COL_SKU_SEARCH].strip() and l[COL_TITLE].strip()
    ]
    print(f"Total baris valid: {len(valid_links)} dari {len(links)} baris")

    existing_skus = get_existing_skus()
    done = load_done()

    links_to_scrape = []
    for l in valid_links:
        if l[COL_SKU_DB].strip() in existing_skus:
            stats["db_skips"] += 1
        elif l[COL_SKU_SEARCH].strip() in done:
            continue
        else:
            links_to_scrape.append(l)

    if MAX_SKU_PER_RUN:
        links_to_scrape = links_to_scrape[:MAX_SKU_PER_RUN]

    print("\n📊 STATISTIK:")
    print(f"  - Total SKU valid       : {len(valid_links)}")
    print(f"  - Sudah ada di database : {stats['db_skips']}")
    print(f"  - Sudah selesai (ckpt)  : {len(done)}")
    print(f"  - Akan discrape sesi ini: {len(links_to_scrape)}\n")

    if links_to_scrape:
        try:
            init_fetcher()

            for i, l in enumerate(links_to_scrape, 1):
                sku = l[COL_SKU_SEARCH].strip()
                title = l[COL_TITLE].strip()

                if scrape_sub_category(sku, title):
                    pending_done.append(sku)
                print(f"📊 Progress: {i}/{len(links_to_scrape)}")

                if len(products) >= BATCH_SIZE:
                    flush_batch()

        except Blocked as e:
            print(f"\n⛔ DIBLOKIR ({e}). Berhenti dulu. Coba lagi beberapa jam/hari kemudian.")
        except KeyboardInterrupt:
            print("\n⏹️ Dihentikan manual.")
        finally:
            flush_batch()
            close_fetcher()
    else:
        print("✅ Tidak ada SKU baru untuk discrape.")

    print("\n" + "=" * 50)
    print("SELESAI")
    print("=" * 50)
    print(f"⏱️  Waktu eksekusi        : {time.time() - start_time:.2f} detik")
    print(f"🔍 Total discan          : {stats['scans']}")
    print(f"⏭️  Skip (duplikat URL)   : {stats['skips']}")
    print(f"⏭️  Skip (sudah di DB)    : {stats['db_skips']}")
    print(f"❌ Tidak ditemukan       : {stats['na']}")
    print("=" * 50)