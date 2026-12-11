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
MAX_WORKERS = 5

start_time = time.time()

# ======================================
# ROCKWELL AUTOMATION SEARCH API
# ======================================

SEARCH_URL = "https://api.rockwellautomation.com/ra-eapi-cx-public-dashboard-vpcprod/api/v1/rockwell/search"

# client_id / client_secret sebaiknya disimpan di .env, bukan hardcode.
# Fallback ke value dari curl kalau env var tidak diset.
SEARCH_HEADERS = {
    "Accept": "*/*",
    "Accept-Language": "en,id;q=0.9",
    "Cache-Control": "no-cache",
    "Connection": "keep-alive",
    "Origin": "https://www.rockwellautomation.com",
    "Pragma": "no-cache",
    "Referer": "https://www.rockwellautomation.com/",
    "Sec-Fetch-Dest": "empty",
    "Sec-Fetch-Mode": "cors",
    "Sec-Fetch-Site": "same-site",
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/151.0.0.0 Safari/537.36",
    "client_id": os.getenv("RA_CLIENT_ID", "fb000cbbe476420b9e70be741abd7a63"),
    "client_secret": os.getenv("RA_CLIENT_SECRET", "Db420ae8BAdD47ADA4E12cE90Fb1b747"),
    "content-type": "application/json",
    "correlation_id": "prod_ra_com_search",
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
# (ganti nama tabel sesuai tabel Rockwell kamu)
# ======================================

TABLE_NAME = "rockwellautomation_com"

def get_existing_skus(sku_list):

    if not sku_list:
        return set()

    db = get_db_connection()
    cursor = db.cursor()

    placeholders = ",".join(["%s"] * len(sku_list))

    query = f"""
        SELECT sku
        FROM {TABLE_NAME}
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

    query = f"""
    INSERT INTO {TABLE_NAME}
    (
        title,
        source,
        description,
        images,
        sku,
        catalog_number,
        brand,
        brand_id,
        attachments,
        main_category
    )
    VALUES
    (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)

    ON DUPLICATE KEY UPDATE
        title = VALUES(title),
        source = VALUES(source),
        description = VALUES(description),
        images = VALUES(images),
        catalog_number = VALUES(catalog_number),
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
            item["catalog_number"],
            item["brand"],
            item["brand_id"],
            item["attachments"],
            item["main_category"]
        )
        for item in products
    ]

    cursor.executemany(query, values)

    db.commit()

    cursor.close()
    db.close()

    print(f"✅ Inserted {len(products)} records")

# ======================================
# SEARCH API
# ======================================

def safe_search(sku, retries=3):

    params = {
        "query": sku,
        "fromDownloads": 0,
        "fromProducts": 0,
        "fromDocuments": 0,
        "sizeDownloads": 3,
        "sizeProducts": 25,   # dinaikkan dari 4 -> 25 biar peluang ketemu match lebih besar
        "sizeDocuments": 3,
        "from": 0,
        "size": 25,
        "locale": "en-AU"
    }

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

            print(
                f"Status Code: {response.status_code}"
            )

        except Exception as e:

            print(
                f"Retry {attempt+1}/{retries}: {e}"
            )

        time.sleep(2)

    return None

# ======================================
# NORMALISASI & MATCHING
# 440T-ASCBE14BS -> 440TASCBE14BS
# ======================================

def normalize(text):

    if text is None:
        text = ""

    text = str(text)

    return re.sub(r"[^A-Za-z0-9]", "", text).upper()

def find_matching_doc(data, sku):

    target = normalize(sku)

    if not data:
        return None

    # cek tab "products" dulu, fallback ke tab "all"
    for tab_name in ("products", "all"):

        for tab in data:

            if tab.get("tab") != tab_name:
                continue

            for doc in tab.get("docs", []):

                catalog_number = doc.get("catalogNumber")

                if not catalog_number:
                    continue

                if normalize(catalog_number) == target:
                    return doc

    return None

# ======================================
# PROCESS SKU
# ======================================

def process_sku(sku):

    data = safe_search(sku)

    if not data:
        print(f"❌ No Response: {sku}")
        return None

    doc = find_matching_doc(data, sku)

    if not doc:
        print(f"❌ Not Matched: {sku}")
        return None

    catalog_number = doc.get("catalogNumber", "")
    title = doc.get("title", "")
    url = doc.get("url", "")
    image = doc.get("image", "")
    desc = doc.get("description", "")
    brand = doc.get("brand", "")
    main_category = doc.get("type", "-")

    if not image:
        print(f"❌ No Image, skip: {sku}")
        return None
    
    description = {
        "description": desc,
        "main-category": main_category,
        "sku": sku
    }

    print(f"✅ Matched: {sku} -> {catalog_number}")

    return {
        "title": title,
        "source": url,
        "description": json.dumps(description, ensure_ascii=False),
        "images": image,
        "sku": sku,
        "catalog_number": catalog_number,
        "brand": brand,
        "brand_id": None,
        "attachments": "",
        "main_category": main_category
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

    for i in range(0, total_rows, BATCH_SIZE):

        batch_rows = filtered_rows[i:i+BATCH_SIZE]

        sku_list = [row[1].strip() for row in batch_rows]

        print(f"\n🚀 Processing Batch {i//BATCH_SIZE+1}")

        existing_skus = get_existing_skus(sku_list)

        rows_to_process = [
            row
            for row in batch_rows
            if row[1].strip() not in existing_skus
        ]

        print(f"Skip existing: {len(existing_skus)}")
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

        insert_batch(batch_results)

        time.sleep(2)

    execution_time = time.time() - start_time

    print("\n===================")
    print("🎉 ALL DONE")
    print(f"Time: {execution_time:.2f}s")
    print("===================")