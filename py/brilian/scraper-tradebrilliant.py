from dotenv import load_dotenv
import cloudscraper
import mysql.connector
import os
import time
from threading import Lock
import csv
import random
import json
import re
from urllib.parse import quote
from concurrent.futures import ThreadPoolExecutor, as_completed

# ===============================
# CONFIG
# ===============================
load_dotenv()
data_lock = Lock()
start_time = time.time()

scans = 0
na = 0
db_skips = 0

products = []

scraper = cloudscraper.create_scraper()

# ===============================
# DB
# ===============================
def get_db_connection():
    print("🔌 Connect DB...")
    return mysql.connector.connect(
        host=os.getenv('DB_HOST'),
        user=os.getenv('DB_USER'),
        password=os.getenv('DB_PASSWORD'),
        database=os.getenv('DB_DATABASE'),
    )

def get_existing_skus():
    print("📦 Ambil SKU dari DB...")
    conn = get_db_connection()
    cursor = conn.cursor()
    try:
        cursor.execute("SELECT sku FROM trader_com_au")
        data = {row[0].strip().upper() for row in cursor.fetchall() if row[0]}
        print(f"✅ Total SKU DB: {len(data)}")
        return data
    finally:
        cursor.close()
        conn.close()

# ===============================
# HELPER
# ===============================
def safe_request(url, retries=3):
    headers = {
        "User-Agent": "Mozilla/5.0",
        "Referer": "https://eands.net.au/"
    }

    for i in range(retries):
        try:
            print(f"🌐 Request ({i+1}): {url}")
            res = scraper.get(url, headers=headers, timeout=30)

            print(f"➡️ Status: {res.status_code}")

            if res.status_code == 200:
                return res
        except Exception as e:
            print(f"❌ Error request: {e}")

        time.sleep(random.uniform(1, 2))

    return None


def clean_sku(sku):
    cleaned = (
        sku.replace("\\/", "/")
           .replace(" ", "")
           .upper()
           .strip()
    )
    print(f"🧹 Clean SKU: {sku} → {cleaned}")
    return cleaned


def parse_response(text):
    try:
        print("🔍 Parsing JSON...")
        return json.loads(text)
    except:
        try:
            print("🔍 Parsing JSONP fallback...")
            json_str = re.search(r'\((.*)\)', text).group(1)
            return json.loads(json_str)
        except Exception as e:
            print(f"❌ Parse gagal total: {e}")
            return None

# ===============================
# SEARCH API
# ===============================
def get_product_from_api(sku):
    print(f"\n🔎 START SKU: {sku}")

    encoded_sku = quote(sku)
    print(f"🔗 Encoded SKU: {encoded_sku}")

    url = f"https://www.searchanise.com/getwidgets?api_key=5J8f3o2I9f&q={encoded_sku}&restrictBy[status]=1&restrictBy[visibility]=3|4&maxResults=3&items=true&pages=true&categories=true&suggestions=true&output=json"

    res = safe_request(url)
    if not res:
        print(f"❌ Request gagal: {sku}")
        return None

    print("📄 Raw response (first 200 chars):")
    print(res.text[:200])

    data = parse_response(res.text)
    if not data:
        print(f"❌ JSON parse gagal: {sku}")
        return None

    items = data.get("items", [])
    print(f"📦 Total items: {len(items)}")

    if not items:
        print(f"❌ Tidak ada item: {sku}")
        return None

    # cari paling cocok
    chosen = None
    for item in items:
        product_code = item.get("product_code", "").replace("\\/", "/")

        print(f"🔍 Compare: {sku} vs {product_code}")

        if sku.replace("/", "") in product_code.replace("/", ""):
            chosen = item
            print("✅ MATCH FOUND")
            break

    if not chosen:
        chosen = items[0]
        print("⚠️ Pakai fallback item pertama")

    return {
        "title": chosen.get("title"),
        "url": chosen.get("link"),
        "image": chosen.get("image_link"),
        "price": chosen.get("price"),
        "description": chosen.get("description"),
        "osku": chosen.get("product_code", "").replace("\\/", "/")
    }

# ===============================
# PROCESS SKU
# ===============================
def process_sku(sku, title):
    global scans, na

    result = get_product_from_api(sku)

    if not result:
        print(f"❌ FINAL NOT FOUND: {sku}")
        na += 1
        return

    with data_lock:
        products.append({
            "title": title,
            "new_title": result["title"],
            "source": result["url"],
            "description": result["description"],
            "images": result["image"],
            "sku": sku,
            "osku": result["osku"],
            "brand": "BRILLIANT",
            "brand_id": 99999,
            "attachments": "",
            "sub_category": "",
            "main_category": ""
        })

        scans += 1
        print(f"🎉 SUCCESS: {sku} → {result['title']}")

# ===============================
# CSV FILTER
# ===============================
def get_links_from_csv(path):
    print("📂 Baca CSV...")
    with open(path, encoding='utf-8') as f:
        reader = csv.DictReader(f)

        filtered = []
        for row in reader:
            status = row.get("Status", "").strip()

            if status == "Exists in Master List Only":
                filtered.append(row)

        print(f"✅ CSV filtered: {len(filtered)}")
        return filtered

# ===============================
# MAIN
# ===============================
if __name__ == "__main__":
    csv_path = "../assets/pre-processed-brilliant.csv"

    rows = get_links_from_csv(csv_path)

    existing = get_existing_skus()

    targets = []
    for r in rows:
        sku = clean_sku(r["Product code"])
        title = r["Description"].strip()

        if sku not in existing:
            targets.append((sku, title))
        else:
            db_skips += 1
            print(f"⏭️ Skip DB: {sku}")

    print(f"\n🚀 Akan scrape: {len(targets)} | Skip DB: {db_skips}")

    with ThreadPoolExecutor(max_workers=5) as ex:
        futures = [
            ex.submit(process_sku, sku, title)
            for sku, title in targets
        ]

        for i, f in enumerate(as_completed(futures), 1):
            try:
                f.result()
                print(f"📊 Progress {i}/{len(targets)}")
            except Exception as e:
                print("❌ Thread error:", e)

    print("\n==== DONE ====")
    print(f"Scanned: {scans}")
    print(f"Not Found: {na}")
    print(f"Skip DB: {db_skips}")
    print(f"Time: {time.time()-start_time:.2f}s")