from dotenv import load_dotenv
import requests
import mysql.connector
import os
import time
import csv

load_dotenv()

start_time = time.time()
scans = 0
products = []
BATCH_SIZE = 50

BASE_URL = "https://www.sick.com"
TOKEN = os.getenv("SICK_BEARER")

if not TOKEN:
    raise Exception("❌ SICK_BEARER token belum di set di .env")

# =========================================
# SESSION WITH BEARER TOKEN
# =========================================
session = requests.Session()
session.headers.update({
    "User-Agent": "Mozilla/5.0",
    "Accept": "application/json",
    "Authorization": f"Bearer {TOKEN}",
    "ADRUM": "isAjax:true",
    "Referer": "https://www.sick.com/",
    "Origin": "https://www.sick.com",
    "Connection": "keep-alive"
})

# =========================================
# DB CONNECTION
# =========================================
def get_db_connection():
    return mysql.connector.connect(
        host=os.getenv('DB_HOST'),
        user=os.getenv('DB_USER'),
        password=os.getenv('DB_PASSWORD'),
        database=os.getenv('DB_DATABASE'),
    )

# =========================================
# LOAD EXISTING SKU (ANTI DOUBLE)
# =========================================
def get_existing_skus():
    db = get_db_connection()
    cursor = db.cursor()
    cursor.execute("SELECT sku FROM sick_2")
    rows = cursor.fetchall()
    cursor.close()
    db.close()

    return set(row[0] for row in rows)

# =========================================
# INSERT / UPDATE BATCH
# =========================================
def insert_products(data):
    db = get_db_connection()
    cursor = db.cursor()

    query = """
        INSERT INTO sick_2
        (sku, price)
        VALUES (%s, %s)
        ON DUPLICATE KEY UPDATE
            price = VALUES(price)
    """

    values = [(item["sku"], item["price"]) for item in data]

    cursor.executemany(query, values)
    db.commit()
    cursor.close()
    db.close()

    print(f"🚀 Insert/Update {len(values)} records")

# =========================================
# GET PRICE FROM API
# =========================================
def get_price(product_code):
    try:
        url = f"https://www.sick.com/occ/v2/au/products/{product_code}/sick-commercedetails"

        params = {
            "quantity": 1,
            "lang": "en",
            "curr": "AUD"
        }

        response = session.get(url, params=params, timeout=20)

        if response.status_code == 401:
            print("❌ TOKEN EXPIRED")
            return ""

        if response.status_code != 200:
            print(f"❌ API error {response.status_code} - {product_code}")
            return ""

        data = response.json()
        price_value = data.get("netPrice", {}).get("value")

        return price_value if price_value is not None else ""

    except Exception as e:
        print("Price error:", e)
        return ""

# =========================================
# SCRAPE SKU
# =========================================
def scrape_sku(product_code):
    global scans, products

    price = get_price(product_code)

    products.append({
        "sku": product_code,
        "price": price
    })

    scans += 1
    print(f"✔ FINAL RESULT => {product_code} | Price: {price}")

    if len(products) >= BATCH_SIZE:
        insert_products(products.copy())
        products.clear()

# =========================================
# LOAD CSV
# =========================================
def get_links_from_csv():
    with open('../assets/pre-processed.csv', encoding='utf-8') as file:
        reader = csv.reader(file)
        return list(reader)[1:]

# =========================================
# MAIN
# =========================================
links = get_links_from_csv()

print(f"📄 Total CSV rows: {len(links)}")

# LOAD SKU YANG SUDAH ADA
existing_skus = get_existing_skus()
print(f"📦 Existing SKU in DB: {len(existing_skus)}")

# FILTER BIAR GA DOUBLE
filtered_links = [link for link in links if link[1] not in existing_skus]

# 🔥 LIMIT 50 DATA SAJA
filtered_links = filtered_links[:50]

print(f"🚀 SKU to process (LIMIT 50): {len(filtered_links)}")

# =========================================
# PROCESS SATU PER SATU + DELAY 2 DETIK
# =========================================
for link in filtered_links:
    scrape_sku(link[1])
    time.sleep(1)  # delay 2 detik setiap request

# INSERT SISA DATA
if products:
    insert_products(products)

print("\n=== DONE ===")
print(f"Time: {time.time() - start_time:.2f}s")
print(f"Scans: {scans}")