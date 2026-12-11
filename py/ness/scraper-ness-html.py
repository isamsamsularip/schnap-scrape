from dotenv import load_dotenv
import requests
import mysql.connector
from concurrent.futures import ThreadPoolExecutor, as_completed
import os
import re
import json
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
MAX_WORKERS = 5

TABLE_NAME = "ness_new"          # ganti sesuai nama tabel kamu
IMAGE_COLUMN = "images"       # kolom untuk URL gambar
SOURCE_COLUMN = "source"      # kolom untuk URL sumber (offers.url)

PRODUCT_URL = "https://valet.com.au/products/product/{sku}"

# Header dari curl. Cookie opsional: isi VALET_COOKIE di .env
# contoh: VALET_COOKIE=wgSession=75Fbi6vT5vD9im
PAGE_HEADERS = {
    "accept": (
        "text/html,application/xhtml+xml,application/xml;q=0.9,image/jxl,"
        "image/avif,image/webp,image/apng,*/*;q=0.8,"
        "application/signed-exchange;v=b3;q=0.7"
    ),
    "accept-language": "en,id;q=0.9",
    "cache-control": "no-cache",
    "pragma": "no-cache",
    "referer": "https://valet.com.au/products",
    "sec-fetch-dest": "document",
    "sec-fetch-mode": "navigate",
    "sec-fetch-site": "same-origin",
    "sec-fetch-user": "?1",
    "upgrade-insecure-requests": "1",
    "user-agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/155.0.0.0 Safari/537.36"
    ),
    "sec-ch-ua": '"Google Chrome";v="155", "Chromium";v="155", "Not(A:Brand";v="24"',
    "sec-ch-ua-mobile": "?0",
    "sec-ch-ua-platform": '"Windows"',
}

if os.getenv("VALET_COOKIE"):
    PAGE_HEADERS["cookie"] = os.getenv("VALET_COOKIE")

LD_JSON_RE = re.compile(
    r'<script[^>]*type=["\']application/ld\+json["\'][^>]*>(.*?)</script>',
    re.DOTALL | re.IGNORECASE,
)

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
# SKU YANG UDAH ADA DI TABEL (cuma ini yang boleh di-update)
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
# UPDATE images + source (bukan insert row baru)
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

    values = [
        (
            item["images"],
            item["source"],
            item["sku"]
        )
        for item in products
    ]

    cursor.executemany(query, values)

    db.commit()

    cursor.close()
    db.close()

    print(f"✅ Updated {len(products)} records")

# ======================================
# SAFE GET (retry) -> return HTML
# Hanya status 200 yang dianggap berhasil
# ======================================

def safe_get_html(sku, retries=3):

    url = PRODUCT_URL.format(sku=sku)

    for attempt in range(retries):

        try:

            response = requests.get(
                url,
                headers=PAGE_HEADERS,
                timeout=30
            )

            if response.status_code == 200:
                return response.text

            if response.status_code == 404:
                return None

            print(f"Status Code: {response.status_code} - {sku}")

        except Exception as e:
            print(f"Retry {attempt+1}/{retries}: {e}")

        time.sleep(2)

    return None

# ======================================
# PARSE ld+json (type Product)
# ======================================

def parse_product_ld_json(html):

    for block in LD_JSON_RE.findall(html):

        try:
            data = json.loads(block.strip())
        except Exception:
            continue

        items = data if isinstance(data, list) else [data]

        for item in items:
            if isinstance(item, dict) and item.get("@type") == "Product":
                return item

    return None

# ======================================
# SCRAPE (halaman produk valet.com.au)
# ======================================

def scrape_product(sku_lower):

    html = safe_get_html(sku_lower)

    if not html:
        print(f"❌ No Response: {sku_lower}")
        return None

    product = parse_product_ld_json(html)

    if not product:
        print(f"❌ ld+json Product Not Found: {sku_lower}")
        return None

    # pastikan SKU di halaman sama persis
    product_sku = str(product.get("sku") or "").strip().lower()

    if product_sku != sku_lower:
        print(f"❌ SKU Not Matched: {sku_lower} (page: {product_sku})")
        return None

    img_src = product.get("image")

    # image kadang berupa list
    if isinstance(img_src, list):
        img_src = img_src[0] if img_src else None

    if not img_src:
        print(f"❌ Image Empty: {sku_lower}")
        return None

    offers = product.get("offers") or {}

    if isinstance(offers, list):
        offers = offers[0] if offers else {}

    # source = offers.url, fallback ke URL halaman yang di-request
    source = offers.get("url") or PRODUCT_URL.format(sku=sku_lower)

    print(f"✅ Found: {sku_lower}")

    return {
        "sku": sku_lower,
        "images": img_src,
        "source": source
    }

# ======================================
# PROCESS SKU
# ======================================

def process_sku(sku_raw):

    sku_lower = sku_raw.strip().lower()

    return scrape_product(sku_lower)

# ======================================
# MAIN
# ======================================

if __name__ == "__main__":

    csv_path = "../assets/pre-processed.csv"

    rows = get_links_from_csv(csv_path)

    filtered_rows = [
        r for r in rows
        if len(r) >= 2
    ]

    print(f"Total rows: {len(filtered_rows)}")

    total_rows = len(filtered_rows)

    for i in range(0, total_rows, BATCH_SIZE):

        batch_rows = filtered_rows[i:i+BATCH_SIZE]

        sku_list = [
            row[1].strip().lower()
            for row in batch_rows
        ]

        print(f"\n🚀 Processing Batch {i//BATCH_SIZE+1}")

        matching_skus = get_matching_skus(sku_list)

        rows_to_process = [
            row
            for row in batch_rows
            if row[1].strip().lower() in matching_skus
        ]

        print(f"Skip (sku tidak ada di tabel): {len(sku_list) - len(rows_to_process)}")
        print(f"Will search: {len(rows_to_process)}")

        batch_results = []

        with ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:

            futures = {
                executor.submit(process_sku, row[1].strip()): row
                for row in rows_to_process
            }

            for future in as_completed(futures):

                result = future.result()

                if result:
                    batch_results.append(result)

        update_batch(batch_results)

        time.sleep(2)

    execution_time = time.time() - start_time

    print("\n===================")
    print("🎉 ALL DONE")
    print(f"Time: {execution_time:.2f}s")
    print("===================")