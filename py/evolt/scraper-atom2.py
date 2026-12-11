from dotenv import load_dotenv
import requests
import mysql.connector
from bs4 import BeautifulSoup
from concurrent.futures import ThreadPoolExecutor, as_completed
import os, time, csv, random

# ===============================
# KONFIGURASI
# ===============================
load_dotenv()
start_time = time.time()

headers = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                  "AppleWebKit/537.36 (KHTML, like Gecko) "
                  "Chrome/91.0.4472.124 Safari/537.36"
}

# ===============================
# DB CONNECTION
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
def safe_request(url, headers=None, retries=3, timeout=30):
    for attempt in range(retries):
        try:
            resp = requests.get(url, headers=headers, timeout=timeout)
            if resp.status_code == 200:
                return resp
            else:
                print(f"⚠️ Status {resp.status_code} → {url}")
        except Exception as e:
            print(f"⚠️ Gagal akses ({attempt+1}/{retries}) → {e}")
        time.sleep(random.uniform(2, 5))
    return None

# ===============================
# UPDATE IMAGE BY SKU
# ===============================
def update_image_by_sku(sku, image_url, product_url): 
    db = get_db_connection()
    cursor = db.cursor()

    query = """
        UPDATE atomlighting_com_au_variants
        SET image_url = %s,
            product_url = %s
        WHERE sku = %s
    """

    cursor.execute(query, (image_url, product_url, sku))
    db.commit()

    cursor.close()
    db.close()

    print(f"✅ UPDATE SUCCESS → SKU: {sku} | IMG: {image_url} | URL: {product_url}")


# ===============================
# SCRAPE IMAGE BY SKU ONLY
# ===============================
def scrape_sub_category(sku):
    sku_clean = sku.split("/")[0].strip()

    # FIX → pakai f-string
    product_url = f"https://atomlighting.com.au/product/{sku_clean}"

    # request halaman produk
    response = safe_request(product_url, headers=headers)
    if not response:
        print(f"❌ Gagal akses halaman → {product_url}")
        return

    soup = BeautifulSoup(response.text, "html.parser")

    # cari gambar utama
    img_tag = soup.select_one(".prod_info img, img.wp-post-image")

    if not img_tag or not img_tag.get("src"):
        print(f"⚠️ NO IMAGE FOUND → {sku_clean}")
        return

    image_url = img_tag["src"]

    # update DB
    update_image_by_sku(sku_clean, image_url, product_url)

# ===============================
# READ CSV
# ===============================
def get_links_from_csv(path):
    with open(path, encoding='utf-8') as f:
        reader = csv.reader(f)
        return list(reader)[1:]  # skip header

def clean_sku(sku):
    sku = sku.strip()
    return sku.split("/")[0] if "/" in sku else sku

# ===============================
# MAIN PROCESS
# ===============================
if __name__ == "__main__":
    csv_path = "../assets/pre-processed-evolt-price-data.csv"
    links = get_links_from_csv(csv_path)

    seen = set()
    sku_clean_ordered = []

    for l in links:
        if len(l) >= 6 and l[4].strip():
            sku_clean = clean_sku(l[4])
            if sku_clean not in seen:
                seen.add(sku_clean)
                sku_clean_ordered.append(sku_clean)

    print(f"Total SKU unik: {len(sku_clean_ordered)}")

    with ThreadPoolExecutor(max_workers=5) as executor:
        futures = [executor.submit(scrape_sub_category, sku) for sku in sku_clean_ordered]
        for f in as_completed(futures):
            f.result()

    execution_time = time.time() - start_time

    print("\n===============================")
    print("Finished Updating Images!")
    print(f"Time taken: {execution_time:.2f} seconds")
    print("===============================\n")
