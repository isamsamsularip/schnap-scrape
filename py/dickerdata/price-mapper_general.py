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
table_name = "dicker_data_com_au"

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

def update_products(data):
    for item in data:
        query = f"""
            UPDATE {table_name}
            SET 
                description = %s,
                price0 = %s,
                price1 = %s,
                price2 = %s,
                price3 = %s
            WHERE id = %s;
        """

        cursor.execute(query, (item["description"],item["price0"], item["price1"], item["price2"], item["price3"], item["id"]))
        db_connection.commit()

def task(result):
    id, title, source, description, cgpt_response, brand, sku, images, category_score, brand_id = result

    file = open('../assets/dicker-data-price.csv', encoding='utf-8')
    reader = csv.reader(file)

    for row in reader:
        if sku.strip() == row[0].strip():
            cost = row[3].strip()

            if cost=="POA":
                description = ''
                price0 = 0
                price1 = 0
                price2 = 0
                price3 = 0

                global poa
                poa += 1
                print("poa:", sku.strip(), cost, description,price0, price1, price2, price3)

            else:
                description = row[1]
                price0 = round(float(row[2].strip()), 1)
                price1 = round(float(row[3].strip()), 1)
                price2 = round(float(row[4].strip()), 1)
                price3 = round(float(row[5].strip()), 1)
                
                global scans
                scans += 1
                print("scan:", sku.strip(), cost, description,price0, price1, price2, price3)


            products.append({
                "id": id,
                "description": description,
                "price0": price0,
                "price1": price1,
                "price2": price2,
                "price3": price3,
            })

            return

    global skips
    skips += 1
    print("skip:", sku.strip())

query = f"""
    SELECT id, title, source, description, cgpt_response, brand, sku, images, category_score, brand_id
    FROM {table_name}
    WHERE sku in ('1326LGSMV',
'1326LMSMV',
'1336LGGMV',
'1346LNSMN',
'1346LNSSN',
'1386LGGMN',
'1386LGGMN-CORP1000',
'1386LGGMV',
'1391LSSMN',
'1391LSSSN',
'1431BGGMVM',
'1434MSSMN',
'1434MSSSN',
'1435MSSMN',
'1435MSSSN',
'1444MSSMN',
'1444MSSSN',
'2000PGGMN',
'2000PGGMN-CORP1000',
'2004HPGGMN',
'2050HNNMN',
'2050PNNMN',
'2050PNNMN-CORP1000',
'2060HKSMN',
'2060HKSSN',
'2060PKSMN',
'2060PKSMN-CORP1000',
'2080HPMSMV',
'2080PMSMV',
'2080PMSMV-CORP1000',
'20XTKK-X0-000000',
'20XTKK-X1-000000',
'20XTKK-X2-000000',
'20XTKK-X3-000000',
'2120HBGGMNM',
'2120HBGGMNN',
'3000PGGMN',
'3004PGGMN',
'3050PGCMV',
'3050PGGMN',
'3150RGGMNM',
'3150RGGMNN',
'3250PNNMN',
'3350PMSMV',
'3400PGGMN',
'3910PMGGANN',
'402340B',
'402340B-10000',
'402340B-5000',
'402360B',
'402360B-10000',
'402360B-5000',
'403270B',
'5005PGGMN',
'5005PGGSN',
'5005VGGNN',
'5006PGGMN',
'5006PGGMNN7',
'5006PGGSN',
'5106RGGMNM',
'5106RGGMNM-CORP1000',
'5106RGGMNS',
'52060PSPGGAAAN',
'52260PSGGANN',
'5266P2NNA',
'5266PNNA',
'5266PNNB',
'5656PMSAV',
'5656PMSBV',
'5656PMSNV',
'5746PGGAV',
'5746PGGBV',
'6013TGGAAN',
'800FSGGAN',
'801FPGGAN',
'801FPGGAN-CORP1000',
'810FNPGGBNA',
'811FPPGGANA',
'811FPPGGANN',
'FPCRD-SSSMW-0000',
'FPCRD-SSSMW-09000',
'FPISO-SSSCVA-0000',
'FPKEY-SSSS-0000',
'MID-SUB-T050',
'MID-SUB-T050-ADD',
'MID-SUB-T053',
'MID-SUB-T053-ADD',
'MID-SUB-T100',
'MID-SUB-T100-ADD',
'MID-SUB-T103',
'MID-SUB-T103-ADD'
)
    ORDER BY id ASC
"""

cursor.execute(query)
results = cursor.fetchall()

a = [task(result) for result in results]

update_products(products)

cursor.close()
db_connection.close()

execution_time = time.time() - start_time
print("HTML generation complete!")
print(f"Time taken: {execution_time:.2f} seconds")
print("scans: ", scans)
print("poa: ", poa)
print("skips: ", skips)