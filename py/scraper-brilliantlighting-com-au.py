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
url = "https://brilliantlighting.com.au"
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
        INSERT INTO brilliant_lighting_com_au (title, source, description, images, sku, brand, brand_id, attachments)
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
        ', '.join(["(%s, %s, %s, %s, %s, %s, %s, %s)" for _ in data])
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

    response = requests.get(url+product_url, headers=headers)
    soup = BeautifulSoup(response.text, 'html.parser')

    title = soup.select_one('[data-aid="main-form-product-title"]').text.strip()
    sku = soup.select_one('armada-sku').text.replace("SKU:", "").strip()
    desc = soup.select_one('.description p').text.strip()

    category = soup.select_one('.breadcrumb')
    category = category.text.strip() if category else ""
    category = re.sub(r'\n{2,}', '\n', category)
    category = re.sub(r'\n', ' ', category)
    category = re.sub(r' {2,}', ' ', category)

    features = soup.select_one('.description ul.featuresWrapper')
    features = features.text.strip() if features else ""
    features = re.sub(r'\n{2,}', '\n', features)
    features = re.sub(r'\n', '. ', features)
    features = re.sub(r' {2,}', ' ', features)

    tSpec = soup.select_one('[data-aid="full-section-spec"]')
    tSpec = tSpec.text.strip() if tSpec else ""
    tSpec = re.sub(r'\n{2,}', '\n', tSpec)
    tSpec = re.sub(r'\n', '. ', tSpec)
    tSpec = re.sub(r' {2,}', ' ', tSpec)

    img = []
    for slide in soup.select('.main-slider img'):
        img.append(slide.get("src").replace("//", "https://"))

    addImage = soup.select_one('.pb-l > [is="responsive-image"]')
    if addImage:
        img += [addImage.get("src").replace("//", "https://")]

    pdf = []
    for a in soup.select('.adobe-pdf-download a'):
        if "pdf" in a.get("href"): pdf.append(a.get("href")+"#{[en]:"+a.text.strip()+"}") 

    description = {
        "description": desc,
        "features": features,
        "specification": tSpec,
        "sku": sku,
        "main-category": category
    }

    products.append({
        "title": title,
        "source": url+product_url,
        "description": json.dumps(description, indent=4, ensure_ascii=False),
        "images": ', '.join(img),
        "sku": sku,
        "brand": 'Brilliant Lighting',
        "brand_id": 24,
        "pdf": ', '.join(pdf)
    })

    global scans
    scans += 1

    print(f"scans: {scans} : {product_url}")

def scrape_sub_category(sub_category_url):

    if not sub_category_url.startswith("http"):
        response = requests.get(url+sub_category_url, headers=headers)

        soup = BeautifulSoup(response.text, 'html.parser')

        print(f"Scraping: {url+sub_category_url}")

        with ThreadPoolExecutor(max_workers=5) as executor:
            futures = [executor.submit(scrape_product, link.get('href')) for link in soup.select('[data-name="title"] > a')]
            for future in as_completed(futures):
                future.result()
                #pass

response = requests.get(url, headers=headers)


if response.status_code == 200:
    soup = BeautifulSoup(response.text, 'html.parser')
    nav = soup.select_one('[data-aid="navigation-list-item"]')
    links = nav.select('ul > li > a.navigation-item-parent')

    with ThreadPoolExecutor(max_workers=1) as executor:
        futures = [executor.submit(scrape_sub_category, link.get("href")) for link in links]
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
else:
    print(f"Failed to retrieve the webpage, Status Code: {response.status_code}")
