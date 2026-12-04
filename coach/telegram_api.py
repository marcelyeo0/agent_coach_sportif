"""Appels directs à l'API Bot de Telegram (pas besoin de bibliothèque)."""
import requests

from . import config

MAX_LEN = 4000  # Telegram limite à 4096 caractères par message


def _url(method):
    if not config.TELEGRAM_TOKEN:
        raise RuntimeError("TELEGRAM_BOT_TOKEN manquant dans .env")
    return f"https://api.telegram.org/bot{config.TELEGRAM_TOKEN}/{method}"


def get_me():
    r = requests.get(_url("getMe"), timeout=30)
    r.raise_for_status()
    return r.json().get("result", {})


def get_updates(offset=None):
    params = {"timeout": 0}
    if offset is not None:
        params["offset"] = offset
    r = requests.get(_url("getUpdates"), params=params, timeout=30)
    r.raise_for_status()
    return r.json().get("result", [])


def send_message(text, chat_id=None):
    chat_id = chat_id or config.TELEGRAM_CHAT_ID
    text = text or "(message vide)"
    for i in range(0, len(text), MAX_LEN):
        r = requests.post(_url("sendMessage"),
                          data={"chat_id": chat_id, "text": text[i:i + MAX_LEN]},
                          timeout=30)
        r.raise_for_status()


def send_photo(path, caption=None, chat_id=None):
    chat_id = chat_id or config.TELEGRAM_CHAT_ID
    with open(path, "rb") as f:
        r = requests.post(_url("sendPhoto"),
                          data={"chat_id": chat_id, "caption": (caption or "")[:1000]},
                          files={"photo": f}, timeout=60)
    r.raise_for_status()
