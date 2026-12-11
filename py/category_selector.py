import torch
from transformers import AutoTokenizer, AutoModel
from sklearn.metrics.pairwise import cosine_similarity
import numpy as np
import sys
import json
import os 

from pprint import pprint
import csv, mysql.connector
from dotenv import load_dotenv


# Load the ProductBERT model and tokenizer
MODEL_NAME = "sentence-transformers/all-MiniLM-L6-v2"
tokenizer = AutoTokenizer.from_pretrained(MODEL_NAME)
model = AutoModel.from_pretrained(MODEL_NAME)

load_dotenv()

db_connection = mysql.connector.connect(
    host=os.getenv('DB_HOST'),
    user=os.getenv('DB_USER'),
    password=os.getenv('DB_PASSWORD'),
    database=os.getenv('DB_DATABASE')
)

cursor = db_connection.cursor()

# Compute category embeddings
def compute_embedding(text):
    inputs = tokenizer(text, return_tensors="pt", truncation=True, padding=True)
    with torch.no_grad():
        outputs = model(**inputs)
    return outputs.last_hidden_state.mean(dim=1).squeeze().numpy()


# Load categories
def get_category_lib():
    CATEGORY_TREE = []
    path_map = {}
    dir_path = os.path.dirname(os.path.realpath(__file__))
    with open(dir_path+'/../categories.csv', newline='') as csvfile:
        spamreader = csv.reader(csvfile, delimiter=',', quotechar='"')
        for line_count, row in enumerate(spamreader):
            if line_count == 0:
                continue
            # csv column: "Category code","Language","Category path","Status","Page title","Category id"
            path = row[2].replace('///', ' >> ')
            CATEGORY_TREE.append(path)
            path_map[path] = row[5]
    category_embeddings = {category: compute_embedding(category) for category in CATEGORY_TREE}
    return category_embeddings, path_map

def classify_product(text, category_embeddings):
    """
    Classify a product description into a category using embeddings.
    """
    # Compute embedding for the product text
    product_embedding = compute_embedding(text)

    # Compute cosine similarity with each category
    similarities = {
        category: cosine_similarity([product_embedding], [embedding])[0][0]
        for category, embedding in category_embeddings.items()
    }

    # Sort categories by similarity
    sorted_categories = sorted(similarities.items(), key=lambda x: x[1], reverse=True)
    return sorted_categories


def get_category(product, category_embeddings, path_map):
    # Classify product
    text = f"{product['title']} - {product['description']}"

    result = classify_product(text, category_embeddings)
    ret = []
    for category, score in result[:3]:  # Show the top 3 categories
        ret.append(category)
        cat_id = path_map[category]
        print(f"*|*|*{category}==&&=={score:.4f}==&&=={cat_id}|*_*_*|")
    print("--end--")
    return ret[0]
    
def get_item(cursor, query):
    cursor.execute(query)
    result = cursor.fetchone()
    return result


# Example usage
if __name__ == "__main__":

    if sys.argv[1] != "":
        products = sys.argv[1]

        query = f"""
            SELECT
                id,
                title, 
                description
            FROM
                curations
            WHERE
                id = {products}
            
        """

        item = get_item(cursor, query)
        id, title, desc = item
        

        products = {"title": title, "description": desc}
    cat, map = get_category_lib()
    get_category(products, cat, map)
