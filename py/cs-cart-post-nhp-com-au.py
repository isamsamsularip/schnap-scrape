import mysql.connector
import json
import requests
import os
import csv
from dotenv import load_dotenv
from concurrent.futures import ThreadPoolExecutor, as_completed
import time
import base64

start_time = time.time()
table_name = "nhp_com_au"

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

    csc_request = json.loads(csc_request)
    csc_request["list_price"] = price1
    csc_request["price"] = price2

    url = "https://schnap.com.au/api/vendors/17233/products?_d=products"
    auth_string = "newproducts@schnap.com.au:v05HV5UrT56yOT1irB3e38BI03V496T8"
    encoded_auth = base64.b64encode(auth_string.encode()).decode()

    headers = {
        "Authorization": f"Basic {encoded_auth}",
        "Content-Type": "application/json"
    }

    try:
        response = requests.post(url, json=csc_request, headers=headers)
        response.raise_for_status()

        data = response.json()
        print("response: ", data.get("product_id"))

        update_curations(id, data.get("product_id"))

    except requests.exceptions.RequestException as e:
        print("error :",id,response,)
        print(f"Error: {e}")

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
        and csc_request -> '$.category_ids[0]' - 0 > 0
        and images not like "%No-Image-Available%"
    ORDER BY id ASC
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
