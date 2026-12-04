# Coach — agent d'entraînement sur Telegram

Un agent qui :
- t'envoie **chaque dimanche à 18h** le plan exact de la semaine (vélo + salle jambes le vendredi), calé sur ton agenda ;
- **commente chaque nouvelle activité Strava** et te demande ton ressenti ;
- t'envoie des **graphiques de progression** (charge, intensité, efficacité watts/FC, FC au réveil) ;
- répond à tes **imprévus** et à tes questions ;
- t'envoie des **messages programmés** (rappels + recadrage façon Goggins aux heures de scroll) ;
- garde une place pour ta **future montre** (FC repos, VFC, sommeil).

## Comment ça marche

Il n'y a **pas de programme qui tourne en continu**. Une tâche planifiée lance `python -m coach tick` **toutes les 5 minutes**. À chaque passage :

```
tick
 ├─ 1. lit tes nouveaux messages Telegram → répond (commande ou LLM)
 ├─ 2. toutes les 60 min : synchronise Strava → commente les nouvelles activités
 ├─ 3. envoie les messages programmés dont l'heure est passée (data/messages_programmes.csv)
 └─ 4. le dimanche après 18h (une fois par semaine) : plan + graphiques
```

Conséquence : le bot te répond **en moins de 5 minutes**, pas instantanément.

```
coach/
  main.py          tick + commandes Telegram (/plan, /rpe, /fcrepos...)
  brain.py         assemble le contexte et parle au LLM (plan, réponses, check-ins)
  metrics.py       tous les calculs : zones, NP, découplage, charge sRPE, alertes
  strava.py        lecture de tes activités (API officielle, lecture seule)
  calendar_ics.py  lecture de ton Google Agenda (adresse secrète iCal)
  charts.py        graphiques PNG
  scheduler.py     messages programmés
  heart.py         FC repos / VFC / sommeil (+ interface pour la future montre)
  llm.py           appel à n'importe quelle API compatible OpenAI
  telegram_api.py  envoi/réception Telegram
knowledge/coach_knowledge.md   ← la base de connaissances (le « cerveau » du coach)
data/messages_programmes.csv   ← tes horaires de messages (modifiable)
data/*.json(l)                 ← mémoire de l'agent (créée automatiquement)
```

**Principe clé :** les chiffres (zones, charge, découplage, alertes) sont **calculés en Python** dans `metrics.py`. Le LLM ne fait que les interpréter avec la base de connaissances. Il ne devine pas tes données.

## Installation (≈ 20 minutes)

```bash
cd test_coach
python -m venv .venv
.venv\Scripts\activate          # Windows (Linux : source .venv/bin/activate)
pip install -r requirements.txt
copy .env.example .env          # Linux : cp .env.example .env
```

Puis remplis `.env` :

1. **Telegram** : sur Telegram, parle à **@BotFather** → `/newbot` → copie le token dans `TELEGRAM_BOT_TOKEN`. Envoie « salut » à ton bot, puis lance `python -m coach chat-id` et copie le nombre dans `TELEGRAM_CHAT_ID`. Seul ce chat pourra parler au bot.
2. **LLM** : mets l'URL, la clé et le modèle de l'API IA de l'ISIMA (ou une autre API compatible OpenAI). Si le modèle a une petite fenêtre de contexte, baisse `KNOWLEDGE_MAX_CHARS`.
3. **Strava** : crée une application sur https://www.strava.com/settings/api (domaine de rappel : `localhost`), copie Client ID et Client Secret, puis lance `python -m coach strava-auth` et suis les 2 étapes.
4. **Agenda** : Google Agenda → paramètres de ton agenda → « Adresse secrète au format iCal » → `CALENDAR_ICS_URL`.
5. Test : `python -m coach test` (message de test) puis `python -m coach tick`.

## Le lancer automatiquement

**Option A — ton PC (Windows)** : Planificateur de tâches → Créer une tâche → Déclencheur : toutes les 5 minutes, indéfiniment → Action : `run_tick.bat`. Limite : rien ne part quand le PC est éteint (les messages en retard partent au rallumage, dans la limite de 24h).

**Option B — la VM ISIMA ou le serveur Ada (Linux)** : meilleur choix, toujours allumé.
```bash
crontab -e
*/5 * * * * cd ~/test_coach && .venv/bin/python -m coach tick >> data/tick.log 2>&1
```
Pense à sauvegarder `data/` et `.env` : ces machines peuvent être réinitialisées chaque année.

## Utilisation sur Telegram

| Commande | Effet |
|---|---|
| `/plan` | plan de la semaine prochaine (sinon automatique le dimanche 18h) |
| `/semaine` | bilan de la semaine en cours |
| `/graphs` | graphiques + commentaire |
| `/rpe 7` | ressenti de ta dernière activité (sert au calcul de charge) |
| `/fcrepos 52` · `/sommeil 7.5` · `/vfc 65` | suivi de récupération |
| `/salle squat 3x6 60kg, rdl 3x8 65kg` | noter ta séance de salle (le coach ajuste les charges) |
| `/imprevu j'ai un exam jeudi` | le coach adapte tes séances |
| `/projets` | ta liste de tâches numérotée (fichier `knowledge/projets.md`) |
| `/projet SAE : tester la route /login` | ajoute une tâche dans la bonne section (`/projet P1 Stage : ...` pour la priorité) |
| `/fait 3` | coche la tâche n°3 |
| `/next` | le coach choisit quoi faire maintenant, en une action de 10–25 min |
| texte libre | question, réponse à un check-in, n'importe quoi |

## Faire évoluer l'agent

- **Changer ce que sait le coach** : modifie `knowledge/coach_knowledge.md` (FTP, objectifs, règles…). Pense à mettre à jour `FTP_W` et `LTHR` dans `.env` après un test.
- **Changer les messages programmés** : modifie `data/messages_programmes.csv` (séparateur `;`, `actif` = oui/non).
- **Brancher la montre** : écris une classe qui hérite de `WatchSource` dans `coach/heart.py` (méthode `fetch`) et appelle `heart.import_from_watch(...)` au début de `tick()`.
- **Écrire le plan dans Google Agenda** : prochaine étape possible, il faudra l'API Google Calendar avec OAuth (l'adresse iCal est en lecture seule).

## Confidentialité
`.env` et `data/` contiennent tes clés et tes données personnelles : ils sont exclus par `.gitignore`. Ne les publie pas sur GitHub.
