import mysql.connector
import json
import requests
import os
import csv
from dotenv import load_dotenv
from concurrent.futures import ThreadPoolExecutor, as_completed
import time
import base64
from decimal import Decimal

start_time = time.time()
table_name = "sick_com_au_batch3"

load_dotenv()

# Database connection
db_connection = mysql.connector.connect(
    host=os.getenv('DB_HOST'),
    user=os.getenv('DB_USER'),
    password=os.getenv('DB_PASSWORD'),
    database=os.getenv('DB_DATABASE')
)

cursor = db_connection.cursor()

def post_curation_to_live(id, result):
    id, sku, csc_id, title, csc_request, price1, price2 = result

    print(f"\nProcessing ID {id} (type: {type(csc_request)})")

    # --- Cek dan ubah csc_request dengan aman ---
    if csc_request is None:
        print(f"⚠️  Warning: csc_request kosong untuk id {id}")
        return

    if isinstance(csc_request, str):
        try:
            csc_request = json.loads(csc_request)
        except json.JSONDecodeError as e:
            print(f"❌ JSON decode error pada id {id}: {e}")
            return
    elif isinstance(csc_request, dict):
        # Sudah dict, tidak perlu diubah
        pass
    else:
        print(f"⚠️ Warning: csc_request bukan str atau dict pada id {id}, tipe: {type(csc_request)}")
        return

    # --- Update harga ---
    try:
        csc_request["list_price"] = float(price1) if isinstance(price1, Decimal) else price1
        csc_request["price"] = float(price2) if isinstance(price2, Decimal) else price2
    except Exception as e:
        print(f"⚠️ Gagal update harga pada id {id}: {e}")
        return

    # --- Setup request ---
    url = "https://schnap.com.au/api/vendors/17233/products?_d=products"
    auth_string = f"newproducts@schnap.com.au:{os.getenv('TOKEN_KEY')}"
    encoded_auth = base64.b64encode(auth_string.encode()).decode()

    headers = {
        "Authorization": f"Basic {encoded_auth}",
        "Content-Type": "application/json"
    }

    # --- Kirim data ke API ---
    try:
        response = requests.post(url, json=csc_request, headers=headers)
        response.raise_for_status()

        data = response.json()
        product_id = data.get("product_id")

        print(f"✅ ID {id} sukses dikirim, Product ID: {product_id}")

        update_curations(id, product_id)

    except requests.exceptions.RequestException as e:
        print(f"❌ Error saat kirim ID {id}: {e}")
    except json.JSONDecodeError:
        print(f"❌ Gagal decode response JSON untuk ID {id}")
    except Exception as e:
        print(f"❌ Unexpected error pada ID {id}: {e}")

def update_curations(id, csc_id):
    query = f"""
        UPDATE {table_name}
        SET csc_id = %s
        WHERE id = %s;
    """

    print("Curation Updated:", csc_id)

    cursor.execute(query, (csc_id, id))
    db_connection.commit()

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
        and price2 is not null
    ORDER BY id ASC
    limit 5000
"""

cursor.execute(query)
results = cursor.fetchall()

for result in results:
    post_curation_to_live(id, result)

print(f"post to cs cart success!")

cursor.close()
db_connection.close()

execution_time = time.time() - start_time
print(f"Time taken: {execution_time:.2f} seconds")
