# Coach — agent d'entraînement sur Telegram

Un coach d'endurance (vélo en priorité, course à pied, salle, et à terme triathlon) qui :
- t'envoie **chaque dimanche à 18h** le plan exact de la semaine (vélo + course à pied + salle jambes le vendredi), calé sur ton agenda, et peut **écrire ses séances dans Google Agenda** ;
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
 ├─ 2. toutes les 60 min : synchronise Strava → commente les activités pas encore commentées
 ├─ 3. envoie les messages programmés dont l'heure est passée (data/messages_programmes.csv)
 └─ 4. le dimanche après 18h (une fois par semaine) : plan + séances dans l'agenda + graphiques
```

Conséquence : le bot te répond **en moins de 5 minutes**, pas instantanément.

Chaque étape est protégée : si l'une plante (Strava en panne, LLM indisponible…), l'erreur part dans `data/tick.log` et les autres étapes tournent quand même. Une activité Strava n'est marquée « commentée » qu'après l'envoi réussi du message : si le LLM plante, elle sera commentée au sync suivant (tant qu'elle a moins de 2 jours).

```
coach/
  main.py          tick + commandes Telegram (/plan, /rpe, /fcrepos...)
  brain.py         assemble le contexte et parle au LLM (plan, réponses, check-ins)
  metrics.py       tous les calculs : zones, NP, découplage, charge sRPE, alertes
  strava.py        lecture de tes activités (API officielle, lecture seule)
  calendar_ics.py  lecture de l'agenda (API Google si configurée, sinon adresse secrète iCal)
  gcal.py          Google Agenda via compte de service : lecture + écriture des séances du coach
  charts.py        graphiques PNG
  scheduler.py     messages programmés
  heart.py         FC repos / VFC / sommeil (+ interface pour la future montre)
  llm.py           appel à une API compatible OpenAI (Gemini) + secours (LIMOS)
  telegram_api.py  envoi/réception Telegram
knowledge/coach_knowledge.md   ← la base de connaissances (le « cerveau » du coach)
data/messages_programmes.csv   ← tes horaires de messages (modifiable)
data/*.json(l)                 ← mémoire de l'agent (créée automatiquement)
secrets/gcal.json              ← clé du compte de service Google (jamais commitée)
tests/                         ← tests rapides sans réseau : python -m unittest discover -s tests -v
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
2. **LLM** :
   - **Principal (Gemini)** : clé sur https://aistudio.google.com/apikey → `LLM_API_KEY`, `LLM_BASE_URL=https://generativelanguage.googleapis.com/v1beta/openai`, `LLM_MODEL` (et `LLM_MODEL_PLAN` si tu veux un autre modèle pour le plan). Garde `LLM_REASONING_EFFORT=low` : les modèles Gemini 3 réfléchissent toujours, et la réflexion consomme le budget `max_tokens`. Si une réponse revient vide, le coach réessaie une fois avec le double de tokens.
   - **Secours (LIMOS)** : `LLM_FALLBACK_BASE_URL=https://api.ia.limos.fr/v1`, `LLM_FALLBACK_API_KEY`, `LLM_FALLBACK_MODEL=general_nothink`. Utilisé seulement si Gemini échoue (timeout, 429, 5xx, réponse vide), y compris pour le plan ; une ligne « LLM principal en échec -> secours » apparaît alors dans `data/tick.log`.
   - Vérifie les deux avec `python -m coach llm-test`. Si le modèle a une petite fenêtre de contexte, baisse `KNOWLEDGE_MAX_CHARS`.
3. **Strava** : crée une application sur https://www.strava.com/settings/api (domaine de rappel : `localhost`), copie Client ID et Client Secret, puis lance `python -m coach strava-auth` et suis les 2 étapes.
4. **Agenda (compte de service Google, lecture + écriture)** :
   1. https://console.cloud.google.com → crée un projet → « API et services » → active **Google Calendar API**.
   2. « Identifiants » → « Créer des identifiants » → **Compte de service** → onglet « Clés » → « Ajouter une clé » → JSON. Enregistre le fichier sous `secrets/gcal.json`.
   3. Google Agenda → paramètres de ton agenda → « Partager avec des personnes » → ajoute l'adresse du compte de service (`...@...iam.gserviceaccount.com`) avec le droit **« Modifier les événements »**.
   4. `.env` : `GCAL_ID` = ton adresse Gmail, `GCAL_WRITE=oui` pour que le coach écrive ses séances (`non` = lecture seule).
   5. Agendas en lecture seule : `GCAL_READ_IDS` (autres agendas Google partagés avec le compte de service, ex. ton agenda principal) et `EXTRA_ICS_URLS` (flux iCal, ex. l'emploi du temps ADE de l'ISIMA avec `nbWeeks=20`). Le coach les fusionne avec `GCAL_ID` pour placer les séances, nettoie les titres ADE et repère les examens (« ⚠️ EXAMEN ») : pas de séance dure la veille ou le jour d'un examen. Il n'écrit jamais dans ces agendas.
   5. `python -m coach gcal-test` : lit les 7 prochains jours, crée un événement test dans 1 h puis le supprime.

   Sans compte de service, le coach lit l'agenda par l'**adresse secrète iCal** (`CALENDAR_ICS_URL`, lecture seule).

   **Règle de sécurité** : le coach ne crée, ne modifie et ne supprime **que ses propres événements**, marqués par une propriété privée (`coach=1`, `semaine=2026-S51`) **et** un titre qui commence par 🏋️, 🚴 ou 🏃. Il ne touche jamais à tes autres événements, même si tu le lui demandes. Après chaque plan (dimanche ou `/plan`), il remplace ses séances de la semaine concernée et t'envoie « N séances ajoutées à ton agenda ». En cas d'erreur (agenda non partagé, mauvais `GCAL_ID`, quota), tu reçois un message clair et le reste continue.
5. Test : `python -m coach test` (message de test) puis `python -m coach tick`.

## Le lancer automatiquement

**Option A — ton PC (Windows)** : Planificateur de tâches → Créer une tâche → Déclencheur : toutes les 5 minutes, indéfiniment → Action : `run_tick.bat`. Limite : rien ne part quand le PC est éteint (les messages en retard partent au rallumage, dans la limite de 24h).

**Option B — la VM ISIMA ou le serveur Ada (Linux)** : meilleur choix, toujours allumé.
```bash
crontab -e
*/5 * * * * cd ~/test_coach && flock -n /tmp/coach.lock .venv/bin/python -m coach tick >> data/tick.log 2>&1
```
`flock -n` empêche deux `tick` de tourner en même temps : si le précédent n'a pas fini (plan long, API lente), le nouveau s'arrête tout de suite au lieu de renvoyer les mêmes messages.

**Passage du PC à la VM :**
1. **Coupe d'abord la tâche planifiée Windows** (Planificateur de tâches → désactiver), sinon les deux machines répondent et envoient tout en double.
2. Copie `data/`, `.env` et `secrets/` : ils sont dans le `.gitignore`, donc `git clone` ne les apporte pas.
   ```bash
   scp -r data .env secrets utilisateur@vm:~/test_coach/
   ```
3. Puis seulement, active la ligne cron.

Pense à sauvegarder `data/`, `.env` et `secrets/` : ces machines peuvent être réinitialisées chaque année.

## Utilisation sur Telegram

| Commande | Effet |
|---|---|
| `/plan` | plan de la semaine prochaine (sinon automatique le dimanche 18h) |
| `/semaine` | bilan de la semaine en cours |
| `/graphs` | graphiques + commentaire |
| `/rpe 7` | ressenti de ta dernière activité (sert au calcul de charge) |
| `/fcrepos 52` · `/sommeil 7.5` · `/vfc 65` | suivi de récupération |
| `/salle squat 3x6 60kg, rdl 3x8 65kg` | noter ta séance de salle (le coach ajuste les charges) |
| `/imprevu j'ai un exam jeudi` | le coach propose comment adapter tes séances (il ne déplace rien tout seul dans l'agenda) |
| `/agenda` | les séances du coach dans ton agenda pour la semaine en cours |
| `/projets` | ta liste de tâches numérotée (fichier `knowledge/projets.md`) |
| `/projet SAE : tester la route /login` | ajoute une tâche dans la bonne section (`/projet P1 Stage : ...` pour la priorité) |
| `/fait 3` | coche la tâche n°3 |
| `/next` | le coach choisit quoi faire maintenant, en une action de 10–25 min |
| texte libre | question, réponse à un check-in, n'importe quoi |

Commandes en ligne de commande : `python -m coach tick | plan | graphs | test | llm-test | gcal-test | strava-auth | chat-id`.

## Faire évoluer l'agent

- **Changer ce que sait le coach** : modifie `knowledge/coach_knowledge.md` (FTP, objectifs, règles…). Pense à mettre à jour `FTP_W` et `LTHR` dans `.env` après un test.
- **Changer les messages programmés** : modifie `data/messages_programmes.csv` (séparateur `;`, `actif` = oui/non).
- **Brancher la montre** : écris une classe qui hérite de `WatchSource` dans `coach/heart.py` (méthode `fetch`) et appelle `heart.import_from_watch(...)` au début de `tick()`.
- **Course à pied** : le coach suit la section 9 de `knowledge/coach_knowledge.md` (« Plan course »). Il n'invente ni course ni objectif chiffré : pour changer le volume ou les séances, modifie la base de connaissances.
- **Tests** : `python -m unittest discover -s tests -v` (aucun appel réseau, tout est simulé).

## Confidentialité
`.env`, `data/` et `secrets/` contiennent tes clés et tes données personnelles : ils sont exclus par `.gitignore`. Ne les publie pas sur GitHub.
