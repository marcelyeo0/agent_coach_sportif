"""Lecture de l'agenda (tout en lecture seule ici ; l'écriture des séances est dans gcal.py).

Sources fusionnées et triées par heure :
1. Google Agenda via le compte de service (GCAL_ID + GCAL_READ_IDS, voir gcal.py),
   ou, s'il n'est pas configuré, l'adresse secrète iCal (CALENDAR_ICS_URL) ;
2. les flux iCal supplémentaires (EXTRA_ICS_URLS), par exemple l'emploi du temps ADE de l'école.
   Leurs titres sont nettoyés (« **ZZ2 - C++ - CM » → « C++ - CM ») et les examens sont repérés.

Ne partage jamais une adresse iCal secrète : elle donne accès à tout l'agenda.
"""
import re
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import requests

from . import config, gcal

DAYS = ["lun", "mar", "mer", "jeu", "ven", "sam", "dim"]


def clean_title(title):
    """Titre ADE → titre lisible : enlève les * du début et le préfixe « ZZ2 - »."""
    t = re.sub(r"^\s*\*+\s*", "", str(title or ""))
    t = re.sub(r"^ZZ\d\s*-\s*", "", t)
    return re.sub(r"\s+", " ", t).strip()


def is_exam(title):
    return "examen" in str(title or "").lower()


def _sort_key(ev):
    d = ev["debut"]
    if isinstance(d, datetime):
        return d.replace(tzinfo=None)
    return datetime.combine(d, datetime.min.time())


def _ics_events(url, start, end, clean=False):
    import icalendar
    import recurring_ical_events

    r = requests.get(url, timeout=30)
    r.raise_for_status()
    cal = icalendar.Calendar.from_ical(r.content)
    tz = ZoneInfo(config.TIMEZONE)
    out = []
    for ev in recurring_ical_events.of(cal).between(start, end):
        s, e = ev.get("DTSTART").dt, ev.get("DTEND").dt if ev.get("DTEND") else None
        all_day = not isinstance(s, datetime)
        if not all_day:
            s = s.astimezone(tz) if s.tzinfo else s.replace(tzinfo=tz)
            e = (e.astimezone(tz) if e and e.tzinfo else e) if e else s
        titre = str(ev.get("SUMMARY", ""))
        if clean:
            titre = clean_title(titre)
        out.append({"debut": s, "fin": e, "titre": titre, "journee": all_day, "examen": is_exam(titre)})
    return out


def events_between(start: datetime, end: datetime):
    events = []
    base_ok = False
    if gcal.configured():
        try:
            events = gcal.events_between(start, end)
            base_ok = True
        except Exception as e:  # API en panne ou mal configurée : on tente l'iCal
            print("Google Agenda (API) :", type(e).__name__, e, "-> repli sur l'adresse iCal")
    if not base_ok and config.CALENDAR_ICS_URL:
        try:
            events = _ics_events(config.CALENDAR_ICS_URL, start, end)
        except Exception as e:
            print("Agenda iCal :", type(e).__name__, e)
    for ev in events:
        ev.setdefault("examen", is_exam(ev["titre"]))
    for url in config.EXTRA_ICS_URLS:
        try:
            events += _ics_events(url, start, end, clean=True)
        except Exception as e:  # emploi du temps indisponible : on continue sans
            print("Flux iCal supplémentaire :", type(e).__name__, e)
    return sorted(events, key=_sort_key)


def next_monday(today: datetime):
    """Lundi suivant à 0h (si on est lundi : le lundi d'après)."""
    return (today + timedelta(days=(7 - today.weekday()) % 7 or 7)).replace(hour=0, minute=0, second=0, microsecond=0)


def _line(ev):
    d = ev["debut"]
    flag = "⚠️ EXAMEN · " if ev.get("examen") else ""
    if ev["journee"]:
        return f"- {DAYS[d.weekday()]} {d:%d/%m} (journée) : {flag}{ev['titre']}"
    return f"- {DAYS[d.weekday()]} {d:%d/%m} {d:%H:%M}-{ev['fin']:%H:%M} : {flag}{ev['titre']}"


def next_week_text(today: datetime):
    """Agenda du lundi au dimanche suivants, en texte lisible pour le LLM."""
    monday = next_monday(today)
    events = events_between(monday, monday + timedelta(days=7))
    if not events:
        return "(agenda non configuré ou vide)"
    return "\n".join(_line(ev) for ev in events)


def upcoming_exams_text(now: datetime, days=21):
    """Examens des `days` prochains jours (pour les check-ins et les réponses), ou chaîne vide."""
    try:
        events = events_between(now, now + timedelta(days=days))
    except Exception as e:
        print("Examens :", type(e).__name__, e)
        return ""
    exams = [ev for ev in events if ev.get("examen")]
    return "\n".join(_line(ev) for ev in exams)
