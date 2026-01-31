import os
from dotenv import load_dotenv

# Carrega .env do diretório raiz
load_dotenv()

# Evolution API
EVOLUTION_BASE_URL = os.getenv("EVOLUTION_BASE_URL", "https://api.evolution-api.com")
EVOLUTION_TOKEN = os.getenv("EVOLUTION_TOKEN", "")
EVOLUTION_INSTANCE = os.getenv("EVOLUTION_INSTANCE", "")
CHAT_JID = os.getenv("CHAT_JID", "")

# Dates
MESSAGES_START = os.getenv("MESSAGES_START", "")
MESSAGES_END = os.getenv("MESSAGES_END", "")

# Models
LLM_PROVIDER = os.getenv("LLM_PROVIDER", "mlx")
LLM_MODEL_IMAGE = os.getenv("LLM_MODEL_IMAGE", "mlx-community/Qwen3-VL-8B-Instruct-4bit")
LLM_MODEL_TEXT = os.getenv("LLM_MODEL_TEXT", "mlx-community/Qwen2.5-14B-Instruct-4bit")
WHISPER_MODEL = os.getenv("WHISPER_MODEL", "mlx-community/whisper-large-v3-mlx")

# Paths
DATA_DIR = os.path.join(os.getcwd(), "data")
MESSAGES_FILE = os.path.join(DATA_DIR, "messages.txt")
ATA_FILE = os.path.join(DATA_DIR, "ata.md")
SUMMARY_FILE = os.path.join(DATA_DIR, "resumo_whatsapp.txt")
