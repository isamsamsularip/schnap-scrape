import mysql.connector
import json
import requests
import os
import csv
from dotenv import load_dotenv
from concurrent.futures import ThreadPoolExecutor, as_completed
from decimal import Decimal
import time
import base64

start_time = time.time()
table_name = "aspen_pumps_com"

load_dotenv()

# Database connection
db_connection = mysql.connector.connect(
    host=os.getenv('DB_HOST'),
    user=os.getenv('DB_USER'),
    password=os.getenv('DB_PASSWORD'),
    database=os.getenv('DB_DATABASE')
)

cursor = db_connection.cursor()

def put_curation_to_live(result):
    id, sku, csc_id, title, csc_request, price1, price2 = result

    csc_request = json.loads(csc_request)
    if isinstance(price1, Decimal):
        price1 = float(price1)
    if isinstance(price2, Decimal):
        price2 = float(price2)
    csc_request["list_price"] = price1
    csc_request["price"] = price2

    url = "https://schnap.com.au/api/products/"+str(csc_id)
    auth_string = f"newproducts@schnap.com.au:{os.getenv('TOKEN_KEY')}"
    encoded_auth = base64.b64encode(auth_string.encode()).decode()

    headers = {
        "Authorization": f"Basic {encoded_auth}",
        "Content-Type": "application/json"
    }

    try:
        response = requests.put(url, json=csc_request, headers=headers)
        response.raise_for_status()

        data = response.json()
        print("response: ", data.get("product_id"))

    except requests.exceptions.RequestException as e:
        print(f"Error: {e}")

query = f"""
    SELECT
        id,
        sku,
        csc_id,
        title,
        csc_request,
        price1,
        price2
    FROM
        {table_name}
    WHERE
        csc_id is not null and sku IN ('PVC12MM','PVC16MM','PVC19MM','PVC25MM','PVC3MM','PVC4MM','PVC6MM','PVC8MM','PVC10MM')
"""

cursor.execute(query)
results = cursor.fetchall()

with ThreadPoolExecutor(max_workers=30) as executor:
    futures = [executor.submit(put_curation_to_live, result) for result in results]
    for future in as_completed(futures):
        future.result()

print(f"post to cs cart success!")

cursor.close()
db_connection.close()

execution_time = time.time() - start_time
print(f"Time taken: {execution_time:.2f} seconds")
