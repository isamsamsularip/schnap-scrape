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
table_name = "rockwellautomation_com"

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
    try:
        id, sku, csc_id, images, csc_request = result

        if not csc_request:
            print(f"❌ SKU {sku} tidak punya csc_request")
            return

        csc_request = json.loads(csc_request)

        csc_request["main_pair"]["detailed"]["image_path"] = images

        url = f"https://schnap.com.au/api/products/{csc_id}"

        auth_string = f"newproducts@schnap.com.au:{os.getenv('TOKEN_KEY')}"
        encoded_auth = base64.b64encode(auth_string.encode()).decode()

        headers = {
            "Authorization": f"Basic {encoded_auth}",
            "Content-Type": "application/json"
        }

        response = requests.put(url, json=csc_request, headers=headers, timeout=60)
        response.raise_for_status()

        data = response.json()
        print(f"✅ Success SKU {sku} → Product ID: {data.get('product_id')}")

    except requests.exceptions.RequestException as e:
        print(f"❌ Request Error SKU {sku}: {e}")
    except Exception as e:
        print(f"❌ General Error SKU {sku}: {e}")


# Query data
query = f"""
    SELECT
        id,
        sku,
        csc_id,
        images,
        csc_request
    FROM
        {table_name}
    WHERE
        csc_id IS NOT NULL  and images <> '' AND id > 4105 
"""

cursor.execute(query)
results = cursor.fetchall()

print(f"Total data ditemukan: {len(results)}")

# ===============================
# BATCH PROCESSING CONFIG
# ===============================
batch_size = 10
batch_delay = 2

total_batches = (len(results) + batch_size - 1) // batch_size

for batch_num in range(total_batches):
    start = batch_num * batch_size
    end = start + batch_size
    batch_results = results[start:end]

    print(f"\n🚀 Mulai batch #{batch_num + 1}/{total_batches} — total {len(batch_results)} data")

    with ThreadPoolExecutor(max_workers=10) as executor:
        futures = [
            executor.submit(put_curation_to_live, result)
            for result in batch_results
        ]

        for future in as_completed(futures):
            future.result()

    print(f"✅ Batch #{batch_num + 1} selesai. Delay {batch_delay} detik...\n")
    time.sleep(batch_delay)

print("🎉 Semua batch selesai!")

cursor.close()
db_connection.close()

execution_time = time.time() - start_time
print(f"Time taken: {execution_time:.2f} seconds")