from dotenv import load_dotenv
import requests
import mysql.connector
from concurrent.futures import ThreadPoolExecutor, as_completed
import os
import time
import csv
import json
import re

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
# CABAC API
# ======================================

SEARCH_URL = "https://eucs25v2.ksearchnet.com/cs/v2/search"

SEARCH_HEADERS = {
    "accept": "*/*",
    "accept-language": "en,id;q=0.9",
    "cache-control": "no-cache",
    "content-type": "application/json; charset=UTF-8",
    "origin": "https://www.cabac.com.au",
    "pragma": "no-cache",
    "priority": "u=1, i",
    "referer": "https://www.cabac.com.au/",
    "sec-ch-ua": '"Google Chrome";v="149", "Chromium";v="149", "Not)A;Brand";v="24"',
    "sec-ch-ua-mobile": "?0",
    "sec-ch-ua-platform": '"Windows"',
    "sec-fetch-dest": "empty",
    "sec-fetch-mode": "cors",
    "sec-fetch-site": "cross-site",
    "user-agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/149.0.0.0 Safari/537.36"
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
        FROM `cabac_com_au2`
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
    print(f"  description : {product['description'][:100]}..." if len(product['description']) > 100 else f"  description : {product['description']}")
    print("--------------------------------")

    try:

        db = get_db_connection()
        cursor = db.cursor()

        query = """
        INSERT INTO `cabac_com_au2`
        (
            title,
            source,
            description,
            images,
            sku,
            brand,
            brand_id
        )
        VALUES
        (%s,%s,%s,%s,%s,%s,%s)

        ON DUPLICATE KEY UPDATE
            title = VALUES(title),
            source = VALUES(source),
            description = VALUES(description),
            images = VALUES(images),
            brand = VALUES(brand),
            brand_id = VALUES(brand_id)
        """

        values = (
            product["title"],
            product["source"],
            product["description"],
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

    payload = {
        "recordQueries": [
            {
                "id": f"search-{sku}",
                "typeOfRequest": "SEARCH",
                "settings": {
                    "query": {
                        "term": sku
                    },
                    "sort": "RELEVANCE",
                    "limit": "12",
                    "offset": 0,
                    "typeOfRecords": ["KLEVU_PRODUCT"],
                    "fields": [
                        "id",
                        "url",
                        "image",
                        "name",
                        "sku",
                        "shortDesc",
                        "itemGroupId",
                        "typeOfRecord"
                    ],
                    "typeOfSearch": "DEFAULT"
                },
                "filters": {
                    "filtersToReturn": {
                        "enabled": True,
                        "options": {
                            "order": "FREQ"
                        }
                    }
                }
            }
        ],
        "context": {
            "apiKeys": ["klevu-161683202777113266"]
        }
    }

    for attempt in range(retries):

        try:

            response = requests.post(
                SEARCH_URL,
                headers=SEARCH_HEADERS,
                json=payload,
                timeout=30
            )

            if response.status_code == 200:
                data = response.json()
                # DEBUG
                records = data.get("queryResults", [{}])[0].get("records", [])
                print(f"🔎 Records for [{sku}]: {[r.get('sku') for r in records]}")
                return data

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

    query_results = data.get("queryResults", [])

    if not query_results:
        return None

    records = query_results[0].get("records", [])

    if not records:
        return None

    for item in records:

        item_sku = item.get("sku", "").strip()

        # exact match
        if item_sku.upper() == sku.upper():
            return item

        # handle prefix 0 (01001-PRK vs 1001-PRK)
        if item_sku.upper() == f"0{sku.upper()}":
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

    # Bersihkan shortDesc dari HTML tag
    short_desc = result.get("shortDesc", "")
    short_desc = re.sub(r'<[^>]+>', '', short_desc).strip()
    short_desc = re.sub(r'\n{2,}', '\n', short_desc)
    short_desc = re.sub(r'\n', ', ', short_desc)

    return {
        "title": result.get("name", ""),
        "source": result.get("url", ""),
        "description": json.dumps({
            "description": short_desc,
            "main-category": "-",
            "sku": sku
        }, ensure_ascii=False),
        "images": result.get("image", ""),
        "sku": sku,
        "brand": "Cabac",
        "brand_id": 11117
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