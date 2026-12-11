from dotenv import load_dotenv
import requests
import json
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
url = "https://majortech.com.au/"
products = []
data = []

headers = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                  "AppleWebKit/537.36 (KHTML, like Gecko) "
                  "Chrome/91.0.4472.124 Safari/537.36"
}

# ===============================
# KONEKSI DATABASE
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
# REQUEST DENGAN RETRY
# ===============================
def safe_request(url, headers=None, retries=3, timeout=30):
    for attempt in range(retries):
        try:
            resp = requests.get(url, headers=headers, timeout=timeout)
            if resp.status_code == 200:
                return resp
            else:
                print(f"⚠️ Status {resp.status_code} untuk {url}")
        except Exception as e:
            print(f"⚠️ Gagal akses ({attempt+1}/{retries}): {e}")
        time.sleep(random.uniform(3, 7))  # jeda acak biar server gak ngeblok
    return None

# ===============================
# SCRAPER PRODUK
# ===============================
def scrape_product(product_url, sku, title, image_url=None, product_name=None):
    global scans, skips

    with data_lock:
        if product_url in data:
            skips += 1
            print(f"⏭️ Skips: {skips} : {product_url}")
            return
        else:
            data.append(product_url)

    print(f"🔍 Scraping: {product_url}")
    response = safe_request(product_url, headers=headers, retries=3, timeout=30)
    if not response:
        print(f"❌ Gagal akses {product_url} setelah 3x percobaan.")
        return

    soup = BeautifulSoup(response.text, 'html.parser')

    # Ambil judul
    title_el = soup.select_one(".prod_info h1")
    title_new = title_el.get_text(strip=True) if title_el else (product_name or title)

    # Ambil SKU
    sku_el = soup.select_one(".prod_info .sku-display")
    osku = None
    if sku_el:
        osku_text = sku_el.get_text(strip=True)
        osku = osku_text.replace("SKU:", "").strip()

    # Ambil gambar
    if image_url:
        img = image_url
    else:
        img_elem = soup.select_one('.add-to-wishlist-button[data-img]')
        if img_elem and img_elem.get("data-img"):
            img = url + img_elem["data-img"]
        else:
            img_tag = soup.select_one(".prod_info img")
            if img_tag and img_tag.get("src"):
                src = img_tag["src"]
                img = url + src if src.startswith("/") else src
            else:
                img = "N/A"

    # Ambil deskripsi dan spesifikasi
    desc = ""
    specs = ""

    # tab deskripsi
    desc_tab = soup.select_one('#tab-description, .woocommerce-Tabs-panel--description, .tab-pane#description')
    if desc_tab:
        desc = desc_tab.get_text("\n", strip=True)

    # tab spesifikasi
    spec_tab = soup.select_one('#tab-specifications, .woocommerce-Tabs-panel--additional_information, .tab-pane#specifications')
    if spec_tab:
        specs = spec_tab.get_text("\n", strip=True)

    full_description = desc.strip()
    if specs:
        full_description += "\n\nSpecifications:\n" + specs.strip()

    # Ambil harga
    price_el = soup.select_one(".price_main .new_price")
    price = price_el.get_text(strip=True) if price_el else ""

    with data_lock:
        products.append({
            "title": title,
            "new_title": title_new,
            "source": product_url,
            "description": full_description,
            "images": img,
            "sku": sku,
            "osku": osku or sku,
            "brand": "Majortech",
            "brand_id": 11162,
            "price": price,
            "attachments": "",
            "sub_category": "",
            "main_category": ""
        })

        scans += 1
        print(f"✅ Berhasil scrape: {title_new} | SKU: {osku or sku}")

# ===============================
# SCRAPER SUB CATEGORY
# ===============================
def scrape_sub_category(sku, title):
    global na
    search_url = f"https://majortech.com.au/site/searching?s={sku}"
    response = safe_request(search_url, headers=headers, retries=3, timeout=25)
    if not response:
        print(f"⚠️ Error di SKU {sku}: gagal akses halaman pencarian.")
        return

    soup = BeautifulSoup(response.text, 'html.parser')
    products_html = soup.select('div.grid_item')

    found = False
    for product in products_html:
        sku_span = product.select_one('span:-soup-contains("SKU:")')
        if sku_span:
            sku_text = sku_span.get_text(strip=True).replace("SKU:", "").strip()
            if sku_text.upper() == sku.upper():
                a_tag = product.select_one('a[href^="/product/"]')
                if a_tag:
                    product_url = "https://majortech.com.au" + a_tag['href']
                    product_name = product.select_one('h3').get_text(strip=True)
                    img_tag = product.select_one('img')
                    image_url = "https://majortech.com.au" + img_tag['src'] if img_tag else None
                    print(f"🔗 Ditemukan produk untuk SKU {sku}: {product_url}")
                    scrape_product(product_url, sku, title, image_url=image_url, product_name=product_name)
                    found = True
                    break

    if not found:
        na += 1
        print(f"❌ Tidak ditemukan produk untuk SKU: {sku}")

# ===============================
# INSERT KE DATABASE
# ===============================
def insert_products(products):
    if not products:
        print("Tidak ada data untuk dimasukkan ke database.")
        return

    db = get_db_connection()
    cursor = db.cursor()

    query = """
        INSERT INTO majortech_com_au2 
        (title, new_title, source, description, images, sku, osku, brand, brand_id, attachments, sub_category, main_category)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        ON DUPLICATE KEY UPDATE
            title = VALUES(title),
            new_title = VALUES(new_title),
            source = VALUES(source),
            description = VALUES(description),
            images = VALUES(images),
            sku = VALUES(sku),
            osku = VALUES(osku),
            brand = VALUES(brand),
            brand_id = VALUES(brand_id),
            attachments = VALUES(attachments),
            sub_category = VALUES(sub_category),
            main_category = VALUES(main_category)
    """

    batch_size = 1000
    for i in range(0, len(products), batch_size):
        batch = products[i:i + batch_size]
        values = [
            (
                item["title"], item["new_title"], item["source"], item["description"], item["images"],
                item["sku"], item["osku"], item["brand"], item["brand_id"], item["attachments"],
                item.get("sub_category", ""), item.get("main_category", "")
            )
            for item in batch
        ]
        cursor.executemany(query, values)
        db.commit()
        print(f"✅ Inserted batch {i // batch_size + 1} ({len(batch)} records)")

    cursor.close()
    db.close()
    print("✅ Semua data berhasil diinsert!")

# ===============================
# BACA CSV DAN EKSEKUSI
# ===============================
def get_links_from_csv(path):
    with open(path, encoding='utf-8') as file:
        reader = csv.reader(file)
        return list(reader)[1:]  # skip header

if __name__ == "__main__":
    csv_path = "../assets/pre-processed-major-price-data.csv"
    links = get_links_from_csv(csv_path)
    valid_links = [link for link in links if len(link) >= 6 and link[4].strip() and link[5].strip()]

    print(f"Total baris valid: {len(valid_links)} dari {len(links)} total baris")

    with ThreadPoolExecutor(max_workers=3) as executor:  # turunkan worker biar lebih stabil
        futures = [executor.submit(scrape_sub_category, link[4].strip(), link[5].strip()) for link in valid_links]
        for future in as_completed(futures):
            future.result()

    insert_products(products)

    execution_time = time.time() - start_time
    print("\n===============================")
    print("Scraping complete!")
    print(f"Time taken: {execution_time:.2f} seconds")
    print(f"Scans: {scans}")
    print(f"Skips: {skips}")
    print(f"Not Found: {na}")
    print("===============================\n")
