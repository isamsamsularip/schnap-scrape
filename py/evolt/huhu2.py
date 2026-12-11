import os
from dotenv import load_dotenv
import requests
import time
import csv
import random
from selenium import webdriver
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.common.by import By
from bs4 import BeautifulSoup
from concurrent.futures import ThreadPoolExecutor, as_completed
import mysql.connector

load_dotenv()
start_time = time.time()
scans = 0
skips = 0
na = 0

headers = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                  "AppleWebKit/537.36 (KHTML, like Gecko) "
                  "Chrome/91.0.4472.124 Safari/537.36"
}

# =========================
# Fungsi koneksi DB
# =========================
def get_db_connection():
    return mysql.connector.connect(
        host=os.getenv('DB_HOST'),
        user=os.getenv('DB_USER'),
        password=os.getenv('DB_PASSWORD'),
        database=os.getenv('DB_DATABASE'),
        connection_timeout=6000
    )

def safe_request(url, headers=None, retries=3, timeout=30):
    for attempt in range(retries):
        try:
            resp = requests.get(url, headers=headers, timeout=timeout)
            if resp.status_code == 200:
                return resp
            else:
                print(f"⚠️ Status {resp.status_code} untuk {url}")
        except Exception as e:
            print(f"⚠️ Gagal akses ({attempt+1}/{retries}): {e}")
        time.sleep(random.uniform(3, 7))
    return None

# =========================
# Fungsi Insert ke DB
# =========================
def insert_variant_to_db(data):
    conn = get_db_connection()
    cursor = conn.cursor()

    sql = """
    INSERT INTO ektor_com_au_variants2
    (product_source, variant_value, variant_text, sku, product_url, image_url, specifications)
    VALUES (%s, %s, %s, %s, %s, %s, %s)
    ON DUPLICATE KEY UPDATE
        variant_text = VALUES(variant_text),
        sku = VALUES(sku),
        product_url = VALUES(product_url),
        image_url = VALUES(image_url),
        specifications = VALUES(specifications)
    """
    values = (
        data["product_source"],
        data["variant_value"],
        data["variant_text"],
        data["sku"],
        data["product_url"],
        data["image_url"],
        data["specifications"]
    )
    cursor.execute(sql, values)
    conn.commit()
    cursor.close()
    conn.close()
    print(f"Inserted/Updated variant → {data['variant_value']}")

# =========================
# Fungsi Scrape URL produk
# =========================
def get_product_url_from_sku(sku):

    for attempt in range(3):  # retry 3x biar tidak gampang gagal
        try:
            options = Options()
            options.add_argument("--headless=new")
            options.add_argument("--disable-gpu")
            options.add_argument("--no-sandbox")
            options.add_argument("--disable-dev-shm-usage")
            options.add_argument("--disable-blink-features=AutomationControlled")
            options.add_argument("--window-size=1920,1080")
            options.page_load_strategy = "eager"
            options.add_experimental_option('excludeSwitches', ['enable-logging'])

            driver = webdriver.Chrome(options=options)
            driver.set_page_load_timeout(20)

            search_url = f"https://ektor.com.au/?s={sku}"
            driver.get(search_url)
            time.sleep(1.5)

            # 1. Jika langsung redirect ke product
            if "/product/" in driver.current_url:
                url = driver.current_url
                driver.quit()
                return url

            # 2. Jika ada list produk dari pencarian
            try:
                first_link = driver.find_element(By.CSS_SELECTOR, "a.woocommerce-LoopProduct-link")
                url = first_link.get_attribute("href")
                driver.quit()
                return url
            except:
                pass

            driver.quit()

        except Exception as e:
            print(f"⚠️ Retry {attempt+1}/3 search URL error: {e}")
            time.sleep(2)

    print(f"❌ Tidak ada hasil untuk SKU: {sku}")
    return None

# =========================
# Fungsi Scrape sub category
# =========================
def scrape_sub_category(sku):
    global na
    product_url = get_product_url_from_sku(sku)
    if product_url:
        scrape_product(product_url, sku)
        return product_url
    else:
        na += 1
        return None

# =========================
# Fungsi Scrape Produk
# =========================
def scrape_product(product_url, sku, image_url=None, product_name=None):
    print(f"🔍 Scraping: {product_url}")
    response = safe_request(product_url, headers=headers)
    if not response:
        print(f"❌ Gagal akses {product_url}")
        return

    soup = BeautifulSoup(response.text, "html.parser")

    title_el = soup.select_one(".prod_info h1")
    title_new = title_el.get_text(strip=True) if title_el else (product_name or sku)

    sku_el = soup.select_one(".prod_info .sku-display")
    osku = sku_el.get_text(strip=True).replace("SKU:", "").strip() if sku_el else sku

    # ambil gambar utama dari Ektor
    img_tag = soup.select_one('div[itemprop="image"] img.dfd-woo-main-image')
    if img_tag and img_tag.get("src"):
        img = img_tag["src"]
    else:
        img_tag_fallback = soup.select_one(".prod_info img")
        img = img_tag_fallback["src"] if img_tag_fallback else "N/A"

    desc_tab = soup.select_one('#tab-description, .woocommerce-Tabs-panel--description, .tab-pane#description')
    spec_tab = soup.select_one('#tab-atom_info_table, #tab-specifications, .woocommerce-Tabs-panel--additional_information')
    desc = desc_tab.get_text("\n", strip=True) if desc_tab else ""
    specs = spec_tab.get_text("\n", strip=True) if spec_tab else ""
    full_desc = desc + ("\n\nSpecifications:\n" + specs if specs else "")

    scrape_product_variant(product_url)

# =========================
# Fungsi Scrape Variant
# =========================
def scrape_product_variant(product_url, sku=None, image_url=None, specifications=None):
    options = Options()
    options.add_argument("--headless")
    options.add_argument("--disable-gpu")
    options.add_argument("--no-sandbox")
    options.add_argument("--window-size=1920,1080")
    options.add_experimental_option('excludeSwitches', ['enable-logging'])
    options.page_load_strategy = "eager"

    driver = webdriver.Chrome(options=options)

    variant_data = {
        "product_source": "ektor.com.au",
        "variant_value": "",
        "variant_text": "",
        "sku": "",
        "product_url": product_url,
        "image_url": image_url or "",
        "specifications": specifications or ""
    }

    try:
        driver.set_page_load_timeout(60)
        driver.get(product_url)
        time.sleep(2)

        # Ambil main image jika belum ada
        if not variant_data["image_url"]:
            try:
                img_tag = driver.find_element(By.CSS_SELECTOR, "div.single-product-image img")
                variant_data["image_url"] = img_tag.get_attribute("src")
            except:
                print("⚠️ Tidak ada main image")
                variant_data["image_url"] = ""

        # Ambil spesifikasi jika belum ada
        if not variant_data["specifications"]:
            try:
                spec_tab = driver.find_element(By.ID, "tab-atom_info_table")
                spec_html = spec_tab.get_attribute("innerHTML")
                soup_spec = BeautifulSoup(spec_html, "html.parser")
                variant_data["specifications"] = soup_spec.get_text("\n", strip=True)
            except:
                print("⚠️ Tidak ada tab Specifications")
                variant_data["specifications"] = ""

        # Cek tab variant biasa
        try:
            order_tab = driver.find_element(By.ID, "tab-atom_order_table")
            order_html = order_tab.get_attribute("innerHTML")
            soup_order = BeautifulSoup(order_html, "html.parser")
            table_rows = soup_order.select("table tbody tr")
            if len(table_rows) > 1:
                for tr in table_rows[1:]:
                    tds = tr.select("td")
                    if len(tds) >= 3:
                        variant_data["variant_value"] = tds[0].get_text(strip=True)
                        variant_data["variant_text"] = tds[2].get_text(strip=True)
                        variant_data["sku"] = tds[1].get_text(strip=True)
                        insert_variant_to_db(variant_data)
                return
        except:
            print("⚠️ Tidak ada tab Ordering Information")

        # Jika tidak ada tab variant, cek table atom-product-listing (EV-LOG-BOOK dll)
        try:
            table = driver.find_element(By.CSS_SELECTOR, "table.atom-product-listing")
            rows = table.find_elements(By.TAG_NAME, "tr")[1:]  # skip header
            for row in rows:
                cells = row.find_elements(By.TAG_NAME, "td")
                if len(cells) >= 3:
                    variant_data["variant_value"] = cells[0].text.strip()  # Order code
                    variant_data["sku"] = cells[1].text.strip()           # Item code
                    variant_data["variant_text"] = cells[2].text.strip()  # Description
                    insert_variant_to_db(variant_data)
        except:
            print("⚠️ Tidak ada table variant sama sekali")

    finally:
        driver.quit()

# =========================
# CSV Utilities
# =========================
def get_links_from_csv(path):
    with open(path, encoding='utf-8') as f:
        reader = csv.reader(f)
        return list(reader)[1:]

def clean_sku(sku):
    sku = sku.strip()
    return sku.split("/")[0] if "/" in sku else sku

# =========================
# MAIN
# =========================
if __name__ == "__main__":
    csv_path = "../assets/pre-processed-evolt-price-data.csv"
    links = get_links_from_csv(csv_path)

    seen = set()
    sku_clean_ordered = []
    for l in links:
        if len(l) >= 6 and l[4].strip():
            sku_clean = clean_sku(l[4])
            if sku_clean not in seen:
                seen.add(sku_clean)
                sku_clean_ordered.append(sku_clean)

    print(f"Total SKU unik: {len(sku_clean_ordered)} dari {len(links)} total baris")

    product_urls = []

    # Ambil semua permalink produk
    with ThreadPoolExecutor(max_workers=3) as executor:
        futures = {executor.submit(scrape_sub_category, sku): sku for sku in sku_clean_ordered}
        for f in as_completed(futures):
            url = f.result()
            if url:
                product_urls.append(url)

    # Scrape variant tabel + spesifikasi
    for purl in product_urls:
        scrape_product_variant(purl)

    execution_time = time.time() - start_time
    print("\n===============================")
    print("Scraping complete!")
    print(f"Time taken: {execution_time:.2f} seconds")
    print(f"Not Found: {na}")
    print("===============================\n")
