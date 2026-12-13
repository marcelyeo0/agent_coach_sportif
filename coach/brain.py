"""Le « cerveau » : assemble le contexte (base de connaissances + données) et interroge le LLM."""
import json
from datetime import datetime, timedelta

from . import calendar_ics, config, heart, llm, metrics, state

PERSONA = """Tu es le coach d'endurance personnel de Marcel, sur Telegram : vélo en priorité,
course à pied, salle de sport, et à terme triathlon.
Tu t'appuies UNIQUEMENT sur la base de connaissances ci-dessous et sur les données fournies.
Pour la course à pied, tu suis la section « Course à pied » de la base de connaissances
(volume, limite de FC, progression, règles de priorité avec le vélo).
Règles :
- Réponds en français, de façon directe, honnête et concrète. Pas de flatterie, pas de réassurance creuse.
- Donne des chiffres précis (watts, FC, durées, séries) tirés de la base de connaissances.
- N'invente jamais une donnée : si une info manque, dis-le et demande-la.
- Messages courts adaptés à Telegram : listes simples, pas de tableaux larges, pas de Markdown complexe.
- N'invente aucune course, aucune séance ni aucun objectif chiffré absent de la base de connaissances.
- Agenda : tu ne modifies jamais toi-même l'agenda de Marcel ; tu proposes, il décide.
- Examens (repérés « ⚠️ EXAMEN » dans l'agenda) : pas de séance dure la veille ni le jour d'un examen ;
  la semaine d'examens, réduis le volume et propose des créneaux de révision.
- Sécurité : fièvre, douleur vive, malaise, maux de tête violents ou persistants → repos et médecin.
"""

GOGGINS = """Tu envoies un message de recadrage à Marcel, façon David Goggins : direct, exigeant,
sans excuses, mais jamais humiliant ni méprisant — tu es dur parce que tu crois en lui.
Structure (3 à 5 phrases max) :
1. Demande ce qu'il fait là, maintenant (et s'il est en train de scroller).
2. Demande s'il a fait ce qu'il avait prévu aujourd'hui.
3. Rappelle UN objectif concret de la base de connaissances (section 11 ou objectifs sportifs).
4. Propose UNE action de 10 à 25 minutes tirée de la liste PROJETS ET TÂCHES (tâche non cochée,
   priorité P1 d'abord, adaptée à l'heure : pas de grosse tâche après 22h, à ce moment-là pousse vers le coucher).
   Si un exam approche (agenda ou messages), propose de la révision en priorité.
Termine par une question courte."""


def knowledge():
    text = config.KNOWLEDGE_FILE.read_text(encoding="utf-8")
    projets = config.ROOT / "knowledge" / "projets.md"
    if projets.exists():
        text += "\n\n# PROJETS ET TÂCHES (tâches cochées [x] = faites)\n" + projets.read_text(encoding="utf-8")
    return text[: config.KNOWLEDGE_MAX_CHARS]


def data_context(days=28):
    acts = state.load_activities()
    since = config.now() - timedelta(days=days)
    recent = [a for a in acts.values() if datetime.fromisoformat(a["start"].replace("Z", "")) >= since]
    recent.sort(key=lambda a: a["start"])
    logs = state.read_logs(since=since)
    weekly = metrics.weekly_summary(acts, state.read_logs(), weeks=8)
    lines = ["## Activités des 4 dernières semaines"]
    for a in recent:
        m = a.get("metrics", {})
        lines.append(
            f"- {a['start'][:16]} {a['sport']} « {a['name']} » {round(a['moving_s'] / 60)} min, "
            f"FC moy {a.get('avg_hr')}, W moy {a.get('avg_w')}, NP {m.get('np')}, "
            f"zones {m.get('zones_min')}, découplage {m.get('decouplage_pct')}, cadence {m.get('cadence_moy')}")
    lines.append("\n## Résumé hebdomadaire")
    lines += [json.dumps(w, ensure_ascii=False) for w in weekly]
    lines.append("\n## Alertes calculées")
    lines += ["- " + f for f in metrics.flags(acts, logs, weekly) + heart.alerts()] or ["- aucune"]
    lines.append("\n## FC repos / sommeil / VFC")
    lines += heart.summary() or ["(pas de mesure)"]
    lines.append("\n## Ce que Marcel a déclaré (RPE, imprévus, salle, messages)")
    for l in logs[-40:]:
        payload = {k: v for k, v in l.items() if k not in ("ts", "type")}
        lines.append(f"- {l['ts'][:16]} [{l['type']}] {payload}")
    exams = calendar_ics.upcoming_exams_text(config.now())
    lines.append("\n## Examens des 3 prochaines semaines (emploi du temps)")
    lines.append(exams or "(aucun examen repéré)")
    return "\n".join(lines)


def _system(extra=""):
    return f"{PERSONA}\n{extra}\n\n# BASE DE CONNAISSANCES\n{knowledge()}"


def reply(user_text):
    """Réponse à un message libre (question, imprévu, réponse à un check-in...)."""
    now = config.now()
    messages = [{"role": "system", "content": _system(
        f"Date et heure : {now:%A %d/%m/%Y %H:%M}.\n\n# DONNÉES\n{data_context()}")}]
    messages += state.load_history()[-12:]
    messages.append({"role": "user", "content": user_text})
    answer = llm.chat(messages)
    state.append_history("user", user_text)
    state.append_history("assistant", answer)
    return answer


def weekly_plan():
    """Plan exact de la semaine suivante (vélo + course à pied + salle jambes le vendredi)."""
    now = config.now()
    agenda = calendar_ics.next_week_text(now)
    instructions = f"""Nous sommes le {now:%A %d/%m/%Y}. Prépare le plan EXACT de la semaine qui commence lundi prochain.
1. Situe la semaine dans le plan d'hiver (section 4 : phase, numéro de semaine, allègement éventuel).
2. Applique les règles d'ajustement (section 5) aux données et alertes : dis en 2 lignes ce que tu en conclus.
3. Pour chaque jour (lun → dim) : créneau horaire choisi en fonction de l'agenda ci-dessous et des contraintes
   (section 1), séance précise (échauffement, blocs avec watts ET FC, récup, durée totale, cadence),
   ou « repos ». Salle JAMBES le vendredi (exercices, séries, charges ou consignes de charge).
   Course à pied : place les sorties prévues par la base de connaissances (section 9, « Plan course »),
   avec leur durée, la limite de FC et les consignes qui y figurent ; respecte la progression maximale
   de la section 9 et rappelle qu'une course remplace une Z2 vélo, elle ne s'ajoute pas.
   N'ajoute aucune course ni aucun objectif chiffré qui ne figure pas dans la base de connaissances.
   Rappelle la règle : en cas de fatigue, on coupe la course en premier.
   Les lignes « ⚠️ EXAMEN » de l'agenda sont prioritaires : aucune séance dure la veille ni le jour même,
   et une semaine d'examens est une semaine allégée.
   Pour chaque séance, donne une heure de début et une durée précises (elles iront dans l'agenda).
4. Nutrition : 2 rappels concrets pour la semaine.
5. Une seule priorité de la semaine, en une phrase.

# AGENDA DE LA SEMAINE PROCHAINE
{agenda}

# DONNÉES
{data_context()}"""
    plan = llm.chat([{"role": "system", "content": _system()},
                     {"role": "user", "content": instructions}], max_tokens=8000,
                    model=config.LLM_MODEL_PLAN)
    state.add_log("plan", semaine=metrics.week_key(now + timedelta(days=1)), texte=plan)
    state.append_history("assistant", "[Plan de la semaine envoyé]\n" + plan)
    return plan


def activity_feedback(activity):
    """Court retour automatique après une nouvelle activité Strava."""
    prompt = f"""Nouvelle activité de Marcel :
{json.dumps(activity, ensure_ascii=False, default=str)}
En 4 à 6 lignes : ce qu'elle vaut dans le plan (quelle séance elle remplace ou complète),
ce que disent la FC, les watts, la cadence et le découplage (pour une course à pied : durée, allure, FC
par rapport aux limites de la section 9), et une consigne pour la prochaine séance.
Termine en demandant son RPE (1 à 10) : il répondra avec /rpe N."""
    return llm.chat([{"role": "system", "content": _system(f"# DONNÉES\n{data_context(14)}")},
                     {"role": "user", "content": prompt}], max_tokens=1500)


def checkin(row):
    """Message programmé (table data/messages_programmes.csv)."""
    now = config.now()
    kind = row.get("type", "motivation")
    consigne = row.get("consigne") or ""
    style = GOGGINS if kind == "motivation" else "Message de rappel court et concret (2-3 phrases)."
    exams = calendar_ics.upcoming_exams_text(now)
    contexte = f"\nExamens à venir :\n{exams}" if exams else ""
    msg = llm.chat([{"role": "system", "content": _system(style)},
                    {"role": "user", "content": f"Il est {now:%A %H:%M}. Consigne de ce créneau : {consigne}{contexte}"}],
                   temperature=0.8, max_tokens=1000)
    state.append_history("assistant", msg)
    return msg


SESSIONS_PROMPT = """Extrait toutes les séances d'entraînement datées du plan ci-dessous (pas les jours de repos).
Semaine du {lundi} (lundi) au {dimanche} (dimanche).
Réponds UNIQUEMENT avec un tableau JSON strict, sans texte autour, au format :
[{{"jour": "YYYY-MM-DD", "debut": "HH:MM", "duree_min": 60, "sport": "velo|course|salle|autre",
  "titre": "titre court", "detail": "contenu de la séance (blocs, watts, FC, séries...)"}}]
Si une heure de début n'est pas précisée, choisis 18:00. N'invente aucune séance absente du plan.

PLAN :
{plan}"""


def extract_sessions(plan, monday):
    """Appel séparé au LLM : plan en texte → séances en JSON, validées en Python (gcal.parse_sessions)."""
    from . import gcal
    prompt = SESSIONS_PROMPT.format(lundi=f"{monday:%Y-%m-%d}",
                                    dimanche=f"{monday + timedelta(days=6):%Y-%m-%d}", plan=plan)
    raw = llm.chat([{"role": "user", "content": prompt}], temperature=0, max_tokens=3000)
    return gcal.parse_sessions(raw, monday)
