from dotenv import load_dotenv
import requests
import json
import mysql.connector
from bs4 import BeautifulSoup
from concurrent.futures import ThreadPoolExecutor, as_completed
import os
import time
from threading import Lock
import re

load_dotenv()
data_lock = Lock()
start_time = time.time()
scans = 0
skips = 0
na = 0
sna = 0
url = "https://www.matchmaster.com.au"
headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36"}
products = []
seen_urls = set()


# ---------------------------------------------------------------- helpers

def get_db_connection():
    return mysql.connector.connect(
        host=os.getenv('DB_HOST'),
        user=os.getenv('DB_USER'),
        password=os.getenv('DB_PASSWORD'),
        database=os.getenv('DB_DATABASE'),
        connection_timeout=6000
    )


def insert_products(items):
    if not items:
        return

    db = get_db_connection()
    cursor = db.cursor()

    query = """
        INSERT INTO matchmaster_com_au (title, source, description, images, sku, brand, brand_id, attachments)
        VALUES {}
        ON DUPLICATE KEY UPDATE
            title = VALUES(title),
            source = VALUES(source),
            description = VALUES(description),
            images = VALUES(images),
            sku = VALUES(sku),
            brand = VALUES(brand),
            brand_id = VALUES(brand_id),
            attachments = VALUES(attachments)
    """.format(
        ', '.join(["(%s, %s, %s, %s, %s, %s, %s, %s)" for _ in items])
    )

    flat_data = [value for item in items for value in item.values()]

    cursor.execute(query, flat_data)

    db.commit()
    cursor.close()
    db.close()


def insert_in_batches(items, size=200):
    for i in range(0, len(items), size):
        batch = items[i:i + size]
        insert_products(batch)
        print(f"Inserted batch {i // size + 1}: {len(batch)} produk")


def backup_to_json(items, path="matchmaster_backup.json"):
    try:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(items, f, ensure_ascii=False, indent=2)
        print(f"Backup disimpan ke {path} ({len(items)} produk)")
    except Exception as e:
        print(f"Gagal menyimpan backup: {e}")


def fetch(page_url, retries=3):
    """Ambil halaman dengan retry. Return BeautifulSoup atau None."""
    for attempt in range(retries):
        try:
            r = requests.get(page_url, headers=headers, timeout=30)
            if r.status_code == 200:
                return BeautifulSoup(r.text, 'html.parser')
            print(f"HTTP {r.status_code} (percobaan {attempt + 1}): {page_url}")
            if r.status_code == 404:
                return None
        except requests.RequestException as e:
            print(f"Request error (percobaan {attempt + 1}): {page_url} -> {e}")
        time.sleep(2 * (attempt + 1))
    return None


def text_of(soup, selector):
    el = soup.select_one(selector)
    return el.text.strip() if el else ""


def clean_text(text):
    text = re.sub(r'\n{2,}', '\n', text)
    text = re.sub(r'\n', '. ', text)
    text = re.sub(r' {2,}', ' ', text)
    return text


# ---------------------------------------------------------------- scraping

def scrape_product(product_url, category, sub_category):
    global scans, skips, na

    if not product_url:
        with data_lock:
            na += 1
        return

    with data_lock:
        if product_url in seen_urls:
            skips += 1
            print(f"Skips: {skips} : {product_url}")
            return
        seen_urls.add(product_url)

    soup = fetch(product_url)
    if soup is None:
        with data_lock:
            na += 1
            seen_urls.discard(product_url)  # boleh dicoba lagi kalau muncul di kategori lain
        print(f"NA (gagal diambil): {product_url}")
        return

    title = text_of(soup, '.col-sm-12 > h2')
    sku = text_of(soup, '.col-sm-12 > h1')
    desc = text_of(soup, '.col-xs-12 > p')

    if title == "" and sku == "":
        with data_lock:
            na += 1
        print(f"NA (tidak ada title/sku): {product_url}")
        return

    features = clean_text(text_of(soup, '.col-xs-12 > ul'))
    tSpec = clean_text(text_of(soup, '.table-specifications'))

    img = []
    for slide in soup.select('.row .col-sm-4.text-center img'):
        src = slide.get("src")
        if src:
            img.append(src)

    pdf = []
    for a in soup.select('.btn-download'):
        href = a.get("href")
        if href and "pdf" in href:
            en = a.text.strip()
            pdf.append(href + "#{[en]:" + en + "}")

    sub_category = (sub_category or "").replace(",", "").strip()

    if title == "":
        # Halaman produk dengan banyak varian (tabel product-range)
        range_el = soup.select_one('.container #product-range')
        table = range_el.parent.find('table') if range_el else None
        if table is None:
            with data_lock:
                na += 1
            print(f"NA (tabel varian tidak ditemukan): {product_url}")
            return

        for tr in table.find_all('tr')[2:]:
            td = tr.find("td")
            th = tr.find("th")
            if not td or not th:
                continue

            v_sku = th.text.strip()
            v_desc = td.text.strip()

            description = {
                "description": desc,
                "features": features,
                "specification": tSpec,
                "sku": v_sku,
                "main-category": category,
                "sub-category": sub_category,
                "v-desc": v_desc
            }

            v_product_url = product_url + "#" + v_sku

            item = {
                "title": sku,
                "source": v_product_url,
                "description": json.dumps(description, indent=4, ensure_ascii=False),
                "images": ', '.join(img),
                "sku": v_sku,
                "brand": 'Matchmaster',
                "brand_id": 11104,
                "pdf": ', '.join(pdf)
            }

            with data_lock:
                products.append(item)
                scans += 1
                current = scans

            print(f"scans: {current} : {v_product_url}")
    else:
        description = {
            "description": desc,
            "features": features,
            "specification": tSpec,
            "sku": sku,
            "main-category": category,
            "sub-category": sub_category,
        }

        item = {
            "title": title,
            "source": product_url,
            "description": json.dumps(description, indent=4, ensure_ascii=False),
            "images": ', '.join(img),
            "sku": sku,
            "brand": 'Matchmaster',
            "brand_id": 11104,
            "pdf": ', '.join(pdf)
        }

        with data_lock:
            products.append(item)
            scans += 1
            current = scans

        print(f"scans: {current} : {product_url}")


def scrape_sub_category(sub_category_url):
    global na

    soup = fetch(sub_category_url)
    if soup is None:
        with data_lock:
            na += 1
        print(f"NA (sub-kategori gagal diambil): {sub_category_url}")
        return

    h1 = soup.select_one('.row h1')
    if h1 is None:
        with data_lock:
            na += 1
        print(f"NA (sub-kategori tanpa h1): {sub_category_url}")
        return
    category = h1.text.strip()

    print(f"Scraping: {sub_category_url}")

    links = soup.select('.container .row:last-of-type > a')

    with ThreadPoolExecutor(max_workers=5) as executor:
        futures = [
            executor.submit(scrape_product, link.get('href'), category, link.get('filter') or "")
            for link in links
        ]
        for future in as_completed(futures):
            try:
                future.result()
            except Exception as e:
                print(f"Error produk: {e}")


def get_links_from_json():
    with open('assets/pre-processed-matchmaster-data.json', 'r') as file:
        json_data = json.load(file)
    return json_data


# ---------------------------------------------------------------- main

if __name__ == "__main__":
    try:
        links = get_links_from_json()

        with ThreadPoolExecutor(max_workers=1) as executor:
            futures = [executor.submit(scrape_sub_category, link) for link in links]
            for future in as_completed(futures):
                try:
                    future.result()
                except Exception as e:
                    print(f"Error sub-kategori: {e}")
    except KeyboardInterrupt:
        print("Dihentikan manual, menyimpan data yang sudah terkumpul...")
    finally:
        # Simpan backup lokal dulu supaya data tidak hilang kalau database bermasalah
        backup_to_json(products)
        try:
            insert_in_batches(products)
        except Exception as e:
            print(f"Gagal insert ke database: {e}")
            print("Data tetap aman di matchmaster_backup.json")

        execution_time = time.time() - start_time

        print("Scraping complete!")
        print(f"Time taken: {execution_time:.2f} seconds")
        print("scans: ", scans)
        print("skips: ", skips)
        print("na: ", na)