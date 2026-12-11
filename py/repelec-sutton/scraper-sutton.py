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

# ===============================
# 🔧 SETUP DASAR
# ===============================
load_dotenv()
data_lock = Lock()
start_time = time.time()
scans = 0
skips = 0
na = 0
url = "https://www.mmem.com.au"
products = []
data = []

headers = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                  "AppleWebKit/537.36 (KHTML, like Gecko) "
                  "Chrome/91.0.4472.124 Safari/537.36"
}

# ===============================
# 🔧 DATABASE CONNECTION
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
# 🔧 INSERT DATA KE DATABASE
# ===============================
def insert_products(data):
    if not data:
        print("Tidak ada data untuk dimasukkan ke database.")
        return

    db = get_db_connection()
    cursor = db.cursor()

    query = """
        INSERT INTO mmem_sutton_com_au 
        (title, new_title, source, description, images, sku, osku, brand, brand_id, attachments, sub_category, main_category)
        VALUES {}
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
    """.format(', '.join(["(%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)" for _ in data]))

    flat_data = [item for sublist in data for item in sublist.values()]
    cursor.execute(query, flat_data)
    db.commit()
    cursor.close()
    db.close()

# ===============================
# 🔧 SCRAPE PRODUK INDIVIDUAL
# ===============================
def scrape_product(product_url, sku, title):
    global scans, skips

    with data_lock:
        if product_url in data:
            skips += 1
            print(f"Skips: {skips} : {product_url}")
            return
        else:
            data.append(product_url)

    print(f"Scraping: {product_url}")

    try:
        response = requests.get(product_url, headers=headers, timeout=20)
        if response.status_code != 200:
            print(f"Gagal akses {product_url} | Status: {response.status_code}")
            return
        soup = BeautifulSoup(response.text, 'html.parser')
    except Exception as e:
        print(f"Gagal akses {product_url}: {e}")
        return

    # Breadcrumb (Kategori)
    try:
        breadcrumb = soup.select(".breadcrumb a")
        main_category = breadcrumb[1].text.strip() if len(breadcrumb) > 1 else ""
        sub_category = breadcrumb[2].text.strip() if len(breadcrumb) > 2 else ""
    except Exception:
        main_category = ""
        sub_category = ""

    # ===============================
    # 🔍 Ambil Gambar Produk
    # ===============================
    img = ""

    # Coba ambil dari atribut href di div fotorama__stage__frame
    frame = soup.select_one(".fotorama__stage__frame.fotorama__active")
    if frame and frame.get("href"):
        img = frame["href"]

    # Kalau href kosong, ambil dari <img src="">
    if not img:
        img_tag = frame.select_one("img") if frame else soup.select_one(".fotorama__stage__frame img")
        if img_tag and img_tag.get("src"):
            img = img_tag["src"]

    # Kalau masih kosong, coba cari langsung di <img> manapun dalam gallery
    if not img:
        fallback_img = soup.select_one(".gallery-placeholder img")
        if fallback_img and fallback_img.get("src"):
            img = fallback_img["src"]


    # Deskripsi panjang
    desc_el = soup.select_one(".field--name-field-product-long-description, .product-description")
    desc = desc_el.get_text(strip=True) if desc_el else ""

    # PDF attachment
    pdf = []
    for a in soup.select('a[href$=".pdf"]'):
        href = a.get("href")
        if href:
            pdf.append(url + href)

    # Detail produk
    product_details = {}
    details_table = soup.select_one(".reference_entity_table, #product-attribute-specs-table, .specifications-table")
    title_new_el = soup.find('h1')
    title_new = title_new_el.get_text(strip=True) if title_new_el else title

    if details_table:
        for row in details_table.select("tr"):
            cells = row.select("td, th")
            if len(cells) >= 2:
                label = cells[0].get_text(strip=True)
                value = cells[1].get_text(strip=True)
                if label and value:
                    product_details[label] = value

    # Struktur JSON untuk kolom description
    description = {
        "general_description": desc,
        "details": product_details,
        "main-category": main_category,
        "sub-category": sub_category,
        "sku": sku
    }

    # Simpan hasil scrape
    products.append({
        "title": title,
        "new_title": title_new,
        "source": product_url,
        "description": json.dumps(description, indent=4, ensure_ascii=False),
        "images": img,
        "sku": sku,
        "osku": sku[3:] if len(sku) > 3 else sku,
        "brand": "SUTTON",
        "brand_id": 11486,
        "attachments": ", ".join(pdf),
        "sub_category": sub_category,
        "main_category": main_category
    })

    scans += 1
    print(f"✅ Scanned: {scans} | {sku} | {product_url}")

# ===============================
# 🔧 SCRAPE LANGSUNG DARI SKU (TANPA SEARCH)
# ===============================
def scrape_sub_category(sku, title):
    global na

    product_url = f"{url}/{sku.lower()}" # langsung format URL
    print(f"🔗 Coba akses langsung: {product_url}")

    try:
        response = requests.get(product_url, headers=headers, timeout=20)
        if response.status_code == 200:
            scrape_product(product_url, sku, title)
        else:
            na += 1
            print(f"Gagal akses {product_url} | Status: {response.status_code}")
    except Exception as e:
        na += 1
        print(f"Error akses {product_url}: {e}")

# ===============================
# 🔧 BACA DATA CSV
# ===============================
def get_links_from_csv():
    with open('../assets/pre-processed-sutton-price-data.csv', encoding='utf-8') as file:
        reader = csv.reader(file)
        return list(reader)[1:]  # skip header

links = get_links_from_csv()
valid_links = [link for link in links if len(link) >= 6 and link[4].strip() and link[5].strip()]

print(f"Total baris valid: {len(valid_links)} dari {len(links)} total baris")

# ===============================
# 🚀 EKSEKUSI MULTITHREAD SCRAPING
# ===============================
with ThreadPoolExecutor(max_workers=5) as executor:
    futures = [
        executor.submit(scrape_sub_category, link[4].strip(), link[5].strip())
        for link in valid_links
    ]
    for future in as_completed(futures):
        future.result()

# ===============================
# 💾 SIMPAN KE DATABASE
# ===============================
insert_products(products)

# ===============================
# 📊 HASIL AKHIR
# ===============================
execution_time = time.time() - start_time
print("\n===============================")
print("Scraping complete!")
print(f"Time taken: {execution_time:.2f} seconds")
print(f"Scans: {scans}")
print(f"Skips: {skips}")
print(f"Not Found: {na}")
print("===============================\n")
