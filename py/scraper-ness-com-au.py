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

# 11147 SOLAR JUICE

# Variable Initialization & Setup
load_dotenv()
data_lock = Lock()
start_time = time.time()
scans = 0
skips = 0
na = 0

url = "https://ness.com.au"
headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36"}

products = []
data = []
table_name = "ness_com_au"

# GET DB (MYSQL) CONNECTION FUNCTION
def get_db_connection():
    return mysql.connector.connect(
        host=os.getenv('DB_HOST'),
        user=os.getenv('DB_USER'),
        password=os.getenv('DB_PASSWORD'),
        database=os.getenv('DB_DATABASE')
    )

# INSERT PRODUCTS TO DATABASE
def insert_products(data):
    print("=======================")
    # Initialize DB connection
    db = get_db_connection()

    # cursor for DB operations
    cursor = db.cursor()

    # INSERT query for inserting products.
    query = """
        INSERT INTO ness_com_au (title, source, description, images, sku, brand, brand_id, attachments)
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
def scrape_product(product_url, main_category, sub_category):
    # print("Processing Product Page: ", main_category, product_url)
    # return

    # Using Lock threading    
    with data_lock:
        global skips
        if product_url in data:
            skips += 1
            print(f'Skips: {skips} : {product_url}')
            return
        else:     
            data.append(product_url)
    return

    # Fetch product page content
    response = requests.get(product_url, headers=headers)
    soup = BeautifulSoup(response.text, 'html.parser')

    # Extract product title from class .product-info and h1.title
    title = soup.select_one('.product-name h1')
    title = title.text.strip() if title else ""

    # Extract product description from class .desc.format
    desc = soup.select_one('.full-description')
    desc = desc.text.strip() if desc else ""

    # Extract product features if available
    features = []
    for feature in soup.select('.custom-tab ul li'):
        item = feature.text.strip()
        if item:
            features.append(item)

    # Extract PDF url for specification sheet if available
    pdf = []
    for file in soup.select(".custom-tab table tr td p a"):
        download = url+file.get("href")+"#{[en]:Specification Sheet}"
        if download:
            pdf.append(download)
    
    # Extract images from carousel slides using regex to capture CSS style attribute
    img = []
    for slide in soup.select('.picture-gallery .picture-wrapper .picture img'): 
        pic = slide.get('src')
        if pic:
            img.append(pic)

    sku_text = soup.select_one('.sku span.value').text.strip()

    # Extract product specification table if available
    table = soup.select_one('.custom-tab table.tableborder')
    if table:
        # Extract table header
        labels = [label.text.strip() for label in table.find_all('tr')[0].find_all('td')]
        labels = labels or [label.text.strip() for label in table.find_all('tr')[0].find_all('th')]

        # Extract every table row after the header
        rows = []
        for row in table.find_all('tr')[1:]:


            description = {
                "description": desc,
                "features": features,
                "main-category": main_category,
                "sub-category": sub_category,
                "sku": sku_text
            }

            global scans
            scans += 1

            if sku_text and title:
                products.append({
                    "title": title,
                    "source": product_url+'#'+sku_text,
                    "description": json.dumps(description, indent=4, ensure_ascii=False),
                    "images": ", ".join(img),
                    "sku": sku_text,
                    "brand": "Ness",
                    "brand_id": 11146,
                    "pdf": ", ".join(pdf)
                })

                print(f'scans: {scans} : {product_url}', sku_text)
            else:
                global na
                na += 1
                print ("error", title, product_url)

def scrape_sub_category(sub_category_url, main_category, sub_category):
    # print("Processing Sub Categories Page: ", main_category, sub_category_url)
    # print("#.", main_category, " - ", sub_category)
    # print(sub_category_url)
    # return

    # Fetch product page content
    response = requests.get(sub_category_url, headers=headers)
    soup = BeautifulSoup(response.text, 'html.parser')

    # Extract products url
    categories_link = soup.select(".category-grid.sub-category-grid .sub-category-item a")
    products_links = soup.select(".product-grid .product-item a")
    if products_links and categories_link:
        # print("Scrape Back to Main Category")
        scrape_main_category(sub_category_url, sub_category)
        return
    
    # print("Next to Product Page")
    # ?
    with ThreadPoolExecutor(max_workers=1) as executor:
        futures = [executor.submit(scrape_product, url+link.get("href"), main_category, sub_category) for link in products_links]
        for future in as_completed(futures):
            future.result()

def scrape_main_category(main_category_url, main_category):
    # print("#.", main_category)
    # print(main_category_url)
    # return
    
    # Fetch product page content
    response = requests.get(main_category_url, headers=headers)
    soup = BeautifulSoup(response.text, 'html.parser')

    # If The page is single product page it will call scrape product function
    if soup.select(".product-grid .product-item a") and main_category == "Z-Wave":
        # print("Product Page Detected!")
        scrape_sub_category(main_category_url, main_category, main_category)
        return

    sub_categories = soup.select(".category-grid.sub-category-grid .sub-category-item h2.title a")
    
    # print("Next to Sub Categories")
    # ?
    with ThreadPoolExecutor(max_workers=1) as executor:
        futures = [executor.submit(scrape_sub_category, url+sub.get("href"), main_category, sub.text.strip()) for sub in sub_categories]
        for future in as_completed(futures):
            future.result()

# STARTING POINT OF SCRAPING DATA
response = requests.get(url, headers=headers)

# If website can be retrieved or scrapped
if response.status_code == 200:
    # Fetch product page content
    soup = BeautifulSoup(response.text, 'html.parser')
    main_categories = soup.select('.categories .box .title a')
    # print("Main Categories", len(main_categories))
    # print(main_categories)
    # ?
    with ThreadPoolExecutor(max_workers=2) as executor:
        futures = [executor.submit(scrape_main_category, url+category.get('href'), category.text.strip()) for category in main_categories[7:]]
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
