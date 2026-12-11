from dotenv import load_dotenv
import requests
import mysql.connector
from bs4 import BeautifulSoup
from concurrent.futures import ThreadPoolExecutor, as_completed
import os
import time
import csv
import json
import re
import uuid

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
# 3A API
# ======================================

SEARCH_URL = "https://www.3a-lighting.com.au/_api/search-services-sitesearch/v1/suggest/federated"

SEARCH_HEADERS = {
    "x-wix-brand": "wix",
    "authorization": "E5ZPC79y9KWpGxuXoetl0R14yd8MBr34kD57vupC3es.eyJpbnN0YW5jZUlkIjoiNjIwNzg0ZDMtMGM5YS00MzVhLWE0M2YtMzk2NmU5ZjY1YTYxIiwiYXBwRGVmSWQiOiIxNDg0Y2I0NC00OWNkLTViMzktOTY4MS03NTE4OGFiNDI5ZGUiLCJtZXRhU2l0ZUlkIjoiYzViZThiN2MtNGNjMi00Y2Q2LTg1ZmMtNjE4MzhlMmMzNmI4Iiwic2lnbkRhdGUiOiIyMDI2LTA5LTE2VDA4OjUzOjE1LjY5MloiLCJkZW1vTW9kZSI6ZmFsc2UsImFpZCI6IjkwODFhOTBlLWUxMWUtNDM0MC05ZTI4LTYxM2IxMjYwYTQ2MyIsImJpVG9rZW4iOiJhN2I5MGZhZi00MDU4LTBmOGMtMjFjMy01OGU1NjdkYTZjZDkiLCJzaXRlT3duZXJJZCI6IjBjNGIzZWQxLTAyYTUtNDFlNC1hMTc0LTczNjBiN2I0MmE1ZSIsImJzIjoiQlNOcXo5Yk1oN1pITHpVN2JodHdPWnNjem80NVpDdUVhNGtKSEVrS1FoRSIsInNjZCI6IjIwMTktMTItMTdUMTI6NDk6MzAuNjM1WiJ9",
    "Referer": "https://www.3a-lighting.com.au/_partials/wix-thunderbolt/dist/clientWorker.662e0928.bundle.min.js",
    "commonConfig": "%7B%22brand%22%3A%22wix%22%2C%22host%22%3A%22VIEWER%22%2C%22BSI%22%3A%22a9114012-b57e-4dc6-abad-95116a8a6fe2%7C1%22%2C%22siteRevision%22%3A%22444%22%2C%22renderingFlow%22%3A%22NONE%22%2C%22language%22%3A%22en%22%2C%22locale%22%3A%22en-au%22%7D",
    "accept": "application/json, text/plain, */*",
    "content-type": "application/json",
    "user-agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/152.0.0.0 Safari/537.36"
}

PAGE_HEADERS = {
    "User-Agent": "Mozilla/5.0"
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
# ======================================

def get_existing_skus(sku_list):

    if not sku_list:
        return set()

    db = get_db_connection()
    cursor = db.cursor()

    placeholders = ",".join(["%s"] * len(sku_list))

    query = f"""
        SELECT sku
        FROM 3a_lighting_com_au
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
    INSERT INTO 3a_lighting_com_au2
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

def safe_search(payload, retries=3):

    for attempt in range(retries):

        try:

            headers = dict(SEARCH_HEADERS)
            headers["x-wix-search-bi-correlation-id"] = str(uuid.uuid4())

            response = requests.post(
                SEARCH_URL,
                headers=headers,
                json=payload,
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
# FIND PRODUCT URL
# ======================================

def search_exact_sku(sku):

    payload = {
        "query": str(sku),
        "limit": 4,
        "includeSeoHidden": False,
        "language": "en",
        "properties": []
    }

    data = safe_search(payload)

    if not data:
        return None

    results = data.get("results", [])

    documents = []

    for group in results:
        if group.get("documentType") == "public/stores/products":
            documents = group.get("documents", []) or []
            break

    for item in documents:

        item_sku = (item.get("sku") or "").strip()

        if item_sku.upper() == sku.upper():
            return item

    return None

# ======================================
# SCRAPE PRODUCT PAGE
# ======================================

def scrape_product(product_url):

    response = requests.get(
        product_url,
        headers=PAGE_HEADERS,
        timeout=30
    )

    soup = BeautifulSoup(
        response.text,
        "html.parser"
    )

    title = soup.select_one(
        '[data-hook="product-title"]'
    )

    if not title:
        return None

    title = title.text.strip()

    desc = soup.select_one(
        '[data-hook="description"]'
    )

    desc = desc.text.strip() if desc else ""

    desc = re.sub(r'\n{2,}', '\n', desc)
    desc = re.sub(r'\n', ', ', desc)

    sku_match = re.search(
        r"\((.*?)\)",
        title
    )

    sku = (
        sku_match.group(1)
        if sku_match
        else title
    )

    images = []

    for slide in soup.select(
        ".media-wrapper-hook"
    ):

        href = slide.get("href")

        if href:

            href = href.split(
                "/v1",
                1
            )[0]

            images.append(href)

    pdfs = []

    for a in soup.select("p > a"):

        href = a.get("href")

        if href and "pdf" in href.lower():

            name = a.text.strip()

            pdfs.append(
                f"{href}#{{[en]:{name}}}"
            )

    description = {
        "description": desc,
        "main-category": "-",
        "sku": sku
    }

    return {
        "title": title,
        "source": product_url,
        "description": json.dumps(
            description,
            ensure_ascii=False
        ),
        "images": ", ".join(images),
        "sku": sku,
        "brand": "3A Lighting",
        "brand_id": 11115,
        "attachments": ", ".join(pdfs),
        "main_category": "-"
    }

# ======================================
# PROCESS SKU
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

    product_url = (
        "https://www.3a-lighting.com.au"
        + url
    )

    print(
        f"✅ Found: {sku}"
    )

    return scrape_product(product_url)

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

            for future in as_completed(
                futures
            ):

                result = future.result()

                if result:
                    batch_results.append(
                        result
                    )

        insert_batch(
            batch_results
        )

        time.sleep(2)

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