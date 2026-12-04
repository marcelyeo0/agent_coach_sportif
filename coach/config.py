"""Configuration : lit le fichier .env à la racine du projet."""
import os
from pathlib import Path

try:
    from dotenv import load_dotenv
except ImportError:  # le projet marche aussi sans python-dotenv si les variables sont déjà définies
    load_dotenv = None

ROOT = Path(__file__).resolve().parent.parent
if load_dotenv:
    load_dotenv(ROOT / ".env")


def _env(key, default=None):
    value = os.getenv(key)
    return value if value not in (None, "") else default


# --- Telegram ---
TELEGRAM_TOKEN = _env("TELEGRAM_BOT_TOKEN")
TELEGRAM_CHAT_ID = _env("TELEGRAM_CHAT_ID")  # seul ce chat peut parler au bot

# --- LLM (n'importe quelle API compatible OpenAI : ISIMA, Groq, OpenRouter, Mistral...) ---
LLM_BASE_URL = _env("LLM_BASE_URL", "https://api.ia.limos.fr/v1")
LLM_API_KEY = _env("LLM_API_KEY")
LLM_MODEL = _env("LLM_MODEL", "general_nothink")
LLM_MODEL_PLAN = _env("LLM_MODEL_PLAN", LLM_MODEL)  # modèle plus « réfléchi » pour le plan du dimanche
KNOWLEDGE_MAX_CHARS = int(_env("KNOWLEDGE_MAX_CHARS", "60000"))

# --- Strava ---
STRAVA_CLIENT_ID = _env("STRAVA_CLIENT_ID")
STRAVA_CLIENT_SECRET = _env("STRAVA_CLIENT_SECRET")
STRAVA_REFRESH_TOKEN = _env("STRAVA_REFRESH_TOKEN")

# --- Agenda (adresse secrète iCal de Google Agenda) ---
CALENDAR_ICS_URL = _env("CALENDAR_ICS_URL")

# --- Physiologie (à mettre à jour après chaque test) ---
FTP = float(_env("FTP_W", "185"))
LTHR = int(_env("LTHR", "179"))
WEIGHT_KG = float(_env("WEIGHT_KG", "70"))

# --- Rythme ---
TIMEZONE = _env("TZ_NAME", "Europe/Paris")
SUNDAY_PLAN_TIME = _env("SUNDAY_PLAN_TIME", "18:00")  # heure d'envoi du plan du dimanche
STRAVA_SYNC_MINUTES = int(_env("STRAVA_SYNC_MINUTES", "60"))

# --- Fichiers ---
DATA = ROOT / "data"
CHARTS = DATA / "charts"
KNOWLEDGE_FILE = ROOT / "knowledge" / "coach_knowledge.md"
MESSAGES_CSV = DATA / "messages_programmes.csv"

DATA.mkdir(exist_ok=True)
CHARTS.mkdir(exist_ok=True)


def now():
    """Heure locale (Europe/Paris) même si le serveur est réglé en UTC."""
    from datetime import datetime
    from zoneinfo import ZoneInfo
    return datetime.now(ZoneInfo(TIMEZONE)).replace(tzinfo=None)
