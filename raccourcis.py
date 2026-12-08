"""Commandes directes de JARVIS (sans passer par l'IA : instantané, fiable, ne consomme aucun quota).

 1. Volume du PC       « monte le volume », « volume à 40 % », « coupe le son »
 2. Musique / médias   « pause », « reprends la musique », « musique suivante », « précédent »
 3. Météo              « quel temps fait-il ? », « météo à Nantes demain » (Open-Meteo, gratuit, sans clé)
 4. Minuteur / rappel  « minuteur de 10 minutes », « rappelle-moi dans 1 heure d'appeler Paul »
 5. Ambiances lumière  « mode film », « ambiance nuit », « mode lecture », « mode fête »

traiter(texte, ctx) renvoie la phrase à dire, ou None si la phrase n'est pas pour ce module.
"""
import json
import re
import time
import unicodedata
import urllib.parse
import urllib.request

import config


def _norm(t):
    t = unicodedata.normalize("NFD", str(t).lower().replace("’", "'"))
    return re.sub(r"[^a-z0-9'%]+", " ", "".join(c for c in t if unicodedata.category(c) != "Mn")).strip()


# ---------------------------------------------------------------- touches du clavier (Windows)
VK_MUTE, VK_BAS, VK_HAUT = 0xAD, 0xAE, 0xAF
VK_SUIVANT, VK_PRECEDENT, VK_LECTURE = 0xB0, 0xB1, 0xB3


def _touche(code, fois=1):
    """Simule l'appui sur une touche multimédia du clavier (fonctionne avec Spotify, YouTube, le volume Windows…)."""
    import ctypes
    if not hasattr(ctypes, "windll"):
        raise RuntimeError("Cette commande ne fonctionne que sous Windows.")
    for _ in range(fois):
        ctypes.windll.user32.keybd_event(code, 0, 0, 0)
        ctypes.windll.user32.keybd_event(code, 0, 2, 0)


# ---------------------------------------------------------------- 1. volume (1 appui = 2 % sous Windows)
def volume(action, pct=None, touche=_touche):
    if action == "muet":
        touche(VK_MUTE)
        return "Son coupé."
    if action == "son":
        touche(VK_MUTE)
        return "Son rétabli."
    if action == "regler":
        pct = max(0, min(100, int(pct)))
        touche(VK_BAS, 50)           # on descend tout en bas puis on remonte au niveau voulu
        if pct:
            touche(VK_HAUT, round(pct / 2))
        return f"Volume à {pct} %."
    pas = max(1, round((pct or 10) / 2))
    touche(VK_HAUT if action == "monter" else VK_BAS, pas)
    return "Volume augmenté." if action == "monter" else "Volume baissé."


_NOMBRES = (("quatre vingt dix", 90), ("quatre vingts", 80), ("quatre vingt", 80), ("soixante dix", 70), ("soixante", 60),
            ("cinquante", 50), ("quarante", 40), ("trente", 30), ("vingt", 20), ("quinze", 15), ("dix", 10), ("cent", 100))
_HAUT = r"\b(monte|monter|montez|augmente|augmenter|hausse|hausser|remonte|remonter)\b|\bplus (fort|haut)\b|\bplus (de )?(son|volume)\b"
_BAS = r"\b(baisse|baisser|diminue|diminuer|reduis|reduire|descends|descendre)\b|\bmoins (fort|haut)\b|\bplus bas\b|\bmoins de (son|volume)\b"


def _nombre(n):
    m = re.search(r"\b(\d{1,3})\s*(?:%|pour ?cent)?", n)
    if m:
        return int(m.group(1)), n[max(0, m.start() - 4):m.start()]
    for mot, val in _NOMBRES:
        m = re.search(r"\b" + mot + r"\b", n)
        if m:
            return val, n[max(0, m.start() - 4):m.start()]
    return None


def _commande_volume(n, touche):
    if not (re.search(r"\b(volume|son)\b", n) or re.search(r"\b(plus|moins) fort\b", n)):
        return None
    haut, bas = re.search(_HAUT, n), re.search(_BAS, n)
    nb = _nombre(n)
    if re.search(r"\b(a fond|au max|au maximum|maximum|max)\b", n):
        return volume("regler", 100, touche)
    if re.search(r"\b(au min|au minimum|minimum)\b", n):
        return volume("regler", 0, touche)
    if re.search(r"\b(a moitie|moitie)\b", n):
        return volume("regler", 50, touche)
    if nb and (haut or bas) and re.search(r"\bde\s*$", nb[1]):          # « baisse le volume de 20 » = un pas de 20 %
        return volume("monter" if haut else "baisser", nb[0], touche)
    if nb and not (haut or bas) or nb and re.search(r"\b(a|sur|au)\s*$", nb[1]):   # « volume à 40 », « règle le volume sur 30 »
        return volume("regler", nb[0], touche)
    if haut:
        return volume("monter", 30 if re.search(r"\b(beaucoup|a fond)\b", n) else 10, touche)
    if bas:
        return volume("baisser", 30 if re.search(r"\bbeaucoup\b", n) else 10, touche)
    if re.search(r"\b(remets?|retablis|reactive|reactiver|rallume)\b", n):
        return volume("son", touche=touche)
    if re.search(r"\b(coupe|couper|mute)\b|\bsourdine\b|\bmuet\b", n):
        return volume("muet", touche=touche)
    return None


# ---------------------------------------------------------------- 2. médias
def _commande_media(n, touche):
    court = len(n.split()) <= 5
    if court and re.search(r"\b(musique|chanson|morceau|titre|piste)\s+suivante?\b|\bsuivante?$|\bprochaine?\b.*\b(musique|chanson|titre)\b|"
                           r"\bchange de (musique|chanson|morceau)\b|\bpasse (la |cette )?(musique|chanson|morceau)\b", n):
        touche(VK_SUIVANT)
        return "Suivant."
    if court and re.search(r"\b(precedente?|reviens)\b|\b(musique|chanson) d'avant\b", n):
        touche(VK_PRECEDENT)
        return "Précédent."
    if re.search(r"\b(coupe|eteins|arrete|stopp?e?)\b.*\b(musique|chanson|lecture)\b|\bmets? (la |en )?pause\b|"
                 r"\bpause\b.*\b(musique|chanson|lecture)\b|^pause$", n):
        touche(VK_LECTURE)
        return "Pause."
    if re.search(r"\b(reprends?|relance|continue|remets?|mets|lance|joue)\b.*\b(la )?(musique|lecture|chanson)\b|^(play|reprends|lecture)$", n):
        touche(VK_LECTURE)
        if re.match(r"^(lance|mets?|joue)\b", n):
            return "Je relance la lecture. Si rien ne démarre, dis-moi un titre, par exemple « joue Blinding Lights »."
        return "C'est reparti."
    return None


# ---------------------------------------------------------------- 2b. lancer un morceau précis
RE_TITRE = re.compile(
    r"^\W*(?:jarvis\W+)?(?:s'il te pla[iî]t\W+)?(?:(?:peux|pourrais)[- ]tu\W+|tu peux\W+)?"
    r"(?:(?:mets|met|mettre|lance|lancer|joue|jouer|passe|passer)(?:[- ]moi)?|je veux [eé]couter|[eé]coute|[eé]couter)\s+"
    r"(?P<reste>.+?)\s*[.!?]*$", re.I)
GENERIQUE = re.compile(r"^(?:(?:de |d')?(?:la |le |les |l')?(?:musique|chanson|titre|morceau|son|lecture)s?)$", re.I)


def titre_demande(texte):
    """« joue Blinding Lights de The Weeknd » → ('Blinding Lights de The Weeknd', 'youtube'). None si ce n'est pas une demande de morceau."""
    m = RE_TITRE.match(texte.strip())
    if not m:
        return None
    reste = m.group("reste")
    verbe_joue = bool(re.match(r"^\W*(?:jarvis\W+)?(?:(?:peux|pourrais)[- ]tu\W+|tu peux\W+)?(?:joue|jouer|[eé]coute|[eé]couter|je veux)", texte.strip(), re.I))
    service = "youtube"
    if re.search(r"\bsur spotify\b", reste, re.I):
        service = "spotify"
    reste = re.sub(r"\s*\b(?:sur|avec|dans)\s+(?:spotify|youtube|you tube)\b", "", reste, flags=re.I)
    # on exige un mot « musique/chanson/titre… », ou le verbe « joue/écoute » (pour ne pas confondre avec « mets la télé »)
    m2 = re.match(r"^(?:(?:de la|de|du|des|la|le|les|l')\s*)?(?:musique|chanson|titre|morceau|son)s?\s*(?:de |d'|du |: |:)?\s*(?P<t>.*)$", reste, re.I)
    if m2:
        titre = m2.group("t").strip()
    elif verbe_joue:
        titre = re.sub(r"^(?:du|de la|des|de l'|le|la|les|l')\s*", "", reste, flags=re.I).strip()
    else:
        return None
    if not titre or GENERIQUE.match(titre) or re.match(r"^[aà]\s", titre, re.I) or len(titre) > 90:   # « joue à minecraft » n'est pas une musique
        return None
    return titre, service


def _trouver_video(titre, lire_page):
    """Premier résultat YouTube pour `titre` → (identifiant, titre de la vidéo) ou None."""
    html = lire_page("https://www.youtube.com/results?search_query=" + urllib.parse.quote(titre))
    m = re.search(r'"videoRenderer":\{"videoId":"([\w-]{11})"', html)
    if not m:
        return None
    t = re.search(r'"title":\{"runs":\[\{"text":"(.*?)"\}', html[m.end():m.end() + 3000])
    nom = t.group(1) if t else titre
    try:
        nom = json.loads('"' + nom + '"')
    except ValueError:
        pass
    return m.group(1), nom


def _page(url):
    req = urllib.request.Request(url, headers={
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36",
        "Accept-Language": "fr-FR,fr;q=0.9", "Cookie": "CONSENT=YES+1; SOCS=CAI"})
    with urllib.request.urlopen(req, timeout=15) as r:
        return r.read().decode("utf-8", "replace")


def _ouvrir(url):
    import os
    import webbrowser
    if url.startswith("spotify:") and hasattr(os, "startfile"):
        os.startfile(url)
    else:
        webbrowser.open(url)


def lancer_morceau(titre, service="youtube", lire_page=_page, ouvrir=_ouvrir):
    if service == "spotify":
        ouvrir("spotify:search:" + urllib.parse.quote(titre))
        return f"J'ai ouvert la recherche Spotify pour {titre}. Spotify ne me laisse pas lancer le morceau tout seul : clique sur lecture."
    try:
        trouve = _trouver_video(titre, lire_page)
    except Exception:
        trouve = None
    if not trouve:
        ouvrir("https://www.youtube.com/results?search_query=" + urllib.parse.quote(titre))
        return f"Je n'ai pas pu lancer {titre} directement : j'ai ouvert la recherche YouTube."
    ouvrir("https://www.youtube.com/watch?v=" + trouve[0])
    return f"Je lance : {trouve[1]}."


# ---------------------------------------------------------------- 3. météo
CODES_METEO = {0: "grand soleil", 1: "plutôt dégagé", 2: "partiellement nuageux", 3: "couvert", 45: "brouillard", 48: "brouillard givrant",
               51: "bruine légère", 53: "bruine", 55: "bruine forte", 61: "pluie faible", 63: "pluie", 65: "forte pluie",
               66: "pluie verglaçante", 67: "pluie verglaçante", 71: "neige faible", 73: "neige", 75: "forte neige", 77: "grains de neige",
               80: "averses", 81: "averses", 82: "fortes averses", 85: "averses de neige", 86: "averses de neige",
               95: "orage", 96: "orage avec grêle", 99: "orage avec grêle"}


def _json(url):
    req = urllib.request.Request(url, headers={"User-Agent": "JARVIS/0.1"})
    with urllib.request.urlopen(req, timeout=15) as r:
        return json.loads(r.read().decode("utf-8"))


def meteo(ville, demain=False, lire=_json):
    geo = lire("https://geocoding-api.open-meteo.com/v1/search?count=1&language=fr&name=" + urllib.parse.quote(ville))
    if not geo.get("results"):
        return f"Je ne trouve pas la ville « {ville} »."
    lieu = geo["results"][0]
    d = lire("https://api.open-meteo.com/v1/forecast?latitude=%s&longitude=%s&timezone=auto&forecast_days=2"
             "&current=temperature_2m,apparent_temperature,weather_code,wind_speed_10m"
             "&daily=weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max"
             % (lieu["latitude"], lieu["longitude"]))
    j = 1 if demain else 0
    jour = d["daily"]
    mini, maxi = round(jour["temperature_2m_min"][j]), round(jour["temperature_2m_max"][j])
    pluie = (jour.get("precipitation_probability_max") or [None, None])[j]
    ciel = CODES_METEO.get(jour["weather_code"][j], "temps variable")
    fin = f" Risque de pluie : {pluie} %." if pluie is not None and pluie >= 30 else ""
    if demain:
        return f"Demain à {lieu['name']} : {ciel}, de {mini} à {maxi} degrés.{fin}"
    c = d["current"]
    actuel = CODES_METEO.get(c["weather_code"], "temps variable")
    return (f"À {lieu['name']}, il fait {round(c['temperature_2m'])} degrés, {actuel}"
            f" (ressenti {round(c['apparent_temperature'])}). Aujourd'hui de {mini} à {maxi}.{fin}")


def _commande_meteo(texte, n, cfg, lire):
    if not re.search(r"\b(meteo|quel temps|temps fait|va t il pleuvoir|il pleut|il fait (?:chaud|froid|beau|combien)|"
                     r"quelle (?:est la )?temperature)\b", n):
        return None
    demain = bool(re.search(r"\bdemain\b", n))
    m = re.search(r"\b(?:à|a|de|pour|sur|en|au)\s+([A-Za-zÀ-ÿ][A-Za-zÀ-ÿ' -]{1,30}?)\s*(?:aujourd'hui|demain|ce soir|maintenant|\?|\.|!|$)",
                  texte.strip(), re.I)
    ville = None
    if m and _norm(m.group(1)) not in ("", "la maison", "l'exterieur", "dehors", "moment", "la", "le"):
        ville = m.group(1).strip()
        if not cfg.get("ville"):
            cfg["ville"] = ville
            try:
                config.sauver(cfg)
            except OSError:
                pass
    ville = ville or cfg.get("ville")
    if not ville:
        return "Dis-moi pour quelle ville, par exemple « météo à Nantes ». Je m'en souviendrai."
    try:
        return meteo(ville, demain, lire)
    except Exception:
        return "Je n'arrive pas à joindre le service météo pour le moment."


# ---------------------------------------------------------------- 4. minuteur / rappel
_UNITE = {"h": 3600, "heure": 3600, "heures": 3600, "min": 60, "minute": 60, "minutes": 60, "mn": 60,
          "s": 1, "sec": 1, "seconde": 1, "secondes": 1}
_DUREE = r"(\d+)\s*(heures?|h|minutes?|min|mn|secondes?|sec|s)\b"


def duree_secondes(n):
    """« 1 heure 30 », « 10 minutes », « 90 secondes », « une demi heure » → secondes (ou None)."""
    n = re.sub(r"\bune? demi[- ]?heure\b", "30 minutes", n)
    n = re.sub(r"\bun quart d'heure\b", "15 minutes", n)
    n = re.sub(r"\b(\d+) heures? et demie?\b", lambda m: f"{int(m.group(1))} heures 30 minutes", n)
    n = re.sub(r"\bune heure\b", "1 heure", n)
    n = re.sub(r"\bune minute\b", "1 minute", n)
    total = sum(int(m.group(1)) * _UNITE[m.group(2)] for m in re.finditer(_DUREE, n))
    m = re.search(r"(\d+)\s*(?:heures?|h)\s+(\d{1,2})\b(?!\s*(?:heures?|h|min|mn|s|sec))", n)  # « 1 heure 30 »
    if m:
        total += int(m.group(2)) * 60
    return total or None


def _commande_minuteur(texte, n, ctx):
    if not re.search(r"\b(minuteur|timer|chrono|chronometre|reveille moi|rappelle moi|previens moi|alarme|dans \d+)\b", n):
        return None
    secondes = duree_secondes(n)
    if not secondes:
        return None
    if secondes > 24 * 3600:
        return "C'est trop long pour un minuteur : dis-moi plutôt une date de rappel."
    objet = None
    if re.search(r"\b(rappelle|previens)[- ]moi\b", texte, re.I):
        reste = re.sub(r"(?i)\b(rappelle[- ]moi|previens[- ]moi|dans)\b|" + _DUREE + r"|\bune? (demi[- ]heure|heure|minute)\b|"
                       r"\bun quart d'heure\b|\bet demie?\b|\bjarvis\b", " ", texte)
        reste = re.sub(r"^\W*(de|d'|d’|que|qu'|qu’)\s*", "", reste.strip(" .!?,"), flags=re.I).strip(" .!?,")
        objet = reste if len(reste) > 2 else None
    ts = time.time() + secondes
    ctx.mem.ajouter_rappel(ts, (objet or "Le minuteur est terminé.")[:300])
    h, r = divmod(secondes, 3600)
    mn, s = divmod(r, 60)
    morceaux = [f"{h} heure{'s' if h > 1 else ''}" if h else "", f"{mn} minute{'s' if mn > 1 else ''}" if mn else "",
                f"{s} seconde{'s' if s > 1 else ''}" if s else ""]
    return "C'est parti : " + " ".join(x for x in morceaux if x) + "."


# ---------------------------------------------------------------- 5. ambiances lumière
AMBIANCES = {
    "film": [("luminosite", "", 12), ("temperature", "", 0)],
    "cinema": [("luminosite", "", 12), ("temperature", "", 0)],
    "nuit": [("luminosite", "", 3), ("temperature", "", 0)],
    "dodo": [("luminosite", "", 3), ("temperature", "", 0)],
    "lecture": [("luminosite", "", 80), ("temperature", "", 55)],
    "travail": [("luminosite", "", 100), ("temperature", "", 100)],
    "detente": [("luminosite", "", 40), ("temperature", "", 5)],
    "relax": [("luminosite", "", 40), ("temperature", "", 5)],
    "romantique": [("luminosite", "", 20), ("couleur", "", "rose")],
    "reveil": [("luminosite", "", 70), ("temperature", "", 30)],
    "gaming": [("luminosite", "", 40), ("couleur", "", "violet")],
}


def _commande_ambiance(n, ctx, executer):
    m = re.search(r"\b(?:mode|ambiance|scene)\s+(?:de\s+|d')?(?:la\s+|le\s+)?(\w+)", n)
    if not m:
        return None
    nom = m.group(1)
    if nom in ("fete", "soiree", "party", "disco"):
        return _fete(ctx, executer)
    etapes = AMBIANCES.get(nom)
    if not etapes:
        return None
    for action, piece, valeur in etapes:
        ok, res = executer(ctx, "lumiere", {"action": action, "piece": piece, "valeur": valeur})
        if not ok:
            return res.removeprefix("Erreur : ")
    return f"Ambiance {nom}."


def _fete(ctx, executer):
    """Une couleur différente par ampoule."""
    import lumieres
    liste = lumieres.appareils()
    if not liste:
        return lumieres.MESSAGE_CONFIG
    couleurs = ["violet", "bleu", "rose", "cyan", "orange", "vert"]
    for i, d in enumerate(liste):
        ok, res = executer(ctx, "lumiere", {"action": "couleur", "piece": d["name"], "valeur": couleurs[i % len(couleurs)]})
        if not ok:
            return res.removeprefix("Erreur : ")
    return "Mode fête !"


def _commande_version(n):
    if re.search(r"\b(quelle|quel|ta|ton|votre) (est )?(la )?version\b|\bversion (es tu|tu es|de jarvis|actuelle)\b|\ben quelle version\b|\bquelle version\b", n):
        import version
        return f"Je suis {version.NOM}."
    return None


def _commande_titre(texte, lire_page, ouvrir):
    demande = titre_demande(texte)
    return lancer_morceau(demande[0], demande[1], lire_page, ouvrir) if demande else None


# ---------------------------------------------------------------- point d'entrée
def traiter(texte, ctx, touche=_touche, lire=_json, executer=None, lire_page=_page, ouvrir=_ouvrir):
    """Renvoie la phrase à dire si la demande est prise en charge ici, sinon None."""
    if executer is None:
        import outils
        executer = outils.executer
    n = _norm(texte)
    if not n or len(n) > 120:
        return None
    n = re.sub(r"^(jarvis )?(s'il te plait )?(peux tu |pourrais tu |tu peux )?", "", n)
    try:
        for essai in (lambda: _commande_version(n),
                      lambda: _commande_ambiance(n, ctx, executer),
                      lambda: _commande_minuteur(texte, n, ctx),
                      lambda: _commande_meteo(texte, n, ctx.cfg, lire),
                      lambda: _commande_volume(n, touche),
                      lambda: _commande_titre(texte, lire_page, ouvrir),
                      lambda: _commande_media(n, touche)):
            reponse = essai()
            if reponse:
                return reponse
    except RuntimeError as e:
        return str(e)
    except Exception as e:
        return f"Je n'ai pas réussi : {type(e).__name__}."
    return None
