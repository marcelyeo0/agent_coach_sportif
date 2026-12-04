"""Lecture des activités Strava (API officielle, droits en lecture seule).

Strava change le refresh token de temps en temps : on garde toujours le dernier
dans data/state.json, le .env ne sert qu'au premier démarrage.
"""
import time
from datetime import datetime, timedelta

import requests

from . import config, metrics, state

API = "https://www.strava.com/api/v3"
TOKEN_URL = "https://www.strava.com/oauth/token"


def authorize_url(redirect="http://localhost/exchange_token"):
    return ("https://www.strava.com/oauth/authorize"
            f"?client_id={config.STRAVA_CLIENT_ID}&response_type=code"
            f"&redirect_uri={redirect}&approval_prompt=force&scope=read,activity:read_all")


def exchange_code(code):
    """Étape unique de configuration : échange le code d'autorisation contre un refresh token."""
    r = requests.post(TOKEN_URL, data={
        "client_id": config.STRAVA_CLIENT_ID,
        "client_secret": config.STRAVA_CLIENT_SECRET,
        "code": code,
        "grant_type": "authorization_code",
    }, timeout=30)
    r.raise_for_status()
    data = r.json()
    st = state.load_state()
    st["strava_refresh_token"] = data["refresh_token"]
    state.save_state(st)
    return data["refresh_token"]


def _access_token():
    st = state.load_state()
    cached = st.get("strava_access")
    if cached and cached["expires_at"] > time.time() + 60:
        return cached["token"]
    refresh = st.get("strava_refresh_token") or config.STRAVA_REFRESH_TOKEN
    if not refresh:
        raise RuntimeError("Strava non configuré : lance `python -m coach strava-auth`")
    r = requests.post(TOKEN_URL, data={
        "client_id": config.STRAVA_CLIENT_ID,
        "client_secret": config.STRAVA_CLIENT_SECRET,
        "grant_type": "refresh_token",
        "refresh_token": refresh,
    }, timeout=30)
    r.raise_for_status()
    data = r.json()
    st["strava_refresh_token"] = data["refresh_token"]
    st["strava_access"] = {"token": data["access_token"], "expires_at": data["expires_at"]}
    state.save_state(st)
    return data["access_token"]


def _get(path, **params):
    r = requests.get(API + path, headers={"Authorization": f"Bearer {_access_token()}"},
                     params=params, timeout=60)
    r.raise_for_status()
    return r.json()


def list_activities(after: datetime):
    out, page = [], 1
    while True:
        batch = _get("/athlete/activities", after=int(after.timestamp()), per_page=100, page=page)
        out.extend(batch)
        if len(batch) < 100:
            return out
        page += 1


def get_streams(activity_id):
    data = _get(f"/activities/{activity_id}/streams",
                keys="time,watts,heartrate,cadence,velocity_smooth", key_by_type="true")
    return {k: v.get("data", []) for k, v in data.items()}


def sync(days=120, max_streams=15):
    """Met à jour data/activities.json. Renvoie la liste des nouvelles activités analysées.

    max_streams limite les appels (Strava : 100 requêtes / 15 min, 1000 / jour).
    """
    cache = state.load_activities()
    new = []
    fetched = 0
    for act in list_activities(datetime.now() - timedelta(days=days)):
        key = str(act["id"])
        if key in cache and cache[key].get("metrics"):
            continue
        streams = {}
        has_sensor = act.get("has_heartrate") or act.get("device_watts")
        if has_sensor and fetched < max_streams:
            try:
                streams = get_streams(act["id"])
                fetched += 1
            except requests.HTTPError:
                streams = {}
        entry = {
            "id": act["id"],
            "name": act.get("name"),
            "sport": act.get("sport_type") or act.get("type"),
            "start": act.get("start_date_local"),
            "moving_s": act.get("moving_time", 0),
            "distance_m": act.get("distance", 0),
            "elev_m": act.get("total_elevation_gain", 0),
            "trainer": act.get("trainer") or (act.get("sport_type") == "VirtualRide"),
            "avg_hr": act.get("average_heartrate"),
            "max_hr": act.get("max_heartrate"),
            "avg_w": act.get("average_watts") if act.get("device_watts") else None,
            "kj": act.get("kilojoules") if act.get("device_watts") else None,
            "description": act.get("description"),
            "metrics": metrics.activity_metrics(act, streams),
            "commented": False,
        }
        cache[key] = entry
        new.append(entry)
    state.save_activities(cache)
    return new
