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

load_dotenv()
data_lock = Lock()
start_time = time.time()
scans = 0;
skips = 0;
na = 0;
sna = 0;
url = "https://www.transco.net.au"
headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36"}
products = []
data = []

def get_db_connection():
    return mysql.connector.connect(
        host=os.getenv('DB_HOST'),
        user=os.getenv('DB_USER'),
        password=os.getenv('DB_PASSWORD'),
        database=os.getenv('DB_DATABASE'),
        connection_timeout=6000
    )

def insert_products(data):
    db = get_db_connection()
    cursor = db.cursor()

    query = """
        INSERT INTO transco_net_au (title, source, description, images, sku, brand, brand_id, attachments, sub_category, main_category)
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
    """.format(
        ', '.join(["(%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)" for _ in data])
    )

    flat_data = [item for sublist in data for item in sublist.values()]

    cursor.execute(query, flat_data)

    db.commit()
    cursor.close()
    db.close()
    
def scrape_product(product_url, main_category):
    with data_lock:
        if product_url in data:
            global skips
            skips += 1
            print(f"Skips: {skips} : {product_url}")
            return
        else:
            data.append(product_url)

    response = requests.get(product_url, headers=headers)
    soup = BeautifulSoup(response.text, 'html.parser')

    title = soup.select_one('.entry-title').text.strip()
    sub_category = soup.select_one('.detail-content a').text.strip()
    main_category = main_category

    variant = soup.select_one("[data-product_variations]")
    variant = variant.get('data-product_variations') if variant else "false"
    variants = []

    desc = soup.select_one("table.shop_attributes")
    desc = desc.text.strip() if desc else ""
    desc = re.sub(r'\n{2,}', '. ', desc)
    desc = re.sub(r'\n', ' ', desc)
    desc = re.sub(r' {2,}', ' ', desc)
    desc = re.sub(r'. {2,}', '. ', desc)

    img = [];
    pdf = [];

    global scans

    if variant=="false":
        sku = soup.select_one(".sku")
        sku = sku.text.strip() if sku else ""

        description = {
            "description": desc,
            "sub-category": sub_category,
            "main-category": main_category,
            "sku": sku
        }

        products.append({
            "title": title,
            "source": product_url+"#",
            "description": json.dumps(description, indent=4, ensure_ascii=False),
            "images": ', '.join(img),
            "sku": sku,
            "brand": 'Transco',
            "brand_id": 11104,
            "pdf": ', '.join(pdf),
            "sub_category": sub_category,
            "main-category": main_category
        })

        scans += 1

        print(f"scans: {scans} : {product_url}")
    else:
        variants = json.loads(variant)

        for variant in variants:
            img = [gallery["url"] for gallery in variant["variation_gallery_images"]]

            description = {
                "description": desc,
                "sub-category": sub_category,
                "main-category": main_category,
                "attributes": variant["attributes"],
                "sku": variant["sku"]
            }

            products.append({
                "title": title,
                "source": product_url+"#"+str(variant["sku"]),
                "description": json.dumps(description, indent=4, ensure_ascii=False),
                "images": ', '.join(img),
                "sku": variant["sku"],
                "brand": 'Transco',
                "brand_id": 11107,
                "pdf": ', '.join(pdf),
                "sub_category": sub_category,
                "main-category": main_category
            })

            scans += 1

            print(f"scans: {scans} : {product_url}")

def scrape_sub_category(sub_category_url):
    main_category = (sub_category_url.split('/'))[4]

    response = requests.get(sub_category_url, headers=headers)
    soup = BeautifulSoup(response.text, 'html.parser')

    print(f"Scraping: {sub_category_url}")

    with ThreadPoolExecutor(max_workers=20) as executor:
        futures = [executor.submit(scrape_product, link.get('href'), main_category) for link in soup.select('ul.products li > a:first-child')]
        for future in as_completed(futures):
            future.result()
            #pass

def get_links_from_json():
    with open('assets/pre-processed-transco-data.json', 'r') as file:
        json_data = json.load(file)
    return json_data

links = get_links_from_json()

with ThreadPoolExecutor(max_workers=5) as executor:
    futures = [executor.submit(scrape_sub_category, link) for link in links]
    for future in as_completed(futures):
        future.result()
        #pass

insert_products(products)
execution_time = time.time() - start_time

print("Scraping complete!")
print(f"Time taken: {execution_time:.2f} seconds")
print("scans: ", scans)
print("skips: ", skips)
print("na: ", na)
