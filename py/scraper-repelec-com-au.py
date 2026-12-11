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
url = "https://www.repelec.com.au"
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
        INSERT INTO repelec_com_au (title, source, description, images, sku, brand, brand_id, attachments, main_category, sub_category)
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

def scrape_product(product_url, main_category, sub_category):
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

    title = soup.select_one('.product-name h2').text.strip()

    desc = soup.select_one('.short-description .std')
    desc = desc.text.strip() if desc else ""
    desc = re.sub(r'\n{2,}', '\n', desc)
    desc = re.sub(r'\n', ', ', desc)

    feature = soup.select_one('#acctab-product.info.features + div')
    feature = feature.text.strip() if feature else ""
    feature = re.sub(r'\n{2,}', '\n', feature)
    feature = re.sub(r'\n', ', ', feature)

    spec = soup.select_one('#acctab-additional + div')
    spec = spec.text.strip() if spec else ""
    spec = re.sub(r'\n{2,}', '\n', spec)
    spec = re.sub(r'\n', ', ', spec)

    sku = soup.select_one('.sku .value').text.strip()

    img = []
    for slide in soup.select('#zoom1'):
        img.append(slide.get("href"))

    pdf = []
    for a in soup.select('.feature.feature-icon-hover.print-icon'):
        if "pdf" in a.get("href").lower():
            en = a.text.strip()
            pdfUrl = a.get("href").replace(url+'/', '')
            pdf.append(url+'/'+pdfUrl+"#{[en]:"+en+"}")

    description = {
        "description": desc,
        "main-category": main_category,
        "sub-category": sub_category,
        "sku": sku,
        "feature": feature,
        "spec": spec,
    }

    products.append({
        "title": title,
        "source": product_url+"#"+sku,
        "description": json.dumps(description, indent=4, ensure_ascii=False),
        "images": ', '.join(img),
        "sku": sku,
        "brand": 'Repelec',
        "brand_id": 15,
        "attachments": ', '.join(pdf),
        "main_category": main_category,
        "sub_category": sub_category
    })


    global scans
    scans += 1
    print("scans:", scans, product_url)

def scrape_sub_category(sub_category_url, main_category, sub_category):
    for i in range(1, 200):
        response = requests.get(sub_category_url+"?limit=80&p="+str(i), headers=headers)
        soup = BeautifulSoup(response.text, 'html.parser')

        product_links = soup.select('.product-image-wrapper > a')

        with ThreadPoolExecutor(max_workers=10) as executor:
            futures = [executor.submit(scrape_product, link.get('href'), main_category, sub_category) for link in product_links]
            for future in as_completed(futures):
                future.result()
                #pass

        if len(product_links) < 80:
            print('stop at page: ', i, sub_category_url)
            break


def scrape_main_category(main_category_url, main_category):
    response = requests.get(main_category_url, headers=headers)
    soup = BeautifulSoup(response.text, 'html.parser')

    sub_categories = soup.select('ul.subcategories li.ban > a')
    
    with ThreadPoolExecutor(max_workers=2) as executor:
        futures = [executor.submit(scrape_sub_category, sub.get('href'), main_category, sub.text.strip()) for sub in sub_categories]
        for future in as_completed(futures):
            future.result()
            #pass

response = requests.get(url+"/products.html", headers=headers)

if response.status_code == 200:
    soup = BeautifulSoup(response.text, 'html.parser')
    main_categories = soup.select('ul.subcategories li.ban > a')

    with ThreadPoolExecutor(max_workers=3) as executor:
        futures = [executor.submit(scrape_main_category, category.get('href'), category.text.strip()) for category in main_categories]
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
