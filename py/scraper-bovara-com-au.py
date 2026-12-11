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
url = "https://www.bovara.com.au"
headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/121.0.0.0 Safari/537.36"}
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
        INSERT INTO bovara_com_au (title, source, description, images, sku, brand, brand_id, attachments)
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
    
def scrape_product(product_url, category):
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

    tabs = {}
    for tab in soup.select('[role="tab"]'):
        tabTitle = tab.text.strip() 
        aria = tab.get('aria-controls')

        tabContent = soup.select_one('#'+aria).text.strip()
        tabContent = re.sub(r'\n{2,}', '\n', tabContent)
        tabContent = re.sub(r'\n', '. ', tabContent)
        tabContent = re.sub(r' {2,}', ' ', tabContent)

        if tabContent != "":
            tabs[tabTitle] = tabContent

    desc = soup.select_one('.elementor-widget-woocommerce-product-short-description').text.strip()
    desc = re.sub(r'\n{2,}', '\n', desc)
    desc = re.sub(r'\n', '. ', desc)
    desc = re.sub(r' {2,}', ' ', desc)

    img = []
    for slide in soup.select('.woocommerce-product-gallery__image a'):
        img.append(slide.get("href"))

    pdf = []
    for a in soup.select('.jet-download-icon-position-right'):
        en = a.text.strip()
        pdf.append(a.get("href")+"#{[en]:"+en+"}")

    global scans

    if soup.select_one('.rp-item'):
        for tr in soup.select('ul.products .rp-item'):
            v_sku = tr.select_one(".rp-title").text.strip()
            v_desc = tr.select_one(".rp-description").text.strip()
            v_product_url = product_url+"#"+v_sku

            category = ""
            sub_category = ""

            description = {
                "description": desc,
                "tabs": tabs,
                "sku": v_sku,
                "main-category": category,
                "sub-category": sub_category.replace(",", "").strip(),
                "v-desc":v_desc
            }

            products.append({
                "title": title,
                "source": v_product_url,
                "description": json.dumps(description, indent=4, ensure_ascii=False),
                "images": ', '.join(img),
                "sku": v_sku,
                "brand": 'Bovara',
                "brand_id": 11109,
                "pdf": ', '.join(pdf)
            })

            scans += 1

            print(f"scans: {scans} : {v_product_url}")
    elif soup.select_one('[role="tabpanel"] table'):
        table = soup.select_one('[role="tabpanel"] table')

        if table:
            for tr in table.find_all('tr'):
                td = tr.select_one('td:last-child')
                if td:
                    v_sku = td.text.strip()
                    v_desc = ""
                    v_product_url = product_url+"#"+v_sku

                    category = ""
                    sub_category = ""

                    description = {
                        "description": desc,
                        "tabs": tabs,
                        "sku": v_sku,
                        "main-category": category,
                        "sub-category": sub_category.replace(",", "").strip(),
                        "v-desc":v_desc
                    }

                    products.append({
                        "title": title,
                        "source": v_product_url,
                        "description": json.dumps(description, indent=4, ensure_ascii=False),
                        "images": ', '.join(img),
                        "sku": v_sku,
                        "brand": 'Bovara',
                        "brand_id": 11109,
                        "pdf": ', '.join(pdf)
                    })

                    scans += 1

                    print(f"scans: {scans} : {v_product_url}")

    else:
        print("!!! skips: ", product_url)


def scrape_sub_category(sub_category_url):
    response = requests.get(sub_category_url, headers=headers)
    time.sleep(0.25)
    soup = BeautifulSoup(response.text, 'html.parser')

    category = ""

    print(f"Scraping: {sub_category_url}")

    with ThreadPoolExecutor(max_workers=5) as executor:
        futures = [executor.submit(scrape_product, link.get('href'), category) for link in soup.select('.jet-woo-product-title a')]
        for future in as_completed(futures):
            future.result()
            #pass

def get_links_from_json():
    with open('assets/pre-processed-bovara-link-data.json', 'r') as file:
        json_data = json.load(file)
    return json_data

links = get_links_from_json()

with ThreadPoolExecutor(max_workers=1) as executor:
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
