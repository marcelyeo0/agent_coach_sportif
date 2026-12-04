"""Module FC repos / VFC / sommeil.

Aujourd'hui : saisie manuelle via Telegram (/fcrepos, /sommeil, /vfc).
Plus tard : brancher une montre en écrivant une classe qui implémente WatchSource.fetch()
et en l'appelant dans import_from_watch(). Les règles d'alerte ne changent pas.
"""
from datetime import datetime, timedelta
from statistics import mean, pstdev

from . import config, state


class WatchSource:
    """Interface pour une future montre (Garmin, Fitbit, Polar, export CSV...).

    fetch() doit renvoyer une liste de dicts : {"date": "YYYY-MM-DD", "fcrepos": int|None,
    "vfc": float|None, "sommeil_h": float|None}
    """

    def fetch(self, since: datetime):
        raise NotImplementedError


def import_from_watch(source: WatchSource, days=14):
    """À appeler dans tick() quand une montre sera branchée."""
    known = {(l["type"], l.get("date")) for l in state.read_logs()}
    for row in source.fetch(config.now() - timedelta(days=days)):
        for key, kind in (("fcrepos", "fcrepos"), ("vfc", "vfc"), ("sommeil_h", "sommeil")):
            if row.get(key) is not None and (kind, row["date"]) not in known:
                state.add_log(kind, valeur=row[key], date=row["date"], source="montre")


def _series(kind, days):
    since = config.now() - timedelta(days=days)
    return [(datetime.fromisoformat(l["ts"]), float(l["valeur"])) for l in state.read_logs(kind, since)]


def alerts():
    out = []
    rhr = _series("fcrepos", 10)
    if len(rhr) >= 4:
        base = mean(v for _, v in rhr[:-2])
        last2 = [v for _, v in rhr[-2:]]
        if all(v >= base + 5 for v in last2):
            out.append(f"FC au réveil {last2} vs référence {base:.0f} : +5 bpm deux jours de suite → récupération.")
    sleep = _series("sommeil", 3)
    if len(sleep) >= 2 and all(v < 6.5 for _, v in sleep[-2:]):
        out.append("Moins de 6h30 de sommeil deux nuits de suite → pas de séance dure demain.")
    hrv = _series("vfc", 10)
    if len(hrv) >= 5:
        vals = [v for _, v in hrv[:-1]]
        if hrv[-1][1] < mean(vals) - pstdev(vals):
            out.append(f"VFC basse ({hrv[-1][1]:.0f} vs moyenne {mean(vals):.0f}) → séance facile.")
    return out


def summary(days=14):
    lines = []
    for kind, label in (("fcrepos", "FC repos"), ("sommeil", "Sommeil (h)"), ("vfc", "VFC")):
        s = _series(kind, days)
        if s:
            lines.append(f"{label} : dernière {s[-1][1]:g}, moyenne {days} j {mean(v for _, v in s):.1f} ({len(s)} mesures)")
    return lines
