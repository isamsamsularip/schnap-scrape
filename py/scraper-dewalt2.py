from dotenv import load_dotenv
import requests
import json
import mysql.connector
from bs4 import BeautifulSoup
from concurrent.futures import ThreadPoolExecutor, as_completed
import os
import time
from threading import Lock
import re
import csv

# ============================================================
# SETUP DASAR
# ============================================================
load_dotenv()
data_lock = Lock()
start_time = time.time()
scans = 0
skips = 0
na = 0
sna = 0
url = "https://www.repelec.com.au"
headers = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                  "AppleWebKit/537.36 (KHTML, like Gecko) "
                  "Chrome/91.0.4472.124 Safari/537.36"
}
products = []
data = []

# ============================================================
# KONEKSI DATABASE
# ============================================================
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
        print("⚠️ Tidak ada data untuk dimasukkan ke database.")
        return

    db = get_db_connection()
    cursor = db.cursor()

    query = """
        INSERT INTO fantech_com_au 
        (title, source, description, images, sku, brand, brand_id, attachments, sub_category, main_category)
        VALUES {}
        ON DUPLICATE KEY UPDATE
            title = VALUES(title),
            source = VALUES(source),
            description = VALUES(description),
            images = VALUES(images),
            sku = VALUES(sku),
            brand = VALUES(brand),
            brand_id = VALUES(brand_id),
            attachments = VALUES(attachments),
            sub_category = VALUES(sub_category),
            main_category = VALUES(main_category)
    """.format(', '.join(["(%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)" for _ in data]))

    flat_data = [item for sublist in data for item in sublist.values()]
    cursor.execute(query, flat_data)

    db.commit()
    cursor.close()
    db.close()

# ============================================================
# SCRAPE PRODUK
# ============================================================
def scrape_product(product_url, sku, title):
    with data_lock:
        if product_url in data:
            global skips
            skips += 1
            print(f"⏩ Skips: {skips} : {product_url}")
            return
        else:
            data.append(product_url)

    response = requests.get(product_url, headers=headers)
    soup = BeautifulSoup(response.text, 'html.parser')

    try:
        sub_category = (soup.select_one('.PageTitle').text.split("–"))[0].strip()
        main_category = (soup.select_one('.anchor_head').text.strip().split("  "))[1]
    except Exception:
        sub_category = ""
        main_category = ""

    img_el = soup.select_one('img#image-main')

    if img_el:
        img = img_el.get('src')
    else:
        img = ""


    curve = soup.select_one('h2~img')
    curve = url + curve.get("src") if curve else ""

    desc = '. '.join([row.text.strip() for row in soup.select('.RangeRow')])
    desc = re.sub(r'\n{2,}', '\n', desc)
    desc = re.sub(r'\n', '. ', desc)
    desc = re.sub(r' {2,}', ' ', desc)

    pdf = []
    for a in soup.select('.TopIcons a'):
        href = a.get("href", "")
        if "pdf" in href:
            en = a.get("title", "").replace("Download ", "")
            pdf.append(href + f"#{{[en]:{en}}}")

    details_table = soup.select_one("#product-attribute-specs-table")
    product_details = {}

    if details_table:
        for row in details_table.select("tr"):
            label = row.select_one("th.label")
            value = row.select_one("td.data")
            if label and value:
                label_text = label.get_text(strip=True)
                value_text = value.get_text(strip=True)
                product_details[label_text] = value_text

    description = {
        "description": desc,
        "main-category": main_category,
        "sub-category": sub_category,
        "sku": sku,
        "curve": curve
    }

    products.append({
        "title": title,
        "source": product_url,
        "description": json.dumps(product_details, indent=4, ensure_ascii=False),
        "images": img,
        "sku": sku,
        "brand": 'dewalt',
        "brand_id": 11112,
        "attachments": ', '.join(pdf),
        "sub_category": sub_category,
        "main_category": main_category
    })

    global scans
    scans += 1
    print(f"Scans: {scans} : {product_url}")

def scrape_sub_category(sku, title):
    try:
        response = requests.get(
            f"https://www.repelec.com.au/searchautocomplete/ajax/get/?q={sku}",
            headers=headers, timeout=15
        )

        if response.status_code != 200:
            print(f"Gagal akses: {sku} | Status: {response.status_code}")
            return

        try:
            data_json = json.loads(response.text)
            html_content = data_json.get("items", "")
        except json.JSONDecodeError:
            print(f"Bukan JSON valid untuk SKU: {sku}")
            return

        soup = BeautifulSoup(html_content, "html.parser")
        li = soup.select_one("li[data-url]")

        if li:
            product_url = li["data-url"]
            print(f"🔗 Ditemukan URL: {product_url}")
            scrape_product(product_url, sku, title)
        else:
            global na
            na += 1
            print(f"Tidak ditemukan produk untuk SKU: {sku}")

    except Exception as e:
        print(f"Error di SKU {sku}: {e}")

def get_links_from_csv():
    with open('./assets/pre-processed-dewalt-price-data2.csv', encoding='utf-8') as file:
        reader = csv.reader(file)
        return list(reader)[1:]  
links = get_links_from_csv()

valid_links = [link for link in links if len(link) >= 6 and link[4].strip() and link[5].strip()]

print(f"📦 Total baris valid: {len(valid_links)} dari {len(links)} total baris")

with ThreadPoolExecutor(max_workers=5) as executor:
    futures = [
        executor.submit(scrape_sub_category, link[4].strip(), link[5].strip())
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
