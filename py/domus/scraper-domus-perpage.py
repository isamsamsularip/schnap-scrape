from dotenv import load_dotenv
import requests
import mysql.connector
from bs4 import BeautifulSoup
import os
import re
import json
import time
import csv
import random

# ======================================
# LOAD ENV
# ======================================
load_dotenv()

# ======================================
# CONFIG
# ======================================
BASE_URL = "https://www.domuslighting.com.au/product/"
DEFAULT_TOTAL_PAGES = 34      # fallback kalau pagination gagal dibaca
BATCH_SIZE = 50
SAVE_TO_DB = True             # False = hanya simpan CSV
CSV_OUTPUT = "domus_products.csv"
TABLE_NAME = "domuslighting_com_au4"

# Cookie dari curl. __cf_bm (Cloudflare) cepat expired,
# kalau kena 403 / 429 ambil cookie baru dari browser dan taruh di .env: DOMUS_COOKIE="..."
COOKIE = os.getenv("DOMUS_COOKIE") or (
    "__cf_bm=D0HwU55wq4YqZDJPtvbpbBqb6NoF.84lsV1eocZfzNA-1792041282.5510678-1.0.1.1-"
    "4xLVlzNE18aOc_3aaewU_Bvqf7giWwwvRtyAeUfY51JuMVAx8dvqvh0q_QI7xWlVr_sXEyoUx2UK6DnrN37KVE2SzqpQx4Q6cbg8ZydnqKMbkSVYTKPN_lCcV4e8F83y; "
    "_gcl_au=1.1.2002032929.1792041284; "
    "_ga=GA1.1.338884996.1792041284; "
    "__hstc=207366924.8845b3357c3c70640f6e7f60ef66b65d.1792041285009.1792041285009.1792041285009.1; "
    "hubspotutk=8845b3357c3c70640f6e7f60ef66b65d; "
    "__hssrc=1; "
    "__hssc=207366924.7.1792041285009; "
    "_ga_QJVYRP7CWT=GS2.1.s1792041284$o1$g1$t1792041584$j60$l0$h560615619"
)

HEADERS = {
    "accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/jxl,image/avif,image/webp,image/apng,*/*;q=0.8,application/signed-exchange;v=b3;q=0.7",
    "accept-language": "en,id;q=0.9",
    "cache-control": "no-cache",
    "pragma": "no-cache",
    "priority": "u=0, i",
    "sec-ch-ua": '"Google Chrome";v="155", "Chromium";v="155", "Not(A:Brand";v="24"',
    "sec-ch-ua-mobile": "?0",
    "sec-ch-ua-platform": '"Windows"',
    "sec-fetch-dest": "document",
    "sec-fetch-mode": "navigate",
    "sec-fetch-site": "same-origin",
    "sec-fetch-user": "?1",
    "upgrade-insecure-requests": "1",
    "user-agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/155.0.0.0 Safari/537.36",
    "cookie": COOKIE,
}

session = requests.Session()
start_time = time.time()


# ======================================
# DB CONNECTION
# ======================================
def get_db_connection():
    return mysql.connector.connect(
        host=os.getenv("DB_HOST"),
        user=os.getenv("DB_USER"),
        password=os.getenv("DB_PASSWORD"),
        database=os.getenv("DB_DATABASE"),
        connection_timeout=6000,
    )


def insert_batch(products_batch):
    if not products_batch:
        return

    db = get_db_connection()
    cursor = db.cursor()

    query = f"""
        INSERT INTO {TABLE_NAME}
        (title, new_title, source, description, images, sku, osku, brand, brand_id, attachments, sub_category, main_category)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        ON DUPLICATE KEY UPDATE
            new_title = VALUES(new_title),
            source = VALUES(source),
            description = VALUES(description),
            images = VALUES(images),
            brand = VALUES(brand),
            brand_id = VALUES(brand_id),
            sub_category = VALUES(sub_category),
            main_category = VALUES(main_category)
    """

    values = [
        (
            i["title"], i["new_title"], i["source"], i["description"], i["images"],
            i["sku"], i["osku"], i["brand"], i["brand_id"], i["attachments"],
            i["sub_category"], i["main_category"],
        )
        for i in products_batch
    ]

    cursor.executemany(query, values)
    db.commit()
    cursor.close()
    db.close()
    print(f"✅ Inserted/updated {len(products_batch)} records")


# ======================================
# SAFE REQUEST
# ======================================
def fetch_page(page, retries=3):
    url = BASE_URL if page == 1 else f"{BASE_URL}?paged={page}"
    headers = dict(HEADERS)
    headers["referer"] = BASE_URL if page == 2 else (
        BASE_URL if page == 1 else f"{BASE_URL}?paged={page - 1}"
    )

    for attempt in range(retries):
        try:
            r = session.get(url, headers=headers, timeout=30)
            if r.status_code == 200:
                return r.text
            print(f"⚠️ Page {page} status {r.status_code} (try {attempt + 1}/{retries})")
        except Exception as e:
            print(f"⚠️ Page {page} error (try {attempt + 1}/{retries}): {e}")
        time.sleep(random.uniform(2, 4))
    return None


# ======================================
# PARSE
# ======================================
def full_size_image(url):
    """Hilangkan suffix -1024x1024 dari URL WordPress."""
    return re.sub(r"-\d+x\d+(?=\.\w+$)", "", url) if url else ""


def get_total_pages(soup):
    pages = []
    nav = soup.select_one("#dms-pagination")
    if nav:
        for a in nav.find_all("a", href=True):
            m = re.search(r"paged=(\d+)", a["href"])
            if m:
                pages.append(int(m.group(1)))
    return max(pages) if pages else None


def filters_to_text(filters):
    lines = []
    for k, v in filters.items():
        lines.append(f"{k.title()}: {', '.join(v)}")
    return "\n".join(lines)


def parse_products(html):
    soup = BeautifulSoup(html, "html.parser")
    products = []

    for card in soup.select("#product-gridview a.product-card"):
        source = card.get("href", "").strip()
        h3 = card.find("h3")
        title = h3.get_text(strip=True) if h3 else ""
        sub = card.select_one("p.font-sans")
        subtitle = sub.get_text(strip=True) if sub else ""

        # data-filters = JSON spesifikasi produk
        try:
            filters = json.loads(card.get("data-filters", "{}"))
        except json.JSONDecodeError:
            filters = {}

        # gambar utama + semua gambar swatch (varian warna)
        main_img = card.select_one("img[data-card-image]")
        images = []
        if main_img and main_img.get("src"):
            images.append(full_size_image(main_img["src"]))
        for sw in card.select("[data-swatch-image]"):
            img = full_size_image(sw.get("data-swatch-image"))
            if img and img not in images:
                images.append(img)

        colours = [sw.get("title") for sw in card.select("[data-swatch]") if sw.get("title")]
        is_new = bool(card.select_one('img[alt="New"]'))

        if not title or not source:
            continue

        products.append({
            "title": title,
            "new_title": subtitle,
            "source": source,
            "description": filters_to_text(filters),
            "images": ", ".join(images),
            "sku": title,
            "osku": title,
            "brand": "Domus Lighting",
            "brand_id": 12345,
            "attachments": "",
            "sub_category": "",
            "main_category": "",
            # extra (hanya untuk CSV)
            "colours": ", ".join(colours),
            "is_new": int(is_new),
            "specs_json": json.dumps(filters, ensure_ascii=False),
        })

    return products, soup


# ======================================
# MAIN
# ======================================
if __name__ == "__main__":
    all_products = []
    seen = set()
    total_pages = DEFAULT_TOTAL_PAGES
    page = 1

    while page <= total_pages:
        print(f"\n🚀 Page {page}/{total_pages}")
        html = fetch_page(page)
        if not html:
            print(f"❌ Gagal ambil page {page}, skip")
            page += 1
            continue

        products, soup = parse_products(html)

        # update total halaman dari pagination (halaman pertama biasanya hanya tampil "1 2 3 … 33")
        detected = get_total_pages(soup)
        if detected and detected > total_pages or (detected and page == 1):
            total_pages = max(detected, 1)

        if not products:
            print(f"⚠️ Page {page} tidak ada produk, berhenti")
            break

        new_items = [p for p in products if p["source"] not in seen]
        seen.update(p["source"] for p in new_items)
        all_products.extend(new_items)
        print(f"Found {len(products)} products ({len(new_items)} baru) | total: {len(all_products)}")

        if SAVE_TO_DB:
            for i in range(0, len(new_items), BATCH_SIZE):
                insert_batch(new_items[i:i + BATCH_SIZE])

        page += 1
        time.sleep(random.uniform(1.5, 3.5))

    # simpan CSV
    if all_products:
        with open(CSV_OUTPUT, "w", newline="", encoding="utf-8-sig") as f:
            writer = csv.DictWriter(f, fieldnames=list(all_products[0].keys()))
            writer.writeheader()
            writer.writerows(all_products)
        print(f"\n💾 CSV saved: {CSV_OUTPUT}")

    execution_time = time.time() - start_time
    print("\n==============================")
    print("🎉 ALL DONE")
    print(f"Total products: {len(all_products)}")
    print(f"Time: {execution_time:.2f}s")
    print("==============================")