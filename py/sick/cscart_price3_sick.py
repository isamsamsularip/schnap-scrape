import mysql.connector
import requests
import os
from dotenv import load_dotenv
from concurrent.futures import ThreadPoolExecutor, as_completed
import time
import base64

# ==========================
# Konfigurasi Awal
# ==========================
start_time = time.time()
table_name = "sick_com_au_batch3"

load_dotenv()

auth_string = f"newproducts@schnap.com.au:{os.getenv('TOKEN_KEY')}"
encoded_auth = base64.b64encode(auth_string.encode()).decode()

headers = {
    "Authorization": f"Basic {encoded_auth}",
    "Content-Type": "application/json"
}

# Konfigurasi batch dan worker
batch_limit = 500        # jumlah data per batch
max_workers = 12         # jumlah thread paralel
batch_delay = 5          # jeda antar batch (detik)

# ==========================
# Fungsi Cek Status Produk
# ==========================
def check_live_status(url):
    try:
        response = requests.get(url, headers=headers, timeout=10)
        response.raise_for_status()
        status = response.json().get("status")
        return status in {"R", "X"}  # hanya lanjut jika status aktif
    except Exception as e:
        print(f"[check_live_status] Error on {url}: {e}")
        return False

# ==========================
# Fungsi Update Harga + Update DB
# ==========================
def update_price(result):
    id, csc_id, price3 = result
    product_url = f"https://schnap.com.au/api/products/{csc_id}"

    if not check_live_status(product_url):
        print(f"⏭️ Skip non-active product: {csc_id}")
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
        response = requests.put(url, json=csc_request, headers=headers, timeout=10)
        response.raise_for_status()

        data = response.json()
        print(f"✅ Success update csc_id={csc_id} | id={id}")

        # Update p3 = TRUE kalau sukses
        conn = mysql.connector.connect(
            host=os.getenv('DB_HOST'),
            user=os.getenv('DB_USER'),
            password=os.getenv('DB_PASSWORD'),
            database=os.getenv('DB_DATABASE')
        )
        cur = conn.cursor()
        cur.execute(f"UPDATE {table_name} SET p3 = TRUE WHERE id = %s", (id,))
        conn.commit()
        cur.close()
        conn.close()

    except requests.exceptions.RequestException as e:
        print(f"❌ [update_price] API Error on {csc_id}: {e}")
        try:
            conn = mysql.connector.connect(
                host=os.getenv('DB_HOST'),
                user=os.getenv('DB_USER'),
                password=os.getenv('DB_PASSWORD'),
                database=os.getenv('DB_DATABASE')
            )
            cur = conn.cursor()
            cur.execute(f"UPDATE {table_name} SET p3 = FALSE WHERE id = %s", (id,))
            conn.commit()
            cur.close()
            conn.close()
        except Exception as db_e:
            print(f"[update_price] DB Error marking failed: {db_e}")

# ==========================
# Fungsi Ambil Batch Data
# ==========================
def get_batch():
    conn = mysql.connector.connect(
        host=os.getenv('DB_HOST'),
        user=os.getenv('DB_USER'),
        password=os.getenv('DB_PASSWORD'),
        database=os.getenv('DB_DATABASE')
    )
    cur = conn.cursor()
    query = f"""
        SELECT id, csc_id, price3
        FROM {table_name}
        WHERE csc_id IS NOT NULL
          AND price3 IS NOT NULL
          AND (p3 IS NULL OR p3 = FALSE)
        ORDER BY id ASC
        LIMIT {batch_limit}
    """
    cur.execute(query)
    results = cur.fetchall()
    cur.close()
    conn.close()
    return results

# ==========================
# MAIN LOOP — Looping Batch Sampai Semua Row Selesai
# ==========================
batch_num = 1
while True:
    results = get_batch()
    if not results:
        print("🎉 Semua data sudah selesai diproses!")
        break

    print(f"\n🚀 Mulai batch #{batch_num} — total data: {len(results)}")

    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        futures = [executor.submit(update_price, result) for result in results]
        for future in as_completed(futures):
            future.result()

    print(f"✅ Batch #{batch_num} selesai. Menunggu {batch_delay} detik sebelum lanjut...\n")
    time.sleep(batch_delay)
    batch_num += 1

# ==========================
# Ringkasan Eksekusi
# ==========================
execution_time = time.time() - start_time
print("✅ Post to CS Cart success!")
print(f"⏱️ Total waktu: {execution_time:.2f} detik")
