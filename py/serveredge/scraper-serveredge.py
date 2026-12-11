from dotenv import load_dotenv
import requests
import mysql.connector
from bs4 import BeautifulSoup
from concurrent.futures import ThreadPoolExecutor, as_completed
from urllib.parse import urlparse, parse_qsl, urlencode, urlunparse
import os
import re
import time
import json

# ======================================
# LOAD ENV
# ======================================

load_dotenv()

# ======================================
# CONFIG
# ======================================

BASE_SITE_URL = "https://www.serveredge.com"
LIST_URL = BASE_SITE_URL + "/collections/all"

MAX_PAGES = 33          # total halaman (akan auto-stop kalau halaman kosong)
MAX_WORKERS = 5
BRAND_ID = 99999        # sesuaikan brand_id Serveredge di DB Anda
TABLE_NAME = "serveredge_com_au"
SAVE_JSON_BACKUP = True
JSON_BACKUP_PATH = "serveredge_products.json"

start_time = time.time()

# ======================================
# HTTP
# ======================================

HEADERS = {
    "accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/jxl,image/avif,image/webp,image/apng,*/*;q=0.8",
    "accept-language": "en,id;q=0.9",
    "cache-control": "no-cache",
    "pragma": "no-cache",
    "referer": "https://www.google.com/",
    "sec-ch-ua": '"Google Chrome";v="155", "Chromium";v="155", "Not(A:Brand";v="24"',
    "sec-ch-ua-mobile": "?0",
    "sec-ch-ua-platform": '"Windows"',
    "sec-fetch-dest": "document",
    "sec-fetch-mode": "navigate",
    "sec-fetch-site": "cross-site",
    "sec-fetch-user": "?1",
    "upgrade-insecure-requests": "1",
    "user-agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/155.0.0.0 Safari/537.36",
}

COOKIES = {
    "localization": "AU",
    "cart_currency": "AUD",
}

session = requests.Session()
session.headers.update(HEADERS)
session.cookies.update(COOKIES)


def get(url, params=None, retries=3, as_json=False):
    for attempt in range(retries):
        try:
            r = session.get(url, params=params, timeout=30)
            if r.status_code == 200:
                return r.json() if as_json else r.text
            if r.status_code == 404:
                return None
            print(f"Status {r.status_code}: {url}")
        except Exception as e:
            print(f"Retry {attempt + 1}/{retries} {url}: {e}")
        time.sleep(2)
    return None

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


def insert_batch(products):
    if not products:
        return

    db = get_db_connection()
    cursor = db.cursor()

    query = f"""
    INSERT INTO {TABLE_NAME}
    (title, source, description, images, sku, brand, brand_id, attachments, main_category)
    VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)
    ON DUPLICATE KEY UPDATE
        title = VALUES(title),
        source = VALUES(source),
        description = VALUES(description),
        images = VALUES(images),
        brand = VALUES(brand),
        brand_id = VALUES(brand_id),
        attachments = VALUES(attachments),
        main_category = VALUES(main_category)
    """

    values = [
        (
            p["title"], p["source"], p["description"], p["images"], p["sku"],
            p["brand"], p["brand_id"], p["attachments"], p["main_category"]
        )
        for p in products
    ]

    cursor.executemany(query, values)
    db.commit()
    cursor.close()
    db.close()

    print(f"✅ Inserted/updated {len(products)} records")

# ======================================
# HELPERS
# ======================================

def clean_image_url(url):
    """//www.serveredge.com/cdn/...jpg?v=123&width=400 -> https://...jpg?v=123 (ukuran asli)"""
    if not url:
        return ""
    if url.startswith("//"):
        url = "https:" + url
    elif url.startswith("/"):
        url = BASE_SITE_URL + url

    p = urlparse(url)
    q = [(k, v) for k, v in parse_qsl(p.query) if k.lower() not in ("width", "height", "crop")]
    return urlunparse((p.scheme, p.netloc, p.path, p.params, urlencode(q), p.fragment))


def html_to_text(html):
    if not html:
        return ""
    return BeautifulSoup(html, "html.parser").get_text(" ", strip=True)

# ======================================
# LISTING PAGE
# ======================================

def parse_listing(html):
    """Ambil handle, title, sku, gambar dari halaman collection."""
    soup = BeautifulSoup(html, "html.parser")
    items = []

    for el in soup.select("div.product-item"):
        link = el.select_one("a.product-item__title")
        if not link or not link.get("href"):
            continue

        href = link["href"].split("?")[0]
        handle = href.rstrip("/").split("/")[-1]

        sku_el = el.select_one("span.variant-sku")
        desc_el = el.select_one(".serveredge-featured-des a")

        imgs = []
        for img in el.select("img.product-item__primary-image, img.product-item__secondary-image"):
            u = clean_image_url(img.get("src"))
            if u and u not in imgs:
                imgs.append(u)

        sold_out = bool(el.select_one("button.button--disabled"))

        items.append({
            "handle": handle,
            "title": link.get_text(strip=True),
            "sku": sku_el.get_text(strip=True) if sku_el else "",
            "description": desc_el.get_text(" ", strip=True) if desc_el else "",
            "images": imgs,
            "sold_out": sold_out,
        })

    return items


def scrape_all_listing():
    all_items = {}

    for page in range(1, MAX_PAGES + 1):
        html = get(LIST_URL, params={"page": page})

        if not html:
            print(f"⚠️ Page {page} gagal diambil, berhenti.")
            break

        items = parse_listing(html)
        print(f"📄 Page {page}: {len(items)} products")

        if not items:
            break

        for it in items:
            all_items[it["handle"]] = it

        time.sleep(1)

    return list(all_items.values())

# ======================================
# PRODUCT DETAIL (Shopify /products/<handle>.js)
# ======================================

def fetch_detail(item):
    handle = item["handle"]
    data = get(f"{BASE_SITE_URL}/products/{handle}.js", as_json=True)

    product_url = f"{BASE_SITE_URL}/products/{handle}"

    if not data:
        # fallback ke data listing
        return build_record(item, None, product_url)

    return build_record(item, data, product_url)


def build_record(item, data, product_url):
    if data:
        title = data.get("title", item["title"]).strip()
        brand = (data.get("vendor") or "Serveredge").strip()
        product_type = (data.get("type") or "").strip()
        tags = data.get("tags") or []
        desc_html = data.get("description") or ""
        desc_text = html_to_text(desc_html) or item["description"]

        images = [clean_image_url(i) for i in (data.get("images") or [])]
        images = [i for i in images if i]

        variants = data.get("variants") or []
        variant = variants[0] if variants else {}
        sku = (variant.get("sku") or item["sku"] or "").strip()
        barcode = variant.get("barcode") or ""
        available = variant.get("available", not item["sold_out"])
    else:
        title = item["title"]
        brand = "Serveredge"
        product_type = ""
        tags = []
        desc_html = ""
        desc_text = item["description"]
        images = item["images"]
        sku = item["sku"]
        barcode = ""
        available = not item["sold_out"]

    # gabungkan gambar dari listing yang belum ada
    for u in item["images"]:
        if u not in images:
            images.append(u)

    if isinstance(tags, str):
        tags = [t.strip() for t in tags.split(",") if t.strip()]

    main_category = product_type or (tags[0] if tags else "-")

    description = {
        "description": desc_text,
        "description_html": desc_html,
        "main-category": main_category,
        "tags": tags,
        "sku": sku,
        "barcode": barcode,
        "available": available,
    }

    return {
        "title": title,
        "source": product_url,
        "description": json.dumps(description, ensure_ascii=False),
        "images": ", ".join(images),
        "sku": sku,
        "brand": brand,
        "brand_id": BRAND_ID,
        "attachments": "",
        "main_category": main_category,
    }

# ======================================
# MAIN
# ======================================

if __name__ == "__main__":

    listing = scrape_all_listing()
    print(f"\nTotal products di listing: {len(listing)}")

    results = []

    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:
        futures = {executor.submit(fetch_detail, it): it for it in listing}

        for i, future in enumerate(as_completed(futures), 1):
            try:
                rec = future.result()
                if rec and rec["sku"]:
                    results.append(rec)
                else:
                    print(f"⚠️ Skip (no SKU): {futures[future]['handle']}")
            except Exception as e:
                print(f"❌ Error {futures[future]['handle']}: {e}")

            if i % 50 == 0:
                print(f"🚀 Detail progress: {i}/{len(listing)}")

    if SAVE_JSON_BACKUP:
        with open(JSON_BACKUP_PATH, "w", encoding="utf-8") as f:
            json.dump(results, f, ensure_ascii=False, indent=2)
        print(f"💾 Backup JSON: {JSON_BACKUP_PATH}")

    # insert per batch 50
    BATCH_SIZE = 50
    for i in range(0, len(results), BATCH_SIZE):
        insert_batch(results[i:i + BATCH_SIZE])

    execution_time = time.time() - start_time

    print("\n===================")
    print("🎉 ALL DONE")
    print(f"Total saved: {len(results)}")
    print(f"Time: {execution_time:.2f}s")
    print("===================")