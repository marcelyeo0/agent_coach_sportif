"""Appel au modèle de langage via une API compatible OpenAI (/chat/completions).

Principal : Gemini (endpoint compatible OpenAI), ou n'importe quelle API du même format.
Secours : une deuxième API (LIMOS) utilisée seulement si l'appel principal échoue.
Il suffit de changer les variables LLM_* et LLM_FALLBACK_* dans .env.
"""
import re

import requests

from . import config


def _post(base_url, api_key, model, messages, temperature, max_tokens, reasoning_effort=None):
    """Un seul appel HTTP. Renvoie (texte nettoyé, finish_reason)."""
    body = {"model": model, "messages": messages,
            "temperature": temperature, "max_tokens": max_tokens}
    if reasoning_effort:  # Gemini 3 : le raisonnement ne se coupe pas, on le limite (« low »)
        body["reasoning_effort"] = reasoning_effort
    r = requests.post(
        base_url.rstrip("/") + "/chat/completions",
        headers={"Authorization": f"Bearer {api_key}"},
        json=body,
        timeout=120,
    )
    r.raise_for_status()
    choice = r.json()["choices"][0]
    content = (choice.get("message") or {}).get("content") or ""
    # les modèles « qui réfléchissent » peuvent renvoyer leur raisonnement entre balises <think>
    content = re.sub(r"<think>.*?</think>", "", content, flags=re.S).strip()
    return content, choice.get("finish_reason")


def _call(base_url, api_key, model, messages, temperature, max_tokens, reasoning_effort=None):
    """Appel avec un réessai : si la réponse est vide (souvent : la réflexion a mangé tout le
    budget, finish_reason == "length"), on recommence une fois avec le double de max_tokens."""
    if not api_key:
        raise RuntimeError(f"clé API manquante pour {base_url}")
    content, finish = _post(base_url, api_key, model, messages, temperature, max_tokens, reasoning_effort)
    if not content:
        print(f"LLM : réponse vide (finish_reason={finish}), réessai avec max_tokens={max_tokens * 2}")
        content, finish = _post(base_url, api_key, model, messages, temperature, max_tokens * 2, reasoning_effort)
    if not content:
        raise RuntimeError(f"réponse vide du modèle {model} (finish_reason={finish})")
    return content


def fallback_configured():
    return bool(config.LLM_FALLBACK_BASE_URL and config.LLM_FALLBACK_API_KEY and config.LLM_FALLBACK_MODEL)


def chat(messages, temperature=0.4, max_tokens=3000, model=None):
    """Appel principal ; en cas d'échec (timeout, 429, 5xx, réponse vide...), bascule sur le secours."""
    try:
        if not config.LLM_API_KEY:
            raise RuntimeError("LLM_API_KEY manquant dans .env")
        return _call(config.LLM_BASE_URL, config.LLM_API_KEY, model or config.LLM_MODEL,
                     messages, temperature, max_tokens, config.LLM_REASONING_EFFORT)
    except Exception as e:
        if not fallback_configured():
            raise
        # le secours sert aussi pour le plan : il utilise toujours LLM_FALLBACK_MODEL, sans reasoning_effort
        print(f"LLM principal en échec ({type(e).__name__}: {e}) -> secours {config.LLM_FALLBACK_MODEL}")
        return _call(config.LLM_FALLBACK_BASE_URL, config.LLM_FALLBACK_API_KEY, config.LLM_FALLBACK_MODEL,
                     messages, temperature, max_tokens)


def list_models(base_url=None, api_key=None):
    r = requests.get((base_url or config.LLM_BASE_URL).rstrip("/") + "/models",
                     headers={"Authorization": f"Bearer {api_key or config.LLM_API_KEY}"}, timeout=30)
    r.raise_for_status()
    return [m["id"] for m in r.json().get("data", [])]


def test_endpoints():
    """Pour `python -m coach llm-test` : teste le principal puis le secours, séparément (sans bascule)."""
    question = [{"role": "user", "content": "Réponds juste : OK coach"}]
    targets = [("Principal", config.LLM_BASE_URL, config.LLM_API_KEY, config.LLM_MODEL, config.LLM_REASONING_EFFORT)]
    if fallback_configured():
        targets.append(("Secours", config.LLM_FALLBACK_BASE_URL, config.LLM_FALLBACK_API_KEY,
                        config.LLM_FALLBACK_MODEL, None))
    else:
        print("Secours : non configuré (LLM_FALLBACK_BASE_URL / LLM_FALLBACK_API_KEY / LLM_FALLBACK_MODEL)")
    for name, url, key, model, effort in targets:
        print(f"\n=== {name} : {url} — modèle {model}" + (f" — reasoning_effort={effort}" if effort else ""))
        try:
            print("Modèles disponibles :", list_models(url, key))
        except Exception as e:
            print("Liste des modèles impossible :", type(e).__name__, e)
        try:
            print("Réponse :", _call(url, key, model, question, 0.4, 1000, effort))
        except Exception as e:
            print("ÉCHEC :", type(e).__name__, e)
