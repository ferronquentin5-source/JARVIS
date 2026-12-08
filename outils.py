"""Outils de JARVIS et système de permissions.

Chaque outil a un niveau par défaut :
  auto = exécuté directement (lecture, consultation)
  ask  = demande ta confirmation avant (écriture, fermeture, scripts…)
  deny = désactivé
Tu peux changer le niveau de chaque outil avec la commande /permissions.
Toute action (exécutée, refusée ou bloquée) est écrite dans le journal.
"""
import datetime
import fnmatch
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import time
import urllib.request
import webbrowser
from dataclasses import dataclass
from html import unescape
from pathlib import Path
from typing import Callable
from urllib.parse import quote, urlparse

from config import HOME_DIR, SCRIPTS_DIR


@dataclass
class Contexte:
    cfg: dict
    mem: object
    confirmer: Callable[[str, str], bool]


REGISTRE = {}


def outil(nom, description, args="aucun", perm="auto", apercu=None):
    def deco(fn):
        REGISTRE[nom] = {"description": description, "args": args, "perm": perm, "apercu": apercu, "fn": fn}
        return fn

    return deco


def niveau(cfg, nom):
    return cfg["permissions"].get(nom, REGISTRE[nom]["perm"])


def catalogue():
    return "\n".join(f"- {n}({s['args']}) : {s['description']}" for n, s in REGISTRE.items())


# --------------------------------------------------------------------------
# Sécurité des chemins
# --------------------------------------------------------------------------
def _dans(p: Path, base: Path):
    try:
        p.relative_to(base)
        return True
    except ValueError:
        return False


def chemin_sur(ctx, chemin):
    p = Path(os.path.expandvars(os.path.expanduser(str(chemin)))).resolve()
    autorises = [Path(d).expanduser().resolve() for d in ctx.cfg["dossiers_autorises"]]
    if not any(_dans(p, a) for a in autorises):
        raise PermissionError(f"Dossier non autorisé : {p}. Ajoute-le avec /dossier ajouter.")
    if _dans(p, HOME_DIR.resolve()) and not _dans(p, SCRIPTS_DIR.resolve()):
        raise PermissionError("Le dossier de configuration de JARVIS est protégé.")
    if {x.lower() for x in p.parts} & {".ssh", ".aws", ".gnupg"}:
        raise PermissionError("Dossier sensible protégé.")
    return p


# --------------------------------------------------------------------------
# Outils d'information
# --------------------------------------------------------------------------
@outil("heure", "Date et heure actuelles.")
def t_heure(ctx):
    return datetime.datetime.now().strftime("%A %d %B %Y, %H:%M:%S")


@outil("info_systeme", "Informations sur l'ordinateur (système, processeur, disque).")
def t_info(ctx):
    total, _, libre = shutil.disk_usage(Path.home())
    return (
        f"Système : {platform.system()} {platform.release()}\n"
        f"Processeur : {platform.processor() or platform.machine()} ({os.cpu_count()} cœurs)\n"
        f"Disque : {libre // 2**30} Go libres sur {total // 2**30} Go\n"
        f"Python : {platform.python_version()}"
    )


def _http_get(url, timeout=8):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 JARVIS/0.2", "Accept-Language": "fr"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read(400_000).decode("utf-8", "replace")


def _wikipedia(requete):
    url = ("https://fr.wikipedia.org/w/api.php?action=query&generator=search&gsrlimit=2&prop=extracts"
           "&exintro=1&explaintext=1&exsentences=4&format=json&gsrsearch=" + quote(requete))
    pages = json.loads(_http_get(url)).get("query", {}).get("pages", {})
    return [p["extract"].strip() for p in sorted(pages.values(), key=lambda p: p.get("index", 9)) if p.get("extract")]


def _duckduckgo(requete):
    html = _http_get("https://html.duckduckgo.com/html/?kl=fr-fr&q=" + quote(requete))
    extraits = re.findall(r'class="result__snippet"[^>]*>(.*?)</a>', html, re.S)
    propres = [re.sub(r"\s+", " ", unescape(re.sub(r"<[^>]+>", "", e))).strip() for e in extraits]
    return [p for p in propres if p][:4]


@outil("recherche_web", "Cherche une information récente ou précise sur internet et te renvoie le TEXTE trouvé "
       "(n'ouvre aucun navigateur). À utiliser seulement pour l'actualité ou ce que tu ignores.", "requete (texte)")
def t_recherche(ctx, requete):
    requete = str(requete).strip()
    resultats, erreurs = [], []
    for source in (_duckduckgo, _wikipedia):
        try:
            resultats += source(requete)
        except Exception as e:
            erreurs.append(f"{source.__name__}: {e}")
        if len(resultats) >= 3:
            break
    if not resultats:
        return "Aucun résultat lisible (" + "; ".join(erreurs)[:200] + "). Réponds avec tes connaissances en le précisant."
    return "\n\n".join(r[:700] for r in resultats[:4])


@outil("ouvrir_recherche", "Ouvre une recherche dans le navigateur UNIQUEMENT si l'utilisateur demande explicitement "
       "d'ouvrir le navigateur ou de voir la page.", "requete (texte)")
def t_ouvrir_recherche(ctx, requete):
    webbrowser.open("https://duckduckgo.com/?q=" + quote(str(requete)))
    return f"Recherche ouverte dans le navigateur : {requete}"


@outil("ouvrir_url", "Ouvre une adresse http(s) dans le navigateur, seulement si l'utilisateur le demande explicitement.",
       "url (texte)")
def t_url(ctx, url):
    u = urlparse(str(url))
    if u.scheme not in ("http", "https") or not u.netloc:
        raise ValueError("Seules les adresses http(s) sont acceptées.")
    webbrowser.open(str(url))
    return f"Ouvert : {url}"


# --------------------------------------------------------------------------
# Mémoire et rappels
# --------------------------------------------------------------------------
@outil("retenir", "Enregistre un fait durable sur l'utilisateur dans la mémoire (avec son accord).", "texte (texte)", "ask",
       lambda ctx, a: f"Mémoriser : « {a['texte']} »")
def t_retenir(ctx, texte):
    texte = str(texte).strip()[:500]
    if not texte:
        raise ValueError("Texte vide.")
    return f"Mémorisé (n°{ctx.mem.ajouter_fait(texte)})."


@outil("oublier", "Supprime un fait de la mémoire.", "id (nombre)", "ask",
       lambda ctx, a: f"Oublier le fait n°{a['id']}")
def t_oublier(ctx, id):
    return "Oublié." if ctx.mem.oublier_fait(id) else "Aucun fait avec ce numéro."


@outil("rappel_creer", "Crée un rappel. Donne dans_minutes (nombre) OU quand (AAAA-MM-JJ HH:MM).",
       "texte (texte), dans_minutes (nombre, optionnel), quand (texte, optionnel)")
def t_rappel(ctx, texte, dans_minutes=None, quand=None):
    if dans_minutes is not None:
        ts = time.time() + float(dans_minutes) * 60
    elif quand:
        ts = datetime.datetime.strptime(str(quand), "%Y-%m-%d %H:%M").timestamp()
    else:
        raise ValueError("Précise dans_minutes ou quand.")
    if ts <= time.time():
        raise ValueError("Cette heure est déjà passée.")
    ctx.mem.ajouter_rappel(ts, str(texte)[:300])
    return "Rappel programmé pour " + datetime.datetime.fromtimestamp(ts).strftime("%d/%m %H:%M") + "."


@outil("rappel_lister", "Liste les rappels à venir.")
def t_rappels(ctx):
    lignes = ctx.mem.rappels_en_attente()
    if not lignes:
        return "Aucun rappel en attente."
    return "\n".join(f"{datetime.datetime.fromtimestamp(q):%d/%m %H:%M} — {t}" for _, q, t in lignes)


# --------------------------------------------------------------------------
# Fichiers
# --------------------------------------------------------------------------
@outil("lister_dossier", "Liste le contenu d'un dossier.", "chemin (texte)")
def t_lister(ctx, chemin):
    p = chemin_sur(ctx, chemin)
    if not p.is_dir():
        raise ValueError("Ce n'est pas un dossier.")
    entrees = sorted(p.iterdir(), key=lambda e: (not e.is_dir(), e.name.lower()))
    sortie = [("[D] " if e.is_dir() else "    ") + e.name for e in entrees[:100]]
    if len(entrees) > 100:
        sortie.append(f"… et {len(entrees) - 100} autres")
    return "\n".join(sortie) or "(dossier vide)"


@outil("chercher_fichiers", "Cherche des fichiers par motif de nom (ex: *.pdf, *facture*).",
       "motif (texte), dossier (texte, optionnel, défaut dossier personnel)")
def t_chercher(ctx, motif, dossier=None):
    base = chemin_sur(ctx, dossier or Path.home())
    motif = str(motif).lower()
    if not any(c in motif for c in "*?["):
        motif = f"*{motif}*"
    trouves, fin = [], time.time() + 8
    for racine, dossiers, fichiers in os.walk(base):
        dossiers[:] = [d for d in dossiers if not d.startswith(".") and d.lower() != "appdata"]
        for f in fichiers:
            if fnmatch.fnmatch(f.lower(), motif):
                trouves.append(os.path.join(racine, f))
        if len(trouves) >= 30 or time.time() > fin:
            break
    return "\n".join(trouves) if trouves else "Aucun fichier trouvé."


@outil("lire_fichier", "Lit un fichier texte (txt, md, csv, json, code…).", "chemin (texte)")
def t_lire(ctx, chemin):
    p = chemin_sur(ctx, chemin)
    if not p.is_file():
        raise ValueError("Fichier introuvable.")
    brut = p.read_bytes()[:200_000]
    if b"\x00" in brut:
        raise ValueError("Fichier binaire : lecture impossible (PDF, Word… non pris en charge ici).")
    texte = brut.decode("utf-8", errors="replace")
    return texte[:20_000] + ("\n[… tronqué]" if len(texte) > 20_000 else "")


_INTERDITES = {".exe", ".bat", ".cmd", ".ps1", ".vbs", ".js", ".msi", ".scr", ".lnk", ".com"}


def _apercu_creer(ctx, a):
    p = chemin_sur(ctx, a["chemin"])
    return f"Créer {p}\n" + str(a["contenu"])[:300]


@outil("creer_fichier", "Crée un nouveau fichier texte (n'écrase jamais un fichier existant).",
       "chemin (texte), contenu (texte)", "ask", _apercu_creer)
def t_creer(ctx, chemin, contenu):
    p = chemin_sur(ctx, chemin)
    if p.suffix.lower() in _INTERDITES:
        raise PermissionError("Création de fichiers exécutables refusée.")
    if p.exists():
        raise FileExistsError("Ce fichier existe déjà : je ne l'écrase pas.")
    if len(str(contenu)) > 200_000:
        raise ValueError("Contenu trop long.")
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(str(contenu), encoding="utf-8")
    return f"Fichier créé : {p}"


_CATEGORIES = {
    "Images": {".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp", ".svg", ".heic"},
    "Documents": {".pdf", ".doc", ".docx", ".txt", ".odt", ".rtf", ".md"},
    "Tableurs": {".xls", ".xlsx", ".csv", ".ods"},
    "Presentations": {".ppt", ".pptx", ".odp"},
    "Archives": {".zip", ".rar", ".7z", ".tar", ".gz"},
    "Installeurs": {".exe", ".msi"},
    "Audio": {".mp3", ".wav", ".flac", ".m4a", ".ogg"},
    "Videos": {".mp4", ".mkv", ".avi", ".mov", ".webm"},
    "Code": {".py", ".js", ".ts", ".html", ".css", ".json", ".java", ".c", ".cpp"},
}


def _plan_rangement(p: Path):
    plan = []
    for f in sorted(p.iterdir()):
        if not f.is_file() or f.name.startswith("."):
            continue
        ext = f.suffix.lower()
        cat = next((c for c, exts in _CATEGORIES.items() if ext in exts), "Autres")
        plan.append((f, p / cat / f.name))
    return plan


def _apercu_ranger(ctx, a):
    p = chemin_sur(ctx, a["chemin"])
    plan = _plan_rangement(p)
    if not plan:
        return "Rien à ranger."
    comptes = {}
    for _, dest in plan:
        comptes[dest.parent.name] = comptes.get(dest.parent.name, 0) + 1
    lignes = [f"Ranger {len(plan)} fichiers de {p} :"]
    lignes += [f"  {c} : {n} fichier(s)" for c, n in sorted(comptes.items())]
    lignes += [f"  ex. {s.name} → {d.parent.name}/" for s, d in plan[:5]]
    return "\n".join(lignes)


@outil("organiser_dossier", "Range les fichiers d'un dossier dans des sous-dossiers par type (annulable avec /annuler).",
       "chemin (texte)", "ask", _apercu_ranger)
def t_ranger(ctx, chemin):
    p = chemin_sur(ctx, chemin)
    deplaces = []
    for src, dest in _plan_rangement(p):
        dest.parent.mkdir(exist_ok=True)
        cible, i = dest, 2
        while cible.exists():
            cible = dest.with_name(f"{dest.stem} ({i}){dest.suffix}")
            i += 1
        shutil.move(str(src), str(cible))
        deplaces.append([str(src), str(cible)])
    (HOME_DIR / "annuler.json").write_text(json.dumps(deplaces), encoding="utf-8")
    return f"{len(deplaces)} fichiers rangés. Tape /annuler pour revenir en arrière."


def annuler_dernier_rangement(ctx):
    f = HOME_DIR / "annuler.json"
    if not f.exists():
        return "Rien à annuler."
    n = 0
    for src, cible in reversed(json.loads(f.read_text(encoding="utf-8"))):
        try:
            if Path(cible).exists() and not Path(src).exists():
                shutil.move(cible, src)
                n += 1
        except OSError:
            pass
    f.unlink()
    return f"{n} fichiers remis à leur place."


# --------------------------------------------------------------------------
# Applications et scripts
# --------------------------------------------------------------------------
_NOM_SUR = re.compile(r"^[\w.\- ]{1,60}$")
_PROTEGES = {"csrss", "winlogon", "wininit", "services", "lsass", "svchost", "system", "smss"}


def _norm(texte):
    """Minuscules sans accents ni ponctuation, pour comparer des noms d'applications."""
    import unicodedata
    t = unicodedata.normalize("NFD", str(texte).lower())
    return re.sub(r"[^a-z0-9]+", " ", "".join(c for c in t if unicodedata.category(c) != "Mn")).strip()


def _trouver_raccourci(nom, dossiers):
    """Cherche un raccourci .lnk du menu Démarrer dont le nom contient `nom`. Renvoie le chemin ou None."""
    voulu = _norm(nom)
    meilleur = None
    for base in dossiers:
        for racine, _sous, fichiers in os.walk(base):
            for f in fichiers:
                if f.lower().endswith(".lnk") and voulu in _norm(f[:-4]):
                    if meilleur is None or len(f) < len(meilleur[0]):
                        meilleur = (f, os.path.join(racine, f))
    return meilleur[1] if meilleur else None


def _lancer_windows(nom, cible):
    """Ouvre une application sous Windows en essayant plusieurs méthodes. Lève une erreur claire sinon."""
    try:
        os.startfile(cible)  # noqa: S606 - alias de ta configuration ou nom validé
        return
    except OSError:
        pass
    dossiers = [os.path.join(os.environ.get(v, ""), r"Microsoft\Windows\Start Menu\Programs")
                for v in ("ProgramData", "APPDATA")]
    lnk = _trouver_raccourci(nom, [d for d in dossiers if os.path.isdir(d)])
    if lnk:
        os.startfile(lnk)  # noqa: S606
        return
    # Applications du Microsoft Store (Spotify, WhatsApp…) : on interroge le menu Démarrer de Windows.
    script = ("Get-StartApps | Where-Object { $_.Name -like ('*' + $env:JARVIS_APP + '*') } "
              "| Select-Object -First 1 -ExpandProperty AppID")
    try:
        r = subprocess.run(["powershell", "-NoProfile", "-Command", script], capture_output=True, text=True,
                           timeout=20, env=dict(os.environ, JARVIS_APP=nom),
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        app_id = r.stdout.strip().splitlines()[0] if r.stdout.strip() else ""
    except (OSError, subprocess.SubprocessError):
        app_id = ""
    if app_id:
        subprocess.Popen(["explorer.exe", "shell:AppsFolder\\" + app_id])
        return
    raise FileNotFoundError(f"Je ne trouve pas l'application « {nom} » sur cet ordinateur.")


@outil("lumiere", "Commande les ampoules connectées. action : allumer, eteindre, luminosite (valeur 1-100), "
       "couleur (valeur : rouge, bleu, vert…), temperature (valeur 0 chaud à 100 froid), blanc. "
       "piece : nom de la pièce ou de l'ampoule (vide = toutes).", "action (texte), piece (texte, optionnel), valeur (optionnel)")
def t_lumiere(ctx, action, piece="", valeur=None):
    import lumieres
    try:
        return lumieres.piloter(str(action), piece, valeur)
    except lumieres.ErreurLumiere as e:
        raise RuntimeError(str(e))


@outil("ouvrir_app", "Ouvre une application installée (ex: chrome, spotify, bloc-notes, discord).", "nom (texte)")
def t_ouvrir(ctx, nom):
    nom = str(nom).strip()
    cible = ctx.cfg["apps"].get(nom.lower())
    if cible is None:
        if not _NOM_SUR.match(nom) or Path(nom).suffix.lower() not in ("", ".exe", ".lnk"):
            raise ValueError("Nom d'application non valide. Ajoute un alias dans config.json (« apps »).")
        cible = nom
    if os.name == "nt":
        _lancer_windows(nom, cible)
    else:
        exe = shutil.which(cible)
        if not exe:
            raise FileNotFoundError(f"Application introuvable : {cible}")
        subprocess.Popen([exe], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return f"Application lancée : {nom}"


def _apercu_fermer(ctx, a):
    return f"Fermer l'application « {a['nom']} » (les données non enregistrées peuvent être perdues)"


@outil("fermer_app", "Ferme une application en cours d'exécution (Windows).", "nom (texte, ex: chrome)", "ask", _apercu_fermer)
def t_fermer(ctx, nom):
    nom = str(nom).strip()
    exe = ctx.cfg["apps"].get(nom.lower(), nom)
    if not _NOM_SUR.match(exe):
        raise ValueError("Nom de processus non valide.")
    if not exe.lower().endswith(".exe"):
        exe += ".exe"
    if exe.lower()[:-4] in _PROTEGES:
        raise PermissionError("Processus système protégé.")
    if os.name != "nt":
        raise OSError("Fermeture d'applications disponible sous Windows uniquement.")
    r = subprocess.run(["taskkill", "/IM", exe], capture_output=True, text=True, timeout=15)
    return (r.stdout or r.stderr).strip() or "Terminé."


def _script_sur(nom):
    nom = str(nom)
    if os.sep in nom or "/" in nom or "\\" in nom or nom.startswith("."):
        raise ValueError("Donne uniquement le nom du script (dossier scripts de JARVIS).")
    p = SCRIPTS_DIR / nom
    if p.suffix.lower() not in (".py", ".bat", ".ps1") or not p.is_file():
        raise FileNotFoundError(f"Script introuvable dans {SCRIPTS_DIR} : {nom}")
    return p


def _apercu_script(ctx, a):
    p = _script_sur(a["nom"])
    debut = "\n".join(p.read_text(encoding="utf-8", errors="replace").splitlines()[:15])
    return f"Exécuter {p.name} (début du contenu) :\n{debut}"


@outil("executer_script", "Exécute un script (.py, .bat, .ps1) placé par l'utilisateur dans le dossier scripts de JARVIS.",
       "nom (texte)", "ask", _apercu_script)
def t_script(ctx, nom):
    p = _script_sur(nom)
    if p.suffix.lower() == ".py":
        if getattr(sys, "frozen", False):  # dans JARVIS.exe, sys.executable = JARVIS.exe lui-même
            py = shutil.which("py") or shutil.which("python")
            if not py:
                raise FileNotFoundError("Python n'est pas installé : impossible d'exécuter un script .py.")
            cmd = [py, "-3", str(p)] if py.lower().endswith("py.exe") else [py, str(p)]
        else:
            cmd = [sys.executable, str(p)]
    elif p.suffix.lower() == ".bat":
        cmd = ["cmd", "/c", str(p)]
    else:
        cmd = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(p)]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=60, cwd=str(SCRIPTS_DIR))
    return f"Code de sortie {r.returncode}\n{(r.stdout + r.stderr)[:3000]}"


# --------------------------------------------------------------------------
# Exécution avec permissions et journal
# --------------------------------------------------------------------------
def executer(ctx, nom, args):
    spec = REGISTRE.get(nom)
    if not spec:
        return False, f"Outil inconnu : {nom}"
    if not isinstance(args, dict):
        args = {}
    niv = niveau(ctx.cfg, nom)
    if niv == "deny":
        ctx.mem.journaliser(nom, args, "bloqué", "outil désactivé")
        return False, "Outil désactivé par l'utilisateur."
    decision = "auto"
    if niv == "ask":
        try:
            details = spec["apercu"](ctx, args) if spec["apercu"] else json.dumps(args, ensure_ascii=False)
        except Exception as e:
            return False, f"Action invalide : {e}"
        if not ctx.confirmer(nom, details):
            ctx.mem.journaliser(nom, args, "refusé", "")
            return False, "L'utilisateur a refusé l'action."
        decision = "accepté"
    try:
        res = spec["fn"](ctx, **args)
        ok = True
    except TypeError as e:
        ok, res = False, f"Arguments invalides : {e}"
    except Exception as e:
        ok, res = False, f"Erreur : {e}"
    ctx.mem.journaliser(nom, args, decision, res)
    return ok, str(res)
