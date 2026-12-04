"""Appel au modèle de langage via une API compatible OpenAI (/chat/completions).

Marche avec l'API IA de l'ISIMA si elle suit ce format, ou Groq, OpenRouter, Mistral, OpenAI...
Il suffit de changer LLM_BASE_URL, LLM_API_KEY et LLM_MODEL dans .env.
"""
import re

import requests

from . import config


def chat(messages, temperature=0.4, max_tokens=1800, model=None):
    if not config.LLM_API_KEY:
        raise RuntimeError("LLM_API_KEY manquant dans .env")
    r = requests.post(
        config.LLM_BASE_URL.rstrip("/") + "/chat/completions",
        headers={"Authorization": f"Bearer {config.LLM_API_KEY}"},
        json={"model": model or config.LLM_MODEL, "messages": messages,
              "temperature": temperature, "max_tokens": max_tokens},
        timeout=120,
    )
    r.raise_for_status()
    content = r.json()["choices"][0]["message"]["content"] or ""
    # les modèles « qui réfléchissent » peuvent renvoyer leur raisonnement entre balises <think>
    return re.sub(r"<think>.*?</think>", "", content, flags=re.S).strip()


def list_models():
    r = requests.get(config.LLM_BASE_URL.rstrip("/") + "/models",
                     headers={"Authorization": f"Bearer {config.LLM_API_KEY}"}, timeout=30)
    r.raise_for_status()
    return [m["id"] for m in r.json().get("data", [])]
