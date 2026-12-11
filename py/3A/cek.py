from dotenv import load_dotenv
import mysql.connector
import csv
import os

# ======================================
# LOAD ENV
# ======================================

load_dotenv()

# ======================================
# CONFIG
# ======================================

CSV_PATH = "../assets/pre-processed.csv"

# ======================================
# DB
# ======================================

def get_db_connection():
    return mysql.connector.connect(
        host=os.getenv("DB_HOST"),
        user=os.getenv("DB_USER"),
        password=os.getenv("DB_PASSWORD"),
        database=os.getenv("DB_DATABASE"),
        connection_timeout=6000
    )

# ======================================
# CSV
# ======================================

def get_links_from_csv(path):
    with open(path, encoding="utf-8") as file:
        reader = csv.reader(file)
        return list(reader)[1:]

# ======================================
# INSERT DATA
# ======================================

def insert_skus(sku_list):

    if not sku_list:
        return

    db = get_db_connection()
    cursor = db.cursor()

    placeholders = ",".join(["%s"] * len(sku_list))

    query1 = f"""
    INSERT INTO gtsonline_com_au_asli
    (
        csc_id,
        brand_id,
        sku,
        brand,
        source,
        title,
        description,
        images
    )
    SELECT
        csc_id,
        brand_id,
        sku,
        brand,
        source,
        title,
        description,
        images
    FROM gtsonline_com_au
    WHERE sku IN ({placeholders})
    """

    cursor.execute(query1, tuple(sku_list))

    print(f"Insert dari gtsonline_com_au : {cursor.rowcount}")

    query2 = f"""
    INSERT INTO gtsonline_com_au_asli
    (
        csc_id,
        brand_id,
        sku,
        brand,
        source,
        title,
        description,
        images
    )
    SELECT
        csc_id,
        brand_id,
        sku,
        brand,
        source,
        title,
        description,
        images
    FROM gts_australia_com_au
    WHERE sku IN ({placeholders})
    """

    cursor.execute(query2, tuple(sku_list))

    print(f"Insert dari gts_australia_com_au : {cursor.rowcount}")

    db.commit()

    cursor.close()
    db.close()
# ======================================
# MAIN
# ======================================

if __name__ == "__main__":

    rows = get_links_from_csv(CSV_PATH)

    filtered_rows = [
        r for r in rows
        if len(r) >= 2
        and r[0].strip().lower() == "new scrape"
    ]

    print(f"Total SKU : {len(filtered_rows)}")

    sku_list = list(dict.fromkeys(
        r[1].strip()
        for r in filtered_rows
        if r[1].strip()
    ))

    insert_skus(sku_list)

    print("Selesai.")