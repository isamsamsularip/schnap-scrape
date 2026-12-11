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

# -----------------------------
# 🔧 SETUP DASAR
# -----------------------------
load_dotenv()
data_lock = Lock()
start_time = time.time()
scans = 0
skips = 0
na = 0
url = "https://trade.fdgnz.com"
products = []
data = []

headers = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                  "AppleWebKit/537.36 (KHTML, like Gecko) "
                  "Chrome/91.0.4472.124 Safari/537.36"
}

# -----------------------------
# 🗄️ DATABASE CONNECTION
# -----------------------------
def get_db_connection():
    return mysql.connector.connect(
        host=os.getenv('DB_HOST'),
        user=os.getenv('DB_USER'),
        password=os.getenv('DB_PASSWORD'),
        database=os.getenv('DB_DATABASE'),
        connection_timeout=6000
    )

def insert_products(data):
    if not data:
        print("Tidak ada data untuk dimasukkan ke database.")
        return

    db = get_db_connection()
    cursor = db.cursor()

    query = """
        INSERT INTO fdg_trade_com 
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

# -----------------------------
# 🧩 SCRAPE PRODUK DETAIL
# -----------------------------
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
        soup = BeautifulSoup(response.text, 'html.parser')
    except Exception as e:
        print(f"Gagal akses {product_url}: {e}")
        return

    # ✅ Ambil judul produk (h1)
    title_el = soup.select_one("#single-product-details h1")
    title_new = title_el.get_text(strip=True) if title_el else title

    # ✅ Ambil Stock Code (optional)
    stock_code = None
    for model_div in soup.select("div.model"):
        label = model_div.select_one(".model-label")
        if label and "Stock Code" in label.get_text():
            val = model_div.select_one(".value")
            stock_code = val.get_text(strip=True) if val else None
            break

    # ✅ Ambil kategori
    breadcrumb = soup.select(".breadcrumb a")
    main_category = breadcrumb[1].text.strip() if len(breadcrumb) > 1 else ""
    sub_category = breadcrumb[2].text.strip() if len(breadcrumb) > 2 else ""

    # ✅ Gambar utama (hindari ambil logo default)
    img_elem = soup.select_one("#single-product-photo img")
    img = None

    if img_elem:
        # ambil dari src
        src = img_elem.get("src")
        if src and "FDG-logo.png" not in src:
            img = src
        else:
            # coba atribut lain seperti xlarge atau data-zoom-image
            alt_src = img_elem.get("xlarge")
            zoom_src = img_elem.get("data-zoom-image")
            if alt_src and "FDG-logo.png" not in alt_src:
                img = alt_src
            elif zoom_src and "FDG-logo.png" not in zoom_src:
                img = zoom_src

    # fallback: cari di lokasi lain kalau masih None
    if not img:
        alt_img_elem = soup.select_one("div.photos img, .product-image-gallery img")
        if alt_img_elem:
            src = alt_img_elem.get("src")
            if src and "FDG-logo.png" not in src:
                img = src

    # kalau masih tidak ada, beri tanda "N/A"
    img = img if img else "N/A"


    # ✅ Deskripsi produk
    desc_el = soup.select_one(".field--name-field-product-long-description")
    desc = desc_el.get_text(strip=True) if desc_el else ""

    # ✅ Lampiran PDF
    pdf = [url + a["href"] for a in soup.select('a[href$=".pdf"]') if a.get("href")]

    # ✅ Data deskripsi lengkap
    description = {
        "general_description": desc,
        "sku": stock_code,
        "main-category": main_category,
        "sub-category": sub_category,
        "sku": sku
    }

    products.append({
        "title": title,
        "new_title": title_new,
        "source": product_url,
        "description": json.dumps(description, indent=4, ensure_ascii=False),
        "images": img,
        "sku": sku,
        "osku": sku[2:],
        "brand": "FDG",
        "brand_id": 11586,
        "attachments": ", ".join(pdf),
        "sub_category": sub_category,
        "main_category": main_category
    })

    scans += 1
    print(f"✅ Scanned: {scans} | {sku} | {title_new}")

# -----------------------------
# 🔍 SCRAPE HASIL PENCARIAN
# -----------------------------
def scrape_sub_category(sku, title):
    global na
    session = requests.Session()

    try:
        # ambil CSRF token dari halaman /search
        resp = session.get(f"{url}/search", headers=headers, timeout=15)
        soup = BeautifulSoup(resp.text, "html.parser")
        token_input = soup.find("input", {"name": "_csrf_token"})
        csrf_token = token_input["value"] if token_input else None

        if not csrf_token:
            print(f"❌ Tidak bisa ambil CSRF token untuk SKU {sku}")
            return

        # kirim POST dengan keyword = sku[2:]
        payload = {
            "_csrf_token": csrf_token,
            "keywords": sku[2:]
        }

        post_resp = session.post(f"{url}/search", headers=headers, data=payload, timeout=15, allow_redirects=False)

        # cek apakah ada redirect ke hasil pencarian
        if post_resp.status_code in (301, 302) and "Location" in post_resp.headers:
            search_result_url = post_resp.headers["Location"]
            if not search_result_url.startswith("http"):
                search_result_url = url + search_result_url
            print(f"✅ Redirect ditemukan untuk {sku}: {search_result_url}")
        else:
            print(f"⚠️ Tidak ada redirect (status {post_resp.status_code}) untuk {sku}")
            return

        # buka halaman hasil pencarian
        response = session.get(search_result_url, headers=headers, timeout=20)
        if response.status_code != 200:
            print(f"❌ Gagal akses {search_result_url} | Status: {response.status_code}")
            return

        soup = BeautifulSoup(response.text, "html.parser")

        # ambil link produk pertama
        product_link_tag = soup.select_one("tr[class^='product-'] a[href*='/product/']")
        if product_link_tag and product_link_tag.get("href"):
            product_url = product_link_tag["href"]
            print(f"✅ Ditemukan produk: {product_url}")
            scrape_product(product_url, sku, title)
        else:
            na += 1
            print(f"⚠️ Tidak ditemukan produk untuk SKU: {sku}")

    except Exception as e:
        print(f"❌ Error di SKU {sku}: {e}")

# -----------------------------
# 📂 LOAD DATA CSV
# -----------------------------
def get_links_from_csv():
    with open('../assets/pre-processed-fdg-price-data2.csv', encoding='utf-8') as file:
        reader = csv.reader(file)
        return list(reader)[1:]

# -----------------------------
# 🚀 MAIN PROGRAM
# -----------------------------
links = get_links_from_csv()
valid_links = [link for link in links if len(link) >= 6 and link[4].strip() and link[5].strip()]

print(f"Total baris valid: {len(valid_links)} dari {len(links)} total baris")

with ThreadPoolExecutor(max_workers=5) as executor:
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