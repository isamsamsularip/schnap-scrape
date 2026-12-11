import mysql.connector
import json
import requests
import os
import re
from dotenv import load_dotenv
from concurrent.futures import ThreadPoolExecutor, as_completed
import time
from bs4 import BeautifulSoup

start_time = time.time()
data =[]
table_name = "fantech_com_au"

load_dotenv()

db_connection = mysql.connector.connect(
    host=os.getenv('DB_HOST'),
    user=os.getenv('DB_USER'),
    password=os.getenv('DB_PASSWORD'),
    database=os.getenv('DB_DATABASE'),
    connection_timeout=6000
)

cursor = db_connection.cursor()

def update_products(data):
    for item in data:
        query = f"""
            UPDATE {table_name}
            SET 
                curated_html_description = %s,
                csc_request = %s
            WHERE id = %s;
        """

        cursor.execute(query, (item[1], item[2], item[0]))
        db_connection.commit()

def task(result):
    id, title, source, description, cgpt_response, brand, sku, images, category_score, brand_id = result

    cgpt_response = json.loads(cgpt_response)
    category_score = json.loads(category_score) if category_score else None
    pDescription = json.loads(description)

    colour = pDescription.get("attributes", {}).get("attribute_pa_colour")
    
    if colour:
        colour = " - " + re.sub(r'\b\w', lambda m: m.group(0).upper(), colour.replace("-", " "))
    else:
        colour = pDescription.get("attributes", {}).get("attribute_colour")
        if colour:
            colour = " - " + re.sub(r'\b\w', lambda m: m.group(0).upper(), colour.replace("-", " "))
        else:
            colour = ""

    moq = pDescription.get("sku", {})

    if isinstance(moq, dict):
        moq = moq.get("MOQ")
        moq = f" x{moq}" if moq and int(moq) > 1 else ""
    else:
        moq = ""

    seo_name = (title+colour+moq+"-"+sku).lower()
    seo_name = re.sub(r"[^\w\s-]", "-", seo_name)
    seo_name = re.sub(r"[^\x00-\x7F\s-]", "-", seo_name)
    seo_name = re.sub(r"\s+", "-", seo_name)
    seo_name = re.sub(r"-+", "-", seo_name)

    page_title = f"{title}{colour}{moq} - {sku}"

    technical_specifications = cgpt_response.get("technical_specifications", [])

    technical_specifications += [
        f"Dimensions (H x L x W): {cgpt_response.get('dimensions_mm', {}).get('height', 'n/a ')}mm x {cgpt_response.get('dimensions_mm', {}).get('length', 'n/a ')}mm x {cgpt_response.get('dimensions_mm', {}).get('width', 'n/a ')}mm",
        f"Weight: {cgpt_response.get('weight_kg', '-')} kg"
    ]

    images = [url.strip() for url in images.split(',')]

    html = f"""
    <div class="container">
        <div class="full-width">
            <p class="product-info"><strong>Product Name/Title:</strong> {title}{moq}</p>
            <p class="product-info"><strong>Brand:</strong> {brand}</p>
            <p class="product-info"><strong>SKU:</strong> {sku or '-'}</p>
            {'<p class="product-info"><strong>Colour:</strong>'+colour.strip()+'</p>' if colour.strip()  else ''}
            <p class="product-info"><strong>Alternatively Known As:</strong> {cgpt_response.get('alternatively_known_as', '-')}</p>
        </div>
        
        <div class="column">
            {generate_curve("Performance Curve", pDescription['curve'])}
            {generate_section("Technical Specifications", technical_specifications)}
            {generate_section("Key Features", cgpt_response.get("key_features", []))}
        </div>

        <div class="column">
            {generate_section("Professional Installation Requirements", [cgpt_response.get("professional_installation_requirements", "")])}
            {generate_section("Applications", cgpt_response.get("applications", []))}
            {generate_section("Standards & Compliance", cgpt_response.get("australian_standards_compliance", []))}
        </div>
        
        <div class="full-width">
            {generate_section("Environmental Benefits", cgpt_response.get("environmental_benefits", []))}
        </div>

        <div class="full-width">
            <div>
                <div class="section-title">Warranty Information</div>
                <p>{cgpt_response.get("warranty_information", "")}</p>
            </div>
        </div>

        <div class="full-width">
            <div>
                <div class="section-title">Available Now</div>
                <p>{cgpt_response.get("availability", "")}</p>
            </div>
        </div>
    </div>
    """

    minified_html = html.replace('\n', '').strip()
    minified_html = re.sub(r"\s+", " ", minified_html)

    request = {
        "seo_name": seo_name,
        "page_title": page_title,
        "meta_description": cgpt_response["meta_description"],
        "product_code": sku,
        "amount": 1,
        "category_ids": [category_score[0]["id"]] if category_score else None,
        "weight": cgpt_response["weight_kg"],
        "product": title+colour+moq,
        "short_description": cgpt_response["meta_description"],
        "image_pairs": [
            {
                "object_type": "product",
                "detailed": {
                    "object_type": "product",
                    "type": "A",
                    "image_path": url,
                    "alt": title
                }
            }
            for url in images[1:]
        ],
        "main_pair": {
            "object_type": "product",
            "detailed": {
                "object_type": "product",
                "type": "M",
                "image_path": images[0],
                "alt": title
            }
        },
        "product_features": {
            "7": {
                "feature_type": "E",
                "variant_id": brand_id
            }
        },
        "full_description": minified_html
    }

    request = json.dumps(request, indent=4, ensure_ascii=False)

    global data
    data += [[id, html, request]]
    return html


def generate_section(title, items):
    if not items or all(not i for i in items):
        return ""
    content = "".join(f"<li>{item}</li>" for item in items if item)
    return f"""
            <div>
                <div class="section-title">{title}</div>
                <ul>{content}</ul>
            </div>
    """

def generate_curve(title, curve):
    if not curve:
        return ""
    return f"""
            <div>
                <div class="section-title">{title}</div>
                <p><img src="{curve}"></p>
            </div>
    """

query = f"""
    SELECT id, title, source, description, cgpt_response, brand, sku, images, category_score, brand_id
    FROM {table_name}
    WHERE cgpt_response IS NOT NULL
    ORDER BY id ASC
"""

cursor.execute(query)
results = cursor.fetchall()

# with ThreadPoolExecutor(max_workers=2) as executor:
#     futures = [executor.submit(task, result) for result in results]
#     for future in as_completed(futures):
#         future.result()

a = [task(result) for result in results]

update_products(data)

cursor.close()
db_connection.close()

execution_time = time.time() - start_time
print("HTML generation complete!")
print(f"Time taken: {execution_time:.2f} seconds")
