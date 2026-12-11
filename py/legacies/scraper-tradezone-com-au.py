import asyncio
from playwright.async_api import async_playwright  # Use async_playwright for async handling
import time
from bs4 import BeautifulSoup
import json
import random

#sudo /Applications/Google\ Chrome.app/Contents/MacOS/Google\ Chrome --remote-debugging-port=9222 --incognito
ws = "ws://127.0.0.1:9222/devtools/browser/b0294c4d-0790-4986-b31b-4e4c13c03d3d"
products = []

def human_like_delay(min_delay=1, max_delay=5):
    time.sleep(random.uniform(min_delay, max_delay))

async def get_result(tab, retries=5):
    for i in range(retries):
        try:
            await tab.wait_for_load_state('domcontentloaded')
            return await tab.content()
        except Exception as e:
            print(f"Retry {i + 1}: Failed to get tab content. Retrying...")
            await asyncio.sleep(1)  # Use async sleep here instead of time.sleep
    raise Exception("Failed to get tab content after multiple attempts.")

async def scrape_category(tab, index, url, categories):
    i = 1
    while True:
        print(f"Scraping: {url} - Page: {i}")
        human_like_delay(0.5, 1.5)
        await tab.goto(f"https://www.tradezone.com.au/catalog/category/view/id/{index}/?limit=60&p={i}")
        result = await get_result(tab)
        soup = BeautifulSoup(result, 'html.parser')

        for a in soup.select('.product_item .name a'):
            products.append({
                "title": a.text.strip(),
                "main_category": categories["categories"][index]["name"],
            })

        next_button = soup.select('.next.ic.ic-right')
        if next_button:
            i += 1
        else:
            break  # End loop when there's no next page

async def get_listing(context):
    tabs = context.pages
    await tabs[0].goto("https://www.tradezone.com.au/aid_catalog/category/megamenu")

    result = await get_result(tabs[0])  # Assuming this function returns the HTML content
    soup = BeautifulSoup(result, 'html.parser')
    pre = soup.select_one('pre')
    categories = json.loads(pre.text.strip())

    # Get categories and split them into 3 parts
    categories_list = list(categories["categories"].items())
    chunk_size = len(categories_list) // 3

    # Split into 3 dictionaries
    part1 = dict(categories_list[:chunk_size])
    part2 = dict(categories_list[chunk_size: 2*chunk_size])
    part3 = dict(categories_list[2*chunk_size:])

    # Create asyncio tasks to scrape each part concurrently
    tasks = []

    # For part1 (tab 0)
    for index, category in part1.items():
        url = category.get("url")
        if url:
            tasks.append(scrape_category(tabs[0], index, url, categories))

    # For part2 (tab 1)
    for index, category in part2.items():
        url = category.get("url")
        if url:
            tasks.append(scrape_category(tabs[1], index, url, categories))

    # For part3 (tab 2)
    for index, category in part3.items():
        url = category.get("url")
        if url:
            tasks.append(scrape_category(tabs[2], index, url, categories))

    # Run all tasks concurrently
    await asyncio.gather(*tasks)

async def main():
    async with async_playwright() as p:
        browser = await p.chromium.connect_over_cdp(ws)
        context = browser.contexts[0]
        await get_listing(context)
        print(json.dumps(products, indent=2))

# Run the main function
asyncio.run(main())
