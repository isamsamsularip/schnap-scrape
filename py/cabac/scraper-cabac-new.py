from dotenv import load_dotenv
import requests
import mysql.connector
from concurrent.futures import ThreadPoolExecutor, as_completed
import os
import time

# ======================================
# LOAD ENV
# ======================================

load_dotenv()

# ======================================
# CONFIG
# ======================================

BATCH_SIZE = 50
MAX_WORKERS = 5

TABLE_NAME = "cabac_new"

SEARCH_API_URL = "https://eucs35v2.ksearchnet.com/cs/v2/search"
API_KEY = "klevu-178182490198713266"

SEARCH_HEADERS = {
    "accept": "*/*",
    "accept-language": "en,id;q=0.9",
    "cache-control": "no-cache",
    "content-type": "application/json; charset=UTF-8",
    "origin": "https://www.cabac.com.au",
    "pragma": "no-cache",
    "referer": "https://www.cabac.com.au/",
    "user-agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/151.0.0.0 Safari/537.36"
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
# AMBIL SKU DARI TABEL (images IS NULL & status = 2)
# ======================================

def get_skus_from_db():

    db = get_db_connection()
    cursor = db.cursor()

    query = f"""
        SELECT sku
        FROM {TABLE_NAME}
        WHERE images IS NULL
          AND status = 2
          AND sku IS NOT NULL
          AND sku != ''
    """

    cursor.execute(query)
    results = cursor.fetchall()

    cursor.close()
    db.close()

    # lowercase + dedupe, urutan tetap terjaga
    seen = set()
    sku_list = []

    for r in results:
        sku = r[0].strip().lower()
        if sku and sku not in seen:
            seen.add(sku)
            sku_list.append(sku)

    return sku_list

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
          AND images IS NULL
          AND status = 2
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
# BUILD PAYLOAD (Klevu search request body)
# ======================================

def build_payload(sku):
    return {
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
                    "typeOfRecords": [
                        "KLEVU_PRODUCT"
                    ],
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
            "apiKeys": [
                API_KEY
            ]
        }
    }

# ======================================
# SAFE POST (retry buat request ke Klevu search API)
# ======================================

def safe_post(url, payload, retries=3):

    for attempt in range(retries):

        try:

            response = requests.post(
                url,
                headers=SEARCH_HEADERS,
                json=payload,
                timeout=30
            )

            if response.status_code == 200:
                return response

            if response.status_code == 404:
                # ga usah retry kalau memang 404
                return None

            print(f"Status Code: {response.status_code} - {url}")

        except Exception as e:
            print(f"Retry {attempt+1}/{retries}: {e}")

        time.sleep(2)

    return None

# ======================================
# SEARCH PRODUCT (cari sku via Klevu, ambil imageUrl kalau sku cocok)
# ======================================

def scrape_product(sku_lower):

    payload = build_payload(sku_lower)

    response = safe_post(SEARCH_API_URL, payload)

    if not response:
        print(f"❌ Request Failed: {sku_lower}")
        return None

    try:
        data = response.json()
    except Exception as e:
        print(f"❌ JSON Parse Error: {sku_lower} - {e}")
        return None

    query_results = data.get("queryResults", [])

    if not query_results:
        print(f"❌ No Query Results: {sku_lower}")
        return None

    records = query_results[0].get("records", [])

    if not records:
        print(f"❌ No Records Found: {sku_lower}")
        return None

    # cari record yang sku-nya persis sama kaya yang dicari
    matched_record = None

    for record in records:
        record_sku_raw = (record.get("sku") or "").strip().lower()
        record_sku = record_sku_raw.lstrip("0")
        if record_sku == sku_lower.lstrip("0"):
            matched_record = record
            break

    if not matched_record:
        print(f"❌ SKU Not Matched In Results: {sku_lower}")
        return None

    image_url = matched_record.get("imageUrl")

    if not image_url:
        print(f"❌ imageUrl Empty: {sku_lower}")
        return None

    print(f"✅ Found: {sku_lower}")

    return {
        "sku": sku_lower,
        "images": image_url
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

    all_skus = get_skus_from_db()

    total_rows = len(all_skus)
    print(f"Total SKU (images NULL & status=2): {total_rows}")

    for i in range(0, total_rows, BATCH_SIZE):

        sku_list = all_skus[i:i+BATCH_SIZE]

        print(f"\n🚀 Processing Batch {i//BATCH_SIZE+1}")
        print(f"Will search: {len(sku_list)}")

        batch_results = []

        with ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:

            futures = {
                executor.submit(process_sku, sku): sku
                for sku in sku_list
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