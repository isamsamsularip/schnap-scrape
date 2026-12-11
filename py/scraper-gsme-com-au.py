from dotenv import load_dotenv
import requests
import json
import sys
import mysql.connector
from bs4 import BeautifulSoup
from concurrent.futures import ThreadPoolExecutor, as_completed
import os
print("os loaded")
import time
import re
import threading
import random

load_dotenv()
data_lock = threading.Lock()
start_time = time.time()
scans = 0;
skips = 0;

url = "https://www.gsme.com.au"
headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36"}
products = []
data = []

writing_lock = threading.Lock()
writing_steps = 10
shut_threshold = 80000
products_counter = 0
shutdown_flag = threading.Event() 


def get_db_connection():
    return mysql.connector.connect(
        host=os.getenv('DB_HOST'),
        user=os.getenv('DB_USER'),
        password=os.getenv('DB_PASSWORD'),
        database=os.getenv('DB_DATABASE')
    )


db = get_db_connection()
cursor = db.cursor()

def insert_products():
    global products
    global db
    global cursor
    if len(products) == 0:
        return

    values_to_insert = [
        (product['title'], product['source'], product['description'], product['images'], 
        product['sku'], product['brand'], product['brand_id'], product['attachments']) 
        for product in products
    ]

    query = """
        INSERT INTO curations (title, source, description, images, sku, brand, brand_id, attachments)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
        ON DUPLICATE KEY UPDATE 
            title = VALUES(title),
            description = VALUES(description), 
            images = VALUES(images), 
            attachments = VALUES(attachments)
    """

    # flat_data = [item for sublist in products for item in sublist.values()]
    if len(values_to_insert) > 0:
        return
    
    cursor.executemany(query, values_to_insert)
    db.commit()

    print("products written: " + str(len(products)))
    products = []
    

def get_image(soup, product_url):
    img = {}
    sk= soup.select_one('.store_product_form h1[itemprop=name]')
    if sk == None:
        print("no sku:", product_url)
        return img
    
    pageSku =  re.split('-|_| ', sk.text.lower().strip())[0].strip()

    im = soup.select('a.zoom_icon')
    if im == None:
        print("no images:", product_url)
    for v in im:
        value = v['href']
        key = re.split('-|_', v['href'].split("__")[0].split("/")[-1])[0]  #sample:: https://www.gsme.com.au/uploads/products/2925/pusw4g66bk-2__large_zoom.jpg
        if key in img:
            if key != pageSku:
                img[pageSku].append(value)
            img[key].append(value)
        else:
            if key != pageSku:
                img[pageSku]=[value]
            img[key] = [value]

    return img

def get_variant(soup, product_url):
    variant = {}
    entry = soup.select_one('input[name=entry_id]')
    if entry == None:
        print("no entry:", product_url)
        return variant
    entry_id = entry["value"]
    entrydata = json.loads( (soup.select_one('.product_detail_right').findChildren('script',recursive=False)[0].text.strip()).split(f"ExpressoStore.products[{entry_id}]=")[1].split(";")[0])

    if len(entrydata['modifiers']) > 0:
        for vari in entrydata['modifiers']:
            for skuAvail in vari['options']:
                for stock in skuAvail['stock_options']:
                    eskau = stock['sku'].lower().strip() if stock['sku'] != '' else soup.select_one('.store_product_form h1[itemprop=name]').text.lower().strip()
                    eskau = re.split('-|_| ', eskau)[0].strip()

                    variant[eskau]  = {"name": vari['mod_name'],"value":skuAvail['opt_name'], "link": product_url +"#"+vari['mod_name']+"-"+skuAvail['opt_name']}

    else:
        for stock in entrydata['stock']:
            eskau = stock['sku'].lower().strip() if stock['sku'] != '' else soup.select_one('.store_product_form h1[itemprop=name]').text.lower().strip()
            eskau = re.split('-|_| ', eskau)[0].strip()

            variant[eskau]  = {"name": "", "value":stock['sku'].lower().strip(), "link": product_url +"#"+stock['sku']}
    
    return variant

def get_attachment(soup, product_url):
    attachment = []

    segs = soup.select('.tabs-content section:last-of-type')
    if len(segs) == 0:
        print("no attachments:", product_url)
        return attachment
        
    segs = segs[0]
    for attEl in segs.select('p, li'):
        label = attEl.text.strip()
        url = attEl.select_one('a')
        if url == None:
            continue
        url = url['href']
        if url.startswith('http'):
            attachment.append(url + f"#{{[en]:{ label }}}") 

    return ",".join(attachment)

def breakit():
    global shutdown_flag
    global shut_threshold
    global products
    global products_counter
    global writing_lock

    write_db()
    ret = False
    if shutdown_flag.is_set():
        ret = True
        return ret
    if products_counter > shut_threshold:
        shutdown_flag.set()
        shutdown_flag.set()
        ret = True
        return ret
    return ret

def write_db():
    global writing_lock
    global writing_steps
    global products
    if len(products) < writing_steps:
        return
    
    with writing_lock:
        insert_products()

def countdown(start_time):
    for n in range((start_time + 1)):
        y = start_time - n
        time.sleep(1)

def scrape_product(product_url, sub_category):
    global scans

    if breakit():
        return

    with data_lock:
        if product_url in data:
            global skips
            skips += 1
            print(f"Skips: {skips} : {product_url}")
            return
        else:
            data.append(product_url)

    countdown(random.randint(0, 5))

    try:
        response = requests.get(product_url, headers=headers)
    except requests.exceptions.Timeout:
        print(product_url," Request timed out!")
        return
    except requests.exceptions.RequestException as e:
        print(product_url,"Request failed:", e)
        return

    if response.status_code != 200:
        print(f"Failed to retrieve the webpage, url: {response.url}")

    soup = BeautifulSoup(response.text, 'html.parser')
    
    title = ""
    ttitle = soup.select_one('div.product_detail_right div.description')
    if ttitle != None:
        title = ttitle.text.strip()
    else:
        print("no title:", product_url)

    feature = ""
    i =1
    sections = soup.select('.tabs-content section')
    if len(sections) == 0:
        print(  "no sections "+product_url)
    for feat in sections:
        if i  == len(sections):
            break
        feature += f"{feat.text.strip()}" if feat != None else ""
        i+=1
    
    attachment = get_attachment(soup, product_url)
    img = get_image(soup, product_url)

    variants = get_variant(soup, product_url)

    boxqty = ""
    bqty = soup.select_one('.box_qty')
    if bqty != None:
        boxqty = bqty.text
        boxqty = re.findall(r'\d+', boxqty)[0].strip()

    else:
        print("no bqty:", product_url)
    if boxqty != "":
        boxqty = f" x{boxqty}"

    global products
    global products_counter

    for sku in variants:
        if variants[sku]["link"] in data:
            continue
        else:
            key = sku.lower().strip()
            key = key if key != '' else soup.select_one('.store_product_form h1[itemprop=name]').text.lower().strip()
            key =  re.split('-|_| ', key)[0].strip()

            vary = "" if variants[key]["name"] == "" else f" {variants[key]['value']}"
            
            if key not in img:
                print(" ---link--- ",product_url," --- sku ---", f"[{key}]", " --- img --- ",img)
                first_value = next(iter(img.values()))
                imgList = json.dumps(first_value)
                
            else:
                imgList = json.dumps(img[key])

            products.append({
                "title":  f"{title} {vary}{boxqty} - {key.upper()}",
                "source": variants[key]["link"],
                "description": "sub category: "+sub_category+". features: "+feature+". specification: " + vary,
                "images": imgList,
                "sku": key,
                "brand": 'Trader',
                "brand_id": 11105,
                "attachments": attachment
            })
            products_counter += 1

    scans += 1

    # print(f"scans: {scans} : {product_url}")
    breakit()

def scrape_sub_category(sub_category_url, sub_category):
    if breakit():
        return
    
    try:
        response = requests.get(sub_category_url, headers=headers)
    except requests.exceptions.Timeout:
        print(sub_category_url," Request timed out!")
        return
    except requests.exceptions.RequestException as e:
        print("Request failed:", e, sub_category_url)
        return
    if response.status_code != 200:
        print(f"Failed to retrieve the webpage, url: {sub_category_url}")
        return

    soup = BeautifulSoup(response.text, 'html.parser')

    if not soup.select('li.product_list_item a'):
        return

    print(f"Scraping category: {sub_category_url}")


    with ThreadPoolExecutor(max_workers=3) as executor:
        futures = [executor.submit(scrape_product, url + link.get('href'), sub_category) for link in soup.select('li.product_list_item a:first-of-type')]
        for future in as_completed(futures):
            if breakit():
                shutdown_flag.set()  # Set the event to signal shutdown
                executor.shutdown(wait=False)  # Stop processing new tasks
            future.result()
            #pass

def main():
    global shutdown_flag
    global db
    global cursor
    global products
    global url
    global headers
    global scans
    global skips

    response = requests.get(url, headers=headers)

    if response.status_code == 200:
        soup = BeautifulSoup(response.text, 'html.parser')
        main_categories = soup.select('nav .sf-mega-section li a')

        # with ThreadPoolExecutor(max_workers=1) as executor:
        #     futures = [executor.submit(scrape_sub_category, url + category.get('href'), category.text.strip()) for category in main_categories]

        #     for future in as_completed(futures):
        #         if shutdown_flag.is_set():
        #             break  # Stop processing new tasks

        #         future.result()
        #         if breakit() == true:
        #             shutdown_flag.set()  # Set the event to signal shutdown
        #             executor.shutdown(wait=False) 

        for category in main_categories:
            if breakit():
                break
            scrape_sub_category(url + category.get('href'), category.text.strip())

        insert_products()
        execution_time = time.time() - start_time

        print("Scraping complete!")
        print(f"Time taken: {execution_time:.2f} seconds")
        print("scans: ", scans)
        print("skips: ", skips)

        
        cursor.close()
        db.close()
    else:
        print(f"Failed to retrieve the webpage, Status Code: {response.status_code}")


# --------------- initial scrape ---------------
main()

# scrape_product("https://www.gsme.com.au/products/sockets-puma/pupp2g", "Puma Pupp2G")
