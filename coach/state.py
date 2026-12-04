"""Petite « base de données » en fichiers JSON dans data/.

- state.json   : curseurs techniques (dernier message Telegram lu, dernier passage, etc.)
- logs.jsonl   : tout ce que Marcel déclare (RPE, FC repos, sommeil, imprévus, messages)
- history.json : les derniers échanges de la conversation (contexte pour le LLM)
- activities.json : cache des activités Strava + métriques calculées
"""
import json
from datetime import datetime

from . import config

STATE_FILE = config.DATA / "state.json"
LOGS_FILE = config.DATA / "logs.jsonl"
HISTORY_FILE = config.DATA / "history.json"
ACTIVITIES_FILE = config.DATA / "activities.json"


def _read_json(path, default):
    if path.exists():
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            return default
    return default


def _write_json(path, data):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


# --- état technique ---
def load_state():
    return _read_json(STATE_FILE, {})


def save_state(state):
    _write_json(STATE_FILE, state)


# --- journal de Marcel ---
def add_log(kind, **payload):
    entry = {"ts": config.now().isoformat(timespec="seconds"), "type": kind, **payload}
    with LOGS_FILE.open("a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    return entry


def read_logs(kind=None, since=None):
    if not LOGS_FILE.exists():
        return []
    out = []
    for line in LOGS_FILE.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        entry = json.loads(line)
        if kind and entry["type"] != kind:
            continue
        if since and datetime.fromisoformat(entry["ts"]) < since:
            continue
        out.append(entry)
    return out


# --- historique de conversation ---
def load_history():
    return _read_json(HISTORY_FILE, [])


def append_history(role, content, keep=30):
    history = load_history()
    history.append({"role": role, "content": content})
    _write_json(HISTORY_FILE, history[-keep:])


# --- activités ---
def load_activities():
    return _read_json(ACTIVITIES_FILE, {})


def save_activities(acts):
    _write_json(ACTIVITIES_FILE, acts)
