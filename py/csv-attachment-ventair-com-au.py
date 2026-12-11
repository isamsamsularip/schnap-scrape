import mysql.connector
import os
import csv
from dotenv import load_dotenv
import time

start_time = time.time()
table_name = "cornick_com_au"

load_dotenv()

# Database connection
db_connection = mysql.connector.connect(
    host=os.getenv('DB_HOST'),
    user=os.getenv('DB_USER'),
    password=os.getenv('DB_PASSWORD'),
    database=os.getenv('DB_DATABASE')
)

cursor = db_connection.cursor()

query = f"""
    SELECT
        id,
        product_code AS sku,
        product_id AS csc_id,
        product AS title,
        source,
        description,
        attachments
    FROM
        {table_name}
    WHERE
        product_id IS NOT NULL
        and attachments != ""
    ORDER BY id ASC
"""
cursor.execute(query)
results = cursor.fetchall()

print(len(results))
csv_data = []

for result in results:
    id, sku, csc_id, title, source, description, attachments = result

    if attachments:
        csv_data.append([sku, "SCHNAP  Electric Products", csc_id, "en", attachments])

csv_file_path = "attachment_"+table_name+".csv"

with open(csv_file_path, mode="w", newline="", encoding="utf-8") as file:
    writer = csv.writer(file, delimiter=";")
    writer.writerow(["Product code", "Vendor", "Product id", "Language", "Attachments"])
    writer.writerows(csv_data)

print(f"CSV file '{csv_file_path}' has been created successfully.")

cursor.close()
db_connection.close()

execution_time = time.time() - start_time
print(f"Time taken: {execution_time:.2f} seconds")
