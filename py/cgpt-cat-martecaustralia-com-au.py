import mysql.connector
import json
import requests
import os
from dotenv import load_dotenv
from concurrent.futures import ThreadPoolExecutor, as_completed
import time
from cgpt_categorizer_assistant import send_thread_run_request

start_time = time.time()
table_name = "martec_australia_com_au"

load_dotenv()

db_connection = mysql.connector.connect(
    host=os.getenv('DB_HOST'),
    user=os.getenv('DB_USER'),
    password=os.getenv('DB_PASSWORD'),
    database=os.getenv('DB_DATABASE')
)

cursor = db_connection.cursor()

def task(result):
    record_id, title, source, description = result
    print(f"{record_id} => {title} => requested ")

    assistant_id = os.getenv('CATEGORIZER_ID')
    response = send_thread_run_request(title, assistant_id)

    if response.status_code == 200:
        print(f"{record_id} => {title} => responded ")
        try:
            response_body = response.json()
            content = response_body["data"][0]["content"][0]["text"]["value"]
            #print(content)
            
            update_query = f"""
                UPDATE {table_name}
                SET category_score = %s 
                WHERE id = %s
            """

            cursor.execute(update_query, (content, record_id))
            db_connection.commit()

            print(f"{record_id} => {title} => updated ")
        except Exception as e:
            print("Unexpected error:", e, "Response Body:", response.text)
    else:
        print(f"failed: {record_id} => {title} => {response.status_code}")

    time.sleep(2);

query = f"""
    SELECT
        id,
        title,
        source,
        description
    FROM
        {table_name}
    WHERE
        category_score is null
    ORDER BY id ASC
"""
cursor.execute(query)
results = cursor.fetchall()

with ThreadPoolExecutor(max_workers=3) as executor:
    futures = [executor.submit(task, result) for result in results]
    for future in as_completed(futures):
        future.result()
        #pass

#a = [task(result) for result in results]

cursor.close()
db_connection.close()

execution_time = time.time() - start_time
print("Categorizer complete!")
print(f"Time taken: {execution_time:.2f} seconds")
