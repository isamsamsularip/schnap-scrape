import torch
from transformers import AutoTokenizer, AutoModel
from sklearn.metrics.pairwise import cosine_similarity
import numpy as np
import csv
import json
import time
from dotenv import load_dotenv
import mysql.connector
import os

start_time = time.time()

# Load environment variables
load_dotenv()

# Connect to the database
db_connection = mysql.connector.connect(
    host=os.getenv('DB_HOST'),
    user=os.getenv('DB_USER'),
    password=os.getenv('DB_PASSWORD'),
    database=os.getenv('DB_DATABASE')
)

cursor = db_connection.cursor()

# Load the ProductBERT model and tokenizer
#MODEL_NAME = "sentence-transformers/all-MiniLM-L6-v2"
MODEL_NAME = "sentence-transformers/msmarco-distilbert-base-v4"
tokenizer = AutoTokenizer.from_pretrained(MODEL_NAME)
model = AutoModel.from_pretrained(MODEL_NAME)

# Compute category embeddings
def compute_embedding(text):
    inputs = tokenizer(text, return_tensors="pt", truncation=True, padding=True)
    with torch.no_grad():
        outputs = model(**inputs)
    return outputs.last_hidden_state.mean(dim=1).squeeze().numpy()

# Load categories from the CSV file
def get_category_lib():
    """
    Load categories from the CSV file and compute embeddings.
    Returns a dictionary with category names as keys and a dictionary containing 'id' and 'embedding' as values.
    """
    CATEGORY_TREE = {}
    with open('assets/pre-processed-cats.csv', newline='') as csvfile:
        reader = csv.reader(csvfile, delimiter=',', quotechar='"')
        for line_count, row in enumerate(reader):
            if line_count == 0:
                continue  # Skip the header
            category_id = int(row[1])  # Assuming the category ID is in the second column
            category_name = row[0].replace('---', ' > ')
            CATEGORY_TREE[category_name] = {
                "id": category_id,
                "embedding": compute_embedding(category_name)
            }
    return CATEGORY_TREE

# Classify a product description into categories using embeddings
def classify_product(text, category_embeddings, initial_threshold=0.39, decrement=0.01, min_threshold=0.1):
    product_embedding = compute_embedding(text)
    similarities = {
        category: {
            "id": data["id"],
            "score": cosine_similarity([product_embedding], [data["embedding"]])[0][0]
        }
        for category, data in category_embeddings.items()
    }
    sorted_categories = sorted(similarities.items(), key=lambda x: x[1]["score"], reverse=True)

    # Adjust the threshold dynamically until at least one category meets it
    threshold = initial_threshold
    category_scores = []

    while threshold >= min_threshold and not category_scores:
        category_scores = [
            {"id": data["id"], "name": category, "score": float(data["score"])}
            for category, data in sorted_categories
            if data["score"] >= threshold
        ]
        threshold -= decrement  # Decrease the threshold if no match is found

    return sorted_categories, category_scores

# Update the CategoryScore column in the database
def update_category_score(product_id, category_scores):
    """
    Update the database with the category scores JSON for a given product.
    """
    json_category_scores = json.dumps(category_scores, ensure_ascii=False)
    query = """
        UPDATE matelec_australia_com_au
        SET category_score = %s
        WHERE id = %s
    """
    cursor.execute(query, (json_category_scores, product_id))
    db_connection.commit()

# Main script
if __name__ == "__main__":
    # Fetch products from the database
    query = """
        SELECT
            id,
            title,
            description
        FROM
            matelec_australia_com_au
        ORDER BY id ASC
    """
    cursor.execute(query)
    columns = [col[0] for col in cursor.description]  # Get column names
    products = [dict(zip(columns, row)) for row in cursor.fetchall()]  # Convert to dictionaries

    # Load category embeddings
    category_embeddings = get_category_lib()

    # Classify products and update database
    for product in products:
        result, category_scores = classify_product(f"{product['title']} - {product['description']}", category_embeddings)

        print(f"{product['title']}")

        for cs in category_scores:
            print(f"- ID: {cs['id']}, Category: {cs['name']}, Similarity: {cs['score']}")

        print()
        print()

        update_category_score(product['id'], category_scores)

    print("Database update complete.")

# Close the database connection
db_connection.close()
