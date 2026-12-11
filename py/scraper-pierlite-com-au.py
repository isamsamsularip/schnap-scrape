import asyncio
from playwright.async_api import async_playwright
import time
from bs4 import BeautifulSoup
import json
from threading import Lock
from dotenv import load_dotenv
import re
import mysql.connector
import os

load_dotenv()
data_lock = Lock()
start_time = time.time()
scans = 0;
skips = 0;
na = 0;
sna = 0;
url = "https://pierlite.com.au"
ws = "ws://127.0.0.1:9222/devtools/browser/def43ba5-7cc3-4396-8039-e2f702f7253f"
semaphore = asyncio.Semaphore(1)  # Batasi hanya 5 worker berjalan bersamaan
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
        INSERT INTO pierlite_com_au (title, source, description, images, sku, brand, brand_id, main_category, sub_category)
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

async def scrape_product(product_url, tab):
    with data_lock:
        if product_url in data:
            global skips
            skips += 1
            print(f"Skips: {skips} : {product_url}")
            return
        else:
            data.append(product_url)

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        context = await browser.new_context()
        page = await context.new_page()

        # browser = await p.chromium.connect_over_cdp(ws)
        # context = browser.contexts[0]
        # page = context.pages[tab]

        product_url = url + product_url

        await page.goto(product_url)
        await page.wait_for_load_state("networkidle")

        html = await page.content()
        soup = BeautifulSoup(html, 'html.parser')

        title = soup.select_one('#x0478920497').text.strip()

        desc = soup.select_one('#c_xb28bbe9a8c_a').text.strip()
        desc = re.sub(r'\n{2,}', '. ', desc)
        desc = re.sub(r'\n', ' ', desc)
        desc = re.sub(r' {2,}', ' ', desc)
        desc = re.sub(r'. {2,}', '. ', desc)

        categories = soup.select('[role="menuitem"]')

        sub_category = categories[2].text.strip()
        main_category = categories[3].text.strip()

        slides = soup.select(".swiper-slide img")
        img = [url+slide["src"] for slide in slides]

        items = soup.select('ul.list > li')

        global scans
        for item in items:
            attr = []
            for li in item.find_all("li"):
                label = li.find("label")
                value = li.find("span")
                if label and value and value.text.strip() != "":
                    attr.append({"label": label.text.strip(), "value": value.text.strip()})

            description = {
                "description": desc,
                "sub-category": sub_category,
                "main-category": main_category,
                "attributes": attr,
                "sku": attr[0]['value']
            }

            products.append({
                "title": title,
                "source": product_url+"#"+attr[0]['value'],
                "description": json.dumps(description, indent=4, ensure_ascii=False),
                "images": ', '.join(img),
                "sku": attr[0]['value'],
                "brand": 'Pierlite',
                "brand_id": 18,
                "main-category": main_category,
                "sub_category": sub_category
            })

            scans += 1
            print(f"scans: {scans} : {product_url}#{attr[0]['value']}")

def get_links_from_json():
    with open('assets/pre-processed-pierlite-data.json', 'r') as file:
        return json.load(file)

async def process_links(tab):
    links = get_links_from_json()
    for i in range(tab, len(links["result"]["products"]), 30):
        await scrape_product(links["result"]["products"][i]["href"], tab)

async def main():
    tasks = [
        asyncio.create_task(process_links(0)),
        asyncio.create_task(process_links(1)),
        asyncio.create_task(process_links(2)),
        asyncio.create_task(process_links(3)),
        asyncio.create_task(process_links(4)),
        asyncio.create_task(process_links(5)),
        asyncio.create_task(process_links(6)),
        asyncio.create_task(process_links(7)),
        asyncio.create_task(process_links(8)),
        asyncio.create_task(process_links(9)),
        asyncio.create_task(process_links(10)),
        asyncio.create_task(process_links(11)),
        asyncio.create_task(process_links(12)),
        asyncio.create_task(process_links(13)),
        asyncio.create_task(process_links(14)),
        asyncio.create_task(process_links(15)),
        asyncio.create_task(process_links(16)),
        asyncio.create_task(process_links(17)),
        asyncio.create_task(process_links(18)),
        asyncio.create_task(process_links(19)),
        asyncio.create_task(process_links(20)),
        asyncio.create_task(process_links(21)),
        asyncio.create_task(process_links(22)),
        asyncio.create_task(process_links(23)),
        asyncio.create_task(process_links(24)),
        asyncio.create_task(process_links(25)),
        asyncio.create_task(process_links(26)),
        asyncio.create_task(process_links(27)),
        asyncio.create_task(process_links(28)),
        asyncio.create_task(process_links(29)),
    ]
    await asyncio.gather(*tasks)

    # links = get_links_from_json()
    # for link in links["result"]["products"]:
    #     await scrape_product(link["href"], 0)

    insert_products(products)

    execution_time = time.time() - start_time
    print("Scraping complete!")
    print(f"Time taken: {execution_time:.2f} seconds")
    print("scans: ", scans)
    print("skips: ", skips)
    print("na: ", na)

asyncio.run(main())
