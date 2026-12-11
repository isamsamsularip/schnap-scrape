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

SEARCH_URL = "https://www.3a-lighting.com.au/_api/search-services-sitesearch/v1/search"

def get_search_headers():
    """Generate headers with fresh correlation ID per request"""
    return {
        "x-wix-brand": "wix",
        "authorization": "E5ZPC79y9KWpGxuXoetl0R14yd8MBr34kD57vupC3es.eyJpbnN0YW5jZUlkIjoiNjIwNzg0ZDMtMGM5YS00MzVhLWE0M2YtMzk2NmU5ZjY1YTYxIiwiYXBwRGVmSWQiOiIxNDg0Y2I0NC00OWNkLTViMzktOTY4MS03NTE4OGFiNDI5ZGUiLCJtZXRhU2l0ZUlkIjoiYzViZThiN2MtNGNjMi00Y2Q2LTg1ZmMtNjE4MzhlMmMzNmI4Iiwic2lnbkRhdGUiOiIyMDI2LTA5LTE2VDA4OjUzOjE1LjY5MloiLCJkZW1vTW9kZSI6ZmFsc2UsImFpZCI6IjkwODFhOTBlLWUxMWUtNDM0MC05ZTI4LTYxM2IxMjYwYTQ2MyIsImJpVG9rZW4iOiJhN2I5MGZhZi00MDU4LTBmOGMtMjFjMy01OGU1NjdkYTZjZDkiLCJzaXRlT3duZXJJZCI6IjBjNGIzZWQxLTAyYTUtNDFlNC1hMTc0LTczNjBiN2I0MmE1ZSIsImJzIjoiQlNOcXo5Yk1oN1pITHpVN2JodHdPWnNjem80NVpDdUVhNGtKSEVrS1FoRSIsInNjZCI6IjIwMTktMTItMTdUMTI6NDk6MzAuNjM1WiJ9",
        "Referer": "https://www.3a-lighting.com.au/_partials/wix-thunderbolt/dist/clientWorker.ca293d33.bundle.min.js",
        "commonConfig": "%7B%22brand%22%3A%22wix%22%2C%22host%22%3A%22VIEWER%22%2C%22BSI%22%3A%22dab69075-245a-4af9-8445-6f99630cb2c0%7C1%22%2C%22siteRevision%22%3A%22444%22%2C%22renderingFlow%22%3A%22NONE%22%2C%22language%22%3A%22en%22%2C%22locale%22%3A%22en-au%22%7D",
        "x-wix-search-bi-correlation-id": str(uuid.uuid4()),
        "Accept": "application/json, text/plain, */*",
        "Content-Type": "application/json",
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/149.0.0.0 Safari/537.36",
        "Cookie": "XSRF-TOKEN=1782134618|9Pmgm4TuwpdQ"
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

            response = requests.post(
                SEARCH_URL,
                headers=get_search_headers(),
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
# SKU SIMILARITY MATCHING
# ======================================

def normalize(text):
    """Normalize text for comparison: uppercase, remove spaces/special chars"""
    return re.sub(r"[^A-Z0-9]", "", text.upper())


def extract_sku_from_title(title):
    """Extract SKU from title format like 'PRODUCT NAME (SKU HERE)'"""
    match = re.search(r"\(([^)]+)\)$", title.strip())
    return match.group(1).strip() if match else title.strip()


def sku_similarity_score(query_sku, candidate_title):
    """
    Score how similar a query SKU is to a candidate product title.
    Higher = more similar. Returns (score, extracted_sku).
    """
    candidate_sku = extract_sku_from_title(candidate_title)

    q = normalize(query_sku)
    c = normalize(candidate_sku)

    # Exact match
    if q == c:
        return 100, candidate_sku

    # One contains the other
    if q in c or c in q:
        # Prefer shorter candidate (closer match)
        length_penalty = abs(len(q) - len(c))
        return 80 - length_penalty, candidate_sku

    # Count matching characters in order (longest common subsequence-like)
    matches = 0
    j = 0
    for char in q:
        while j < len(c):
            if c[j] == char:
                matches += 1
                j += 1
                break
            j += 1

    if len(q) == 0:
        return 0, candidate_sku

    ratio = matches / max(len(q), len(c))
    return int(ratio * 60), candidate_sku


def find_best_match(query_sku, documents):
    """
    From a list of search result documents, find the best matching SKU.
    Returns the best matching document or None if no good match found.
    """
    best_score = -1
    best_doc = None

    for doc in documents:
        title = doc.get("title", "")
        score, _ = sku_similarity_score(query_sku, title)

        print(
            f"  Comparing '{query_sku}' vs '{title}' → score: {score}"
        )

        if score > best_score:
            best_score = score
            best_doc = doc

    # Minimum threshold to accept a match
    MIN_SCORE = 40

    if best_score >= MIN_SCORE and best_doc:
        print(
            f"  ✅ Best match (score={best_score}): {best_doc.get('title')}"
        )
        return best_doc

    print(
        f"  ❌ No good match found (best score={best_score})"
    )
    return None

# ======================================
# FIND PRODUCT URL
# ======================================

def search_exact_sku(sku):

    payload = {
        "documentType": "public/stores/products",
        "query": str(sku),
        "paging": {
            "skip": 0,
            "limit": 12
        },
        "includeSeoHidden": False,
        "facets": {
            "clauses": [
                {
                    "aggregation": {
                        "name": "discountedPriceNumeric",
                        "aggregation": "MIN"
                    }
                },
                {
                    "aggregation": {
                        "name": "discountedPriceNumeric",
                        "aggregation": "MAX"
                    }
                },
                {
                    "term": {
                        "name": "collections",
                        "limit": 999
                    }
                }
            ]
        },
        "ordering": {
            "ordering": []
        },
        "language": "en",
        "properties": [],
        "fuzzy": True,
        "fields": [
            "description",
            "title",
            "id",
            "currency",
            "discountedPrice",
            "inStock"
        ]
    }

    data = safe_search(payload)

    if not data:
        return None

    documents = data.get("documents", [])

    if not documents:
        return None

    return find_best_match(sku, documents)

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
        f"✅ Found: {sku} → {result.get('title')}"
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