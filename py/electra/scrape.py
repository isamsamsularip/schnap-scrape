import requests
import mysql.connector
import os
import csv
import json
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from threading import Lock
from dotenv import load_dotenv

# ===============================
# INIT
# ===============================
load_dotenv()
start_time = time.time()
lock = Lock()

BASE_API = "https://apac.dif.rexel.com/web/api/v2/search/suggestions"
WEB_URL = "https://www.rexel.com.au"

HEADERS = {
    "Accept": "application/json",
    "User-Agent": "Mozilla/5.0",
    "Origin": "https://web.apac.dif.rexel.com",
    "Referer": "https://web.apac.dif.rexel.com/",
    "X-Banner": "are",
}

processed = set()
products = []

scans = 0
skips = 0
not_found = 0

# ===============================
# DB
# ===============================
def db_conn():
    return mysql.connector.connect(
        host=os.getenv("DB_HOST", "localhost"),
        user=os.getenv("DB_USER", "root"),
        password=os.getenv("DB_PASSWORD", ""),
        database=os.getenv("DB_DATABASE", "rexel_api_scraper"),
        port=int(os.getenv("DB_PORT", 3306)),
    )

def create_table():
    db = db_conn()
    cur = db.cursor()
    cur.execute("""
        CREATE TABLE IF NOT EXISTS products (
            id INT AUTO_INCREMENT PRIMARY KEY,
            sku VARCHAR(100) UNIQUE,
            title TEXT,
            brand VARCHAR(100),
            osku VARCHAR(100),
            rexel_part VARCHAR(100),
            source TEXT,
            description LONGTEXT,
            image TEXT,
            api_data LONGTEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
    """)
    db.commit()
    cur.close()
    db.close()

def save_products(rows):
    if not rows:
        return
    db = db_conn()
    cur = db.cursor()
    sql = """
        INSERT INTO products
        (sku,title,brand,osku,rexel_part,source,description,image,api_data)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)
        ON DUPLICATE KEY UPDATE
            title=VALUES(title),
            brand=VALUES(brand),
            description=VALUES(description),
            image=VALUES(image),
            updated_at=CURRENT_TIMESTAMP
    """
    cur.executemany(sql, rows)
    db.commit()
    cur.close()
    db.close()

# ===============================
# API
# ===============================
def api_search(sku):
    r = requests.get(
        BASE_API,
        params={"query": sku},
        headers=HEADERS,
        timeout=15
    )
    if r.status_code != 200:
        return None
    data = r.json()
    if not data.get("products"):
        return None
    return data["products"][0]

def get_product(sku):
    p = api_search(sku)
    if not p and "-100" in sku:
        p = api_search(sku.replace("-100", ""))
    return p

# ===============================
# PROCESS SKU
# ===============================
def process_sku(sku, title):
    global scans, skips, not_found

    with lock:
        if sku in processed:
            skips += 1
            return
        processed.add(sku)

    print(f"🔍 {sku}")

    data = get_product(sku)
    if not data:
        print(f"❌ NOT FOUND: {sku}")
        not_found += 1
        return

    sku_id = data.get("sku")
    web_url = f"{WEB_URL}/are/p/{sku_id}"

    desc = (
        (data.get("descriptionShort") or "") +
        "\n\n" +
        (data.get("descriptionLong") or "")
    ).replace("<br />", "\n")

    image = ""
    if data.get("imageURL"):
        image = f"https://media.dif.rexel.com/{data['imageURL'].lstrip('/')}"

    row = (
        sku,
        data.get("name", title),
        data.get("brandName", ""),
        data.get("manufacturerProductId", sku),
        data.get("rexelPartNumber", ""),
        web_url,
        desc[:5000],
        image,
        json.dumps(data, ensure_ascii=False)
    )

    with lock:
        products.append(row)
        scans += 1

    print(f"✅ FOUND: {data.get('name')}")

# ===============================
# CSV
# ===============================
def read_csv(path):
    rows = []
    with open(path, newline="", encoding="utf-8") as f:
        reader = csv.reader(f)
        next(reader, None)
        for r in reader:
            if r:
                rows.append((r[0].strip(), r[1].strip() if len(r) > 1 else r[0]))
    return rows

# ===============================
# MAIN
# ===============================
if __name__ == "__main__":
    print("🚀 REXEL API SCRAPER START")
    create_table()

    items = read_csv("../assets/Electra.csv")
    print(f"📦 TOTAL SKU: {len(items)}")

    BATCH = 10
    for i in range(0, len(items), BATCH):
        batch = items[i:i+BATCH]

        with ThreadPoolExecutor(max_workers=3) as ex:
            futures = [ex.submit(process_sku, s, t) for s, t in batch]
            for f in as_completed(futures):
                pass

        with lock:
            save_products(products)
            products.clear()

        time.sleep(2)

    print("\n📊 DONE")
    print(f"✅ Success : {scans}")
    print(f"⏭ Skip   : {skips}")
    print(f"❌ NotFound: {not_found}")
    print(f"⏱ Time   : {time.time() - start_time:.1f}s")
