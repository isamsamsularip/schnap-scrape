import mysql.connector
import json
import requests
import os
from dotenv import load_dotenv
import time
import base64
from decimal import Decimal

start_time = time.time()
table_name = "nhp_allen"

load_dotenv()

BATCH_SIZE = 5
DELAY_PER_REQUEST = 2   # detik, bisa naikkan kalau perlu

# ======================================
# DB CONNECTION
# ======================================
db_connection = mysql.connector.connect(
    host=os.getenv('DB_HOST'),
    user=os.getenv('DB_USER'),
    password=os.getenv('DB_PASSWORD'),
    database=os.getenv('DB_DATABASE')
)

cursor = db_connection.cursor()

# ======================================
# POST TO CSC
# ======================================
def post_curation_to_live(result):
    id, sku, csc_id, title, csc_request, price1, price2 = result

    csc_request = json.loads(csc_request)
    csc_request["list_price"] = float(price1) if isinstance(price1, Decimal) else price1
    csc_request["price"] = float(price2) if isinstance(price2, Decimal) else price2

    url = "https://schnap.com.au/api/vendors/17233/products?_d=products"

    auth_string = f"newproducts@schnap.com.au:{os.getenv('TOKEN_KEY')}"
    encoded_auth = base64.b64encode(auth_string.encode()).decode()

    headers = {
        "Authorization": f"Basic {encoded_auth}",
        "Content-Type": "application/json"
    }

    try:
        response = requests.post(url, json=csc_request, headers=headers, timeout=30)
        response.raise_for_status()

        data = response.json()
        product_id = data.get("product_id")

        print(f"✅ Success SKU: {sku} | CSC ID: {product_id}")

        update_curations(id, product_id)

    except requests.exceptions.RequestException as e:
        print(f"❌ Error SKU {sku}: {e}")

    time.sleep(DELAY_PER_REQUEST)


# ======================================
# UPDATE DB
# ======================================
def update_curations(id, csc_id):
    query = f"""
        UPDATE {table_name}
        SET csc_id = %s
        WHERE id = %s;
    """
    cursor.execute(query, (csc_id, id))
    db_connection.commit()


# ======================================
# MAIN LOOP (BATCH 10)
# ======================================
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
            csc_id IS NULL
            AND price2 IS NOT NULL and id >= 1861 and id < 2161
        ORDER BY id ASC
        LIMIT {BATCH_SIZE}
    """

    cursor.execute(query)
    results = cursor.fetchall()

    if not results:
        print("🎉 Semua data sudah dipost.")
        break

    print(f"\n🚀 Processing batch of {len(results)}")

    for result in results:
        post_curation_to_live(result)

print("\n==============================")
print("post to cs cart success!")
execution_time = time.time() - start_time
print(f"Time taken: {execution_time:.2f} seconds")

cursor.close()
db_connection.close()
