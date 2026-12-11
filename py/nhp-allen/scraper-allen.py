from dotenv import load_dotenv
import requests
import mysql.connector
from concurrent.futures import ThreadPoolExecutor, as_completed
import os
import time
import csv
import random
import re

# ======================================
# LOAD ENV
# ======================================
load_dotenv()

# ======================================
# ROCKWELL API CONFIG
# ======================================
ROCKWELL_URL = "https://api.rockwellautomation.com/ra-eapi-cx-public-dashboard-vpcprod/api/v1/rockwell/search"

ROCKWELL_HEADERS = {
    "Accept": "*/*",
    "Accept-Language": "en,id;q=0.9",
    "Cache-Control": "no-cache",
    "Connection": "keep-alive",
    "Origin": "https://www.rockwellautomation.com",
    "Pragma": "no-cache",
    "Referer": "https://www.rockwellautomation.com/",
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/147.0.0.0 Safari/537.36",
    "client_id": "fb000cbbe476420b9e70be741abd7a63",
    "client_secret": "Db420ae8BAdD47ADA4E12cE90Fb1b747",
    "content-type": "application/json",
    "correlation_id": "prod_ra_com_search",
    "sec-ch-ua": '"Google Chrome";v="147", "Not.A/Brand";v="8", "Chromium";v="147"',
    "sec-ch-ua-mobile": "?0",
    "sec-ch-ua-platform": '"Windows"'
}

# ======================================
# CONFIG
# ======================================
BATCH_SIZE = 50
MAX_WORKERS = 5

start_time = time.time()

# ======================================
# GLOBAL SESSION (PENTING!)
# ======================================
session = requests.Session()
session.headers.update(ROCKWELL_HEADERS)

# ======================================
# NORMALIZE SKU
# ======================================
def normalize_sku(sku):
    if not sku:
        return ""
    return re.sub(r'[^A-Za-z0-9]', '', sku).upper()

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
# CHECK EXISTING SKU
# ======================================
def get_existing_skus(sku_list):
    if not sku_list:
        return set()

    db = get_db_connection()
    cursor = db.cursor()

    format_strings = ','.join(['%s'] * len(sku_list))
    query = f"SELECT sku FROM nhp_allen WHERE sku IN ({format_strings})"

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
        INSERT INTO nhp_allen
        (new_title, source, description, images, sku, osku)
        VALUES (%s, %s, %s, %s, %s, %s)
        ON DUPLICATE KEY UPDATE
            new_title = VALUES(new_title),
            source = VALUES(source),
            description = VALUES(description),
            images = VALUES(images)
    """

    values = [
        (
            item["new_title"],
            item["source"],
            item["description"],
            item["images"],
            item["sku"],
            item["osku"]
        )
        for item in products_batch
    ]

    cursor.executemany(query, values)
    db.commit()

    cursor.close()
    db.close()

    print(f"✅ Inserted {len(products_batch)} records")

# ======================================
# SAFE REQUEST
# ======================================
def safe_rockwell_request(sku, retries=3):

    params = {
        "query": sku,
        "fromDownloads": 0,
        "fromProducts": 0,
        "fromDocuments": 0,
        "sizeDownloads": 3,
        "sizeProducts": 4,
        "sizeDocuments": 3,
        "from": 0,
        "size": 25,
        "locale": "en-US"  # 🔥 FIX DISINI
    }

    for attempt in range(retries):
        try:
            response = session.get(
                ROCKWELL_URL,
                params=params,
                timeout=30
            )

            if response.status_code == 200:
                return response.json()

            print(f"⚠️ Status Code: {response.status_code}")
            print(response.text)

        except Exception as e:
            print(f"⚠️ Retry {attempt+1}/{retries} - {e}")

        time.sleep(random.uniform(1.5, 3.5))

    return None

# ======================================
# SEARCH EXACT SKU
# ======================================
def search_exact_sku_rockwell(sku):
    data = safe_rockwell_request(sku)

    if not data:
        return None

    target_sku = normalize_sku(sku)

    for section in data:
        if section.get("tab") == "products":
            for item in section.get("docs", []):
                catalog = item.get("catalogNumber")

                if normalize_sku(catalog) == target_sku:
                    return item

    return None

# ======================================
# PROCESS SKU
# ======================================
def process_sku(sku, title):
    time.sleep(random.uniform(0.5, 1.5)) 
    result = search_exact_sku_rockwell(sku)

    if not result:
        print(f"❌ Not found: {sku}")
        return None

    print(f"✅ Found: {sku}")

    clean_sku = normalize_sku(result.get("catalogNumber"))

    return {
        "new_title": result.get("title"),
        "source": result.get("url"),
        "description": result.get("description"),
        "images": result.get("image"),
        "sku": clean_sku,
        "osku": clean_sku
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

    csv_path = "../assets/nhp_allen_sku_list.csv"
    rows = get_links_from_csv(csv_path)

    filtered_rows = [r for r in rows if len(r) >= 6]

    print(f"Total rows: {len(filtered_rows)}")

    total_rows = len(filtered_rows)

    for i in range(0, total_rows, BATCH_SIZE):

        batch_rows = filtered_rows[i:i+BATCH_SIZE]

        sku_list = [normalize_sku(row[4].strip()) for row in batch_rows]

        print(f"\n🚀 Processing batch {i//BATCH_SIZE + 1}")

        existing_skus = get_existing_skus(sku_list)

        rows_to_process = [
            row for row in batch_rows
            if normalize_sku(row[4].strip()) not in existing_skus
        ]

        print(f"Skip existing: {len(existing_skus)}")
        print(f"Will search: {len(rows_to_process)}")

        batch_results = []

        with ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:
            futures = {
                executor.submit(process_sku, row[4].strip(), row[5].strip()): row
                for row in rows_to_process
            }

            for future in as_completed(futures):
                result = future.result()
                if result:
                    batch_results.append(result)

        insert_batch(batch_results)

        time.sleep(10)

    execution_time = time.time() - start_time

    print("\n==============================")
    print("🎉 ALL DONE")
    print(f"Time: {execution_time:.2f}s")
    print("==============================")