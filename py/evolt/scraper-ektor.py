from dotenv import load_dotenv
import requests
import json
import mysql.connector
from bs4 import BeautifulSoup
from concurrent.futures import ThreadPoolExecutor, as_completed
import os, time, csv, random
from threading import Lock
from selenium import webdriver
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait, Select
from selenium.webdriver.support import expected_conditions as EC
from selenium.common.exceptions import TimeoutException

# ===============================
# KONFIGURASI
# ===============================
load_dotenv()
data_lock = Lock()
start_time = time.time()
scans = 0
skips = 0
na = 0
products = []
data = []

headers = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                  "AppleWebKit/537.36 (KHTML, like Gecko) "
                  "Chrome/91.0.4472.124 Safari/537.36"
}

# ===============================
# DATABASE CONNECTION
# ===============================
def get_db_connection():
    return mysql.connector.connect(
        host=os.getenv('DB_HOST'),
        user=os.getenv('DB_USER'),
        password=os.getenv('DB_PASSWORD'),
        database=os.getenv('DB_DATABASE'),
        connection_timeout=6000
    )

# ===============================
# SAFE REQUEST
# ===============================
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

# ===============================
# INSERT VARIANTS
# ===============================
def insert_variants(product_url, variants, image_url=None, specifications=None):
    if not variants:
        return

    db = get_db_connection()
    cursor = db.cursor()
    query = """
        INSERT INTO ektor_com_au_variants 
        (product_source, variant_value, variant_text, sku, product_url, image_url, specifications)
        VALUES (%s, %s, %s, %s, %s, %s, %s)
        ON DUPLICATE KEY UPDATE
            variant_text=VALUES(variant_text),
            sku=VALUES(sku),
            product_url=VALUES(product_url),
            image_url=VALUES(image_url),
            specifications=VALUES(specifications)
    """
    values = []
    for v in variants:
        sku_part = v['text'].split("-")[1].strip() if "-" in v['text'] else None
        values.append((
            product_url, 
            v['value'], 
            v['text'], 
            sku_part,
            product_url,
            image_url or "",
            specifications or ""
        ))

    cursor.executemany(query, values)
    db.commit()
    cursor.close()
    db.close()
    print(f"✅ {len(variants)} variant(s) inserted for {product_url}")

# ===============================
# GET VARIANTS SELENIUM
# ===============================
def get_variants_with_selenium(product_url, sku=None, max_fallback=2, image_url=None, specifications=None):
    options = Options()
    options.add_argument("--headless")
    options.add_argument("--disable-gpu")
    options.add_argument("--no-sandbox")
    options.add_argument("--window-size=1920,1080")
    options.add_argument("--log-level=3")
    options.add_experimental_option('excludeSwitches', ['enable-logging'])

    driver = webdriver.Chrome(options=options)
    variants = []

    try:
        driver.get(product_url)
        driver.execute_script("window.scrollTo(0, document.body.scrollHeight);")

        try:
            select_elem = WebDriverWait(driver, 15).until(
                EC.presence_of_element_located((By.ID, "selectVariant"))
            )
            select = Select(select_elem)
            for opt in select.options:
                value = opt.get_attribute("value").strip()
                text = opt.text.strip()
                variants.append({"value": value, "text": text})
                print(f"Variant found → value: {value} | text: {text}")

        except TimeoutException:
            print(f"⚠️ Variant select tidak ditemukan di {product_url}")

    finally:
        driver.quit()

    insert_variants(product_url, variants, image_url=image_url, specifications=specifications)
    return variants

# ===============================
# SCRAPE PRODUCT
# ===============================
def scrape_product(product_url, sku, image_url=None, product_name=None):
    global scans, skips
    with data_lock:
        if product_url in data:
            skips += 1
            print(f"⏭️ Skips: {skips} : {product_url}")
            return
        else:
            data.append(product_url)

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
        # fallback ke gambar lain
        img_tag_fallback = soup.select_one(".prod_info img")
        img = img_tag_fallback["src"] if img_tag_fallback else "N/A"


    desc_tab = soup.select_one('#tab-description, .woocommerce-Tabs-panel--description, .tab-pane#description')
    spec_tab = soup.select_one('#tab-atom_info_table, #tab-specifications, .woocommerce-Tabs-panel--additional_information')
    desc = desc_tab.get_text("\n", strip=True) if desc_tab else ""
    specs = spec_tab.get_text("\n", strip=True) if spec_tab else ""
    full_desc = desc + ("\n\nSpecifications:\n" + specs if specs else "")

    price_el = soup.select_one(".price_main .new_price")
    price = price_el.get_text(strip=True) if price_el else ""

    variants = get_variants_with_selenium(product_url, sku, image_url=img, specifications=full_desc)

    with data_lock:
        products.append({
            "title": title_new,
            "new_title": title_new,
            "source": product_url,
            "description": full_desc,
            "images": img,
            "sku": sku,
            "osku": osku,
            "brand": "Majortech",
            "brand_id": 11162,
            "price": price,
            "attachments": "",
            "sub_category": "",
            "main_category": ""
        })
        scans += 1
        print(f"✅ Berhasil scrape: {title_new} | SKU: {osku}")

# ===============================
# GET PRODUCT URL DARI SKU
# ===============================
def get_product_url_from_sku(sku):
    sku_clean = sku.split("/")[0].strip()
    search_url = f"https://ektor.com.au/?s={sku_clean}"

    options = Options()
    options.add_argument("--headless")
    options.add_argument("--disable-gpu")
    options.add_argument("--no-sandbox")
    options.add_argument("--window-size=1920,1080")
    options.add_argument("--log-level=3")
    options.add_experimental_option('excludeSwitches', ['enable-logging'])

    driver = webdriver.Chrome(options=options)
    product_url = None

    try:
        driver.get(search_url)
        # Tunggu sampai redirect atau produk muncul
        WebDriverWait(driver, 10).until(lambda d: d.current_url != search_url)
        product_url = driver.current_url
        print(f"🔗 Inisiator ditemukan untuk {sku}: {product_url}")
    except TimeoutException:
        print(f"❌ Tidak ditemukan produk untuk SKU: {sku}")
    finally:
        driver.quit()

    return product_url

# ===============================
# SCRAPE SUB CATEGORY
# ===============================
def scrape_sub_category(sku):
    global na
    product_url = get_product_url_from_sku(sku)
    if product_url:
        scrape_product(product_url, sku)
    else:
        na += 1

# ===============================
# INSERT PRODUCTS
# ===============================
def insert_products(products):
    if not products:
        print("Tidak ada data untuk dimasukkan ke database.")
        return

    db = get_db_connection()
    cursor = db.cursor()
    query = """
        INSERT INTO ektor_com_au 
        (title, new_title, source, description, images, sku, osku, brand, brand_id, attachments, sub_category, main_category)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        ON DUPLICATE KEY UPDATE
            title=VALUES(title), new_title=VALUES(new_title), source=VALUES(source),
            description=VALUES(description), images=VALUES(images), sku=VALUES(sku),
            osku=VALUES(osku), brand=VALUES(brand), brand_id=VALUES(brand_id),
            attachments=VALUES(attachments), sub_category=VALUES(sub_category), main_category=VALUES(main_category)
    """
    batch_size = 1000
    for i in range(0, len(products), batch_size):
        batch = products[i:i+batch_size]
        values = [(p["title"], p["new_title"], p["source"], p["description"], p["images"],
                   p["sku"], p["osku"], p["brand"], p["brand_id"], p["attachments"],
                   p.get("sub_category",""), p.get("main_category","")) for p in batch]
        cursor.executemany(query, values)
        db.commit()
        print(f"✅ Inserted batch {i//batch_size+1} ({len(batch)} records)")

    cursor.close()
    db.close()
    print("✅ Semua data berhasil diinsert!")

# ===============================
# CSV READ
# ===============================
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

    with ThreadPoolExecutor(max_workers=3) as executor:
        futures = [executor.submit(scrape_sub_category, sku) for sku in sku_clean_ordered]
        for f in as_completed(futures):
            f.result()

    insert_products(products)

    execution_time = time.time() - start_time
    print("\n===============================")
    print("Scraping complete!")
    print(f"Time taken: {execution_time:.2f} seconds")
    print(f"Scans: {scans}")
    print(f"Skips: {skips}")
    print(f"Not Found: {na}")
    print("===============================\n")
