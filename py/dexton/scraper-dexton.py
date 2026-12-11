from dotenv import load_dotenv
import requests
import mysql.connector
from concurrent.futures import ThreadPoolExecutor, as_completed
import os
import time
import csv
import json

# ======================================
# LOAD ENV
# ======================================

load_dotenv()

# ======================================
# CONFIG
# ======================================

BATCH_SIZE = 50
MAX_WORKERS = 2
DELAY_BETWEEN = 1

start_time = time.time()

# ======================================
# DEXTON API
# ======================================

SEARCH_URL = "https://dexton.com.au/wp-admin/admin-ajax.php"

SEARCH_PARAMS = {
    "action": "porto_ajax_search_posts",
    "nonce": "f6cfff57ff",
    "post_type": "product"
}

SEARCH_HEADERS = {
    "accept": "text/plain, */*; q=0.01",
    "accept-language": "en,id;q=0.9",
    "cache-control": "no-cache",
    "pragma": "no-cache",
    "priority": "u=1, i",
    "sec-ch-ua": '"Google Chrome";v="149", "Chromium";v="149", "Not)A;Brand";v="24"',
    "sec-ch-ua-mobile": "?0",
    "sec-ch-ua-platform": '"Windows"',
    "sec-fetch-dest": "empty",
    "sec-fetch-mode": "cors",
    "sec-fetch-site": "same-origin",
    "user-agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/149.0.0.0 Safari/537.36",
    "x-requested-with": "XMLHttpRequest",
    "referer": "https://dexton.com.au/shop/",
    "cookie": "__stripe_mid=74dd1286-6fe5-4f33-86a9-089d4cb82bbd1c1aed; sbjs_migrations=1418474375998%3D1; cf_clearance=2IVmSDHCDZ3YJkN5YbmtWHerr8G2kJlIpLsgExvkSkQ-1781592622-1.2.1.1-X3NzwhaYFWAWA1_Fo9iIsYIAi2quhcFnw046_7rCuzRlmFZII63_iv10nmxKl_sH.stpktI19UWjKXIcvCH78hz2_mgA4N3nV1OOqnu_vn2XK4GR3OIskswo6Gh6HRWNmjf8jXMIv4cWAeztXJsAF2hl4qpUcLbm_.ZDpSjD0iqeTkGMNwwU6urcfVcSS84Mz2FqkSi3AiRsITY9XmmsFpwmz5AhOUKzID6fialetSmFFvSr2MWKr8h34KnNBmA7tQTyal9BDm7.9YzFTT7MyluFKgWWhkzE_rNVY34Ii8MoFY8MA.DnmIeySbt.c_uizX0TDqjg28EY1RbewjKYKw; __cf_bm=WsyJy4pIWkMjTSIBYRG73eNXctX55Rri8nINqSG8WuU-1781595377.546704-1.0.1.1-BqERWMotVsEHMnxHUB2kY7AuG50lfR9uPwZN2HOkchng7.EmS_7FyeauABCRQS16yx9fkT3ywoUQ3i27.hI5642f.3m4thJN4_wawwKDr84Ep926Yto0WpZj3n2Va_ns"
}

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
# EXISTING SKU
# ======================================

def get_existing_skus(sku_list):

    if not sku_list:
        return set()

    db = get_db_connection()
    cursor = db.cursor()

    placeholders = ",".join(["%s"] * len(sku_list))

    query = f"""
        SELECT sku
        FROM dexton_com_au
        WHERE sku IN ({placeholders})
    """

    cursor.execute(query, tuple(sku_list))
    results = cursor.fetchall()

    cursor.close()
    db.close()

    return set(r[0] for r in results)

# ======================================
# INSERT
# ======================================

def insert_one(product):

    if not product:
        print("⚠️ Product is None, skipping...")
        return

    print("\n--- 🔍 Preview Before Insert ---")
    print(f"  title       : {product['title']}")
    print(f"  sku         : {product['sku']}")
    print(f"  source      : {product['source']}")
    print(f"  brand       : {product['brand']}")
    print(f"  brand_id    : {product['brand_id']} ({type(product['brand_id']).__name__})")
    print(f"  images      : {product['images']}")
    print("--------------------------------")

    try:

        db = get_db_connection()
        cursor = db.cursor()

        query = """
        INSERT INTO dexton_com_au
        (
            title,
            source,
            images,
            sku,
            brand,
            brand_id
        )
        VALUES
        (%s,%s,%s,%s,%s,%s)

        ON DUPLICATE KEY UPDATE
            title = VALUES(title),
            source = VALUES(source),
            images = VALUES(images),
            brand = VALUES(brand),
            brand_id = VALUES(brand_id)
        """

        values = (
            product["title"],
            product["source"],
            product["images"],
            product["sku"],
            product["brand"],
            product["brand_id"]
        )

        cursor.execute(query, values)
        db.commit()

        cursor.close()
        db.close()

        print(f"✅ Inserted: {product['sku']}")

    except Exception as e:
        print(f"❌ Insert error [{product['sku']}]: {e}")

# ======================================
# SEARCH API
# ======================================

def safe_search(sku, retries=5):

    params = {**SEARCH_PARAMS, "query": sku}

    for attempt in range(retries):

        try:

            response = requests.get(
                SEARCH_URL,
                headers=SEARCH_HEADERS,
                params=params,
                timeout=30
            )

            if response.status_code == 200:
                return response.json()

            elif response.status_code == 429:
                wait = (attempt + 1) * 10
                print(f"⏳ Rate limited, waiting {wait}s...")
                time.sleep(wait)

            else:
                print(f"Status Code: {response.status_code}")
                time.sleep(2)

        except Exception as e:
            print(f"Retry {attempt+1}/{retries}: {e}")
            time.sleep(3)

    return None

# ======================================
# FIND PRODUCT
# ======================================

def search_exact_sku(sku):

    data = safe_search(sku)

    if not data:
        return None

    suggestions = data.get("suggestions", [])

    for item in suggestions:

        item_sku = item.get("sku", "").strip()

        if item_sku.upper() == sku.upper():
            return item

    return None

# ======================================
# PROCESS SKU
# ======================================

def process_sku(sku):

    time.sleep(DELAY_BETWEEN)

    result = search_exact_sku(sku)

    if not result:
        print(f"❌ Not Found: {sku}")
        return None

    print(f"✅ Found: {sku} -> {result.get('url')}")

    return {
        "title": result.get("value", ""),
        "source": result.get("url", ""),
        "images": result.get("img", ""),
        "sku": sku,
        "brand": "Dexton",
        "brand_id": 11172
    }

# ======================================
# MAIN
# ======================================

if __name__ == "__main__":

    csv_path = "../assets/pre-processed.csv"

    rows = get_links_from_csv(csv_path)

    filtered_rows = [
        r for r in rows
        if len(r) >= 2
        and r[0].strip().lower() == "new scrape"
    ]

    print(f"Total rows: {len(filtered_rows)}")

    total_rows = len(filtered_rows)

    for i in range(0, total_rows, BATCH_SIZE):

        batch_rows = filtered_rows[i:i+BATCH_SIZE]

        sku_list = [
            row[1].strip()
            for row in batch_rows
        ]

        print(f"\n🚀 Processing Batch {i//BATCH_SIZE+1}")

        existing_skus = get_existing_skus(sku_list)

        rows_to_process = [
            row for row in batch_rows
            if row[1].strip() not in existing_skus
        ]

        print(f"Skip existing: {len(existing_skus)}")
        print(f"Will search: {len(rows_to_process)}")

        with ThreadPoolExecutor(
            max_workers=MAX_WORKERS
        ) as executor:

            futures = {
                executor.submit(
                    process_sku,
                    row[1].strip()
                ): row
                for row in rows_to_process
            }

            for future in as_completed(futures):
                result = future.result()
                if result:
                    insert_one(result)

        time.sleep(2)

    execution_time = time.time() - start_time

    print("\n===================")
    print("🎉 ALL DONE")
    print(f"Time: {execution_time:.2f}s")
    print("===================")