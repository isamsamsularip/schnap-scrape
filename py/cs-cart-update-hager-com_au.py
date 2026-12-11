import mysql.connector
import json
import requests
import os
import csv
from dotenv import load_dotenv
from concurrent.futures import ThreadPoolExecutor, as_completed
import time
import base64

start_time = time.time()
table_name = "hager_com_au"

load_dotenv()

# Database connection
db_connection = mysql.connector.connect(
    host=os.getenv('DB_HOST'),
    user=os.getenv('DB_USER'),
    password=os.getenv('DB_PASSWORD'),
    database=os.getenv('DB_DATABASE')
)

cursor = db_connection.cursor()

def check_live_status(url, headers):
    try:
        response = requests.get(url, headers=headers)
        response.raise_for_status()

        data = response.json()

        if (data.get("status") == "R" or data.get("status") == "X") and data.get("company_id") == "2":
            print("response: ", data.get("product_code"), data.get("status"), data.get("company_id"))
            return 1
    except requests.exceptions.RequestException as e:
        print(f"Error: {e}")
    
    return 0

def put_curation_to_live(result):
    id, sku, csc_id, title, csc_request, price1, price2 = result

    csc_request = json.loads(csc_request)
    csc_request["list_price"] = price1
    csc_request["price"] = price2

    url = "https://schnap.com.au/api/products/"+str(csc_id)
    auth_string = "newproducts@schnap.com.au:v05HV5UrT56yOT1irB3e38BI03V496T8"
    encoded_auth = base64.b64encode(auth_string.encode()).decode()

    headers = {
        "Authorization": f"Basic {encoded_auth}",
        "Content-Type": "application/json"
    }

    if check_live_status(url, headers):
        try:
            response = requests.put(url, json=csc_request, headers=headers)
            response.raise_for_status()

            data = response.json()
            print("response: ", id,  data.get("product_id"))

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
        csc_id is not null
        and category_score is not null
"""

cursor.execute(query)
results = cursor.fetchall()

with ThreadPoolExecutor(max_workers=30) as executor:
    futures = [executor.submit(put_curation_to_live, result) for result in results]
    for future in as_completed(futures):
        future.result()

print(f"update to cs cart success!")

cursor.close()
db_connection.close()

execution_time = time.time() - start_time
print(f"Time taken: {execution_time:.2f} seconds")
