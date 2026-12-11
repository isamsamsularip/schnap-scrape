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
# OMEGA API CONFIG
# ======================================
OMEGA_URL = "https://www.omegapower.com.au/api/omegasearch?tries=1"

OMEGA_HEADERS = {
    "accept": "*/*",
    "content-type": "application/json",
    "origin": "https://www.omegapower.com.au",
    "referer": "https://www.omegapower.com.au/",
    "user-agent": "Mozilla/5.0"
}

# ======================================
# CONFIG
# ======================================
BATCH_SIZE = 50
MAX_WORKERS = 5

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
# CHECK EXISTING SKU
# ======================================
def get_existing_skus(sku_list):
    if not sku_list:
        return set()

    db = get_db_connection()
    cursor = db.cursor()

    format_strings = ','.join(['%s'] * len(sku_list))
    query = f"SELECT sku FROM omega WHERE sku IN ({format_strings})"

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
        INSERT INTO omega
        (new_title, source, description, images, sku, osku, brand, brand_id)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
        ON DUPLICATE KEY UPDATE
            new_title = VALUES(new_title),
            source = VALUES(source),
            description = VALUES(description),
            images = VALUES(images),
            brand = VALUES(brand),
            brand_id = VALUES(brand_id)
    """

    values = [
        (
            item["new_title"],
            item["source"],
            item["description"],
            item["images"],
            item["sku"],
            item["osku"],
            item["brand"],
            item["brand_id"]
        )
        for item in products_batch
    ]

    cursor.executemany(query, values)
    db.commit()

    cursor.close()
    db.close()

    print(f"✅ Inserted {len(products_batch)} records")

# ======================================
# SAFE OMEGA REQUEST
# ======================================
def safe_omega_request(payload, retries=3):
    session = requests.Session()

    for attempt in range(retries):
        try:
            # Hit homepage dulu untuk cookie
            session.get("https://www.omegapower.com.au", timeout=10)

            response = session.post(
                OMEGA_URL,
                headers=OMEGA_HEADERS,
                json=payload,
                timeout=30
            )

            if response.status_code == 200:
                return response.json()

            print(f"⚠️ Status Code: {response.status_code}")

        except Exception as e:
            print(f"⚠️ Retry {attempt+1}/{retries} - {e}")

        time.sleep(random.uniform(1.5, 3.5))

    return None

# ======================================
# SEARCH EXACT SKU (FIXED)
# ======================================
def search_exact_sku(sku):
    payload = {
        "conditions": {},
        "page": 1,
        "query": str(sku),
        "size": 24,
        "sort": {}
    }

    data = safe_omega_request(payload)

    if not data:
        return None

    products = data.get("results", [])

    for item in products:
        pronto_code = item.get("product_pronto_code", {}).get("raw")

        if str(pronto_code) == str(sku):
            return item

    return None

# ======================================
# PROCESS SKU (FIXED MAPPING)
# ======================================
def slugify(text):
    if not text:
        return ""

    text = text.lower()
    text = re.sub(r'[^a-z0-9\s-]', '', text)
    text = re.sub(r'\s+', '-', text)
    return text.strip('-') + "-"

def process_sku(sku, title):
    result = search_exact_sku(sku)

    if not result:
        print(f"❌ Not found: {sku}")
        return None

    print(f"✅ Found: {sku}")

    name = result.get("product_name", {}).get("raw", "")
    slug = slugify(name)

    source_url = f"https://www.omegapower.com.au/product/{slug}/{sku}"

    return {
        "new_title": name,
        "source": source_url,
        "description": result.get("product_description", {}).get("raw"),
        "images": ",".join(result.get("product_images", {}).get("raw", [])),
        "sku": sku,
        "osku": sku,
        "brand": "Omega",
        "brand_id": "11176"
    }

# ======================================
# READ CSV
# ======================================
def get_links_from_csv(path):
    with open(path, encoding='utf-8') as file:
        reader = csv.reader(file)
        return list(reader)[1:]  # skip header

# ======================================
# MAIN
# ======================================
if __name__ == "__main__":

    csv_path = "../assets/omega_sku_list.csv"
    rows = get_links_from_csv(csv_path)

    filtered_rows = [r for r in rows if len(r) >= 3]

    print(f"Total rows: {len(filtered_rows)}")

    total_rows = len(filtered_rows)

    for i in range(0, total_rows, BATCH_SIZE):

        batch_rows = filtered_rows[i:i+BATCH_SIZE]
        sku_list = [row[1].strip() for row in batch_rows]

        print(f"\n🚀 Processing batch {i//BATCH_SIZE + 1}")

        existing_skus = get_existing_skus(sku_list)

        rows_to_process = [
            row for row in batch_rows
            if row[1].strip() not in existing_skus
        ]

        print(f"Skip existing: {len(existing_skus)}")
        print(f"Will search: {len(rows_to_process)}")

        batch_results = []

        with ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:
            futures = {
                executor.submit(process_sku, row[1].strip(), row[2].strip()): row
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