"""Lecture de l'agenda via l'adresse secrète iCal de Google Agenda (lecture seule).

Google Agenda → Paramètres → ton agenda → « Adresse secrète au format iCal ».
Ne partage jamais cette adresse : elle donne accès à tout ton agenda.
"""
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import requests

from . import config


def events_between(start: datetime, end: datetime):
    if not config.CALENDAR_ICS_URL:
        return []
    import icalendar
    import recurring_ical_events

    r = requests.get(config.CALENDAR_ICS_URL, timeout=30)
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
        out.append({"debut": s, "fin": e, "titre": str(ev.get("SUMMARY", "")), "journee": all_day})
    return sorted(out, key=lambda x: str(x["debut"]))


def next_week_text(today: datetime):
    """Agenda du lundi au dimanche suivants, en texte lisible pour le LLM."""
    monday = (today + timedelta(days=(7 - today.weekday()) % 7 or 7)).replace(hour=0, minute=0, second=0, microsecond=0)
    events = events_between(monday, monday + timedelta(days=7))
    if not events:
        return "(agenda non configuré ou vide)"
    days = ["lun", "mar", "mer", "jeu", "ven", "sam", "dim"]
    lines = []
    for ev in events:
        d = ev["debut"]
        if ev["journee"]:
            lines.append(f"- {days[d.weekday()]} {d:%d/%m} (journée) : {ev['titre']}")
        else:
            lines.append(f"- {days[d.weekday()]} {d:%d/%m} {d:%H:%M}-{ev['fin']:%H:%M} : {ev['titre']}")
    return "\n".join(lines)
