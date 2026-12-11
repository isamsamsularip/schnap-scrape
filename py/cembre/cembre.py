from dotenv import load_dotenv
import requests
import mysql.connector
from concurrent.futures import ThreadPoolExecutor, as_completed
from urllib.parse import unquote
import threading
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

TABLE_NAME = "cabac_new"   # <-- sesuaikan dengan nama tabel kamu

BASE_URL = "https://www.cembre.com"
HOME_URL = f"{BASE_URL}/en"
SEARCH_API_URL = f"{BASE_URL}/en/search"

# Header buat buka homepage (dapetin cookie session + XSRF-TOKEN)
PAGE_HEADERS = {
    "accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "accept-language": "en,id;q=0.9",
    "cache-control": "no-cache",
    "pragma": "no-cache",
    "user-agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/153.0.0.0 Safari/537.36",
}

# Header buat request search (sesuai curl)
SEARCH_HEADERS = {
    "accept": "application/json, text/plain, */*",
    "accept-language": "en,id;q=0.9",
    "cache-control": "no-cache",
    "pragma": "no-cache",
    "priority": "u=1, i",
    "referer": HOME_URL,
    "sec-ch-ua": '"Google Chrome";v="153", "Not_A Brand";v="8", "Chromium";v="153"',
    "sec-ch-ua-mobile": "?0",
    "sec-ch-ua-platform": '"Windows"',
    "sec-fetch-dest": "empty",
    "sec-fetch-mode": "cors",
    "sec-fetch-site": "same-origin",
    "user-agent": PAGE_HEADERS["user-agent"],
    "x-requested-with": "XMLHttpRequest",
}

# Opsional: kalau homepage GET aja belum cukup (mis. kena proteksi),
# taruh cookie hasil copy dari browser di .env -> CEMBRE_COOKIE="a=b; c=d"
EXTRA_COOKIE = os.getenv("CEMBRE_COOKIE", "")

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
        WHERE images is null and brand ='CEMBRE' and LOWER(sku) IN ({placeholders})
    """

    cursor.execute(query, tuple(sku_list))

    results = cursor.fetchall()

    cursor.close()
    db.close()

    return set(r[0].strip().lower() for r in results)

# ======================================
# UPDATE images (bukan insert row baru)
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
# SESSION (per-thread, cookie + XSRF token diambil otomatis)
# ======================================

_thread_local = threading.local()


def create_session():
    """
    Buka homepage dulu supaya server ngasih cookie
    (_locale, _country_group_id, XSRF-TOKEN, cembre_session),
    lalu XSRF-TOKEN dipakai buat header x-xsrf-token (Laravel style).
    """
    session = requests.Session()

    if EXTRA_COOKIE:
        session.headers["cookie"] = EXTRA_COOKIE

    session.get(HOME_URL, headers=PAGE_HEADERS, timeout=30)

    xsrf = session.cookies.get("XSRF-TOKEN")

    if xsrf:
        # cookie-nya URL-encoded, header harus versi decoded
        session.headers["x-xsrf-token"] = unquote(xsrf)

    return session


def get_session(force_new=False):
    if force_new or not hasattr(_thread_local, "session"):
        _thread_local.session = create_session()
    return _thread_local.session

# ======================================
# SAFE GET (retry buat request ke Cembre search)
# ======================================

def safe_get(sku, retries=3):

    for attempt in range(retries):

        try:

            session = get_session()

            response = session.get(
                SEARCH_API_URL,
                params={"search": sku},
                headers=SEARCH_HEADERS,
                timeout=30
            )

            if response.status_code == 200:
                return response

            if response.status_code == 404:
                return None

            # 419 = CSRF/session expired, 403 = kemungkinan cookie ditolak
            if response.status_code in (419, 403):
                print(f"Status {response.status_code} - refresh session ({sku})")
                get_session(force_new=True)

            elif response.status_code == 429:
                print(f"Status 429 - rate limited, tunggu dulu ({sku})")
                time.sleep(10)

            else:
                print(f"Status Code: {response.status_code} - {sku}")

        except Exception as e:
            print(f"Retry {attempt+1}/{retries} ({sku}): {e}")
            try:
                get_session(force_new=True)
            except Exception:
                pass

        time.sleep(2)

    return None

# ======================================
# SEARCH PRODUCT (cari sku, ambil image kalau code-nya persis sama)
# ======================================

def scrape_product(sku_lower):

    response = safe_get(sku_lower)

    if not response:
        print(f"❌ Request Failed: {sku_lower}")
        return None

    try:
        data = response.json()
    except Exception as e:
        print(f"❌ JSON Parse Error: {sku_lower} - {e}")
        return None

    products = data.get("products") or {}
    items = products.get("items") or []
    if not isinstance(products, dict):
        items = []

    if not items:
        print(f"❌ No Products Found: {sku_lower}")
        return None

    # cari item yang code-nya persis sama (biar KIT-HT51-1 ga ke-match sama HT51)
    matched_item = None

    for item in items:
        item_code = str(item.get("code") or "").strip().lower()
        if item_code == sku_lower:
            matched_item = item
            break

    if not matched_item:
        print(f"❌ SKU Not Matched In Results: {sku_lower}")
        return None

    image_url = matched_item.get("image")

    if not image_url:
        print(f"❌ image Empty: {sku_lower}")
        return None

    print(f"✅ Found: {sku_lower}")

    return {
        "sku": sku_lower,
        "images": image_url
    }

# ======================================
# PROCESS SKU
# ======================================

def process_sku(sku_raw):

    sku_lower = sku_raw.strip().lower()

    return scrape_product(sku_lower)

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
            row[1].strip().lower()
            for row in batch_rows
        ]

        print(f"\n🚀 Processing Batch {i//BATCH_SIZE+1}")

        matching_skus = get_matching_skus(sku_list)

        rows_to_process = [
            row
            for row in batch_rows
            if row[1].strip().lower() in matching_skus
        ]

        print(f"Skip (sku tidak ada di tabel / images sudah terisi): {len(sku_list) - len(rows_to_process)}")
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