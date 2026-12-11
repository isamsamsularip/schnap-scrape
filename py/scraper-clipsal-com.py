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
url = "https://www.clipsal.com"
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
        INSERT INTO clipsal_com (title, source, description, images, sku, brand, brand_id, main_category, sub_category, attachments)
        VALUES {}
        ON DUPLICATE KEY UPDATE
            title = VALUES(title), 
            source = VALUES(source),
            description = VALUES(description), 
            images = VALUES(images), 
            sku = VALUES(sku), 
            brand = VALUES(brand), 
            brand_id = VALUES(brand_id), 
            main_category = VALUES(main_category), 
            sub_category = VALUES(sub_category), 
            attachments = VALUES(attachments)
    """.format(
        ', '.join(["(%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)" for _ in data])
    )

    flat_data = [item for sublist in data for item in sublist.values()]

    cursor.execute(query, flat_data)

    db.commit()
    cursor.close()
    db.close()
    
def scrape_product(product_url, sub_category):

    with data_lock:
        if product_url in data:
            global skips
            skips += 1
            print(f"Skips: {skips} : {product_url} {sub_category}")
            return
        else:
            data.append(product_url)

    global scans
    global na

    product_url = url+product_url

    response = requests.get(product_url)
    soup = BeautifulSoup(response.text, 'html.parser')

    image_url = soup.select_one('.product-designation')

    breadcrumbs = soup.select('.c-breadcrumbs a')
    main_category = breadcrumbs[2].text.strip() if len(breadcrumbs) > 2 else None
    sub_category = breadcrumbs[3].text.strip() if len(breadcrumbs) > 3else None

    desc = soup.select_one('.product-long-description')
    desc = desc.text.strip() if desc else ""

    spec = soup.select_one('#specifications')
    spec = spec.text.strip() if spec else ""
    spec = re.sub(r'\n{2,}', '\n', spec)
    spec = re.sub(r'\n', '. ', spec)
    spec = re.sub(r' {2,}', ' ', spec)
        
    for variant in soup.select('.product-image.hidden-xs li[data-product-no]'):
        if variant.get("data-commercial-status-code", "n/a") == "DISCONTINUED":
            na += 1
            print(f"DISCONTINUED: {na} : {product_url}#{variant['data-product-no']}")
        else:
            title = variant['data-variant-range']+", "+variant['data-variant-name']+", "+variant['data-variant-desc']+" - "+variant['data-color-name']
            title = title.replace(",  - ", " - ")
            title = title.strip(" - ")

            print("--------", title)

            description = {
                "desc": desc,
                "sku": variant['data-product-no'],
                "spec": spec,
                "main-category": main_category,
                "sub-category": sub_category,
                "color": variant['data-color-name'],
                "color-code": variant.get('data-color-code', 'none'),
            }

            products.append({   
                "title": title,
                "source": product_url+"#"+variant['data-product-no'],
                "description": json.dumps(description, indent=4, ensure_ascii=False),
                "images": variant['data-image-url'],
                "sku": variant['data-product-no'],
                "brand": 'Clipsal',
                "brand_id": 5462,
                "main-category": main_category,
                "sub-category": sub_category,
                "pdf": variant['data-sheet-url'],
            })

            scans += 1
            print(f"scans: {scans} : {product_url}#{variant['data-product-no']}")

    return

def scrape_sub_category(sub_category_url, sub_category):
    for i in range(0, 200):
        response = requests.get(url+sub_category_url + "?currentPage=" + str(i))
        soup = BeautifulSoup(response.text, 'html.parser')

        if not soup.select('a.c-product-tile'):
            print('stop at page: ', i, url+sub_category_url + "?currentPage=" + str(i), soup.select('c-product-tile'))
            break

        print(f"Scraping: {url+sub_category_url + '?currentPage=' + str(i)}")

        with ThreadPoolExecutor() as executor:
            futures = [executor.submit(scrape_product, link.get('href'), sub_category) for link in soup.select('a.c-product-tile')]
            for future in as_completed(futures):
                future.result()
                #pass

response = requests.get(url+"/products")

if response.status_code == 200:
    soup = BeautifulSoup(response.text, 'html.parser')
    main_categories = soup.select('#Product-Categories a')

    with ThreadPoolExecutor() as executor:
        futures = [executor.submit(scrape_sub_category, category.get('href'), category.text.strip()) for category in main_categories]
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
    print("sna: ", sna)
else:
    print(f"Failed to retrieve the webpage, Status Code: {response.status_code}")
