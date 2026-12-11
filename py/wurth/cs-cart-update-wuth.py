import mysql.connector
import json
import requests
import os
import time
import base64
import random
from dotenv import load_dotenv
from concurrent.futures import ThreadPoolExecutor, as_completed
from decimal import Decimal

# ===============================
# CONFIG
# ===============================
start_time = time.time()
table_name = "wurth_com_au3"
batch_size = 500          # jumlah data per batch
max_workers = 10          # jumlah thread paralel
sleep_per_request = 0.3   # jeda antar request (detik)
sleep_per_batch = 3       # jeda antar batch (detik)
max_retries = 3           # jumlah percobaan ulang jika gagal

load_dotenv()

# ===============================
# Database connection
# ===============================
db_connection = mysql.connector.connect(
    host=os.getenv('DB_HOST'),
    user=os.getenv('DB_USER'),
    password=os.getenv('DB_PASSWORD'),
    database=os.getenv('DB_DATABASE')
)
cursor = db_connection.cursor()

# ===============================
# Function untuk kirim ke API
# ===============================
def put_curation_to_live(result):
    id, sku, csc_id, title, csc_request, price1, price2 = result

    try:
        csc_request = json.loads(csc_request)
    except Exception:
        print(f"❌ JSON decode error untuk SKU {sku}")
        return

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

    # Retry loop
    for attempt in range(1, max_retries + 1):
        try:
            response = requests.put(url, json=csc_request, headers=headers, timeout=15)
            response.raise_for_status()
            data = response.json()
            print(f"✅ SKU {sku} updated (product_id: {data.get('product_id')})")
            break  # sukses, keluar dari loop retry
        except requests.exceptions.RequestException as e:
            print(f"⚠️ Error attempt {attempt}/{max_retries} untuk SKU {sku}: {e}")
            if attempt < max_retries:
                time.sleep(random.uniform(1, 3))  # jeda acak sebelum retry
            else:
                print(f"❌ Gagal permanen untuk SKU {sku}")
        finally:
            time.sleep(sleep_per_request)  # jeda antar request

# ===============================
# Ambil data dari database
# ===============================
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
        csc_id IS NOT NULL
        AND cgpt_response IS NOT NULL
"""
cursor.execute(query)
results = cursor.fetchall()
total_rows = len(results)
print(f"Total data yang akan diproses: {total_rows}")

# ===============================
# Proses per batch
# ===============================
for i in range(0, total_rows, batch_size):
    batch = results[i:i + batch_size]
    batch_num = (i // batch_size) + 1
    print(f"\n🚀 Memproses batch {batch_num} ({len(batch)} data)...")

    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        futures = [executor.submit(put_curation_to_live, result) for result in batch]
        for future in as_completed(futures):
            future.result()

    print(f"✅ Batch {batch_num} selesai, jeda {sleep_per_batch} detik...\n")
    time.sleep(sleep_per_batch)

# ===============================
# Selesai
# ===============================
cursor.close()
db_connection.close()

execution_time = time.time() - start_time
print(f"🎉 Semua selesai! Total waktu: {execution_time:.2f} detik untuk {total_rows} data.")
