"""Configuration de JARVIS : fichier JSON, clés API protégées, code PIN.

Les clés API sont lues en priorité dans les variables d'environnement
(ANTHROPIC_API_KEY, OPENAI_API_KEY). Sous Windows, une clé saisie avec
/cle est chiffrée avec DPAPI (liée à ton compte Windows) avant d'être
enregistrée. Ailleurs, aucune clé n'est jamais écrite sur le disque.
"""
import base64
import copy
import hashlib
import hmac
import json
import os
import secrets
from pathlib import Path

if os.environ.get("JARVIS_HOME"):
    HOME_DIR = Path(os.environ["JARVIS_HOME"])
elif os.name == "nt":
    HOME_DIR = Path(os.environ.get("APPDATA", str(Path.home()))) / "JARVIS"
else:
    HOME_DIR = Path.home() / ".jarvis"

SCRIPTS_DIR = HOME_DIR / "scripts"
CONFIG_PATH = HOME_DIR / "config.json"
DB_PATH = HOME_DIR / "jarvis.db"

ENV_CLES = {"groq": "GROQ_API_KEY", "anthropic": "ANTHROPIC_API_KEY", "openai": "OPENAI_API_KEY",
            "gemini": "GEMINI_API_KEY", "elevenlabs": "ELEVENLABS_API_KEY"}

DEFAUTS = {
    "fournisseur": "groq",  # groq (gratuit) | gemini (gratuit) | anthropic | openai | ollama (IA locale)
    "secours": ["gemini"],   # IA de remplacement si la principale est limitée ou en panne (clé nécessaire)
    "modeles": {
        "groq": "openai/gpt-oss-120b",
        "anthropic": "claude-sonnet-5-5",
        "openai": "gpt-4o",
        "gemini": "gemini-flash-latest",
        "ollama": "llama3.1",
    },
    "ollama_url": "http://localhost:11434",
    "micro": {"auto": False, "mot_reveil": True, "suivi_s": 12},
    "interface": "rond",  # rond (un cercle animé) | classique (texte)
    "mouvements_reduits": False,
    "personnalite": "iron",  # iron | sobre
    "nom_utilisateur": "",
    "tutoiement": True,
    "voix": {"activee": False, "moteur": "edge", "nom": "", "nom_edge": "fr-FR-HenriNeural",
             "elevenlabs_voix": "", "elevenlabs_modele": "eleven_flash_v2_5"},
    "permissions": {},  # surcharge par outil : auto | ask | deny
    "apps": {
        "bloc-notes": "notepad.exe",
        "calculatrice": "calc.exe",
        "explorateur": "explorer.exe",
        "paint": "mspaint.exe",
        "chrome": "chrome.exe",
        "edge": "msedge.exe",
        "firefox": "firefox.exe",
        "spotify": "spotify.exe",
        "discord": "discord.exe",
        "parametres": "ms-settings:",
    },
    "dossiers_autorises": [str(Path.home())],
    "pin_sel": None,
    "pin_hash": None,
    "cles": {},  # clés chiffrées DPAPI (Windows uniquement)
}


def _fusion(base, ajout):
    for k, v in ajout.items():
        if isinstance(v, dict) and isinstance(base.get(k), dict):
            _fusion(base[k], v)
        else:
            base[k] = v


def charger():
    HOME_DIR.mkdir(parents=True, exist_ok=True)
    SCRIPTS_DIR.mkdir(exist_ok=True)
    cfg = copy.deepcopy(DEFAUTS)
    if CONFIG_PATH.exists():
        try:
            _fusion(cfg, json.loads(CONFIG_PATH.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            pass
    # Migration : modèles Groq arrêtés le 16/08/2026 → remplaçant officiel
    if cfg["modeles"].get("groq") in ("llama-3.3-70b-versatile", "llama-3.1-8b-instant"):
        cfg["modeles"]["groq"] = DEFAUTS["modeles"]["groq"]
        sauver(cfg)
    return cfg


def sauver(cfg):
    HOME_DIR.mkdir(parents=True, exist_ok=True)
    CONFIG_PATH.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")


# --------------------------------------------------------------------------
# Clés API
# --------------------------------------------------------------------------
def _dpapi(data: bytes, proteger: bool) -> bytes:
    import ctypes
    from ctypes import wintypes

    class BLOB(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

    tampon = ctypes.create_string_buffer(data, len(data))
    entree = BLOB(len(data), ctypes.cast(tampon, ctypes.POINTER(ctypes.c_char)))
    sortie = BLOB()
    crypt32 = ctypes.windll.crypt32
    fonction = crypt32.CryptProtectData if proteger else crypt32.CryptUnprotectData
    args = (ctypes.byref(entree), None, None, None, None, 0, ctypes.byref(sortie))
    if proteger:
        ok = fonction(*args)
    else:
        ok = fonction(ctypes.byref(entree), None, None, None, None, 0, ctypes.byref(sortie))
    if not ok:
        raise OSError("DPAPI a échoué")
    try:
        return ctypes.string_at(sortie.pbData, sortie.cbData)
    finally:
        libre = ctypes.windll.kernel32.LocalFree
        libre.argtypes = [ctypes.c_void_p]
        libre(ctypes.cast(sortie.pbData, ctypes.c_void_p))


def stocker_cle(cfg, fournisseur, cle):
    """Enregistre une clé chiffrée (Windows). Renvoie False si impossible."""
    if os.name != "nt":
        return False
    try:
        chiffre = _dpapi(cle.encode("utf-8"), True)
    except Exception:
        return False
    cfg["cles"][fournisseur] = base64.b64encode(chiffre).decode("ascii")
    sauver(cfg)
    return True


def lire_cle(cfg, fournisseur):
    env = ENV_CLES.get(fournisseur)
    if env and os.environ.get(env):
        return os.environ[env]
    brut = cfg["cles"].get(fournisseur)
    if brut and os.name == "nt":
        try:
            return _dpapi(base64.b64decode(brut), False).decode("utf-8")
        except Exception:
            return None
    return None


# --------------------------------------------------------------------------
# Code PIN
# --------------------------------------------------------------------------
def _hash_pin(pin, sel):
    return hashlib.pbkdf2_hmac("sha256", pin.encode("utf-8"), bytes.fromhex(sel), 200_000).hex()


def a_un_pin(cfg):
    return bool(cfg.get("pin_hash"))


def definir_pin(cfg, pin):
    if not pin:
        cfg["pin_hash"] = None
        cfg["pin_sel"] = None
    else:
        sel = secrets.token_hex(16)
        cfg["pin_sel"] = sel
        cfg["pin_hash"] = _hash_pin(pin, sel)
    sauver(cfg)


def verifier_pin(cfg, pin):
    if not a_un_pin(cfg):
        return True
    return hmac.compare_digest(_hash_pin(pin, cfg["pin_sel"]), cfg["pin_hash"])
