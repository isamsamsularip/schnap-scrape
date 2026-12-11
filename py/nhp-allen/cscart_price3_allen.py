import mysql.connector
import requests
import os
from dotenv import load_dotenv
from concurrent.futures import ThreadPoolExecutor, as_completed
import time
import base64

start_time = time.time()
table_name = "nhp_allen"

load_dotenv()

auth_string = f"newproducts@schnap.com.au:{os.getenv('TOKEN_KEY')}"
encoded_auth = base64.b64encode(auth_string.encode()).decode()

headers = {
    "Authorization": f"Basic {encoded_auth}",
    "Content-Type": "application/json"
}

# ==============================
# CONFIG
# ==============================
BATCH_SIZE = 10
MAX_WORKERS = 10
BATCH_DELAY = 2
MAX_RETRY = 3
RETRY_DELAY = 3
# ==============================

session = requests.Session()
session.headers.update(headers)

# Database connection
db_connection = mysql.connector.connect(
    host=os.getenv('DB_HOST'),
    user=os.getenv('DB_USER'),
    password=os.getenv('DB_PASSWORD'),
    database=os.getenv('DB_DATABASE')
)

cursor = db_connection.cursor()


# ==============================
# HELPER: Chunk data
# ==============================
def chunked(data, batch_size):
    for i in range(0, len(data), batch_size):
        yield data[i:i + batch_size]


# ==============================
# CHECK LIVE STATUS
# ==============================
def check_live_status(url):
    for attempt in range(MAX_RETRY):
        try:
            response = session.get(url, timeout=20)

            if response.status_code == 429:
                print("Rate limit hit (GET). Retrying...")
                time.sleep(RETRY_DELAY)
                continue

            response.raise_for_status()
            status = response.json().get("status")
            return status in {"R", "A"}

        except Exception as e:
            print(f"[check_live_status] Attempt {attempt+1} Error: {e}")
            time.sleep(RETRY_DELAY)

    return False


# ==============================
# UPDATE PRICE
# ==============================
def update_price(result):
    id, csc_id, price3 = result

    product_url = f"https://schnap.com.au/api/products/{csc_id}"

    if not check_live_status(product_url):
        print(f"Skip (Not Live): {csc_id}")
        return

    price3 = float(price3) if price3 is not None else None

    url = f"https://schnap.com.au/api/prices/{csc_id}"

    csc_request = {
        "Tier3": {
            "lower_limit": 1,
            "price": price3
        }
    }

    for attempt in range(MAX_RETRY):
        try:
            response = session.put(url, json=csc_request, timeout=20)

            if response.status_code == 429:
                print(f"Rate limit hit (PUT) {csc_id}. Retrying...")
                time.sleep(RETRY_DELAY)
                continue

            response.raise_for_status()
            print(f"SUCCESS: {csc_id}")
            return

        except requests.exceptions.RequestException as e:
            print(f"[PUT ERROR] {csc_id} Attempt {attempt+1}: {e}")
            time.sleep(RETRY_DELAY)

    print(f"FAILED after retry: {csc_id}")


# ==============================
# QUERY
# ==============================
query = f"""
SELECT id, csc_id, price3
FROM {table_name}
WHERE csc_id IS NOT NULL
AND price3 IS NOT NULL and id >= 1861 and id < 2161
ORDER BY id ASC
"""

cursor.execute(query)
results = cursor.fetchall()

print(f"Total records: {len(results)}")

# ==============================
# PROCESS IN BATCH
# ==============================
for batch_number, batch in enumerate(chunked(results, BATCH_SIZE), start=1):

    print(f"\n===== Processing Batch {batch_number} ({len(batch)} items) =====")

    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:
        futures = [executor.submit(update_price, result) for result in batch]

        for future in as_completed(futures):
            future.result()

    print(f"Batch {batch_number} Done. Waiting {BATCH_DELAY}s...\n")
    time.sleep(BATCH_DELAY)


print("Post to CS-Cart finished!")

cursor.close()
db_connection.close()

execution_time = time.time() - start_time
print(f"Time taken: {execution_time:.2f} seconds")
