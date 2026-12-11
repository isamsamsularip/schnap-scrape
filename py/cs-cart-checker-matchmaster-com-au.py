import mysql.connector
import json
import requests
import os
import csv
from dotenv import load_dotenv
from concurrent.futures import ThreadPoolExecutor, as_completed
import time
import urllib.parse
import base64

start_time = time.time()
table_name = "matchmaster_com_au"

load_dotenv()

# Database connection
db_connection = mysql.connector.connect(
    host=os.getenv('DB_HOST'),
    user=os.getenv('DB_USER'),
    password=os.getenv('DB_PASSWORD'),
    database=os.getenv('DB_DATABASE')
)

cursor = db_connection.cursor()

def checker(result):
    id, sku = result
    url = "https://schnap.com.au/api/2.0/products?pcode="+urllib.parse.quote(sku)+"&nocache=1"
    #auth_string = "vendor@schnap.com.au:5V3N8Oj9Z2Uva84KyjDgdtts5gj4vNkM"
    auth_string = "newproducts@schnap.com.au:v05HV5UrT56yOT1irB3e38BI03V496T8"
    encoded_auth = base64.b64encode(auth_string.encode()).decode()

    headers = {
        "Authorization": f"Basic {encoded_auth}",
        "Content-Type": "application/json"
    }

    response = requests.get(url, headers=headers)
    response.raise_for_status()
    results = response.json()
    count = sum(1 for product in results["products"] if product["product_code"] == sku)

    if count:
        print(results["products"][0]["status"],sku, count, url,results["products"][0]["product_id"],results["products"][0]["company_id"]   )
    else:
        print(sku, count)

query = f"""
    SELECT
        id,
        sku
    FROM
        {table_name}
    ORDER BY id ASC
"""

cursor.execute(query)
results = cursor.fetchall()

with ThreadPoolExecutor(max_workers=10) as executor:
    futures = [executor.submit(checker, result) for result in results]
    for future in as_completed(futures):
        future.result()

print(f"check to cs cart success!")

cursor.close()
db_connection.close()

execution_time = time.time() - start_time
print(f"Time taken: {execution_time:.2f} seconds")
