import os
import requests
from dotenv import load_dotenv

load_dotenv()

api_key = os.getenv("GPT_KEY")

response = requests.get(
    "https://api.openai.com/v1/me",
    headers={
        "Authorization": f"Bearer {api_key}"
    }
)

print("Status:", response.status_code)
print(response.json())