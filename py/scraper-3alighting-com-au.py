from dotenv import load_dotenv
import requests
import json
import mysql.connector
from bs4 import BeautifulSoup
from concurrent.futures import ThreadPoolExecutor, as_completed
from urllib.parse import urljoin, urlparse
import os
import time
import re

load_dotenv()

start_time = time.time()
scans = 0
errors = 0

# ---------------------------------------------------------------- config
TABLE = "lights4less_com_au"   # ganti kalau mau masuk ke tabel lain
BRAND = "3A Lighting"
BRAND_ID = 11115

url = "https://lights4less.com.au"
LIST_URL = url + "/collections/vendors?page={page}&q=3A"
headers = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36"
}

COLUMNS = ["title", "source", "description", "images", "sku",
           "brand", "brand_id", "attachments", "main_category"]


# ---------------------------------------------------------------- DB
def get_db_connection():
    return mysql.connector.connect(
        host=os.getenv('DB_HOST'),
        user=os.getenv('DB_USER'),
        password=os.getenv('DB_PASSWORD'),
        database=os.getenv('DB_DATABASE')
    )


def insert_products(rows, chunk_size=100):
    if not rows:
        print("Tidak ada data untuk di-insert.")
        return

    db = get_db_connection()
    cursor = db.cursor()

    placeholders = "(" + ", ".join(["%s"] * len(COLUMNS)) + ")"
    update_clause = ", ".join(f"{c} = VALUES({c})" for c in COLUMNS)

    for i in range(0, len(rows), chunk_size):
        chunk = rows[i:i + chunk_size]
        query = (
            f"INSERT INTO `{TABLE}` ({', '.join(COLUMNS)}) "
            f"VALUES {', '.join([placeholders] * len(chunk))} "
            f"ON DUPLICATE KEY UPDATE {update_clause}"
        )
        flat = [row[c] for row in chunk for c in COLUMNS]
        cursor.execute(query, flat)
        db.commit()
        print(f"Insert {i + len(chunk)}/{len(rows)} ke {TABLE}")

    cursor.close()
    db.close()


# ---------------------------------------------------------------- HTTP
def fetch(u, retries=4):
    """GET dengan retry kalau kena rate limit / error server."""
    for attempt in range(retries):
        try:
            r = requests.get(u, headers=headers, timeout=30)
            if r.status_code in (429, 500, 502, 503, 504):
                print(f"status {r.status_code}, retry {attempt + 1}: {u}")
                time.sleep(5 * (attempt + 1))
                continue
            return r
        except requests.RequestException as e:
            print(f"request error ({e}), retry {attempt + 1}: {u}")
            time.sleep(2 * (attempt + 1))
    return None


def clean_url(u):
    p = urlparse(u)
    return f"{p.scheme}://{p.netloc}{p.path}"


# ---------------------------------------------------------------- kumpulkan link produk
def links_from_listing():
    """Loop halaman ?page=N&q=3A. Berhenti kalau tidak ada link BARU."""
    seen = set()
    ordered = []
    for page in range(1, 51):
        r = fetch(LIST_URL.format(page=page))
        if not r or r.status_code != 200:
            print(f"gagal ambil halaman {page}")
            break

        soup = BeautifulSoup(r.text, "html.parser")
        page_links = []
        for a in soup.select('a[href*="/products/"]'):
            href = a.get("href")
            if not href:
                continue
            link = clean_url(urljoin(url, href))
            if "/products/" in urlparse(link).path:
                page_links.append(link)

        page_links = list(dict.fromkeys(page_links))
        new = [l for l in page_links if l not in seen]
        print(f"page {page}: status={r.status_code} links={len(page_links)} new={len(new)}")
        if not new:
            break

        for l in new:
            seen.add(l)
            ordered.append(l)
        time.sleep(2)

    return ordered


# ---------------------------------------------------------------- helper teks
def html_to_text(html):
    text = BeautifulSoup(html or "", "html.parser").get_text("\n")
    text = re.sub(r'[ \t]+', ' ', text)
    text = re.sub(r'\n\s*\n+', '\n', text).strip()
    return text.replace('\n', ', ')


def sku_from_title(title):
    if " - " in title:
        return title.rsplit(" - ", 1)[-1].strip()
    return title


def build_row(product_url, title, desc, images, sku, pdfs, main_category):
    description = {
        "description": desc,
        "main-category": main_category,
        "sku": sku
    }
    return {
        "title": title,
        "source": product_url,
        "description": json.dumps(description, indent=4, ensure_ascii=False),
        "images": ', '.join(images),
        "sku": sku,
        "brand": BRAND,
        "brand_id": BRAND_ID,
        "attachments": ', '.join(pdfs),
        "main_category": main_category
    }


# ---------------------------------------------------------------- scrape 1 produk
def scrape_from_json(product_url):
    """Shopify biasanya menyediakan /products/<handle>.json"""
    r = fetch(product_url + ".json")
    if not r or r.status_code != 200:
        return None
    try:
        p = r.json().get("product")
    except ValueError:
        return None
    if not p or not p.get("title"):
        return None

    title = p["title"].strip()
    body = p.get("body_html") or ""

    sku = ""
    for v in p.get("variants", []):
        if v.get("sku"):
            sku = v["sku"].strip()
            break
    if not sku:
        sku = sku_from_title(title)

    images = [img["src"].split("?", 1)[0] for img in p.get("images", []) if img.get("src")]

    pdfs = []
    for a in BeautifulSoup(body, "html.parser").select("a[href]"):
        href = a.get("href") or ""
        if "pdf" in href.lower():
            en = a.text.strip()
            pdfs.append(href + "#{[en]:" + en + "}")

    main_category = (p.get("product_type") or "").strip() or "-"

    return build_row(product_url, title, html_to_text(body), images, sku, pdfs, main_category)


def scrape_from_html(product_url):
    """Cadangan kalau .json tidak tersedia."""
    r = fetch(product_url)
    if not r or r.status_code != 200:
        return None
    soup = BeautifulSoup(r.text, "html.parser")

    h1 = soup.select_one("h1")
    if not h1:
        return None
    title = h1.text.strip()

    meta_desc = soup.select_one('meta[property="og:description"]') or soup.select_one('meta[name="description"]')
    desc = (meta_desc.get("content") or "").strip() if meta_desc else ""

    images = []
    for m in soup.select('meta[property="og:image"]'):
        c = m.get("content")
        if c:
            images.append(c.split("?", 1)[0])

    pdfs = []
    for a in soup.select("a[href]"):
        href = a.get("href") or ""
        if ".pdf" in href.lower():
            en = a.text.strip()
            pdfs.append(urljoin(url, href) + "#{[en]:" + en + "}")

    return build_row(product_url, title, desc, images, sku_from_title(title), pdfs, "-")


def scrape_product(product_url):
    time.sleep(0.7)  # jeda kecil biar tidak kena rate limit
    row = scrape_from_json(product_url)
    if row:
        return row
    print("json gagal, coba html:", product_url)
    return scrape_from_html(product_url)


# ---------------------------------------------------------------- main
if __name__ == "__main__":
    links = links_from_listing()
    print(f"Dapat {len(links)} produk")

    BATCH = 50
    buffer = []
    failed = []
    interrupted = False

    executor = ThreadPoolExecutor(max_workers=3)
    try:
        futures = {executor.submit(scrape_product, l): l for l in links}
        for future in as_completed(futures):
            link = futures[future]
            try:
                result = future.result()
            except Exception as e:
                errors += 1
                failed.append(link)
                print(f"exception di {link}: {e}")
                continue

            if result:
                buffer.append(result)
                scans += 1
                print(f"scans: {scans}/{len(links)} : {link}")
                if len(buffer) >= BATCH:
                    insert_products(buffer)
                    buffer = []
            else:
                errors += 1
                failed.append(link)
    except KeyboardInterrupt:
        interrupted = True
        print("Dihentikan, menyimpan data yang sudah terkumpul...")
        executor.shutdown(wait=False, cancel_futures=True)
    finally:
        executor.shutdown(wait=True)
        if buffer:
            insert_products(buffer)
            buffer = []

    if failed and not interrupted:
        print(f"Retry {len(failed)} link yang gagal...")
        retry_buffer = []
        for link in failed:
            time.sleep(3)
            try:
                result = scrape_product(link)
            except Exception as e:
                print(f"exception di {link}: {e}")
                result = None
            if result:
                retry_buffer.append(result)
                scans += 1
                errors -= 1
                print(f"retry ok: {link}")
        insert_products(retry_buffer)

    print("Scraping complete!")
    print(f"Time taken: {time.time() - start_time:.2f} seconds")
    print("link ditemukan:", len(links))
    print("berhasil:", scans)
    print("gagal:", errors)