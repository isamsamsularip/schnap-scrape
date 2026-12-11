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

# =========================
# Inisialisasi dan setup
# =========================
load_dotenv()
data_lock = Lock()
start_time = time.time()
scans = 0
skips = 0
na = 0
url = "https://www.sick.com/"
products = []
data = []

BATCH_SIZE = 100  # insert setiap 100 data

headers = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                  "AppleWebKit/537.36 (KHTML, like Gecko) "
                  "Chrome/91.0.4472.124 Safari/537.36"
}

# =========================
# Fungsi koneksi database
# =========================
def get_db_connection():
    return mysql.connector.connect(
        host=os.getenv('DB_HOST'),
        user=os.getenv('DB_USER'),
        password=os.getenv('DB_PASSWORD'),
        database=os.getenv('DB_DATABASE'),
        connection_timeout=6000
    )

# =========================
# Ambil SKU existing dari DB
# =========================
def get_existing_skus():
    db = get_db_connection()
    cursor = db.cursor()
    cursor.execute("SELECT sku FROM sick_sams")
    skus = {row[0].strip() for row in cursor.fetchall() if row[0]}
    cursor.close()
    db.close()
    print(f"📦 SKU existing di DB: {len(skus)}")
    return skus

# =========================
# Fungsi insert/update DB
# =========================
def insert_products(data):
    if not data:
        return

    db = get_db_connection()
    cursor = db.cursor()

    query = """
        INSERT INTO sick_sams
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

    values = [
        (
            item["title"],
            item["new_title"],
            item["source"],
            item["description"],
            item["images"],
            item["sku"],
            item["osku"],
            item["brand"],
            item["brand_id"],
            item["attachments"],
            item.get("sub_category", ""),
            item.get("main_category", "")
        )
        for item in data
    ]

    cursor.executemany(query, values)
    db.commit()

    print(f"🚀 Insert {len(values)} records ke DB")

    cursor.close()
    db.close()

# =========================
# Flush batch insert otomatis
# =========================
def safe_insert_batch():
    global products
    if len(products) >= BATCH_SIZE:
        print(f"\n⚡ Trigger batch insert! ({len(products)} items)")
        insert_products(products)
        products = []
        print("😴 Sleep 5 detik biar aman...")
        time.sleep(5)

# =========================
# Ambil TechData API
# =========================
def scrape_techdata(sku, product_number):
    techdata_url = f"https://www.sick.com/api/fact-finder/records/enSG-sick?productNumber={product_number}"
    try:
        resp = requests.get(techdata_url, headers=headers, timeout=15)
        resp.raise_for_status()
        records = resp.json().get("records", [])
        if not records:
            return {}

        techdata_raw = records[0].get("TechData", "[]")
        techdata_list = json.loads(techdata_raw)

        product_details = {}
        for section in techdata_list:
            title = section.get("Title", "")
            value_html = section.get("Value", "")
            soup = BeautifulSoup(value_html, "html.parser")
            table_data = {}
            for row in soup.select("tr"):
                cols = row.select("td")
                if len(cols) >= 2:
                    key = cols[0].get_text(strip=True)
                    value = cols[1].get_text(" ", strip=True)
                    table_data[key] = value
            if title:
                product_details[title] = table_data

        return product_details

    except Exception:
        return {}

# =========================
# Scrape produk detail
# =========================
def scrape_product(product_url, sku, title, image_url=None, product_name=None):
    global scans, skips, products

    with data_lock:
        if product_url in data:
            skips += 1
            return
        else:
            data.append(product_url)

    try:
        response = requests.get(product_url, headers=headers, timeout=20)
        soup = BeautifulSoup(response.text, 'html.parser')
    except:
        return

    main_category = ""
    sub_category = ""

    category_text = soup.select_one("ui-headline .category")
    if category_text:
        category_text = category_text.get_text(strip=True)
        if ":" in category_text:
            parts = [p.strip() for p in category_text.split(":", 1)]
            main_category = parts[0]
            sub_category = parts[1]
        else:
            main_category = category_text

    img = image_url or ""
    if not img:
        for tag in soup.find_all(["img", "source"]):
            src = tag.get("src") or tag.get("data-src") or tag.get("srcset") or ""
            if "cdn.sick.com/media/" in src:
                img = src.split()[0]
                break

    desc_el = soup.select_one(".field--name-field-product-long-description")
    desc = desc_el.get_text(strip=True) if desc_el else ""

    pdf = []
    for a in soup.select('a[href$=".pdf"]'):
        href = a.get("href")
        if href:
            full_href = href if href.startswith("http") else url + href
            pdf.append(full_href)

    product_number = product_url.rstrip("/").split("/")[-1]
    product_details = scrape_techdata(sku, product_number)

    description = {
        "general_description": desc,
        "details": product_details,
        "main-category": main_category,
        "sub-category": sub_category,
        "sku": sku
    }

    products.append({
        "title": title,
        "new_title": product_name or "",
        "source": product_url,
        "description": json.dumps(description, indent=4, ensure_ascii=False),
        "images": img+'?im=Resize,width=500',
        "sku": sku,
        "osku": sku,
        "brand": "SICK",
        "brand_id": 11367,
        "attachments": ", ".join(pdf),
        "sub_category": sub_category,
        "main_category": main_category
    })

    scans += 1
    print(f"✔ Scanned: {scans} | {sku}")

    safe_insert_batch()

# =========================
# Scraper API suggestion
# =========================
def scrape_sub_category(sku, title):
    global na
    try:
        response = requests.get(
            f"https://www.sick.com/api/fact-finder/suggest/enAU-sick?query={sku}",
            headers=headers,
            timeout=15
        )

        data_json = response.json()
        suggestions = data_json.get("suggestions", [])
        for item in suggestions:
            product_name = item.get("name", "")
            attributes = item.get("attributes", {})
            def_url = attributes.get("DefUrl", "")
            picture_urls = attributes.get("DefPictureUrl", [])

            if "/product/" in def_url or "/catalog/" in def_url:
                product_url = f"https://www.sick.com{def_url}"
                image = picture_urls[0] if isinstance(picture_urls, list) and picture_urls else ""
                return scrape_product(product_url, sku, title, image_url=image, product_name=product_name)

        na += 1
    except:
        pass

# =========================
# Ambil data dari CSV
# =========================
def get_links_from_csv():
    with open('../assets/pre-processed.csv', encoding='utf-8') as file:
        reader = csv.reader(file)
        return list(reader)[1:]

# =========================
# Eksekusi utama
# =========================
links = get_links_from_csv()
valid_links = [
    link for link in links
    if len(link) >= 3 and link[1].strip() and link[2].strip()
]

print(f"Total valid CSV: {len(valid_links)}")

existing_skus = get_existing_skus()

filtered_links = [
    link for link in valid_links
    if link[1].strip() not in existing_skus
]

print(f"⏭ Skip karena sudah ada di DB : {len(valid_links) - len(filtered_links)}")
print(f"🚀 Akan discrape baru        : {len(filtered_links)}")

with ThreadPoolExecutor(max_workers=5) as executor:
    futures = [
        executor.submit(scrape_sub_category, link[1].strip(), link[2].strip())
        for link in filtered_links
    ]
    for future in as_completed(futures):
        future.result()

if products:
    print("\n📌 Final batch insert...")
    insert_products(products)

execution_time = time.time() - start_time
print("\n=== DONE ===")
print(f"Time: {execution_time:.2f}s")
print(f"Scans: {scans}")
print(f"Skips: {skips}")
print(f"Not found: {na}")
print("=====================\n")
