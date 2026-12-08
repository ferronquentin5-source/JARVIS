"""Interface terminal de JARVIS : couleurs cyan, bannière, réacteur animé."""
import math
import os
import re
import shutil
import sys
import textwrap
import threading
import time

CY = "\033[96m"
CYD = "\033[36m"
BLEU = "\033[94m"
ROUGE = "\033[91m"
JAUNE = "\033[93m"
VERT = "\033[92m"
GRIS = "\033[90m"
GRAS = "\033[1m"
RAZ = "\033[0m"

BANNIERE = r"""
     ██╗ █████╗ ██████╗ ██╗   ██╗██╗███████╗
     ██║██╔══██╗██╔══██╗██║   ██║██║██╔════╝
     ██║███████║██████╔╝██║   ██║██║███████╗
██   ██║██╔══██║██╔══██╗╚██╗ ██╔╝██║╚════██║
╚█████╔╝██║  ██║██║  ██║ ╚████╔╝ ██║███████║
 ╚════╝ ╚═╝  ╚═╝╚═╝  ╚═╝  ╚═══╝  ╚═╝╚══════╝"""

_verrou = threading.Lock()


def init():
    if os.name == "nt":
        os.system("")  # active les séquences ANSI dans cmd
        try:
            import ctypes

            k = ctypes.windll.kernel32
            h = k.GetStdHandle(-11)
            mode = ctypes.c_uint()
            k.GetConsoleMode(h, ctypes.byref(mode))
            k.SetConsoleMode(h, mode.value | 0x0004)
            k.SetConsoleOutputCP(65001)
            k.SetConsoleCP(65001)
            k.SetConsoleTitleW("JARVIS")
        except Exception:
            pass
    for flux in (sys.stdout, sys.stderr):
        try:
            flux.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass


def largeur():
    return max(40, min(shutil.get_terminal_size((100, 30)).columns - 2, 110))


def effacer():
    print("\033[2J\033[H", end="")


def ligne(titre=""):
    n = largeur()
    if titre:
        t = f"─ {titre} "
        return f"{CYD}{t}{'─' * (n - len(t))}{RAZ}"
    return f"{CYD}{'─' * n}{RAZ}"


def banniere(lignes_etat):
    effacer()
    print(CY + GRAS + BANNIERE + RAZ)
    print(f"{CYD}   Just A Rather Very Intelligent System · version terminal{RAZ}\n")
    print(ligne("ÉTAT"))
    for cle, val in lignes_etat:
        print(f" {CYD}{cle:<12}{RAZ} {val}")
    print(ligne())
    print(f"{GRIS} Parle-moi normalement · /aide pour les commandes · Ctrl+C = arrêt immédiat{RAZ}\n")


def md(texte):
    """Mise en forme minimale : gras, code, puces."""
    texte = re.sub(r"\*\*(.+?)\*\*", GRAS + r"\1" + RAZ + CY, texte)
    texte = re.sub(r"`([^`\n]+)`", JAUNE + r"\1" + RAZ + CY, texte)
    texte = re.sub(r"^\s*[-*] ", "  • ", texte, flags=re.M)
    texte = re.sub(r"^#{1,6}\s*", "", texte, flags=re.M)
    return texte


# --------------------------------------------------------------------------
# Mode « rond » : un seul rond au centre de l'écran, animé quand JARVIS parle
# --------------------------------------------------------------------------
_NIVEAUX = [(" ", None), ("·", 24), ("░", 31), ("▒", 38), ("▓", 45), ("█", 87)]


class Rond:
    actif = None  # instance en cours d'affichage (None = interface classique)
    RESERVE = 11  # lignes sous le rond : statut, saisie, zone d'autorisation

    def __init__(self, etat_voix, voix_active):
        self.etat_voix = etat_voix        # () -> "idle" | "preparation" | "parle"
        self.voix_active = voix_active    # () -> bool : le rond peut-il « parler » ?
        col, lig = shutil.get_terminal_size((100, 30))
        self.cols, self.rows = col, lig
        self.h = max(9, min(lig - self.RESERVE, 31, int((col - 2) / 1.9)))
        self.w = int(self.h * 1.9) | 1
        self.gauche = (col - self.w) // 2 + 1
        cx, cy = (self.w - 1) / 2, (self.h - 1) / 2
        self.r0 = 0.60 * (self.h / 2)
        self.cases = []  # (x, y, rayon, angle) pré-calculés ; x compté en demi-cellules (cellule ≈ 2× plus haute)
        for y in range(self.h):
            for x in range(self.w):
                u, v = (x - cx) * 0.5, y - cy
                self.cases.append((math.hypot(u, v), math.atan2(v, u)))
        self.penser = False
        self.amp = 0.0
        self.fil = None
        self.stop = threading.Event()
        self.t0 = time.time()

    # -- écriture --------------------------------------------------------
    def _ecrire(self, texte):
        with _verrou:
            sys.stdout.write(texte)
            sys.stdout.flush()

    def demarrer(self):
        Rond.actif = self
        self.stop.clear()
        self._ecrire("\033[2J\033[H")
        self.fil = threading.Thread(target=self._boucle, daemon=True)
        self.fil.start()

    def pause(self):
        """Rend l'écran au texte normal (pour les commandes)."""
        self._arreter_fil()
        Rond.actif = None
        self._ecrire("\033[2J\033[H")

    def arreter(self):
        self.pause()

    def _arreter_fil(self):
        if self.fil:
            self.stop.set()
            self.fil.join(timeout=2)
            self.fil = None

    # -- zones sous le rond ------------------------------------------------
    def statut(self, texte, couleur=CYD):
        texte = " ".join(str(texte).split())
        maxi = self.cols - 4
        if len(texte) > maxi:
            texte = texte[: maxi - 1] + "…"
        pad = max(0, (self.cols - len(texte)) // 2)
        self._ecrire(f"\0337\033[{self.h + 1};1H\033[2K{' ' * pad}{couleur}{texte}{RAZ}\0338")

    def placer_saisie(self):
        pad = max(0, (self.cols - 40) // 2)
        self._ecrire(f"\033[{self.h + 2};1H\033[J\033[{self.h + 2};{pad + 1}H")
        return " " * pad + f"{CY}▸ {RAZ}"

    def afficher_zone(self, lignes):
        base = self.h + 3
        sortie = "".join(f"\033[{base + i};3H\033[2K{l}" for i, l in enumerate(lignes))
        self._ecrire(f"\0337{sortie}\0338")

    def effacer_zone(self):
        self._ecrire(f"\0337\033[{self.h + 3};1H\033[J\0338")

    def zone_autorisation(self, lignes, invite):
        base = self.h + 3
        self.afficher_zone(lignes)
        self._ecrire(f"\033[{base + len(lignes)};3H")
        try:
            return input(invite).strip().lower()
        except EOFError:
            return ""
        finally:
            self._ecrire(f"\033[{base};1H\033[J")

    # -- dessin --------------------------------------------------------------
    def _image(self, t, mode, amp):
        """mode : 'idle' | 'parle' | 'pense' ; renvoie les lignes d'écran du rond."""
        r0 = self.r0
        respiration = 0.03 * math.sin(0.9 * t)
        wob = 0.015 + 0.20 * amp + (0.03 if mode == "pense" else 0.0)
        gonfle = 0.12 * amp
        tete = 2.4 * t
        lignes, i = [], 0
        for _y in range(self.h):
            ligne, prec, run = [], None, []
            for _x in range(self.w):
                r, th = self.cases[i]
                i += 1
                R = r0 * (1 + respiration + gonfle + wob * (0.55 * math.sin(3 * th + 2.2 * t)
                                                           + 0.35 * math.sin(5 * th - 3.1 * t)
                                                           + 0.25 * math.sin(2 * th + 1.3 * t)))
                d = (r - R) / 0.85
                inten = math.exp(-d * d)
                if mode == "pense":
                    ecart = abs((th - tete + math.pi) % (2 * math.pi) - math.pi)
                    inten *= 0.25 + 1.5 * math.exp(-(ecart / 0.55) ** 2)
                elif r < R:
                    inten += (0.06 + 0.45 * amp) * (1 - r / R) ** 1.5
                niv = min(len(_NIVEAUX) - 1, int(min(inten, 1.0) * (len(_NIVEAUX) - 1) + 0.5))
                if niv != prec and run:
                    ligne.append(self._segment(prec, run))
                    run = []
                prec = niv
                run.append(_NIVEAUX[niv][0])
            if run:
                ligne.append(self._segment(prec, run))
            lignes.append("".join(ligne))
        return lignes

    @staticmethod
    def _segment(niv, chars):
        car, couleur = _NIVEAUX[niv]
        txt = "".join(chars)
        return txt if couleur is None else f"\033[38;5;{couleur}m{txt}"

    def _boucle(self):
        while not self.stop.is_set():
            try:
                t = time.time() - self.t0
                etat = self.etat_voix()
                if self.penser or etat == "preparation":
                    mode, cible = "pense", 0.0
                elif etat == "parle":
                    mode = "parle"
                    cible = 0.5 + 0.5 * (0.5 * math.sin(7 * t) + 0.3 * math.sin(11.3 * t + 1) + 0.2 * math.sin(17.1 * t + 2))
                else:
                    mode, cible = "idle", 0.0
                self.amp += (cible - self.amp) * 0.35
                img = self._image(t, mode, max(0.0, self.amp))
                sortie = "".join(f"\033[{y + 1};{self.gauche}H{l}{RAZ}" for y, l in enumerate(img))
                self._ecrire("\0337" + sortie + "\0338")
            except Exception:
                pass
            self.stop.wait(0.06)


def rond_actif():
    return Rond.actif is not None


def invite():
    return Rond.actif.placer_saisie() if Rond.actif else f"{CY}▸ {RAZ}"


def jarvis_dit(texte):
    if Rond.actif:
        if not Rond.actif.voix_active():  # le rond ne peut pas parler : on affiche le texte
            Rond.actif.statut(md(texte).replace("\033[1m", "").replace("\033[93m", "").replace("\033[96m", "").replace("\033[0m", ""), CY)
        return
    for para in md(texte).split("\n"):
        morceaux = textwrap.wrap(para, largeur() - 10, break_long_words=False) or [""]
        for m in morceaux:
            print(f"  {CY}{m}{RAZ}")
    print()


def info(texte):
    if Rond.actif:
        return Rond.actif.statut(texte, CYD)
    print(f"{CYD}  {texte}{RAZ}")


def succes(texte):
    if Rond.actif:
        return Rond.actif.statut("✔ " + texte, VERT)
    print(f"{VERT}  ✔ {texte}{RAZ}")


def avertir(texte):
    if Rond.actif:
        return Rond.actif.statut("⚠ " + texte, JAUNE)
    print(f"{JAUNE}  ⚠ {texte}{RAZ}")


def erreur(texte):
    if Rond.actif:
        return Rond.actif.statut("✖ " + texte, ROUGE)
    print(f"{ROUGE}  ✖ {texte}{RAZ}")


def action(nom, args):
    if Rond.actif:
        return Rond.actif.statut(f"⚙ {nom} {str(args)[:80]}", BLEU)
    print(f"{BLEU}  ⚙ {nom}{GRIS} {str(args)[:120]}{RAZ}")


def panneau_autorisation(titre, details, consigne):
    """Affiche la demande d'autorisation sans attendre de saisie clavier (réponse à la voix)."""
    if Rond.actif:
        largeur_max = Rond.actif.cols - 8
        lignes = [f"{JAUNE}AUTORISATION REQUISE · {titre}{RAZ}"] + [l[:largeur_max] for l in details.splitlines()[:5]]
        Rond.actif.afficher_zone(lignes + [f"{JAUNE}{consigne}{RAZ}"])
    else:
        print(f"\n{JAUNE}  ┌─ AUTORISATION REQUISE · {titre}{RAZ}")
        for l in details.splitlines():
            print(f"{JAUNE}  │{RAZ} {l[:largeur() - 6]}")
        print(f"{JAUNE}  └─{RAZ} {consigne}")


def fermer_panneau():
    if Rond.actif:
        Rond.actif.effacer_zone()


def demander_autorisation(titre, details):
    ok = ("o", "oui", "y", "yes")
    if Rond.actif:
        largeur_max = Rond.actif.cols - 8
        lignes = [f"{JAUNE}AUTORISATION REQUISE · {titre}{RAZ}"]
        lignes += [l[:largeur_max] for l in details.splitlines()[:6]]
        return Rond.actif.zone_autorisation(lignes, f"{JAUNE}Autoriser ? [o/N] {RAZ}") in ok
    print()
    print(f"{JAUNE}  ┌─ AUTORISATION REQUISE · {titre} {'─' * 20}{RAZ}")
    for l in details.splitlines():
        print(f"{JAUNE}  │{RAZ} {l[:largeur() - 6]}")
    print(f"{JAUNE}  └─{RAZ} Autoriser ? [o/N] ", end="", flush=True)
    try:
        rep = input().strip().lower()
    except EOFError:
        rep = ""
    return rep in ok


class Reacteur:
    """Anneau animé en caractères pendant que JARVIS réfléchit."""

    N, H, W = 18, 7, 17

    def __init__(self, libelle="réflexion"):
        self.libelle = libelle
        self.stop = threading.Event()
        self.fil = None
        self.rond = Rond.actif
        self.actif = sys.stdout.isatty() and self.rond is None
        cx, cy, rx, ry = self.W // 2, self.H // 2, 7, 3
        self.points = [
            (round(cx + rx * math.cos(2 * math.pi * k / self.N)), round(cy + ry * math.sin(2 * math.pi * k / self.N)))
            for k in range(self.N)
        ]

    def _image(self, t):
        grille = [[" "] * self.W for _ in range(self.H)]
        for (x, y) in self.points:
            grille[y][x] = f"{CYD}·{RAZ}"
        for d in range(4):
            x, y = self.points[(t - d) % self.N]
            grille[y][x] = f"{CY}{'◉●○•'[d]}{RAZ}"
        centre = self.libelle[: self.W - 4].center(self.W - 4)
        for i, c in enumerate(centre):
            grille[self.H // 2][2 + i] = f"{GRIS}{c}{RAZ}"
        return ["    " + "".join(r) for r in grille]

    def _boucle(self):
        t = 0
        premiere = True
        while not self.stop.is_set():
            img = self._image(t)
            with _verrou:
                if not premiere:
                    sys.stdout.write(f"\033[{self.H}A")
                sys.stdout.write("\n".join(l + "\033[K" for l in img) + "\n")
                sys.stdout.flush()
            premiere = False
            t += 1
            time.sleep(0.09)

    def __enter__(self):
        if self.rond:
            self.rond.penser = True
        if self.actif:
            sys.stdout.write("\033[?25l")
            self.fil = threading.Thread(target=self._boucle, daemon=True)
            self.fil.start()
        return self

    def __exit__(self, *exc):
        if self.rond:
            self.rond.penser = False
        if self.actif:
            self.stop.set()
            self.fil.join()
            with _verrou:
                sys.stdout.write(f"\033[{self.H}A\033[J\033[?25h")
                sys.stdout.flush()
        return False
