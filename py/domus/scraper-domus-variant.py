from dotenv import load_dotenv
import requests
import mysql.connector
from bs4 import BeautifulSoup
from concurrent.futures import ThreadPoolExecutor, as_completed
import os
import re
import json
import time
import random

load_dotenv()

# ======================================
# CONFIG
# ======================================
SOURCE_TABLE = "domuslighting_com_au4"            # sumber URL (kolom `source`)
TARGET_TABLE = "domuslighting_com_au4_variants"   # tabel baru hasil scrape
MAX_WORKERS = 3
INSERT_EVERY = 20          # insert ke DB tiap N produk selesai

# __cf_bm cepat expired -> kalau 403/429, ambil cookie baru dari browser
# lalu taruh di .env: DOMUS_COOKIE="..."
COOKIE = os.getenv("DOMUS_COOKIE") or (
    "_gcl_au=1.1.2002032929.1792041284; "
    "_ga=GA1.1.338884996.1792041284; "
    "__hstc=207366924.8845b3357c3c70640f6e7f60ef66b65d.1792041285009.1792041285009.1792041285009.1; "
    "hubspotutk=8845b3357c3c70640f6e7f60ef66b65d; "
    "__hssrc=1; "
    "__cf_bm=uhVrtA6_GtdzhRN1Y_ul1RM.rZsB3fLc0rytJtQty9M-1792043661.5420022-1.0.1.1-"
    "sVFrePsIApq9nljCQJAdtyMMwLAv3iCHUhnd8QTWFWv0AEdICsRDzrLM2YCoyPH5xaquzXQ9vJFusIf5B0Pztw5ydgtaIFrAVtzxt9YY28ezmXHPy_en9JLFSrc.MgsO; "
    "_ga_QJVYRP7CWT=GS2.1.s1792041284$o1$g1$t1792043822$j59$l0$h560615619; "
    "__hssc=207366924.16.1792041285009"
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
    "sec-fetch-site": "none",
    "sec-fetch-user": "?1",
    "upgrade-insecure-requests": "1",
    "user-agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/155.0.0.0 Safari/537.36",
    "cookie": COOKIE,
}

SKIP_COLS = {"image", "downloads", "rrp", "wholesale price", "variant id", "item no."}


# ======================================
# DB
# ======================================
def get_db():
    return mysql.connector.connect(
        host=os.getenv("DB_HOST"),
        user=os.getenv("DB_USER"),
        password=os.getenv("DB_PASSWORD"),
        database=os.getenv("DB_DATABASE"),
        connection_timeout=6000,
    )


def ensure_table():
    db = get_db()
    cur = db.cursor()
    cur.execute(f"""
        CREATE TABLE IF NOT EXISTS {TARGET_TABLE} (
            id INT AUTO_INCREMENT PRIMARY KEY,
            source VARCHAR(500) NOT NULL,
            variant_id VARCHAR(50) NOT NULL,
            item_no VARCHAR(255) DEFAULT NULL,
            image TEXT,
            product_images TEXT,
            specs_json LONGTEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
            UNIQUE KEY uq_variant_id (variant_id),
            KEY idx_source (source)
        ) CHARACTER SET utf8mb4
    """)
    db.commit()
    cur.close()
    db.close()


def get_sources():
    db = get_db()
    cur = db.cursor()
    cur.execute(f"SELECT source FROM {SOURCE_TABLE}")
    rows = [r[0].strip() for r in cur.fetchall() if r[0]]
    cur.execute(f"SELECT DISTINCT source FROM {TARGET_TABLE}")
    done = {r[0] for r in cur.fetchall()}
    cur.close()
    db.close()
    rows = list(dict.fromkeys(rows))  # unik, urutan tetap
    todo = [u for u in rows if u not in done]
    return rows, todo


def insert_variants(variants):
    if not variants:
        return
    db = get_db()
    cur = db.cursor()
    cur.executemany(
        f"""
        INSERT INTO {TARGET_TABLE}
        (source, variant_id, item_no, image, product_images, specs_json)
        VALUES (%s, %s, %s, %s, %s, %s)
        ON DUPLICATE KEY UPDATE
            source = VALUES(source),
            item_no = VALUES(item_no),
            image = VALUES(image),
            product_images = VALUES(product_images),
            specs_json = VALUES(specs_json)
        """,
        [
            (v["source"], v["variant_id"], v["item_no"], v["image"],
             v["product_images"], v["specs_json"])
            for v in variants
        ],
    )
    db.commit()
    cur.close()
    db.close()
    print(f"💾 Saved {len(variants)} variants ke {TARGET_TABLE}")


# ======================================
# FETCH
# ======================================
def fetch(url, retries=3):
    for attempt in range(retries):
        try:
            r = requests.get(url, headers=HEADERS, timeout=30)
            if r.status_code == 200:
                return r.text
            print(f"⚠️ {r.status_code} {url} (try {attempt + 1}/{retries})")
        except Exception as e:
            print(f"⚠️ {url} error (try {attempt + 1}/{retries}): {e}")
        time.sleep(random.uniform(2, 4))
    return None


def thumb_to_full(url):
    return re.sub(r"-\d+x\d+(?=\.\w+$)", "", url) if url else ""


# ======================================
# PARSE
# ======================================
def parse_product(url, html):
    soup = BeautifulSoup(html, "html.parser")

    # gambar dari swatch: data-slide-index -> data-swatch-image
    swatch_by_index, swatch_images = {}, []
    for sw in soup.select("[data-swatch][data-swatch-image]"):
        img = sw.get("data-swatch-image", "").strip()
        idx = sw.get("data-slide-index")
        if img:
            if idx is not None and idx not in swatch_by_index:
                swatch_by_index[idx] = img
            if img not in swatch_images:
                swatch_images.append(img)
    product_images = ", ".join(swatch_images)

    # tabel varian desktop (div.overflow-x-auto.nav:block)
    wrapper = soup.select_one("div.overflow-x-auto.nav\\:block") or soup
    table = wrapper.select_one("table#variants-table")
    variants = []
    if table:
        headers = [th.get_text(strip=True) for th in table.select("thead th")]
        for tr in table.select("tbody tr.dms-variant-row"):
            vid = tr.get("data-variant-id", "").strip()
            cells = tr.find_all("td", recursive=False)
            row = {h: td.get_text(" ", strip=True) for h, td in zip(headers, cells)}

            # gambar variant: gallery-index tombol == slide-index swatch
            btn = tr.select_one("[data-variant-gallery-index]")
            gidx = btn.get("data-variant-gallery-index") if btn else None
            image = swatch_by_index.get(gidx, "")
            if not image:  # fallback: thumbnail baris tanpa -150x150
                im = tr.select_one("img")
                image = thumb_to_full(im.get("src", "")) if im else ""

            specs = {h: v for h, v in row.items() if h.lower() not in SKIP_COLS and v}
            variants.append({
                "source": url,
                "variant_id": vid or row.get("Variant ID", ""),
                "item_no": row.get("Item No.", ""),
                "image": image,
                "product_images": product_images,
                "specs_json": json.dumps(specs, ensure_ascii=False),
            })

    return variants


def process(url):
    html = fetch(url)
    if not html:
        return url, None
    return url, parse_product(url, html)


# ======================================
# MAIN
# ======================================
if __name__ == "__main__":
    start = time.time()
    ensure_table()
    all_sources, sources = get_sources()
    print(f"Total source: {len(all_sources)} | sudah ada di {TARGET_TABLE}: "
          f"{len(all_sources) - len(sources)} | akan diproses: {len(sources)}")

    buffer, failed, empty = [], [], []
    saved = 0
    pending_products = 0

    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as ex:
        futures = []
        for u in sources:
            futures.append(ex.submit(process, u))
            time.sleep(random.uniform(0.3, 0.8))  # stagger

        for i, f in enumerate(as_completed(futures), 1):
            url, variants = f.result()
            if variants is None:
                failed.append(url)
                print(f"[{i}/{len(sources)}] ❌ {url}")
                continue
            if not variants:
                empty.append(url)
                print(f"[{i}/{len(sources)}] ⚠️ tidak ada varian: {url}")
                continue

            print(f"[{i}/{len(sources)}] ✅ {url} -> {len(variants)} variant")
            buffer.extend(variants)
            pending_products += 1

            if pending_products >= INSERT_EVERY:
                insert_variants(buffer)
                saved += len(buffer)
                buffer, pending_products = [], 0

    if buffer:
        insert_variants(buffer)
        saved += len(buffer)

    if failed or empty:
        with open("domus_failed.txt", "w") as fh:
            fh.write("# GAGAL FETCH\n" + "\n".join(failed))
            fh.write("\n\n# TANPA VARIAN\n" + "\n".join(empty))

    print("\n==============================")
    print(f"🎉 DONE | variant tersimpan: {saved} | gagal: {len(failed)} | tanpa varian: {len(empty)}")
    print(f"Time: {time.time() - start:.1f}s")
    print("Jalankan ulang untuk mengulang yang gagal (yang sudah tersimpan otomatis di-skip).")
    print("==============================")