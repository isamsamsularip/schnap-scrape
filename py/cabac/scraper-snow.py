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
base_url = "https://shop.cnw.com.au"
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
        time.sleep(random.uniform(3, 7))
    return None

# ===============================
# SCRAPER PRODUK — shop.cnw.com.au
# URL produk: https://shop.cnw.com.au/p/{SKU}
# ===============================
def scrape_product(sku, title):
    """
    Scrape satu produk dari shop.cnw.com.au berdasarkan SKU.
    URL produk: https://shop.cnw.com.au/p/{SKU}
    """
    global scans, skips, na

    product_url = f"{base_url}/p/CAB{sku}N12"

    with data_lock:
        if product_url in data:
            skips += 1
            print(f"⏭️ Skips: {skips} : {product_url}")
            return
        else:
            data.append(product_url)

    print(f"🔍 Scraping: {product_url}")
    response = safe_request(product_url, headers=headers, retries=1, timeout=30)
    if not response:
        na += 1
        print(f"❌ Gagal akses {product_url} setelah 1x percobaan.")
        return

    soup = BeautifulSoup(response.text, 'html.parser')

    # ------------------------------------------------------------------
    # JUDUL
    # Selector: h1 di dalam .product-name atau <title> halaman sebagai fallback
    # ------------------------------------------------------------------
    title_el = soup.select_one("h1.product-name, h1.productName, .product-detail h1")
    if title_el:
        title_new = title_el.get_text(strip=True)
    else:
        # fallback: ambil dari <title> halaman
        page_title = soup.find("title")
        title_new = page_title.get_text(strip=True) if page_title else title

    # ------------------------------------------------------------------
    # GAMBAR
    # Contoh tag di halaman: <img src="/medias/PLC6BL1.jpg?context=..." alt="...">
    # Selector: gambar pertama di area produk (.product-image, .gallery, img[src*="/medias/"])
    # ------------------------------------------------------------------
    img = "N/A"
    img_el = (
        soup.select_one(".product-image img")
        or soup.select_one(".gallery img")
        or soup.select_one("img[src*='/medias/']")
    )
    if img_el and img_el.get("src"):
        src = img_el["src"]
        # Hapus query string (context=...) agar URL lebih bersih — opsional
        img = base_url + src if src.startswith("/") else src

    # ------------------------------------------------------------------
    # DESKRIPSI
    # Selector: <div class="description visible"> → <div class="htmlBlock">
    # ------------------------------------------------------------------
    desc = ""
    desc_block = soup.select_one("div.description .htmlBlock")
    if desc_block:
        desc = desc_block.get_text("\n", strip=True)

    # ------------------------------------------------------------------
    # SPESIFIKASI TEKNIS
    # Selector: tabel di dalam .specs (class="MultiData dataValues newProdDetails")
    # Tiap baris: <tr class="supplierProductValues"> dengan dua <td>
    # ------------------------------------------------------------------
    specs_lines = []
    specs_table = soup.select_one("table.MultiData.dataValues, table#prodDetails")
    if specs_table:
        for row in specs_table.select("tr.supplierProductValues"):
            tds = row.find_all("td")
            if len(tds) == 2:
                key = tds[0].get_text(strip=True)
                val = tds[1].get_text(strip=True)
                specs_lines.append(f"{key}: {val}")

    full_description = desc.strip()
    if specs_lines:
        full_description += "\n\nSpecifications:\n" + "\n".join(specs_lines)

    # ------------------------------------------------------------------
    # HARGA
    # Selector: elemen harga umum di CNW (sesuaikan jika perlu)
    # ------------------------------------------------------------------
    price = ""
    price_el = (
        soup.select_one(".price .value")
        or soup.select_one(".product-price .price")
        or soup.select_one("[class*='price']")
    )
    if price_el:
        price = price_el.get_text(strip=True)

    # ------------------------------------------------------------------
    # DOWNLOAD / ATTACHMENT
    # Selector: <a class="btn btn-datasheet"> di dalam .downloadContainer
    # ------------------------------------------------------------------
    attachments = []
    for dl_link in soup.select(".downloadContainer a[href]"):
        href = dl_link["href"]
        full_href = base_url + href if href.startswith("/") else href
        attachments.append(full_href)
    attachments_str = " | ".join(attachments)

    with data_lock:
        products.append({
            "title": title,
            "new_title": title_new,
            "source": product_url,
            "description": full_description,
            "images": img,
            "sku": sku,
            "osku": sku,         # CNW tidak punya SKU terpisah; pakai SKU yang sama
            "brand": "",         # ambil dari specs "Brand Name" jika ada
            "brand_id": 0,
            "price": price,
            "attachments": attachments_str,
            "sub_category": "",
            "main_category": ""
        })

        # Override brand dari spesifikasi jika tersedia
        brand_spec = next(
            (line.split(": ", 1)[1] for line in specs_lines if line.startswith("Brand Name:")),
            ""
        )
        if brand_spec:
            products[-1]["brand"] = brand_spec

        scans += 1
        print(f"✅ Berhasil scrape: {title_new} | SKU: {sku}")

# ===============================
# INSERT KE DATABASE
# ===============================
def insert_products(products):
    if not products:
        print("Tidak ada data untuk dimasukkan ke database.")
        return

    db = get_db_connection()
    cursor = db.cursor()

    # Ganti nama tabel sesuai kebutuhan
    query = """
        INSERT INTO cnw_com_au
        (title, new_title, source, description, images, sku, osku, brand, brand_id, attachments, sub_category, main_category)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        ON DUPLICATE KEY UPDATE
            title        = VALUES(title),
            new_title    = VALUES(new_title),
            source       = VALUES(source),
            description  = VALUES(description),
            images       = VALUES(images),
            sku          = VALUES(sku),
            osku         = VALUES(osku),
            brand        = VALUES(brand),
            brand_id     = VALUES(brand_id),
            attachments  = VALUES(attachments),
            sub_category = VALUES(sub_category),
            main_category = VALUES(main_category)
    """

    batch_size = 1000
    for i in range(0, len(products), batch_size):
        batch = products[i:i + batch_size]
        values = [
            (
                item["title"], item["new_title"], item["source"], item["description"],
                item["images"], item["sku"], item["osku"], item["brand"], item["brand_id"],
                item["attachments"], item.get("sub_category", ""), item.get("main_category", "")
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

    # Validasi: butuh minimal 6 kolom, kolom [4]=SKU, kolom [5]=title
    valid_links = [link for link in links if len(link) >= 6 and link[3].strip() and link[4].strip()]

    print(f"Total baris valid: {len(valid_links)} dari {len(links)} total baris")

    with ThreadPoolExecutor(max_workers=3) as executor:
        futures = [
            executor.submit(scrape_product, link[3].strip(), link[4].strip())
            for link in valid_links
        ]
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