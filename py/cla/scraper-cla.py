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
# CLA LIGHTING API
# ======================================

SEARCH_URL = "https://filter-x3.globo.io/api/apiSearch"

SEARCH_HEADERS = {
    "accept": "*/*",
    "accept-language": "en,id;q=0.9",
    "cache-control": "no-cache",
    "pragma": "no-cache",
    "referer": "https://clalighting.com.au/",
    "sec-ch-ua": '"Google Chrome";v="149", "Chromium";v="149", "Not)A;Brand";v="24"',
    "sec-ch-ua-mobile": "?0",
    "sec-ch-ua-platform": '"Windows"',
    "sec-fetch-dest": "script",
    "sec-fetch-mode": "no-cors",
    "sec-fetch-site": "cross-site",
    "sec-fetch-storage-access": "active",
    "user-agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/149.0.0.0 Safari/537.36"
}

CALLBACK_NAME = "jQuery37103619287373786999_1782274099850"

BASE_SITE_URL = "https://clalighting.com.au"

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
        FROM cla_lighting_com_au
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
    INSERT INTO cla_lighting_com_au2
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
        "callback": CALLBACK_NAME,
        "shop": "cla-lighting.myshopify.com",
        "term": sku,
        "sort": "relevance",
        "country": "AU",
        "cid": "03542f70-4c5e-46f8-a842-7c337d44707a",
        "did": "ab82a330-c751-402e-bda1-5e2cb41292fe",
        "_": str(int(time.time() * 1000))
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
                # Response adalah JSONP: jQuery...({...});
                # Strip callback wrapper
                text = response.text.strip()
                # Hapus nama callback dan tanda kurung luar
                json_str = re.sub(r'^[^(]+\(', '', text)  # hapus "jQuery...("
                json_str = re.sub(r'\);?\s*$', '', json_str)  # hapus ");"
                return json.loads(json_str)

            print(f"Status Code: {response.status_code}")

        except Exception as e:
            print(f"Retry {attempt+1}/{retries}: {e}")

        time.sleep(2)

    return None

# ======================================
# FIND PRODUCT BY SKU
# ======================================

def search_exact_sku(sku):
    data = safe_search(sku)

    if not data:
        return None

    products = data.get("result", {}).get("products", [])

    for product in products:
        # Cari variant yang SKU-nya exact match
        for variant in product.get("variants", []):
            if variant.get("sku", "").upper() == sku.upper():
                return product, variant

    return None

# ======================================
# PARSE PRODUCT FROM API RESPONSE
# ======================================

def parse_product(product, variant):

    # Title
    title = product.get("title", "").strip()

    # SKU dari variant yang exact match
    sku = variant.get("sku", "").strip()

    # Brand / vendor
    brand = product.get("vendor", "CLA Lighting").strip()

    # Category dari product_type atau collections
    product_type = product.get("product_type", "")
    collections = product.get("collections", [])

    if collections:
        # Gabungkan semua collection title
        main_category = " > ".join(c["title"] for c in collections)
    elif product_type:
        main_category = product_type
    else:
        main_category = "-"

    # Images
    images = [
        img["src"]
        for img in product.get("images", [])
        if img.get("src")
    ]

    # Product URL
    handle = product.get("handle", "")
    product_url = f"{BASE_SITE_URL}/products/{handle}" if handle else ""

    # Description — gabungkan tags sebagai deskripsi sederhana
    tags = product.get("tags", [])
    desc_text = ", ".join(tags) if tags else ""

    description = {
        "description": desc_text,
        "main-category": main_category,
        "sku": sku,
        "price": variant.get("price", ""),
        "barcode": variant.get("barcode", "")
    }

    return {
        "title": title,
        "source": product_url,
        "description": json.dumps(description, ensure_ascii=False),
        "images": ", ".join(images),
        "sku": sku,
        "brand": brand,
        "brand_id": 11153,      # sesuaikan brand_id CLA Lighting di DB Anda
        "attachments": "",
        "main_category": main_category
    }

# ======================================
# PROCESS SKU
# ======================================

def process_sku(sku):
    result = search_exact_sku(sku)

    if not result:
        print(f"❌ Not Found API: {sku}")
        return None

    product, variant = result
    print(f"✅ Found: {sku}")

    return parse_product(product, variant)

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

        batch_results = []

        with ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:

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
                    batch_results.append(result)

        insert_batch(batch_results)

        time.sleep(2)

    execution_time = time.time() - start_time

    print("\n===================")
    print("🎉 ALL DONE")
    print(f"Time: {execution_time:.2f}s")
    print("===================")