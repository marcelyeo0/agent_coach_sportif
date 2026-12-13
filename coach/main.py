"""Point d'entrée.

  python -m coach tick          → à lancer toutes les 5 minutes (tâche planifiée / cron)
  python -m coach plan          → génère et envoie le plan de la semaine tout de suite
  python -m coach graphs        → envoie les graphiques
  python -m coach strava-auth   → configuration Strava (une seule fois)
  python -m coach chat-id       → affiche ton chat_id Telegram (une seule fois)
  python -m coach test          → envoie un message de test
  python -m coach llm-test      → vérifie la connexion au modèle de langage (principal + secours)
  python -m coach gcal-test     → vérifie Google Agenda (lecture, création puis suppression d'un test)
"""
import sys
import traceback
from datetime import datetime, timedelta

from . import brain, calendar_ics, charts, config, gcal, heart, metrics, projects, scheduler, state, strava
from . import telegram_api as tg

HELP = """Commandes :
/plan — plan de la semaine prochaine
/semaine — bilan de la semaine en cours
/graphs — graphiques de progression
/rpe 7 — ressenti (1-10) de ta dernière activité
/fcrepos 52 — FC au réveil
/sommeil 7.5 — heures de sommeil
/vfc 65 — VFC (quand tu auras la montre)
/salle squat 3x6 60kg, rdl 3x8 65kg — noter ta séance de salle
/imprevu texte — un imprévu, je te propose comment adapter
/agenda — mes séances de la semaine dans ton agenda
/projets — ta liste de tâches · /projet SAE : texte — ajouter · /fait 3 — cocher
/next — je te propose quoi faire maintenant
Sinon écris-moi normalement."""


def _number(arg):
    return float(arg.replace(",", "."))


def handle_message(text):
    text = text.strip()
    cmd, _, arg = text.partition(" ")
    cmd = cmd.lower().split("@")[0]
    try:
        if cmd in ("/start", "/aide", "/help"):
            return HELP
        if cmd == "/rpe":
            acts = state.load_activities()
            last = max(acts.values(), key=lambda a: a["start"]) if acts else None
            state.add_log("rpe", rpe=_number(arg), activity_id=last["id"] if last else None)
            return f"RPE {arg} noté pour « {last['name']} »." if last else f"RPE {arg} noté."
        if cmd == "/fcrepos":
            state.add_log("fcrepos", valeur=_number(arg))
            alerts = heart.alerts()
            return "Noté." + ("\n⚠️ " + "\n⚠️ ".join(alerts) if alerts else "")
        if cmd == "/sommeil":
            state.add_log("sommeil", valeur=_number(arg))
            return "Noté."
        if cmd == "/vfc":
            state.add_log("vfc", valeur=_number(arg))
            return "Noté."
        if cmd == "/salle":
            state.add_log("salle", detail=arg)
            return "Séance de salle notée. Je m'en servirai pour les charges de vendredi prochain."
        if cmd == "/plan":
            plan = brain.weekly_plan()
            tg.send_message(plan)
            push_plan_to_calendar(plan)
            return None
        if cmd == "/agenda":
            if not gcal.configured():
                return "Google Agenda n'est pas configuré (GCAL_ID + clé du compte de service)."
            try:
                return gcal.coach_week_text(config.now())
            except Exception as e:
                traceback.print_exc()
                return gcal.explain_error(e)
        if cmd == "/semaine":
            weekly = metrics.weekly_summary(state.load_activities(), state.read_logs(), weeks=2)
            return brain.reply("Fais-moi le bilan de ma semaine en cours par rapport au plan : "
                               + str(weekly[-1] if weekly else "aucune activité"))
        if cmd == "/graphs":
            send_charts()
            return None
        if cmd == "/projets":
            return projects.list_text()
        if cmd == "/projet":
            return projects.add(arg)
        if cmd == "/fait":
            return projects.done(arg)
        if cmd == "/next":
            return brain.reply("Je suis disponible maintenant. Choisis UNE tâche de ma liste de projets adaptée à "
                               "l'heure et à ma journée, et donne-moi la première action de 10 à 25 minutes.")
        if cmd == "/imprevu":
            state.add_log("imprevu", texte=arg)
            seances = ""
            if gcal.configured():
                try:
                    seances = "\n" + gcal.coach_week_text(config.now())
                except Exception:
                    traceback.print_exc()
            return brain.reply(f"Imprévu : {arg}{seances}\nPropose-moi exactement comment adapter mes séances "
                               "(jour, heure, séance). Ne déplace rien dans l'agenda : je décide. "
                               "Rappelle-moi que /agenda affiche mes séances de la semaine.")
    except ValueError:
        return "Il me faut un nombre, par exemple /rpe 7."
    state.add_log("message", texte=text)
    return brain.reply(text)


def send_charts():
    acts = state.load_activities()
    weekly = metrics.weekly_summary(acts, state.read_logs(), weeks=10)
    paths = charts.all_charts(acts, weekly)
    if not paths:
        tg.send_message("Pas encore assez de données pour les graphiques.")
    for p in paths:
        tg.send_photo(p)
    if paths:
        tg.send_message(brain.reply("Commente mon évolution d'après ces données en 5 lignes max "
                                    "(charge, intensité, efficacité, FC repos)."))


def push_plan_to_calendar(plan, now=None):
    """Écrit les séances du plan dans Google Agenda (si GCAL_WRITE=oui). Ne lève jamais d'exception."""
    if not config.GCAL_WRITE:
        return
    if not gcal.configured():
        tg.send_message("Agenda : GCAL_WRITE=oui mais GCAL_ID ou la clé du compte de service manque.")
        return
    try:
        monday = calendar_ics.next_monday(now or config.now())
        sessions = brain.extract_sessions(plan, monday)
        if not sessions:
            tg.send_message("Agenda : je n'ai pas réussi à extraire les séances du plan, rien n'a été modifié.")
            return
        n = gcal.replace_week(sessions, metrics.week_key(monday), monday)
        tg.send_message(f"{n} séance{'s' if n > 1 else ''} ajoutée{'s' if n > 1 else ''} à ton agenda.")
    except Exception as e:
        traceback.print_exc()
        try:
            tg.send_message(gcal.explain_error(e))
        except Exception:
            traceback.print_exc()


def activities_to_comment(acts, now, days=2):
    """Sépare les activités pas encore commentées : (récentes à commenter, trop vieilles).

    Les deux listes contiennent les clés du cache, les récentes triées de la plus ancienne à la plus récente."""
    recent, old = [], []
    for key, a in acts.items():
        if a.get("commented", True):
            continue
        start = datetime.fromisoformat(a["start"].replace("Z", ""))
        (recent if start > now - timedelta(days=days) else old).append(key)
    recent.sort(key=lambda k: acts[k]["start"])
    return recent, old


def comment_pending_activities(now):
    """Commente chaque activité récente pas encore commentée. Une activité n'est marquée
    commentée qu'après un envoi Telegram réussi : si le LLM plante, on réessaiera au prochain sync."""
    acts = state.load_activities()
    recent, old = activities_to_comment(acts, now)
    # pas tout l'historique au 1er lancement : les vieilles activités passent sans message
    for key in old:
        acts[key]["commented"] = True
    if old:
        state.save_activities(acts)
    for key in recent:
        try:
            tg.send_message(brain.activity_feedback(acts[key]))
        except Exception:
            traceback.print_exc()
            continue
        acts = state.load_activities()  # relu : rien d'autre ne doit être écrasé
        acts[key]["commented"] = True
        state.save_activities(acts)


def maybe_sync_strava(st, now, force=False):
    last = st.get("last_strava_sync")
    if not force and last and now - datetime.fromisoformat(last) < timedelta(minutes=config.STRAVA_SYNC_MINUTES):
        return
    try:
        strava.sync()
    except Exception as e:  # Strava pas configuré ou indisponible : on continue sans
        print("Strava :", e)
        return
    st["last_strava_sync"] = now.isoformat()
    comment_pending_activities(now)


def tick():
    now = config.now()
    st = state.load_state()
    last = datetime.fromisoformat(st["last_tick"]) if st.get("last_tick") else now - timedelta(minutes=5)

    # Chaque étape a son propre try : une étape qui plante ne bloque ni les autres ni la sauvegarde de last_tick.

    # 1. messages reçus
    try:
        for u in tg.get_updates(st.get("tg_offset")):
            st["tg_offset"] = u["update_id"] + 1
            msg = u.get("message") or {}
            if str(msg.get("chat", {}).get("id")) != str(config.TELEGRAM_CHAT_ID) or "text" not in msg:
                continue
            try:
                answer = handle_message(msg["text"])
            except Exception as e:
                traceback.print_exc()
                answer = f"Erreur de mon côté ({type(e).__name__}). Réessaie dans quelques minutes."
            if answer:
                tg.send_message(answer)
            state.save_state(st)  # on sauvegarde l'offset au fur et à mesure
    except Exception:
        traceback.print_exc()

    # 2. nouvelles activités Strava
    try:
        maybe_sync_strava(st, now)
    except Exception:
        traceback.print_exc()

    # 3. messages programmés
    try:
        for row in scheduler.due(last, now):
            try:
                text = row["consigne"] if row.get("type") == "texte" else brain.checkin(row)
                tg.send_message(text)
            except Exception:
                traceback.print_exc()
    except Exception:
        traceback.print_exc()

    # 4. plan du dimanche (+ agenda + graphiques, chacun protégé)
    try:
        h, m = map(int, config.SUNDAY_PLAN_TIME.split(":"))
        week = metrics.week_key(now)
        if now.weekday() == 6 and (now.hour, now.minute) >= (h, m) and st.get("last_plan_week") != week:
            try:
                maybe_sync_strava(st, now, force=True)
            except Exception:
                traceback.print_exc()
            plan = brain.weekly_plan()
            tg.send_message(plan)
            st["last_plan_week"] = week  # plan envoyé : on ne le renverra pas même si la suite plante
            push_plan_to_calendar(plan, now)
            try:
                send_charts()
            except Exception:
                traceback.print_exc()
    except Exception:
        traceback.print_exc()

    st["last_tick"] = now.isoformat()
    state.save_state(st)


def gcal_test():
    """Lecture des 7 prochains jours, création d'un événement test du coach dans 1 h, puis suppression."""
    print("Clé du compte de service :", config.GCAL_SERVICE_ACCOUNT_FILE,
          "(trouvée)" if config.GCAL_SERVICE_ACCOUNT_FILE.exists() else "(INTROUVABLE)")
    print("GCAL_ID :", config.GCAL_ID or "(vide)", "| GCAL_WRITE :", "oui" if config.GCAL_WRITE else "non")
    print("GCAL_READ_IDS :", ", ".join(config.GCAL_READ_IDS) or "(aucun)")
    print("EXTRA_ICS_URLS :", len(config.EXTRA_ICS_URLS), "flux")
    now0 = config.now()
    print("\n0. Agenda fusionné des 14 prochains jours (Google + emploi du temps)…")
    try:
        for ev in calendar_ics.events_between(now0, now0 + timedelta(days=14)):
            print("   -", "⚠️ EXAMEN" if ev.get("examen") else "", ev["debut"], "|", ev["titre"])
    except Exception as e:
        traceback.print_exc()
        print("   ÉCHEC lecture :", e)
    if not gcal.configured():
        print("Compte de service non configuré : arrêt.")
        return
    now = config.now()
    try:
        print("\n1. Lecture des 7 prochains jours…")
        events = gcal.events_between(now, now + timedelta(days=7), include_coach=True)
        print(f"   {len(events)} événement(s)")
        for ev in events:
            print("   -", ev["debut"], "|", ev["titre"])
        print("\n2. Création d'un événement test du coach dans 1 h…")
        start = (now + timedelta(hours=1)).replace(second=0, microsecond=0)
        seance = {"jour": f"{start:%Y-%m-%d}", "debut": f"{start:%H:%M}", "duree_min": 15, "sport": "autre",
                  "titre": "Test coach (à supprimer)", "detail": "Événement de test de python -m coach gcal-test"}
        service = gcal._service()
        ev = gcal._create(service, seance, "test")
        print("   créé :", ev.get("summary"), "| id", ev.get("id"), "|", ev.get("htmlLink"))
        print("\n3. Suppression de l'événement test…")
        gcal._delete(service, ev)
        print("   supprimé. Tout fonctionne.")
    except Exception as e:
        traceback.print_exc()
        print("\nÉCHEC :", gcal.explain_error(e))


def main(argv):
    cmd = argv[1] if len(argv) > 1 else "tick"
    if cmd == "tick":
        tick()
    elif cmd == "plan":
        plan = brain.weekly_plan()
        tg.send_message(plan)
        push_plan_to_calendar(plan)
    elif cmd == "graphs":
        send_charts()
    elif cmd == "llm-test":
        from . import llm
        llm.test_endpoints()
    elif cmd == "gcal-test":
        gcal_test()
    elif cmd == "test":
        tg.send_message("Coach connecté ✅\n\n" + HELP)
    elif cmd == "chat-id":
        me = tg.get_me()
        print(f"Bot : @{me.get('username')}  →  https://t.me/{me.get('username')}")
        updates = tg.get_updates()
        if not updates:
            print("Aucun message reçu. Ouvre le lien ci-dessus, appuie sur « Démarrer » (ou envoie « salut »),")
            print("puis relance : python -m coach chat-id")
        for u in updates:
            chat = (u.get("message") or {}).get("chat", {})
            print("TELEGRAM_CHAT_ID =", chat.get("id"), "| de :", chat.get("first_name"), "| message :", (u.get("message") or {}).get("text"))
    elif cmd == "strava-auth":
        print("1. Ouvre ce lien, autorise, puis copie le paramètre code=... de l'adresse (la page ne charge pas, c'est normal) :")
        print(strava.authorize_url())
        code = input("2. Colle le code ici : ").strip()
        token = strava.exchange_code(code)
        print("OK, refresh token enregistré dans data/state.json :", token[:6] + "…")
    else:
        print(__doc__)


if __name__ == "__main__":
    main(sys.argv)
