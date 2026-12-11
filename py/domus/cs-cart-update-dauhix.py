import mysql.connector
import json
import requests
import os
from dotenv import load_dotenv
from decimal import Decimal
import time
import base64

start_time = time.time()
table_name = "domuslighting_com_au3"

load_dotenv()

BATCH_SIZE = 10
DELAY_PER_REQUEST = 1
DELAY_PER_BATCH = 5

last_id = 0  # 🔥 penting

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

    url = f"https://schnap.com.au/api/products/{csc_id}"

    auth_string = f"newproducts@schnap.com.au:{os.getenv('TOKEN_KEY')}"
    encoded_auth = base64.b64encode(auth_string.encode()).decode()

    headers = {
        "Authorization": f"Basic {encoded_auth}",
        "Content-Type": "application/json"
    }

    try:
        response = requests.put(url, json=csc_request, headers=headers, timeout=30)
        response.raise_for_status()

        data = response.json()
        print(f"✅ Updated SKU: {sku} | ID: {data.get('product_id')}")

    except requests.exceptions.RequestException as e:
        print(f"❌ Error SKU {sku}: {e}")

    time.sleep(DELAY_PER_REQUEST)


while True:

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
            csc_id IS NOT NULL AND SKU IN('49300','10022','10023','10109','10097','56031','10083','10209','10101','10566','21410','10903','10065','52556')
            AND id > {last_id}
        ORDER BY id ASC
        LIMIT {BATCH_SIZE}
    """

    cursor.execute(query)
    results = cursor.fetchall()

    if not results:
        print("🎉 Semua data selesai diupdate.")
        break

    print(f"\n🚀 Processing batch of {len(results)}")

    for result in results:
        put_curation_to_live(result)
        last_id = result[0]   # 🔥 update id terakhir

    print(f"⏳ Break {DELAY_PER_BATCH} detik sebelum batch berikutnya...\n")
    time.sleep(DELAY_PER_BATCH)

print("\n==============================")
print("PUT to CS Cart success!")
execution_time = time.time() - start_time
print(f"Time taken: {execution_time:.2f} seconds")

cursor.close()
db_connection.close()
