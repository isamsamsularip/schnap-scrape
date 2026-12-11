from dotenv import load_dotenv
import requests
import mysql.connector
import time
import csv
import re
import os

# ======================================
# LOAD ENV
# ======================================

load_dotenv()

# ======================================
# CONFIG
# ======================================

BASE_URL = "https://discountlightingandfans.com.au"
PRODUCTS_JSON_URL = f"{BASE_URL}/products.json"

DB_TABLE = "3a_lighting_com"

REQUEST_DELAY = 1.0  # jeda antar page request (jaga2 anti-bot / Blockify)
PAGE_LIMIT = 250       # max yang diizinkan Shopify per page

HEADERS = {
    "accept": "application/json",
    "accept-language": "en,id;q=0.9",
    "user-agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/153.0.0.0 Safari/537.36",
    "cookie": "localization=AU; cart_currency=AUD",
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
# NORMALISASI SKU (biar "DL3082 / BK / TC" == "DL3082-BK-TC" dst)
# ======================================

def normalize(text):
    if not text:
        return ""
    return re.sub(r"[^A-Z0-9]", "", text.upper())

# ======================================
# FETCH SEMUA PRODUK DARI SHOPIFY (products.json, paginated)
# ======================================

def fetch_all_products():
    all_products = []
    page = 1

    while True:
        params = {"limit": PAGE_LIMIT, "page": page}

        try:
            resp = requests.get(
                PRODUCTS_JSON_URL,
                headers=HEADERS,
                params=params,
                timeout=30
            )
        except Exception as e:
            print(f"❌ Error fetch page {page}: {e}")
            break

        if resp.status_code != 200:
            print(f"❌ Status {resp.status_code} on page {page}, stop.")
            break

        data = resp.json()
        batch = data.get("products", [])

        if not batch:
            break

        all_products.extend(batch)
        print(f"📦 Page {page}: {len(batch)} produk (total {len(all_products)})")

        page += 1
        time.sleep(REQUEST_DELAY)

    return all_products

# ======================================
# BANGUN INDEX: normalized_sku -> {sku, handle, images, variant_id}
# ======================================

def build_sku_index(products):
    index = {}

    for p in products:
        handle = p.get("handle", "")

        # semua gambar produk (bukan cuma featured image)
        image_urls = []
        for img in p.get("images", []):
            src = img.get("src", "")
            if src:
                if src.startswith("//"):
                    src = "https:" + src
                image_urls.append(src)

        images_joined = ", ".join(image_urls)

        for v in p.get("variants", []):
            sku_raw = (v.get("sku") or "").strip()
            if not sku_raw:
                continue

            key = normalize(sku_raw)

            index[key] = {
                "sku": sku_raw,
                "handle": handle,
                "url": f"{BASE_URL}/products/{handle}",
                "images": images_joined,
            }

    print(f"🔑 Index terbentuk: {len(index)} SKU unik")
    return index

# ======================================
# MATCHING: exact dulu, fallback fuzzy contains
# ======================================

def find_match(csv_sku, sku_index):
    key = normalize(csv_sku)

    # 1. exact match
    if key in sku_index:
        return sku_index[key]

    # 2. fallback: substring match (salah satu contains yang lain)
    best = None
    best_len_diff = None

    for idx_key, data in sku_index.items():
        if key in idx_key or idx_key in key:
            diff = abs(len(key) - len(idx_key))
            if best is None or diff < best_len_diff:
                best = data
                best_len_diff = diff

    return best

# ======================================
# UPDATE DB (hanya kolom images, konfirmasi sku)
# ======================================

def update_batch(matches):
    if not matches:
        return

    db = get_db_connection()
    cursor = db.cursor()

    query = f"""
        UPDATE {DB_TABLE}
        SET images = %s
        WHERE sku = %s
  AND (images IS NULL OR images = '')
    """

    values = [(m["images"], m["csv_sku"]) for m in matches]

    cursor.executemany(query, values)
    db.commit()

    affected = cursor.rowcount
    cursor.close()
    db.close()

    print(f"✅ Update selesai, baris ke-update: {affected}")

# ======================================
# MAIN
# ======================================

if __name__ == "__main__":

    csv_path = "../assets/pre-processed.csv"

    rows = get_links_from_csv(csv_path)
    filtered_rows = [r for r in rows if len(r) >= 2]

    print(f"Total rows CSV: {len(filtered_rows)}")

    # 1. Tarik semua produk dari Shopify sekali di awal (lebih efisien
    #    daripada hit predictive-search per SKU satu-satu)
    print("\n🚀 Fetching semua produk dari discountlightingandfans.com.au ...")
    products = fetch_all_products()
    sku_index = build_sku_index(products)

    # 2. Match tiap SKU dari CSV
    matched = []
    not_found = []

    for row in filtered_rows:
        csv_sku = row[1].strip()

        result = find_match(csv_sku, sku_index)

        if result:
            print(f"✅ Match: {csv_sku} → {result['sku']} ({result['handle']})")
            matched.append({
                "csv_sku": csv_sku,
                "matched_sku": result["sku"],
                "images": result["images"],
            })
        else:
            print(f"❌ Not found: {csv_sku}")
            not_found.append(csv_sku)

    print(f"\nTotal matched : {len(matched)}")
    print(f"Total not found: {len(not_found)}")

    # 3. Update ke DB (per batch biar query nggak kepanjangan)
    BATCH_SIZE = 100
    for i in range(0, len(matched), BATCH_SIZE):
        update_batch(matched[i:i + BATCH_SIZE])

    # 4. Simpan yang nggak ketemu ke file, biar bisa dicek manual
    if not_found:
        with open("not_found_skus.csv", "w", newline="", encoding="utf-8") as f:
            writer = csv.writer(f)
            writer.writerow(["sku"])
            for s in not_found:
                writer.writerow([s])
        print(f"📝 SKU yang tidak ketemu disimpan ke not_found_skus.csv")

    execution_time = time.time() - start_time
    print("\n===================")
    print("🎉 ALL DONE")
    print(f"Time: {execution_time:.2f}s")
    print("===================")