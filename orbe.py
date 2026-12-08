"""Géométrie de l'orbe de JARVIS : anneau 3D de rubans de particules, noyau et poussière.

Module sans tkinter : il calcule des points 2D (x, y en unités d'orbe, teinte, taille) et des
filaments. interface_graphique.py ne fait que les dessiner. Aucune bibliothèque externe.

Idée d'animation : l'anneau est fait de rubans qui ondulent en profondeur, et se replient
comme dans l'image de référence. L'état de JARVIS (veille, écoute, réflexion, parole)
règle l'amplitude, la vitesse et l'éclat ; chaque changement d'état lance une onde de choc.
"""
import math
import random

TAU = math.tau

RUBANS = 6
PAR_RUBAN = 190
RUBANS_INT = 3          # petit anneau intérieur, qui tourne à contre-sens
PAR_RUBAN_INT = 105
NB_ETINCELLES = 18      # comètes qui orbitent autour de l'anneau
NB_POUSSIERE = 96
NB_NOYAU = 84
NB_COURONNE = 56
NB_FILAMENTS = 6
PTS_FILAMENT = 150

# Réglages cibles par état : amplitude des vagues, vitesse de rotation, éclat, élan de fond.
ETATS = {
    "ready":        {"amp": 0.34, "vitesse": 0.16, "eclat": 0.60, "tourbillon": 0.0},
    "listening":    {"amp": 0.55, "vitesse": 0.34, "eclat": 0.88, "tourbillon": 0.0},
    "transcribing": {"amp": 0.50, "vitesse": 1.05, "eclat": 0.80, "tourbillon": 0.8},
    "thinking":     {"amp": 0.62, "vitesse": 0.78, "eclat": 0.84, "tourbillon": 1.0},
    "speaking":     {"amp": 0.70, "vitesse": 0.46, "eclat": 1.00, "tourbillon": 0.0},
}

# Palette : du turquoise très sombre au cyan presque blanc (comme la référence).
NIVEAUX = 10
_PALETTE_BASE = ((2, 18, 20), (6, 52, 54), (10, 96, 96), (22, 150, 146),
                 (46, 202, 192), (150, 248, 238))


def _melange(t):
    """Couleur (r, g, b) pour t entre 0 et 1 sur la palette."""
    t = max(0.0, min(1.0, t)) * (len(_PALETTE_BASE) - 1)
    i = min(int(t), len(_PALETTE_BASE) - 2)
    f = t - i
    a, b = _PALETTE_BASE[i], _PALETTE_BASE[i + 1]
    return tuple(int(a[c] + (b[c] - a[c]) * f) for c in range(3))


def _hex(rgb):
    return "#%02x%02x%02x" % rgb


COULEURS = [_hex(_melange(n / (NIVEAUX - 1))) for n in range(NIVEAUX)]


def _lisse(actuel, cible, dt, vitesse):
    return actuel + (cible - actuel) * (1 - math.exp(-dt * vitesse))


class Orbe:
    def __init__(self, graine=941):
        g = random.Random(graine)
        self.t = 0.0
        self.phase = 0.0
        self.etat = "ready"
        self.amp = ETATS["ready"]["amp"]
        self.vitesse = ETATS["ready"]["vitesse"]
        self.eclat = ETATS["ready"]["eclat"]
        self.tourbillon = 0.0
        self.voix = 0.0          # enveloppe de la voix (0..1), lissée
        self.impulsion = 0.0     # onde de choc après un changement d'état
        self.rotation_noyau = 0.0
        self.ondes = []          # âges (0..1) des ondes qui s'étendent depuis le noyau
        self.attente_onde = 0.0

        particules = []
        for k in range(RUBANS):
            for j in range(PAR_RUBAN):
                theta = TAU * (j + g.random() * 0.9) / PAR_RUBAN
                # plus de points sur les bords du ruban : donne un contour net et un centre aéré
                v = math.copysign(g.random() ** 0.6, g.random() - 0.5)
                taille = 2 if g.random() < 0.13 else 1
                particules.append((0, k, theta, v, taille, g.random()))
        for ki in range(RUBANS_INT):
            for j in range(PAR_RUBAN_INT):
                theta = TAU * (j + g.random() * 0.9) / PAR_RUBAN_INT
                v = math.copysign(g.random() ** 0.6, g.random() - 0.5)
                particules.append((0, RUBANS + ki, theta, v, 1, g.random()))
        for _ in range(NB_ETINCELLES):
            particules.append((4, g.uniform(1.12, 1.34), g.random() * TAU, g.uniform(0.35, 0.9) * g.choice((-1, 1)),
                               2, g.random()))
        for _ in range(NB_POUSSIERE):
            particules.append((1, g.uniform(0.62, 1.55), g.random() * TAU, g.uniform(-0.5, 0.5),
                               1, g.uniform(0.4, 1.0)))
        for i in range(NB_NOYAU):  # sphère de Fibonacci
            y = 1 - 2 * (i + 0.5) / NB_NOYAU
            r = math.sqrt(max(0.0, 1 - y * y))
            a = i * 2.399963
            particules.append((2, math.cos(a) * r, y, math.sin(a) * r, 1, g.random()))
        for i in range(NB_COURONNE):
            particules.append((3, TAU * i / NB_COURONNE, 0, 0, 1, g.random()))
        g.shuffle(particules)  # perdre les derniers points = perte uniforme (qualité adaptative)
        self.particules = particules

    @property
    def nombre(self):
        return len(self.particules)

    # ------------------------------------------------------------------
    def mettre_a_jour(self, dt, etat, niveau=0.0, mouvements_reduits=False):
        dt = max(0.0, min(dt, 0.1))
        if etat != self.etat:
            self.etat = etat
            self.impulsion = 1.0
        cible = ETATS.get(etat, ETATS["ready"])
        self.t += dt
        self.impulsion *= math.exp(-dt * 2.6)

        if etat == "speaking":
            # La synthèse vocale ne donne pas son volume : on module une enveloppe de syllabes.
            t = self.t
            env = (0.5 + 0.5 * math.sin(t * 8.3 + math.sin(t * 2.1) * 2.0)) \
                * (0.55 + 0.45 * math.sin(t * 3.1 + 1.0)) \
                * (0.7 + 0.3 * math.sin(t * 13.7))
            voix_cible = max(0.0, min(1.0, env * 1.25))
        elif etat == "listening":
            voix_cible = max(0.0, min(1.0, niveau * 2.2))
        else:
            voix_cible = 0.0
        avant = self.voix
        self.voix = _lisse(self.voix, voix_cible, dt, 14 if voix_cible > self.voix else 6)

        # Ondes : une à chaque changement d'état, et une à chaque « pic » de voix.
        self.attente_onde -= dt
        if self.impulsion > 0.97 or (self.voix > 0.6 > avant and self.attente_onde <= 0):
            if len(self.ondes) < 4:
                self.ondes.append(0.0)
            self.attente_onde = 0.5
        self.ondes = [a + dt * 0.75 for a in self.ondes if a + dt * 0.75 < 1.0]

        facteur = 0.35 if mouvements_reduits else 1.0
        self.amp = _lisse(self.amp, cible["amp"] * facteur, dt, 3.0)
        self.vitesse = _lisse(self.vitesse, cible["vitesse"] * facteur, dt, 2.4)
        self.eclat = _lisse(self.eclat, cible["eclat"], dt, 3.0)
        self.tourbillon = _lisse(self.tourbillon, cible["tourbillon"] * facteur, dt, 2.0)
        self.phase += dt * self.vitesse
        self.rotation_noyau += dt * (0.6 + self.vitesse * 1.5)

    # ------------------------------------------------------------------
    def _ruban(self, k, theta, v, p, amp, echelle, cos_ax, sin_ax, cos_ay, sin_ay):
        """Point 3D d'un ruban puis projection. Renvoie (x, y, profondeur)."""
        phi = k * 0.24
        interne = k >= RUBANS
        sens = -1.0 if interne else 1.0
        t = sens * (theta + self.phase * (0.30 + 0.05 * k)) + self.tourbillon * 0.35 * math.sin(self.phase * 1.3 + k)
        onde = (math.sin(3 * t + 1.3 * p + phi) * 0.022
                + math.sin(5 * t - 0.9 * p + 2 * phi) * 0.014
                + math.sin(8 * t + 0.6 * p - phi) * 0.008) * amp * 2.0
        creux = (math.sin(2 * t + p + phi) * 0.20
                 + math.sin(4 * t - 1.1 * p + phi) * 0.08) * amp * 1.5
        largeur = 0.085 * (1.0 + 0.85 * math.sin(2 * t + phi * 1.7 - p * 0.7))
        if interne:
            base, largeur, onde, decalage_z = 0.62 + (k - RUBANS) * 0.032, largeur * 0.55, onde * 0.8, 0.10
        else:
            base, decalage_z = 1.0 + (k - (RUBANS - 1) / 2) * 0.03, 0.0
        r = (base + onde + v * largeur) * echelle
        x = r * math.cos(t)
        y = r * math.sin(t)
        z = creux + decalage_z + v * 0.07 * math.cos(3 * t + p)
        return self._projeter(x, y, z, cos_ax, sin_ax, cos_ay, sin_ay)

    @staticmethod
    def _projeter(x, y, z, cos_ax, sin_ax, cos_ay, sin_ay):
        y1 = y * cos_ax - z * sin_ax
        z1 = y * sin_ax + z * cos_ax
        x2 = x * cos_ay + z1 * sin_ay
        z2 = -x * sin_ay + z1 * cos_ay
        s = 1.0 / (1.0 - z2 * 0.38)
        return x2 * s, y1 * s, z2

    def _inclinaison(self):
        p = self.phase
        ax = 0.17 * math.sin(p * 0.43) + 0.06 * math.sin(p * 0.97 + 1.0)
        ay = 0.22 * math.sin(p * 0.31 + 0.7) + 0.05 * math.sin(p * 1.13)
        return math.cos(ax), math.sin(ax), math.cos(ay), math.sin(ay)

    def _echelle(self):
        respiration = math.sin(self.t * 1.25) * (0.012 if self.etat == "ready" else 0.02)
        return 1.0 + respiration + self.voix * 0.085 + self.impulsion * 0.05

    # ------------------------------------------------------------------
    def points(self, n=None):
        """Liste de (x, y, niveau_de_couleur, taille, x2, y2) pour les n premières particules.

        (x, y)-(x2, y2) est un petit trait le long du ruban ; pour les autres points, x2 = x et y2 = y."""
        n = self.nombre if n is None else min(n, self.nombre)
        amp = self.amp * (1.0 + self.voix * 0.55 + self.impulsion * 0.5)
        echelle = self._echelle()
        cax, sax, cay, say = self._inclinaison()
        p = self.phase
        eclat = self.eclat
        sortie = []
        top = NIVEAUX - 1
        for pt in self.particules[:n]:
            genre = pt[0]
            if genre == 0:
                _, k, theta, v, taille, hasard = pt
                x, y, z = self._ruban(k, theta, v, p, amp, echelle, cax, sax, cay, say)
                x2, y2, _ = self._ruban(k, theta + 0.010, v, p, amp, echelle, cax, sax, cay, say)
                profondeur = max(0.0, min(1.0, 0.55 + z * 1.5))
                bord = abs(v)
                ton = (0.46 + 0.50 * profondeur + 0.30 * bord * bord) * eclat
                ton *= 0.72 + 0.28 * math.sin(self.t * (1.5 + hasard * 2) + hasard * 40) ** 2
                s = taille + (1 if profondeur > 0.82 and hasard > 0.5 else 0)
            elif genre == 1:
                _, rayon, angle, ecart, taille, hasard = pt
                a = angle + self.phase * (0.05 + 0.04 * hasard) * (1 if hasard > 0.5 else -1)
                r = (rayon + math.sin(self.t * 0.6 + angle * 3) * 0.03 + ecart * 0.1) * echelle
                z = math.sin(angle * 2 + self.phase) * 0.25
                x, y, z = self._projeter(r * math.cos(a), r * math.sin(a), z, cax, sax, cay, say)
                ton = (0.18 + 0.30 * hasard) * eclat * (0.6 + 0.4 * math.sin(self.t * 2 + angle * 9) ** 2)
                s = taille
            elif genre == 2:
                _, bx, by, bz, taille, hasard = pt
                c, s_ = math.cos(self.rotation_noyau), math.sin(self.rotation_noyau)
                x3, z3 = bx * c + bz * s_, -bx * s_ + bz * c
                rayon = 0.17 * (1.0 + self.voix * 0.18 + self.impulsion * 0.1)
                x, y, z = self._projeter(x3 * rayon, by * rayon, z3 * rayon, cax * 0.5 + 0.5, sax * 0.5, cay, say * 0.5)
                ton = (0.25 + 0.55 * (z3 * 0.5 + 0.5)) * (0.75 + 0.25 * eclat)
                s = 1 if z3 < 0.5 else 2
            elif genre == 4:
                _, rayon, angle, vit, taille, hasard = pt
                a = angle + self.phase * vit * 1.3
                r = rayon * echelle * (1.0 + 0.05 * math.sin(self.t * 0.9 + angle * 4))
                zc = 0.14 * math.sin(angle * 3 + p)
                sens = 1 if vit > 0 else -1
                x, y, z = self._projeter(r * math.cos(a), r * math.sin(a), zc, cax, sax, cay, say)
                x2, y2, _ = self._projeter(r * math.cos(a - 0.07 * sens), r * math.sin(a - 0.07 * sens), zc, cax, sax, cay, say)
                ton = (0.85 + 0.15 * self.voix) * (0.6 + 0.4 * math.sin(self.t * 1.7 + hasard * 20) ** 2)
                s = 2
            else:
                _, angle, _, _, taille, hasard = pt
                a = angle - self.rotation_noyau * 0.35
                r = 0.31 * (1.0 + self.voix * 0.06)
                x, y, z = self._projeter(r * math.cos(a), r * math.sin(a), 0.0, cax, sax, cay, say)
                ton = 0.22 + 0.18 * hasard
                s = 1
            if genre not in (0, 4):
                x2, y2 = x, y
            niveau = int(max(0.0, min(1.0, ton)) * top + 0.5)
            sortie.append((x, y, niveau, s, x2, y2))
        return sortie

    def filaments(self):
        """Lignes continues (liste de listes de (x, y)) : les arêtes lumineuses des rubans."""
        amp = self.amp * (1.0 + self.voix * 0.55 + self.impulsion * 0.5)
        echelle = self._echelle()
        cax, sax, cay, say = self._inclinaison()
        reglages = ((0, -1.0), (2, 0.9), (3, -0.9), (5, 1.0), (RUBANS, -1.0), (RUBANS + 2, 1.0))[:NB_FILAMENTS]
        lignes = []
        for k, v in reglages:
            ligne = []
            for i in range(PTS_FILAMENT + 1):
                x, y, _ = self._ruban(k, TAU * i / PTS_FILAMENT, v, self.phase, amp, echelle, cax, sax, cay, say)
                ligne.append((x, y))
            lignes.append(ligne)
        return lignes

    def halo(self):
        """Cercles de lueur derrière l'anneau : liste de (rayon relatif, couleur), du plus grand au plus petit."""
        echelle = self._echelle()
        force = 0.55 + 0.45 * self.eclat + self.voix * 0.35
        cercles = []
        for i in range(9):
            f = i / 8
            v = int((1 + 11 * f * f) * force)
            cercles.append(((1.62 - 0.52 * f) * echelle, _hex((0, min(40, 2 + v), min(40, 2 + v)))))
        return cercles

    def ondes_visibles(self):
        """Ondes en expansion : liste de (rayon relatif, niveau de couleur) ; niveau 0 = invisible."""
        return [(0.2 + a * 1.35, int((1.0 - a) ** 1.6 * 7)) for a in self.ondes]

    def lueur_noyau(self):
        """Cercles pleins concentriques (du plus grand au plus petit) qui font briller le centre."""
        pouls = 0.5 + 0.5 * math.sin(self.t * 2.0)
        force = 0.45 + 0.35 * self.eclat + self.voix * 0.6 + self.impulsion * 0.4 + pouls * 0.08
        cercles = []
        for i in range(8):
            f = i / 7
            r = (0.34 - 0.27 * f) * (1.0 + self.voix * 0.25)
            ton = max(0.0, min(1.0, (0.05 + 0.5 * f ** 1.6) * force))
            cercles.append((r, _hex(_melange(ton * 0.75))))
        return cercles
