import mysql.connector
import json
import requests
import os
from dotenv import load_dotenv
from concurrent.futures import ThreadPoolExecutor, as_completed
from decimal import Decimal
import time
import base64
import traceback

# ======================================
# CONFIG
# ======================================
start_time = time.time()
table_name = "sick_com_au_batch3"
batch_limit = 500          # jumlah data per batch
max_workers = 15           # jumlah thread paralel
batch_delay = 3            # jeda antar batch (detik)
error_log_file = "error_log.txt"
success_log_file = "success_log.txt"
# ======================================

load_dotenv()

# Fungsi koneksi database
def get_connection():
    return mysql.connector.connect(
        host=os.getenv('DB_HOST'),
        user=os.getenv('DB_USER'),
        password=os.getenv('DB_PASSWORD'),
        database=os.getenv('DB_DATABASE'),
        autocommit=False
    )

# Fungsi utama untuk PUT dan update DB
def put_curation_to_live(result):
    id, sku, csc_id, title, csc_request, price1, price2 = result

    try:
        # Convert Decimal → float
        csc_request = json.loads(csc_request)
        if isinstance(price1, Decimal):
            price1 = float(price1)
        if isinstance(price2, Decimal):
            price2 = float(price2)
        csc_request["list_price"] = price1
        csc_request["price"] = price2

        # Siapkan request PUT
        url = f"https://schnap.com.au/api/products/{csc_id}"
        auth_string = f"newproducts@schnap.com.au:{os.getenv('TOKEN_KEY')}"
        encoded_auth = base64.b64encode(auth_string.encode()).decode()

        headers = {
            "Authorization": f"Basic {encoded_auth}",
            "Content-Type": "application/json"
        }

        # Kirim PUT ke API
        response = requests.put(url, json=csc_request, headers=headers, timeout=30)
        response.raise_for_status()
        data = response.json()

        print(f"✅ Success update product_id: {data.get('product_id')} (id={id})")

        # Update p3 = 1 kalau sukses
        conn = get_connection()
        cur = conn.cursor()
        cur.execute(f"UPDATE {table_name} SET p3 = 1 WHERE id = %s", (id,))
        conn.commit()
        cur.close()
        conn.close()

        # log sukses
        with open(success_log_file, "a", encoding="utf-8") as f:
            f.write(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] id={id}, product_id={data.get('product_id')}\n")

    except Exception as e:
        err_detail = traceback.format_exc()
        print(f"❌ Error on id {id}: {e}")
        # simpan error ke file
        with open(error_log_file, "a", encoding="utf-8") as f:
            f.write(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] id={id}, error={e}\n{err_detail}\n")

# Ambil batch data dari DB
def process_batch():
    conn = get_connection()
    cursor = conn.cursor()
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
            AND p3 IS NULL
        LIMIT {batch_limit}
    """
    cursor.execute(query)
    results = cursor.fetchall()
    cursor.close()
    conn.close()
    return results

# =============================
# MAIN LOOP
# =============================
batch_num = 1
while True:
    results = process_batch()
    if not results:
        print("✅ Semua data selesai diproses.")
        break

    print(f"\n🚀 Mulai batch #{batch_num} — total data: {len(results)}")

    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        futures = [executor.submit(put_curation_to_live, result) for result in results]
        for future in as_completed(futures):
            future.result()

    print(f"✅ Batch #{batch_num} selesai. Menunggu {batch_delay} detik sebelum lanjut...\n")
    time.sleep(batch_delay)
    batch_num += 1

print("🎉 Semua data sudah dikirim ke CS Cart!")

execution_time = time.time() - start_time
print(f"⏱️ Total waktu: {execution_time:.2f} detik")
