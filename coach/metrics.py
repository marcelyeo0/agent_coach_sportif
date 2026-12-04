"""Calculs d'entraînement : charge, zones, efficacité, découplage, alertes.

Tout est calculé ici en Python (pas par le LLM) pour que les chiffres soient justes.
Le LLM ne fait que les expliquer et en tirer un plan.
"""
from collections import defaultdict
from datetime import datetime, timedelta

from . import config

# Zones FC vélo (Friel, en % de la FC seuil)
HR_ZONES = [("Z1", 0, 0.81), ("Z2", 0.81, 0.89), ("SV1", 0.89, 0.935),
            ("Seuil", 0.935, 1.0), ("Z5", 1.0, 9)]
# RPE estimé par zone, utilisé quand Marcel n'a pas donné son ressenti
ZONE_RPE = {"Z1": 2, "Z2": 3, "SV1": 5, "Seuil": 7, "Z5": 9}


def _np(watts):
    """Puissance normalisée (moyenne glissante 30 s, puissance 4)."""
    if len(watts) < 30:
        return None
    window, total, rolling = 30, sum(watts[:30]), []
    rolling.append(total / window)
    for i in range(30, len(watts)):
        total += watts[i] - watts[i - 30]
        rolling.append(total / window)
    return (sum(x ** 4 for x in rolling) / len(rolling)) ** 0.25


def _zone(hr, lthr):
    ratio = hr / lthr
    for name, lo, hi in HR_ZONES:
        if lo <= ratio < hi:
            return name
    return "Z5"


def activity_metrics(act, streams):
    """Métriques d'une activité à partir du résumé Strava et des streams (si dispo)."""
    lthr = config.LTHR
    hr = streams.get("heartrate") or []
    w = streams.get("watts") or []
    t = streams.get("time") or []
    cad = streams.get("cadence") or []
    out = {"minutes": round(act.get("moving_time", 0) / 60, 1)}

    if hr:
        zones = defaultdict(int)
        for x in hr:
            if x:
                zones[_zone(x, lthr)] += 1
        total = sum(zones.values()) or 1
        mins = out["minutes"]
        out["zones_min"] = {z: round(mins * zones[z] / total, 1) for z, _, _ in HR_ZONES}
        out["rpe_estime"] = round(sum(ZONE_RPE[z] * out["zones_min"][z] for z in ZONE_RPE) / max(mins, 1), 1)

    if w and any(w):
        out["np"] = round(_np(w) or 0)
        out["if"] = round(out["np"] / config.FTP, 2) if out["np"] else None
        if not act.get("kilojoules"):
            # 1 W pendant 1 s = 1 J ; on suppose 1 échantillon par seconde
            out["kj_calc"] = round(sum(x or 0 for x in w) / 1000)

    steady = out.get("np") and out["np"] <= 0.85 * config.FTP and (
        out["np"] / max(1, sum(w) / len(w)) < 1.1)  # sortie régulière (pas de fractionné)
    if steady and hr and len(hr) == len(w) and len(w) > 2700:  # ≥ 45 min
        half = len(w) // 2
        def ef(ws, hs):
            pairs = [(a, b) for a, b in zip(ws, hs) if a and b]
            return (sum(a for a, _ in pairs) / len(pairs)) / (sum(b for _, b in pairs) / len(pairs)) if pairs else None
        ef1, ef2 = ef(w[:half], hr[:half]), ef(w[half:], hr[half:])
        if ef1 and ef2:
            out["decouplage_pct"] = round((ef1 - ef2) / ef1 * 100, 1)
            out["efficacite"] = round((ef1 + ef2) / 2, 3)

    if cad:
        pedaling = [c for c in cad if c and c > 20]
        if pedaling:
            out["cadence_moy"] = round(sum(pedaling) / len(pedaling))
            out["pct_cadence_sous_75"] = round(100 * sum(1 for c in pedaling if c < 75) / len(pedaling))
    return out


# ---------------------------------------------------------------- hebdo
def week_key(dt):
    y, w, _ = dt.isocalendar()
    return f"{y}-S{w:02d}"


def _parse(ts):
    return datetime.fromisoformat(ts.replace("Z", ""))


def weekly_summary(activities, logs, weeks=8):
    """Une ligne par semaine ISO : heures, kJ, charge sRPE, minutes > SV1, nb de séances."""
    rpe_by_act = {str(l["activity_id"]): l["rpe"] for l in logs if l["type"] == "rpe" and l.get("activity_id")}
    since = config.now() - timedelta(weeks=weeks)
    table = defaultdict(lambda: {"heures": 0.0, "kj": 0, "srpe": 0, "min_sup_sv1": 0.0,
                                 "seances": 0, "course_km": 0.0})
    for a in activities.values():
        start = _parse(a["start"])
        if start < since:
            continue
        row = table[week_key(start)]
        m = a.get("metrics", {})
        minutes = a["moving_s"] / 60
        row["heures"] += minutes / 60
        row["kj"] += a.get("kj") or m.get("kj_calc") or 0
        rpe = rpe_by_act.get(str(a["id"])) or m.get("rpe_estime") or 3
        row["srpe"] += rpe * minutes
        z = m.get("zones_min", {})
        row["min_sup_sv1"] += z.get("SV1", 0) + z.get("Seuil", 0) + z.get("Z5", 0)
        row["seances"] += 1
        if (a.get("sport") or "").endswith("Run"):
            row["course_km"] += a["distance_m"] / 1000
    out = []
    for k in sorted(table):
        r = table[k]
        out.append({"semaine": k, "heures": round(r["heures"], 1), "kj": round(r["kj"]),
                    "srpe": round(r["srpe"]), "min_sup_sv1": round(r["min_sup_sv1"]),
                    "seances": r["seances"], "course_km": round(r["course_km"], 1)})
    return out


# ---------------------------------------------------------------- alertes
def flags(activities, logs, weekly):
    """Règles de la base de connaissances (section 5), calculées sur les données."""
    msgs = []
    recent = sorted(activities.values(), key=lambda a: a["start"])[-3:]
    for a in recent:
        m = a.get("metrics", {})
        if m.get("decouplage_pct") is not None and m["decouplage_pct"] > 5:
            msgs.append(f"Découplage de {m['decouplage_pct']} % sur « {a['name']} » ({a['start'][:10]}) : fatigue ou cible trop haute.")
        if m.get("pct_cadence_sous_75", 0) > 25 and a.get("trainer"):
            msgs.append(f"Cadence < 75 rpm sur {m['pct_cadence_sous_75']} % de « {a['name']} » : attention à la spirale ERG.")
    if len(weekly) >= 2:
        last, prev = weekly[-1], weekly[-2]
        if prev["srpe"] and last["srpe"] > prev["srpe"] * 1.3:
            msgs.append(f"Charge sRPE +{round((last['srpe'] / prev['srpe'] - 1) * 100)} % vs semaine précédente : hausse brutale.")
    if len(weekly) >= 5:
        four = sum(w["srpe"] for w in weekly[-4:])
        four_prev = sum(w["srpe"] for w in weekly[-8:-4]) if len(weekly) >= 8 else None
        if four_prev:
            msgs.append(f"Charge 4 semaines : {four} vs {four_prev} les 4 d'avant ({round((four / four_prev - 1) * 100):+d} %). Cible : +5 à +10 %/mois.")
    if weekly and weekly[-1]["heures"] == 0:
        msgs.append("Semaine à zéro : la régularité prime sur tout le reste.")
    return msgs
