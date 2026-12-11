import mysql.connector
import requests
import os
from dotenv import load_dotenv
from concurrent.futures import ThreadPoolExecutor, as_completed
import time
import base64

start_time = time.time()
table_name = "aspen_pumps_com"

load_dotenv()

auth_string = f"newproducts@schnap.com.au:{os.getenv('TOKEN_KEY')}"
encoded_auth = base64.b64encode(auth_string.encode()).decode()

headers = {
    "Authorization": f"Basic {encoded_auth}",
    "Content-Type": "application/json"
}

# Database connection
db_connection = mysql.connector.connect(
    host=os.getenv('DB_HOST'),
    user=os.getenv('DB_USER'),
    password=os.getenv('DB_PASSWORD'),
    database=os.getenv('DB_DATABASE')
)

cursor = db_connection.cursor()

def check_live_status(url):
    try:
        response = requests.get(url, headers=headers)
        response.raise_for_status()

        status = response.json().get("status")
        return status in {"R", "X"} # A and then X the last R
    except Exception as e:
        print(f"[check_live_status] Error on {url}: {e}")
        return False

def update_price(result):
    id, csc_id, price3 = result

    product_url = "https://schnap.com.au/api/products/"+str(csc_id)
    
    if not check_live_status(product_url):
        return
    
    price3 = float(price3) if price3 is not None else None
    
    url = "https://schnap.com.au/api/prices/"+str(csc_id)
    
    csc_request = {
        "Tier3": {
            "lower_limit": 1,
            "price": price3
        }
    }

    try:
        response = requests.put(url, json=csc_request, headers=headers)
        response.raise_for_status()

        data = response.json()
        print("response: ", csc_id, data)

    except requests.exceptions.RequestException as e:
        print(f"Error: {e}")

query = f"""
    SELECT
        id,
        csc_id,
        price3
    FROM
        {table_name}
    WHERE
        csc_id IS not NULL
        and price3 is not null  and sku IN ('PVC12MM','PVC16MM','PVC19MM','PVC25MM','PVC3MM','PVC4MM','PVC6MM','PVC8MM','PVC10MM')
        ORDER BY id ASC
"""

cursor.execute(query)
results = cursor.fetchall()

print(f"Total {len(results)}")
with ThreadPoolExecutor(max_workers=16) as executor:
    futures = [executor.submit(update_price, result) for result in results]
    for future in as_completed(futures):
        future.result()

print(f"post to cs cart success!")

cursor.close()
db_connection.close()

execution_time = time.time() - start_time
print(f"Time taken: {execution_time:.2f} seconds")