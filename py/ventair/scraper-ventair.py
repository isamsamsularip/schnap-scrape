from dotenv import load_dotenv
import requests
import mysql.connector
from bs4 import BeautifulSoup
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

TABLE_NAME = "bovara_new"

BASE_PRODUCT_URL = "https://ventair.com.au/product/"

PAGE_HEADERS = {
    "User-Agent": "Mozilla/5.0"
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
        WHERE LOWER(sku) IN ({placeholders})
    """

    cursor.execute(query, tuple(sku_list))

    results = cursor.fetchall()

    cursor.close()
    db.close()

    # FIX: lowercase-in di sini juga, biar konsisten sama sku_list yang udah lowercase
    return set(r[0].strip().lower() for r in results)

# ======================================
# UPDATE images (bukan insert row baru)
# hanya jalan buat sku yang emang udah ada di tabel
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
# SAFE GET (retry buat request halaman produk)
# ======================================

def safe_get(url, retries=3):

    for attempt in range(retries):

        try:

            response = requests.get(
                url,
                headers=PAGE_HEADERS,
                timeout=30
            )

            if response.status_code == 200:
                return response

            if response.status_code == 404:
                # produk emang ga ada, ga usah retry
                return None

            print(f"Status Code: {response.status_code} - {url}")

        except Exception as e:
            print(f"Retry {attempt+1}/{retries}: {e}")

        time.sleep(2)

    return None

# ======================================
# SCRAPE PRODUCT PAGE (cuma ambil img#bigpic)
# ======================================

def scrape_product(sku_lower, product_url):

    response = safe_get(product_url)

    if not response:
        print(f"❌ Page Not Found: {sku_lower}")
        return None

    soup = BeautifulSoup(response.text, "html.parser")

    img_tag = soup.select_one(
        "#view_full_size #bigpic"
    )

    if not img_tag:
        print(f"❌ Image Not Found: {sku_lower}")
        return None

    img_src = img_tag.get("src")

    if not img_src:
        print(f"❌ Image Src Empty: {sku_lower}")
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

    product_url = BASE_PRODUCT_URL + sku_lower

    return scrape_product(sku_lower, product_url)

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

        # sku langsung di-lowercase dari sini
        sku_list = [
            row[1].strip().lower()
            for row in batch_rows
        ]

        print(f"\n🚀 Processing Batch {i//BATCH_SIZE+1}")

        # cuma sku yang emang udah ada di tabel bovara_new yang boleh diproses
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