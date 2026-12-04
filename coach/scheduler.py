"""Messages programmés : lit data/messages_programmes.csv.

Colonnes : jours ; heure ; type ; consigne ; actif
- jours : lun,mar,mer,jeu,ven,sam,dim séparés par des virgules, ou « tous »
- heure : HH:MM
- type  : motivation (style Goggins) | rappel (court et neutre) | texte (envoyé tel quel)
- consigne : ce que le message doit faire (ou le texte exact si type = texte)
- actif : oui / non
"""
import csv
from datetime import datetime, timedelta

from . import config

DAYS = ["lun", "mar", "mer", "jeu", "ven", "sam", "dim"]


def load_rows():
    if not config.MESSAGES_CSV.exists():
        return []
    with config.MESSAGES_CSV.open(encoding="utf-8") as f:
        return [r for r in csv.DictReader(f, delimiter=";") if (r.get("actif") or "oui").strip().lower() == "oui"]


def due(last: datetime, now: datetime):
    """Lignes dont l'heure est tombée entre le dernier passage et maintenant (max 1 jour en arrière)."""
    last = max(last, now - timedelta(days=1))
    out = []
    day = last.date()
    while day <= now.date():
        for row in load_rows():
            days = row["jours"].strip().lower()
            if days != "tous" and DAYS[day.weekday()] not in [d.strip() for d in days.split(",")]:
                continue
            h, m = map(int, row["heure"].strip().split(":"))
            when = datetime.combine(day, datetime.min.time()).replace(hour=h, minute=m)
            if last < when <= now:
                out.append(row)
        day += timedelta(days=1)
    return out
