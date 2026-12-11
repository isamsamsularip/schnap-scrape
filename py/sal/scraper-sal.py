"""Scrape koleksi SAL di bestbuylighting.com.au (Shopify) -> CSV (+ opsional insert MySQL).

Jalankan:  pip install requests beautifulsoup4
           python scrape_bestbuy_sal.py
Output  :  bestbuy_sal.csv  (1 baris per varian/SKU)
Kolom   :  title, sku, images, source, brand, collection
"""
import csv
import re
import sys
import time

import requests
from bs4 import BeautifulSoup

BASE = "https://www.bestbuylighting.com.au"
COLLECTIONS = ["pixie-plus"]
BRAND = "SAL"
OUT = "bestbuy_sal.csv"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/120.0 Safari/537.36"
}
COLUMNS = ["title", "sku", "images", "source", "brand", "collection"]


def get_json(url, **params):
    r = requests.get(url, headers=HEADERS, params=params, timeout=30)
    r.raise_for_status()
    return r.json()


def fetch_products_json(collection):
    """Jalur utama: /collections/<handle>/products.json (paginasi 250)."""
    products, page = [], 1
    while True:
        data = get_json(f"{BASE}/collections/{collection}/products.json",
                        limit=250, page=page)
        batch = data.get("products", [])
        if not batch:
            break
        products.extend(batch)
        page += 1
        time.sleep(0.5)
    return products


def fetch_products_html(collection):
    """Cadangan: ambil handle dari halaman koleksi (?page=N), lalu <handle>.js."""
    handles, page = [], 1
    while True:
        r = requests.get(f"{BASE}/collections/{collection}", headers=HEADERS,
                         params={"page": page}, timeout=30)
        r.raise_for_status()
        soup = BeautifulSoup(r.text, "html.parser")
        found = []
        for a in soup.select('a[href*="/products/"]'):
            m = re.search(r"/products/([^/?#]+)", a["href"])
            if m and m.group(1) not in handles and m.group(1) not in found:
                found.append(m.group(1))
        if not found:
            break
        handles.extend(found)
        page += 1
        time.sleep(0.5)
    products = []
    for h in handles:
        try:
            products.append(get_json(f"{BASE}/products/{h}.js"))
        except Exception as e:  # noqa: BLE001
            print(f"gagal {h}: {e}", file=sys.stderr)
        time.sleep(0.5)
    return products


def rows_from_product(p, collection):
    handle = p.get("handle") or p.get("url", "").split("/products/")[-1].split("?")[0]
    product_url = f"{BASE}/products/{handle}"
    # products.json -> images = [{"src":..}] ; <handle>.js -> images = [url,...]
    imgs = p.get("images") or []
    img = (imgs[0].get("src") if imgs and isinstance(imgs[0], dict) else imgs[0] if imgs else "")
    if img.startswith("//"):
        img = "https:" + img
    img = img.split("?")[0]  # buang ?v=... supaya URL bersih
    for v in p.get("variants", []):
        sku = (v.get("sku") or "").strip()
        # gambar khusus varian kalau ada (products.json: variant.featured_image)
        vimg = (v.get("featured_image") or {}).get("src") if isinstance(v.get("featured_image"), dict) else ""
        yield {
            "title": p.get("title", "").strip(),
            "sku": sku,
            "images": (vimg or img).split("?")[0],
            "source": f"{product_url}#{sku}" if sku else product_url,  # format sama seperti script sal.net.au
            "brand": BRAND,
            "collection": collection,
        }


def write_csv(rows):
    with open(OUT, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f, quoting=csv.QUOTE_MINIMAL, lineterminator="\r\n")
        w.writerow(COLUMNS)
        for r in rows:
            # title selalu dikutip; csv module hanya mengutip bila perlu, jadi tulis manual
            f.write(",".join(
                '"' + str(r[c]).replace('"', '""') + '"' if c == "title" else
                ('"' + str(r[c]).replace('"', '""') + '"' if any(x in str(r[c]) for x in ',"\n') else str(r[c]))
                for c in COLUMNS) + "\r\n")


def main():
    rows, seen = [], set()
    for col in COLLECTIONS:
        try:
            products = fetch_products_json(col)
            print(f"[{col}] products.json: {len(products)} produk")
        except Exception as e:  # noqa: BLE001
            print(f"[{col}] products.json gagal ({e}); pakai cadangan HTML", file=sys.stderr)
            products = []
        if not products:
            products = fetch_products_html(col)
            print(f"[{col}] HTML fallback: {len(products)} produk")
        for p in products:
            for r in rows_from_product(p, col):
                if r["source"] in seen:  # produk yang ada di dua koleksi
                    continue
                seen.add(r["source"])
                rows.append(r)
    write_csv(rows)
    skus = [r["sku"] for r in rows if r["sku"]]
    print(f"Selesai: {len(rows)} baris -> {OUT}; SKU ganda: {len(skus) - len(set(skus))}; "
          f"tanpa SKU: {sum(1 for r in rows if not r['sku'])}")


if __name__ == "__main__":
    main()