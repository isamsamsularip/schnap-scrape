import json
import re
import sys
import mysql.connector
import os
from dotenv import load_dotenv
from concurrent.futures import ThreadPoolExecutor, as_completed
import time
sys.path.append(os.path.abspath(".."))
from cgpt_categorizer_assistant import send_thread_run_request

# ==============================
# Konfigurasi dasar
# ==============================
load_dotenv()
START_TIME = time.time()
TABLE_NAME = "sick_com_au_batch3"

WORKER_SIZE = 16
QUERY_LIMIT = WORKER_SIZE * 100
BATCH_SIZE = 100
DELAY_SECONDS = 5

db_config = {
    'host': os.getenv('DB_HOST'),
    'user': os.getenv('DB_USER'),
    'password': os.getenv('DB_PASSWORD'),
    'database': os.getenv('DB_DATABASE'),
}


# ==============================
# Utility function
# ==============================
def strip_html_tags(text: str) -> str:
    clean = re.sub(r"<.*?>", "", text)
    return clean


# ==============================
# Fungsi utama per-task
# ==============================
def task(result):
    record_id, product_name, product_code, cgpt_response, csc_request, full_description, uom, qty = result

    query = f"""
    Product Name/Title: {product_name}
    SKU/Product Code: {product_code}
    Details:
    {full_description}

    Unit of Measure (UOM): {uom}
    Quantity (QTY): {qty}
    """

    assistant_id = os.getenv('TITLE_NORMALIZER_ID')

    try:
        response = send_thread_run_request(query, assistant_id)
        print(product_name, assistant_id)

        if response.status_code == 200:
            print(f'{record_id} => {product_name} => responded')

            try:
                response_body = response.json()
                content = response_body["data"][0]["content"][0]["text"]["value"]
                new_result = json.loads(content)

                new_title = new_result.get("new_title", "")
                new_short_description = new_result.get("new_short_description", "")
                new_seo_url = new_result.get("new_seo_url", "")

            except Exception as e:
                print(f"[{record_id}] Unexpected parse error:", e)
                print("Response body:", response.text)
                new_title = product_name
                new_short_description = ""
                new_seo_url = ""

            try:
                cgpt_response_json = json.loads(cgpt_response)
            except Exception:
                cgpt_response_json = {}

            cgpt_response_json.update({
                "seo_name": new_seo_url,
                "page_title": f"{new_title} - {product_code}",
                "meta_description": new_short_description,
                "product": new_title,
                "short_description": new_short_description
            })

            update_query = f"""
                UPDATE {TABLE_NAME}
                SET
                    new_title_detail = %s,
                    cgpt_response = %s
                WHERE id = %s
            """

            db_connection = mysql.connector.connect(**db_config)
            cursor = db_connection.cursor()
            cursor.execute(update_query, (
                new_title,
                json.dumps(cgpt_response_json, indent=4, ensure_ascii=False),
                record_id
            ))
            db_connection.commit()
            cursor.close()
            db_connection.close()

            print(f'{record_id} => {product_name} => updated')

        else:
            print(f'failed: {record_id} => {product_name} => {response.status_code}')

    except Exception as e:
        print(f"[ERROR] {record_id} => {product_name} =>", e)


# ==============================
# Load data dari database
# ==============================
db_connection = mysql.connector.connect(**db_config)
query = f"""
SELECT
    id,
    title,
    sku,
    cgpt_response,
    csc_request,
    curated_html_description,
    unit_name,
    units_in_product
FROM
    `{TABLE_NAME}`
WHERE
    `id` IS NOT NULL 
    AND `csc_request` IS NOT NULL
    AND price2 IS NOT NULL
ORDER BY id ASC;
"""
cursor = db_connection.cursor()
cursor.execute(query)
results = cursor.fetchall()
print(f"Loaded {len(results)} records.")
cursor.close()
db_connection.close()


# ==============================
# Jalankan dengan ThreadPool
# ==============================
with ThreadPoolExecutor(max_workers=WORKER_SIZE) as executor:
    futures = [executor.submit(task, result) for result in results]
    for future in as_completed(futures):
        try:
            future.result()
        except Exception as e:
            print("Thread error:", e)


EXECUTION_TIME = time.time() - START_TIME
print("Enrichment complete!")
print(f"Time taken: {EXECUTION_TIME:.2f} seconds")
