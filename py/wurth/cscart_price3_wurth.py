import mysql.connector
import requests
import os
from dotenv import load_dotenv
from concurrent.futures import ThreadPoolExecutor, as_completed
import time
import base64

# ===============================
# CONFIG
# ===============================
start_time = time.time()
table_name = "eshop_wurth_com_au_batch3"
BATCH_SIZE = 100         # jumlah data per batch
SLEEP_BETWEEN_BATCH = 5  # jeda antar batch (detik)
MAX_WORKERS = 16         # jumlah thread paralel

# ===============================
# LOAD ENV DAN AUTH
# ===============================
load_dotenv()

auth_string = f"newproducts@schnap.com.au:{os.getenv('TOKEN_KEY')}"
encoded_auth = base64.b64encode(auth_string.encode()).decode()

headers = {
    "Authorization": f"Basic {encoded_auth}",
    "Content-Type": "application/json"
}

# ===============================
# DATABASE CONNECTION
# ===============================
db_connection = mysql.connector.connect(
    host=os.getenv('DB_HOST'),
    user=os.getenv('DB_USER'),
    password=os.getenv('DB_PASSWORD'),
    database=os.getenv('DB_DATABASE')
)
cursor = db_connection.cursor()

# ===============================
# FUNGSI CEK STATUS PRODUK
# ===============================
def check_live_status(url):
    try:
        response = requests.get(url, headers=headers, timeout=10)
        response.raise_for_status()
        status = response.json().get("status")
        return status in {"R", "X"}  # hanya update jika status R atau X
    except Exception as e:
        print(f"[check_live_status] Error on {url}: {e}")
        return False

# ===============================
# FUNGSI UPDATE HARGA
# ===============================
def update_price(result):
    id, csc_id, price3 = result
    product_url = f"https://schnap.com.au/api/products/{csc_id}"

    # skip kalau status produk tidak aktif
    if not check_live_status(product_url):
        print(f"skip {csc_id} (not live)")
        return

    price3 = float(price3) if price3 is not None else None
    url = f"https://schnap.com.au/api/prices/{csc_id}"

    csc_request = {
        "Tier3": {
            "lower_limit": 1,
            "price": price3
        }
    }

    try:
        response = requests.put(url, json=csc_request, headers=headers, timeout=15)
        response.raise_for_status()
        print(f"[OK] Updated price for {csc_id}")
    except requests.exceptions.RequestException as e:
        print(f"[Error] {csc_id}: {e}")

# ===============================
# AMBIL DATA DARI DATABASE
# ===============================
query = f"""
SELECT id, csc_id, price3
FROM {table_name}
WHERE cgpt_response IS NOT NULL
  AND csc_id IS NOT NULL
  AND price3 IS NOT NULL
  and (sku LIKE '% %'
   OR sku LIKE '0%')
ORDER BY id ASC
"""
cursor.execute(query)
results = cursor.fetchall()

total_records = len(results)
print(f"Total records: {total_records}")

# ===============================
# PROSES PER BATCH
# ===============================
for batch_start in range(0, total_records, BATCH_SIZE):
    batch = results[batch_start:batch_start + BATCH_SIZE]
    print(f"\n🚀 Processing batch {batch_start // BATCH_SIZE + 1} "
          f"({len(batch)} records)...")

    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:
        futures = [executor.submit(update_price, result) for result in batch]
        for future in as_completed(futures):
            future.result()

    print(f"✅ Batch {batch_start // BATCH_SIZE + 1} done. Sleeping {SLEEP_BETWEEN_BATCH}s...\n")
    time.sleep(SLEEP_BETWEEN_BATCH)

# ===============================
# TUTUP KONEKSI
# ===============================
cursor.close()
db_connection.close()

execution_time = time.time() - start_time
print(f"\n🎉 All done! Total time: {execution_time:.2f} seconds")
