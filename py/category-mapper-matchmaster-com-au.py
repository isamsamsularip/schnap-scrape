import csv
import mysql.connector
import json
import requests
import os
import re
from dotenv import load_dotenv
from concurrent.futures import ThreadPoolExecutor, as_completed
import time
from bs4 import BeautifulSoup

start_time = time.time()
products = []
data =[]
table_name = "matchmaster_com_au"

load_dotenv()
scans = 0;
poa = 0;
skips = 0;

db_connection = mysql.connector.connect(
    host=os.getenv('DB_HOST'),
    user=os.getenv('DB_USER'),
    password=os.getenv('DB_PASSWORD'),
    database=os.getenv('DB_DATABASE'),
    connection_timeout=6000
)

cursor = db_connection.cursor()

query = f"""
    SELECT id, title, source, description
    FROM {table_name}
    ORDER BY id ASC
"""

cursor.execute(query)
results = cursor.fetchall()

for result in results:
    id, title, source, description = result

    pDescription = json.loads(description)
    #mCategory = pDescription.get("main-category", "")
    mCategory = (source.split('/'))[3]
    print(mCategory)
    sCategory = pDescription.get("sub-category", "")
    
    query = f"""
        UPDATE {table_name}
        SET 
            main_category = %s,
            sub_category = %s
        WHERE id = %s;
    """

    cursor.execute(query, (mCategory, sCategory, id))
    db_connection.commit()

cursor.close()
db_connection.close()

execution_time = time.time() - start_time
print("HTML generation complete!")
print(f"Time taken: {execution_time:.2f} seconds")
print("scans: ", scans)
print("poa: ", poa)
print("skips: ", skips)