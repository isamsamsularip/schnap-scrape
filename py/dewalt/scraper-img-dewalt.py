from dotenv import load_dotenv
import requests
import mysql.connector
from bs4 import BeautifulSoup
from concurrent.futures import ThreadPoolExecutor, as_completed
import os
import time
from threading import Lock
import csv
import random

# ===============================
# KONFIGURASI
# ===============================
load_dotenv()

data_lock = Lock()
start_time = time.time()

scans = 0
skips = 0
na = 0

BASE_URL = "https://www.dewalt.com.au"
products = []
data = []

headers = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"
}

# ===============================
# DATABASE CONNECTION
# ===============================
def get_db_connection():
    return mysql.connector.connect(
        host=os.getenv('DB_HOST'),
        user=os.getenv('DB_USER'),
        password=os.getenv('DB_PASSWORD'),
        database=os.getenv('DB_DATABASE'),
        connection_timeout=6000
    )

# ===============================
# SAFE REQUEST
# ===============================
def safe_request(url, retries=3):
    for attempt in range(retries):
        try:
            resp = requests.get(url, headers=headers, timeout=20)
            if resp.status_code == 200:
                return resp
        except Exception as e:
            print(f"⚠️ Retry {attempt+1} gagal: {e}")

        time.sleep(random.uniform(2,5))

    return None


# ===============================
# SCRAPE IMAGE DARI SEARCH
# ===============================
def scrape_product_image(sku, title):

    global scans, na

    search_url = f"{BASE_URL}/searchlanding?search={sku}"

    print(f"🔍 Searching SKU: {sku}")

    response = safe_request(search_url)

    if not response:
        print(f"❌ Gagal akses search {sku}")
        return

    soup = BeautifulSoup(response.text, "html.parser")

    product_container = soup.select_one(".product-image-container img")

    if not product_container:
        print(f"❌ Image tidak ditemukan untuk {sku}")
        na += 1
        return

    src = product_container.get("src")

    if src.startswith("/"):
        image_url = BASE_URL + src
    else:
        image_url = src

    with data_lock:

        products.append({
            "sku": sku,
            "images": image_url
        })

        scans += 1
        print(f"✅ Found image: {sku}")

# ===============================
# INSERT DATABASE
# ===============================
def insert_products(products):

    if not products:
        print("Tidak ada data untuk disimpan.")
        return

    db = get_db_connection()
    cursor = db.cursor()

    query = """
    INSERT INTO dewalt_repelec
    (sku, images)
    VALUES (%s,%s)
    ON DUPLICATE KEY UPDATE
    images = VALUES(images)
    """

    values = [(p["sku"], p["images"]) for p in products]

    cursor.executemany(query, values)

    db.commit()

    cursor.close()
    db.close()

    print(f"✅ Insert database: {len(products)} rows")

# ===============================
# READ CSV
# ===============================
def get_links_from_csv(path):

    with open(path, encoding='utf-8') as file:
        reader = csv.reader(file)
        return list(reader)[1:]

# ===============================
# MAIN
# ===============================
if __name__ == "__main__":

    csv_path = "../assets/pre-processed-img-dewalt.csv"

    links = get_links_from_csv(csv_path)

    valid_links = [
        link for link in links
        if len(link) >= 0 and link[0].strip()[3:] and link[0].strip()
    ]

    print(f"Total valid SKU: {len(valid_links)}")

    with ThreadPoolExecutor(max_workers=5) as executor:

        futures = [
            executor.submit(
                scrape_product_image,
                link[0].strip()[3:],
                link[0].strip()
            )
            for link in valid_links
        ]

        for future in as_completed(futures):
            future.result()

    insert_products(products)

    execution_time = time.time() - start_time

    print("\n===============================")
    print("Scraping complete!")
    print(f"Time taken: {execution_time:.2f} seconds")
    print(f"Scans: {scans}")
    print(f"Not Found: {na}")
    print("===============================\n")