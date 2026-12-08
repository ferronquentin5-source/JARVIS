"""Lumières connectées Tuya / Smart Life / LSC Smart Connect, commandées par le cloud Tuya (tinytuya).

Réglage unique : dans le dossier de JARVIS (%APPDATA%\\JARVIS), lance `python -m tinytuya wizard`.
Il crée tinytuya.json (clés du projet Tuya) et devices.json (tes ampoules et leurs noms).
Ce module lit ces deux fichiers ; aucune clé n'est écrite ailleurs.
"""
import json
import os
import re
import unicodedata

import config

CATEGORIES_LUMIERE = {"dj", "dd", "xdd", "fwd", "dc", "tgq", "tgkg", "fsd", "ykq"}
COULEURS = {"rouge": 0, "orange": 25, "jaune": 55, "vert": 120, "turquoise": 165, "cyan": 180, "bleu": 240,
            "violet": 275, "mauve": 285, "rose": 325, "magenta": 300}
MESSAGE_CONFIG = ("Les lumières ne sont pas encore reliées. Ouvre une invite de commandes dans "
                  f"{config.HOME_DIR} puis lance : python -m tinytuya wizard")


class ErreurLumiere(Exception):
    pass


def _norm(texte):
    t = unicodedata.normalize("NFD", str(texte).lower())
    return re.sub(r"[^a-z0-9]+", " ", "".join(c for c in t if unicodedata.category(c) != "Mn")).strip()


def _lire_json(nom):
    chemin = config.HOME_DIR / nom
    if not chemin.exists():
        # hébergement (pas de fichiers durables) : le même contenu peut venir d'une variable d'environnement,
        # JARVIS_TINYTUYA pour tinytuya.json et JARVIS_DEVICES pour devices.json
        brut = os.environ.get("JARVIS_" + nom.split(".")[0].upper())
        if brut:
            try:
                return json.loads(brut)
            except ValueError:
                return None
        return None
    try:
        return json.loads(chemin.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def appareils():
    """Liste des lumières [{id, name}] d'après devices.json (toutes si aucune n'est reconnue comme lumière)."""
    data = _lire_json("devices.json")
    if not isinstance(data, list):
        return []
    tous = [{"id": d["id"], "name": d.get("name") or d["id"], "category": d.get("category", "")}
            for d in data if isinstance(d, dict) and d.get("id")]
    lumieres = [d for d in tous if d["category"] in CATEGORIES_LUMIERE]
    return lumieres or tous


_CLOUD = None      # connexion Tuya gardée entre deux commandes (évite de redemander un jeton à chaque fois)
_CODES = {}        # noms de commandes de chaque ampoule, mémorisés après la première fois
_DEFAUT = {"marche": "switch_led", "lum": "bright_value_v2", "temp": "temp_value_v2",
           "couleur": "colour_data_v2", "mode": "work_mode"}


def _cloud():
    global _CLOUD
    if _CLOUD is None:
        _CLOUD = _nouveau_cloud()
    return _CLOUD


def _nouveau_cloud():
    cfg = _lire_json("tinytuya.json")
    if not cfg or not cfg.get("apiKey") or not cfg.get("apiSecret"):
        raise ErreurLumiere(MESSAGE_CONFIG)
    try:
        import tinytuya
    except ImportError:
        raise ErreurLumiere("Il manque la bibliothèque : python -m pip install tinytuya")
    return tinytuya.Cloud(apiRegion=cfg.get("apiRegion", "eu"), apiKey=cfg["apiKey"],
                          apiSecret=cfg["apiSecret"], apiDeviceID=cfg.get("apiDeviceID", ""))


def choisir(piece, liste):
    """Lumières dont le nom correspond à `piece` (vide, « toutes », « lumières » = toutes)."""
    voulu = _norm(piece or "")
    if voulu in ("", "tout", "toutes", "tous", "lumiere", "lumieres", "la lumiere", "les lumieres", "maison", "partout"):
        return list(liste)
    mots = [m for m in voulu.split() if m not in ("la", "le", "les", "l", "de", "du", "des", "lumiere", "lumieres",
                                                 "lampe", "lampes", "ampoule", "ampoules", "dans", "du", "au", "a")]
    trouves = [d for d in liste if mots and all(m in _norm(d["name"]) for m in mots)]
    if not trouves and mots:
        trouves = [d for d in liste if any(m in _norm(d["name"]) for m in mots)]
    return trouves


def _codes(statut):
    """Repère les noms de commandes de l'ampoule d'après son état (varient selon les modèles)."""
    presents = {e.get("code"): e.get("value") for e in (statut or {}).get("result", []) if isinstance(e, dict)}
    def premier(*noms):
        return next((n for n in noms if n in presents), None)
    return {
        "marche": premier("switch_led", "switch_1", "switch"),
        "lum": premier("bright_value_v2", "bright_value"),
        "temp": premier("temp_value_v2", "temp_value"),
        "couleur": premier("colour_data_v2", "colour_data"),
        "mode": premier("work_mode"),
    }


def commandes(action, valeur, codes):
    """Construit la liste de commandes Tuya pour une action. Lève ErreurLumiere si l'ampoule ne sait pas."""
    def exige(code, quoi):
        if not code:
            raise ErreurLumiere(f"Cette ampoule ne gère pas {quoi}.")
        return code
    if action == "allumer":
        return [{"code": exige(codes["marche"], "l'allumage"), "value": True}]
    if action == "eteindre":
        return [{"code": exige(codes["marche"], "l'extinction"), "value": False}]
    if action == "luminosite":
        code = exige(codes["lum"], "la luminosité")
        pct = max(1, min(100, int(valeur)))
        maxi, mini = (1000, 10) if code.endswith("_v2") else (255, 25)
        cmds = [{"code": code, "value": int(mini + (maxi - mini) * pct / 100)}]
        if codes["marche"]:
            cmds.insert(0, {"code": codes["marche"], "value": True})
        return cmds
    if action == "temperature":   # valeur : 0 = chaud, 100 = froid
        code = exige(codes["temp"], "la température de blanc")
        maxi = 1000 if code.endswith("_v2") else 255
        cmds = [{"code": code, "value": int(maxi * max(0, min(100, int(valeur))) / 100)}]
        if codes["mode"]:
            cmds.insert(0, {"code": codes["mode"], "value": "white"})
        return cmds
    if action == "couleur":
        code = exige(codes["couleur"], "les couleurs")
        teinte = COULEURS.get(_norm(valeur))
        if teinte is None:
            raise ErreurLumiere("Couleur inconnue. Essaie : " + ", ".join(COULEURS) + ".")
        pleine = 1000 if code.endswith("_v2") else 255
        cmds = [{"code": code, "value": {"h": teinte, "s": pleine, "v": pleine}}]
        if codes["mode"]:
            cmds.insert(0, {"code": codes["mode"], "value": "colour"})
        return cmds
    if action == "blanc":
        cmds = []
        if codes["mode"]:
            cmds.append({"code": codes["mode"], "value": "white"})
        return cmds + commandes("luminosite", 100, codes)
    raise ErreurLumiere(f"Action inconnue : {action}")


def piloter(action, piece="", valeur=None, cloud=None, liste=None):
    """Exécute une action sur les lumières choisies. Renvoie une phrase de résultat."""
    liste = appareils() if liste is None else liste
    if not liste:
        raise ErreurLumiere(MESSAGE_CONFIG)
    cibles = choisir(piece, liste)
    if not cibles:
        raise ErreurLumiere("Je ne trouve pas « " + str(piece) + " ». Tes lumières : " + ", ".join(d["name"] for d in liste))
    cloud = cloud or _cloud()

    def envoyer(cmds, d):
        reponse = cloud.sendcommand(d["id"], {"commands": cmds})
        if isinstance(reponse, dict) and reponse.get("success") is False:
            raise ErreurLumiere(str(reponse.get("msg") or reponse.get("Error") or "refusé par Tuya")[:120])

    def une(d):
        """Une ampoule : sans lecture d'état quand c'est possible (allumer/éteindre), pour aller vite."""
        codes = _CODES.get((id(cloud), d["id"]))
        if codes is None and action in ("allumer", "eteindre"):
            try:
                return envoyer(commandes(action, valeur, _DEFAUT), d)
            except ErreurLumiere:
                pass  # code inhabituel : on lit l'état de l'ampoule puis on réessaie
        if codes is None:
            codes = _CODES[(id(cloud), d["id"])] = _codes(cloud.getstatus(d["id"]))
        envoyer(commandes(action, valeur, codes), d)

    # toutes les ampoules en même temps : elles réagissent ensemble et sans attendre l'une après l'autre
    from concurrent.futures import ThreadPoolExecutor
    erreurs, faits = [], []
    with ThreadPoolExecutor(max_workers=min(8, len(cibles))) as pool:
        futurs = [(d, pool.submit(une, d)) for d in cibles]
        for d, f in futurs:
            try:
                f.result()
                faits.append(d["name"])
            except ErreurLumiere as e:
                erreurs.append(f"{d['name']} : {e}")
            except Exception as e:
                erreurs.append(f"{d['name']} : {type(e).__name__}")
    if not faits:
        raise ErreurLumiere(" ; ".join(erreurs))
    return ("Fait : " + ", ".join(faits) + ("." if not erreurs else ". Échec : " + " ; ".join(erreurs)))


# ------------------------------------------------------------------ langage naturel
_RE_VERBE = re.compile(r"^\W*(?:jarvis\W+)?(?:s'il te pla[iî]t\W+)?(?:(?:peux|pourrais)[- ]tu\W+|tu peux\W+)?"
                       r"(?P<verbe>allume|allumer|[ée]teins|[ée]teindre|[ée]teint|coupe|couper|mets|mettre|met|baisse|baisser|"
                       r"monte|monter|augmente|r[ée]gle)\b\s*(?P<reste>.*)$", re.I)
_MOTS_LUMIERE = re.compile(r"\b(lumi[eè]res?|lampes?|ampoules?|[ée]clairage)\b", re.I)


def interpreter(texte, liste):
    """Transforme « éteins le salon », « mets la lumière à 30 % », « chambre en bleu »… en (action, pièce, valeur).
    Renvoie None si la phrase ne parle pas de lumières (elle ira alors à l'IA)."""
    m = _RE_VERBE.match(texte.strip())
    if not m:
        return None
    verbe, reste = _norm(m.group("verbe")), m.group("reste").strip(" .!?")
    noms = {mot for d in liste for mot in _norm(d["name"]).split() if len(mot) > 2}
    parle_lumiere = bool(_MOTS_LUMIERE.search(reste)) or any(mot in _norm(reste).split() for mot in noms)
    if not parle_lumiere:
        return None
    pct = re.search(r"(\d{1,3})\s*(?:%|pour ?cent)", reste)
    couleur = next((c for c in COULEURS if re.search(rf"\b{c}\b", _norm(reste))), None)
    brut = _norm(reste)
    piece = re.sub(r"\b(a|en|au|sur)?\s*\d{1,3}\s*(pour cent|pourcent)?\b|\ben\s+\w+$|\b(lumieres?|lampes?|ampoules?|eclairage)\b|\b(la|le|les|l|de|du|des|dans|ma|mon|mes)\b",
                   " ", brut)
    if couleur:
        piece = re.sub(rf"\b{couleur}\b", " ", piece)
    piece = re.sub(r"\b(chaude?|froide?|blanche?|max|maximum|fond|moitie|a)\b", " ", piece).strip()
    piece = re.sub(r"\s+", " ", piece)
    if couleur:
        return ("couleur", piece, couleur)
    if re.search(r"\bblanche?\b", brut):
        return ("blanc", piece, None)
    if re.search(r"\bchaude?\b", brut):
        return ("temperature", piece, 0)
    if re.search(r"\bfroide?\b", brut):
        return ("temperature", piece, 100)
    if pct:
        return ("luminosite", piece, int(pct.group(1)))
    if verbe in ("eteins", "eteindre", "eteint", "coupe", "couper"):
        return ("eteindre", piece, None)
    if verbe in ("allume", "allumer", "mets", "mettre", "met"):
        return ("allumer", piece, None)
    if verbe in ("baisse", "baisser"):
        return ("luminosite", piece, 30)
    if verbe in ("monte", "monter", "augmente"):
        return ("luminosite", piece, 100)
    return None
