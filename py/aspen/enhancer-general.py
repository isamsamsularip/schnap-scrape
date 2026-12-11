import mysql.connector
import json
import requests
import os
import sys
from dotenv import load_dotenv
from concurrent.futures import ThreadPoolExecutor, as_completed
import time
sys.path.append(os.path.dirname(os.path.dirname(__file__)))
from cgpt_categorizer_assistant import send_thread_run_request

start_time = time.time()
table_name = "aspen_pumps_com"

load_dotenv()

def task(result):
    record_id, title, source, description, brand = result
    print(f"{record_id} => {title} => requested ", source)

    query = "title: "+title+". brand: "+brand+". description: "+description
    assistant_id = os.getenv('ENHANCER_ID')

    response = send_thread_run_request(query, assistant_id)

    print(title, assistant_id)

    if response.status_code == 200:
        print(f"{record_id} => {title} => responded ")
        try:
            response_body = response.json()
            content = response_body["data"][0]["content"][0]["text"]["value"]
            #print(content)
            
            update_query = f"""
                UPDATE {table_name} 
                SET cgpt_response = %s 
                WHERE id = %s
            """

            db_connection = mysql.connector.connect(
                host=os.getenv('DB_HOST'),
                user=os.getenv('DB_USER'),
                password=os.getenv('DB_PASSWORD'),
                database=os.getenv('DB_DATABASE'),
                connection_timeout=6000
            )

            cursor = db_connection.cursor()
            cursor.execute(update_query, (content, record_id))
            db_connection.commit()
            cursor.close()
            db_connection.close()

            print(f"{record_id} => {title} => updated ")
        except Exception as e:
            print("Unexpected error:", e, "Response Body:", response.text)
    else:
        print(f"failed: {record_id} => {title} => {response.status_code}")

query = f"""
    SELECT
        id,
        title,
        source,
        description,
        brand
    FROM
        {table_name}
    WHERE
        cgpt_response is null 
        and sku IN ('PVC12MM','PVC16MM','PVC19MM','PVC25MM','PVC3MM','PVC4MM','PVC6MM','PVC8MM','PVC10MM')
    ORDER BY id ASC
"""

db_connection = mysql.connector.connect(
    host=os.getenv('DB_HOST'),
    user=os.getenv('DB_USER'),
    password=os.getenv('DB_PASSWORD'),
    database=os.getenv('DB_DATABASE'),
    connection_timeout=6000
)

cursor = db_connection.cursor()
cursor.execute(query)
results = cursor.fetchall()
cursor.close()
db_connection.close()

with ThreadPoolExecutor(max_workers=10) as executor:
    futures = [executor.submit(task, result) for result in results]
    for future in as_completed(futures):
        future.result()
        #pass

#a = [task(result) for result in results]


execution_time = time.time() - start_time
print("Enrichment complete!")
print(f"Time taken: {execution_time:.2f} seconds")
