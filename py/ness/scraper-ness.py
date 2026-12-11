from dotenv import load_dotenv
import requests
import mysql.connector
from concurrent.futures import ThreadPoolExecutor, as_completed
import os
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

TABLE_NAME = "ness_new"

SEARCH_URL = "https://ness.com.au/instantSearchFor"

# Cookie opsional: isi NESS_COOKIE di .env kalau mau pakai cookie dari curl.
# (endpoint ini biasanya tetap jalan tanpa cookie)
PAGE_HEADERS = {
    "accept": "*/*",
    "accept-language": "en,id;q=0.9",
    "cache-control": "no-cache",
    "pragma": "no-cache",
    "referer": "https://ness.com.au/",
    "user-agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/155.0.0.0 Safari/537.36"
    ),
    "x-requested-with": "XMLHttpRequest",
}

if os.getenv("NESS_COOKIE"):
    PAGE_HEADERS["cookie"] = os.getenv("NESS_COOKIE")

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
# UPDATE images (bukan insert row baru)
# ======================================

def update_batch(products):

    if not products:
        return

    db = get_db_connection()
    cursor = db.cursor()

    query = f"""
        UPDATE {TABLE_NAME}
        SET images = %s
        WHERE LOWER(sku) = %s
        and images is null
    """

    values = [
        (
            item["images"],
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
# SAFE GET (retry) -> return JSON
# ======================================

def safe_get_json(sku, retries=3):

    for attempt in range(retries):

        try:

            response = requests.get(
                SEARCH_URL,
                params={"q": sku},
                headers=PAGE_HEADERS,
                timeout=30
            )

            if response.status_code == 200:
                return response.json()

            if response.status_code == 404:
                return None

            print(f"Status Code: {response.status_code} - {sku}")

        except Exception as e:
            print(f"Retry {attempt+1}/{retries}: {e}")

        time.sleep(2)

    return None

# ======================================
# SCRAPE (search ness.com.au, cocokin Sku persis)
# ======================================

def scrape_product(sku_lower):

    data = safe_get_json(sku_lower)

    if not data:
        print(f"❌ No Response: {sku_lower}")
        return None

    products = data.get("Products") or []

    # Search "106-349" bisa balikin "106-349-CNV" juga,
    # jadi harus Sku-nya sama persis
    matched = None

    for product in products:

        product_sku = (product.get("Sku") or "").strip().lower()

        if product_sku == sku_lower:
            matched = product
            break

    if not matched:
        print(f"❌ SKU Not Matched: {sku_lower}")
        return None

    pictures = matched.get("PictureModels") or []

    if not pictures:
        print(f"❌ No Picture: {sku_lower}")
        return None

    img_src = pictures[0].get("FullSizeImageUrl")

    if not img_src:
        print(f"❌ FullSizeImageUrl Empty: {sku_lower}")
        return None

    print(f"✅ Found: {sku_lower}")

    return {
        "sku": sku_lower,
        "images": img_src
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