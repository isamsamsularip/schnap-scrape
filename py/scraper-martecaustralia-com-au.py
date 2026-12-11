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
url = "https://www.martecaustralia.com.au"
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
        INSERT INTO martec_australia_com_au (title, source, description, images, sku, brand, brand_id, attachments)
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
    
def scrape_product(product_url, sub_category):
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

    title = soup.select_one('.entry-title').text.strip()
    desc = soup.select_one('.woocommerce-product-details__short-description').text.strip()

    features = soup.select_one('.features')
    features = features.text.strip() if features else ""

    tImage = soup.select_one('.tech-image img')
    tImage = tImage.get("src") if tImage else ""

    variant = soup.select_one("[data-product_variations]")
    variant = variant.get('data-product_variations') if variant else "false"
    variants = [];

    pdf = []
    for a in soup.select('.download-spec-sheet-pdf'):
        if "pdf" in a.get("href"): 
            pars = a.parent.parent.get("aria-labelledby").split("-")
            en = pars[2] if pars[2] else "file"
            pdf.append(a.get("href")+"#{[en]:"+en+"}") 

    global sna
    global na

    if variant=="false":
        sku = soup.select_one(".sku")
        sku = sku.text.strip() if sku else ""
        
        if sku == "":
            sna += 1
            print("sna:", na, product_url)
        elif sku == "Please make a selection":
            na += 1
            print("na:", na, product_url)
        else:
            sna += 1
            print("single sku:", sku, product_url);
    else:
        variants = json.loads(variant)

    ps = soup.select_one('.woocommerce-tabs.wc-tabs-wrapper')
    if ps:
        titles = ps.find_all('div', class_='spec-title')
        values = ps.find_all('div', class_='spec-value')
        specs = ', '.join(f"{title.get_text(strip=True)}: {value.get_text(strip=True)}" for title, value in zip(titles, values))
    else:
        specs = ''
        print("specs none")

    global scans

    for variant in variants:

        description = {
            "description": desc,
            "sub-category": sub_category,
            "features": features,
            "specification": specs,
            "attributes": variant["attributes"],
            "sku": variant["sku"].strip(".- ")
        }

        skus = variant["sku"].split(" + ")
        images = [pic['data-large_image'] for pic in soup.select('a img[data-large_image]') if skus[0]+"-" in pic['data-large_image']]
        images += [variant["image"]["url"]]

        if tImage:
            images += [tImage]

        title2 = title
        match = re.search(r"\d+″(?:.*?\d+″)*", title)
        if match:
            match2 = re.search(r'\d+[”"\']', str(variant["attributes"]))

            if match2:
                title2 = title.replace(match.group(0), match2.group(0)).replace("'", '"')
            else:
                match2 = re.search(r'(\d+)mm', str(variant["attributes"]))
                if match2:
                    inch = str(round(float(match2.group(0).replace("mm", "")) / 25.4))+'"'
                    title2 = title.replace(match.group(0), inch).replace("'", '"')


        products.append({
            "title": title2,
            "source": product_url+"#"+str(variant["variation_id"]),
            "description": json.dumps(description, indent=4, ensure_ascii=False),
            "images": ', '.join(images),
            "sku": variant["sku"].strip(".- "),
            "brand": 'Martec',
            "brand_id": 13,
            "attachments": ', '.join(pdf)
        })

        scans += 1

        print(f"scans: {scans} : {product_url}")

def scrape_sub_category(sub_category_url, sub_category):
    for i in range(1, 20):
        response = requests.get(sub_category_url + "page/" + str(i), headers=headers)
        soup = BeautifulSoup(response.text, 'html.parser')

        if not soup.select('li.product a'):
            break

        print(f"Scraping: {sub_category_url + 'page/' + str(i)}")

        with ThreadPoolExecutor(max_workers=5) as executor:
            futures = [executor.submit(scrape_product, link.get('href'), sub_category) for link in soup.select('li.product a:first-of-type')]
            for future in as_completed(futures):
                future.result()
                #pass

response = requests.get(url, headers=headers)

if response.status_code == 200:
    soup = BeautifulSoup(response.text, 'html.parser')
    main_categories = soup.select('.menu-item-344252 li:not(.menu-item-has-children):not(.menu-item-heading) a')

    with ThreadPoolExecutor(max_workers=2) as executor:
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
