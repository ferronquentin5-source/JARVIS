"""Interface JARVIS dans une fenêtre de navigateur (Chrome ou Edge, en mode « application », sans barre).

Pourquoi : la bulle est dessinée par la carte graphique (WebGL), ce que tkinter ne sait pas faire.
Python garde tout le reste : micro, voix, IA, outils, lumières. Il sert la page sur 127.0.0.1 (jamais sur le
réseau), protégée par un jeton secret : un autre site ouvert dans ton navigateur ne peut pas lui parler.
"""
import collections
import json
import os
import queue
import re
import secrets
import shutil
import subprocess
import sys
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import config
import entree_vocale
import son
import jarvis as moteur_jarvis

DOSSIER = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent)) / "ui_web"
ARRET_VOCAL = re.compile(r"arr[eê]te.{0,12}[eé]cout|mets.toi en veille|coupe le micro|au revoir|[àa] plus tard|"
                         r"stop jarvis|c'est tout", re.I)


def trouver_navigateur():
    """Chemin de Chrome, Edge ou Chromium, ou None."""
    candidats = []
    if os.name == "nt":
        for var in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA"):
            base = os.environ.get(var)
            if base:
                candidats += [Path(base) / r"Google\Chrome\Application\chrome.exe",
                              Path(base) / r"Microsoft\Edge\Application\msedge.exe"]
    else:
        for nom in ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "microsoft-edge", "brave-browser"):
            chemin = shutil.which(nom)
            if chemin:
                candidats.append(Path(chemin))
        candidats.append(Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"))
    return next((str(c) for c in candidats if c.exists()), None)


def disponible():
    return (DOSSIER / "index.html").exists() and trouver_navigateur() is not None


class InterfaceWeb:
    def __init__(self):
        self.assistant = moteur_jarvis.Jarvis()
        self.jeton = secrets.token_urlsafe(18)
        self.port = 0
        self.sorties = collections.deque()
        self.son = son.SuiviSon()
        self.etat = "ready"
        self.niveau = 0.0
        self.busy = False
        self.convo = False
        self.convo_thread = None
        self.arret_ecoute = threading.Event()
        self.saisie_queue = queue.Queue()
        self.demandes = {}
        self.verrouille = False
        self.fin = threading.Event()
        self.dernier_poll = 0.0
        self.assistant.ctx.confirmer = self._demander_autorisation

    # ------------------------------------------------------------ sorties vers la page
    def dire(self, texte, ton="normal", duree=None):
        self.sorties.append({"type": "dire", "texte": str(texte), "ton": ton, "duree": duree})

    def _demande(self, mode, titre, texte="", delai=180):
        """Pose une question dans la page et attend la réponse. Renvoie la valeur, ou None."""
        ident = secrets.token_hex(6)
        evt, boite = threading.Event(), {"valeur": None}
        self.demandes[ident] = (evt, boite)
        self.sorties.append({"type": "demande", "id": ident, "mode": mode, "titre": titre, "texte": texte})
        evt.wait(delai)
        self.demandes.pop(ident, None)
        return boite["valeur"]

    def _demander_autorisation(self, titre, details):
        return self._demande("approbation", titre, details or "JARVIS n'a pas fourni de détail supplémentaire.") is True

    def etat_affiche(self):
        """État envoyé à la bulle."""
        if self.convo and not self.busy and self.assistant.voix.etat == "idle" and self.etat in ("ready", "thinking"):
            return "listening"
        if not self.convo and not self.busy and self.etat != "ready":
            return "ready"
        return self.etat

    # ------------------------------------------------------------ événements de l'assistant
    def _evenement(self, nom, detail=None):
        if nom == "response":
            self.dire(detail)
        elif nom == "heard":
            self.dire("« " + str(detail) + " »", duree=4.0)
        elif nom == "state":
            self.etat = detail
        elif nom == "audio_level":
            self.niveau = float(detail or 0.0)
        elif nom in ("error", "warning", "info"):
            self.dire(detail, "erreur" if nom == "error" else "normal", 8.0)
        elif nom in ("action_start", "action_result"):
            self.etat = "thinking"
            if nom == "action_result" and isinstance(detail, dict) and not detail.get("ok"):
                self.dire(str(detail.get("resultat") or "L'action a échoué.").splitlines()[0][:200], "erreur", 8.0)
        elif nom == "veille":
            self.dire(detail or "Je me mets en veille. Clique sur la bulle pour reprendre.", duree=6.0)
        elif nom == "convo_end":
            self.niveau = 0.0

    # ------------------------------------------------------------ actions venues de la page
    def clic(self):
        if self.verrouille:
            return
        if not self.convo:
            self.demarrer_convo()
        elif self.assistant.voix.etat != "idle":
            self.assistant.voix.arreter()
        else:
            self.arreter_convo()

    def echap(self):
        if self.convo and not self.verrouille:
            self.arreter_convo()

    def texte(self, texte):
        if self.verrouille:
            return
        texte = str(texte).strip()[:500]
        if not texte:
            return
        commande = texte.lower()
        if commande.startswith("/cle "):
            four = commande[5:].strip()
            if four in ("groq", "gemini", "openai", "anthropic", "elevenlabs"):
                threading.Thread(target=self._configurer_cle, args=(four,), daemon=True).start()
            else:
                self.dire("Écris /cle groq, /cle gemini ou /cle elevenlabs.", "erreur")
        elif re.match(r"^/voix [a-z]{2}-[a-z]{2}-\w+neural$", commande):
            nom = next(p for p in texte.split() if p.lower().endswith("neural"))
            cfg = self.assistant.cfg
            cfg["voix"].update(nom_edge=nom, moteur="edge", activee=True)
            config.sauver(cfg)
            self.dire(f"Voix Edge : {nom}.")
        elif commande.startswith("/voix elevenlabs") or commande == "/voix edge":
            threading.Thread(target=self._choisir_voix, args=(texte[6:].strip(),), daemon=True).start()
        elif commande in ("/voix", "/voix on", "/voix off"):
            self._basculer_voix(commande)
        elif commande == "/effacer":
            self.assistant.historique.clear()
            self.assistant.mem.effacer_conversations()
            self.dire("Historique effacé.")
        elif commande in ("/aide", "/?"):
            self.dire("Clique sur la bulle et parle. Échap ou un nouveau clic arrête. /cle groq · /cle gemini · /voix on|off · /voix elevenlabs · /effacer", duree=10)
        elif self.convo:
            self.saisie_queue.put(texte)
            self.arret_ecoute.set()
        elif not self.busy:
            threading.Thread(target=self._traiter_unique, args=(texte,), name="JARVIS-texte", daemon=True).start()

    def reponse(self, ident, valeur):
        attente = self.demandes.get(ident)
        if attente:
            attente[1]["valeur"] = valeur
            attente[0].set()

    # ------------------------------------------------------------ conversation vocale
    def demarrer_convo(self):
        if not entree_vocale.disponible():
            return self.dire("Pour parler, installe le micro : python -m pip install sounddevice", "erreur", 12)
        if not config.lire_cle(self.assistant.cfg, "groq"):
            return self.dire("La reconnaissance vocale utilise Groq. Écris /cle groq puis Entrée.", "erreur", 12)
        if self.busy:
            return
        cfg = self.assistant.cfg
        if self.assistant.voix.disponible and not cfg["voix"]["activee"]:
            cfg["voix"]["activee"] = True
            try:
                config.sauver(cfg)
            except OSError:
                pass
        self.convo = True
        self.arret_ecoute.clear()
        self.dire("Je t'écoute", duree=2.5)
        self.convo_thread = threading.Thread(target=self._boucle_convo, name="JARVIS-conversation", daemon=True)
        self.convo_thread.start()

    def arreter_convo(self):
        self.convo = False
        self.arret_ecoute.set()
        self.assistant.voix.arreter()

    def _attendre_voix(self):
        while self.convo and self.assistant.voix.etat != "idle":
            time.sleep(0.08)
        time.sleep(0.35)

    def _boucle_convo(self):
        micro = entree_vocale.Micro(self.assistant.cfg)
        dernier_son = time.time()
        echecs = 0
        try:
            while self.convo and not self.fin.is_set():
                self._attendre_voix()
                if not self.convo:
                    break
                texte = None
                try:
                    texte = self.saisie_queue.get_nowait()
                except queue.Empty:
                    pass
                if texte is None:
                    self.arret_ecoute.clear()
                    self._evenement("state", "listening")
                    type_, donnee = micro.ecouter(timeout=20, arret=self.arret_ecoute,
                                                  sur_niveau=lambda n: self._evenement("audio_level", n))
                    self._evenement("audio_level", 0.0)
                    if type_ != "audio":
                        if time.time() - dernier_son > 75 and self.convo:
                            self._evenement("veille", None)
                            break
                        continue
                    dernier_son = time.time()
                    self._evenement("state", "transcribing")
                    try:
                        texte = micro.transcrire(donnee)
                        echecs = 0
                    except Exception as exc:
                        echecs += 1
                        self._evenement("error", str(exc)[:160])
                        if echecs >= 3:
                            break
                        time.sleep(1.5)
                        continue
                    if not texte:
                        if len(donnee) > 25600:   # plus de 0,8 s de son : on le dit au lieu de rester muet
                            self._evenement("info", "Je n'ai pas bien compris, tu peux répéter ?")
                        continue
                    if ARRET_VOCAL.search(texte):
                        self._evenement("veille", "À bientôt.")
                        break
                    self._evenement("heard", texte)
                dernier_son = time.time()
                self._echanger(texte)
        except Exception as exc:
            self._evenement("error", f"Micro : {exc}")
        finally:
            self.convo = False
            self.etat = "ready"
            self._evenement("convo_end")

    def _echanger(self, texte):
        self.busy = True
        try:
            self.assistant.converser(
                texte,
                on_response=lambda reponse: self._evenement("response", reponse),
                on_event=lambda nom, detail=None: self._evenement(nom, detail),
            )
        except Exception as exc:
            self._evenement("error", f"{type(exc).__name__} : {exc}")
        finally:
            self.busy = False
            if not self.convo:
                self.etat = "ready"

    def _traiter_unique(self, texte):
        self.etat = "thinking"
        self._echanger(texte)

    # ------------------------------------------------------------ réglages
    def _configurer_cle(self, four="groq"):
        cle = self._demande("secret", f"Clé {four.capitalize()}", f"Colle ta clé API {four.capitalize()}.")
        if not cle:
            return
        cle = str(cle).strip()
        if not cle.isascii() or any(c.isspace() for c in cle):
            return self.dire("La clé semble invalide.", "erreur")
        try:
            enregistree = config.stocker_cle(self.assistant.cfg, four, cle)
        except OSError:
            enregistree = False
        if enregistree:
            self.dire(f"Clé {four.capitalize()} enregistrée de façon chiffrée.")
        else:
            self.dire("Impossible de la chiffrer. Définis GROQ_API_KEY dans Windows.", "erreur")

    def _choisir_voix(self, reste):
        """/voix elevenlabs [nom] : liste les voix puis choisit ; /voix edge : retour à la voix Edge."""
        import voix as modvoix
        cfg = self.assistant.cfg
        if reste.lower() == "edge":
            cfg["voix"].update(moteur="edge", activee=True)
            config.sauver(cfg)
            return self.dire("Voix Edge activée.")
        cle = config.lire_cle(cfg, "elevenlabs")
        if not cle:
            return self.dire("Pas de clé ElevenLabs : écris /cle elevenlabs.", "erreur")
        choix = reste[10:].strip()
        try:
            dispo = modvoix.lister_voix_elevenlabs(cle)
        except Exception as e:
            if not choix:
                return self.dire(f"{e} — donne l'identifiant : /voix elevenlabs <voice_id>", "erreur", duree=12)
            dispo = [(choix, choix)]
        if not choix:
            return self.dire("Voix : " + ", ".join(n for n, _ in dispo) + " — choisis avec /voix elevenlabs <nom>", duree=25)
        trouve = [v for v in dispo if v[0].lower().startswith(choix.lower()) or v[1] == choix]
        if not trouve:
            return self.dire("Aucune voix « %s ». Voix : %s" % (choix, ", ".join(n for n, _ in dispo)), "erreur", duree=20)
        cfg["voix"].update(elevenlabs_voix=trouve[0][1], moteur="elevenlabs", activee=True)
        config.sauver(cfg)
        self.dire(f"Voix ElevenLabs : {trouve[0][0]}.")

    def _basculer_voix(self, commande=None):
        cfg = self.assistant.cfg
        ancien = cfg["voix"]["activee"]
        cfg["voix"]["activee"] = (commande == "/voix on") if commande in ("/voix on", "/voix off") else not ancien
        try:
            config.sauver(cfg)
        except OSError:
            cfg["voix"]["activee"] = ancien
            return self.dire("Je n'ai pas pu enregistrer le réglage de voix.", "erreur")
        self.dire("Voix activée." if cfg["voix"]["activee"] else "Voix désactivée.")

    def _verifier_pin(self):
        cfg = self.assistant.cfg
        for _ in range(3):
            pin = self._demande("secret", "Code PIN · JARVIS", "Entre ton code PIN pour continuer.", delai=600)
            if pin is None:
                break
            if config.verifier_pin(cfg, str(pin)):
                self.verrouille = False
                return
            self.dire("Code incorrect.", "erreur", 3)
        self.fin.set()

    def _surveiller_rappels(self):
        while not self.fin.wait(5):
            try:
                for _rid, texte in self.assistant.mem.rappels_dus():
                    self.dire("Rappel : " + texte, duree=15)
                    self.assistant.voix.parler("Rappel : " + texte)
            except Exception as exc:
                self.dire(f"Rappel impossible : {exc}", "erreur")

    # ------------------------------------------------------------ serveur HTTP
    def _etat_poll(self):
        evenements = []
        while self.sorties:
            try:
                evenements.append(self.sorties.popleft())
            except IndexError:
                break
        self.dernier_poll = time.time()
        return {"etat": self.etat_affiche(), "niveau": round(self.niveau, 3),
                "voix": self.assistant.voix.etat, "events": evenements,
                "son": [round(v, 3) for v in self.son.lire()]}

    def _serveur(self):
        iface = self

        class Gestionnaire(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *_):
                pass

            def _hote_valide(self):
                hote = (self.headers.get("Host") or "").lower()
                return hote in (f"127.0.0.1:{iface.port}", f"localhost:{iface.port}")

            def _chemin(self):
                prefixe = f"/{iface.jeton}/"
                if not self._hote_valide() or not self.path.startswith(prefixe):
                    return None
                return self.path[len(prefixe):].split("?")[0]

            def _envoyer(self, code, corps, type_="application/json; charset=utf-8"):
                if isinstance(corps, (dict, list)):
                    corps = json.dumps(corps, ensure_ascii=False).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", type_)
                self.send_header("Content-Length", str(len(corps)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header("Referrer-Policy", "no-referrer")
                self.end_headers()
                self.wfile.write(corps)

            def do_GET(self):
                chemin = self._chemin()
                if chemin is None:
                    return self._envoyer(404, b"", "text/plain")
                if chemin in ("", "index.html"):
                    return self._envoyer(200, (DOSSIER / "index.html").read_bytes(), "text/html; charset=utf-8")
                if chemin == "api/poll":
                    return self._envoyer(200, iface._etat_poll())
                self._envoyer(404, b"", "text/plain")

            def do_POST(self):
                chemin = self._chemin()
                origine = self.headers.get("Origin")
                if (chemin is None or not chemin.startswith("api/")
                        or (origine and origine != f"http://127.0.0.1:{iface.port}")
                        or "application/json" not in (self.headers.get("Content-Type") or "")):
                    return self._envoyer(403, b"", "text/plain")
                try:
                    taille = min(int(self.headers.get("Content-Length") or 0), 20000)
                    donnees = json.loads(self.rfile.read(taille) or b"{}")
                except (ValueError, OSError):
                    return self._envoyer(400, {"ok": False})
                action = chemin[4:]
                if action == "clic":
                    iface.clic()
                elif action == "echap":
                    iface.echap()
                elif action == "texte":
                    iface.texte(donnees.get("texte", ""))
                elif action == "reponse":
                    iface.reponse(str(donnees.get("id", "")), donnees.get("valeur"))
                else:
                    return self._envoyer(404, {"ok": False})
                self._envoyer(200, {"ok": True})

        serveur = ThreadingHTTPServer(("127.0.0.1", 0), Gestionnaire)
        serveur.daemon_threads = True
        self.port = serveur.server_address[1]
        threading.Thread(target=serveur.serve_forever, name="JARVIS-http", daemon=True).start()
        return serveur

    # ------------------------------------------------------------ lancement
    def lancer(self):
        serveur = self._serveur()
        url = f"http://127.0.0.1:{self.port}/{self.jeton}/"
        navigateur = trouver_navigateur()
        processus = None
        if navigateur:
            profil = config.HOME_DIR / "navigateur"
            profil.mkdir(parents=True, exist_ok=True)
            processus = subprocess.Popen([navigateur, f"--app={url}", f"--user-data-dir={profil}",
                                          "--window-size=980,860", "--no-first-run", "--no-default-browser-check",
                                          "--disable-features=Translate", "--autoplay-policy=no-user-gesture-required"])
        else:
            webbrowser.open(url)
        self.verrouille = config.a_un_pin(self.assistant.cfg)
        if self.verrouille:
            threading.Thread(target=self._verifier_pin, name="JARVIS-pin", daemon=True).start()
        if self.assistant.cfg.get("reaction_musique", True):
            self.son.demarrer()          # la bulle bouge au rythme de la musique du PC (Windows)
        self.dire("Clique sur la bulle pour parler", duree=9.0)
        threading.Thread(target=self._surveiller_rappels, name="JARVIS-rappels", daemon=True).start()
        debut = time.time()
        try:
            while not self.fin.is_set():
                time.sleep(0.4)
                vivant = processus is not None and processus.poll() is None
                if vivant:
                    continue
                # fenêtre fermée (ou navigateur déjà ouvert qui a repris la main) : on attend que la page se taise
                limite = 12 if processus is not None else 90
                reference = self.dernier_poll or debut
                if time.time() - reference > limite:
                    break
        finally:
            self.arreter_convo()
            for evt, _ in list(self.demandes.values()):
                evt.set()
            self.assistant.fin.set()
            self.assistant.voix.arreter()
            self.son.arreter()
            serveur.shutdown()
            if processus is not None and processus.poll() is None:
                processus.terminate()


def main():
    InterfaceWeb().lancer()


if __name__ == "__main__":
    main()
