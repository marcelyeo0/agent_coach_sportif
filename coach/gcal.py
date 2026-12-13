"""Google Agenda via un compte de service : lecture de l'agenda + écriture des séances du coach.

Configuration (une seule fois) :
- clé JSON du compte de service dans secrets/gcal.json (GCAL_SERVICE_ACCOUNT_FILE) ;
- ton agenda partagé avec l'adresse du compte de service, droit « Modifier les événements » ;
- GCAL_ID = l'identifiant de l'agenda (ton adresse Gmail pour l'agenda principal).

Règle de sécurité : le coach ne crée, modifie ou supprime QUE ses propres événements,
reconnus par extendedProperties.private.coach == "1" ET un titre qui commence par 🏋️ / 🚴 / 🏃.
Tout autre événement est en lecture seule, même si on lui demande de le changer.
"""
import json
import re
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from . import config

SCOPES = ["https://www.googleapis.com/auth/calendar.events"]
EMOJI = {"velo": "🚴 ", "course": "🏃 ", "salle": "🏋️ ", "autre": "🏋️ "}
PREFIXES = tuple(set(EMOJI.values()))
SPORTS = set(EMOJI)
DAYS = ["lun", "mar", "mer", "jeu", "ven", "sam", "dim"]


def configured():
    return bool(config.GCAL_ID) and config.GCAL_SERVICE_ACCOUNT_FILE.exists()


def _service():
    # imports ici : le reste du coach marche même sans les bibliothèques Google
    from google.oauth2 import service_account
    from googleapiclient.discovery import build

    creds = service_account.Credentials.from_service_account_file(
        str(config.GCAL_SERVICE_ACCOUNT_FILE), scopes=SCOPES)
    return build("calendar", "v3", credentials=creds, cache_discovery=False)


def _tz():
    return ZoneInfo(config.TIMEZONE)


def _iso(dt):
    """datetime (naïf = heure locale) → texte RFC 3339 attendu par l'API."""
    return (dt if dt.tzinfo else dt.replace(tzinfo=_tz())).isoformat()


def is_coach_event(ev):
    """Vrai seulement pour un événement créé par le coach (double marquage)."""
    private = (ev.get("extendedProperties") or {}).get("private") or {}
    return private.get("coach") == "1" and (ev.get("summary") or "").startswith(PREFIXES)


# ---------------------------------------------------------------- lecture
def _raw_events(service, start, end, private_filters=None, calendar_id=None):
    out, token = [], None
    while True:
        params = dict(calendarId=calendar_id or config.GCAL_ID, timeMin=_iso(start), timeMax=_iso(end),
                      singleEvents=True, orderBy="startTime", maxResults=250, pageToken=token)
        if private_filters:
            params["privateExtendedProperty"] = private_filters
        res = service.events().list(**params).execute()
        out += res.get("items", [])
        token = res.get("nextPageToken")
        if not token:
            return out


def _to_simple(ev):
    """Événement API → même format que calendar_ics : {debut, fin, titre, journee}."""
    s, e = ev.get("start", {}), ev.get("end", {})
    if "date" in s:  # journée entière
        return {"debut": date.fromisoformat(s["date"]), "fin": date.fromisoformat(e.get("date", s["date"])),
                "titre": ev.get("summary", ""), "journee": True}
    debut = datetime.fromisoformat(s["dateTime"]).astimezone(_tz())
    fin = datetime.fromisoformat(e["dateTime"]).astimezone(_tz()) if e.get("dateTime") else debut
    return {"debut": debut, "fin": fin, "titre": ev.get("summary", ""), "journee": False}


def events_between(start, end, include_coach=False):
    """Événements de l'agenda. Par défaut sans les séances du coach (sinon le LLM
    les prendrait pour des contraintes en refaisant un plan)."""
    service = _service()
    items = [ev for ev in _raw_events(service, start, end)
             if ev.get("status") != "cancelled" and (include_coach or not is_coach_event(ev))]
    # agendas supplémentaires (GCAL_READ_IDS) : lecture seule ; un agenda en erreur n'empêche pas les autres
    for cal_id in config.GCAL_READ_IDS:
        if cal_id == config.GCAL_ID:
            continue
        try:
            items += [ev for ev in _raw_events(service, start, end, calendar_id=cal_id)
                      if ev.get("status") != "cancelled" and (include_coach or not is_coach_event(ev))]
        except Exception as e:
            print(f"Google Agenda ({cal_id}) :", explain_error(e))
    return [_to_simple(ev) for ev in items]


def coach_events(start, end, week=None):
    filters = ["coach=1"] + ([f"semaine={week}"] if week else [])
    return [ev for ev in _raw_events(_service(), start, end, filters) if is_coach_event(ev)]


def coach_week_text(now):
    """Séances du coach de la semaine en cours (pour /agenda et /imprevu)."""
    monday = (now - timedelta(days=now.weekday())).replace(hour=0, minute=0, second=0, microsecond=0)
    events = coach_events(monday, monday + timedelta(days=7))
    if not events:
        return "Aucune séance du coach dans ton agenda cette semaine."
    lines = []
    for ev in events:
        e = _to_simple(ev)
        d = e["debut"]
        if e["journee"]:
            lines.append(f"- {DAYS[d.weekday()]} {d:%d/%m} : {e['titre']}")
        else:
            minutes = round((e["fin"] - d).total_seconds() / 60)
            lines.append(f"- {DAYS[d.weekday()]} {d:%d/%m} {d:%H:%M} ({minutes} min) : {e['titre']}")
    return "Séances du coach cette semaine :\n" + "\n".join(lines)


# ---------------------------------------------------------------- écriture
def _delete(service, ev):
    if not is_coach_event(ev):  # garde-fou : jamais un événement qui n'est pas au coach
        raise PermissionError(f"refus de supprimer « {ev.get('summary')} » : pas un événement du coach")
    service.events().delete(calendarId=config.GCAL_ID, eventId=ev["id"]).execute()


def _create(service, seance, week):
    debut = datetime.fromisoformat(f"{seance['jour']}T{seance['debut']}")
    fin = debut + timedelta(minutes=seance["duree_min"])
    body = {
        "summary": EMOJI[seance["sport"]] + seance["titre"],
        "description": (seance.get("detail") or "") + "\n\n(séance créée par le coach)",
        "start": {"dateTime": debut.isoformat(), "timeZone": config.TIMEZONE},
        "end": {"dateTime": fin.isoformat(), "timeZone": config.TIMEZONE},
        "extendedProperties": {"private": {"coach": "1", "semaine": week}},
    }
    return service.events().insert(calendarId=config.GCAL_ID, body=body).execute()


def replace_week(sessions, week, monday):
    """Supprime les séances du coach de cette semaine, puis crée les nouvelles. Renvoie le nombre créé."""
    service = _service()
    old = _raw_events(service, monday - timedelta(days=1), monday + timedelta(days=8),
                      ["coach=1", f"semaine={week}"])
    for ev in old:
        if is_coach_event(ev):
            _delete(service, ev)
    for s in sessions:
        _create(service, s, week)
    return len(sessions)


# ---------------------------------------------------------------- extraction du plan (logique pure)
def _norm_sport(value):
    v = str(value or "").strip().lower()
    return {"vélo": "velo", "cyclisme": "velo", "run": "course", "muscu": "salle"}.get(v, v)


def parse_sessions(raw, monday):
    """Texte renvoyé par le LLM → liste de séances valides de la semaine qui commence `monday`.

    Tolère les balises ```json, ignore toute entrée invalide (jour hors semaine, heure
    impossible, durée absurde, sport inconnu, titre vide...)."""
    text = re.sub(r"```(?:json)?", "", raw or "")
    a, b = text.find("["), text.rfind("]")
    if a < 0 or b < a:
        return []
    try:
        data = json.loads(text[a:b + 1])
    except json.JSONDecodeError:
        return []
    if not isinstance(data, list):
        return []
    first = monday.date() if isinstance(monday, datetime) else monday
    out = []
    for item in data:
        if not isinstance(item, dict):
            continue
        try:
            jour = date.fromisoformat(str(item["jour"]))
            if not first <= jour <= first + timedelta(days=6):
                continue
            if not re.fullmatch(r"\d{1,2}:\d{2}", str(item["debut"])):
                continue
            h, m = map(int, str(item["debut"]).split(":"))
            if not (0 <= h <= 23 and 0 <= m <= 59):
                continue
            duree = item["duree_min"]
            if isinstance(duree, bool) or not isinstance(duree, (int, float)) or duree != int(duree):
                continue
            duree = int(duree)
            if not 5 <= duree <= 600:
                continue
            sport = _norm_sport(item["sport"])
            titre = item["titre"]
            detail = item.get("detail", "")
            if sport not in SPORTS or not isinstance(titre, str) or not titre.strip() or not isinstance(detail, str):
                continue
        except (KeyError, ValueError, TypeError):
            continue
        out.append({"jour": jour.isoformat(), "debut": f"{h:02d}:{m:02d}", "duree_min": duree,
                    "sport": sport, "titre": titre.strip()[:100], "detail": detail.strip()})
    return out


# ---------------------------------------------------------------- erreurs lisibles
def explain_error(e):
    """Message clair pour Telegram (agenda non partagé, mauvais ID, quota...)."""
    status = getattr(getattr(e, "resp", None), "status", None)
    detail = str(e)
    if isinstance(e, FileNotFoundError):
        return f"Agenda : clé du compte de service introuvable ({config.GCAL_SERVICE_ACCOUNT_FILE.name})."
    if isinstance(e, ImportError):
        return "Agenda : bibliothèques Google absentes, lance pip install -r requirements.txt."
    if status == 404:
        return "Agenda introuvable : vérifie GCAL_ID et que l'agenda est partagé avec le compte de service."
    if status == 403 and ("rateLimit" in detail or "quota" in detail.lower()):
        return "Agenda : quota Google dépassé, je réessaierai plus tard."
    if status == 403:
        return "Agenda : accès refusé. Partage l'agenda avec le compte de service, droit « Modifier les événements »."
    if status == 401:
        return "Agenda : clé du compte de service refusée (révoquée ou invalide)."
    return f"Agenda : erreur {type(e).__name__} ({detail[:150]})."
