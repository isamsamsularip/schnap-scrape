import json
from dotenv import load_dotenv
from threading import Lock
import time
from bs4 import BeautifulSoup
from concurrent.futures import ThreadPoolExecutor, as_completed
import os
import re
import mysql.connector
import requests

# ENERGETIC FLOW
# PRODUCT HAVE 2 TYPES : 
#   SINGLE PRODUCT
#   PRODUCT MULTI VARIANT




# Variable Initialization & Setup
load_dotenv()
data_lock = Lock()
start_time = time.time()
scans = 0
skips = 0
na = 0

url = "https://energeticlighting.com.au"
headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36"}

products = []
data = []
table_name = "energetic_lighting_com_au"

# GET DB (MYSQL) CONNECTION FUNCTION
def get_db_connection():
    return mysql.connector.connect(
        host=os.getenv('DB_HOST'),
        user=os.getenv('DB_USER'),
        password=os.getenv('DB_PASSWORD'),
        database=os.getenv('DB_DATABASE'),
        connection_timeout=6000
    )

# INSERT PRODUCTS TO DATABASE
def insert_products(data):
    # Initialize DB connection
    db = get_db_connection()

    # cursor for DB operations
    cursor = db.cursor()

    # INSERT query for inserting products.
    query = f"""
        INSERT INTO {table_name} (title, source, description, images, sku, brand, brand_id, attachments)
        VALUES
        ON DUPLICATE KEY UPDATE
            title = VALUES(title),
            source = VALUES(source),
            description = VALUES(description),
            images = VALUES(images),
            sku = VALUES(sku),
            brand = VALUES(brand), 
            brand_id = VALUES(brand_id), 
            attachments = VALUES(attachments)
    """.format(', '.join(["(%s, %s, %s, %s, %s, %s, %s, %s)" for _ in data]))

    # Flatten the data from list of dictionaries into a single list of values
    flat_data = [item for sublist in data for item in sublist.values()]

    cursor.execute(query, flat_data)

    db.commit()
    cursor.close()
    db.close()

# THE FLOW OF SCRAPING
# WEBSITE => MAIN CATEGORY => SUB CATEGORY => PRODUCT

# SCRAPE PRODUCT DETAILS FUNCTION FROM GIVEN URL
def scrape_product(product_url, main_category):
    # Using Lock threading
    with data_lock:
        if product_url in data:
            global skips
            skips += 1
            print(f'Skips: {skips} : {product_url}')
        else:
            data.append(product_url)

    # Fetch product page content
    response = requests.get(product_url, headers=headers)
    soup = BeautifulSoup(response.text, 'html.parser')

    # Extract product title from class .product-info and h1.title
    title = soup.select_one('.product-banner .container h1')
    title = title.text.strip() if title else ""

    # Extract product description from class .desc.format
    desc = soup.select_one('.product-banner .container p')
    desc = desc.text.strip() if desc else ""

    # Extract product features if available
    features = []
    for feature in soup.select('.productTop .container .feature li'):
        item = feature.text.strip()
        if item:
            features.append(item)

    # Extract PDF url for specification sheet if available
    pdf = soup.select_one('.product-downloads .container a')
    pdf = (pdf.get('href')+"#{[en]:Specification Sheet}") if pdf else ""
    
    # Extract images from carousel slides using regex to capture CSS style attribute
    img = []
    for slide in soup.select('.productTop .container .product-slider img'): 
        style = slide.get('src')
        if style:
            img.append(style)

    # Extract product specification table if available
    table = soup.select_one('.product-table .product-spec table')
    if table:
        # Extract table header
        labels = [label.text.strip() for label in table.find_all('tr')[0].find_all('td')]
        labels = labels or [label.text.strip() for label in table.find_all('tr')[0].find_all('th')]

        # Extract every table row after the header
        rows = []
        for row in table.find_all('tr')[1:]:
            variants = [cell.text.strip() for cell in row.find_all('td')]
            variant = dict(zip(labels, variants))
            rows.append(variant)

            description = {
                "description": desc,
                "features": features,
                "main-category": main_category,
                "sub-category": main_category,
                "sku": variant
            }

            if "Order Code" in variant:
                variant["SKU"] = variant["Order Code"]

            if "Description" not in variant:
                variant["Description"] = title
            
            if "SKU" in variant and "Description" in variant:
                global scans
                scans += 1

                products.append({
                    "title": variant["Description"],
                    "source": product_url+'#'+variant["SKU"],
                    "description": json.dumps(description, indent=4, ensure_ascii=False),
                    "images": ", ".join(img),
                    "sku": variant["SKU"],
                    "brand": "Energetic Lighting",
                    "brand_id": 11144,
                    "pdf": pdf
                })

                print(f'scans: {scans} : {product_url}', variant["SKU"])
            else:
                global na
                na += 1
                print ("error", title, variant, product_url)

def scrape_sub_category(sub_category_url, main_category):
    # Fetch product page content
    response = requests.get(sub_category_url, headers=headers)
    soup = BeautifulSoup(response.text, 'html.parser')

    # Extract products url
    products_links = soup.select(".allProducts .product")
    if not products_links:
        scrape_main_category(sub_category_url, main_category)
        return

    # ?
    with ThreadPoolExecutor(max_workers=10) as executor:
        futures = [executor.submit(scrape_product, link.select_one("a").get("href"), main_category) for link in products_links]
        for future in as_completed(futures):
            future.result()

def scrape_main_category(main_category_url, main_category):
    # Fetch product page content
    response = requests.get(main_category_url, headers=headers)
    soup = BeautifulSoup(response.text, 'html.parser')

    # If the page is multi product page it will call scrape sub category
    if soup.select(".allProducts .product"):
        scrape_sub_category(main_category_url, main_category)
        return

    # If The page is single product page it will call scrape product function
    if soup.select(".product-range-container .single-energeti-product"):
        scrape_product(main_category_url, main_category)
        return

    sub_categories = soup.select(".productChild .childItem")
    
    # ?
    with ThreadPoolExecutor(max_workers=1) as executor:
        futures = [executor.submit(scrape_sub_category, sub.select_one("a").get("href"), main_category) for sub in sub_categories]
        for future in as_completed(futures):
            future.result()

# STARTING POINT OF SCRAPING DATA
response = requests.get(url, headers=headers)

# If website can be retrieved or scrapped
if response.status_code == 200:
    # Fetch product page content
    soup = BeautifulSoup(response.text, 'html.parser')
    main_categories = [a for a in soup.select('.megamenu li.menu-item > a') if "https://www.nordlux.com.au/" not in a.get("href", "")]

    # ?
    with ThreadPoolExecutor(max_workers=1) as executor:
        futures = [executor.submit(scrape_main_category, category.get('href'), category.text.strip()) for category in main_categories[:1]]
        for future in as_completed(futures):
            future.result()

    insert_products(products)
    
    execution_time = time.time() - start_time
    
    print("Scraping complete!")
    print(f"Time taken: {execution_time:.2f} seconds")
    print("scans: ", scans)
    print("skips: ", skips)
    print("na: ", na)
else:
    print(f"Failed to retrieve the webpage, Status Code: {response.status_code}")
