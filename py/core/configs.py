import os
from dotenv import load_dotenv

load_dotenv()

class Configs:
    def __init__(self):
        self.DB_HOST: str = os.getenv("DB_HOST", "localhost")
        self.DB_PORT: int = int(os.getenv("DB_PORT", 3306))
        self.DB_USER: str = os.getenv("DB_USER", "root")
        self.DB_PASSWORD: str = os.getenv("DB_PASSWORD", "")
        self.DB_DATABASE: str = os.getenv("DB_DATABASE", "mydb")

        self.DB_CONFIG: dict = {
            "host": self.DB_HOST,
            "port": self.DB_PORT,
            "user": self.DB_USER,
            "password": self.DB_PASSWORD,
            "database": self.DB_DATABASE,
            'autocommit': True,
        }

        self.SERVER_PORT: int = int(os.getenv("SERVER_PORT", 8000))
        self.VIEWER: bool = os.getenv("VIEWER", "false").lower() == "true"
        self.CREDENTIALS: str = os.getenv("CREDENTIALS", "")

        self.GPT_MODEL: str = os.getenv("GPT_MODEL", "gpt-4")
        self.GPT_SYSTEM: str = os.getenv("GPT_SYSTEM", "")
        self.GPT_KEY: str = os.getenv("GPT_KEY", "")
        self.GPT_KEY_SAKTI: str = os.getenv("GPT_KEY_SAKTI", "")

        self.CGPT_HOST: str = os.getenv("CGPT_HOST", "")
        self.CURATOR_PORT: int = int(os.getenv("CURATOR_PORT", 9000))
        
        self.CATEGORIZER_ID: str = os.getenv("CATEGORIZER_ID", "")
        self.ENHANCER_ID: str = os.getenv("ENHANCER_ID", "")
        self.TITLE_NORMALIZER_ID: str = os.getenv("TITLE_NORMALIZER_ID", "")

        self.OPENAI_API_BASE_URL = "https://api.openai.com/v1"
        self.ASSISTANTS_API_VERSION = "v2"
        self.RUNS_ENDPOINT = f"{self.OPENAI_API_BASE_URL}/threads/runs"
        self.THREADS_ENDPOINT = f"{self.OPENAI_API_BASE_URL}/threads"
        
        self.API_USERNAME_NEWLY: str = os.getenv("API_USERNAME_NEWLY", "")
        self.API_PASSWORD_NEWLY: str = os.getenv("API_PASSWORD_NEWLY", "")

        self.API_USERNAME_OLDY: str = os.getenv("API_USERNAME_OLDY", "")
        self.API_PASSWORD_OLDY: str = os.getenv("API_PASSWORD_OLDY", "")

        self.API_PRODUCT_BASE_URL: str = os.getenv("API_PRODUCT_BASE_URL", "")
        self.API_PRICES_BASE_URL: str = os.getenv("API_PRICES_BASE_URL", "")

        self.BASE_WORKERS: int = os.cpu_count()

    def __repr__(self):
        return f"<Configs DB={self.DB_HOST}/{self.DB_DATABASE} GPT={self.GPT_MODEL}>"

settings: Configs = Configs()