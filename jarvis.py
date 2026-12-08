"""JARVIS — assistant personnel en terminal (cmd).  Lance-le avec lancer_jarvis.bat."""
import datetime
import getpass
import re
import shutil
import sys
import threading
import time
import zipfile
from contextlib import nullcontext
from pathlib import Path

import cerveau
import config
import entree_vocale
import interface as ui
import outils
import voix as modvoix
from memoire import Memoire

from version import NOM, VERSION  # noqa: E402,F401
MAX_ETAPES = 6

AIDE = """Commandes (tout le reste est une conversation normale) :
  /aide                         cette aide
  /modele [fournisseur [nom]]   voir/changer d'IA : groq (gratuit), gemini (gratuit), anthropic, openai, ollama (locale)
  /modeles [fournisseur]        liste les modèles disponibles avec ta clé
  /cle <groq|anthropic|openai|elevenlabs>  enregistrer une clé API (saisie masquée)
  /memoire                      voir ce que JARVIS retient · /oublier <n°>
  /rappels                      rappels à venir
  /journal                      dernières actions effectuées
  /permissions [outil niveau]   voir/régler : auto | ask | deny
  /dossier [ajouter <chemin>]   dossiers auxquels JARVIS a accès
  /agent [code|recherche|organisateur|redacteur|off]
  /personnalite [iron|sobre] · /nom <prénom> · /tutoiement on|off
  /voix [on|off|liste|<nom>]    réponses vocales (voix Edge naturelle par défaut)
  /voix elevenlabs [nom]        voix IA premium (clé gratuite : /cle elevenlabs) · /voix edge pour revenir
  /micro                        parle-lui : dis « Jarvis, … » (Entrée ou Échap = retour au clavier)
  /micro auto | /micro mot      micro au démarrage on/off · mot de réveil on/off
  /pin                          définir/retirer un code PIN au démarrage
  /maj                          installe le dernier JARVIS*.zip de ton dossier Téléchargements
  /annuler                      annule le dernier rangement de dossier
  /rond [on|off]                interface : un seul rond animé (défaut) ou texte classique
  /effacer                      efface l'historique de conversation
  /quitter                      quitter  (Ctrl+C = arrêt immédiat d'une action)"""


def appliquer_maj(zip_path, dossier_app):
    """Copie les fichiers de code d'un zip JARVIS par-dessus l'installation. Ne touche jamais
    à la configuration, aux clés ni à la mémoire (stockées ailleurs). Renvoie la liste des fichiers."""
    dossier_app = Path(dossier_app).resolve()
    ecrits = []
    with zipfile.ZipFile(zip_path) as z:
        for info in z.infolist():
            if info.is_dir():
                continue
            parts = [p for p in info.filename.replace("\\", "/").split("/") if p]
            if parts and parts[0].upper() == "JARVIS":
                parts = parts[1:]
            if len(parts) != 1 or parts[0].startswith("."):
                continue  # uniquement des fichiers à plat, pas de sous-dossiers
            cible = (dossier_app / parts[0]).resolve()
            if cible.parent != dossier_app or cible.suffix.lower() not in (".py", ".bat", ".md"):
                continue
            cible.write_bytes(z.read(info))
            ecrits.append(cible.name)
    return ecrits


RE_OUVRIR = re.compile(
    r"^\W*(?:jarvis\W+)?(?:s'il te pla[iî]t\W+)?(?:(?:peux|pourrais)[- ]tu\W+|tu peux\W+)?(?:m')?"
    r"(?:ouvre|ouvrir|lance|lancer|d[ée]marre|d[ée]marrer)(?:[- ]moi)?\s+"
    r"(?:l'application\s+|l'appli\s+|l'app\s+|l'|le\s+|la\s+|les\s+|un\s+|une\s+)?"
    r"(?P<nom>[^!?,]{1,40}?)\W*(?:s'il te pla[iî]t)?\W*$", re.I)
NON_APP = re.compile(r"\b(fichier|dossier|document|documents|site|page|mail|mails|lien|onglet|t[ée]l[ée]chargements?|recherche|recherches|blague|histoire|question|explication|rappel|minuteur|alarme|partie|conversation)\b", re.I)


class Jarvis:
    def __init__(self):
        self.cfg = config.charger()
        self.mem = Memoire(config.DB_PATH)
        self.cerveau = cerveau.Cerveau(self.cfg, self.mem)
        self.voix = modvoix.Voix(self.cfg)
        self.ctx = outils.Contexte(self.cfg, self.mem, ui.demander_autorisation)
        self.historique = self.mem.derniers_messages(10)
        self.fin = threading.Event()
        self.rond = None

    # ------------------------------------------------------------------
    def etat(self):
        f = self.cfg["fournisseur"]
        cle = "ok" if (f == "ollama" or config.lire_cle(self.cfg, f)) else f"{ui.JAUNE}clé manquante → /cle {f}{ui.RAZ}"
        return [
            ("IA", f"{f} · {self.cfg['modeles'][f]} · {cle}"),
            ("Mémoire", f"{len(self.mem.faits())} fait(s) · {len(self.mem.rappels_en_attente())} rappel(s)"),
            ("Voix", "activée" if self.cfg["voix"]["activee"] else "désactivée"),
            ("Agent", self.cerveau.agent or "général"),
            ("Sécurité", "PIN actif" if config.a_un_pin(self.cfg) else "pas de PIN (/pin)"),
        ]

    def authentifier(self):
        if not config.a_un_pin(self.cfg):
            return True
        for _ in range(3):
            if config.verifier_pin(self.cfg, getpass.getpass("  Code PIN : ")):
                return True
            ui.erreur("PIN incorrect.")
        return False

    # ------------------------------------------------------------------
    def rappels_en_fond(self):
        while not self.fin.is_set():
            for _, texte in self.mem.rappels_dus():
                if ui.rond_actif():
                    ui.avertir(f"⏰ RAPPEL : {texte}")
                else:
                    print(f"\n{ui.JAUNE}  ⏰ RAPPEL : {texte}{ui.RAZ}\n{ui.CY}▸ {ui.RAZ}", end="", flush=True)
                self.voix.parler("Rappel : " + texte)
            self.fin.wait(5)

    def ouverture_directe(self, texte, on_response=None, on_event=None):
        """« Ouvre Chrome » : on ouvre l'application tout de suite, sans passer par l'IA (rapide et fiable).
        Renvoie True si la demande a été traitée."""
        m = RE_OUVRIR.match(texte.strip())
        if not m or NON_APP.search(m.group("nom")):
            return False
        nom = m.group("nom").strip()
        if len(nom.split()) > 4:   # un nom d'application est court : sinon c'est une phrase pour l'IA
            return False
        if re.fullmatch(r"[\w-]+(\.[\w-]+)+(/\S*)?", nom) and not nom.lower().endswith(".exe"):
            outil, args, dit = "ouvrir_url", {"url": "https://" + nom}, f"J'ouvre {nom}."
        else:
            outil, args, dit = "ouvrir_app", {"nom": nom}, f"J'ouvre {nom}."
        ok, res = outils.executer(self.ctx, outil, args)
        message = dit if ok else res.removeprefix("Erreur : ")
        self.historique.append({"role": "user", "content": texte})
        self.historique.append({"role": "assistant", "content": message})
        self.mem.ajouter_message("user", texte)
        self.mem.ajouter_message("assistant", message)
        if on_response:
            on_response(message)
        elif on_event:
            on_event("info", message)
        else:
            (ui.jarvis_dit if ok else ui.erreur)(message)
        self.voix.parler(message)
        if on_event:
            on_event("state", "ready")
        return True

    def commande_raccourci(self, texte, on_response=None, on_event=None):
        """Volume, musique, météo, minuteur, ambiances : réponses directes sans passer par l'IA. True si traitée."""
        import raccourcis
        message = raccourcis.traiter(texte, self.ctx)
        if not message:
            return False
        self.historique.append({"role": "user", "content": texte})
        self.historique.append({"role": "assistant", "content": message})
        self.mem.ajouter_message("user", texte)
        self.mem.ajouter_message("assistant", message)
        if on_response:
            on_response(message)
        elif on_event:
            on_event("info", message)
        else:
            ui.jarvis_dit(message)
        self.voix.parler(message)
        if on_event:
            on_event("state", "ready")
        return True

    def commande_lumiere(self, texte, on_response=None, on_event=None):
        """« Éteins le salon » : commande directe des ampoules, sans passer par l'IA. True si traitée."""
        import lumieres
        try:
            demande = lumieres.interpreter(texte, lumieres.appareils())
        except Exception:
            return False
        if not demande:
            return False
        action, piece, valeur = demande
        ok, res = outils.executer(self.ctx, "lumiere", {"action": action, "piece": piece, "valeur": valeur})
        message = "C'est fait." if ok else res.removeprefix("Erreur : ")
        self.historique.append({"role": "user", "content": texte})
        self.historique.append({"role": "assistant", "content": message})
        self.mem.ajouter_message("user", texte)
        self.mem.ajouter_message("assistant", message)
        if on_response:
            on_response(message)
        elif on_event:
            on_event("info", message)
        else:
            (ui.jarvis_dit if ok else ui.erreur)(message)
        self.voix.parler(message)
        if on_event:
            on_event("state", "ready")
        return True

    def converser(self, texte, on_response=None, on_event=None):
        """Traite un message. Les callbacks optionnels servent aux interfaces graphiques."""
        if (self.commande_raccourci(texte, on_response, on_event) or self.ouverture_directe(texte, on_response, on_event)
                or self.commande_lumiere(texte, on_response, on_event)):
            return ""
        self.historique.append({"role": "user", "content": texte})
        self.mem.ajouter_message("user", texte)
        reponse_finale = ""
        try:
            for _ in range(MAX_ETAPES):
                if on_event:
                    on_event("state", "thinking")
                animation = ui.Reacteur("réflexion") if not on_event else nullcontext()
                with animation:
                    reponse = self.cerveau.completer(self.historique)
                parole, actions = cerveau.parse_actions(reponse)
                parole = cerveau.nettoyer_reponse(parole)
                if parole:
                    if on_response:
                        on_response(parole)
                    elif not on_event:
                        ui.jarvis_dit(parole)
                    self.voix.parler(parole)
                self.historique.append({"role": "assistant", "content": reponse or "(vide)"})
                if not actions:
                    reponse_finale = parole
                    break
                resultats = []
                for nom, args in actions:
                    if nom is None:
                        resultats.append(f'<resultat erreur="1">{args}</resultat>')
                        continue
                    if on_event:
                        on_event("action_start", {"nom": nom, "args": args})
                    else:
                        ui.action(nom, args)
                    ok, res = outils.executer(self.ctx, nom, args)
                    if on_event:
                        on_event("action_result", {"nom": nom, "ok": ok, "resultat": res})
                    else:
                        (ui.succes if ok else ui.avertir)(res.splitlines()[0][:100] if res else "ok")
                    resultats.append(f'<resultat outil="{nom}" ok="{int(ok)}">\n{res[:2000]}\n</resultat>')
                self.historique.append({"role": "user", "content": "\n".join(resultats)})
            else:
                message = "Trop d'étapes enchaînées : je m'arrête là."
                if on_event:
                    on_event("warning", message)
                else:
                    ui.avertir(message)
        except cerveau.ErreurIA as e:
            if on_event:
                on_event("error", str(e))
            else:
                ui.erreur(str(e))
            if "model_not_found" in str(e) or "HTTP 404" in str(e):
                conseil = "Ce modèle n'existe plus. Vérifie le nom du modèle dans Réglages."
                if on_event:
                    on_event("info", conseil)
                else:
                    ui.info(conseil)
            self.historique.pop() if self.historique and self.historique[-1]["role"] == "user" else None
        except KeyboardInterrupt:
            self.voix.arreter()
            if on_event:
                on_event("warning", "Interrompu.")
            else:
                ui.avertir("Interrompu.")
        if reponse_finale:
            self.mem.ajouter_message("assistant", reponse_finale)
        del self.historique[:-40]
        if on_event:
            on_event("state", "ready")
        return reponse_finale

    # ------------------------------------------------------------------
    def commande(self, ligne):
        cmd, _, reste = ligne[1:].partition(" ")
        cmd, reste = cmd.lower(), reste.strip()
        c = self.cfg
        if cmd in ("aide", "help", "?"):
            print(ui.CYD + AIDE + ui.RAZ)
        elif cmd in ("quitter", "exit", "quit", "q"):
            raise EOFError
        elif cmd == "modele":
            parts = reste.split()
            if parts:
                if parts[0] not in c["modeles"]:
                    return ui.erreur("Fournisseurs : groq, gemini, anthropic, openai, ollama")
                c["fournisseur"] = parts[0]
                if len(parts) > 1:
                    c["modeles"][parts[0]] = parts[1]
                config.sauver(c)
            ui.succes(f"IA active : {c['fournisseur']} · {c['modeles'][c['fournisseur']]}")
        elif cmd == "modeles":
            try:
                for nom in cerveau.lister_modeles(c, reste or c["fournisseur"]):
                    ui.info(nom)
                ui.info("Pour en choisir un :  /modele " + (reste or c["fournisseur"]) + " <nom exact>")
            except (cerveau.ErreurIA, KeyError) as e:
                ui.erreur(str(e))
        elif cmd == "rond":
            if reste in ("off", "non", "classique"):
                c["interface"] = "classique"
            elif reste in ("on", "oui", ""):
                c["interface"] = "rond"
            config.sauver(c)
            ui.info("Interface : " + ("un rond animé" if c["interface"] == "rond" else "texte classique"))
        elif cmd == "cle":
            if reste not in config.ENV_CLES:
                return ui.erreur("Usage : /cle groq  (ou gemini, anthropic, openai, elevenlabs)")
            ui.info("Colle la clé avec un CLIC DROIT dans la fenêtre (Ctrl+V ne marche pas toujours ici).")
            ui.info("Rien ne s'affiche pendant la saisie : c'est normal. Valide avec Entrée.")
            brut = getpass.getpass(f"  Clé {reste} : ")
            cle = "".join(ch for ch in brut if ch.isprintable()).strip().strip("\"'")
            if not cle or not cle.isascii() or " " in cle:
                return ui.erreur("Clé vide ou contenant des caractères invalides. Recommence avec /cle.")
            ui.info(f"Reçu : {len(cle)} caractères, commence par « {cle[:4]} ».")
            ok, msg = cerveau.tester_cle(reste, cle)
            if ok is False:
                return ui.erreur(msg + " Rien n'a été enregistré. Vérifie la clé sur le site, puis refais /cle.")
            (ui.succes if ok else ui.avertir)(msg)
            if config.stocker_cle(c, reste, cle):
                ui.succes("Clé enregistrée, chiffrée pour ton compte Windows.")
            else:
                ui.avertir(f"Clé non enregistrée (Windows uniquement). Définis plutôt la variable {config.ENV_CLES[reste]}.")
        elif cmd == "memoire":
            for i, t in self.mem.faits() or []:
                print(f"{ui.CYD}  n°{i}  {t}{ui.RAZ}")
            if not self.mem.faits():
                ui.info("Mémoire vide.")
        elif cmd == "oublier":
            ui.succes("Oublié.") if reste.isdigit() and self.mem.oublier_fait(reste) else ui.erreur("Usage : /oublier <n°>")
        elif cmd == "rappels":
            print(ui.CYD + outils.t_rappels(self.ctx) + ui.RAZ)
        elif cmd == "journal":
            for ts, nom, args, dec, res in self.mem.journal(20):
                quand = datetime.datetime.fromtimestamp(ts).strftime("%d/%m %H:%M")
                print(f"{ui.GRIS}  {quand} {ui.CYD}{nom:<18}{ui.RAZ} {dec:<8} {ui.GRIS}{args[:50]}{ui.RAZ}")
        elif cmd == "permissions":
            p = reste.split()
            if len(p) == 2 and p[0] in outils.REGISTRE and p[1] in ("auto", "ask", "deny"):
                c["permissions"][p[0]] = p[1]
                config.sauver(c)
            for nom in outils.REGISTRE:
                n = outils.niveau(c, nom)
                couleur = {"auto": ui.VERT, "ask": ui.JAUNE, "deny": ui.ROUGE}[n]
                print(f"  {nom:<20}{couleur}{n}{ui.RAZ}")
        elif cmd == "dossier":
            if reste.startswith("ajouter "):
                c["dossiers_autorises"].append(reste[8:].strip().strip('"'))
                config.sauver(c)
            for d in c["dossiers_autorises"]:
                ui.info(d)
        elif cmd == "agent":
            if reste in cerveau.AGENTS:
                self.cerveau.agent = reste
            elif reste in ("off", "aucun"):
                self.cerveau.agent = None
            ui.info(f"Agent actif : {self.cerveau.agent or 'général'}  (disponibles : {', '.join(cerveau.AGENTS)})")
        elif cmd == "personnalite":
            if reste in cerveau.PERSONNALITES:
                c["personnalite"] = reste
                config.sauver(c)
            ui.info(f"Personnalité : {c['personnalite']}")
        elif cmd == "nom":
            if reste:
                c["nom_utilisateur"] = reste
                config.sauver(c)
            ui.info(f"Je t'appelle : {c['nom_utilisateur'] or '(pas de nom)'}")
        elif cmd == "tutoiement":
            if reste in ("on", "off"):
                c["tutoiement"] = reste == "on"
                config.sauver(c)
            ui.info("Tutoiement : " + ("oui" if c["tutoiement"] else "non"))
        elif cmd == "voix":
            if not self.voix.disponible:
                return ui.avertir("La synthèse vocale intégrée fonctionne sous Windows uniquement.")
            if reste == "liste":
                if modvoix.edge_installe():
                    ui.info("Voix naturelles (Edge) :")
                    for v in self.voix.voix_edge():
                        ui.info("  " + v)
                ui.info("Voix Windows (secours) :")
                for v in self.voix.voix_installees():
                    ui.info("  " + v)
                return
            elif reste in ("on", "off"):
                c["voix"]["activee"] = reste == "on"
                config.sauver(c)
            elif reste.lower().startswith("elevenlabs"):
                cle = config.lire_cle(c, "elevenlabs")
                if not cle:
                    return ui.erreur("Pas de clé ElevenLabs. Crée un compte gratuit sur elevenlabs.io, puis tape /cle elevenlabs.")
                choix = reste[10:].strip()
                try:
                    voix_dispo = modvoix.lister_voix_elevenlabs(cle)
                except Exception as e:
                    if not choix:
                        return ui.erreur(f"{e}\n  Si ta clé est restreinte, donne directement l'identifiant d'une voix : /voix elevenlabs <voice_id>")
                    voix_dispo = [(choix, choix)]  # clé sans droit de lecture des voix : identifiant brut
                if choix:
                    trouve = [v for v in voix_dispo if v[0].lower().startswith(choix.lower()) or v[1] == choix]
                    if not trouve:
                        ui.info("Voix disponibles : " + ", ".join(n for n, _ in voix_dispo))
                        return ui.erreur(f"Aucune voix « {choix} ».")
                    c["voix"]["elevenlabs_voix"] = trouve[0][1]
                    ui.info(f"Voix choisie : {trouve[0][0]}")
                elif voix_dispo and not c["voix"]["elevenlabs_voix"]:
                    ui.info("Voix disponibles : " + ", ".join(n for n, _ in voix_dispo) + "  (choix : /voix elevenlabs <nom>)")
                c["voix"]["moteur"] = "elevenlabs"
                c["voix"]["activee"] = True
                config.sauver(c)
            elif reste.lower() == "edge":
                c["voix"]["moteur"] = "edge"
                c["voix"]["activee"] = True
                config.sauver(c)
            elif reste:
                # un nom en « …Neural » est une voix Edge, sinon une voix Windows
                c["voix"]["nom_edge" if reste.endswith("Neural") else "nom"] = reste
                c["voix"]["activee"] = True
                config.sauver(c)
            if self.voix.moteur() == "elevenlabs":
                moteur = "voix ElevenLabs (quota gratuit limité ; Edge prend le relais s'il est épuisé)"
            elif self.voix.moteur() == "edge":
                moteur = f"voix naturelle {c['voix']['nom_edge']}"
            else:
                moteur = "voix Windows robotique — pour mieux : pip install edge-tts, puis relance JARVIS"
            ui.info("Voix : " + ("activée" if c["voix"]["activee"] else "désactivée") + f" · {moteur}")
            if c["voix"]["activee"]:
                self.voix.parler("Voix activée. Je suis à votre service.")
                time.sleep(4)
                if self.voix.dernier_probleme:
                    ui.avertir("Voix naturelle indisponible (internet ?), voix de secours utilisée.")
                    ui.info(self.voix.dernier_probleme.strip().splitlines()[-1][:150])
        elif cmd in ("micro", "ecoute"):
            m = c["micro"]
            if reste == "auto":
                m["auto"] = not m["auto"]
                config.sauver(c)
                return ui.info("Micro au démarrage : " + ("oui" if m["auto"] else "non"))
            if reste == "mot":
                m["mot_reveil"] = not m["mot_reveil"]
                config.sauver(c)
                return ui.info("Mot de réveil « Jarvis » : " + ("obligatoire" if m["mot_reveil"] else "inutile (il réagit à tout)"))
            self.boucle_micro()
        elif cmd == "pin":
            if config.a_un_pin(c) and not config.verifier_pin(c, getpass.getpass("  PIN actuel : ")):
                return ui.erreur("PIN incorrect.")
            nouveau = getpass.getpass("  Nouveau PIN (vide = retirer) : ")
            config.definir_pin(c, nouveau)
            ui.succes("PIN défini." if nouveau else "PIN retiré.")
        elif cmd == "maj" and getattr(sys, "frozen", False):
            ui.info("Tu utilises JARVIS.exe : une mise à jour = un nouveau JARVIS.exe (remplace l'ancien fichier).")
        elif cmd == "maj":
            zips = sorted((Path.home() / "Downloads").glob("JARVIS*.zip"), key=lambda p: p.stat().st_mtime, reverse=True)
            if not zips:
                return ui.erreur("Aucun JARVIS*.zip dans ton dossier Téléchargements. Télécharge d'abord le nouveau zip.")
            z = zips[0]
            quand = datetime.datetime.fromtimestamp(z.stat().st_mtime).strftime("%d/%m %H:%M")
            if not ui.demander_autorisation("MISE À JOUR", f"Installer {z.name} (téléchargé le {quand})\ndans {Path(__file__).resolve().parent}\nTes clés, ta mémoire et tes réglages ne sont pas touchés."):
                return ui.info("Mise à jour annulée.")
            try:
                fichiers = appliquer_maj(z, Path(__file__).resolve().parent)
            except (OSError, zipfile.BadZipFile) as e:
                return ui.erreur(f"Mise à jour impossible : {e}")
            ui.succes(f"{len(fichiers)} fichiers mis à jour. Ferme JARVIS (/quitter) et relance-le.")
        elif cmd == "annuler":
            ui.info(outils.annuler_dernier_rangement(self.ctx))
        elif cmd == "effacer":
            self.historique.clear()
            self.mem.effacer_conversations()
            ui.succes("Historique effacé.")
        else:
            ui.erreur("Commande inconnue. Tape /aide.")

    # ------------------------------------------------------------------
    # Parler à JARVIS
    # ------------------------------------------------------------------
    @staticmethod
    def _touche():
        """Touche pressée (Windows), sinon None."""
        if sys.platform != "win32":
            return None
        import msvcrt
        if not msvcrt.kbhit():
            return None
        ch = msvcrt.getwch()
        if ch in ("\x00", "\xe0"):  # touche spéciale : on avale le code suivant
            msvcrt.getwch()
            return None
        return ch.lower()

    def attendre_fin_de_parole(self):
        """Ne pas écouter pendant que JARVIS parle (il s'entendrait lui-même)."""
        while self.voix.etat != "idle":
            time.sleep(0.1)
        time.sleep(0.3)

    def confirmer_voix(self, titre, details):
        """Autorisation à la voix (« oui » / « non ») ou au clavier (O / N). Sans réponse : refus."""
        ui.panneau_autorisation(titre, details, "Dis « oui » pour autoriser, « non » pour refuser · ou touche O / N")
        try:
            self.voix.parler(f"J'ai besoin de ton autorisation : {titre}. Dis oui ou non.")
            self.attendre_fin_de_parole()
            fin = time.time() + 25
            while time.time() < fin:
                type_, donnee = self.micro.ecouter(timeout=max(1, fin - time.time()), touche=self._touche)
                if type_ == "touche":
                    if donnee in ("o", "y"):
                        return True
                    if donnee in ("n", "\x1b"):
                        return False
                elif type_ == "audio":
                    texte = self.micro.transcrire(donnee).lower()
                    if re.search(r"\b(non|pas|annule|refuse|stop)\b", texte):
                        return False
                    if re.search(r"\b(oui|ouais|ok|d'accord|vas-y|autorise|confirme|affirmatif)\b", texte):
                        return True
            return False
        except Exception as e:
            ui.erreur(f"Confirmation vocale impossible : {e}")
            return False
        finally:
            ui.fermer_panneau()

    def boucle_micro(self):
        if not entree_vocale.disponible():
            return ui.erreur("Micro indisponible. Installe-le :  pip install sounddevice  (puis relance JARVIS)")
        if not config.lire_cle(self.cfg, "groq"):
            return ui.erreur("La reconnaissance vocale utilise Groq : tape d'abord /cle groq")
        self.micro = entree_vocale.Micro(self.cfg)
        reveil = re.compile(entree_vocale.MOT_REVEIL.pattern, re.I)
        ancien = self.ctx.confirmer
        self.ctx.confirmer = self.confirmer_voix
        suivi_jusqua, dernier = 0.0, ""

        def statut(msg):
            nonlocal dernier
            if msg != dernier:
                dernier = msg
                ui.info(msg)

        try:
            while True:
                self.attendre_fin_de_parole()
                statut("● Je t'écoute…" if time.time() < suivi_jusqua else "● À l'écoute — dis « Jarvis, … »  (Entrée ou Échap = clavier)")
                try:
                    type_, donnee = self.micro.ecouter(touche=self._touche)
                except Exception as e:
                    ui.erreur(f"Micro : {e}")
                    break
                if type_ == "touche":
                    if donnee in ("\r", "\x1b", "q"):
                        break
                    continue
                if type_ != "audio":
                    continue
                if self.rond:
                    self.rond.penser = True
                try:
                    texte = self.micro.transcrire(donnee)
                except Exception as e:
                    ui.erreur(str(e)[:150])
                    time.sleep(2)
                    continue
                finally:
                    if self.rond:
                        self.rond.penser = False
                if not texte:
                    continue
                suivi = time.time() < suivi_jusqua
                m = reveil.search(texte)
                if not m and not suivi and self.cfg["micro"]["mot_reveil"]:
                    continue  # pas pour JARVIS
                demande = (texte[m.end():] if m else texte).strip(" ,.!?:;-")
                if not demande:
                    self.voix.parler("Oui ?")
                    ui.info("Oui ?")
                    suivi_jusqua = time.time() + self.cfg["micro"]["suivi_s"]
                    continue
                if re.search(r"arr[eê]te.{0,12}[eé]cout|mets.toi en veille|coupe le micro", demande.lower()):
                    self.voix.parler("D'accord, je me mets en veille.")
                    self.attendre_fin_de_parole()
                    break
                ui.info(f"Entendu : {demande}")
                self.converser(demande)
                self.attendre_fin_de_parole()
                suivi_jusqua = time.time() + self.cfg["micro"]["suivi_s"]
        except KeyboardInterrupt:
            pass
        finally:
            self.ctx.confirmer = ancien
            self.micro = None
            ui.info("Micro coupé. Tu peux écrire.")

    # ------------------------------------------------------------------
    def demarrer_interface(self):
        """Rond animé si possible (terminal assez grand), sinon interface texte."""
        if self.cfg["interface"] == "rond" and sys.stdout.isatty() and shutil.get_terminal_size().lines >= 20:
            if self.voix.disponible and not self.cfg["voix"]["activee"]:
                self.cfg["voix"]["activee"] = True  # le rond est fait pour parler
                config.sauver(self.cfg)
            self.rond = ui.Rond(lambda: self.voix.etat, lambda: self.cfg["voix"]["activee"] and self.voix.disponible)
            self.rond.demarrer()
            self.rond.statut("Écris ta demande · /aide · /rond off pour l'interface texte")
        else:
            self.rond = None
            ui.banniere(self.etat())

    def executer_commande(self, ligne):
        """Les commandes affichent du texte : on rend l'écran au texte, puis on revient au rond."""
        nom = ligne[1:].split(" ")[0].lower()
        if not self.rond or nom in ("micro", "ecoute"):  # l'écoute micro reste dans le rond
            return self.commande(ligne)
        self.rond.pause()
        self.commande(ligne)  # EOFError (/quitter) remonte : écran déjà propre
        if self.cfg["interface"] == "rond":
            try:
                input("\n  Entrée pour revenir au rond… ")
            except (EOFError, KeyboardInterrupt):
                pass
            self.rond.demarrer()
            self.rond.statut("Prêt.")
        else:
            self.rond = None
            ui.banniere(self.etat())

    def lancer(self):
        ui.init()
        if not self.authentifier():
            return
        self.demarrer_interface()
        threading.Thread(target=self.rappels_en_fond, daemon=True).start()
        if self.cfg["micro"]["auto"]:
            self.boucle_micro()
        while True:
            try:
                ligne = input(ui.invite()).strip()
            except (EOFError, KeyboardInterrupt):
                break
            if not ligne:
                continue
            if ligne.lower().startswith("jarvis"):
                ligne = ligne[6:].lstrip(" ,:;!") or ligne
            try:
                if ligne.startswith("/"):
                    self.executer_commande(ligne)
                else:
                    self.converser(ligne)
            except EOFError:
                break
            except KeyboardInterrupt:
                self.voix.arreter()
                ui.avertir("Interrompu.")
            except Exception as e:  # ne jamais planter la boucle
                ui.erreur(f"Erreur inattendue : {e}")
        self.fin.set()
        self.voix.arreter()
        if self.rond:
            self.rond.arreter()
        ui.info("À bientôt.")


if __name__ == "__main__":
    j = Jarvis()
    try:
        j.lancer()
    except Exception:
        import traceback

        if j.rond:
            j.rond.arreter()

        traceback.print_exc()
        input("\nErreur fatale. Appuie sur Entrée pour fermer… ")
