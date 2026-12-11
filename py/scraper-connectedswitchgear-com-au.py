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
url = "https://www.connectedswitchgear.com.au"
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
        INSERT INTO connected_switchgear_com_au (title, source, description, images, sku, brand, brand_id, attachments, main_category, sub_category)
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
            main_category = VALUES(main_category), 
            sub_category = VALUES(sub_category)
    """.format(
        ', '.join(["(%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)" for _ in data])
    )

    flat_data = [item for sublist in data for item in sublist.values()]

    cursor.execute(query, flat_data)

    db.commit()
    cursor.close()
    db.close()
    
def scrape_product(product_url):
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

    title = soup.select_one('h1.product_title').text.strip()

    desc = soup.select_one('.woocommerce-Tabs-panel--description')
    desc = desc.text.strip() if desc else ""
    desc = re.sub(r'\n{2,}', '\n', desc)
    desc = re.sub(r'\n', ', ', desc)

    spec = soup.select_one('.woocommerce-product-attributes')
    spec = spec.text.strip() if spec else ""
    spec = re.sub(r'\n{2,}', '\n', spec)
    spec = re.sub(r'\n', ', ', spec)

    category = soup.select_one('.posted_in')
    category = category.text.strip() if category else ""
    category = re.sub(r'\n{2,}', '\n', category)
    category = re.sub(r'\n', ' > ', category)
    category = re.sub(r' {2,}', ' ', category)

    categories = category.split(", ")

    main_category = categories[1] if len(categories) > 1 else ""
    sub_category = categories[2] if len(categories) > 2 else ""

    sku = soup.select_one('.sku').text.strip()
    sku = re.sub(r'SKU: ', '', sku).strip()

    warranty = soup.select_one('.sku')
    warranty = warranty.text.strip() if warranty else ""
    warranty = re.sub(r'SKU: ', '', warranty).strip()

    img = []
    for slide in soup.select('.woocommerce-product-gallery__wrapper > div > a'):
        img.append(slide.get("href"))

    pdf = []
    for a in soup.select('.woocommerce-Tabs-panel--tech_dl a'):
        if "pdf" in a.get("href"): 
            en = a.parent.parent.find("td").text.strip()
            pdf.append(url+a.get("href")+"#{[en]:"+en+"}")

    description = {
        "description": desc,
        "main-category": main_category,
        "sub-category": sub_category,
        "warranty": warranty,
        "sku": sku,
        "spec": spec,
    }

    products.append({
        "title": title,
        "source": product_url,
        "description": json.dumps(description, indent=4, ensure_ascii=False),
        "images": ', '.join(img),
        "sku": sku,
        "brand": 'Connected Switchgear',
        "brand_id": 5468,
        "attachments": ', '.join(pdf),
        "main_category": main_category,
        "sub_category": sub_category
    })

    global scans
    scans += 1

    print(f"scans: {scans} : {product_url}")

def scrape_sub_category(i):
    response = requests.get(url+"/page/"+str(i)+"/?s&post_type=product", headers=headers)
    soup = BeautifulSoup(response.text, 'html.parser')

    if not soup.select('a.woocommerce-loop-product__link'):
        print('Skip page: ', i)
        return

    print('Scrap page: ', i)

    with ThreadPoolExecutor(max_workers=20) as executor:
        futures = [executor.submit(scrape_product, link.get('href')) for link in soup.select('a.woocommerce-loop-product__link')]
        for future in as_completed(futures):
            future.result()
            #pass

with ThreadPoolExecutor(max_workers=10) as executor:
    futures = [executor.submit(scrape_sub_category, i) for i in range(1, 180)]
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
