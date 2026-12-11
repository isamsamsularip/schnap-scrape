from dotenv import load_dotenv
import requests
import mysql.connector
from concurrent.futures import ThreadPoolExecutor, as_completed
from bs4 import BeautifulSoup
import os
import time
import csv
import json
import re
import sys

# ======================================
# LOAD ENV
# ======================================

load_dotenv()

# ======================================
# CONFIG
# ======================================

BATCH_SIZE = 50
MAX_WORKERS = 3

start_time = time.time()

# ======================================
# GAFCONTROL CONFIG
# ======================================

BASE_SITE_URL = "https://www.gafcontrol.com.au"
SEARCH_URL    = f"{BASE_SITE_URL}/shop/search/shop"

# Update cookie dari browser kalau session expired
COOKIES = {
    "BNI_persistence" : "DL2QPG8tP1ODh-fc2fggsCzaG818jjM9ibK4C5AATpG2z6RS6-FRCB9L8F-MTlu9sBYm0LaO7EiWXwuco6IIkA==",
    "JSESSIONID"      : "2993982d-c63b-4584-804a-4e4e79c1ea19",
    "BNES_JSESSIONID" : "CsEJ+oF2hSZQKgHQ+U88I7aWxGeoSlk7lTpFA0VnoVP8WnDnfOf2YjEge0TWf1kYgDZunxaHUbsPWJBJA2j0XAXYVF+9TL41SvqbEAtOyrko2lPb/08gVQ==",
}

# Update __ncforminfo dari browser kalau expired
NCFORMINFO = "xRVVSsPPBR6jaETL_SQ5DpV5ek3wOa5UqMe6z5H9zDTFS-quF2dlY8dSmHUh0Hw-V6ml9dK4Q-Jeh-jbESTjUE9fea68Vyt8"

HEADERS = {
    "Accept"                   : "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,image/apng,*/*;q=0.8,application/signed-exchange;v=b3;q=0.7",
    "Accept-Language"          : "en,id;q=0.9",
    "Cache-Control"            : "no-cache",
    "Connection"               : "keep-alive",
    "Content-Type"             : "application/x-www-form-urlencoded",
    "Origin"                   : BASE_SITE_URL,
    "Pragma"                   : "no-cache",
    "Referer"                  : f"{BASE_SITE_URL}/shop/",
    "Sec-Fetch-Dest"           : "document",
    "Sec-Fetch-Mode"           : "navigate",
    "Sec-Fetch-Site"           : "same-origin",
    "Sec-Fetch-User"           : "?1",
    "Upgrade-Insecure-Requests": "1",
    "User-Agent"               : "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/149.0.0.0 Safari/537.36",
    "sec-ch-ua"                : '"Google Chrome";v="149", "Chromium";v="149", "Not)A;Brand";v="24"',
    "sec-ch-ua-mobile"         : "?0",
    "sec-ch-ua-platform"       : '"Windows"',
}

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

def get_skus_from_csv(path):
    with open(path, encoding="utf-8") as f:
        reader = csv.reader(f)
        return list(reader)[1:]  # skip header

# ======================================
# EXISTING SKU CHECK
# ======================================

def get_existing_skus(sku_list):
    if not sku_list:
        return set()
    db     = get_db_connection()
    cursor = db.cursor()
    placeholders = ",".join(["%s"] * len(sku_list))
    cursor.execute(
        f"SELECT sku FROM gafcontrol_com_au2 WHERE sku IN ({placeholders})",
        tuple(sku_list)
    )
    results = cursor.fetchall()
    cursor.close()
    db.close()
    return set(r[0] for r in results)

# ======================================
# INSERT
# ======================================

def insert_batch(products):
    if not products:
        return
    db     = get_db_connection()
    cursor = db.cursor()
    query  = """
        INSERT INTO gafcontrol_com_au2
            (title, source, description, images, sku, brand, brand_id, attachments, main_category)
        VALUES
            (%s, %s, %s, %s, %s, %s, %s, %s, %s)
        ON DUPLICATE KEY UPDATE
            title         = VALUES(title),
            source        = VALUES(source),
            description   = VALUES(description),
            images        = VALUES(images),
            brand         = VALUES(brand),
            brand_id      = VALUES(brand_id),
            attachments   = VALUES(attachments),
            main_category = VALUES(main_category)
    """
    values = [
        (p["title"], p["source"], p["description"], p["images"],
         p["sku"], p["brand"], p["brand_id"], p["attachments"], p["main_category"])
        for p in products
    ]
    cursor.executemany(query, values)
    db.commit()
    cursor.close()
    db.close()
    print(f"  ✅ Inserted/updated {len(products)} records")

# ======================================
# STEP 1 — SEARCH → DAPAT URL + IMAGE
# ======================================

def search_product(sku, retries=3):
    """
    POST ke search page, parse .cartThumb.item untuk dapat:
      - href  → URL detail produk  (/shop/maxim-electric-knife-120w/MEK120)
      - image → dari style background:url('/thumbnailsmall/MEK120.jpg')
      - item  → product ID

    Return dict {url, image, item_id} atau None kalau tidak ketemu.
    """
    payload = {
        "searchString" : sku,
        "ncformfield"  : "",
        "__ncforminfo" : NCFORMINFO,
    }

    for attempt in range(retries):
        try:
            r = requests.post(
                SEARCH_URL,
                headers=HEADERS,
                cookies=COOKIES,
                data=payload,
                timeout=30,
                allow_redirects=True,
            )

            if r.status_code != 200:
                print(f"  ⚠️  Search status {r.status_code} — {sku}")
                time.sleep(2)
                continue

            soup  = BeautifulSoup(r.text, "html.parser")

            # Struktur: <a class="cartThumb item" href="/shop/.../MEK120" item="133885">
            cards = soup.select("a.cartThumb.item, a.cartThumb")

            for card in cards:
                href = card.get("href", "")

                # Cari card yang href-nya diakhiri /SKU
                if not re.search(rf'/{re.escape(sku)}$', href, re.IGNORECASE):
                    continue

                full_url = BASE_SITE_URL + href if href.startswith("/") else href
                item_id  = card.get("item", "")

                # Ambil image dari style background:url('...')
                image_div = card.select_one(".image")
                image_url = ""
                if image_div:
                    style = image_div.get("style", "")
                    match = re.search(r"url\(['\"]?([^'\")\s]+)['\"]?\)", style)
                    if match:
                        img_path  = match.group(1)
                        image_url = BASE_SITE_URL + img_path if img_path.startswith("/") else img_path

                return {
                    "url"     : full_url,
                    "image"   : image_url,
                    "item_id" : item_id,
                }

            # Tidak ada card yang exact match — SKU tidak ditemukan
            return None

        except Exception as e:
            print(f"  Retry {attempt+1}/{retries} search {sku}: {e}")
            time.sleep(2)

    return None

# ======================================
# STEP 2 — FETCH DETAIL PAGE
# ======================================

def fetch_detail_page(url, retries=3):
    """GET halaman detail produk, return HTML string."""
    detail_headers = {**HEADERS,
                      "Content-Type": "text/html",
                      "Referer"     : SEARCH_URL}
    detail_headers.pop("Content-Type", None)  # GET tidak perlu Content-Type form

    for attempt in range(retries):
        try:
            r = requests.get(
                url,
                headers={k: v for k, v in HEADERS.items() if k != "Content-Type"},
                cookies=COOKIES,
                timeout=30,
                allow_redirects=True,
            )
            if r.status_code == 200:
                return r.text
            print(f"  ⚠️  Detail status {r.status_code} — {url}")
        except Exception as e:
            print(f"  Retry {attempt+1}/{retries} detail {url}: {e}")
        time.sleep(2)

    return None

# ======================================
# STEP 3 — PARSE DETAIL PAGE
# ======================================

def parse_detail_page(html, sku, product_url, search_image):
    """
    Dari halaman detail ambil:
      - title       → <h1> atau .productName
      - description → teks deskripsi produk (paragraf + bullet list)
      - images      → img di area produk (fallback ke search_image)
      - brand       → .brand atau breadcrumb
      - category    → breadcrumb

    Contoh deskripsi yang diharapkan:
      The Electric knife is designed for home catering, cafés...
      120 Watts carving motor
      Serrated stainless steel cutting blades
      ...
    """
    soup = BeautifulSoup(html, "html.parser")

    # ── Title ──
    title = ""
    for sel in ["h1.productName", "h1.product-title", "h1.product-name", ".productName h1", "h1"]:
        tag = soup.select_one(sel)
        if tag:
            title = tag.get_text(strip=True)
            break

    # ── Description ──
    desc_text = ""
    for sel in [
        ".productDescription",
        ".product-description",
        "#productDescription",
        ".description",
        ".productDetails",
        ".product-details",
        "[class*='productDesc']",
        "[class*='description']",
    ]:
        tag = soup.select_one(sel)
        if tag:
            lines = []
            for elem in tag.descendants:
                if elem.name == "li":
                    text = elem.get_text(strip=True)
                    if text:
                        lines.append(f"• {text}")
                elif elem.name == "p":
                    text = elem.get_text(strip=True)
                    if text:
                        lines.append(text)
                elif elem.name == "br":
                    lines.append("")
            desc_text = "\n".join(lines).strip()
            if not desc_text:
                desc_text = tag.get_text(separator="\n", strip=True)
            if desc_text:
                break

    # ── Images ──
    images = []
    for sel in [".productImage", ".product-image", ".productImages", ".product-images", ".productPhoto"]:
        section = soup.select_one(sel)
        if section:
            for img in section.find_all("img"):
                src = img.get("src") or img.get("data-src") or ""
                if src:
                    images.append(BASE_SITE_URL + src if src.startswith("/") else src)
            break

    # Fallback ke thumbnail dari search
    if not images and search_image:
        images.append(search_image)

    # ── Brand ──
    brand = ""
    for sel in [".brand", ".productBrand", ".product-brand", "[class*='brand']", ".manufacturer"]:
        tag = soup.select_one(sel)
        if tag:
            brand = tag.get_text(strip=True)
            break

    # ── Category dari breadcrumb ──
    main_category = "-"
    crumbs = soup.select(".breadcrumb a, nav.breadcrumb a, ol.breadcrumb li a, [class*='breadcrumb'] a")
    # Breadcrumb: Home > Category > Sub > Product — ambil 1 sebelum terakhir
    if len(crumbs) >= 2:
        main_category = crumbs[-2].get_text(strip=True)
    elif len(crumbs) == 1:
        main_category = crumbs[0].get_text(strip=True)

    return {
        "title"        : title or sku,
        "source"       : product_url,
        "description"  : json.dumps({
                            "description"   : desc_text,
                            "main-category" : main_category,
                            "sku"           : sku,
                            "brand"         : brand,
                            "page_title"    : title,
                         }, ensure_ascii=False),
        "images"       : ", ".join(images),
        "sku"          : sku,
        "brand"        : brand or "-",
        "brand_id"     : 99999,   # sesuaikan brand_id di DB kamu
        "attachments"  : "",
        "main_category": main_category,
    }

# ======================================
# PROCESS SKU
# ======================================

def process_sku(sku):
    # Step 1: search → URL + thumbnail
    found = search_product(sku)

    if not found:
        print(f"  ❌ Not found in search: {sku}")
        return None

    product_url  = found["url"]
    search_image = found["image"]

    # Step 2: fetch detail page
    html = fetch_detail_page(product_url)

    if not html:
        print(f"  ❌ Detail page failed: {sku} ({product_url})")
        return None

    # Step 3: parse detail
    product = parse_detail_page(html, sku, product_url, search_image)

    desc_preview = json.loads(product["description"])["description"][:80].replace("\n", " ")
    print(f"  ✅ {sku} | {product['title'][:50]} | {desc_preview}...")

    return product

# ======================================
# DEBUG HELPERS
# ======================================

def debug_search(sku):
    """Simpan HTML hasil search & print card yang ditemukan."""
    payload = {"searchString": sku, "ncformfield": "", "__ncforminfo": NCFORMINFO}
    r = requests.post(SEARCH_URL, headers=HEADERS, cookies=COOKIES,
                      data=payload, timeout=30, allow_redirects=True)
    path = f"debug_search_{sku}.html"
    with open(path, "w", encoding="utf-8") as f:
        f.write(r.text)
    print(f"✅ Saved → {path} ({len(r.text):,} chars)")

    soup  = BeautifulSoup(r.text, "html.parser")
    cards = soup.select("a.cartThumb.item, a.cartThumb")
    print(f"\n--- .cartThumb cards found: {len(cards)} ---")
    for c in cards:
        href    = c.get("href", "")
        item_id = c.get("item", "")
        img_div = c.select_one(".image")
        style   = img_div.get("style", "") if img_div else ""
        print(f"  href={href}  item={item_id}  style={style[:60]}")


def debug_detail(url):
    """Simpan HTML halaman detail & print class-class yang ada."""
    r = requests.get(url, headers={k: v for k, v in HEADERS.items() if k != "Content-Type"},
                     cookies=COOKIES, timeout=30, allow_redirects=True)
    path = "debug_detail.html"
    with open(path, "w", encoding="utf-8") as f:
        f.write(r.text)
    print(f"✅ Saved → {path} ({len(r.text):,} chars)")

    soup = BeautifulSoup(r.text, "html.parser")
    print(f"\n--- h1 tags ---")
    for h in soup.find_all("h1"):
        print(f"  class={h.get('class')}  text={h.get_text(strip=True)[:60]}")

    print(f"\n--- Unique classes (first 60) ---")
    seen = set()
    for tag in soup.find_all(True):
        for cls in tag.get("class", []):
            if cls not in seen:
                seen.add(cls)
                print(f"  .{cls}")
            if len(seen) >= 60:
                break
        if len(seen) >= 60:
            break

# ======================================
# MAIN
# ======================================

if __name__ == "__main__":

    # Debug mode:
    #   python dingaf_scraper.py --debug-search MEK120
    #   python dingaf_scraper.py --debug-detail https://www.gafcontrol.com.au/shop/maxim-electric-knife-120w/MEK120
    if len(sys.argv) >= 3:
        if sys.argv[1] == "--debug-search":
            debug_search(sys.argv[2])
            sys.exit(0)
        elif sys.argv[1] == "--debug-detail":
            debug_detail(sys.argv[2])
            sys.exit(0)

    # ── Normal scrape ──
    csv_path = "../assets/pre-processed.csv"
    rows     = get_skus_from_csv(csv_path)

    filtered_rows = [
        r for r in rows
        if len(r) >= 2 and r[0].strip().lower() == "new scrape"
    ]

    print(f"Total rows to process: {len(filtered_rows)}")

    for i in range(0, len(filtered_rows), BATCH_SIZE):
        batch_rows = filtered_rows[i:i + BATCH_SIZE]
        sku_list   = [row[1].strip() for row in batch_rows]

        print(f"\n🚀 Batch {i // BATCH_SIZE + 1} — {len(sku_list)} SKUs")

        existing_skus   = get_existing_skus(sku_list)
        rows_to_process = [r for r in batch_rows if r[1].strip() not in existing_skus]

        print(f"  Skip existing : {len(existing_skus)}")
        print(f"  Will scrape   : {len(rows_to_process)}")

        batch_results = []

        with ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:
            futures = {
                executor.submit(process_sku, row[1].strip()): row
                for row in rows_to_process
            }
            for future in as_completed(futures):
                result = future.result()
                if result:
                    batch_results.append(result)

        insert_batch(batch_results)
        time.sleep(2)

    elapsed = time.time() - start_time
    print("\n===================")
    print("🎉 ALL DONE")
    print(f"Time: {elapsed:.2f}s")
    print("===================")