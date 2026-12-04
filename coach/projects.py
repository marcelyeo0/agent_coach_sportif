"""Gestion de la liste de projets (knowledge/projets.md) depuis Telegram.

/projet texte              → ajoute dans « Boîte de réception »
/projet SAE : texte        → ajoute dans la section dont le titre contient « SAE » (sinon Boîte de réception)
/projet P1 Stage : texte   → même chose avec une priorité
/projets                   → liste numérotée des tâches ouvertes
/fait 3                    → coche la tâche n°3
"""
import re

from . import config

FILE = config.ROOT / "knowledge" / "projets.md"
INBOX = "## Boîte de réception"
TASK = re.compile(r"^- \[( |x)\] (.*)$")


def _lines():
    return FILE.read_text(encoding="utf-8").splitlines() if FILE.exists() else ["# Projets", "", INBOX]


def _save(lines):
    FILE.write_text("\n".join(lines) + "\n", encoding="utf-8")


def open_tasks():
    """Liste de (index_de_ligne, section, texte) des tâches non faites, dans l'ordre du fichier."""
    out, section = [], ""
    for i, line in enumerate(_lines()):
        if line.startswith("## "):
            section = line[3:].strip()
        m = TASK.match(line)
        if m and m.group(1) == " ":
            out.append((i, section, m.group(2)))
    return out


def list_text():
    tasks = open_tasks()
    if not tasks:
        return "Aucune tâche ouverte. Ajoute-en avec /projet texte."
    lines, current = [], None
    for n, (_, section, text) in enumerate(tasks, 1):
        if section != current:
            lines.append(f"\n{section}")
            current = section
        lines.append(f"{n}. {text}")
    return "Tâches ouvertes :" + "\n".join(lines) + "\n\n/fait N pour cocher."


def add(arg):
    arg = arg.strip()
    if not arg:
        return "Écris la tâche après la commande, ex. /projet SAE : tester la route /login"
    prio = "P2"
    m = re.match(r"^\(?(P[123])\)?\s+(.*)$", arg, re.I)
    if m:
        prio, arg = m.group(1).upper(), m.group(2)
    hint, text = "", arg
    if ":" in arg:
        hint, text = (part.strip() for part in arg.split(":", 1))
    lines = _lines()

    # section visée : titre « ## ... » qui contient l'indice (ex. « Stage »), sinon Boîte de réception
    target = None
    if hint:
        target = next((i for i, l in enumerate(lines) if l.startswith("## ") and hint.lower() in l.lower()), None)
        if target is None:  # sinon : section d'une tâche existante qui parle déjà de ce sujet (ex. « SAE » → École)
            for i, l in enumerate(lines):
                if TASK.match(l) and hint.lower() in l.lower():
                    target = max(j for j in range(i + 1) if lines[j].startswith("## "))
                    break
    if target is None:
        if INBOX not in lines:
            lines += ["", INBOX]
        target = lines.index(INBOX)
    if hint and hint.lower() not in lines[target].lower():
        text = f"{hint} — {text}"  # garde le contexte si la section n'a pas été trouvée
    elif hint and hint.lower() not in text.lower():
        text = f"{hint} — {text}"

    # insère après la dernière ligne non vide de la section
    pos = target
    i = target + 1
    while i < len(lines) and not lines[i].startswith("## "):
        if lines[i].strip():
            pos = i
        i += 1
    lines.insert(pos + 1, f"- [ ] ({prio}) {text}")
    _save(lines)
    return f"Ajouté dans « {lines[target][3:]} » : ({prio}) {text}"


def done(arg):
    try:
        n = int(arg.strip())
    except ValueError:
        return "Donne le numéro de la tâche, ex. /fait 3 (voir /projets)."
    tasks = open_tasks()
    if not 1 <= n <= len(tasks):
        return f"Il n'y a pas de tâche n°{n}. Voir /projets."
    idx, _, text = tasks[n - 1]
    lines = _lines()
    lines[idx] = lines[idx].replace("- [ ]", "- [x]", 1) + f" (fait le {config.now():%d/%m})"
    _save(lines)
    return f"Bien. Coché : {text}"
