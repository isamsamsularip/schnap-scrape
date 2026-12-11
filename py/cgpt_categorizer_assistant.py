import requests
import os
from dotenv import load_dotenv
import time

# Load environment variables from .env file
load_dotenv()

def send_thread_run_request(message_content, assistant_id):
    start_time = time.time()

    api_key = os.getenv('GPT_KEY')
    
    # Headers
    headers = {
        "Authorization": f"Bearer {api_key}",
        "OpenAI-Beta": "assistants=v2"
    }

    # Request Body
    data = {
        "assistant_id": assistant_id,
        "thread": {
            "messages": [
                {
                    "role": "user",
                    "content": message_content
                }
            ]
        }
    }

    response = requests.post("https://api.openai.com/v1/threads/runs", headers=headers, json=data)
    body = response.json()

    if "thread_id" in body:
        max_tries = 1000
        tries = 0
        status = "time out"

        while tries < max_tries:
            response = requests.get("https://api.openai.com/v1/threads/" + body["thread_id"] + "/runs/" + body["id"], headers=headers)
            body = response.json()
            status = body.get("status")

            if status == "completed":
                token_image = body["usage"]["total_tokens"]
                response = requests.get("https://api.openai.com/v1/threads/" + body["thread_id"] + "/messages", headers=headers)
                body = response.json()
                print("\n\n<==", "\ntoken usage: ", token_image, "\n\nmessage: "+message_content, "\n\nresult: ", body["data"][0]["content"][0]["text"]["value"], "\n==>\n\n")
                break
            else:
                tries += 1
                time.sleep(1)

        print(f"Time taken: {time.time() - start_time:.2f} seconds")

        return response
    else:
        return response