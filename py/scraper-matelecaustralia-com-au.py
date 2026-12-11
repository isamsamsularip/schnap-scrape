from dotenv import load_dotenv
import requests
import json
import mysql.connector
from bs4 import BeautifulSoup
from concurrent.futures import ThreadPoolExecutor, as_completed
from urllib.parse import urljoin, urlparse, parse_qs
import os
import sys
import time
import random
from threading import Lock

load_dotenv()
data_lock = Lock()
start_time = time.time()
scans = 0
skips = 0
na = 0
url = "https://www.matelecaustralia.com.au"
headers = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
    "Accept-Language": "en-AU,en;q=0.9",
    "Referer": url + "/",
}
products = []
failed = {}  # product_url -> meta, untuk dicoba ulang di akhir

# Pengaturan kecepatan. Naikkan MIN_INTERVAL kalau HTTP 403 masih sering muncul.
WORKERS = 2
MIN_INTERVAL = 0.8       # jeda minimum (detik) antar request, berlaku untuk semua thread
BACKUP_EVERY = 100       # simpan backup JSON setiap sekian produk

session = requests.Session()
session.headers.update(headers)
throttle_lock = Lock()
next_allowed = 0.0       # waktu paling cepat request berikutnya boleh jalan

# Kategori utama yang terlihat di situs (dipakai juga sebagai cadangan kalau homepage berubah lagi)
KNOWN_MAIN_SLUGS = [
    "installation-and-cable-management",
    "fasteners-fixings-and-hardware",
    "electrical-protection-and-safety",
    "control-automation-and-energy",
    "level-measurement-and-sensing",
    "lighting-and-lighting-control",
    "power-distribution-and-connection",
    "adhesives-sealants-and-tapes",
    "cable-entry-and-termination",
]


# ---------------------------------------------------------------- database & file helpers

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
        INSERT INTO matelec_australia_com_au (title, source, description, images, sku, brand, brand_id, attachments)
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


def backup_to_json(items, path="matelec_backup.json"):
    try:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(items, f, ensure_ascii=False, indent=2)
        print(f"Backup disimpan ke {path} ({len(items)} produk)")
    except Exception as e:
        print(f"Gagal menyimpan backup: {e}")


# ---------------------------------------------------------------- http & parsing helpers

def wait_turn(extra_cooldown=0.0):
    """Atur jeda global antar request. extra_cooldown dipakai saat server mulai menolak (403/429)."""
    global next_allowed
    with throttle_lock:
        now = time.time()
        if extra_cooldown:
            next_allowed = max(next_allowed, now + extra_cooldown)
        slot = max(now, next_allowed)
        next_allowed = slot + MIN_INTERVAL + random.uniform(0, 0.4)
    delay = slot - now
    if delay > 0:
        time.sleep(delay)


def fetch(page_url, retries=4):
    """Ambil halaman dengan retry dan jeda global. Return BeautifulSoup atau None."""
    for attempt in range(retries):
        wait_turn()
        try:
            r = session.get(page_url, timeout=30)
            if r.status_code == 200:
                return BeautifulSoup(r.text, 'html.parser')
            print(f"HTTP {r.status_code} (percobaan {attempt + 1}): {page_url}")
            if r.status_code == 404:
                return None
            if r.status_code in (403, 429, 503):
                # Server menolak karena terlalu cepat: semua thread ikut berhenti sebentar
                pause = 20 * (attempt + 1) + random.uniform(0, 10)
                print(f"   server menolak, semua thread jeda {pause:.0f} detik...")
                wait_turn(extra_cooldown=pause)
                continue
        except requests.RequestException as e:
            print(f"Request error (percobaan {attempt + 1}): {page_url} -> {e}")
        time.sleep(2 * (attempt + 1))
    return None


def normalize(href):
    """Ubah href jadi URL absolut tanpa query/fragment."""
    absolute = urljoin(url, href)
    p = urlparse(absolute)
    return f"{p.scheme}://{p.netloc}{p.path}"


def clean_img(src):
    """Ambil URL gambar asli (Sanity) tanpa parameter resize."""
    if not src or src.startswith("data:"):
        return None
    if "/_next/image" in src:
        q = parse_qs(urlparse(src).query).get("url")
        if q:
            src = q[0]
    src = urljoin(url, src)
    return src.split("?")[0]


def text_clean(el):
    return el.get_text(" ", strip=True) if el else ""


def is_product_page(soup):
    if soup.select_one('.rich-html--sku'):
        return True
    for h2 in soup.find_all('h2'):
        if h2.get_text(strip=True).lower() == 'sku details':
            return True
    return False


def is_card(a):
    classes = a.get('class') or []
    return 'flex-col' in classes and a.find('img') is not None and len(a.find_all('p')) >= 2


def card_info(a):
    ps = a.find_all('p')
    img = a.find('img')
    return {
        "sku_hint": ps[0].get_text(" ", strip=True),
        "title": ps[1].get_text(" ", strip=True),
        "desc": ps[2].get_text(" ", strip=True) if len(ps) > 2 else "",
        "image": clean_img(img.get('src')) if img else None,
    }


def find_cards(soup):
    return [a for a in soup.select('a[href^="/products/"]') if is_card(a)]


def sub_links_before_cards(soup, exclude_paths, self_path):
    """Link sub-kategori = link /products/... yang muncul sebelum kartu produk pertama."""
    subs = []
    found_card = False
    for a in soup.select('a[href^="/products/"]'):
        if is_card(a):
            found_card = True
            break
        path = normalize(a.get('href'))
        if path in exclude_paths or path == self_path or path in subs:
            continue
        subs.append(path)
    return subs if found_card else []


def section_row(soup, name):
    """Cari baris grid yang memuat <h2> dengan judul tertentu."""
    for h2 in soup.find_all('h2'):
        if h2.get_text(strip=True).lower() == name.lower():
            for p in h2.parents:
                if 'grid-cols-12' in ' '.join(p.get('class') or []):
                    return p
            return h2.parent
    return None


def section_text(row):
    if row is None:
        return ""
    parts = []
    for block in row.select('.rich-html'):
        items = block.find_all('li')
        if items:
            parts.append('. '.join(li.get_text(' ', strip=True) for li in items))
        else:
            parts.append(block.get_text(' ', strip=True))
    parts = [p for p in parts if p]
    return '. '.join(parts)


def extract_images(soup):
    h1 = soup.select_one('h1')
    imgs = []
    if h1 is None:
        return imgs
    for el in h1.find_all_next(['img', 'h2']):
        if el.name == 'h2' and el.get_text(strip=True).lower() == 'related products':
            break
        if el.name == 'img':
            u = clean_img(el.get('src'))
            if u and not u.lower().endswith('.svg') and u not in imgs:
                imgs.append(u)
    return imgs


def extract_files(soup):
    root = soup.select_one('main') or soup
    files = []
    seen = set()

    def add(href, name):
        if not href:
            return
        href = urljoin(url, href)
        low = href.lower()
        if not (".pdf" in low or "cdn.sanity.io/files" in low):
            return
        if href in seen or name in ("BEP Process", "IMS Policy"):
            return
        seen.add(href)
        files.append(href + "#{[en]:" + name.replace("}", "").strip() + "}")

    for a in root.select('a[href]'):
        if 'download spec sheet' in a.get_text(' ', strip=True).lower():
            add(a.get('href'), "Specification Sheet")

    row = section_row(soup, 'Product Resources')
    if row is not None:
        for a in row.select('a[href]'):
            parts = list(a.stripped_strings)
            name = ' '.join(parts[:2]) if parts else "Document"
            add(a.get('href'), name)

    return ', '.join(files)


# ---------------------------------------------------------------- crawling (tahap 1: kumpulkan URL produk)

product_index = {}


def register(product_url, main_cat, sub_cat, info):
    global skips
    with data_lock:
        entry = product_index.get(product_url)
        if entry is None:
            product_index[product_url] = {"main": main_cat, "sub": sub_cat, "card": info or {}}
            return
        skips += 1
        if sub_cat and not entry["sub"]:
            entry["sub"] = sub_cat
        if info and not entry["card"]:
            entry["card"] = info


def crawl_listing(page_url, main_cat, sub_cat, exclude_paths, is_main):
    """Return (nama_halaman, daftar_sub_kategori)."""
    global na

    soup = fetch(page_url)
    if soup is None:
        with data_lock:
            na += 1
        print(f"NA (halaman gagal diambil): {page_url}")
        return None, []

    if is_product_page(soup):
        register(page_url, main_cat, sub_cat, {})
        return None, []

    h1 = soup.select_one('h1')
    name = h1.get_text(" ", strip=True) if h1 else page_url.rsplit('/', 1)[-1]

    cards = find_cards(soup)
    cat_for_products = name if is_main else main_cat
    sub_for_products = "" if is_main else name

    for a in cards:
        register(normalize(a.get('href')), cat_for_products, sub_for_products, card_info(a))

    label = "KATEGORI" if is_main else "  sub"
    print(f"[{label}] {name}: {len(cards)} produk ({page_url})")

    if not cards:
        print(f"   PERINGATAN: tidak ada kartu produk di {page_url}")
        return name, []

    subs = sub_links_before_cards(soup, exclude_paths, page_url) if is_main else []
    return name, subs


def discover_products():
    home = fetch(url)
    if home is None:
        print(f"Failed to retrieve the webpage: {url}")
        return

    seeds = []
    for a in home.select('a[href^="/products/"]'):
        p = normalize(a.get('href'))
        if p not in seeds:
            seeds.append(p)
    for slug in KNOWN_MAIN_SLUGS:
        p = f"{url}/products/{slug}"
        if p not in seeds:
            seeds.append(p)

    exclude_paths = set(seeds)
    print(f"Kategori utama terdeteksi: {len(seeds)}")

    for main_url in seeds:
        main_name, subs = crawl_listing(main_url, "", "", exclude_paths, True)
        if main_name is None:
            continue
        for sub_url in subs:
            crawl_listing(sub_url, main_name, "", exclude_paths, False)
            time.sleep(0.3)
        time.sleep(0.3)

    print(f"\nTotal produk unik ditemukan: {len(product_index)}\n")


# ---------------------------------------------------------------- scraping (tahap 2: detail produk)

def scrape_product(product_url, meta):
    global scans, na

    soup = fetch(product_url)
    if soup is None:
        with data_lock:
            failed[product_url] = meta  # dicoba ulang di akhir
        print(f"GAGAL (akan dicoba ulang nanti): {product_url}")
        return

    with data_lock:
        failed.pop(product_url, None)

    card = meta.get("card") or {}
    main_category = meta.get("main", "")
    sub_category = meta.get("sub", "")

    h1 = soup.select_one('h1')
    title = h1.get_text(" ", strip=True) if h1 else card.get("title", "")

    meta_desc_el = soup.select_one('meta[name="description"]')
    meta_desc = (meta_desc_el.get('content') or "").strip() if meta_desc_el else ""

    desc = section_text(section_row(soup, 'Overview')) or meta_desc or card.get("desc", "")
    features = section_text(section_row(soup, 'Product Details'))

    img = extract_images(soup)
    if not img and card.get("image"):
        img = [card["image"]]

    pdf = extract_files(soup)

    table = soup.select_one('.rich-html--sku table') or soup.select_one('table')

    variants = []
    if table is not None:
        rows = table.find_all('tr')
        if rows:
            labels = [c.get_text(' ', strip=True) for c in rows[0].find_all(['th', 'td'])]
            for row in rows[1:]:
                cells = [c.get_text(' ', strip=True) for c in row.find_all(['td', 'th'])]
                if not cells:
                    continue
                variants.append(dict(zip(labels, cells)))

    if not variants:
        hint = card.get("sku_hint", "")
        if hint:
            print(f"Tabel SKU tidak ada, memakai SKU dari kartu: {hint} ({product_url})")
            variants.append({"SKU": hint, "Description": title})
        else:
            with data_lock:
                na += 1
            print(f"NA (tidak ada tabel SKU): {product_url}")
            return

    for variant in variants:
        if "Code" in variant and not variant.get("SKU"):
            variant["SKU"] = variant["Code"]

        if not variant.get("Description"):
            variant["Description"] = title

        sku = variant.get("SKU")
        if not sku:
            with data_lock:
                na += 1
            print("error", variant, product_url)
            continue

        description = {
            "description": desc,
            "features": features,
            "main-category": main_category,
            "sub-category": sub_category,
            "sku": variant
        }

        item = {
            "title": variant["Description"],
            "source": product_url + "#" + sku,
            "description": json.dumps(description, indent=4, ensure_ascii=False),
            "images": ', '.join(img),
            "sku": sku,
            "brand": 'Matelec',
            "brand_id": 5463,
            "pdf": pdf
        }

        with data_lock:
            products.append(item)
            scans += 1
            current = scans

        print(f"scans: {current} : {product_url}", sku)

        if current % BACKUP_EVERY == 0:
            with data_lock:
                snapshot = list(products)
            backup_to_json(snapshot)


def run_pass(targets, workers):
    with ThreadPoolExecutor(max_workers=workers) as executor:
        futures = [executor.submit(scrape_product, p, meta) for p, meta in targets.items()]
        for future in as_completed(futures):
            try:
                future.result()
            except Exception as e:
                print(f"Error produk: {e}")


def load_previous_backup(path="matelec_backup.json"):
    """Lanjutkan dari backup sebelumnya: produk yang sudah ada tidak diambil ulang."""
    global products
    if "--fresh" in sys.argv or not os.path.exists(path):
        return set()
    try:
        with open(path, "r", encoding="utf-8") as f:
            previous = json.load(f)
    except Exception as e:
        print(f"Backup lama tidak bisa dibaca ({e}), mulai dari awal.")
        return set()

    products = previous
    done = {item["source"].split("#")[0] for item in previous if item.get("source")}
    print(f"Melanjutkan dari {path}: {len(previous)} baris, {len(done)} halaman produk sudah selesai.")
    print("(jalankan dengan --fresh untuk mulai dari nol)\n")
    return done


def scrape_all_products(done_urls=None):
    global scans, na
    done_urls = done_urls or set()
    scans = len(products)

    targets = {p: m for p, m in product_index.items() if p not in done_urls}
    print(f"Produk yang akan diambil: {len(targets)} (dilewati karena sudah ada: {len(product_index) - len(targets)})\n")

    run_pass(targets, WORKERS)

    # Coba ulang yang gagal (biasanya karena 403), lebih pelan dan satu per satu
    for round_no in range(1, 4):
        with data_lock:
            retry = dict(failed)
        if not retry:
            break
        print(f"\nPercobaan ulang ronde {round_no}: {len(retry)} produk gagal. Tunggu 60 detik dulu...")
        time.sleep(60)
        run_pass(retry, 1)

    with data_lock:
        still_failed = list(failed)
    if still_failed:
        na += len(still_failed)
        print(f"\nMasih gagal setelah semua percobaan: {len(still_failed)} produk")
        try:
            with open("matelec_failed.json", "w", encoding="utf-8") as f:
                json.dump(still_failed, f, indent=2)
            print("Daftar URL yang gagal disimpan ke matelec_failed.json")
        except Exception as e:
            print(f"Gagal menyimpan daftar URL gagal: {e}")


# ---------------------------------------------------------------- main

if __name__ == "__main__":
    try:
        done = load_previous_backup()
        discover_products()
        scrape_all_products(done)
    except KeyboardInterrupt:
        print("Dihentikan manual, menyimpan data yang sudah terkumpul...")
    finally:
        # Simpan backup lokal dulu supaya data tidak hilang kalau database bermasalah
        backup_to_json(products)
        try:
            insert_in_batches(products)
        except Exception as e:
            print(f"Gagal insert ke database: {e}")
            print("Data tetap aman di matelec_backup.json")

        execution_time = time.time() - start_time

        print("Scraping complete!")
        print(f"Time taken: {execution_time:.2f} seconds")
        print("scans: ", scans)
        print("skips: ", skips)
        print("na: ", na)