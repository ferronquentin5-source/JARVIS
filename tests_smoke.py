"""Test de fumée : lance avec  python tests_smoke.py  (aucune clé API nécessaire)."""
import os
import sys
import tempfile
from pathlib import Path

tmp = Path(tempfile.mkdtemp())
os.environ["JARVIS_HOME"] = str(tmp / "cfg")
sys.path.insert(0, str(Path(__file__).parent))

import cerveau  # noqa: E402
import config  # noqa: E402
import jarvis  # noqa: E402
import outils  # noqa: E402

travail = tmp / "perso"
travail.mkdir()
(travail / "photo.jpg").write_text("x")
(travail / "facture.pdf").write_text("x")
(travail / "notes.txt").write_text("bonjour")
(travail / "inconnu.xyz").write_text("x")

j = jarvis.Jarvis()
j.cfg["dossiers_autorises"] = [str(travail)]
reponses_confirmation = []
j.ctx.confirmer = lambda titre, details: (reponses_confirmation.append((titre, details)), True)[1]


def ok(cond, msg):
    print(("OK   " if cond else "ECHEC"), msg)
    if not cond:
        ok.echecs += 1


ok.echecs = 0

# parse_actions
texte, acts = cerveau.parse_actions('Je lis.\n<action>{"outil":"heure","args":{}}</action>\n<action>pas du json</action>')
ok(texte == "Je lis." and acts[0] == ("heure", {}) and acts[1][0] is None, "parse_actions")

# outils de base
r = outils.executer(j.ctx, "heure", {})
ok(r[0], "outil heure")
ok(not outils.executer(j.ctx, "inconnu", {})[0], "outil inconnu refusé")
ok(not outils.executer(j.ctx, "heure", {"bidon": 1})[0], "arguments invalides refusés")

# fichiers + sécurité des chemins
ok(outils.executer(j.ctx, "lire_fichier", {"chemin": str(travail / "notes.txt")})[1] == "bonjour", "lecture fichier")
ok(not outils.executer(j.ctx, "lire_fichier", {"chemin": "/etc/passwd"})[0], "chemin hors zone refusé")
ok(not outils.executer(j.ctx, "lire_fichier", {"chemin": str(config.HOME_DIR / "config.json")})[0], "config protégée")
ok(outils.executer(j.ctx, "creer_fichier", {"chemin": str(travail / "nouveau.txt"), "contenu": "salut"})[0], "création fichier (confirmée)")
ok(not outils.executer(j.ctx, "creer_fichier", {"chemin": str(travail / "nouveau.txt"), "contenu": "écrase"})[0], "pas d'écrasement")
ok(not outils.executer(j.ctx, "creer_fichier", {"chemin": str(travail / "x.bat"), "contenu": "del"})[0], "création .bat refusée")
ok("facture.pdf" in outils.executer(j.ctx, "chercher_fichiers", {"motif": "*.pdf", "dossier": str(travail)})[1], "recherche fichiers")

# rangement + annulation
res = outils.executer(j.ctx, "organiser_dossier", {"chemin": str(travail)})
ok(res[0] and (travail / "Images" / "photo.jpg").exists() and (travail / "Autres" / "inconnu.xyz").exists(), "rangement")
outils.annuler_dernier_rangement(j.ctx)
ok((travail / "photo.jpg").exists(), "annulation du rangement")

# refus de l'utilisateur
j.ctx.confirmer = lambda t, d: False
ok(not outils.executer(j.ctx, "retenir", {"texte": "x"})[0] and not j.mem.faits(), "refus utilisateur respecté")
j.ctx.confirmer = lambda t, d: True
ok(outils.executer(j.ctx, "retenir", {"texte": "aime le café"})[0] and len(j.mem.faits()) == 1, "mémorisation")

# permission deny
j.cfg["permissions"]["heure"] = "deny"
ok(not outils.executer(j.ctx, "heure", {})[0], "permission deny")
j.cfg["permissions"].clear()

# rappels
ok(outils.executer(j.ctx, "rappel_creer", {"texte": "test", "dans_minutes": 10})[0], "rappel créé")
ok(not outils.executer(j.ctx, "rappel_creer", {"texte": "test"})[0], "rappel sans heure refusé")

# journal
ok(len(j.mem.journal(50)) >= 10, "journal alimenté")

# boucle de conversation avec faux modèle
scenario = iter([
    'Je regarde l\'heure.\n<action>{"outil":"heure","args":{}}</action>',
    "Il est bien l'heure, ravi de t'aider.",
])
j.cerveau.completer = lambda messages: next(scenario)
j.converser("quelle heure est-il ?")
ok(j.historique[-1]["role"] == "assistant" and "ravi" in j.historique[-1]["content"], "boucle conversation + outil")

# nettoyage des réponses : plus de liens ni de markdown
brut = "**Paris** est la capitale. Voir [Wikipédia](https://fr.wikipedia.org/wiki/Paris) ou https://exemple.com/x\n- point"
propre = cerveau.nettoyer_reponse(brut)
ok("http" not in propre and "**" not in propre and "Paris est la capitale." in propre and "Wikipédia" in propre, "nettoyage des liens")
ok(cerveau.nettoyer_reponse("<think>hmm</think>Salut") == "Salut", "pensée du modèle retirée")

# recherche_web ne doit plus ouvrir de navigateur
import webbrowser
ouvertures = []
webbrowser.open = lambda *a, **k: ouvertures.append(a)
outils._duckduckgo = lambda q: ["Résultat test."]
r = outils.t_recherche(j.ctx, "test")
ok(r == "Résultat test." and not ouvertures, "recherche_web renvoie du texte sans ouvrir le navigateur")

# réglage de vitesse Groq
corps = cerveau.Cerveau._corps_openai("groq", "openai/gpt-oss-120b", "sys", [{"role": "user", "content": "x"}])
ok(corps["reasoning_effort"] == "low" and corps["max_tokens"] <= 400, "réglage vitesse Groq")

# orbe : géométrie
import orbe
o = orbe.Orbe()
for etat in ("ready", "listening", "speaking", "thinking", "transcribing"):
    for _ in range(20):
        o.mettre_a_jour(1 / 30, etat, 0.3)
    pts = o.points()
    ok(len(pts) == o.nombre and all(abs(p[0]) < 2.2 and abs(p[1]) < 2.2 for p in pts) and len(o.filaments()) == orbe.NB_FILAMENTS, f"orbe état {etat}")

# ouverture directe d'applications
import re as _re
lances = []
outils.REGISTRE["ouvrir_app"]["fn"] = lambda ctx, nom: lances.append(nom) or f"Application lancée : {nom}"
for phrase, attendu in (("Ouvre Chrome.", "Chrome"), ("peux-tu lancer le bloc-notes ?", "bloc-notes"),
                        ("Jarvis, ouvre l'application Spotify s'il te plaît", "Spotify"), ("Lance discord", "discord")):
    lances.clear()
    ok(j.ouverture_directe(phrase) and lances == [attendu], f"ouverture directe : {phrase}")
lances.clear()
ok(not j.ouverture_directe("ouvre le fichier notes") and not j.ouverture_directe("quelle heure est-il") and not lances, "ouverture directe : pas de faux positif")

# recherche d'un raccourci du menu Démarrer
demarrer = tmp / "demarrer" / "Sous-dossier"
demarrer.mkdir(parents=True)
(demarrer / "Spotify Premium.lnk").write_text("x")
(demarrer / "Discord.lnk").write_text("x")
ok(outils._trouver_raccourci("discord", [str(tmp / "demarrer")]).endswith("Discord.lnk"), "raccourci Démarrer trouvé")
ok(outils._trouver_raccourci("Déscord", [str(tmp / "demarrer")]) is None and outils._trouver_raccourci("spotify", [str(tmp / "demarrer")]), "raccourci : accents et correspondance partielle")

# lumières Tuya (cloud simulé)
import lumieres, json as _json
config.HOME_DIR.mkdir(parents=True, exist_ok=True)
(config.HOME_DIR / "devices.json").write_text(_json.dumps([
    {"id": "a1", "name": "Salon plafonnier", "category": "dj"}, {"id": "b2", "name": "Chambre", "category": "dj"},
    {"id": "c3", "name": "Prise cafetiere", "category": "cz"}]), encoding="utf-8")
liste = lumieres.appareils()
ok([d["id"] for d in liste] == ["a1", "b2"], "lumières : seules les ampoules sont gardées")
for phrase, attendu in (("Éteins le salon", ("eteindre", "salon", None)), ("allume les lumières", ("allumer", "", None)),
                        ("mets la lumière de la chambre à 30 %", ("luminosite", "chambre", 30)),
                        ("mets le salon en bleu", ("couleur", "salon", "bleu")),
                        ("allume la lumière chaude", ("temperature", "", 0))):
    ok(lumieres.interpreter(phrase, liste) == attendu, f"lumières : « {phrase} » → {lumieres.interpreter(phrase, liste)}")
ok(lumieres.interpreter("allume la télé", liste) is None and lumieres.interpreter("quelle heure est-il", liste) is None,
   "lumières : pas de faux positif")
class FauxCloud:
    envoyes = []
    def getstatus(self, i): return {"result": [{"code": "switch_led", "value": False}, {"code": "bright_value_v2", "value": 100},
                                               {"code": "colour_data_v2", "value": {}}, {"code": "work_mode", "value": "white"}]}
    def sendcommand(self, i, c): self.envoyes.append((i, c["commands"])); return {"success": True}
fc = FauxCloud()
lumieres.piloter("luminosite", "chambre", 50, cloud=fc, liste=liste)
ok(fc.envoyes == [("b2", [{"code": "switch_led", "value": True}, {"code": "bright_value_v2", "value": 505}])], "lumières : commande de luminosité")
fc.envoyes.clear(); lumieres.piloter("couleur", "salon", "rouge", cloud=fc, liste=liste)
ok(fc.envoyes[0][1][1]["value"] == {"h": 0, "s": 1000, "v": 1000}, "lumières : couleur rouge")
try:
    lumieres.piloter("allumer", "garage", cloud=fc, liste=liste); ok(False, "pièce inconnue")
except lumieres.ErreurLumiere as e:
    ok("garage" in str(e), "lumières : pièce inconnue signalée")

# nouveautés : commandes directes
import raccourcis
touches = []
tch = lambda code, fois=1: touches.append((code, fois))
def dit(phrase, **kw):
    touches.clear()
    return raccourcis.traiter(phrase, j.ctx, touche=tch, **kw)
ok(dit("monte le volume") == "Volume augmenté." and touches == [(raccourcis.VK_HAUT, 5)], "volume : monter")
ok(dit("mets le volume à 40 %") == "Volume à 40 %." and touches == [(raccourcis.VK_BAS, 50), (raccourcis.VK_HAUT, 20)], "volume : régler")
ok(dit("coupe le son") == "Son coupé." and touches == [(raccourcis.VK_MUTE, 1)], "volume : muet")
ok(dit("mets le son à fond") == "Volume à 100 %." and touches == [(raccourcis.VK_BAS, 50), (raccourcis.VK_HAUT, 50)], "volume : à fond")
ok(dit("musique suivante") == "Suivant." and touches == [(raccourcis.VK_SUIVANT, 1)], "média : suivant")
ok(dit("mets pause") == "Pause." and dit("reprends la musique") == "C'est reparti.", "média : pause / reprise")
ok(dit("quelle heure est-il") is None and dit("ouvre chrome") is None and dit("quel est le plus grand pays") is None, "raccourcis : pas de faux positif")
ok(raccourcis.duree_secondes("minuteur 1 heure 30") == 5400 and raccourcis.duree_secondes("une demi heure") == 1800
   and raccourcis.duree_secondes("90 secondes") == 90 and raccourcis.duree_secondes("bonjour") is None, "minuteur : durées")
avant = len(j.mem.rappels_en_attente())
ok("10 minutes" in dit("mets un minuteur de 10 minutes") and len(j.mem.rappels_en_attente()) == avant + 1, "minuteur : créé")
dit("rappelle-moi dans 1 heure d'appeler Paul")
ok(j.mem.rappels_en_attente()[-1][2] == "appeler Paul", "rappel : objet extrait")
def faux_web(url):
    if "geocoding" in url:
        return {"results": [{"name": "Nantes", "latitude": 47.2, "longitude": -1.5}]}
    return {"current": {"temperature_2m": 11.4, "apparent_temperature": 9.2, "weather_code": 3, "wind_speed_10m": 10},
            "daily": {"weather_code": [3, 61], "temperature_2m_max": [13, 12], "temperature_2m_min": [7, 8], "precipitation_probability_max": [10, 70]}}
r = dit("quel temps fait-il à Nantes ?", lire=faux_web)
ok(r.startswith("À Nantes, il fait 11 degrés, couvert") and j.cfg.get("ville") == "Nantes", "météo : aujourd'hui + ville mémorisée")
ok("pluie" in dit("météo demain", lire=faux_web) and "70 %" in dit("météo demain", lire=faux_web), "météo : demain avec ville mémorisée")
appels_l = []
def faux_exec(ctx, nom, args):
    appels_l.append((args["action"], args["valeur"])); return True, "ok"
ok(dit("mode film", executer=faux_exec) == "Ambiance film." and appels_l == [("luminosite", 12), ("temperature", 0)], "ambiance : film")
appels_l.clear()
ok(dit("mode fête", executer=faux_exec) == "Mode fête !" and [a for a, _ in appels_l] == ["couleur", "couleur"], "ambiance : fête (une couleur par ampoule)")
ok(dit("mode avion", executer=faux_exec) is None, "ambiance : mode inconnu ignoré")

import version
ok(all(dit(p) == f"Je suis JARVIS v{version.VERSION}." for p in ("quelle version es-tu ?", "tu es en quelle version", "c'est quoi ta version", "Jarvis, quelle est ta version")), "version : réponse directe")
ok(f"v{version.VERSION}" in j.cerveau.prompt_systeme(), "version : connue de l'IA")
import son
ok(son.analyser("0.347\r\n") == 0.347 and son.analyser("abc") is None and son.analyser("9.0") is None, "son : lecture du vu-mètre")
suivi = son.SuiviSon(); suivi.valeurs.extend([0.1, 0.5])
ok(suivi.lire() == [0.1, 0.5] and suivi.lire() == [], "son : valeurs transmises une seule fois")
import base64
ok(base64.b64encode(son.SCRIPT.encode("utf-16-le")) and "IAudioMeterInformation" in son.SCRIPT and "InvariantCulture" in son.SCRIPT, "son : script PowerShell prêt")
# lancer un morceau
ok(raccourcis.titre_demande("Joue Blinding Lights de The Weeknd") == ("Blinding Lights de The Weeknd", "youtube")
   and raccourcis.titre_demande("mets la chanson Tout oublier") == ("Tout oublier", "youtube")
   and raccourcis.titre_demande("mets de la musique de Daft Punk sur Spotify") == ("Daft Punk", "spotify")
   and raccourcis.titre_demande("écoute du Jul") == ("Jul", "youtube"), "morceau : titre extrait")
ok(raccourcis.titre_demande("mets la télé") is None and raccourcis.titre_demande("joue à Minecraft") is None
   and raccourcis.titre_demande("mets la musique") is None and raccourcis.titre_demande("mets le son à fond") is None, "morceau : pas de faux positif")
ouverts = []
html = '..."videoRenderer":{"videoId":"4NRXx6U8ABQ","thumbnail":{},"title":{"runs":[{"text":"The Weeknd - Blinding Lights"}],"accessibility":{}}'
r = dit("joue Blinding Lights", lire_page=lambda u: html, ouvrir=ouverts.append)
ok(r == "Je lance : The Weeknd - Blinding Lights." and ouverts == ["https://www.youtube.com/watch?v=4NRXx6U8ABQ"], "morceau : lancé sur YouTube")
ouverts.clear()
def panne(u): raise OSError("réseau")
ok("recherche YouTube" in dit("joue Blinding Lights", lire_page=panne, ouvrir=ouverts.append) and "results?search_query" in ouverts[0], "morceau : repli sur la recherche")
ok(dit("reprends la musique") == "C'est reparti." and dit("mets la musique").startswith("Je relance la lecture"), "média : reprise sans titre")

# secours automatique : Groq limité -> Gemini
appels = []
def faux_post(url, entetes, corps, timeout=120, patienter=True):
    appels.append((url.split("/")[2], patienter))
    if "groq" in url:
        raise cerveau.ErreurIA("Limite gratuite atteinte")
    return {"choices": [{"message": {"content": "Bonjour depuis le secours."}}]}
vrai_post, vraie_cle = cerveau._post, config.lire_cle
cerveau._post = faux_post
config.lire_cle = lambda cfg, f: "cle-test"
try:
    ia = cerveau.Cerveau(config.charger(), j.mem)
    ok(ia.completer([{"role": "user", "content": "salut"}]) == "Bonjour depuis le secours." and
       [a[0] for a in appels] == ["api.groq.com", "generativelanguage.googleapis.com"] and appels[0][1] is False,
       "secours : Groq limité → Gemini, sans attendre")
    ok(cerveau.Cerveau._corps_openai("gemini", "gemini-flash-latest", "s", [])["reasoning_effort"] == "low"
       and "max_tokens" not in cerveau.Cerveau._corps_openai("gemini", "gemini-flash-latest", "s", []), "Gemini : réglages")
finally:
    cerveau._post, config.lire_cle = vrai_post, vraie_cle

# réponse vide -> nouvel essai avec plus de marge
essais = []
def post_vide(url, entetes, corps, timeout=120, patienter=True):
    essais.append(corps.get("max_tokens"))
    return {"choices": [{"message": {"content": "" if corps.get("max_tokens") == 350 else "Voilà."}}]}
cerveau._post = post_vide
config.lire_cle = lambda cfg, f: "cle-test"
try:
    ia = cerveau.Cerveau(config.charger(), j.mem)
    ok(ia.completer([{"role": "user", "content": "salut"}]) == "Voilà." and essais[:2] == [350, 1500], "réponse vide : nouvel essai élargi")
finally:
    cerveau._post, config.lire_cle = vrai_post, vraie_cle

# PIN
config.definir_pin(j.cfg, "1234")
ok(config.verifier_pin(j.cfg, "1234") and not config.verifier_pin(j.cfg, "0000"), "PIN")

# prompt système
ok("heure(" in j.cerveau.prompt_systeme() and "aime le café" in j.cerveau.prompt_systeme(), "prompt système")

print("\n" + ("TOUS LES TESTS PASSENT" if not ok.echecs else f"{ok.echecs} ECHEC(S)"))
sys.exit(1 if ok.echecs else 0)
