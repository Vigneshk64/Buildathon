import toml
from pymongo import MongoClient

# 1. Load the secret file (Where your API Key lives)
try:
    config = toml.load("secret.toml")
except FileNotFoundError:
    try:
        config = toml.load(".streamlit/secret.toml")
    except FileNotFoundError:
        print("❌ ERROR: secret.toml not found.")
        raise

# 2. Connect to MongoDB
client = MongoClient(config["MONGO_URI"])
db = client["auth_system"]

# 3. The missing function
def get_db():
    return db