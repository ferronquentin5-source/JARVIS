"""Interface JARVIS : une bulle sur fond noir, et on se parle. Pas de champ de texte.

Clique sur la bulle (ou appuie sur Espace) : la conversation démarre. Tu parles, JARVIS répond à voix
haute, puis il t'écoute de nouveau, sans rien toucher. Clique de nouveau pour arrêter. Si tu préfères
écrire, tape directement au clavier : le texte apparaît sous la bulle, Entrée l'envoie.
"""
import queue
import re
import sys
import threading
import time
import tkinter as tk
from tkinter import messagebox, simpledialog

import config
import entree_vocale
import jarvis as moteur_jarvis
import orbe


NOIR = "#000000"
TEXTE = "#E3EEEE"
LEGENDE = (143, 176, 173)     # couleur de la légende, avant fondu vers le noir
SAISIE = (207, 245, 241)
CHAMP = "#050909"             # fond des fenêtres d'autorisation
ERREUR_RGB = (213, 125, 125)
POLICE = "Segoe UI"
POLICE_LEGENDE = ("Segoe UI Light", 15)
ARRET_VOCAL = re.compile(r"arr[eê]te.{0,12}[eé]cout|mets.toi en veille|coupe le micro|au revoir|[àa] plus tard|"
                         r"stop jarvis|c'est tout", re.I)


def _teinte(rgb, opacite):
    """Couleur « rgb » fondue vers le noir (tkinter n'a pas de transparence)."""
    o = max(0.0, min(1.0, opacite))
    return "#%02x%02x%02x" % tuple(int(c * o) for c in rgb)


class BulleAnime(tk.Canvas):
    """Orbe de JARVIS : anneau 3D de particules (voir orbe.py), dessiné avec des objets réutilisés.

    Les objets du canvas sont créés une seule fois puis déplacés à chaque image (bien plus rapide
    que tout effacer et redessiner). Si l'ordinateur peine, la qualité baisse toute seule.
    Elle porte aussi la légende (dernier échange) et le texte en cours de saisie, sans aucun cadre.
    """

    CIBLE_S = 1 / 30

    def __init__(self, parent, mode, niveau, reduits=lambda: False):
        super().__init__(parent, bg=NOIR, highlightthickness=0, bd=0, cursor="hand2", takefocus=True)
        self.mode = mode
        self.niveau = niveau
        self.reduits = reduits
        self.orbe = orbe.Orbe()
        self.dernier = time.monotonic()
        self.cout = 0.012          # coût moyen d'une image (secondes)
        self.actifs = self.orbe.nombre
        self.items_halo, self.items_noyau, self.items_ondes = [], [], []
        self.items_lueur_large, self.items_lueur, self.items_fils = [], [], []
        self.items_traits, self.couleurs_traits = [], []
        # légende : texte, couleur de base, début d'affichage, durée avant fondu
        self.legende, self.legende_rgb, self.legende_t0, self.legende_duree = "", LEGENDE, 0.0, 0.0
        self.saisie = ""
        self._construire()
        self.after(40, self._boucle)

    # -- construction ------------------------------------------------------
    def _construire(self):
        o = self.orbe
        for _ in o.halo():
            self.items_halo.append(self.create_oval(0, 0, 0, 0, fill=NOIR, outline=""))
        for _ in o.lueur_noyau():
            self.items_noyau.append(self.create_oval(0, 0, 0, 0, fill=NOIR, outline=""))
        for _ in range(4):
            self.items_ondes.append(self.create_oval(0, 0, 0, 0, outline=orbe.COULEURS[0], width=1, state="hidden"))
        for _ in range(orbe.NB_FILAMENTS):
            self.items_lueur_large.append(self.create_line(0, 0, 0, 0, fill=orbe.COULEURS[1], width=9,
                                                           capstyle="round", joinstyle="round"))
        for _ in range(orbe.NB_FILAMENTS):
            self.items_lueur.append(self.create_line(0, 0, 0, 0, fill=orbe.COULEURS[2], width=4,
                                                     capstyle="round", joinstyle="round"))
        for _ in range(o.nombre):
            self.items_traits.append(self.create_line(0, 0, 0, 0, fill=orbe.COULEURS[0], width=1))
            self.couleurs_traits.append(0)
        for _ in range(orbe.NB_FILAMENTS):
            self.items_fils.append(self.create_line(0, 0, 0, 0, fill=orbe.COULEURS[4], width=1,
                                                    capstyle="round", joinstyle="round"))
        self.item_legende = self.create_text(0, 0, text="", fill=NOIR, font=POLICE_LEGENDE,
                                             anchor="n", justify="center")
        self.item_saisie = self.create_text(0, 0, text="", fill=NOIR, font=("Segoe UI", 15),
                                            anchor="n", justify="center")

    # -- texte -------------------------------------------------------------
    def dire(self, texte, rgb=LEGENDE, duree=None):
        """Affiche une légende sous la bulle. Elle s'efface seule après un temps lié à sa longueur."""
        self.legende = texte
        self.legende_rgb = rgb
        self.legende_t0 = time.monotonic()
        self.legende_duree = duree if duree is not None else 5.0 + len(texte) * 0.045

    def garder_legende(self):
        """Repousse l'effacement (tant que JARVIS parle)."""
        if self.legende:
            self.legende_t0 = time.monotonic()

    def saisir(self, texte):
        self.saisie = texte

    # -- boucle ------------------------------------------------------------
    def _boucle(self):
        if not self.winfo_exists():
            return
        debut = time.monotonic()
        if self.winfo_viewable():
            self.dessiner(debut)
        self.cout = self.cout * 0.9 + (time.monotonic() - debut) * 0.1
        self._adapter_qualite()
        reste = int(max(1, (self.CIBLE_S - (time.monotonic() - debut)) * 1000))
        self.after(reste, self._boucle)

    def _adapter_qualite(self):
        """Trop lent : on retire des particules (celles de la fin, réparties uniformément)."""
        if self.cout > 0.026 and self.actifs > 520:
            ancien = self.actifs
            self.actifs = max(520, int(self.actifs * 0.85))
            for i in range(self.actifs, ancien):
                self.itemconfigure(self.items_traits[i], state="hidden")

    def dessiner(self, maintenant):
        dt = maintenant - self.dernier
        self.dernier = maintenant
        largeur = max(1, self.winfo_width())
        hauteur = max(1, self.winfo_height())
        rayon = min(largeur * 0.62, hauteur * 0.60) * 0.5
        cx, cy = largeur / 2, hauteur * 0.45

        o = self.orbe
        o.mettre_a_jour(dt, self.mode(), self.niveau(), self.reduits())

        for item, (r, couleur) in zip(self.items_halo, o.halo()):
            r *= rayon
            self.coords(item, cx - r, cy - r, cx + r, cy + r)
            self.itemconfigure(item, fill=couleur)
        for item, (r, couleur) in zip(self.items_noyau, o.lueur_noyau()):
            r *= rayon
            self.coords(item, cx - r, cy - r, cx + r, cy + r)
            self.itemconfigure(item, fill=couleur)
        ondes = o.ondes_visibles()
        for i, item in enumerate(self.items_ondes):
            if i < len(ondes) and ondes[i][1] > 0:
                r = ondes[i][0] * rayon
                self.coords(item, cx - r, cy - r, cx + r, cy + r)
                self.itemconfigure(item, outline=orbe.COULEURS[ondes[i][1]], state="normal")
            else:
                self.itemconfigure(item, state="hidden")

        for item, ligne in zip(self.items_lueur, o.filaments()):
            self.coords(item, *[v for x, y in ligne for v in (cx + x * rayon, cy + y * rayon)])
        for large, fin, vif in zip(self.items_lueur_large, self.items_lueur, self.items_fils):
            c = self.coords(fin)
            self.coords(large, *c)
            self.coords(vif, *c)

        cache = self.couleurs_traits
        for i, (x, y, niveau, taille, x2, y2) in enumerate(o.points(self.actifs)):
            px, py = cx + x * rayon, cy + y * rayon
            if x2 == x and y2 == y:
                qx, qy = px + taille, py  # simple point
            else:
                qx, qy = cx + x2 * rayon, cy + y2 * rayon
            item = self.items_traits[i]
            self.coords(item, px, py, qx, qy)
            if cache[i] != niveau:
                cache[i] = niveau
                self.itemconfigure(item, fill=orbe.COULEURS[niveau])

        self._dessiner_textes(maintenant, largeur, hauteur, cx, cy, rayon)

    def _dessiner_textes(self, maintenant, largeur, hauteur, cx, cy, rayon):
        y = min(hauteur - 70, cy + rayon * 1.52)
        largeur_texte = max(260, min(780, largeur - 120))
        # légende : pleine, puis fondu en 1,5 s
        age = maintenant - self.legende_t0
        if self.legende and age < self.legende_duree + 1.5:
            opacite = 1.0 if age < self.legende_duree else 1.0 - (age - self.legende_duree) / 1.5
            self.coords(self.item_legende, cx, y)
            self.itemconfigure(self.item_legende, text=self.legende, width=largeur_texte,
                               fill=_teinte(self.legende_rgb, opacite))
        else:
            self.itemconfigure(self.item_legende, text="")
        # saisie au clavier : même endroit, plus vive, avec un curseur qui clignote
        if self.saisie:
            curseur = "▏" if int(maintenant * 1.6) % 2 == 0 else " "
            self.coords(self.item_saisie, cx, y)
            self.itemconfigure(self.item_saisie, text=self.saisie + curseur, width=largeur_texte,
                               fill=_teinte(SAISIE, 1.0))
            self.itemconfigure(self.item_legende, text="")
        else:
            self.itemconfigure(self.item_saisie, text="")


class InterfaceJarvis:
    def __init__(self):
        self.assistant = moteur_jarvis.Jarvis()
        self.root = tk.Tk()
        self.events = queue.Queue()
        self.state = "ready"
        self.level = 0.0
        self.busy = False
        self.convo = False                       # conversation vocale en cours
        self.convo_thread = None
        self.arret_ecoute = threading.Event()    # coupe l'écoute en cours
        self.saisie_queue = queue.Queue()        # texte tapé pendant une conversation
        self.saisie = ""
        self._approbations = []

        self.root.title("JARVIS")
        largeur = max(620, min(980, self.root.winfo_screenwidth() - 80))
        hauteur = max(620, min(860, self.root.winfo_screenheight() - 100))
        x = max(0, (self.root.winfo_screenwidth() - largeur) // 2)
        y = max(0, (self.root.winfo_screenheight() - hauteur) // 2)
        self.root.geometry(f"{largeur}x{hauteur}+{x}+{y}")
        self.root.minsize(420, 520)
        self.root.configure(bg=NOIR)
        self.root.protocol("WM_DELETE_WINDOW", self.fermer)

        self.bulle = BulleAnime(self.root, self._mode_bulle, lambda: self.level,
                                lambda: bool(self.assistant.cfg.get("mouvements_reduits")))
        self.bulle.pack(fill="both", expand=True)
        self.bulle.bind("<Button-1>", self._clic)
        self.root.bind("<Key>", self._touche)
        self.root.bind("<Control-v>", self._coller)
        self.root.bind("<F11>", self._plein_ecran)
        self.root.bind("<Alt-v>", lambda _e: self._basculer_voix())
        self.bulle.focus_set()
        self.assistant.ctx.confirmer = self._demander_autorisation
        if not self._verifier_pin():
            self.root.destroy()
            return

        self.bulle.dire("Clique sur la bulle pour parler", duree=9.0)
        self.root.after(50, self._lire_evenements)
        self.root.after(5000, self._verifier_rappels)

    # -- état de la bulle ----------------------------------------------------
    def _mode_bulle(self):
        v = self.assistant.voix.etat
        if v == "parle":
            return "speaking"
        if v == "preparation":
            return "thinking"
        return self.state

    def _changer_etat(self, etat):
        if etat in ("ready", "listening", "transcribing", "thinking", "speaking"):
            self.state = etat
            titres = {"listening": "JARVIS · à l'écoute", "transcribing": "JARVIS · je t'ai entendu",
                      "thinking": "JARVIS · je réfléchis", "speaking": "JARVIS · je réponds"}
            self.root.title(titres.get(etat, "JARVIS"))

    # -- interactions --------------------------------------------------------
    def _clic(self, _event=None):
        """Clic sur la bulle : démarrer / couper la parole de JARVIS / arrêter la conversation."""
        self.bulle.focus_set()
        if not self.convo:
            self.demarrer_convo()
        elif self.assistant.voix.etat != "idle":
            self.assistant.voix.arreter()       # je l'interromps : il m'écoute tout de suite
        else:
            self.arreter_convo()

    def _touche(self, event):
        touche = event.keysym
        if touche == "Escape":
            if self.saisie:
                self._maj_saisie("")
            elif self.convo:
                self.arreter_convo()
            return "break"
        if touche == "Return":
            self._valider_saisie()
            return "break"
        if touche == "BackSpace":
            self._maj_saisie(self.saisie[:-1])
            return "break"
        if touche == "space" and not self.saisie:
            self._clic()
            return "break"
        if event.char and event.char.isprintable() and not (event.state & 0x4):
            self._maj_saisie(self.saisie + event.char)
            return "break"

    def _coller(self, _event=None):
        try:
            texte = self.root.clipboard_get()
        except tk.TclError:
            return "break"
        self._maj_saisie((self.saisie + " ".join(texte.split()))[:500])
        return "break"

    def _maj_saisie(self, texte):
        self.saisie = texte
        self.bulle.saisir(texte)

    def _valider_saisie(self):
        texte = self.saisie.strip()
        self._maj_saisie("")
        if not texte:
            return
        commande = texte.lower()
        if commande == "/cle groq":
            return self._configurer_cle()
        if commande in ("/voix", "/voix on", "/voix off"):
            return self._basculer_voix(commande)
        if commande == "/effacer":
            self.assistant.historique.clear()
            self.assistant.mem.effacer_conversations()
            return self.bulle.dire("Historique effacé.")
        if commande in ("/aide", "/?"):
            return self.bulle.dire("Clique sur la bulle et parle. Échap ou un nouveau clic arrête. "
                                   "/cle groq · /voix on|off · /effacer", duree=10)
        if self.convo:
            self.saisie_queue.put(texte)       # traité à la prochaine boucle d'écoute
            self.arret_ecoute.set()
        elif not self.busy:
            threading.Thread(target=self._traiter_unique, args=(texte,), name="JARVIS-texte", daemon=True).start()

    # -- conversation vocale ---------------------------------------------------
    def demarrer_convo(self):
        if not entree_vocale.disponible():
            return self.bulle.dire("Pour parler, installe le micro : python -m pip install sounddevice", ERREUR_RGB, 12)
        if not config.lire_cle(self.assistant.cfg, "groq"):
            return self.bulle.dire("La reconnaissance vocale utilise Groq. Écris /cle groq puis Entrée.", ERREUR_RGB, 12)
        if self.busy:
            return
        cfg = self.assistant.cfg
        if self.assistant.voix.disponible and not cfg["voix"]["activee"]:
            cfg["voix"]["activee"] = True        # une conversation se fait à voix haute
            try:
                config.sauver(cfg)
            except OSError:
                pass
        self.convo = True
        self.arret_ecoute.clear()
        self.bulle.dire("Je t'écoute", duree=2.5)
        self.convo_thread = threading.Thread(target=self._boucle_convo, name="JARVIS-conversation", daemon=True)
        self.convo_thread.start()

    def arreter_convo(self):
        self.convo = False
        self.arret_ecoute.set()
        self.assistant.voix.arreter()

    def _attendre_voix(self):
        """Ne pas écouter pendant que JARVIS parle : il s'entendrait lui-même."""
        while self.convo and self.assistant.voix.etat != "idle":
            time.sleep(0.08)
        time.sleep(0.35)

    def _boucle_convo(self):
        micro = entree_vocale.Micro(self.assistant.cfg)
        dernier_son = time.time()
        echecs = 0
        try:
            while self.convo:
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
                    self.events.put(("state", "listening"))
                    type_, donnee = micro.ecouter(timeout=20, arret=self.arret_ecoute,
                                                  sur_niveau=lambda n: self.events.put(("audio_level", n)))
                    self.events.put(("audio_level", 0.0))
                    if type_ != "audio":
                        if time.time() - dernier_son > 75 and self.convo:
                            self.events.put(("veille", None))
                            break
                        continue
                    dernier_son = time.time()
                    self.events.put(("state", "transcribing"))
                    try:
                        texte = micro.transcrire(donnee)
                        echecs = 0
                    except Exception as exc:
                        echecs += 1
                        self.events.put(("error", str(exc)[:160]))
                        if echecs >= 3:
                            break
                        time.sleep(1.5)
                        continue
                    if not texte:
                        continue
                    if ARRET_VOCAL.search(texte):
                        self.events.put(("veille", "À bientôt."))
                        break
                    self.events.put(("heard", texte))
                dernier_son = time.time()
                self._echanger(texte)
        except Exception as exc:
            self.events.put(("error", f"Micro : {exc}"))
        finally:
            self.convo = False
            self.events.put(("convo_end", None))

    def _echanger(self, texte):
        self.busy = True
        try:
            self.assistant.converser(
                texte,
                on_response=lambda reponse: self.events.put(("response", reponse)),
                on_event=lambda nom, detail=None: self.events.put((nom, detail)),
            )
        except Exception as exc:
            self.events.put(("error", f"{type(exc).__name__} : {exc}"))
        finally:
            self.busy = False
            self.events.put(("done", None))

    def _traiter_unique(self, texte):
        """Une demande écrite, hors conversation : la réponse s'affiche (et se dit si la voix est active)."""
        self.events.put(("state", "thinking"))
        self._echanger(texte)

    def _demander_autorisation(self, titre, details):
        termine = threading.Event()
        resultat = {"ok": False}
        self.events.put(("approval", (titre, details, termine, resultat)))
        termine.wait()
        return resultat["ok"]

    def _fenetre_autorisation(self, titre, details, termine, resultat):
        self._approbations.append((termine, resultat))
        fenetre = tk.Toplevel(self.root)
        fenetre.title("Autorisation requise · JARVIS")
        fenetre.configure(bg="#0A0D0D")
        fenetre.resizable(False, False)
        fenetre.transient(self.root)
        fenetre.grab_set()
        fenetre.geometry("540x350")

        def finir(ok):
            resultat["ok"] = ok
            termine.set()
            if (termine, resultat) in self._approbations:
                self._approbations.remove((termine, resultat))
            try:
                fenetre.grab_release()
                fenetre.destroy()
            except tk.TclError:
                pass

        fenetre.protocol("WM_DELETE_WINDOW", lambda: finir(False))
        corps = tk.Frame(fenetre, bg="#0A0D0D", padx=24, pady=20)
        corps.pack(fill="both", expand=True)
        tk.Label(corps, text=titre, bg="#0A0D0D", fg=TEXTE,
                 font=(POLICE, 15, "bold")).pack(anchor="w", pady=(0, 12))
        contenu = tk.Text(corps, height=7, wrap="word", bg=CHAMP, fg=TEXTE,
                          relief="flat", bd=0, font=(POLICE, 10), padx=10, pady=10)
        contenu.insert("1.0", details or "JARVIS n’a pas fourni de détail supplémentaire.")
        contenu.configure(state="disabled")
        contenu.pack(fill="both", expand=True)
        boutons = tk.Frame(corps, bg="#0A0D0D")
        boutons.pack(fill="x", pady=(14, 0))
        tk.Button(boutons, text="Refuser", command=lambda: finir(False),
                  bg="#172120", fg=TEXTE, relief="flat", padx=15, pady=8).pack(side="right", padx=(8, 0))
        tk.Button(boutons, text="Autoriser", command=lambda: finir(True),
                  bg="#B3F4ED", fg="#03100F", relief="flat", padx=15, pady=8).pack(side="right")
        fenetre.bind("<Escape>", lambda _event: finir(False))

    def _lire_evenements(self):
        if not self.root.winfo_exists():
            return
        while True:
            try:
                nom, detail = self.events.get_nowait()
            except queue.Empty:
                break
            if nom == "response":
                self.bulle.dire(str(detail))
            elif nom == "heard":
                self.bulle.dire("« " + str(detail) + " »", LEGENDE, 4.0)
            elif nom == "state":
                self._changer_etat(detail)
            elif nom == "audio_level":
                self.level = detail
            elif nom in ("error", "warning", "info"):
                self.bulle.dire(str(detail), ERREUR_RGB if nom == "error" else LEGENDE, 8.0)
            elif nom in ("action_start", "action_result"):
                self._changer_etat("thinking")
                if nom == "action_result" and not detail.get("ok"):
                    self.bulle.dire(str(detail.get("resultat") or "L'action a échoué.").splitlines()[0][:200], ERREUR_RGB, 8.0)
            elif nom == "approval":
                titre, details, termine, resultat = detail
                self._fenetre_autorisation(titre, details, termine, resultat)
            elif nom == "veille":
                self.bulle.dire(detail or "Je me mets en veille. Clique sur la bulle pour reprendre.", duree=6.0)
            elif nom == "convo_end":
                self.level = 0.0
            elif nom == "done":
                pass
        voix = self.assistant.voix.etat
        if voix in ("preparation", "parle"):
            self.bulle.garder_legende()
        elif self.convo:
            if self.state in ("ready", "thinking") and not self.busy:
                self._changer_etat("listening")
        elif not self.busy:
            self._changer_etat("ready")
        self.root.after(45, self._lire_evenements)

    def _verifier_rappels(self):
        if not self.root.winfo_exists():
            return
        try:
            for _rid, texte in self.assistant.mem.rappels_dus():
                self.bulle.dire("Rappel : " + texte, duree=15)
                self.assistant.voix.parler("Rappel : " + texte)
        except Exception as exc:
            self.bulle.dire(f"Rappel impossible : {exc}", ERREUR_RGB)
        self.root.after(5000, self._verifier_rappels)

    def _configurer_cle(self):
        cle = simpledialog.askstring("Clé Groq", "Colle ta clé API Groq :",
                                     show="•", parent=self.root)
        if not cle:
            return
        if not cle.isascii() or any(char.isspace() for char in cle):
            self.bulle.dire("La clé semble invalide.", ERREUR_RGB)
            return
        try:
            enregistree = config.stocker_cle(self.assistant.cfg, "groq", cle)
        except OSError:
            enregistree = False
        if enregistree:
            self.bulle.dire("Clé Groq enregistrée de façon chiffrée.")
        else:
            self.bulle.dire("Je n’ai pas pu enregistrer le réglage de voix.", ERREUR_RGB)

    def _basculer_voix(self, commande=None):
        cfg = self.assistant.cfg
        ancien = cfg["voix"]["activee"]
        if commande == "/voix on":
            cfg["voix"]["activee"] = True
        elif commande == "/voix off":
            cfg["voix"]["activee"] = False
        else:
            cfg["voix"]["activee"] = not ancien
        try:
            config.sauver(cfg)
        except OSError:
            cfg["voix"]["activee"] = ancien
            self.bulle.dire("Je n’ai pas pu enregistrer le réglage de voix.", ERREUR_RGB)
            return
        self.bulle.dire("Voix activée." if cfg["voix"]["activee"] else "Voix désactivée.")

    def _plein_ecran(self, _event=None):
        actuel = bool(self.root.attributes("-fullscreen"))
        self.root.attributes("-fullscreen", not actuel)
        return "break"

    def _verifier_pin(self):
        cfg = self.assistant.cfg
        if not config.a_un_pin(cfg):
            return True
        for _ in range(3):
            pin = simpledialog.askstring("Code PIN · JARVIS", "Entre ton code PIN pour continuer.",
                                         show="•", parent=self.root)
            if pin is None:
                return False
            if config.verifier_pin(cfg, pin):
                return True
            messagebox.showerror("Code incorrect", "Le code PIN ne correspond pas.", parent=self.root)
        return False

    def fermer(self):
        self.convo = False
        self.arret_ecoute.set()
        for termine, resultat in self._approbations:
            resultat["ok"] = False
            termine.set()
        self.assistant.fin.set()
        self.assistant.voix.arreter()
        self.root.destroy()


def main():
    if "--tk" not in sys.argv:   # par défaut : bulle GPU dans Chrome/Edge ; --tk force l'ancienne fenêtre
        try:
            import interface_web
            utiliser_web = interface_web.disponible()
        except Exception:
            utiliser_web = False
        if utiliser_web:
            return interface_web.main()
    try:
        app = InterfaceJarvis()
        if app.root.winfo_exists():
            app.root.mainloop()
    except Exception as exc:
        try:
            fenetre = tk.Tk()
            fenetre.withdraw()
            messagebox.showerror("JARVIS ne peut pas démarrer",
                                 f"{type(exc).__name__} : {exc}", parent=fenetre)
            fenetre.destroy()
        except Exception:
            pass


if __name__ == "__main__":
    main()
