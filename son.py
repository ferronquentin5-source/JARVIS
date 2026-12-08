"""Écoute du volume de la musique jouée par le PC, pour que la bulle bouge au rythme (beat).

Windows seulement. On lit le « vu-mètre » de la carte son par défaut (ce qui sort des enceintes) : aucun
micro, aucun enregistrement, aucune donnée envoyée. Un petit processus PowerShell invisible renvoie une
valeur de 0 à 1 environ 40 fois par seconde ; la détection du rythme est faite dans la page (index.html).
Si ça ne démarre pas, la bulle fonctionne comme avant, sans réaction à la musique.
"""
import base64
import collections
import os
import subprocess
import threading

SCRIPT = r'''
$code = @"
using System;
using System.Runtime.InteropServices;
[Guid("A95664D2-9614-4F35-A746-DE8DB63617E6"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
public interface IMMDeviceEnumerator { int EnumAudioEndpoints(int a, int b, out object c); int GetDefaultAudioEndpoint(int dataFlow, int role, out IMMDevice ppDevice); }
[Guid("D666063F-1587-4E43-81F1-B948E807363F"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
public interface IMMDevice { int Activate(ref Guid iid, int dwClsCtx, IntPtr pActivationParams, [MarshalAs(UnmanagedType.IUnknown)] out object ppInterface); }
[Guid("C02216F6-8C67-4B5B-9D00-D008E73E0064"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
public interface IAudioMeterInformation { int GetPeakValue(out float pfPeak); }
[ComImport, Guid("BCDE0395-E52F-49B7-8F9F-13BF9E9E8C7B")] public class MMDeviceEnumeratorComObject { }
public static class VuMetre {
  public static IAudioMeterInformation Ouvrir() {
    var e = (IMMDeviceEnumerator)(new MMDeviceEnumeratorComObject());
    IMMDevice d; e.GetDefaultAudioEndpoint(0, 1, out d);
    Guid iid = typeof(IAudioMeterInformation).GUID; object o; d.Activate(ref iid, 23, IntPtr.Zero, out o);
    return (IAudioMeterInformation)o;
  }
  public static float Pic(IAudioMeterInformation m) { float p; m.GetPeakValue(out p); return p; }
}
"@
Add-Type -TypeDefinition $code
$m = $null
$inv = [Globalization.CultureInfo]::InvariantCulture
while ($true) {
  $texte = "0"
  try {
    if ($m -eq $null) { $m = [VuMetre]::Ouvrir() }
    $texte = ([VuMetre]::Pic($m)).ToString("0.000", $inv)
  } catch { $m = $null }
  try { [Console]::Out.WriteLine($texte); [Console]::Out.Flush() } catch { exit }
  Start-Sleep -Milliseconds 25
}
'''


def analyser(ligne):
    """« 0.347 » → 0.347 ; toute autre ligne → None."""
    try:
        v = float(ligne.strip())
    except ValueError:
        return None
    return v if 0.0 <= v <= 1.5 else None


class SuiviSon:
    def __init__(self):
        self.valeurs = collections.deque(maxlen=120)
        self.proc = None
        self.actif = False

    def demarrer(self):
        if os.name != "nt" or self.proc:
            return False
        encode = base64.b64encode(SCRIPT.encode("utf-16-le")).decode("ascii")
        try:
            self.proc = subprocess.Popen(
                ["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-EncodedCommand", encode],
                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL, text=True,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except OSError:
            self.proc = None
            return False
        self.actif = True
        threading.Thread(target=self._lire, name="JARVIS-son", daemon=True).start()
        return True

    def _lire(self):
        try:
            for ligne in self.proc.stdout:
                v = analyser(ligne)
                if v is not None:
                    self.valeurs.append(v)
        except (OSError, ValueError):
            pass
        self.actif = False

    def lire(self):
        """Valeurs reçues depuis le dernier appel (liste de nombres entre 0 et 1)."""
        sortie = []
        while self.valeurs:
            try:
                sortie.append(self.valeurs.popleft())
            except IndexError:
                break
        return sortie

    def arreter(self):
        p, self.proc = self.proc, None
        if p and p.poll() is None:
            p.terminate()
