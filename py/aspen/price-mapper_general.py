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

start_time = time.time()
products = []
data =[]
table_name = "clipsal_com2"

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
                description = %s,
                price0 = %s,
                price1 = %s,
                price2 = %s,
                price3 = %s
            WHERE id = %s;
        """

        cursor.execute(query, (item["description"], item["price0"], item["price1"], item["price2"], item["price3"], item["id"]))
        db_connection.commit()

def task(result):
    id, title, source, description, cgpt_response, brand, sku, images, category_score, brand_id = result

    file = open('../assets/pre-processed-repelec2-price-data.csv', encoding='utf-8')
    reader = csv.reader(file)

    for row in reader:
        # if sku.strip() == row[4].strip():
        #     cost = row[7].strip()
        if sku.strip() == row[0].strip():
            cost = row[3].strip()

            if cost=="POA":
                description = ''
                price0 = 0
                price1 = 0
                price2 = 0
                price3 = 0

                global poa
                poa += 1
                print("poa:", sku.strip(), cost, price0, price1, price2, price3)

            else:
                description = row[1]
             # Versi langsung tanpa fungsi
                price0 = round(float(row[2].strip().replace('"', '').replace(',', '.')), 1) if row[2] else None
                price1 = round(float(row[3].strip().replace('"', '').replace(',', '.')), 1) if row[3] else None
                price2 = round(float(row[4].strip().replace('"', '').replace(',', '.')), 1) if row[4] else None
                price3 = round(float(row[5].strip().replace('"', '').replace(',', '.')), 1) if row[5] else None
            #     description = row[5]
            #  # Versi langsung tanpa fungsi
            #     price0 = round(float(row[6].strip().replace('"', '').replace(',', '.')), 1) if row[6] else None
            #     price1 = round(float(row[7].strip().replace('"', '').replace(',', '.')), 1) if row[7] else None
            #     price2 = round(float(row[8].strip().replace('"', '').replace(',', '.')), 1) if row[8] else None
            #     price3 = round(float(row[9].strip().replace('"', '').replace(',', '.')), 1) if row[9] else None
                
                global scans
                scans += 1
                print("scan:", sku.strip(), cost, price0, price1, price2, price3)


            products.append({
                "id": id,
                "description": description,
                "price0": price0,
                "price1": price1,
                "price2": price2,
                "price3": price3,
            })

            return

    global skips
    skips += 1
    print("skip:", sku.strip())

query = f"""
    SELECT id, title, source, description, cgpt_response, brand, sku, images, category_score, brand_id
    FROM {table_name}
    ORDER BY id ASC
"""

cursor.execute(query)
results = cursor.fetchall()

a = [task(result) for result in results]

update_products(products)

cursor.close()
db_connection.close()

execution_time = time.time() - start_time
print("HTML generation complete!")
print(f"Time taken: {execution_time:.2f} seconds")
print("scans: ", scans)
print("poa: ", poa)
print("skips: ", skips)