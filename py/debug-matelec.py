import json
import re
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup

base = "https://www.matelecaustralia.com.au"
headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36"}

CATEGORY = "/products/installation-and-cable-management"
SUBCATEGORY = "/products/cable-management"
PRODUCT = "/products/1-way-deep-junction-boxes"


def get(path, save_as):
    u = urljoin(base, path)
    r = requests.get(u, headers=headers, timeout=30)
    print(f"GET {u} -> {r.status_code}, {len(r.text)} karakter")
    with open(save_as, "w", encoding="utf-8") as f:
        f.write(r.text)
    return BeautifulSoup(r.text, "html.parser")


def chain(el, n=6):
    out = []
    for p in list(el.parents)[:n]:
        out.append(f"{p.name}.{'.'.join(p.get('class') or [])[:70]}")
    return " <- ".join(out)


print("=" * 70)
print("A. KARTU PRODUK DI HALAMAN KATEGORI")
print("=" * 70)
cat = get(CATEGORY, "matelec_category.html")
a = cat.select_one(f'a[href="{PRODUCT}"]')
print("Link produk ketemu? ->", a is not None)
if a is not None:
    print("Rantai induk:", chain(a))
    print("--- HTML kartu (dipotong 1800 karakter) ---")
    print(a.prettify()[:1800])

print("\nJumlah link /products/... di halaman:", len(cat.select('a[href^="/products/"]')))

print("\n" + "=" * 70)
print("B. HALAMAN SUB-KATEGORI:", SUBCATEGORY)
print("=" * 70)
sub = get(SUBCATEGORY, "matelec_subcategory.html")
print("h1:", [h.text.strip() for h in sub.select("h1")][:3])
subs = sub.select('a[href^="/products/"]')
print("Jumlah link /products/... :", len(subs))
for x in subs[30:40]:
    print("  ", repr(x.text.strip()[:60]), x.get("href"))

print("\n" + "=" * 70)
print("C. HALAMAN PRODUK:", PRODUCT)
print("=" * 70)
prod = get(PRODUCT, "matelec_product.html")
print("h1:", [h.text.strip() for h in prod.select("h1")][:3])
print("h2:", [h.text.strip()[:60] for h in prod.select("h2")][:8])
print("h3:", [h.text.strip()[:60] for h in prod.select("h3")][:8])

print("\nJSON-LD:")
for s in prod.select('script[type="application/ld+json"]'):
    print("  ", (s.string or "")[:800])

print("\nMeta og:")
for m in prod.select('meta[property^="og:"], meta[name="description"]'):
    print("  ", m.get("property") or m.get("name"), "=", (m.get("content") or "")[:120])

print("\nTabel:", len(prod.select("table")))
for i, t in enumerate(prod.select("table")[:3]):
    print(f"  Tabel {i}: class={t.get('class')} baris={len(t.select('tr'))}  induk: {chain(t, 4)}")
    for tr in t.select("tr")[:4]:
        print("     ", [c.text.strip()[:25] for c in tr.select("th,td")])

print("\nGambar:")
for im in prod.select("img[src]")[:8]:
    print("  ", im.get("src")[:110], "|", chain(im, 3))

print("\nLink file (pdf / sanity):")
for l in prod.select("a[href]"):
    h = l.get("href", "")
    if ".pdf" in h.lower() or "cdn.sanity.io" in h:
        print("  ", repr(l.text.strip()[:40]), h[:110], "|", chain(l, 3))

print("\nTeks yang mengandung SKU / Code / Part:")
seen = 0
for el in prod.find_all(string=re.compile(r"\b(SKU|Part|Code|Item)\b", re.I)):
    print("  ", repr(el.strip()[:60]), "|", chain(el.parent, 4))
    seen += 1
    if seen >= 6:
        break

print("\nData Next.js (app router)?", "self.__next_f" in prod.decode())

print("\nSelesai. Kirim semua hasil di atas ke Claude.")