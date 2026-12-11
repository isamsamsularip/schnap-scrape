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
indent = 0;
na = 0;
url = "https://nhp.com.au"
headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36"}
products = []
data = []

def get_db_connection():
    return mysql.connector.connect(
        host=os.getenv('DB_HOST'),
        user=os.getenv('DB_USER'),
        password=os.getenv('DB_PASSWORD'),
        database=os.getenv('DB_DATABASE')
    )

def insert_products(data):
    db = get_db_connection()
    cursor = db.cursor()

    query = """
        INSERT INTO nhp_com_au (title, source, description, images, sku, brand, brand_id, main_category)
        VALUES {}
        ON DUPLICATE KEY UPDATE
            title = VALUES(title), 
            source = VALUES(source),
            description = VALUES(description), 
            images = VALUES(images), 
            sku = VALUES(sku), 
            brand = VALUES(brand), 
            brand_id = VALUES(brand_id), 
            main_category = VALUES(main_category)
    """.format(
        ', '.join(["(%s, %s, %s, %s, %s, %s, %s, %s)" for _ in data])
    )

    flat_data = [item for sublist in data for item in sublist.values()]

    cursor.execute(query, flat_data)

    db.commit()
    cursor.close()
    db.close()
    
def scrape_product(product):
    product_url = url+product.get("product_url", "")
    sku = product.get("sku", "")
    
    with data_lock:
        if product_url in data:
            global skips
            skips += 1
            print(f"Skips: {skips} : {product_url} {sku}")
            return
        else:
            data.append(product_url)


    image_url = url+product.get("image_url", None)

    if "No-Image-Available" in image_url:
        global na
        na += 1
        print(f"missing images: {na} : {product_url} {sku}")
        return

    title = product.get("custom_display_name", None)
    spec = product.get("custom_specifications_au", None)
    breadcrumbs = product.get("breadcrumbs", None)
    category = product.get("custom_product_range", None)
    desc = product.get("description", None)
    custom_etim_class = product.get("custom_etim_class", None)
    status = product.get("custom_web_product_status", None)
    availbility = "Available"

    if status == "Indent":
        global indent
        indent += 1
        availbility = "Indent Item (Non-Returnable & Non-Cancellable)"

    description = {
        "desc": desc,
        "sku": sku,
        "spec": spec,
        "main-category": category,
        "etim_class": custom_etim_class,
        "availbility": availbility
    }

    products.append({   
        "title": title,
        "source": product_url,
        "description": json.dumps(description, indent=4, ensure_ascii=False),
        "images": image_url,
        "sku": sku,
        "brand": 'NHP',
        "brand_id": 11121,
        "main-category": category,
    })

    global scans
    scans += 1

    print(f"scans: {scans} : {product_url}")

    return

def get_prods_from_json():
    with open('assets/results.json', 'r') as file:
        json_data = json.load(file)
    return json_data

prods = get_prods_from_json()

with ThreadPoolExecutor(max_workers=2) as executor:
    futures = [executor.submit(scrape_product, product) for product in prods]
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
print("indent: ", indent)
