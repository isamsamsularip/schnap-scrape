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
# GTS ONLINE API (Wix)
# ======================================

SEARCH_URL = "https://www.gtsonline.com.au/_api/search-services-sitesearch/v1/search"

SEARCH_HEADERS = {
    "x-wix-brand": "wix",
    "authorization": "iRCvtCOOrp6eT1VMZrgZDJZYG8tVQwLL9jZaUAHhNQs.eyJpbnN0YW5jZUlkIjoiYWUzOGI0ZjEtZTU1MC00MTc1LWJmYzUtZjg2ZGQzNzBlZmVjIiwiYXBwRGVmSWQiOiIxNDg0Y2I0NC00OWNkLTViMzktOTY4MS03NTE4OGFiNDI5ZGUiLCJtZXRhU2l0ZUlkIjoiZWM0NjkyMTItMDZhYi00MDhmLThiNDQtMzBmYTg2ZWJiYTcxIiwic2lnbkRhdGUiOiIyMDI2LTA2LTI0VDE1OjQ2OjIzLjk1M1oiLCJkZW1vTW9kZSI6ZmFsc2UsImFpZCI6ImIzMzE2MTQ0LTkxMTAtNDAyNC1hMDJmLTVlOTgxNTZlZjFjMSIsImJpVG9rZW4iOiI0MjdlMjZlMy1lM2ZiLTAxZmEtMzQ4MS1jODk3NTU5YjU1OWQiLCJzaXRlT3duZXJJZCI6ImExYmQ5MDYwLTdhNjgtNDhkMy05MmI1LTI5ZWQyMjBhNjg3MiIsImJzIjoiVFYwa3huUHRtc3ZhUFdseHNJNzBodDhXVVRrcXFGSTRFVEZHSnhuNWl2NCIsInNjZCI6IjIwMjAtMTEtMjRUMDY6MDk6MzIuODE4WiIsImFjZCI6IjIwMjUtMTEtMzBUMjA6NTU6MjhaIn0",
    "Referer": "https://www.gtsonline.com.au/_partials/wix-thunderbolt/dist/clientWorker.24c448c3.bundle.min.js",
    "commonConfig": "%7B%22brand%22%3A%22wix%22%2C%22host%22%3A%22VIEWER%22%2C%22BSI%22%3A%228ab7e916-f702-4057-9106-82e54416e315%7C1%22%2C%22siteRevision%22%3A%221070%22%2C%22renderingFlow%22%3A%22NONE%22%2C%22language%22%3A%22en%22%2C%22locale%22%3A%22en-au%22%7D",
    "x-wix-search-bi-correlation-id": "13046e66-834e-40e6-0dc2-f190e011d6cf",
    "Accept": "application/json, text/plain, */*",
    "Content-Type": "application/json",
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/149.0.0.0 Safari/537.36"
}

BASE_SITE_URL = "https://www.gtsonline.com.au"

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
        FROM gtsonline_com_au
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
    INSERT INTO gtsonline_com_au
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
    payload = {
        "documentType": "public/site/pages",
        "query": sku,
        "paging": {
            "skip": 0,
            "limit": 20
        },
        "includeSeoHidden": False,
        "ordering": {
            "ordering": []
        },
        "language": "en",
        "properties": [],
        "fuzzy": True,
        "fields": ["description", "title", "id"]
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
                return response.json()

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

    documents = data.get("documents", [])

    for doc in documents:
        description = doc.get("description", "")
        # Cek apakah SKU muncul exact (case-insensitive) dalam description
        if re.search(rf'\b{re.escape(sku)}\b', description, re.IGNORECASE):
            return doc

    return None

# ======================================
# PARSE BRAND FROM DESCRIPTION
# ======================================

def parse_brand_from_description(description, sku):
    """
    Cari baris yang mengandung SKU lalu ambil kolom Brand-nya.
    Format tabel: SKU  BRAND  Product Description  Qty  Inner/Outer
    Contoh: STKCAT64BL STRONGLINK Cat 6 4PR UTP ...
    """
    # Cari pola: SKU diikuti spasi lalu kata brand (huruf besar semua)
    pattern = rf'{re.escape(sku)}\s+([A-Z0-9\-]+)'
    match = re.search(pattern, description, re.IGNORECASE)

    if match:
        return match.group(1).strip()

    return "-"

# ======================================
# PARSE PRODUCT DESCRIPTION (clean)
# ======================================

def parse_product_description(description, sku):
    """
    Ambil baris yang mengandung SKU dan ekstrak deskripsi produknya.
    Format: SKU  BRAND  Product Description  Qty  Inner/Outer
    """
    # Cari SKU di description, lalu ambil teks sesudah brand
    pattern = rf'{re.escape(sku)}\s+[A-Z0-9\-]+\s+(.+?)(?:\d+\s+\d+|View PDS|$)'
    match = re.search(pattern, description, re.IGNORECASE)

    if match:
        return match.group(1).strip()

    return ""

# ======================================
# PARSE PRODUCT FROM API RESPONSE
# ======================================

def parse_product(doc, sku):

    # Title dari halaman
    title = doc.get("title", "").strip()

    # URL produk
    url_path = doc.get("url", "")
    product_url = BASE_SITE_URL + url_path if url_path else ""

    # Raw description (HTML stripped sudah dari API)
    raw_description = doc.get("description", "")

    # Bersihkan HTML tags jika ada
    clean_desc = re.sub(r"<[^>]+>", " ", raw_description)
    clean_desc = re.sub(r"\s{2,}", " ", clean_desc).strip()

    # Ekstrak brand dari baris SKU
    brand = parse_brand_from_description(clean_desc, sku)

    # Ekstrak deskripsi produk spesifik untuk SKU ini
    product_desc = parse_product_description(clean_desc, sku)

    # Image dari documentImage
    doc_image = doc.get("documentImage")
    images = []
    if doc_image and doc_image.get("name"):
        # Wix image URL format
        image_name = doc_image["name"]
        image_url = f"https://static.wixstatic.com/media/{image_name}"
        images.append(image_url)

    # Main category dari path URL
    # Contoh: /product-data/stronglink-cat6 → Stronglink Cat6
    url_parts = url_path.strip("/").split("/")
    main_category = url_parts[-1].replace("-", " ").title() if url_parts else "-"

    description = {
        "description": product_desc or clean_desc[:500],
        "main-category": main_category,
        "sku": sku,
        "brand": brand,
        "page_title": title
    }

    return {
        "title": product_desc or title,
        "source": product_url,
        "description": json.dumps(description, ensure_ascii=False),
        "images": ", ".join(images),
        "sku": sku,
        "brand": brand,
        "brand_id": 99999,      # sesuaikan brand_id di DB Anda
        "attachments": "",
        "main_category": main_category
    }

# ======================================
# PROCESS SKU
# ======================================

def process_sku(sku):
    doc = search_exact_sku(sku)

    if not doc:
        print(f"❌ Not Found API: {sku}")
        return None

    print(f"✅ Found: {sku}")

    return parse_product(doc, sku)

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