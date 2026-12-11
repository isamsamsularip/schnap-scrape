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
scans = 0;
skips = 0;
na = 0;
sna = 0;
url = "https://www.fantech.com.au"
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
        INSERT INTO fantech_com_au (title, source, description, images, sku, brand, brand_id, attachments, sub_category, main_category)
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
    
def scrape_product(product_url, sku, title):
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

    sub_category = (soup.select_one('.PageTitle').text.split("–"))[0].strip()
    main_category = (soup.select_one('.anchor_head').text.strip().split("  "))[1]
    img = url+"/"+soup.select_one('.ImageMain img').get("src")

    curve = soup.select_one('h2~img')
    curve = url+curve.get("src") if curve else ""

    print(curve)
    
    desc = '. '.join([row.text.strip() for row in soup.select('.RangeRow')])
    desc = re.sub(r'\n{2,}', '\n', desc)
    desc = re.sub(r'\n', '. ', desc)
    desc = re.sub(r' {2,}', ' ', desc)

    pdf = []
    for a in soup.select('.TopIcons a'):
        en = a.get("title")
        if "pdf" in a.get("href"): pdf.append(a.get("href")+"#{[en]:"+en.replace("Download ", "")+"}") 

    print(pdf)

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
        "description": json.dumps(description, indent=4, ensure_ascii=False),
        "images": img,
        "sku": sku,
        "brand": 'Fantech',
        "brand_id": 11112,
        "pdf": ', '.join(pdf),
        "sub-category": sub_category,
        "main-category": main_category
    })

    global scans
    scans += 1

    print(f"scans: {scans} : {product_url}")

def scrape_sub_category(sku, title):
    response = requests.get("https://www.fantech.com.au/Search.aspx?query="+sku, headers=headers)
    soup = BeautifulSoup(response.text, 'html.parser')
    a = soup.select_one('.searchContent a')

    if a:
        if a.text.strip() == sku:
            scrape_product(url+"/"+a["href"], sku, title)
    else:
        global na
        na += 1
        print("not found")

    return

def get_links_from_csv():
    file = open('./assets/pre-processed-fantech-price-data.csv', encoding='utf-8')
    reader = csv.reader(file)
    return reader

links = get_links_from_csv()

with ThreadPoolExecutor(max_workers=5) as executor:
    futures = [executor.submit(scrape_sub_category, link[0].strip(), link[1].strip()) for link in links]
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
