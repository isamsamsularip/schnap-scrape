import csv
import mysql.connector
import json
import requests
import os
import re
from dotenv import load_dotenv
from concurrent.futures import ThreadPoolExecutor, as_completed
import time
from bs4 import BeautifulSoup
from difflib import SequenceMatcher

start_time = time.time()
products = []
data =[]
table_name = "connected_switchgear_com_au"

load_dotenv()
scans = 0;
poa = 0;
skips = 0;

db_connection = mysql.connector.connect(
    host=os.getenv('DB_HOST'),
    user=os.getenv('DB_USER'),
    password=os.getenv('DB_PASSWORD'),
    database=os.getenv('DB_DATABASE'),
    connection_timeout=6000
)

cursor = db_connection.cursor()

def update_products(data):
    for item in data:
        query = f"""
            UPDATE {table_name}
            SET 
                sku = %s,
                price1 = %s,
                price2 = %s,
                price3 = %s
            WHERE id = %s;
        """

        cursor.execute(query, (item["sku"], item["price1"], item["price2"], item["price3"], item["id"]))
        db_connection.commit()

def task(result):
    id, title, source, osku, cgpt_response, brand, sku, images, category_score, brand_id = result

    osku = osku.replace('"', '')

    file = open('./assets/pre-processed-connectedswitchgear-price-data.csv', encoding='utf-8')
    reader = csv.reader(file)

    global scans

    for row in reader:
        if osku.strip() == row[0].strip():
            sku_n = row[0].strip()
            price1 = round(float(row[2].strip()), 1)
            price2 = round(float(row[3].strip()), 1)
            price3 = round(float(row[4].strip()), 1)
            title = row[1].strip()
            
            scans += 1
            print("scan:", scans, osku.strip(), price1, price2, price3)

            products.append({
                "id": id,
                "sku": osku.strip(),
                "price1": price1,
                "price2": price2,
                "price3": price3,
                "title": title
            })

            return


    # file = open('./assets/pre-processed-connectedswitchgear-price-data.csv', encoding='utf-8')
    # reader = csv.reader(file)
    # next(reader)

    # for row in reader:
    #     if osku.strip() != "-":
    #         a = osku.strip().replace('/', '').replace('-', '').replace(' ', '').strip()
    #         b = row[0].strip().replace('/', '').replace('-', '').replace(' ', '').strip()
    #         ab = SequenceMatcher(None, a, b).ratio()
    #         ba = SequenceMatcher(None, b, a).ratio()

    #         sku_n = row[0].strip()
    #         price1 = round(float(row[2].strip()), 1)
    #         price2 = round(float(row[3].strip()), 1)
    #         price3 = round(float(row[4].strip()), 1)
    #         title = row[1].strip()

    #         if a.startswith(b) or b.startswith(a) :
    #             scans += 1
    #             print("scan:", scans, osku.strip(), price1, price2, price3)
    #             print("start with:", osku.strip(), row[0].strip())

    #             products.append({
    #                 "id": id,
    #                 "sku": osku.strip(),
    #                 "price1": price1,
    #                 "price2": price2,
    #                 "price3": price3,
    #                 "title": title
    #             })

    #             return

    #         if a.endswith(b) or b.endswith(a) :
    #             scans += 1
    #             print("scan:", scans, osku.strip(), price1, price2, price3)
    #             print("end with:", osku.strip(), row[0].strip())

    #             products.append({
    #                 "id": id,
    #                 "sku": osku.strip(),
    #                 "price1": price1,
    #                 "price2": price2,
    #                 "price3": price3,
    #                 "title": title
    #             })

    #             return

    #         if ab > 0.9 or ba > 0.9:
    #             print("similar:", osku.strip(), row[0].strip())

    #             return

    global skips
    skips += 1
    print("skip:", skips, osku.strip())

query = f"""
    SELECT id, title, source, description->'$.sku' as osku, cgpt_response, brand, sku, images, category_score, brand_id
    FROM {table_name}
    ORDER BY id ASC
"""

cursor.execute(query)
results = cursor.fetchall()

with ThreadPoolExecutor() as executor:
    futures = [executor.submit(task, result) for result in results]
    for future in as_completed(futures):
        future.result()

#a = [task(result) for result in results]

update_products(products)

cursor.close()
db_connection.close()

execution_time = time.time() - start_time
print("HTML generation complete!")
print(f"Time taken: {execution_time:.2f} seconds")
print("scans: ", scans)
print("poa: ", poa)
print("skips: ", skips)