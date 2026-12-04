"""Graphiques de progression (PNG envoyés sur Telegram)."""
from datetime import datetime

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

from . import config, state  # noqa: E402


def _save(fig, name):
    path = config.CHARTS / f"{name}.png"
    fig.tight_layout()
    fig.savefig(path, dpi=130)
    plt.close(fig)
    return path


def weekly_load(weekly):
    """Heures et charge sRPE par semaine (+ kJ en ligne quand il y en a)."""
    if not weekly:
        return None
    labels = [w["semaine"][-3:] for w in weekly]
    fig, ax = plt.subplots(figsize=(8, 4))
    ax.bar(labels, [w["srpe"] for w in weekly], color="#4C78A8", label="Charge sRPE")
    ax.set_ylabel("Charge sRPE (RPE × min)")
    ax2 = ax.twinx()
    ax2.plot(labels, [w["heures"] for w in weekly], color="#F58518", marker="o", label="Heures")
    ax2.set_ylabel("Heures")
    ax.set_title("Charge d'entraînement par semaine")
    fig.legend(loc="upper left", bbox_to_anchor=(0.08, 0.92))
    return _save(fig, "charge_hebdo")


def efficiency(activities):
    """Watts ÷ FC sur les séances home trainer avec puissance : plus c'est haut, mieux c'est."""
    pts = [(datetime.fromisoformat(a["start"].replace("Z", "")), a["metrics"]["efficacite"])
           for a in activities.values() if a.get("metrics", {}).get("efficacite")]
    if len(pts) < 2:
        return None
    pts.sort()
    fig, ax = plt.subplots(figsize=(8, 4))
    ax.plot([p[0] for p in pts], [p[1] for p in pts], marker="o", color="#54A24B")
    ax.set_title("Efficacité (watts par battement) — séances avec puissance")
    ax.set_ylabel("W / bpm")
    fig.autofmt_xdate()
    return _save(fig, "efficacite")


def intensity_split(weekly):
    """Minutes au-dessus du SV1 par semaine : vérifie la dose d'intensité."""
    if not weekly:
        return None
    fig, ax = plt.subplots(figsize=(8, 3.5))
    ax.bar([w["semaine"][-3:] for w in weekly], [w["min_sup_sv1"] for w in weekly], color="#E45756")
    ax.set_title("Minutes au-dessus du SV1 par semaine (FC)")
    ax.set_ylabel("minutes")
    return _save(fig, "intensite")


def resting_hr():
    logs = state.read_logs("fcrepos")
    if len(logs) < 3:
        return None
    fig, ax = plt.subplots(figsize=(8, 3.5))
    ax.plot([datetime.fromisoformat(l["ts"]) for l in logs], [float(l["valeur"]) for l in logs],
            marker="o", color="#B279A2")
    ax.set_title("FC au réveil")
    ax.set_ylabel("bpm")
    fig.autofmt_xdate()
    return _save(fig, "fc_repos")


def all_charts(activities, weekly):
    return [p for p in (weekly_load(weekly), intensity_split(weekly), efficiency(activities), resting_hr()) if p]
