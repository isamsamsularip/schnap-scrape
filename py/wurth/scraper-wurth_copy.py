from dotenv import load_dotenv
import requests
import json
import mysql.connector
from bs4 import BeautifulSoup
from concurrent.futures import ThreadPoolExecutor, as_completed
from selenium import webdriver
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.common.by import By
import os
import time
from threading import Lock
import re
import csv

# -------------------- SETUP --------------------
load_dotenv()
data_lock = Lock()
start_time = time.time()
scans = 0
skips = 0
na = 0
url = "https://eshop.wurth.com.au/"
products = []
data = []

headers = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                  "AppleWebKit/537.36 (KHTML, like Gecko) "
                  "Chrome/91.0.4472.124 Safari/537.36"
}

# -------------------- DATABASE --------------------
def get_db_connection():
    return mysql.connector.connect(
        host=os.getenv('DB_HOST'),
        user=os.getenv('DB_USER'),
        password=os.getenv('DB_PASSWORD'),
        database=os.getenv('DB_DATABASE'),
        connection_timeout=6000
    )

def insert_products(data):
    if not data:
        print("Tidak ada data untuk dimasukkan ke database.")
        return

    db = get_db_connection()
    cursor = db.cursor()

    query = """
        INSERT INTO eshop_wurth_com_au_batch3 
        (title, new_title, source, description, images, sku, osku, brand, brand_id, attachments, sub_category, main_category)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        ON DUPLICATE KEY UPDATE
            title = VALUES(title),
            new_title = VALUES(new_title),
            source = VALUES(source),
            description = VALUES(description),
            images = VALUES(images),
            sku = VALUES(sku),
            osku = VALUES(osku),
            brand = VALUES(brand),
            brand_id = VALUES(brand_id),
            attachments = VALUES(attachments),
            sub_category = VALUES(sub_category),
            main_category = VALUES(main_category)
    """

    values = [
        (
            item["title"],
            item["new_title"],
            item["source"],
            item["description"],
            item["images"],
            item["sku"],
            item["osku"],
            item["brand"],
            item["brand_id"],
            item["attachments"],
            item.get("sub_category"),
            item.get("main_category"),
        )
        for item in data
    ]

    batch_size = 1000
    for i in range(0, len(values), batch_size):
        batch = values[i:i + batch_size]
        cursor.executemany(query, batch)
        db.commit()
        print(f"✅ Inserted batch {i // batch_size + 1} ({len(batch)} records)")

    cursor.close()
    db.close()
    print("✅ Semua data berhasil diinsert!")

# -------------------- SCRAPER --------------------

def get_pdfs_via_api(sku):
    """Coba ambil PDF dari API tersembunyi."""
    api_url = f"https://eshop.wurth.com.au/is-bin/INTERSHOP.enfinity/WFS/3102-B1-Site/en_GB/-/AUD/ViewProductDocuments-Get?ProductSKU={sku}"
    try:
        r = requests.get(api_url, headers=headers, timeout=10)
        if r.status_code == 200 and ".pdf" in r.text.lower():
            soup = BeautifulSoup(r.text, "html.parser")
            pdfs = [a["href"] for a in soup.find_all("a", href=True) if a["href"].endswith(".pdf")]
            pdfs = [f"https://eshop.wurth.com.au{p}" if p.startswith("/") else p for p in pdfs]
            if pdfs:
                print(f"📄 PDF via API ditemukan ({len(pdfs)}) untuk SKU {sku}")
                return pdfs
    except Exception as e:
        print(f"API PDF gagal untuk {sku}: {e}")
    return []

def get_pdfs_via_selenium(product_url):
    """Ambil PDF dari tab Documents via headless Chrome."""
    options = Options()
    options.add_argument("--headless")
    options.add_argument("--no-sandbox")
    options.add_argument("--disable-dev-shm-usage")
    driver = webdriver.Chrome(options=options)

    pdf_links = []
    try:
        driver.get(product_url)
        time.sleep(4)

        # klik tab Documents
        tabs = driver.find_elements(By.CSS_SELECTOR, ".nav-tabs a")
        for tab in tabs:
            if "Document" in tab.text:
                tab.click()
                time.sleep(3)
                break

        anchors = driver.find_elements(By.CSS_SELECTOR, "a[href$='.pdf']")
        for a in anchors:
            href = a.get_attribute("href")
            if href and href.lower().endswith(".pdf"):
                # filter PDF umum (Terms, Privacy, dll)
                if not any(bad in href.lower() for bad in [
                    "privacy", "terms", "policy", "supplier", "returns"
                ]):
                    pdf_links.append(href)

        if pdf_links:
            print(f"📎 Found {len(pdf_links)} PDFs via Selenium: {pdf_links}")
        else:
            print(f"❌ Tidak ditemukan PDF attachments di {product_url}")
    except Exception as e:
        print(f"Error Selenium PDF di {product_url}: {e}")
    finally:
        driver.quit()

    return pdf_links

def scrape_product(product_url, sku, title):
    global scans, skips

    with data_lock:
        if product_url in data:
            skips += 1
            print(f"Skips: {skips} : {product_url}")
            return
        else:
            data.append(product_url)

    print(f"Scraping: {product_url}")

    try:
        response = requests.get(product_url, headers=headers, timeout=25)
        response.raise_for_status()
        soup = BeautifulSoup(response.text, 'html.parser')
    except Exception as e:
        print(f"Gagal akses {product_url}: {e}")
        return

    # --- Breadcrumb kategori
    breadcrumb = soup.select(".breadcrumb a")
    main_category = breadcrumb[1].text.strip() if len(breadcrumb) > 1 else ""
    sub_category = breadcrumb[2].text.strip() if len(breadcrumb) > 2 else ""

    # --- Gambar utama
    img_el = soup.select_one("#detailImage img.img-fluid.js-socialshare-media")
    img = img_el["src"] if img_el and img_el.get("src") else ""

    # --- Judul
    title_new_el = soup.select_one("h1.js-socialshare-subject")
    title_new = title_new_el.get_text(strip=True) if title_new_el else title

    # --- Deskripsi
    desc_el = soup.select_one("#productDetailCenterDescription")
    desc = desc_el.get_text(separator="\n", strip=True) if desc_el else ""

    # --- Ambil PDF
    pdf_list = get_pdfs_via_api(sku)
    if not pdf_list:
        pdf_list = get_pdfs_via_selenium(product_url)

    # --- Gabungkan hasil akhir
    description = {
        "general_description": "",
        "specification": desc,
        "main-category": main_category,
        "sub-category": sub_category,
        "sku": sku
    }

    products.append({
        "title": title,
        "new_title": title_new,
        "source": product_url,
        "description": json.dumps(description, indent=4, ensure_ascii=False),
        "images": img,
        "sku": sku,
        "osku": "0" + sku,
        "brand": "WURTH",
        "brand_id": 11339,
        "attachments": ", ".join(pdf_list),
        "sub_category": sub_category,
        "main_category": main_category
    })

    scans += 1
    print(f"✅ Scanned: {scans} | {sku} | {product_url}")

# -------------------- SKU SCRAPER --------------------
def scrape_sub_category(sku, title):
    global na
    try:
        response = requests.get(
            f"https://eshop.wurth.com.au/is-bin/INTERSHOP.enfinity/WFS/3102-B1-Site/en_GB/-/AUD/ViewParametricSearch-Suggest?SearchTerm=0{sku}",
            headers=headers, timeout=15
        )
        if response.status_code == 200:
            data_json = response.json()
            if "products" in data_json and data_json["products"]:
                product = data_json["products"][0]
                label = re.sub(r"[^a-zA-Z0-9\s]", "", product.get("label", "")).strip().replace(" ", "-")
                desc = re.sub(r"[^a-zA-Z0-9\s]", "", product.get("description", "")).strip().replace(" ", "-")
                value = product.get("value", "")
                product_url = f"https://eshop.wurth.com.au/{label}-{desc}/{value}.sku"
                print(f"🔗 {sku} Ditemukan: {product_url}")
                scrape_product(product_url, sku, title)
            else:
                na += 1
                print(f"Tidak ditemukan produk untuk SKU: 0{sku}")
        else:
            print(f"Gagal akses SKU: 0{sku} | Status: {response.status_code}")
    except Exception as e:
        print(f"Error di SKU {sku}: {e}")

# -------------------- CSV LOADER --------------------
def get_links_from_csv():
    with open('../assets/pre-processed-wurth-batch3-price-data_sample.csv', encoding='utf-8') as file:
        reader = csv.reader(file)
        return list(reader)[1:]

# -------------------- MAIN --------------------
links = get_links_from_csv()
valid_links = [link for link in links if len(link) >= 6 and link[0].strip() and link[1].strip()]

print(f"Total baris valid: {len(valid_links)} dari {len(links)} total baris")

with ThreadPoolExecutor(max_workers=5) as executor:
    futures = [executor.submit(scrape_sub_category, link[0].strip(), link[1].strip()) for link in valid_links]
    for future in as_completed(futures):
        future.result()

insert_products(products)

execution_time = time.time() - start_time
print("\n===============================")
print("Scraping complete!")
print(f"Time taken: {execution_time:.2f} seconds")
print(f"Scans: {scans}")
print(f"Skips: {skips}")
print(f"Not Found: {na}")
print("===============================\n")
