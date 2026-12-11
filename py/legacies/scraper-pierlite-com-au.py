import asyncio
from playwright.async_api import async_playwright  # Use async_playwright for async handling
import time
from bs4 import BeautifulSoup
import json
import random
import requests
import mysql.connector
from concurrent.futures import ThreadPoolExecutor, as_completed
import os
from threading import Lock
import re

load_dotenv()
data_lock = Lock()
start_time = time.time()
scans = 0;
skips = 0;
na = 0;
url = "https://pierlite.com.au"
headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36"}
products = []
data = []

async def scrape_product(product_url):
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        context = await browser.new_context()
        page = await context.new_page()

        await page.goto(url+"/products/indoor-led-lighting/emergency/vandalux-class2-emergency-weatherproof-batten")
        await page.wait_for_load_state("networkidle")
        #await asyncio.sleep(1)

        html = await page.content();
        soup = BeautifulSoup(html, 'html.parser')

        print(soup)

def get_links_from_json():
    with open('assets/pre-processed-pierlite-data.json', 'r') as file:
        json_data = json.load(file)
    return json_data

async def main():
    links = get_links_from_json()

    tasks = [scrape_product(link) for link in links["result"]["products"]]

    await asyncio.gather(*tasks)

    #insert_products(products)
    execution_time = time.time() - start_time

    print("Scraping complete!")
    print(f"Time taken: {execution_time:.2f} seconds")
    print("scans: ", scans)
    print("skips: ", skips)
    print("na: ", na)

asyncio.run(main())
