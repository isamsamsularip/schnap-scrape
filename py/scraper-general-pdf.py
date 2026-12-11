import requests
from bs4 import BeautifulSoup
import pandas as pd
import time

base_url = "https://ektor.com.au"

product_list_url = base_url + "/products/"
headers = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 " +
                  "(KHTML, like Gecko) Chrome/100.0.4896.127 Safari/537.36"
}

products = []

# 1. Ambil daftar produk dari halaman /products/
resp = requests.get(product_list_url, headers=headers)
soup = BeautifulSoup(resp.text, "html.parser")

# Cari link produk, misal semua <a> dengan class tertentu
for a in soup.select("a.product-block__link"):
    href = a.get("href")
    name = a.select_one(".product-block__title").text.strip()
    products.append({
        "product_name": name,
        "product_link": base_url + href
    })

# 2. Untuk setiap produk, scrapping halaman detail
detailed = []
for p in products:
    url = p["product_link"]
    resp2 = requests.get(url, headers=headers)
    soup2 = BeautifulSoup(resp2.text, "html.parser")

    # Contoh: parsing tabel ordering information
    # Cari elemen tabel
    table = soup2.select_one("table.ordering-information")
    if table:
        for row in table.select("tr"):
            cols = [c.text.strip() for c in row.select("td")]
            if len(cols) >= 4:
                order_code, item_code, desc, avail = cols[:4]
                detailed.append({
                    "product_name": p["product_name"],
                    "product_link": p["product_link"],
                    "order_code": order_code,
                    "item_code": item_code,
                    "description": desc,
                    "availability": avail
                })

    time.sleep(1)  # delay

df = pd.DataFrame(detailed)
df.to_csv("ektor_products.csv", index=False)
print("Done, total:", len(df))
