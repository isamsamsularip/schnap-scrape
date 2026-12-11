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
url = "https://sal.net.au"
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
        INSERT INTO sal_net_au (title, source, description, images, sku, brand, brand_id, main_category, sub_category)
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
            sub_category = VALUES(sub_category)
    """.format(
        ', '.join(["(%s, %s, %s, %s, %s, %s, %s, %s, %s)" for _ in data])
    )

    flat_data = [item for sublist in data for item in sublist.values()]

    cursor.execute(query, flat_data)

    db.commit()
    cursor.close()
    db.close()
    
def scrape_product(product_url, product):
    product_url = url + product_url

    with data_lock:
        if product_url in data:
            global skips
            skips += 1
            print(f"Skips: {skips} : {product_url}")
            return
        else:
            data.append(product_url)

    response = requests.get(product_url)

    soup = BeautifulSoup(response.text, 'html.parser')
    
    title = product['title'].strip().strip("-").strip(",").strip()

    sku = product['itemCode']
    sku = sku.strip() if sku else ""

    img = product['mainPicture'].strip()

    desc = soup.select_one('#c_grid_xfbfc309c5d_a')
    desc = desc.text.strip() if desc else ""
    desc = re.sub(r'\n{2,}', '. ', desc)
    desc = re.sub(r'\n', ' ', desc)
    desc = re.sub(r' {2,}', ' ', desc)
    desc = re.sub(r'. {2,}', '. ', desc)

    attr = soup.select_one('.salProductItemsTable')
    attr = attr.text.strip() if attr else ""
    attr = re.sub(r'\n{2,}', '. ', attr)
    attr = re.sub(r'\n', ' ', attr)
    attr = re.sub(r' {2,}', ' ', attr)
    attr = re.sub(r'. {2,}', '. ', attr)

    categories = product['href'].split('/')
    sub_category = categories[2].strip() if len(categories) > 2 else None
    main_category = categories[3].strip() if len(categories) > 3 else None

    pdf = []
    for a in soup.select('.woocommerce-Tabs-panel--tech_dl a'):
        if "pdf" in a.get("href"): 
            en = a.parent.parent.find("td").text.strip()
            pdf.append(url+a.get("href")+"#{[en]:"+en+"}")

    global scans
    if len(soup.select('tr[data-id]')) > 0:
        for variant in soup.select('tr[data-id]'):
            sku = variant.select_one('[data-attr="itemCode"]').text.split('.')[1]

            attr = variant.text.strip()
            attr = re.sub(r'\n{2,}', '. ', attr)
            attr = re.sub(r'\n', ' ', attr)
            attr = re.sub(r' {2,}', ' ', attr)
            attr = re.sub(r'. {2,}', '. ', attr)

            img = variant.select_one('[data-attr="mainPicture"] [data-fancybox]')
            img = url+img.get('href', '') if img else ""

            color = variant.select_one('[data-attr="bodyColour"]')
            color = " - "+color.text.strip().replace('Body Colour', '').strip() if color else ""

            description = {
                "description": desc,
                "sub-category": sub_category,
                "main-category": main_category,
                "attributes": attr,
                "sku": sku
            }

            vTitle = title+color
            print(title+color)

            products.append({
                "title": vTitle,
                "source": product_url+"#"+sku,
                "description": json.dumps(description, indent=4, ensure_ascii=False),
                "images": img,
                "sku": sku,
                "brand": 'SAL',
                "brand_id": 11128,
                "main-category": main_category,
                "sub_category": sub_category
            })

            scans += 1
            #print(f"scans: {scans} : {product_url}#{sku}")
    else:
        description = {
            "description": desc,
            "sub-category": sub_category,
            "main-category": main_category,
            "attributes": attr,
            "sku": sku
        }

        products.append({
            "title": title,
            "source": product_url+"#"+sku,
            "description": json.dumps(description, indent=4, ensure_ascii=False),
            "images": img,
            "sku": sku,
            "brand": 'SAL',
            "brand_id": 0,
            "main-category": main_category,
            "sub_category": sub_category
        })

        scans += 1
        #print(f"scans: {scans} : {product_url}#{sku}")

    print(title)

def get_links_from_json():
    with open('assets/pre-processed-sal-data.json', 'r') as file:
        return json.load(file)

links = get_links_from_json()

with ThreadPoolExecutor(max_workers=5) as executor:
    futures = [executor.submit(scrape_product, link["href"], link) for link in links["result"]["products"]]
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
