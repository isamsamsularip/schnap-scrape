from dotenv import load_dotenv
import requests
import json
import mysql.connector
from bs4 import BeautifulSoup
from concurrent.futures import ThreadPoolExecutor, as_completed
from urllib.parse import urljoin
import os
import time
import re

load_dotenv()

start_time = time.time()
scans = 0
errors = 0

url = "https://www.3a-lighting.com.au"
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
            f"INSERT INTO 3a_lighting_com_au ({', '.join(COLUMNS)}) "
            f"VALUES {', '.join([placeholders] * len(chunk))} "
            f"ON DUPLICATE KEY UPDATE {update_clause}"
        )
        flat = [row[c] for row in chunk for c in COLUMNS]
        cursor.execute(query, flat)
        db.commit()
        print(f"Insert {i + len(chunk)}/{len(rows)}")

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
                time.sleep(2 * (attempt + 1))
                continue
            return r
        except requests.RequestException as e:
            print(f"request error ({e}), retry {attempt + 1}: {u}")
            time.sleep(2 * (attempt + 1))
    return None


# ---------------------------------------------------------------- kumpulkan link produk
def links_from_sitemap():
    """Cara paling stabil: ambil semua URL produk dari sitemap Wix."""
    links = []
    r = fetch(url + "/sitemap.xml")
    if not r or r.status_code != 200:
        print("sitemap.xml tidak bisa dibuka")
        return links

    index = [l.text.strip() for l in BeautifulSoup(r.text, "html.parser").find_all("loc")]
    product_maps = [l for l in index if "product" in l.lower() and l.endswith(".xml")]
    print("sitemap produk:", product_maps)

    for sm in product_maps:
        rs = fetch(sm)
        if not rs or rs.status_code != 200:
            continue
        for loc in BeautifulSoup(rs.text, "html.parser").find_all("loc"):
            link = loc.text.strip()
            if "/product-page/" in link:
                links.append(link)

    return list(dict.fromkeys(links))  # unik, urutan tetap


def links_from_search():
    """Fallback: paginasi halaman search. Berhenti kalau tidak ada link BARU."""
    seen = []
    seen_set = set()
    for i in range(1, 200):
        page_url = f"{url}/search-results?type=products&page={i}"
        r = fetch(page_url)
        if not r:
            print("gagal ambil", page_url)
            break
        soup = BeautifulSoup(r.text, "html.parser")
        page_links = {
            urljoin(url, a["href"])
            for a in soup.select('li[data-hook="grid-layout-item"] a[href]')
        }
        new = page_links - seen_set
        print(f"page {i}: status={r.status_code} links={len(page_links)} new={len(new)}")
        if not new:
            break
        for l in page_links:
            if l not in seen_set:
                seen_set.add(l)
                seen.append(l)
        time.sleep(2)
    return seen


# ---------------------------------------------------------------- scrape 1 produk
def scrape_product(product_url):
    r = fetch(product_url)
    if not r or r.status_code != 200:
        print(f"gagal ({r.status_code if r else 'no response'}): {product_url}")
        return None

    soup = BeautifulSoup(r.text, 'html.parser')

    title_el = soup.select_one('[data-hook="product-title"]')
    if not title_el:
        print("error title not found:", product_url)
        return None
    title = title_el.text.strip()

    desc_el = soup.select_one('[data-hook="description"]')
    desc = desc_el.text.strip() if desc_el else ""
    desc = re.sub(r'\n{2,}', '\n', desc)
    desc = re.sub(r'\n', ', ', desc)

    main_category = "-"

    sku_match = re.search(r"\((.*?)\)", title)
    sku = sku_match.group(1) if sku_match else title

    img = []
    for slide in soup.select('.media-wrapper-hook'):
        href = slide.get("href")
        if href:
            img.append(href.split("/v1", 1)[0])

    pdf = []
    for a in soup.select('p > a'):
        href = a.get("href") or ""
        if "pdf" in href:
            en = a.text.strip()
            pdf.append(href + "#{[en]:" + en + "}")

    description = {
        "description": desc,
        "main-category": main_category,
        "sku": sku
    }

    return {
        "title": title,
        "source": product_url,
        "description": json.dumps(description, indent=4, ensure_ascii=False),
        "images": ', '.join(img),
        "sku": sku,
        "brand": '3A Lighting',
        "brand_id": 11115,
        "attachments": ', '.join(pdf),
        "main_category": main_category
    }


# ---------------------------------------------------------------- main
if __name__ == "__main__":
    links = links_from_sitemap()
    if links:
        print(f"Dapat {len(links)} produk dari sitemap")
    else:
        print("Sitemap kosong, pakai paginasi search...")
        links = links_from_search()
        print(f"Dapat {len(links)} produk dari search")

    products = []

    with ThreadPoolExecutor(max_workers=4) as executor:
        futures = {executor.submit(scrape_product, l): l for l in links}
        for future in as_completed(futures):
            link = futures[future]
            try:
                result = future.result()
            except Exception as e:
                errors += 1
                print(f"exception di {link}: {e}")
                continue

            if result:
                products.append(result)
                scans += 1
                print(f"scans: {scans}/{len(links)} : {link}")
            else:
                errors += 1

    insert_products(products)

    print("Scraping complete!")
    print(f"Time taken: {time.time() - start_time:.2f} seconds")
    print("link ditemukan:", len(links))
    print("berhasil:", scans)
    print("gagal:", errors)