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
url = "https://hager.com/au"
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
        INSERT INTO hager_com_au (title, source, description, images, sku, brand, brand_id, attachments)
        VALUES {}
        ON DUPLICATE KEY UPDATE
            title = VALUES(title), 
            source = VALUES(source),
            description = VALUES(description), 
            images = VALUES(images), 
            sku = VALUES(sku), 
            brand = VALUES(brand), 
            brand_id = VALUES(brand_id), 
            attachments = VALUES(attachments)
    """.format(
        ', '.join(["(%s, %s, %s, %s, %s, %s, %s)" for _ in data])
    )

    flat_data = [item for sublist in data for item in sublist.values()]

    cursor.execute(query, flat_data)

    db.commit()
    cursor.close()
    db.close()
    
def scrape_product(product_url):
    product_url = "https://hager.com/au/products/product-information/"+product_url
    
    with data_lock:
        if product_url in data:
            global skips
            skips += 1
            #print(f"Skips: {skips} : {product_url}")
            return
        else:
            data.append(product_url)

    try:
        response = requests.get(product_url, headers=headers)
    except Exception as e:
        print(f"Error: {product_url}")
        return None

    soup = BeautifulSoup(response.text, 'html.parser')

    script = soup.select('script[type="application/ld+json"]')
    img=""
    
    if len(script) > 1:
        img = json.loads(script[1].text.strip())["image"]
    else:
        global na
        na += 1
        print(f"missing image: {product_url}")
        return

    title = soup.select_one('.product-designation')
    title = title.text.strip() if title else ""

    info = soup.select_one('.product.info.detailed')
    info = info.text.strip() if info else ""
    info = re.sub(r'\n{2,}', ' ', info)
    info = re.sub(r' {2,}', ' ', info)

    category = soup.select_one('.breadcrumbs-inner')
    category = category.text.strip() if category else ""
    category = re.sub(r'\n{2,}', '\n', category)
    category = re.sub(r'\n', ' > ', category)
    category = re.sub(r' {2,}', ' ', category)

    sustainability = soup.select_one('.sustainability')
    sustainability = sustainability.text.strip() if sustainability else ""
    sustainability = re.sub(r'\n{2,}', ' ', sustainability)
    sustainability = re.sub(r'\n', '. ', sustainability)
    sustainability = re.sub(r' {2,}', ' ', sustainability)

    sku = soup.select_one('.product-commercial-ref')
    sku = sku.text.strip() if sku else ""

    description = {
        "sku": sku,
        "spec": info,
        "category": category,
        "sustainability": sustainability
    }

    products.append({   
        "title": title,
        "source": product_url,
        "description": json.dumps(description, indent=4, ensure_ascii=False),
        "images": ', '.join(img),
        "sku": sku,
        "brand": 'Hager',
        "brand_id": 99,
    })

    global scans
    scans += 1

    print(f"scans: {scans} : {product_url}")

def get_links_from_json():
    with open('assets/pre-processed-hager-data.json', 'r') as file:
        json_data = json.load(file)
    return json_data

links = get_links_from_json()


with ThreadPoolExecutor(max_workers=2) as executor:
    futures = [executor.submit(scrape_product, link) for link in links]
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
