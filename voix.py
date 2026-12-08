"""Voix de JARVIS.

- Voix naturelle (recommandée) : Microsoft Edge TTS, gratuit, sans clé.
      pip install edge-tts   (déjà inclus dans JARVIS.exe)
  Le texte des réponses est envoyé aux serveurs de Microsoft pour être converti en audio.
- Voix premium (optionnelle) : ElevenLabs, clé gratuite limitée (/cle elevenlabs puis /voix elevenlabs).
- Voix de secours : voix Windows intégrée (SAPI), 100 % locale, mais robotique.
- L'écoute au micro est dans entree_vocale.py.
"""
import json
import os
import re
import subprocess
import threading
import urllib.error
import urllib.request

import config

VOIX_EDGE_DEFAUT = "fr-FR-HenriNeural"

_LECTURE_MP3 = (
    "Add-Type -AssemblyName presentationCore;"
    "$p=New-Object System.Windows.Media.MediaPlayer;"
    "$p.Open([Uri]$env:JARVIS_MP3);$p.Play();"
    "$t=0;while(-not $p.NaturalDuration.HasTimeSpan -and $t -lt 100){Start-Sleep -Milliseconds 100;$t++};"
    "if($p.NaturalDuration.HasTimeSpan){Start-Sleep -Milliseconds ($p.NaturalDuration.TimeSpan.TotalMilliseconds+300)};"
    "$p.Close()"
)

_SAPI = (
    "Add-Type -AssemblyName System.Speech;"
    "$s=New-Object System.Speech.Synthesis.SpeechSynthesizer;"
    "if($env:JARVIS_VOIX){try{$s.SelectVoice($env:JARVIS_VOIX)}catch{}};"
    "$s.Speak($env:JARVIS_TEXTE)"
)


_EDGE = None


def edge_installe():
    global _EDGE
    if _EDGE is None:
        try:
            import edge_tts  # noqa: F401
            _EDGE = True
        except ImportError:
            _EDGE = False
    return _EDGE


def _synthese_edge(texte, voix, chemin):
    """Génère un mp3 avec la voix neuronale Edge (appel direct, compatible .exe)."""
    import asyncio
    import edge_tts

    async def go():
        await asyncio.wait_for(edge_tts.Communicate(texte, voix).save(str(chemin)), 30)

    asyncio.run(go())


def _requete_elevenlabs(url, cle, corps=None):
    req = urllib.request.Request(
        url, data=json.dumps(corps).encode("utf-8") if corps is not None else None,
        headers={"xi-api-key": cle, "Content-Type": "application/json", "Accept": "*/*", "User-Agent": "JARVIS/0.1"},
        method="POST" if corps is not None else "GET",
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.read()
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"ElevenLabs HTTP {e.code} : {e.read().decode('utf-8', 'replace')[:200]}")
    except urllib.error.URLError as e:
        raise RuntimeError(f"ElevenLabs injoignable : {e.reason}")


def lister_voix_elevenlabs(cle):
    """[(nom, voice_id)] des voix utilisables avec ta clé."""
    d = json.loads(_requete_elevenlabs("https://api.elevenlabs.io/v1/voices", cle))
    return [(v["name"], v["voice_id"]) for v in d.get("voices", [])]


def _synthese_elevenlabs(texte, cle, voice_id, modele, chemin):
    audio = _requete_elevenlabs(
        f"https://api.elevenlabs.io/v1/text-to-speech/{voice_id}?output_format=mp3_44100_128",
        cle, {"text": texte, "model_id": modele},
    )
    with open(chemin, "wb") as f:
        f.write(audio)


def _propre(texte):
    return re.sub(r"\033\[[0-9;]*m|[*`#]", "", texte).strip()[:900]


class Voix:
    def __init__(self, cfg):
        self.cfg = cfg
        self.proc = None
        self.generation = 0
        self.dernier_probleme = None
        self.etat = "idle"  # idle | preparation (génération audio) | parle

    @property
    def disponible(self):
        return os.name == "nt"

    def moteur(self):
        if self.cfg["voix"].get("moteur") == "elevenlabs":
            return "elevenlabs"
        return "edge" if edge_installe() else "windows"

    # ------------------------------------------------------------------
    def parler(self, texte):
        if not (self.cfg["voix"]["activee"] and self.disponible):
            return
        texte = _propre(texte)
        if not texte:
            return
        self.arreter()
        gen = self.generation
        self.etat = "preparation"
        threading.Thread(target=self._lire, args=(texte, gen), daemon=True).start()

    def arreter(self):
        self.generation += 1
        p = self.proc
        if p and p.poll() is None:
            p.terminate()
        self.proc = None
        self.etat = "idle"

    # ------------------------------------------------------------------
    def _lire(self, texte, gen):
        try:
            if self._lire_mp3(texte, gen):
                return
            if gen == self.generation:
                self._lire_sapi(texte)
        finally:
            if gen == self.generation:
                self.etat = "idle"

    def _generer(self, texte, mp3):
        """Génère le mp3 : ElevenLabs si choisi, sinon (ou en cas d'échec) Edge. True si réussi."""
        v = self.cfg["voix"]
        if v.get("moteur") == "elevenlabs":
            try:
                cle = config.lire_cle(self.cfg, "elevenlabs")
                if not cle:
                    raise RuntimeError("pas de clé ElevenLabs (/cle elevenlabs)")
                if not v.get("elevenlabs_voix"):
                    voix = lister_voix_elevenlabs(cle)
                    if not voix:
                        raise RuntimeError("aucune voix disponible sur ce compte")
                    v["elevenlabs_voix"] = voix[0][1]
                    config.sauver(self.cfg)
                _synthese_elevenlabs(texte, cle, v["elevenlabs_voix"], v.get("elevenlabs_modele") or "eleven_flash_v2_5", mp3)
                return mp3.exists()
            except Exception as e:  # quota épuisé, réseau, clé… on bascule sur Edge
                self.dernier_probleme = f"ElevenLabs : {e}"
        if edge_installe():
            try:
                _synthese_edge(texte, v.get("nom_edge") or VOIX_EDGE_DEFAUT, mp3)
                return mp3.exists()
            except Exception as e:
                self.dernier_probleme = f"Edge : {type(e).__name__}: {e}"
        return False

    def _lire_mp3(self, texte, gen):
        """Renvoie True si la lecture a été faite (ou volontairement annulée)."""
        dossier = config.HOME_DIR / "tmp"
        dossier.mkdir(parents=True, exist_ok=True)
        mp3 = dossier / f"voix_{os.getpid()}_{gen}.mp3"
        try:
            if not self._generer(texte, mp3):
                return False
            if gen != self.generation:
                return True
            env = dict(os.environ, JARVIS_MP3=str(mp3))
            self.etat = "parle"
            self.proc = subprocess.Popen(
                ["powershell", "-NoProfile", "-Command", _LECTURE_MP3], env=env,
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            self.proc.wait()
            return True
        except Exception as e:
            self.dernier_probleme = f"{type(e).__name__}: {e}"
            return False
        finally:
            try:
                mp3.unlink()
            except OSError:
                pass

    def _lire_sapi(self, texte):
        env = dict(os.environ, JARVIS_TEXTE=texte, JARVIS_VOIX=self.cfg["voix"].get("nom", ""))
        self.etat = "parle"
        try:
            self.proc = subprocess.Popen(
                ["powershell", "-NoProfile", "-Command", _SAPI], env=env,
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            self.proc.wait()
        except OSError:
            self.proc = None

    # ------------------------------------------------------------------
    def voix_edge(self):
        """Voix françaises Edge disponibles."""
        try:
            import asyncio
            import edge_tts
            voix = asyncio.run(edge_tts.list_voices())
        except Exception:
            return []
        return sorted(v["ShortName"] for v in voix if v.get("Locale", "").startswith("fr-"))

    def voix_installees(self):
        """Voix Windows (secours)."""
        if not self.disponible:
            return []
        script = (
            "Add-Type -AssemblyName System.Speech;"
            "(New-Object System.Speech.Synthesis.SpeechSynthesizer).GetInstalledVoices()|"
            "ForEach-Object{$_.VoiceInfo.Name}"
        )
        try:
            r = subprocess.run(["powershell", "-NoProfile", "-Command", script],
                               capture_output=True, text=True, timeout=20)
            return [l.strip() for l in r.stdout.splitlines() if l.strip()]
        except (OSError, subprocess.SubprocessError):
            return []
