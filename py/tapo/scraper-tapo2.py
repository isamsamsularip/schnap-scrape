from dotenv import load_dotenv
import os
import csv
import time
import random
import mysql.connector
from threading import Lock
from concurrent.futures import ThreadPoolExecutor, as_completed
from selenium import webdriver
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from urllib.parse import urljoin

# ===============================
# CONFIG
# ===============================
load_dotenv()
data_lock = Lock()
start_time = time.time()
scans = 0
skips = 0
na = 0
products = []
data = []
CSV_BACKUP_FILE = "backup_tapo.csv"

# ===============================
# INIT DB
# ===============================
def get_db_connection():
    return mysql.connector.connect(
        host=os.getenv("DB_HOST"),
        user=os.getenv("DB_USER"),
        password=os.getenv("DB_PASSWORD"),
        database=os.getenv("DB_DATABASE"),
        connection_timeout=6000
    )

# ===============================
# CSV BACKUP FUNCTION
# ===============================
def backup_to_csv():
    if not products:
        return

    with data_lock:
        file_exists = os.path.isfile(CSV_BACKUP_FILE)

        with open(CSV_BACKUP_FILE, mode="a", newline="", encoding="utf-8") as file:
            writer = csv.writer(file)

            if not file_exists:
                writer.writerow([
                    "title", "new_title", "source", "description", "images",
                    "sku", "osku", "brand", "brand_id",
                    "attachments", "sub_category", "main_category"
                ])

            for item in products:
                writer.writerow([
                    item["title"], item["new_title"], item["source"], item["description"],
                    item["images"], item["sku"], item["osku"], item["brand"], item["brand_id"],
                    item["attachments"], item.get("sub_category", ""), item.get("main_category", "")
                ])

        print(f"📦 CSV Backup Saved: {len(products)} items")

# ===============================
# SELENIUM DRIVER
# ===============================
def init_driver():
    chrome_options = Options()
    chrome_options.add_argument("--headless=new")
    chrome_options.add_argument("--disable-gpu")
    chrome_options.add_argument("--no-sandbox")
    chrome_options.add_argument("--disable-dev-shm-usage")
    chrome_options.add_argument(f"user-agent=Mozilla/5.0 (Windows NT 10.0; Win64; x64)")
    chrome_driver_path = r"C:\chromedriver\chromedriver.exe"
    return webdriver.Chrome(service=Service(chrome_driver_path), options=chrome_options)

# ===============================
# SCRAPE PRODUCT
# ===============================
def scrape_product(driver, product_url, sku, title):
    global scans, skips

    with data_lock:
        if product_url in data:
            skips += 1
            return
        data.append(product_url)

    try:
        driver.get(product_url)
        wait = WebDriverWait(driver, 10)

        try:
            title_new = wait.until(
                EC.presence_of_element_located((By.CSS_SELECTOR, ".prod_info h1"))
            ).text.strip()
        except:
            title_new = title

        try:
            osku = driver.find_element(
                By.CSS_SELECTOR, ".prod_info .sku-display"
            ).text.replace("SKU:", "").strip()
        except:
            osku = sku

        try:
            WebDriverWait(driver, 10).until(
                EC.presence_of_element_located((By.CSS_SELECTOR, ".cts_slickMainImg img"))
            )
            img = driver.find_element(
                By.CSS_SELECTOR, ".cts_slickMainImg .slick-current img"
            ).get_attribute("src")
            img = urljoin("https://www.devicedeal.com.au/", img)
        except:
            img = "N/A"

        try:
            highlights_box = driver.find_element(By.CSS_SELECTOR, "div.box.highlights")
            description = " ".join(
                [item.text.strip() for item in highlights_box.find_elements(By.TAG_NAME, "li")]
            )
        except:
            description = title_new

        with data_lock:
            products.append({
                "title": title,
                "new_title": title_new,
                "source": product_url,
                "description": description,
                "images": img,
                "sku": sku,
                "osku": osku,
                "brand": "Tapo",
                "brand_id": 11592,
                "attachments": "",
                "sub_category": "",
                "main_category": ""
            })
            scans += 1

        # Auto insert per batch
        if len(products) >= 50:
            batch_insert_and_backup()

    except Exception as e:
        print("ERROR scrape_product:", e)

# ===============================
# FIND PRODUCT IN SEARCH RESULTS
# ===============================
def scrape_sub_category(sku, title):
    global na
    driver = init_driver()

    try:
        search_url = f"https://www.devicedeal.com.au/?rf=kw&kw={sku}"
        driver.get(search_url)

        wait = WebDriverWait(driver, 10)

        # Anti bot: scroll and wait
        driver.execute_script("window.scrollTo(0, 300)")
        time.sleep(random.uniform(1.5, 3.5))

        try:
            wait.until(EC.presence_of_element_located((By.CSS_SELECTOR, "article.wrapper-thumbnail")))
            products_found = driver.find_elements(By.CSS_SELECTOR, "article.wrapper-thumbnail")
        except:
            time.sleep(3)
            driver.refresh()
            try:
                wait.until(EC.presence_of_element_located((By.CSS_SELECTOR, "article.wrapper-thumbnail")))
                products_found = driver.find_elements(By.CSS_SELECTOR, "article.wrapper-thumbnail")
            except:
                print(f"❌ NOT FOUND: {sku} - {title}")
                na += 1
                return

        found = False
        for card in products_found:
            try:
                meta_tags = card.find_elements(By.CSS_SELECTOR, "meta")
                found_sku = meta_tags[1].get_attribute("content")
                if sku.upper() in found_sku.upper():
                    product_url = card.find_element(
                        By.CSS_SELECTOR, "a.thumbnail-image"
                    ).get_attribute("href")
                    scrape_product(driver, product_url, sku, title)
                    found = True
                    break
            except:
                continue

        if not found:
            na += 1

    except Exception as e:
        print("ERROR scrape_sub_category:", e)
    finally:
        driver.quit()

# ===============================
# INSERT TO DB & BACKUP CSV
# ===============================
def batch_insert_and_backup(batch_size=50):
    global products
    if not products:
        return

    try:
        db = get_db_connection()
        cursor = db.cursor()
        query = """
            INSERT IGNORE INTO tplink_com_au2
            (title, new_title, source, description, images, sku, osku,
            brand, brand_id, attachments, sub_category, main_category)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        """

        while len(products) >= batch_size:
            with data_lock:
                batch = products[:batch_size]
                products = products[batch_size:]

            cursor.executemany(query, [
                (item["title"], item["new_title"], item["source"], item["description"],
                 item["images"], item["sku"], item["osku"], item["brand"], item["brand_id"],
                 item["attachments"], item.get("sub_category",""), item.get("main_category",""))
                for item in batch
            ])
            db.commit()
            print(f"📥 Inserted {len(batch)} records to DB")

            backup_to_csv()

        cursor.close()
        db.close()

    except Exception as e:
        print("DB ERROR:", e)

# ===============================
# START
# ===============================
def get_links_from_csv(path):
    with open(path, encoding="utf-8") as file:
        reader = csv.reader(file)
        return list(reader)[1:]

if __name__ == "__main__":
    links = get_links_from_csv("../assets/pre-processed-tapoe-data.csv")
    valid_links = [link for link in links if len(link) >= 6]

    with ThreadPoolExecutor(max_workers=2) as executor:
        futures = [executor.submit(scrape_sub_category, link[4], link[5]) for link in valid_links]
        for future in as_completed(futures):
            future.result()

    # Insert sisa batch
    batch_insert_and_backup()

    # Final backup
    backup_to_csv()

    print("Done! Scans:", scans, "| Skips:", skips, "| Not Found:", na)
    print(f"⏱️ Total time: {round(time.time() - start_time, 2)}s")
