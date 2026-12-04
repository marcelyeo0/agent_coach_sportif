"""Point d'entrée.

  python -m coach tick          → à lancer toutes les 5 minutes (tâche planifiée / cron)
  python -m coach plan          → génère et envoie le plan de la semaine tout de suite
  python -m coach graphs        → envoie les graphiques
  python -m coach strava-auth   → configuration Strava (une seule fois)
  python -m coach chat-id       → affiche ton chat_id Telegram (une seule fois)
  python -m coach test          → envoie un message de test
  python -m coach llm-test      → vérifie la connexion au modèle de langage
"""
import sys
import traceback
from datetime import datetime, timedelta

from . import brain, charts, config, heart, metrics, projects, scheduler, state, strava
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
/imprevu texte — un imprévu, je te dis comment réagir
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
            return brain.weekly_plan()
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
            return brain.reply(f"Imprévu : {arg}\nDis-moi exactement comment adapter mes séances.")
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


def maybe_sync_strava(st, now):
    last = st.get("last_strava_sync")
    if last and now - datetime.fromisoformat(last) < timedelta(minutes=config.STRAVA_SYNC_MINUTES):
        return
    try:
        new = strava.sync()
    except Exception as e:  # Strava pas configuré ou indisponible : on continue sans
        print("Strava :", e)
        return
    st["last_strava_sync"] = now.isoformat()
    acts = state.load_activities()
    for a in new:
        # on ne commente que les activités de moins de 2 jours (pas tout l'historique au 1er lancement)
        if datetime.fromisoformat(a["start"].replace("Z", "")) > now - timedelta(days=2):
            tg.send_message(brain.activity_feedback(a))
        acts[str(a["id"])]["commented"] = True
    state.save_activities(acts)


def tick():
    now = config.now()
    st = state.load_state()
    last = datetime.fromisoformat(st["last_tick"]) if st.get("last_tick") else now - timedelta(minutes=5)

    # 1. messages reçus
    updates = tg.get_updates(st.get("tg_offset"))
    for u in updates:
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

    # 2. nouvelles activités Strava
    maybe_sync_strava(st, now)

    # 3. messages programmés
    for row in scheduler.due(last, now):
        try:
            text = row["consigne"] if row.get("type") == "texte" else brain.checkin(row)
            tg.send_message(text)
        except Exception:
            traceback.print_exc()

    # 4. plan du dimanche
    h, m = map(int, config.SUNDAY_PLAN_TIME.split(":"))
    week = metrics.week_key(now)
    if now.weekday() == 6 and (now.hour, now.minute) >= (h, m) and st.get("last_plan_week") != week:
        try:
            st["last_strava_sync"] = None
            maybe_sync_strava(st, now)
            tg.send_message(brain.weekly_plan())
            send_charts()
            st["last_plan_week"] = week
        except Exception:
            traceback.print_exc()

    st["last_tick"] = now.isoformat()
    state.save_state(st)


def main(argv):
    cmd = argv[1] if len(argv) > 1 else "tick"
    if cmd == "tick":
        tick()
    elif cmd == "plan":
        tg.send_message(brain.weekly_plan())
    elif cmd == "graphs":
        send_charts()
    elif cmd == "llm-test":
        from . import llm
        print("Modèles disponibles :", llm.list_models())
        print("Réponse :", llm.chat([{"role": "user", "content": "Réponds juste : OK coach"}], max_tokens=50))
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
