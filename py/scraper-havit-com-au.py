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
url = "https://www.havit.com.au"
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
        INSERT INTO havit_com_au (title, source, description, images, sku, brand, brand_id, attachments, main_category)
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
            main_category = VALUES(main_category)
    """.format(
        ', '.join(["(%s, %s, %s, %s, %s, %s, %s, %s, %s)" for _ in data])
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
    
    title = soup.select_one('.product-single__title').text.strip()
    
    desc = soup.select_one('div[data-et-handle="tabs-description"]')
    desc = desc.text.strip() if desc else ""

    pdf = soup.select_one('.st-product-pdfs a')
    pdf = (pdf.get('href')+"#{[en]:Specification Sheet}") if pdf else ""

    pdf = []
    for a in soup.select('.easytabs-holder a'):
        if "pdf" in a.get("href"): 
            en = a.text.strip()
            pdf.append(a.get("href")+"#{[en]:"+en+"}")

    img = []
    for pic in soup.select('[data-product-images] img.photoswipe__image'):
        en = url+'/cdn/shop/'+pic.get("src")
        img.append(en)


    table = soup.select_one('div[data-et-handle="tabs-product-information"] table')
    table = table if table else soup.select_one('div[data-et-handle="tabs-product-info"] table')

    global na
    global scans

    if table:
        labels = [label.text.strip() for label in table.find_all('tr')[0].find_all('td')]
        labels = labels or [label.text.strip() for label in table.find_all('tr')[0].find_all('td')]

        for row in table.find_all('tr')[1:]:
            variants = [cell.text.strip() for cell in row.find_all('td')]
            variant=dict(zip(labels, variants))

            if "Part Number" in variant or "Product Number" in variant:
                if "Product Number" in variant:
                    sku = variant['Product Number']
                else:
                    sku = variant['Part Number']

                description = {
                    "description": desc,
                    "main-category": main_category,
                    "sku": sku,
                    "features": variant
                }

                products.append({
                    "title": title,
                    "source": product_url+"#"+sku,
                    "description": json.dumps(description, indent=4, ensure_ascii=False),
                    "images": ', '.join(img),
                    "sku": sku,
                    "brand": 'Havit',
                    "brand_id": 16,
                    "pdf": ', '.join(pdf),
                    "main-category": main_category,
                })

                scans += 1
                print(f"scans: {scans} : {product_url}", sku)
            else:
                na += 1
                print("sku not found: ", variant, product_url)

    else:
        sku = title.split(" - ")[0].strip()

        description = {
            "description": desc,
            "main-category": main_category,
            "sku": sku
        }

        products.append({
            "title": title,
            "source": product_url+"#"+sku,
            "description": json.dumps(description, indent=4, ensure_ascii=False),
            "images": ', '.join(img),
            "sku": sku,
            "brand": 'Havit',
            "brand_id": 16,
            "pdf": ', '.join(pdf),
            "main-category": main_category,
        })

        scans += 1
        print(f"scans: {scans} : {product_url}", sku)


def scrape_main_category(sub_category_url, main_category):
    for i in range(1, 20):
        response = requests.get(url+sub_category_url+'?page='+str(i), headers=headers)
        soup = BeautifulSoup(response.text, 'html.parser')

        product_links = [url + li.get('href') for li in soup.select('.grid-product__content > a')]

        if not product_links:
            print('stop at page: ', i)
            break

        print("scraping: ", url+sub_category_url+'?page='+str(i))
        time.sleep(1);

        with ThreadPoolExecutor(max_workers=5) as executor:
            futures = [executor.submit(scrape_product, link, main_category) for link in product_links]
            for future in as_completed(futures):
                future.result()
                #pass

response = requests.get(url, headers=headers)

if response.status_code == 200:
    soup = BeautifulSoup(response.text, 'html.parser')
    main_categories = soup.select('a.mobile-nav__link--top-level')

    with ThreadPoolExecutor(max_workers=1) as executor:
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
