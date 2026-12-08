"""Entrée vocale de JARVIS : micro (sounddevice) → détection de parole → Groq Whisper → texte.

ATTENTION : l'audio des phrases détectées est envoyé à Groq pour être transcrit. Rien n'est envoyé tant que
personne ne parle (seuil de volume), mais tout ce qui est dit près du micro peut l'être pendant l'écoute.
"""
import io
import json
import math
import re
import time
from array import array
import urllib.error
import urllib.request
import uuid
import wave
from collections import deque

import config

RATE = 16000
BLOC = 1600  # 0,1 s d'audio par lecture
MODELE = "whisper-large-v3"            # le plus précis ; le « turbo » (plus rapide) sert de secours
MODELE_SECOURS = "whisper-large-v3-turbo"
URL = "https://api.groq.com/openai/v1/audio/transcriptions"
INVENTE = ("sous-titr", "amara.org", "abonnez-vous", "merci d'avoir regardé", "merci d’avoir regardé")
MOT_REVEIL = re.compile(r"\bjarv[iyèé]s?e?\b", re.I)


def disponible():
    try:
        import sounddevice  # noqa: F401
        return True
    except Exception:  # module absent ou PortAudio introuvable
        return False


def _rms(data):
    m = memoryview(data).cast("h")
    return math.sqrt(sum(x * x for x in m) / len(m)) if len(m) else 0.0


def ameliorer(pcm, taux):
    """Nettoie l'audio avant transcription : retire le bourdonnement grave, remonte le volume des voix
    faibles (jusqu'à x12), passe en 16 kHz. Whisper se trompe beaucoup moins sur un son propre et fort."""
    x = array("h")
    x.frombytes(pcm[: len(pcm) // 2 * 2])
    if not x:
        return pcm, taux
    n = len(x)
    # rééchantillonnage vers 16 kHz (moyenne des échantillons voisins = anti-repliement simple)
    if taux != RATE:
        if taux % RATE == 0:
            k = taux // RATE
            y = [sum(x[i:i + k]) / k for i in range(0, n - k + 1, k)]
        else:
            pas = taux / RATE
            y = []
            i = 0.0
            while i < n - 2:
                j = int(i)
                y.append(x[j] + (x[j + 1] - x[j]) * (i - j))
                i += pas
    else:
        y = list(x)
    # filtre passe-haut (~80 Hz) : enlève ventilateur, souffle et décalage continu
    a = 0.97
    prec_x = prec_y = 0.0
    for i, v in enumerate(y):
        prec_y = a * (prec_y + v - prec_x)
        prec_x = v
        y[i] = prec_y
    # gain : le pic visé est à 85 % de la pleine échelle, sans dépasser x12
    pic = max((abs(v) for v in y), default=0) or 1.0
    # un pic isolé (claquement) ne doit pas écraser la voix : on se base sur un percentile élevé
    tri = sorted(abs(v) for v in y[:: max(1, len(y) // 4000)])
    ref = max(tri[int(len(tri) * 0.98)], 1.0) if tri else pic
    gain = max(1.0, min(12.0, 0.6 * 32767 / ref))
    sortie = array("h", (max(-32768, min(32767, int(v * gain))) for v in y))
    return sortie.tobytes(), RATE


def _mots_cles():
    """Vocabulaire donné à Whisper pour qu'il reconnaisse tes mots : lumières, applis, nom de l'assistant."""
    mots = ["Jarvis", "ouvre", "allume", "éteins", "Spotify", "Discord", "Chrome", "YouTube", "lumières", "chambre"]
    try:
        import lumieres
        mots += [d["name"] for d in lumieres.appareils()][:8]
    except Exception:
        pass
    return "Assistant vocal français. Mots possibles : " + ", ".join(dict.fromkeys(mots)) + "."


def _wav(pcm, sample_rate=RATE):
    tampon = io.BytesIO()
    with wave.open(tampon, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sample_rate)
        w.writeframes(pcm)
    return tampon.getvalue()


class Micro:
    def __init__(self, cfg):
        self.cfg = cfg

    def enregistrer(self, arret, sur_pret=None, sur_niveau=None, limite_s=60):
        """Enregistre uniquement pendant une dictée explicitement démarrée par l'utilisateur.

        Contrairement à ecouter(), cette méthode ne coupe pas les fins de phrases au premier
        silence et n'impose pas de mot de réveil. Elle renvoie l'audio et son taux réel.
        """
        import sounddevice as sd

        peripherique = sd.default.device[0] if sd.default.device else None
        details = sd.query_devices(peripherique, "input")
        taux_defaut = int(details["default_samplerate"])
        taux = RATE
        try:
            sd.check_input_settings(device=peripherique, samplerate=taux,
                                    channels=1, dtype="int16")
        except Exception:
            taux = taux_defaut
            sd.check_input_settings(device=peripherique, samplerate=taux,
                                    channels=1, dtype="int16")

        taille_bloc = max(1, int(taux * 0.08))
        blocs = []
        debut = time.monotonic()
        dernier_niveau = 0.0
        with sd.RawInputStream(device=peripherique, samplerate=taux, channels=1,
                               dtype="int16", blocksize=taille_bloc) as flux:
            if sur_pret:
                sur_pret()
            while not arret.is_set() and time.monotonic() - debut < limite_s:
                donnees, _debordement = flux.read(taille_bloc)
                bloc = bytes(donnees)
                blocs.append(bloc)
                if sur_niveau:
                    niveau = min(1.0, _rms(bloc) / 3500.0)
                    # Limite la file d'événements sans perdre la sensation de mouvement.
                    if abs(niveau - dernier_niveau) > 0.015 or niveau < 0.015:
                        sur_niveau(niveau)
                        dernier_niveau = niveau

        pcm = b"".join(blocs)
        if len(pcm) < int(taux * 2 * 0.25) or _rms(pcm) < 45:
            return b"", taux
        return pcm, taux

    def ecouter(self, timeout=None, touche=None, arret=None, sur_niveau=None):
        """Attend une phrase. Renvoie ("audio", pcm) | ("touche", caractère) | ("rien", None).

        arret (threading.Event) interrompt l'écoute ; sur_niveau(0..1) reçoit le volume du micro."""
        import sounddevice as sd

        fin = time.time() + timeout if timeout else None
        with sd.RawInputStream(samplerate=RATE, channels=1, dtype="int16", blocksize=BLOC) as flux:
            bruits = sorted(_rms(bytes(flux.read(BLOC)[0])) for _ in range(5))
            seuil = max(bruits[len(bruits) // 2] * 2.8, 300.0)  # médiane du bruit ambiant
            avant = deque(maxlen=6)
            parole, touches, actifs, silence = [], 0, 0, 0
            while True:
                if touche:
                    k = touche()
                    if k:
                        return ("touche", k)
                if fin and time.time() > fin:
                    return ("rien", None)
                if arret is not None and arret.is_set():
                    return ("rien", None)
                bloc = bytes(flux.read(BLOC)[0])
                niveau = _rms(bloc)
                if sur_niveau:
                    sur_niveau(min(1.0, niveau / 3500.0))
                if not parole:
                    avant.append(bloc)
                    touches = touches + 1 if niveau > seuil else 0
                    if touches >= 2:
                        parole, actifs = list(avant), touches
                    continue
                parole.append(bloc)
                if niveau > seuil * 0.7:
                    silence = 0
                    actifs += 1
                else:
                    silence += 1
                if silence >= 11 or len(parole) >= 200:  # 1,1 s de silence ou 20 s max
                    break
        if actifs < 3:  # simple bruit (claquement, souffle)
            return ("rien", None)
        return ("audio", b"".join(parole))

    def transcrire(self, pcm, sample_rate=RATE):
        cle = config.lire_cle(self.cfg, "groq")
        if not cle:
            raise RuntimeError("Pas de clé Groq : tape /cle groq")
        try:
            pcm, sample_rate = ameliorer(pcm, sample_rate)
        except Exception:  # en cas de souci de traitement on envoie l'audio d'origine
            pass
        try:
            texte = self._envoyer(cle, pcm, sample_rate, MODELE)
        except RuntimeError as e:
            if "HTTP 429" in str(e) or "HTTP 5" in str(e) or "HTTP 400" in str(e):
                texte = self._envoyer(cle, pcm, sample_rate, MODELE_SECOURS)  # autre quota, plus léger
            else:
                raise
        bas = texte.lower()
        if len(texte) < 2 or any(m in bas for m in INVENTE):  # Whisper invente parfois du texte sur du bruit
            return ""
        return texte

    def _envoyer(self, cle, pcm, sample_rate, modele):
        return requete_whisper(cle, _wav(pcm, sample_rate), "audio.wav", "audio/wav", modele)


def requete_whisper(cle, octets, nom_fichier, type_mime, modele):
    """Envoie un fichier audio (wav, webm, mp4, ogg…) à Groq Whisper et renvoie le texte compris."""
    limite = uuid.uuid4().hex
    corps = io.BytesIO()
    for nom, val in (("model", modele), ("language", "fr"), ("temperature", "0"),
                     ("response_format", "verbose_json"), ("prompt", _mots_cles())):
        corps.write(f'--{limite}\r\nContent-Disposition: form-data; name="{nom}"\r\n\r\n{val}\r\n'.encode("utf-8"))
    corps.write((f'--{limite}\r\nContent-Disposition: form-data; name="file"; filename="{nom_fichier}"\r\n'
                 f"Content-Type: {type_mime}\r\n\r\n").encode("utf-8"))
    corps.write(octets)
    corps.write(f"\r\n--{limite}--\r\n".encode("utf-8"))
    req = urllib.request.Request(URL, data=corps.getvalue(), method="POST", headers={
        "Authorization": f"Bearer {cle}", "User-Agent": "JARVIS/0.1",
        "Content-Type": f"multipart/form-data; boundary={limite}"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            data = json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"Transcription refusée (HTTP {e.code}) : {e.read().decode('utf-8', 'replace')[:150]}")
    except urllib.error.URLError as e:
        raise RuntimeError(f"Transcription impossible : {e.reason}")
    # on écarte les segments que Whisper juge être du bruit : c'est là qu'il invente du texte
    segments = data.get("segments") or []
    gardes = [g for g in segments if not (g.get("no_speech_prob", 0) > 0.8 and g.get("avg_logprob", 0) < -1.0)]
    if segments:
        return " ".join(g.get("text", "").strip() for g in gardes).strip()
    return data.get("text", "").strip()


def transcrire_fichier(cfg, octets, nom_fichier="audio.webm", type_mime="audio/webm"):
    """Transcription d'un enregistrement venu d'un navigateur (version hébergée). Renvoie '' si rien d'audible."""
    cle = config.lire_cle(cfg, "groq")
    if not cle:
        raise RuntimeError("Pas de clé Groq sur le serveur (variable GROQ_API_KEY).")
    try:
        texte = requete_whisper(cle, octets, nom_fichier, type_mime, MODELE)
    except RuntimeError as e:
        if "HTTP 429" in str(e) or "HTTP 5" in str(e):
            texte = requete_whisper(cle, octets, nom_fichier, type_mime, MODELE_SECOURS)
        else:
            raise
    bas = texte.lower()
    return "" if len(texte) < 2 or any(m in bas for m in INVENTE) else texte
