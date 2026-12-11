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
db_skips = 0  # Tambahkan counter untuk skip karena sudah ada di DB
base_url = "https://www.gsme.com.au"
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
# FUNGSI BARU: CEK SKU YANG SUDAH ADA DI DATABASE
# ===============================
def get_existing_skus():
    """Ambil semua SKU yang sudah ada di tabel trader_com_au"""
    print("🔍 Mengecek SKU yang sudah ada di database...")
    conn = get_db_connection()
    cursor = conn.cursor()
    
    try:
        cursor.execute("SELECT sku FROM trader_com_au")
        existing_skus = {row[0].strip() for row in cursor.fetchall() if row[0]}
        print(f"✅ Ditemukan {len(existing_skus)} SKU yang sudah ada di database")
        return existing_skus
    except Exception as e:
        print(f"❌ Error saat mengambil SKU dari database: {e}")
        return set()
    finally:
        cursor.close()
        conn.close()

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
        time.sleep(random.uniform(3, 7))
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
    title_el = soup.select_one(".prod_info h1, h1.product-title")
    title_new = title_el.get_text(strip=True) if title_el else (product_name or title)

    # Ambil SKU
    sku_el = soup.select_one(".prod_info .sku-display, .sku, .product_meta .sku")
    osku = None
    if sku_el:
        osku_text = sku_el.get_text(strip=True)
        osku = osku_text.replace("SKU:", "").replace("SKU", "").strip()

    # Ambil gambar
    if image_url:
        img = image_url
    else:
        img_elem = soup.select_one('.add-to-wishlist-button[data-img], .product_image')
        if img_elem and img_elem.get("data-img"):
            img = base_url + img_elem["data-img"]
        else:
            img_tag = soup.select_one(".prod_info img, .product-image img")
            if img_tag and img_tag.get("src"):
                src = img_tag["src"]
                img = base_url + src if src.startswith("/") else src
            else:
                img = "N/A"

    # Ambil deskripsi dan spesifikasi
    desc = ""
    specs = ""

    # tab deskripsi
    desc_tab = soup.select_one('#tab-description, .woocommerce-Tabs-panel--description, .tab-pane#description, .product-description')
    if desc_tab:
        desc = desc_tab.get_text("\n", strip=True)

    # tab spesifikasi
    spec_tab = soup.select_one('#tab-specifications, .woocommerce-Tabs-panel--additional_information, .tab-pane#specifications, .product-specifications')
    if spec_tab:
        specs = spec_tab.get_text("\n", strip=True)

    full_description = desc.strip()
    if specs:
        full_description += "\n\nSpecifications:\n" + specs.strip()

    # Ambil harga
    price_el = soup.select_one(".price_main .new_price, .price, .product-price, .woocommerce-Price-amount")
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
            "brand": "GSME",
            "brand_id": 11162,
            "price": price,
            "attachments": "",
            "sub_category": "",
            "main_category": ""
        })

        scans += 1
        print(f"✅ Berhasil scrape: {title_new} | SKU: {osku or sku}")

# ===============================
# SCRAPER SUB CATEGORY (PENCARIAN SKU)
# ===============================
def scrape_sub_category(sku, title):
    global na
    
    # PERBAIKAN: URL pencarian yang benar
    search_url = f"https://www.gsme.com.au/search?keywords={sku}"
    
    response = safe_request(search_url, headers=headers, retries=3, timeout=25)
    if not response:
        print(f"⚠️ Error di SKU {sku}: gagal akses halaman pencarian.")
        return

    soup = BeautifulSoup(response.text, 'html.parser')
    
    # PERBAIKAN: Cari product_list_item sesuai dengan struktur HTML yang Anda berikan
    products_html = soup.select('li.product_list_item')
    
    found = False
    for product in products_html:
        # PERBAIKAN: Ambil product_title sesuai dengan HTML
        product_title_el = product.select_one('p.product_title')
        if product_title_el:
            product_sku = product_title_el.get_text(strip=True).upper()
            
            # PERBAIKAN: Bandingkan dengan SKU yang dicari
            if product_sku == sku.upper():
                # PERBAIKAN: Ambil URL produk dengan benar
                a_tag = product.select_one('a[href^="/products/"]')
                if a_tag:
                    product_url = "https://www.gsme.com.au" + a_tag['href']
                    
                    # Ambil image URL
                    img_tag = product.select_one('img.product_image')
                    if img_tag and img_tag.get('src'):
                        image_url = img_tag['src']
                        # Pastikan URL lengkap
                        if not image_url.startswith('http'):
                            if image_url.startswith('/'):
                                image_url = "https://www.gsme.com.au" + image_url
                            else:
                                image_url = "https://www.gsme.com.au/" + image_url
                    else:
                        image_url = None
                    
                    # Ambil kategori
                    category_el = product.select_one('p.category')
                    category = category_el.get_text(strip=True) if category_el else ""
                    
                    print(f"✅ Ditemukan produk untuk SKU {sku}: {product_url}")
                    
                    # PERBAIKAN: Panggil scrape_product dengan parameter yang benar
                    scrape_product(product_url, sku, title, image_url=image_url)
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
        INSERT INTO trader_com_au 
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

# ===============================
# MAIN EXECUTION
# ===============================
if __name__ == "__main__":
    csv_path = "../assets/pre-processed-trader-price-data.csv"
    links = get_links_from_csv(csv_path)
    valid_links = [link for link in links if len(link) >= 6 and link[2].strip() and link[3].strip()]

    print(f"Total baris valid: {len(valid_links)} dari {len(links)} total baris")
    
    # 1. Ambil SKU yang sudah ada di database
    existing_skus = get_existing_skus()
    
    # 2. Filter hanya SKU yang belum ada di database
    links_to_scrape = []
    for link in valid_links:
        sku = link[2].strip()
        if sku not in existing_skus:
            links_to_scrape.append(link)
        else:
            db_skips += 1
            print(f"⏭️ Skip (sudah di DB): {sku}")

    print(f"\n📊 STATISTIK:")
    print(f"  - Total SKU valid: {len(valid_links)}")
    print(f"  - Sudah ada di database: {len(existing_skus)}")
    print(f"  - Akan discrape: {len(links_to_scrape)}")
    print(f"  - Skip (sudah ada): {db_skips}\n")

    # 3. Jalankan scraping hanya untuk SKU yang belum ada
    if links_to_scrape:
        with ThreadPoolExecutor(max_workers=3) as executor:
            futures = [executor.submit(scrape_sub_category, link[2].strip(), link[3].strip()) 
                      for link in links_to_scrape]
            
            for i, future in enumerate(as_completed(futures), 1):
                try:
                    future.result()
                    print(f"📊 Progress: {i}/{len(links_to_scrape)} selesai")
                except Exception as e:
                    print(f"⚠️ Error pada thread: {e}")
    else:
        print("✅ Semua SKU sudah ada di database. Tidak ada yang perlu discrape.")

    # 4. Insert hasil scraping ke database
    insert_products(products)

    execution_time = time.time() - start_time
    print("\n" + "="*50)
    print("SCRAPING COMPLETE!")
    print("="*50)
    print(f"⏱️  Waktu eksekusi: {execution_time:.2f} detik")
    print(f"🔍 Total discan: {scans}")
    print(f"⏭️  Skip (duplikat URL): {skips}")
    print(f"⏭️  Skip (sudah di DB): {db_skips}")
    print(f"❌ Tidak ditemukan: {na}")
    print("="*50)