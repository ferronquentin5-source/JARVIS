"""JARVIS hébergé : une page web privée (mot de passe) utilisable depuis un téléphone, une tablette ou un autre PC.

Lance :  python serveur_web.py        (variables d'environnement : voir HEBERGER.md)

Ce que la version web sait faire : discuter, répondre à la voix, lumières Tuya, minuteurs, météo, lancer un morceau
(lecteur YouTube intégré), volume et pause du lecteur.
Ce qu'elle ne fait PAS, volontairement : ouvrir des applications ou lire des fichiers du PC. Le serveur est sur Internet :
aucun outil qui touche à une machine n'est autorisé (voir AUTORISES).
"""
import asyncio
import hashlib
import hmac
import json
import os
import re
import secrets
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace

if not os.environ.get("JARVIS_HOME"):
    os.environ["JARVIS_HOME"] = str(Path(__file__).parent / "donnees")

import cerveau  # noqa: E402
import config  # noqa: E402
import entree_vocale  # noqa: E402
import lumieres  # noqa: E402
import outils  # noqa: E402
import raccourcis  # noqa: E402
import version  # noqa: E402
import voix as modvoix  # noqa: E402
from memoire import Memoire  # noqa: E402

DOSSIER_WEB = Path(__file__).parent / "web_hote"
AUTORISES = ("heure", "recherche_web", "lumiere")        # seuls outils que l'IA peut utiliser en ligne
MAX_AUDIO = 6 * 1024 * 1024
MAX_JSON = 20 * 1024
DUREE_SESSION = 30 * 24 * 3600
SITES = {"youtube": "https://www.youtube.com", "google": "https://www.google.com", "gmail": "https://mail.google.com",
         "netflix": "https://www.netflix.com", "twitch": "https://www.twitch.tv", "spotify": "https://open.spotify.com",
         "wikipedia": "https://fr.wikipedia.org", "maps": "https://www.google.com/maps", "cartes": "https://www.google.com/maps",
         "deezer": "https://www.deezer.com", "amazon": "https://www.amazon.fr", "disney": "https://www.disneyplus.com"}
FIN = re.compile(r"^\W*(?:jarvis\W+)?(?:merci(?: jarvis| beaucoup)?|c'est (?:bon|tout)|au revoir|a plus|bonne nuit|"
                 r"arr[êe]te[- ]toi|tais[- ]toi|stop|ça suffit)\W*$", re.I)


# ---------------------------------------------------------------- état du serveur
class Etat:
    def __init__(self):
        mdp = os.environ.get("JARVIS_PASSWORD") or os.environ.get("JARVIS_MOT_DE_PASSE") or ""
        if len(mdp) < 8:
            sys.exit("Définis la variable JARVIS_PASSWORD (au moins 8 caractères) : c'est le mot de passe de ta page JARVIS.")
        self.mdp = mdp.encode("utf-8")
        sel = (os.environ.get("JARVIS_SECRET") or "jarvis-web").encode("utf-8")
        self.cle_cookie = hashlib.sha256(b"cookie|" + sel + b"|" + self.mdp).digest()
        config.HOME_DIR.mkdir(parents=True, exist_ok=True)
        self.cfg = config.charger()
        self.cfg["voix"]["activee"] = False                      # la voix est générée à la demande pour le navigateur
        if os.environ.get("JARVIS_VILLE") and not self.cfg.get("ville"):
            self.cfg["ville"] = os.environ["JARVIS_VILLE"]
        for nom in outils.REGISTRE:                             # tout ce qui touche à une machine est interdit
            if nom not in AUTORISES:
                self.cfg["permissions"][nom] = "deny"
        for nom in AUTORISES:
            self.cfg["permissions"][nom] = "auto"
        outils.catalogue = lambda: "\n".join(f"- {n}({outils.REGISTRE[n]['args']}) : {outils.REGISTRE[n]['description']}"
                                             for n in AUTORISES if n in outils.REGISTRE)
        self.mem = Memoire(config.HOME_DIR / "jarvis_web.db")
        self.ctx = outils.Contexte(self.cfg, self.mem, lambda titre, details: False)
        self.cerveau = cerveau.Cerveau(self.cfg, self.mem)
        self.historiques = {}                                    # jeton de session → derniers messages
        self.echecs = {}                                         # ip → (nombre, jusqu'à)
        self.recents = {}                                        # ip → horodatages des messages
        self.verrou = threading.Lock()

    # --- cookie de session signé (sans état : survit à un redémarrage tant que le mot de passe ne change pas)
    def creer_jeton(self):
        exp = str(int(time.time()) + DUREE_SESSION)
        sig = hmac.new(self.cle_cookie, exp.encode(), hashlib.sha256).hexdigest()
        return f"{exp}.{sig}"

    def jeton_valide(self, jeton):
        try:
            exp, sig = jeton.split(".", 1)
            bon = hmac.new(self.cle_cookie, exp.encode(), hashlib.sha256).hexdigest()
            return hmac.compare_digest(sig, bon) and int(exp) > time.time()
        except (ValueError, AttributeError):
            return False

    def mot_de_passe_ok(self, essai):
        return hmac.compare_digest(hashlib.sha256(essai.encode("utf-8")).digest(), hashlib.sha256(self.mdp).digest())

    def bloque(self, ip):
        n, jusqu = self.echecs.get(ip, (0, 0))
        return n >= 6 and time.time() < jusqu

    def echec(self, ip):
        n, _ = self.echecs.get(ip, (0, 0))
        self.echecs[ip] = (n + 1, time.time() + 600)

    def trop_de_messages(self, ip):
        maintenant = time.time()
        liste = [t for t in self.recents.get(ip, []) if maintenant - t < 60]
        liste.append(maintenant)
        self.recents[ip] = liste
        return len(liste) > 40


# ---------------------------------------------------------------- cerveau de la version web
def _touches_vers_actions(liste, reponse):
    """Les « touches clavier » du PC deviennent des ordres pour le lecteur de la page."""
    VK = raccourcis
    actions = []
    i = 0
    while i < len(liste):
        code, fois = liste[i]
        if code == VK.VK_BAS and fois >= 50 and i + 1 < len(liste) and liste[i + 1][0] == VK.VK_HAUT:
            actions.append({"type": "media", "cmd": "vol", "valeur": min(100, liste[i + 1][1] * 2)})
            i += 2
            continue
        if code == VK.VK_BAS and fois >= 50:
            actions.append({"type": "media", "cmd": "vol", "valeur": 0})
        elif code == VK.VK_HAUT:
            actions.append({"type": "media", "cmd": "vol+", "valeur": fois * 2})
        elif code == VK.VK_BAS:
            actions.append({"type": "media", "cmd": "vol-", "valeur": fois * 2})
        elif code == VK.VK_MUTE:
            actions.append({"type": "media", "cmd": "mute" if reponse.startswith("Son coup") else "unmute"})
        elif code == VK.VK_LECTURE:
            actions.append({"type": "media", "cmd": "pause" if reponse.startswith("Pause") else "play"})
        i += 1
    return actions


def _ouvertures_vers_actions(urls):
    actions = []
    for u in urls:
        m = re.match(r"^https://www\.youtube\.com/watch\?v=([\w-]{11})$", u)
        actions.append({"type": "youtube", "id": m.group(1), "url": u} if m else {"type": "lien", "url": u})
    return actions


def _ouvrir_site(texte):
    """« ouvre youtube » : un site peut s'ouvrir dans le navigateur ; une application, non."""
    m = re.match(r"^\W*(?:jarvis\W+)?(?:(?:peux|pourrais)[- ]tu\W+)?(?:ouvre|lance|ouvrir|lancer)\s+(?:le site\s+|l'application\s+|l'appli\s+)?(.{2,40}?)\W*$",
                 texte.strip(), re.I)
    if not m:
        return None
    nom = m.group(1).strip().lower()
    if re.fullmatch(r"(?:https?://)?[a-z0-9-]+(?:\.[a-z0-9-]+)+(?:/\S*)?", nom):
        url = nom if nom.startswith("http") else "https://" + nom
        if re.match(r"^https?://", url):
            return f"J'ouvre {nom}.", [{"type": "lien", "url": url}]
    if nom in SITES:
        return f"J'ouvre {nom}.", [{"type": "lien", "url": SITES[nom]}]
    if re.search(r"\b(musique|chanson|titre|morceau|lumi[eè]res?|son|volume)\b", nom):
        return None
    return "Depuis la version web, je ne peux pas ouvrir d'applications sur ton ordinateur. Je peux ouvrir un site, par exemple « ouvre YouTube ».", []


def repondre(etat, jeton_session, texte):
    """Renvoie {reponse, actions, fin}. Toutes les commandes directes d'abord, l'IA ensuite."""
    texte = texte.strip()[:500]
    if not texte:
        return {"reponse": "", "actions": []}
    if FIN.match(texte):
        return {"reponse": "À ton service.", "actions": [], "fin": True}
    touches, ouvertures = [], []

    def touche(code, fois=1):
        touches.append((code, fois))

    message = None
    try:
        message = raccourcis.traiter(texte, etat.ctx, touche=touche, ouvrir=ouvertures.append,
                                     executer=lambda ctx, nom, args: outils.executer(ctx, nom, args) if nom in AUTORISES else (False, "refusé"))
    except Exception as e:
        message = f"Je n'ai pas réussi : {type(e).__name__}."
    if message:
        return {"reponse": message, "actions": _touches_vers_actions(touches, message) + _ouvertures_vers_actions(ouvertures)}
    # lumières
    try:
        demande = lumieres.interpreter(texte, lumieres.appareils())
    except Exception:
        demande = None
    if demande:
        action, piece, valeur = demande
        ok, res = outils.executer(etat.ctx, "lumiere", {"action": action, "piece": piece, "valeur": valeur})
        return {"reponse": "C'est fait." if ok else res.removeprefix("Erreur : "), "actions": []}
    site = _ouvrir_site(texte)
    if site:
        return {"reponse": site[0], "actions": site[1]}
    return _repondre_ia(etat, jeton_session, texte)


def _repondre_ia(etat, jeton_session, texte):
    with etat.verrou:
        hist = etat.historiques.setdefault(jeton_session, [])
        if len(etat.historiques) > 50:
            etat.historiques.pop(next(iter(etat.historiques)))
    hist.append({"role": "user", "content": texte})
    parole_finale = ""
    try:
        for _ in range(4):
            reponse = etat.cerveau.completer(hist)
            parole, actions = cerveau.parse_actions(reponse)
            parole = cerveau.nettoyer_reponse(parole)
            hist.append({"role": "assistant", "content": reponse or "(vide)"})
            if not actions:
                parole_finale = parole
                break
            resultats = []
            for nom, args in actions:
                if nom is None:
                    resultats.append(f'<resultat erreur="1">{args}</resultat>')
                    continue
                ok, res = outils.executer(etat.ctx, nom, args) if nom in AUTORISES else (False, "Outil indisponible dans la version web.")
                resultats.append(f'<resultat outil="{nom}" ok="{int(ok)}">\n{res[:2000]}\n</resultat>')
            hist.append({"role": "user", "content": "\n".join(resultats)})
            parole_finale = parole or parole_finale
        else:
            parole_finale = parole_finale or "Trop d'étapes enchaînées : je m'arrête là."
    except cerveau.ErreurIA as e:
        hist.pop() if hist and hist[-1]["role"] == "user" else None
        return {"erreur": str(e)}
    del hist[:-12]
    return {"reponse": parole_finale, "actions": []}


# ---------------------------------------------------------------- voix (Microsoft Edge TTS) pour le navigateur
def synthese(texte):
    import edge_tts
    voix = os.environ.get("JARVIS_VOIX_EDGE") or "fr-FR-DeniseNeural"
    texte = modvoix._propre(texte)

    async def go():
        morceaux = bytearray()

        async def lire():
            async for bloc in edge_tts.Communicate(texte, voix).stream():
                if bloc["type"] == "audio":
                    morceaux.extend(bloc["data"])

        await asyncio.wait_for(lire(), 30)
        return bytes(morceaux)

    return asyncio.run(go())


# ---------------------------------------------------------------- serveur HTTP
class Gestionnaire(BaseHTTPRequestHandler):
    server_version = "JARVIS"
    sys_version = ""
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    # --- utilitaires
    def ip(self):
        transmis = self.headers.get("X-Forwarded-For", "")
        return transmis.split(",")[-1].strip() if transmis else self.client_address[0]

    def https(self):
        return self.headers.get("X-Forwarded-Proto", "") == "https" or os.environ.get("JARVIS_HTTPS") == "1"

    def entetes_securite(self):
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Permissions-Policy", "microphone=(self), camera=(), geolocation=()")
        if self.https():
            self.send_header("Strict-Transport-Security", "max-age=31536000")

    def repondre_json(self, code, obj, cookie=None):
        corps = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(corps)))
        if cookie is not None:
            self.send_header("Set-Cookie", cookie)
        self.entetes_securite()
        self.end_headers()
        self.wfile.write(corps)

    def jeton(self):
        for morceau in self.headers.get("Cookie", "").split(";"):
            nom, _, val = morceau.strip().partition("=")
            if nom == "jv":
                return val
        return ""

    def authentifie(self):
        return ETAT.jeton_valide(self.jeton())

    def origine_ok(self):
        origine = self.headers.get("Origin")
        if not origine:
            return True
        hote = self.headers.get("Host", "")
        return re.sub(r"^https?://", "", origine) == hote

    def lire_corps(self, limite):
        try:
            n = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            return None
        if n <= 0 or n > limite:
            return None
        return self.rfile.read(n)

    def cookie(self, valeur, duree):
        drapeaux = f"jv={valeur}; Path=/; Max-Age={duree}; HttpOnly; SameSite=Strict"
        return drapeaux + ("; Secure" if self.https() else "")

    # --- GET
    def do_GET(self):
        chemin = self.path.split("?")[0]
        if chemin == "/sante":
            return self.repondre_json(200, {"ok": True})
        if chemin == "/api/etat":
            return self.repondre_json(200, {"auth": self.authentifie(), "version": version.NOM})
        if chemin == "/api/rappels":
            if not self.authentifie():
                return self.repondre_json(401, {"erreur": "connexion requise"})
            return self.repondre_json(200, {"rappels": [t for _, t in ETAT.mem.rappels_dus()]})
        if chemin in ("/", "/index.html"):
            page = (DOSSIER_WEB / "index.html").read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(page)))
            self.send_header("Content-Security-Policy",
                             "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; "
                             "img-src 'self' data: https://i.ytimg.com; media-src 'self' blob: data:; connect-src 'self'; "
                             "frame-src https://www.youtube-nocookie.com https://www.youtube.com; base-uri 'none'; form-action 'none'")
            self.entetes_securite()
            self.end_headers()
            self.wfile.write(page)
            return
        self.repondre_json(404, {"erreur": "introuvable"})

    # --- POST
    def do_POST(self):
        chemin = self.path.split("?")[0]
        if not self.origine_ok() or self.headers.get("X-Jarvis") != "1":
            return self.repondre_json(403, {"erreur": "requête refusée"})
        ip = self.ip()
        if chemin == "/api/login":
            return self.connexion(ip)
        if chemin == "/api/logout":
            return self.repondre_json(200, {"ok": True}, cookie=self.cookie("", 0))
        if not self.authentifie():
            return self.repondre_json(401, {"erreur": "connexion requise"})
        if ETAT.trop_de_messages(ip):
            return self.repondre_json(429, {"erreur": "Doucement : trop de demandes à la suite."})
        try:
            if chemin == "/api/message":
                return self.message()
            if chemin == "/api/transcrire":
                return self.transcrire()
            if chemin == "/api/voix":
                return self.voix()
        except Exception as e:  # jamais de détail technique vers l'extérieur
            print("erreur", chemin, type(e).__name__, e, file=sys.stderr)
            return self.repondre_json(500, {"erreur": "Erreur du serveur."})
        self.repondre_json(404, {"erreur": "introuvable"})

    def json_corps(self):
        brut = self.lire_corps(MAX_JSON)
        if brut is None:
            return None
        try:
            d = json.loads(brut.decode("utf-8"))
            return d if isinstance(d, dict) else None
        except ValueError:
            return None

    def connexion(self, ip):
        if ETAT.bloque(ip):
            return self.repondre_json(429, {"erreur": "Trop d'essais. Réessaie dans 10 minutes."})
        d = self.json_corps() or {}
        essai = d.get("mot_de_passe")
        if isinstance(essai, str) and ETAT.mot_de_passe_ok(essai):
            ETAT.echecs.pop(ip, None)
            return self.repondre_json(200, {"ok": True}, cookie=self.cookie(ETAT.creer_jeton(), DUREE_SESSION))
        ETAT.echec(ip)
        time.sleep(0.6)
        self.repondre_json(401, {"erreur": "Mot de passe incorrect."})

    def message(self):
        d = self.json_corps()
        if not d or not isinstance(d.get("texte"), str):
            return self.repondre_json(400, {"erreur": "message invalide"})
        self.repondre_json(200, repondre(ETAT, self.jeton()[:16], d["texte"]))

    def transcrire(self):
        audio = self.lire_corps(MAX_AUDIO)
        type_mime = (self.headers.get("Content-Type") or "").split(";")[0].strip().lower()
        extension = {"audio/webm": "webm", "audio/ogg": "ogg", "audio/mp4": "mp4", "audio/mpeg": "mp3",
                     "audio/wav": "wav", "audio/x-wav": "wav", "audio/aac": "m4a", "audio/x-m4a": "m4a"}.get(type_mime)
        if not audio or not extension:
            return self.repondre_json(400, {"erreur": "audio invalide"})
        try:
            texte = entree_vocale.transcrire_fichier(ETAT.cfg, audio, f"audio.{extension}", type_mime)
        except RuntimeError as e:
            return self.repondre_json(502, {"erreur": str(e)[:200]})
        self.repondre_json(200, {"texte": texte})

    def voix(self):
        d = self.json_corps()
        if not d or not isinstance(d.get("texte"), str) or not d["texte"].strip():
            return self.repondre_json(400, {"erreur": "texte invalide"})
        try:
            mp3 = synthese(d["texte"][:900])
        except Exception:
            return self.repondre_json(503, {"erreur": "voix indisponible"})
        if not mp3:
            return self.repondre_json(503, {"erreur": "voix indisponible"})
        self.send_response(200)
        self.send_header("Content-Type", "audio/mpeg")
        self.send_header("Content-Length", str(len(mp3)))
        self.entetes_securite()
        self.end_headers()
        self.wfile.write(mp3)


ETAT = None


def main():
    global ETAT
    ETAT = Etat()
    port = int(os.environ.get("PORT", "8080"))
    serveur = ThreadingHTTPServer(("0.0.0.0", port), Gestionnaire)
    serveur.daemon_threads = True
    print(f"{version.NOM} (web) prêt sur le port {port}", flush=True)
    try:
        serveur.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
