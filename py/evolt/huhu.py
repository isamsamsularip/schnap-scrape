import os
from dotenv import load_dotenv
import requests
import os, time, csv, random
from selenium import webdriver
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.common.by import By
from bs4 import BeautifulSoup
from concurrent.futures import ThreadPoolExecutor, as_completed
import time
import mysql.connector
load_dotenv()
start_time = time.time()
scans = 0
skips = 0
na = 0 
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
    INSERT INTO atomlighting_com_au_variants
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

def scrape_sub_category(sku):
    global na
    sku_clean = sku.split("/")[0].strip()
    search_url = f"https://atomlighting.com.au/wp-admin/admin-ajax.php?action=woodmart_ajax_search&number=30&post_type=product&query={sku_clean}"
    response = safe_request(search_url)
    if not response:
        print(f"⚠️ Error di SKU {sku_clean}")
        return None

    try:
        data_json = response.json()
    except:
        print(f"❌ Response bukan JSON untuk SKU {sku_clean}")
        return None

    suggestions = data_json.get("suggestions", [])
    if not suggestions:
        na += 1
        print(f"❌ Tidak ditemukan produk untuk SKU: {sku_clean}")
        return None

    for item in suggestions:
        sku_value = item.get("value", "").strip()
        permalink = item.get("permalink", "").replace("\\/", "/")

        if sku_value.upper().startswith(sku_clean.upper()):
            print(f"🔗 Ditemukan produk untuk SKU {sku}: {permalink}")
            return permalink   # <---- DIKEMBALIKAN KE MAIN

    na += 1
    print(f"❌ Tidak ditemukan produk untuk SKU: {sku}")
    return None

# =========================
# Fungsi Scrape
# =========================
def scrape_product_variant(product_url):
    options = Options()
    options.add_argument("--headless")
    options.add_argument("--disable-gpu")
    options.add_argument("--no-sandbox")
    options.add_argument("--window-size=1920,1080")
    options.add_experimental_option('excludeSwitches', ['enable-logging'])

    driver = webdriver.Chrome(options=options)

    variant_data = {
        "product_source": "atomlighting.com.au",
        "variant_value": "",
        "variant_text": "",
        "sku": "",
        "product_url": product_url,
        "image_url": "",
        "specifications": ""
    }

    try:
        driver.get(product_url)
        time.sleep(2)

        # Ambil gambar pertama
        try:
            fig = driver.find_element(By.CSS_SELECTOR, "figure.woocommerce-product-gallery__image img")
            img_url = fig.get_attribute("data-src") or fig.get_attribute("src")
            variant_data["image_url"] = img_url
        except:
            print("⚠️ Tidak ada image gallery")
            variant_data["image_url"] = ""

        # TAB SPECIFICATIONS
        try:
            spec_tab = driver.find_element(By.ID, "tab-atom_info_table")
            spec_html = spec_tab.get_attribute("innerHTML")
            soup_spec = BeautifulSoup(spec_html, "html.parser")
            variant_data["specifications"] = soup_spec.get_text("\n", strip=True)
        except:
            print("⚠️ Tidak ada tab Specifications")
            variant_data["specifications"] = ""

        # TAB ORDERING (VARIANT TABLE)
        try:
            order_tab = driver.find_element(By.ID, "tab-atom_order_table")
            order_html = order_tab.get_attribute("innerHTML")
            soup_order = BeautifulSoup(order_html, "html.parser")
            table_rows = soup_order.select("table tbody tr")
        except:
            print("⚠️ Tidak ada tab Ordering Information")
            return

        # Insert semua variant row
        if len(table_rows) > 1:
            for tr in table_rows[1:]:
                tds = tr.select("td")
                if len(tds) >= 3:
                    variant_data["variant_value"] = tds[0].get_text(strip=True)
                    variant_data["variant_text"] = tds[2].get_text(strip=True)
                    variant_data["sku"] = tds[1].get_text(strip=True)
                    insert_variant_to_db(variant_data)

    finally:
        driver.quit()

# =========================
# Contoh pemakaian
# =========================
def get_links_from_csv(path):
    with open(path, encoding='utf-8') as f:
        reader = csv.reader(f)
        return list(reader)[1:]
    
def clean_sku(sku):
    sku = sku.strip()
    return sku.split("/")[0] if "/" in sku else sku

# ===============================
# MAIN
# ===============================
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
