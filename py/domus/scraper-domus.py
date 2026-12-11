from dotenv import load_dotenv
import requests
import mysql.connector
from concurrent.futures import ThreadPoolExecutor, as_completed
import os
import time
import csv
import random

# ======================================
# LOAD ENV
# ======================================
load_dotenv()

# ======================================
# ALGOLIA CONFIG
# ======================================
ALGOLIA_APP_ID = "JHTC0JAW7A"
ALGOLIA_API_KEY = "0a530a34f7c7d420df375d8d48bfd678"
INDEX_NAME = "wp_posts_product"

ALGOLIA_URL = f"https://{ALGOLIA_APP_ID}-dsn.algolia.net/1/indexes/{INDEX_NAME}/query"

ALGOLIA_HEADERS = {
    "x-algolia-application-id": ALGOLIA_APP_ID,
    "x-algolia-api-key": ALGOLIA_API_KEY,
    "content-type": "application/json"
}

# ======================================
# CONFIG
# ======================================
BATCH_SIZE = 50
MAX_WORKERS = 5
TARGET_FLAG = "New Scrape 12/2/2026"

start_time = time.time()

# ======================================
# DB CONNECTION
# ======================================
def get_db_connection():
    return mysql.connector.connect(
        host=os.getenv('DB_HOST'),
        user=os.getenv('DB_USER'),
        password=os.getenv('DB_PASSWORD'),
        database=os.getenv('DB_DATABASE'),
        connection_timeout=6000
    )

# ======================================
# CEK SKU SUDAH ADA
# ======================================
def get_existing_skus(sku_list):
    if not sku_list:
        return set()

    db = get_db_connection()
    cursor = db.cursor()

    format_strings = ','.join(['%s'] * len(sku_list))
    query = f"SELECT sku FROM domuslighting_com_au3 WHERE sku IN ({format_strings})"

    cursor.execute(query, tuple(sku_list))
    results = cursor.fetchall()

    cursor.close()
    db.close()

    return set(r[0] for r in results)

# ======================================
# INSERT BATCH
# ======================================
def insert_batch(products_batch):
    if not products_batch:
        return

    db = get_db_connection()
    cursor = db.cursor()

    query = """
        INSERT INTO domuslighting_com_au3
        (title, new_title, source, description, images, sku, osku, brand, brand_id, attachments, sub_category, main_category)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        ON DUPLICATE KEY UPDATE
            new_title = VALUES(new_title),
            source = VALUES(source),
            description = VALUES(description),
            images = VALUES(images),
            brand = VALUES(brand),
            brand_id = VALUES(brand_id),
            sub_category = VALUES(sub_category),
            main_category = VALUES(main_category)
    """

    values = [
        (
            item["title"],
            item["new_title"],
            item["source"],
            item["description"],
            item["images"],
            item["sku"],
            item["osku"],
            item["brand"],
            item["brand_id"],
            item["attachments"],
            item["sub_category"],
            item["main_category"]
        )
        for item in products_batch
    ]

    cursor.executemany(query, values)
    db.commit()

    cursor.close()
    db.close()

    print(f"✅ Inserted {len(products_batch)} records")

# ======================================
# SAFE ALGOLIA REQUEST
# ======================================
def safe_algolia_request(payload, retries=3):
    for attempt in range(retries):
        try:
            response = requests.post(
                ALGOLIA_URL,
                headers=ALGOLIA_HEADERS,
                json=payload,
                timeout=30
            )
            if response.status_code == 200:
                return response.json()
        except Exception as e:
            print(f"⚠️ Retry {attempt+1}/{retries} - {e}")

        time.sleep(random.uniform(1.5, 3.5))

    return None

# ======================================
# SEARCH SKU
# ======================================
def search_exact_sku(sku):
    payload = {
        "query": sku,
        "hitsPerPage": 10
    }

    data = safe_algolia_request(payload)
    if not data:
        return None

    hits = data.get("hits", [])

    for item in hits:
        debug_skus = item.get("debug_skus", [])
        if sku in debug_skus:
            return item

    return None

# ======================================
# PROCESS SKU
# ======================================
def process_sku(sku, title):
    result = search_exact_sku(sku)

    if not result:
        print(f"❌ Not found: {sku}")
        return None

    print(f"✅ Found: {sku}")

    return {
        "title": title,
        "new_title": result.get("post_title"),
        "source": result.get("permalink"),
        "description": result.get("content"),
        "images": result.get("images", {}).get("wc_single", {}).get("url"),
        "sku": sku,
        "osku": sku,
        "brand": "Domus Lighting",
        "brand_id": 12345,
        "attachments": "",
        "sub_category": ", ".join(result.get("taxonomies", {}).get("product_cat", [])),
        "main_category": ""
    }

# ======================================
# READ CSV
# ======================================
def get_links_from_csv(path):
    with open(path, encoding='utf-8') as file:
        reader = csv.reader(file)
        return list(reader)[1:]

# ======================================
# MAIN
# ======================================
if __name__ == "__main__":

    csv_path = "../assets/domus_sku_list.csv"
    rows = get_links_from_csv(csv_path)

    # 🔥 FILTER hanya yang ada flag "New Scrape 12/2/2026"
    filtered_rows = [
        r for r in rows
        if len(r) >= 2
        and r[-1].strip() == TARGET_FLAG
    ]

    print(f"Total flagged rows: {len(filtered_rows)}")

    total_rows = len(filtered_rows)

    for i in range(0, total_rows, BATCH_SIZE):

        batch_rows = filtered_rows[i:i+BATCH_SIZE]
        sku_list = [row[0].strip() for row in batch_rows]

        print(f"\n🚀 Processing batch {i//BATCH_SIZE + 1}")

        existing_skus = get_existing_skus(sku_list)

        rows_to_process = [
            row for row in batch_rows
            if row[0].strip() not in existing_skus
        ]

        print(f"Skip existing: {len(existing_skus)}")
        print(f"Will search: {len(rows_to_process)}")

        batch_results = []

        with ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:
            futures = {
                executor.submit(process_sku, row[0].strip(), row[1].strip()): row
                for row in rows_to_process
            }

            for future in as_completed(futures):
                result = future.result()
                if result:
                    batch_results.append(result)

        insert_batch(batch_results)

        time.sleep(2)

    execution_time = time.time() - start_time

    print("\n==============================")
    print("🎉 ALL DONE")
    print(f"Time: {execution_time:.2f}s")
    print("==============================")
