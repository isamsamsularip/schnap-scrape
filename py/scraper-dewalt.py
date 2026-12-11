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

load_dotenv()
data_lock = Lock()
start_time = time.time()
scans = 0
skips = 0
na = 0
url = "https://cee.dewalt.global"
products = []
data = []

headers = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                  "AppleWebKit/537.36 (KHTML, like Gecko) "
                  "Chrome/91.0.4472.124 Safari/537.36"
}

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
        INSERT INTO cee_dewalt_global_com 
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

    try:
        breadcrumb = soup.select(".breadcrumb a")
        main_category = breadcrumb[1].text.strip() if len(breadcrumb) > 1 else ""
        sub_category = breadcrumb[2].text.strip() if len(breadcrumb) > 2 else ""
    except Exception:
        main_category = ""
        sub_category = ""

    img_el = soup.select_one(".coh-container.main-slider-image img")
    img = url + img_el["src"] if img_el and img_el.get("src") else ""

    desc_el = soup.select_one(".field--name-field-product-long-description")
    desc = desc_el.get_text(strip=True) if desc_el else ""

    pdf = []
    for a in soup.select('a[href$=".pdf"]'):
        href = a.get("href")
        if href:
            pdf.append(url + href)

    product_details = {}
    details_table = soup.select_one(".reference_entity_table") or soup.select_one("#product-attribute-specs-table")
    title_new = soup.find('h1', class_='coh-heading title coh-style-h3---default').get_text(strip=True)

    if details_table:
        for row in details_table.select("tr"):
            cells = row.select("td, th")
            if len(cells) >= 2:
                label = cells[0].get_text(strip=True)
                value = cells[1].get_text(strip=True)
                if label and value:
                    product_details[label] = value

    description = {
        "general_description": desc,
        "details": product_details,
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
        "osku": sku[3:],
        "brand": "DEWALT",
        "brand_id": 11431,
        "attachments": ", ".join(pdf),
        "sub_category": sub_category,
        "main_category": main_category
    })

    scans += 1
    print(f"Scanned: {scans} | {sku} | {product_url}")

def scrape_sub_category(sku, title):
    global na

    try:
        response = requests.get(
            f"https://cee.dewalt.global/search_api_autocomplete/acquia_search_solr?display=page&&filter=search&q={sku[3:]}",
            headers=headers,
            timeout=15
        )

        if response.status_code != 200:
            print(f"Gagal akses SKU: {sku[3:]} | Status: {response.status_code}")
            return

        data_json = json.loads(response.text)
        product_url = None

        if isinstance(data_json, list):
            for item in data_json:
                url_value = item.get("url", "")
                if "/product/" in url_value:
                    product_url = url + url_value
                    break

        if product_url:
            print(f"🔗 Ditemukan: {product_url}")
            scrape_product(product_url, sku, title)
        else:
            na += 1
            print(f"Tidak ditemukan produk untuk SKU: {sku[3:]}")

    except Exception as e:
        print(f"Error di SKU {sku[3:]}: {e}")

def get_links_from_csv():
    with open('./assets/pre-processed-dewalt-price-data2.csv', encoding='utf-8') as file:
        reader = csv.reader(file)
        return list(reader)[1:]

links = get_links_from_csv()
valid_links = [link for link in links if len(link) >= 6 and link[4].strip() and link[5].strip()]

print(f"Total baris valid: {len(valid_links)} dari {len(links)} total baris")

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
