from dotenv import load_dotenv
import requests
import mysql.connector
from concurrent.futures import ThreadPoolExecutor, as_completed
import os
import time
import csv
import json
import re
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

# ======================================
# LOAD ENV
# ======================================

load_dotenv()

# ======================================
# CONFIG
# ======================================

BATCH_SIZE = 50
MAX_WORKERS = 3

start_time = time.time()

# ======================================
# CIRLOCK API
# ======================================

SEARCH_URL = "https://cloudsearch.x-cart.com/api/v1/search"

SEARCH_HEADERS = {
    "sec-ch-ua-platform": '"Windows"',
    "Referer": "https://store.cirlock.com.au/",
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/149.0.0.0 Safari/537.36",
    "sec-ch-ua": '"Google Chrome";v="149", "Chromium";v="149", "Not)A;Brand";v="24"',
    "sec-ch-ua-mobile": "?0"
}

session = requests.Session()

retry = Retry(
    total=5,
    connect=5,
    read=5,
    backoff_factor=2,
    status_forcelist=[429,500,502,503,504],
    allowed_methods=["GET"]
)

adapter = HTTPAdapter(
    max_retries=retry,
    pool_connections=20,
    pool_maxsize=20
)

session.mount("https://", adapter)
session.mount("http://", adapter)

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
        FROM cirlock_com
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

def insert_batch(products):

    if not products:
        return

    db = get_db_connection()
    cursor = db.cursor()

    query = """
    INSERT INTO cirlock_com
    (
        title,
        source,
        description,
        images,
        sku,
        brand,
        brand_id,
        attachments,
        main_category
    )
    VALUES
    (%s,%s,%s,%s,%s,%s,%s,%s,%s)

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
            item["title"],
            item["source"],
            item["description"],
            item["images"],
            item["sku"],
            item["brand"],
            item["brand_id"],
            item["attachments"],
            item["main_category"]
        )
        for item in products
    ]

    try:

        cursor.executemany(query, values)

        db.commit()

        print(f"Inserted {cursor.rowcount}")

    except Exception as e:

        db.rollback()

        print(e)

    finally:

        cursor.close()
        db.close()

# ======================================
# SEARCH API — GET request (Cirlock)
# ======================================

def safe_search(sku, retries=3):

    for attempt in range(retries):

        try:

            response = session.get(
                SEARCH_URL,
                headers=SEARCH_HEADERS,
                params={
                    "type": "ecwid",
                    "id": "13492091",
                    "q": sku
                },
                timeout=(10, 60)
            )

            response.raise_for_status()

            return response.json()

        except Exception as e:

            print(f"Retry {attempt+1}/{retries}: {sku} -> {e}")

            time.sleep(2)

    return None
# ======================================
# FIND PRODUCT — cek SKU dalam string gabungan
# ======================================

def search_exact_sku(sku):

    data = safe_search(sku)

    if not data:
        return None

    products = data.get("products", [])

    for item in products:

        # SKU di response adalah string gabungan spasi,
        # misal: "ALA-H-1 ALA-H-2 ALA-H-3 ..."
        sku_field = item.get("sku", "")
        sku_list = [
            s.strip().upper()
            for s in sku_field.split()
        ]

        if sku.upper() in sku_list:
            return item

    return None

# ======================================
# SCRAPE PRODUCT PAGE
# ======================================

def process_sku(sku):

    result = search_exact_sku(sku)

    if not result:

        print(
            f"❌ Not Found API: {sku}"
        )

        return None

    url = result.get("url")

    if not url:

        print(
            f"❌ URL Empty: {sku}"
        )

        return None

    # URL dari response format "#!/..." → gabung dengan base URL store
    print(f"✅ Found: {sku}")

    category = "-"

    if result.get("path"):
        category = result["path"][0]["name"]

    return {
        "title": result.get("name",""),
        "source":"https://store.cirlock.com.au/" + result.get("url", ""),
        "description": json.dumps({
            "description": result.get("hi_description") or result.get("description",""),
            "main-category": category,
            "sku": sku
        },ensure_ascii=False),
        "images": result.get("image_src",""),
        "sku": sku,
        "brand": result.get("brand","Cirlock"),
        "brand_id":11116,
        "attachments":"",
        "main_category":category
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
    ]

    print(
        f"Total rows: {len(filtered_rows)}"
    )

    total_rows = len(filtered_rows)

    for i in range(
        0,
        total_rows,
        BATCH_SIZE
    ):

        batch_rows = (
            filtered_rows[i:i+BATCH_SIZE]
        )

        sku_list = [
            row[1].strip()
            for row in batch_rows
        ]

        print(
            f"\n🚀 Processing Batch {i//BATCH_SIZE+1}"
        )

        existing_skus = get_existing_skus(
            sku_list
        )

        rows_to_process = [

            row

            for row in batch_rows

            if row[1].strip()
            not in existing_skus
        ]

        print(
            f"Skip existing: {len(existing_skus)}"
        )

        print(
            f"Will search: {len(rows_to_process)}"
        )

        batch_results = []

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

                row = futures[future]
                sku = row[1].strip()

                try:

                    result = future.result()

                    if result:
                        batch_results.append(result)

                except Exception as e:

                    print(f"{sku} -> {e}")

        print("Total Result :", len(batch_results))

        if batch_results:
            print(batch_results[0])

        print("=" * 50)

        insert_batch(batch_results)
        time.sleep(4)

    execution_time = (
        time.time()
        - start_time
    )

    print("\n===================")
    print("🎉 ALL DONE")
    print(
        f"Time: {execution_time:.2f}s"
    )
    print("===================")