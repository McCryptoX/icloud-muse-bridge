#!/usr/bin/env python3
"""Update für icloud-muse-bridge: signierte Releases prüfen, testen, installieren und zurücksetzen.

Nur Standardbibliothek, Python ab 3.9. Liest einmal am Tag die signierte Release-Datei
release/v2/STAND.json aus dem Repository. Installiert wird nur, wenn

  * beide Signaturen zu den hier fest eingetragenen Release-Schlüsseln passen: ML-DSA-87 (FIPS 204,
    quantensicher, geprüft in mldsa87.py) und ECDSA P-521 (SSH-Signatur),
  * jede Datei genau die im Manifest signierte SHA-512-Prüfsumme hat,
  * alle Offline-Tests der neuen Version in einem leeren Prüfordner bestehen,
  * beim Mailprogramm kein Vorgang mitten in einer Aktion steht (update-bereit) und kein Lauf aktiv ist.

Vor dem Einsetzen werden die bisherigen Programmdateien gesichert. Schlagen die Tests nach dem
Einsetzen fehl, wird sofort zurückgesetzt. Die Ordner zustand/ von Mail und Kalender werden nie
angefasst, ebenso der Schlüssel unter ~/.config/icloud-muse-bridge/.

Befehle: einrichten, status, pruefen, installieren, ueberspringen, modus, zurueck.
"""
import argparse
import base64
import binascii
import contextlib
import datetime as dt
import errno
import fcntl
import hashlib
import importlib.util
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
from pathlib import Path

VERSION = "1.4.0"
AENDERUNGEN = """1.4.0
  Jedes Release braucht zwei gültige Signaturen: ML-DSA-87 (quantensicher) und ECDSA P-521, beide mit
  neuen, nur dafür erzeugten Schlüsseln. Der bisherige Schlüssel gilt nicht mehr. Manifest und Signaturen
  kommen in einer Datei (release/v2/STAND.json), die Prüfsummen sind SHA-512.
  Ein harter Abbruch beim Anlegen oder Löschen des Arbeitsordners blockiert die nächste Installation nicht.
  Unbekannte Inhalte dort werden nie gelöscht. Paketprüfungen laufen immer mit UTF-8.
  status nennt ein nicht fertig installiertes Release und nachträglich geänderte Dateien.
1.3.1
  Eine volle Platte wird als Grund genannt und sperrt das Release nicht mehr für die Automatik. Die Dateien
  für das Zurücksetzen liegen vor dem ersten Austausch bereit, auch bei voller Platte bleibt so eine
  vollständige Version. Der Prüftag wird vor einer automatischen Installation gespeichert.
1.3.0
  Nach dem Antigravity-Bericht zu Release 9: zurueck fragt update-bereit nur bei einem Mailprogramm, das
  zum installierten Manifest passt, sonst beim gesicherten alten Programm. Ein zweiter Versuch desselben
  Releases stellt bei einem Fehler die Sicherung vor dem ersten Versuch her. Release-Nummern unter 1
  werden abgelehnt, und update.json wird vor jedem Speichern geprüft.
1.2.0
  Nach dem Prüfbericht zu Release 6: Vor dem ersten Austausch eines Pakets steht der Rückweg in
  update.json, auch bei späteren Schreibfehlern. Ein zweiter Versuch desselben Releases behält die
  Sicherungen des ersten. zurueck bereitet alle Dateien in allen Zielordnern vor, bevor es eine ersetzt,
  und prüft die Sicherungsliste vollständig. update-bereit läuft nur aus einer frisch geprüften Kopie,
  ohne ICLOUD-Variablen. einrichten nimmt die Updatesperre, sichert die Zuordnung alter Rückwege und
  lehnt einen gemeinsamen Ordner für zwei Pakete ab. update.json wird vor jeder Änderung vollständig
  geprüft. Relativer --zustand funktioniert. Eine abgelehnte Rückstufung zählt als fehlgeschlagen.
1.1.0
  Nach dem Prüfbericht zu Release 4: Zustandsordner darf sich nicht mit einer Installation oder deren
  zustand/ überschneiden; nur selbst angelegte Arbeits- und Sicherungsordner werden entfernt. Beim
  Einsetzen und nach den Tests am Zielort wird jede Datei erneut gegen das Manifest geprüft. Kein Paket
  wird auf eine ältere Version gesetzt, auch nach einer Teilinstallation nicht. Zurücksetzen nur in den
  Ordner, aus dem gesichert wurde, nur mit unversehrter Sicherung und erst, wenn alle Ziele bereit sind.
  Lokale Schreibfehler enden wie ein Testfehler mit Rücksetzauftrag. Eine beschädigte update.json wird
  beim Einrichten nicht überschrieben. Automatik meldet sich mit AUTOMATISCH statt NEU.
1.0.0
  Erste Version: signierte Releases (SSH-Signatur, ECDSA P-521, ohne Zusatzpakete geprüft),
  Prüfsumme je Datei, Offline-Tests vor und nach dem Einsetzen, Sicherung und Rücksetzen,
  Modus fragen oder automatisch, Überspringen einzelner Releases."""

REPO = "McCryptoX/icloud-muse-bridge"
STAND_URL = f"https://raw.githubusercontent.com/{REPO}/main/release/v2/STAND.json"
DATEI_URL = "https://raw.githubusercontent.com/{repo}/{commit}/{ordner}/{name}"
# Zweckangabe beider Signaturen: Namensraum der SSH-Signatur und Kontext von ML-DSA-87.
NAMENSRAUM = b"icloud-muse-bridge-release-v2"

# Öffentliche Release-Schlüssel. Installiert wird nur, was mit BEIDEN passenden privaten Schlüsseln
# signiert ist. Neue Schlüssel kommen nur über ein Release, das die bisherigen signiert haben.
# Leer heißt: noch nicht eingetragen. Dann wird kein Release angenommen und keines gebaut.
# "ecdsa-sha2-nistp521 AAAA…", ohne Kommentar
RELEASE_SCHLUESSEL_P521 = (
    "ecdsa-sha2-nistp521 AAAAE2VjZHNhLXNoYTItbmlzdHA1MjEAAAAIbmlzdHA1MjEAAACFBADPkjGtYsMLOenUHUfABhVSRYsx"
    "QQbdrYWq5CkxbEwKRpiRSbaAN5QUx1yUp2eMhVLnditAw+jdrpQus42pLinM1gDFbdoPB92+DZb/PZEnbubvXZawvOubML5Pzw4Y"
    "HMQVwY1RTFWyIY/VPpQ35I/JqwDbOmcBkji+kZjzBvrBLwgecw=="
)
# 2592 Byte nach FIPS 204, Base64
RELEASE_SCHLUESSEL_MLDSA87 = (
    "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"
)
# Das letzte Release, das auch noch unter der alten Adresse mit dem alten Schlüssel liegt. Ein älterer
# Updater kommt nur darüber zu allen späteren.
UEBERGANG_RELEASE = 13

# Paket: Ordner im Repository, Hauptprogramm, Standard-Python, Prüfbefehle.
PAKETE = {
    "mail": ("mail", "icloud_mail.py", "python3.12"),
    "kalender": ("kalender", "icloud_kalender.py", "python3"),
    "update": ("update", "muse_update.py", "python3"),
}
REIHENFOLGE = ("mail", "kalender", "update")
GRENZE_STAND = 128 * 1024
GRENZE_SIGNATUR = 8 * 1024
GRENZE_DATEI = 4 * 1024 * 1024
TEST_ZEIT = 900
SICHERUNGEN_BEHALTEN = 3
NAME_MUSTER = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,63}")
VERSION_MUSTER = re.compile(r"[0-9A-Za-z][0-9A-Za-z.+-]{0,31}")
TMP_NAME = re.compile(r"\.tmp-update-(?:rueck-)?[a-z0-9_]{8}")
HEX64 = re.compile(r"[0-9a-f]{64}")
HEX128 = re.compile(r"[0-9a-f]{128}")
HEX40 = re.compile(r"[0-9a-f]{40}")


class UpdateFehler(Exception):
    """Abbruch mit verständlichem Grund. Es wurde nichts geändert, sofern die Meldung nichts anderes sagt."""


class SignaturFehler(UpdateFehler):
    pass


class MailAbsturz(UpdateFehler):
    """update-bereit ist abgestürzt, statt geordnet zu stoppen."""


class Spaeter(UpdateFehler):
    """Vorübergehend nicht möglich (Netz, aktiver Lauf, offener Mailvorgang, volle Platte). Kein Fehlschlag des Releases."""


def _mldsa87_laden():
    """Lädt mldsa87.py aus dem Ordner dieses Programms. None, wenn das nicht gelingt.

    Nach einem harten Abbruch kann die Datei fehlen. Das Programm muss dann noch starten, damit zurueck
    einen vollständigen Stand herstellen kann. Ein Release nimmt es ohne sie nicht an."""
    try:
        pfad = Path(__file__).resolve().with_name("mldsa87.py")
        spec = importlib.util.spec_from_file_location("mldsa87", str(pfad))
        modul = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(modul)
        return modul if callable(modul.gueltig) else None
    except Exception:
        return None


mldsa87 = _mldsa87_laden()


PLATTE_VOLL = "Kein freier Speicherplatz. Platz schaffen, dann erneut versuchen."


def _platte_voll(ex):
    return isinstance(ex, OSError) and ex.errno in (errno.ENOSPC, errno.EDQUOT)


# ---------- ECDSA P-521 und SSH-Signaturen (PROTOCOL.sshsig), nur Prüfung ----------

class _Kurve:
    def __init__(self, name, p, a, b, gx, gy, n, laenge):
        self.name, self.p, self.a, self.b, self.n, self.laenge = name, p, a, b, n, laenge
        self.G = (gx, gy)


P521 = _Kurve(
    b"nistp521",
    p=2 ** 521 - 1,
    a=2 ** 521 - 1 - 3,
    b=int("0051953eb9618e1c9a1f929a21a0b68540eea2da725b99b315f3b8b489918ef109e156193951ec7e937b1652c0bd3bb1bf07"
          "3573df883d2c34f1ef451fd46b503f00", 16),
    gx=int("00c6858e06b70404e9cd9e3ecb662395b4429c648139053fb521f828af606b4d3dbaa14b5e77efe75928fe1dc127a2ffa8de"
           "3348b3c1856a429bf97e7e31c2e5bd66", 16),
    gy=int("011839296a789a3bc0045c8a5fb42c7d1bd998f54449579b446817afbd17273e662c97ee72995ef42640c550b9013fad0761"
           "353c7086a272c24088be94769fd16650", 16),
    n=int("01fffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffa51868783bf2f966b7fcc0148f709a5d0"
          "3bb5c9b8899c47aebb6fb71e91386409", 16),
    laenge=66,
)


def _auf_kurve(k, punkt):
    x, y = punkt
    return 0 <= x < k.p and 0 <= y < k.p and (y * y - (x * x * x + k.a * x + k.b)) % k.p == 0


def _addiere(k, p1, p2):
    if p1 is None:
        return p2
    if p2 is None:
        return p1
    x1, y1 = p1
    x2, y2 = p2
    if x1 == x2:
        if (y1 + y2) % k.p == 0:
            return None
        steigung = (3 * x1 * x1 + k.a) * pow(2 * y1, -1, k.p) % k.p
    else:
        steigung = (y2 - y1) * pow(x2 - x1, -1, k.p) % k.p
    x3 = (steigung * steigung - x1 - x2) % k.p
    return x3, (steigung * (x1 - x3) - y1) % k.p


def _mal(k, faktor, punkt):
    ergebnis = None
    for bit in bin(faktor)[2:]:
        ergebnis = _addiere(k, ergebnis, ergebnis)
        if bit == "1":
            ergebnis = _addiere(k, ergebnis, punkt)
    return ergebnis


def _ecdsa_gueltig(k, q, e, r, s):
    if not (1 <= r < k.n and 1 <= s < k.n):
        return False
    w = pow(s, -1, k.n)
    x = _addiere(k, _mal(k, e * w % k.n, k.G), _mal(k, r * w % k.n, q))
    return x is not None and x[0] % k.n == r


class _Leser:
    def __init__(self, daten):
        self.daten, self.pos = daten, 0

    def roh(self, anzahl):
        if anzahl < 0 or self.pos + anzahl > len(self.daten):
            raise SignaturFehler("Signatur unvollständig.")
        teil = self.daten[self.pos:self.pos + anzahl]
        self.pos += anzahl
        return teil

    def u32(self):
        return int.from_bytes(self.roh(4), "big")

    def string(self):
        return self.roh(self.u32())

    def mpint(self):
        b = self.string()
        if not b or b[0] & 0x80 or (len(b) > 1 and b[0] == 0 and not b[1] & 0x80):
            raise SignaturFehler("Signaturwert nicht kanonisch.")
        return int.from_bytes(b, "big")

    def ende(self):
        if self.pos != len(self.daten):
            raise SignaturFehler("Zusätzliche Daten in der Signatur.")


def _s(b):
    return len(b).to_bytes(4, "big") + b


def schluessel_lesen(text):
    """Öffentlichen Schlüssel im OpenSSH-Format lesen. Rückgabe: (Blob, Punkt)."""
    teile = text.split()
    if len(teile) not in (2, 3) or teile[0] != "ecdsa-sha2-nistp521":
        raise SignaturFehler("Release-Schlüssel hat ein unerwartetes Format.")
    try:
        blob = base64.b64decode(teile[1], validate=True)
    except (binascii.Error, ValueError):
        raise SignaturFehler("Release-Schlüssel ist kein gültiges Base64.") from None
    leser = _Leser(blob)
    typ, kurve, punkt = leser.string(), leser.string(), leser.string()
    leser.ende()
    if typ != b"ecdsa-sha2-nistp521" or kurve != P521.name or len(punkt) != 1 + 2 * P521.laenge or punkt[0] != 4:
        raise SignaturFehler("Release-Schlüssel hat ein unerwartetes Format.")
    q = (int.from_bytes(punkt[1:1 + P521.laenge], "big"), int.from_bytes(punkt[1 + P521.laenge:], "big"))
    if not _auf_kurve(P521, q):
        raise SignaturFehler("Release-Schlüssel liegt nicht auf der Kurve.")
    return blob, q


def _armor_lesen(text):
    if len(text) > GRENZE_SIGNATUR:
        raise SignaturFehler("Signaturdatei zu groß.")
    try:
        zeilen = text.decode("ascii").strip().splitlines()
    except UnicodeDecodeError:
        raise SignaturFehler("Signaturdatei ist kein ASCII.") from None
    if (len(zeilen) < 3 or zeilen[0].strip() != "-----BEGIN SSH SIGNATURE-----"
            or zeilen[-1].strip() != "-----END SSH SIGNATURE-----"):
        raise SignaturFehler("Signaturdatei hat kein SSH-Signaturformat.")
    try:
        return base64.b64decode("".join(z.strip() for z in zeilen[1:-1]), validate=True)
    except (binascii.Error, ValueError):
        raise SignaturFehler("Signaturdatei ist kein gültiges Base64.") from None


def signatur_pruefen(nachricht, signatur, schluessel, zweck=NAMENSRAUM):
    """Prüft eine mit `ssh-keygen -Y sign -n icloud-muse-bridge-release-v2` erstellte Signatur.

    Erlaubt sind nur Version 1, genau der angegebene Schlüssel, der Namensraum der Releases,
    leeres Reserviertfeld, SHA-512 und eine ECDSA-P-521-Signatur. Alles andere wird abgelehnt.
    """
    blob_soll, q = schluessel_lesen(schluessel)
    leser = _Leser(_armor_lesen(signatur))
    if leser.roh(6) != b"SSHSIG" or leser.u32() != 1:
        raise SignaturFehler("Unbekanntes Signaturformat.")
    if leser.string() != blob_soll:
        raise SignaturFehler("Signatur stammt nicht vom Release-Schlüssel.")
    namensraum, reserviert, hashname, sig = leser.string(), leser.string(), leser.string(), leser.string()
    leser.ende()
    if namensraum != zweck:
        raise SignaturFehler("Signatur gilt für einen anderen Zweck.")
    if reserviert != b"" or hashname != b"sha512":
        raise SignaturFehler("Signatur verwendet unerwartete Parameter.")
    innen = _Leser(sig)
    if innen.string() != b"ecdsa-sha2-nistp521":
        raise SignaturFehler("Signaturverfahren passt nicht zum Schlüssel.")
    werte = _Leser(innen.string())
    innen.ende()
    r, s = werte.mpint(), werte.mpint()
    werte.ende()
    signiert = (b"SSHSIG" + _s(zweck) + _s(b"") + _s(b"sha512")
                + _s(hashlib.sha512(nachricht).digest()))
    e = int.from_bytes(hashlib.sha512(signiert).digest(), "big")
    if not _ecdsa_gueltig(P521, q, e, r, s):
        raise SignaturFehler("Signatur ungültig.")


# ---------- ML-DSA-87 und die Release-Datei mit beiden Signaturen ----------

def _base64_genau(text, laenge, was):
    """Base64 ohne Leerraum, mit genau einer zulässigen Schreibweise und genau dieser Länge."""
    try:
        daten = base64.b64decode(text.encode("ascii"), validate=True)
    except ValueError:  # auch binascii.Error und UnicodeEncodeError
        raise SignaturFehler(f"{was} ist kein gültiges Base64.") from None
    if len(daten) != laenge or base64.b64encode(daten).decode("ascii") != text:
        raise SignaturFehler(f"{was} hat ein unerwartetes Format.")
    return daten


def mldsa87_pruefen(nachricht, signatur, schluessel):
    """Prüft eine ML-DSA-87-Signatur (FIPS 204, ohne Vorab-Hash, Kontext NAMENSRAUM). Beides als Base64."""
    if mldsa87 is None:
        raise UpdateFehler("mldsa87.py fehlt oder ist beschädigt, Signaturen sind nicht prüfbar. Nichts installiert. "
                           "Nach einem abgebrochenen Update mit Ja des Nutzers zurueck ausführen.")
    pk = _base64_genau(schluessel, mldsa87.PK_LAENGE, "ML-DSA-87-Schlüssel")
    sig = _base64_genau(signatur, mldsa87.SIG_LAENGE, "ML-DSA-87-Signatur")
    if mldsa87.gueltig(pk, nachricht, sig, NAMENSRAUM) is not True:
        raise SignaturFehler("ML-DSA-87-Signatur ungültig.")


def _json_eindeutig(daten):
    """JSON lesen und doppelte Felder ablehnen. json.loads nähme sonst still den letzten Wert."""
    def objekt(paare):
        d = dict(paare)
        if len(d) != len(paare):
            raise ValueError("doppeltes Feld")
        return d
    return json.loads(daten.decode("utf-8"), object_pairs_hook=objekt)


def stand_pruefen(daten, p521=None, mldsa=None):
    """Prüft release/v2/STAND.json. Rückgabe: die signierten Bytes des Manifests.

    Die Datei enthält das Manifest als Text und beide Signaturen über genau diesen Text. Alles in einer
    Datei, damit ein Zwischenspeicher nie Manifest und Signatur verschiedener Releases mischt. Vor der
    Prüfung beider Signaturen wird nur diese Hülle gelesen, nie der Inhalt des Manifests."""
    p521 = RELEASE_SCHLUESSEL_P521 if p521 is None else p521
    mldsa = RELEASE_SCHLUESSEL_MLDSA87 if mldsa is None else mldsa
    if not p521 or not mldsa:
        raise UpdateFehler("In diesem Updater sind noch keine Release-Schlüssel eingetragen. Nichts installiert.")
    try:
        h = _json_eindeutig(daten)
    except (ValueError, RecursionError):
        raise SignaturFehler("Release-Datei ist kein gültiges JSON.") from None
    if (not isinstance(h, dict) or set(h) != {"manifest", "signatur_p521", "signatur_mldsa87"}
            or not all(isinstance(w, str) for w in h.values())):
        raise SignaturFehler("Release-Datei hat unerwartete Felder.")
    try:
        manifest, sig = h["manifest"].encode("utf-8"), h["signatur_p521"].encode("ascii")
    except UnicodeEncodeError:
        raise SignaturFehler("Release-Datei enthält unzulässige Zeichen.") from None
    # Beide müssen gelten. Jede Prüfung endet bei einer Abweichung mit einer Ausnahme.
    signatur_pruefen(manifest, sig, p521)
    mldsa87_pruefen(manifest, h["signatur_mldsa87"], mldsa)
    return manifest


# ---------- Manifest ----------

def manifest_pruefen(daten, format=2):
    """Strenges Lesen des Manifests. Rückgabe: das geprüfte Objekt.

    Der Updater nimmt nur Format 2 an (SHA-512). Format 1 (SHA-256) braucht nur der Release-Bau, für das
    letzte Release unter der alten Adresse."""
    summe_muster = {1: HEX64, 2: HEX128}[format]
    try:
        m = _json_eindeutig(daten)
    except (ValueError, RecursionError):
        raise UpdateFehler("Manifest ist kein gültiges JSON.") from None
    if not isinstance(m, dict) or set(m) != {"format", "release", "datum", "commit", "pakete", "aenderungen"}:
        raise UpdateFehler("Manifest hat unerwartete Felder.")
    if type(m["format"]) is not int or m["format"] != format or type(m["release"]) is not int or not 1 <= m["release"] < 10 ** 6:
        raise UpdateFehler("Manifest: Format oder Releasenummer ungültig.")
    if not isinstance(m["datum"], str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", m["datum"]):
        raise UpdateFehler("Manifest: Datum ungültig.")
    if not isinstance(m["commit"], str) or not HEX40.fullmatch(m["commit"]):
        raise UpdateFehler("Manifest: Commit ungültig.")
    aend = m["aenderungen"]
    if (not isinstance(aend, list) or len(aend) > 30
            or not all(isinstance(z, str) and 0 < len(z) <= 300 and z.isprintable() for z in aend)):
        raise UpdateFehler("Manifest: Änderungstext ungültig.")
    pakete = m["pakete"]
    if not isinstance(pakete, dict) or not pakete or not set(pakete) <= set(PAKETE):
        raise UpdateFehler("Manifest: unbekanntes Paket.")
    for name, p in pakete.items():
        if not isinstance(p, dict) or set(p) != {"version", "dateien"}:
            raise UpdateFehler(f"Manifest: Paket {name} hat unerwartete Felder.")
        if not isinstance(p["version"], str) or not VERSION_MUSTER.fullmatch(p["version"]):
            raise UpdateFehler(f"Manifest: Version von {name} ungültig.")
        dateien = p["dateien"]
        if not isinstance(dateien, dict) or not 0 < len(dateien) <= 30 or PAKETE[name][1] not in dateien:
            raise UpdateFehler(f"Manifest: Dateiliste von {name} ungültig.")
        for datei, summe in dateien.items():
            if (not NAME_MUSTER.fullmatch(datei) or datei in (".", "..") or datei == "zustand"
                    or not isinstance(summe, str) or not summe_muster.fullmatch(summe)):
                raise UpdateFehler(f"Manifest: Datei in {name} ungültig.")
    return m


# ---------- Hilfen ----------

def _holen(url, grenze):
    if not url.startswith("https://raw.githubusercontent.com/"):
        raise UpdateFehler("Unerwartete Adresse.")
    anfrage = urllib.request.Request(url, headers={"User-Agent": "icloud-muse-bridge-update", "Cache-Control": "no-cache"})
    try:
        with urllib.request.urlopen(anfrage, timeout=30) as antwort:
            if not antwort.geturl().startswith("https://raw.githubusercontent.com/"):
                raise UpdateFehler("Unerwartete Weiterleitung.")
            daten = antwort.read(grenze + 1)
    except urllib.error.HTTPError as ex:
        raise Spaeter(f"Download fehlgeschlagen (HTTP {ex.code}).") from None
    except (urllib.error.URLError, OSError) as ex:
        raise Spaeter(f"Download fehlgeschlagen ({type(ex).__name__}).") from None
    if len(daten) > grenze:
        raise UpdateFehler("Download größer als erlaubt.")
    return daten


HOLEN = _holen  # Tests ersetzen diese Funktion, es gibt dort keine Verbindung.


def sha256(daten):
    """Nur für örtliche Vergleiche: Arbeitskopie, Sicherung und update.json."""
    return hashlib.sha256(daten).hexdigest()


def sha512(daten):
    """Prüfsumme im signierten Manifest."""
    return hashlib.sha512(daten).hexdigest()


def _zeitmarke():
    return dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def jetzt():
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def heute():
    return dt.date.today().isoformat()


def _schreibe_atomar(pfad, daten, rechte=0o600):
    fd, tmp = tempfile.mkstemp(dir=str(pfad.parent), prefix=".tmp-update-")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(daten)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, rechte)
        os.replace(tmp, str(pfad))
        ordner = os.open(str(pfad.parent), os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(ordner)
        finally:
            os.close(ordner)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def _lies_regulaer(pfad, grenze=GRENZE_DATEI):
    """Liest eine Programmdatei ohne Symlinks. None, wenn sie fehlt."""
    try:
        fd = os.open(str(pfad), os.O_RDONLY | os.O_NOFOLLOW)
    except FileNotFoundError:
        return None
    except OSError as ex:
        if ex.errno == errno.ELOOP:
            raise UpdateFehler(f"{pfad.name} ist ein Symlink. Nichts geändert.") from None
        raise
    with os.fdopen(fd, "rb") as f:
        st = os.fstat(f.fileno())
        if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1:
            raise UpdateFehler(f"{pfad.name} ist keine eigene reguläre Datei. Nichts geändert.")
        daten = f.read(grenze + 1)
    if len(daten) > grenze:
        raise UpdateFehler(f"{pfad.name} ist zu groß.")
    return daten


def _ordner_pruefen(pfad, was):
    if pfad.is_symlink() or not pfad.is_dir():
        raise UpdateFehler(f"{was} fehlt oder ist kein regulärer Ordner: {pfad}")


@contextlib.contextmanager
def _sperre(pfad, meldung):
    fd = os.open(str(pfad), os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise Spaeter(meldung) from None
        yield
    finally:
        os.close(fd)


# ---------- Zustand des Updaters ----------

ARBEIT_MARKE = ".icloud-update-arbeit"
SICHERUNG_NAME = re.compile(r"\d{8}T\d{6}Z-r\d+(?:-\d{1,3})?")


def _ordner_kennung(pfad):
    st = os.lstat(str(pfad))
    return st.st_dev, st.st_ino


def _versions_schluessel(version):
    """Vergleichbare Form einer Paketversion (2026-12-18.21, 1.7.2). None, wenn unbekannt."""
    if not version or not re.fullmatch(r"[0-9]+(?:[.-][0-9]+)*", version):
        return None
    return tuple(int(x) for x in re.split(r"[.-]", version))


def _hoechstes_release(d):
    """Höchstes Release, aus dem schon etwas eingesetzt ist, auch bei Teilinstallationen."""
    return max([d.get("release", 0)] + list(d.get("paket_release", {}).values()))


def _zustand_pruefen(d):
    """Prüft update.json vollständig, bevor irgendetwas damit geschrieben wird."""
    if not isinstance(d, dict) or d.get("format") != 1 or not isinstance(d.get("installationen"), dict):
        raise UpdateFehler("update.json hat ein unbekanntes Format. Nichts geändert.")

    def zahl(x):
        return type(x) is int and x >= 0

    def zahlen(x):
        return isinstance(x, list) and all(zahl(i) for i in x)

    def text(x):
        return isinstance(x, str) and bool(x)

    fehler = []
    if d.get("modus") not in ("fragen", "automatisch"):
        fehler.append("modus")
    if not zahl(d.get("release", 0)):
        fehler.append("release")
    for feld in ("uebersprungen", "fehlgeschlagen"):
        if not zahlen(d.get(feld, [])):
            fehler.append(feld)
    if not isinstance(d.get("verlauf", []), list):
        fehler.append("verlauf")
    iv = d.get("installationen_verlauf", [])
    if not isinstance(iv, list) or not all(isinstance(e, dict) and text(e.get("ordner")) for e in iv):
        fehler.append("installationen_verlauf")
    pr = d.get("paket_release", {})
    if not isinstance(pr, dict) or not all(k in PAKETE and zahl(v) for k, v in pr.items()):
        fehler.append("paket_release")
    if d.get("angebot") is not None and not zahl(d["angebot"]):
        fehler.append("angebot")
    if d.get("letzte_pruefung") is not None and not isinstance(d["letzte_pruefung"], str):
        fehler.append("letzte_pruefung")
    for paket, e in d["installationen"].items():
        if paket not in PAKETE or not isinstance(e, dict) or not text(e.get("pfad")) \
                or not (e.get("python") is None or text(e["python"])):
            fehler.append(f"installationen.{paket}")
    li = d.get("letzte_installation")
    if li is not None:
        pakete = li.get("pakete") if isinstance(li, dict) else None
        if (not isinstance(li, dict) or not zahl(li.get("release")) or not zahl(li.get("vorher_release"))
                or not text(li.get("ordner")) or not isinstance(pakete, list) or not pakete
                or len(set(map(str, pakete))) != len(pakete) or not all(p in PAKETE for p in pakete)):
            fehler.append("letzte_installation")
        else:
            for feld in ("pfade", "sicherungen"):
                w = li.get(feld, {})
                if not isinstance(w, dict) or not all(k in pakete and text(v) for k, v in w.items()):
                    fehler.append(f"letzte_installation.{feld}")
            sm = li.get("summen", {})
            if not isinstance(sm, dict) or not all(
                    k in pakete and isinstance(v, dict) and v and all(
                        isinstance(n, str) and NAME_MUSTER.fullmatch(n) and isinstance(h, str)
                        and re.fullmatch(r"[0-9a-f]{64}", h) for n, h in v.items())
                    for k, v in sm.items()):
                fehler.append("letzte_installation.summen")
            if not all(SICHERUNG_NAME.fullmatch(v) for v in (li.get("sicherungen") or {}).values()):
                fehler.append("letzte_installation.sicherungen")
    if fehler:
        raise UpdateFehler(f"update.json ist unvollständig oder widersprüchlich ({', '.join(fehler)}). "
                           "Nichts geändert.")
    return d


def _ueberschneidung(a, b):
    a, b = Path(a).resolve(), Path(b).resolve()
    return a == b or a in b.parents or b in a.parents


class Updater:
    def __init__(self, zustand):
        # Absolut, aber ohne Symlinks aufzulösen: die Symlinkprüfung am Zustandsordner bleibt wirksam.
        self.z = Path(os.path.abspath(str(zustand)))

    # Zustand
    def _zustand_ordner(self):
        if self.z.is_symlink():
            raise UpdateFehler("zustand/ des Updaters darf kein Symlink sein.")
        self.z.mkdir(mode=0o700, exist_ok=True)
        os.chmod(str(self.z), 0o700)

    def eingerichtet(self):
        pfad = self.z / "update.json"
        return pfad.exists() or pfad.is_symlink()

    def laden(self):
        pfad = self.z / "update.json"
        if not self.eingerichtet():
            raise UpdateFehler("Noch nicht eingerichtet. Zuerst einrichten ausführen.")
        daten = _lies_regulaer(pfad, 256 * 1024)
        try:
            d = json.loads(daten.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            raise UpdateFehler("update.json ist beschädigt. Nichts geändert.") from None
        return _zustand_pruefen(d)

    def speichern(self, d):
        self._zustand_ordner()
        d["verlauf"] = d.get("verlauf", [])[-30:]
        _zustand_pruefen(d)  # Nie eine update.json schreiben, die der nächste Aufruf ablehnen würde.
        _schreibe_atomar(self.z / "update.json", (json.dumps(d, ensure_ascii=False, indent=1) + "\n").encode())

    def ueberschneidung_pruefen(self, d):
        """Der Zustand des Updaters darf weder eine Installation noch deren zustand/ enthalten oder darin liegen.
        Jedes Paket braucht einen eigenen Ordner, sonst überschreiben sich gleichnamige Dateien."""
        inst = sorted(d.get("installationen", {}).items())
        for i, (a, ea) in enumerate(inst):
            for b, eb in inst[i + 1:]:
                pa, pb = Path(ea["pfad"]), Path(eb["pfad"])
                gleich = pa.resolve() == pb.resolve()
                if not gleich and pa.exists() and pb.exists():
                    try:
                        gleich = os.path.samefile(str(pa), str(pb))
                    except OSError:
                        gleich = False
                if gleich:
                    raise UpdateFehler(f"{a} und {b} sind im selben Ordner eingerichtet ({pa}). Nichts geändert. "
                                       "Jedes Paket braucht einen eigenen Ordner.")
        for paket, eintrag in d.get("installationen", {}).items():
            if paket == "update":
                continue  # Der eigene Zustand liegt regulär im Ordner des Updaters.
            pfad = Path(eintrag["pfad"])
            if _ueberschneidung(self.z, pfad):
                raise UpdateFehler(f"Zustandsordner des Updaters überschneidet sich mit der Installation {paket}. "
                                   "Nichts geändert. Eigenen Ordner für --zustand wählen.")
            if _ueberschneidung(self.z, pfad / "zustand"):
                raise UpdateFehler(f"Zustandsordner des Updaters überschneidet sich mit zustand/ von {paket}. "
                                   "Nichts geändert. Eigenen Ordner für --zustand wählen.")

    # Manifest
    def manifest_holen(self):
        return manifest_pruefen(stand_pruefen(HOLEN(STAND_URL, GRENZE_STAND)))

    # Installation
    @staticmethod
    def _install(d, paket):
        eintrag = d["installationen"].get(paket)
        if not eintrag:
            return None
        pfad = Path(eintrag["pfad"])
        _ordner_pruefen(pfad, f"Installationsordner {paket}")
        return pfad, eintrag.get("python") or PAKETE[paket][2]

    def geaenderte_pakete(self, d, m):
        erg = []
        for paket in REIHENFOLGE:
            if paket not in m["pakete"]:
                continue
            inst = self._install(d, paket)
            if inst is None:
                continue
            for name, summe in m["pakete"][paket]["dateien"].items():
                vorhanden = _lies_regulaer(inst[0] / name)
                if vorhanden is None or sha512(vorhanden) != summe:
                    erg.append(paket)
                    break
            else:
                # Ein abgebrochener Versuch kann alle Dateien geschrieben haben, ohne dass der Test am Zielort
                # lief. Ein solches Paket gilt erst nach einem vollständigen Lauf als installiert.
                li = d.get("letzte_installation") or {}
                if (li.get("release") == m["release"] and paket in li.get("pakete", [])
                        and (d.get("paket_release") or {}).get(paket) != m["release"]):
                    erg.append(paket)
        return erg

    @staticmethod
    def installierte_version(pfad, programm):
        daten = _lies_regulaer(pfad / programm)
        if daten is None:
            return None
        treffer = re.search(rb'^VERSION = "([^"]{1,40})"', daten, re.M)
        return treffer.group(1).decode("ascii", "replace") if treffer else "unbekannt"

    @staticmethod
    def _umgebung(heim):
        env = {k: v for k, v in os.environ.items()
               if not k.startswith(("ICLOUD_", "PYTHON"))}
        env["HOME"] = heim
        return env

    def tests(self, paket, ordner, python, version):
        """Offline-Prüfung im angegebenen Ordner. Nie mit echtem Zustand oder echtem Profil."""
        programm = PAKETE[paket][1]
        plan = [([programm, "--version"], version)]
        if paket == "mail":
            plan.append(([programm, "--vorab"], None))
        plan.append((["-m", "unittest", "-q"], None))
        with tempfile.TemporaryDirectory(prefix="icloud-update-test-") as heim:
            for befehl, erwartet in plan:
                try:
                    r = subprocess.run([python, "-B", "-E", "-X", "utf8"] + befehl, cwd=str(ordner),
                                       env=self._umgebung(heim), stdin=subprocess.DEVNULL, capture_output=True,
                                       encoding="utf-8", errors="replace", timeout=TEST_ZEIT)
                except (OSError, subprocess.TimeoutExpired) as ex:
                    if _platte_voll(ex):
                        raise Spaeter(PLATTE_VOLL) from None
                    raise UpdateFehler(f"{paket}: Prüfung nicht ausführbar ({type(ex).__name__}).") from None
                if r.returncode != 0:
                    letzte = (r.stderr or r.stdout).strip().splitlines()[-1:] or [""]
                    raise UpdateFehler(f"{paket}: Prüfung '{' '.join(befehl[-2:])}' fehlgeschlagen: {letzte[0][:200]}")
                if erwartet is not None and r.stdout.strip() != erwartet:
                    raise UpdateFehler(f"{paket}: Version {r.stdout.strip()[:40]!r} statt {erwartet!r}.")

    def mail_bereit(self, quelle, mail_pfad, python, summen=None, inhalt=None):
        """Fragt das Mailprogramm, ob im bestehenden Zustand ein Vorgang offen ist.

        Mit summen läuft es aus einer frischen Kopie genau der Bytes, die eben gegen das signierte
        Manifest geprüft wurden. Weicht die Arbeitskopie ab, startet nichts. Mit inhalt (Name -> Bytes)
        läuft es aus einer frischen Kopie dieser Bytes, etwa aus einer geprüften Sicherung."""
        zustand = Path(os.path.abspath(str(mail_pfad))) / "zustand"
        if not zustand.exists():
            return
        quelle = Path(os.path.abspath(str(quelle)))
        with tempfile.TemporaryDirectory(prefix="icloud-update-bereit-") as tmp:
            ordner = quelle
            if summen is not None or inhalt is not None:
                ordner = Path(tmp) / "mail"
                ordner.mkdir(mode=0o700)
            if summen is not None:
                for name, summe in summen.items():
                    daten = _lies_regulaer(quelle / name)
                    if daten is None or sha256(daten) != summe:
                        raise UpdateFehler(f"{name}: Arbeitskopie weicht vom signierten Manifest ab. "
                                           "update-bereit nicht gestartet, nichts eingesetzt.")
                    _schreibe_atomar(ordner / name, daten)
            elif inhalt is not None:
                for name, daten in inhalt.items():
                    _schreibe_atomar(ordner / name, daten)
            heim = Path(tmp) / "heim"
            heim.mkdir(mode=0o700)
            try:
                r = subprocess.run([python, "-B", "-E", "-X", "utf8", PAKETE["mail"][1], "--zustand", str(zustand),
                                    "update-bereit"], cwd=str(ordner), env=self._umgebung(str(heim)),
                                   stdin=subprocess.DEVNULL, capture_output=True, encoding="utf-8",
                                   errors="replace", timeout=120)
            except (OSError, subprocess.TimeoutExpired) as ex:
                if _platte_voll(ex):
                    raise Spaeter(PLATTE_VOLL) from None
                raise UpdateFehler(f"mail: update-bereit nicht ausführbar ({type(ex).__name__}).") from None
        if r.returncode != 0:
            grund = ((r.stderr or r.stdout).strip().splitlines()[-1:] or ["ohne Angabe"])[0]
            if grund.startswith("GESTOPPT: "):
                raise Spaeter(f"mail: {grund[len('GESTOPPT: '):][:300]}")
            # Kein geordneter Stopp, sondern ein Absturz des Programms selbst.
            raise MailAbsturz(f"mail: update-bereit abgebrochen: {grund[:300]}")

    def mail_bereit_zurueck(self, li, ziel, python, gelesen):
        """update-bereit vor dem Zurücksetzen.

        Gefragt wird zuerst das installierte Mailprogramm, aber nur, wenn es genau zum installierten
        Manifest passt (gemischter Stand sonst ausgeschlossen). Bei Rückwegen ohne Prüfsummen (vor 1.3.0)
        wird es so gefragt, wie es ist. Stürzt es ab oder passt es nicht, fragt das Programm das gesicherte
        alte Mailprogramm aus einer frischen Kopie. Ein geordneter Stopp (GESTOPPT) gilt immer."""
        _, alt = gelesen
        summen = (li.get("summen") or {}).get("mail")
        versuche = []
        if summen is None:
            versuche.append(lambda: self.mail_bereit(ziel, ziel, python))
        elif all(self._passt(ziel / name, summe) for name, summe in summen.items()):
            versuche.append(lambda: self.mail_bereit(ziel, ziel, python, summen))
        if PAKETE["mail"][1] in alt:
            versuche.append(lambda: self.mail_bereit(ziel, ziel, python, inhalt=alt))
        if not versuche:
            raise UpdateFehler("mail: Weder das installierte noch das gesicherte Mailprogramm ist prüfbar. "
                               "Nichts zurückgesetzt.")
        for i, versuch in enumerate(versuche):
            try:
                return versuch()
            except MailAbsturz:
                if i == len(versuche) - 1:
                    raise

    @staticmethod
    def _passt(pfad, summe):
        try:
            daten = _lies_regulaer(pfad)
        except UpdateFehler:
            return False
        return daten is not None and sha256(daten) == summe

    @contextlib.contextmanager
    def mail_sperre(self, mail_pfad):
        zustand = mail_pfad / "zustand"
        if not zustand.exists():
            yield
            return
        _ordner_pruefen(zustand, "Mail-Zustand")
        with _sperre(zustand / "lauf.sperre", "mail: Ein Lauf ist gerade aktiv. Update später erneut versuchen."):
            yield

    def _laden_und_pruefen(self, staging, m, paket):
        """Lädt ein Paket und prüft jede Datei gegen das signierte Manifest. Rückgabe: SHA-256 genau der
        geprüften Bytes, für alle weiteren Vergleiche und für update.json. Deren Format bleibt so auch
        für ältere Updater lesbar."""
        ordner, _, _ = PAKETE[paket]
        staging.mkdir(mode=0o700)
        geprueft = {}
        for name, summe in m["pakete"][paket]["dateien"].items():
            daten = HOLEN(DATEI_URL.format(repo=REPO, commit=m["commit"], ordner=ordner, name=name), GRENZE_DATEI)
            if sha512(daten) != summe:
                raise UpdateFehler(f"{paket}: Prüfsumme von {name} passt nicht zum signierten Manifest. Nichts installiert.")
            _schreibe_atomar(staging / name, daten)
            geprueft[name] = sha256(daten)
        return geprueft

    @staticmethod
    def _sichern(ziel, sicherung, dateien):
        sicherung.mkdir(mode=0o700, parents=True)
        vorhanden, summen = [], {}
        for name in dateien:
            daten = _lies_regulaer(ziel / name)
            if daten is not None:
                _schreibe_atomar(sicherung / name, daten)
                vorhanden.append(name)
                summen[name] = sha256(daten)
        _schreibe_atomar(sicherung / "SICHERUNG.json",
                         json.dumps({"dateien": sorted(dateien), "vorhanden": sorted(vorhanden), "sha256": summen,
                                     "pfad": str(Path(ziel).resolve())}).encode())

    @staticmethod
    def _einsetzen(quelle, ziel, summen):
        """Schreibt genau die Bytes, deren Prüfsumme zum signierten Manifest passt."""
        for name, summe in summen.items():
            daten = _lies_regulaer(quelle / name)
            if daten is None or sha256(daten) != summe:
                raise UpdateFehler(f"{name}: Arbeitskopie weicht vom signierten Manifest ab. Nicht eingesetzt.")
            _lies_regulaer(ziel / name)  # Symlink oder Hardlink am Ziel stoppt vor dem Ersetzen.
            _schreibe_atomar(ziel / name, daten)

    @staticmethod
    def _ziel_pruefen(ziel, summen):
        for name, summe in summen.items():
            daten = _lies_regulaer(ziel / name)
            if daten is None or sha256(daten) != summe:
                raise UpdateFehler(f"{name}: Datei am Zielort weicht nach den Tests vom signierten Manifest ab.")

    @staticmethod
    def _sicherung_lesen(sicherung, ziel=None):
        """Liest und prüft eine Sicherung vollständig, bevor irgendetwas zurückgeschrieben wird."""
        try:
            info = json.loads(_lies_regulaer(sicherung / "SICHERUNG.json", 64 * 1024).decode())
        except (AttributeError, UnicodeDecodeError, ValueError):
            raise UpdateFehler("Sicherung ist unlesbar. Nichts zurückgesetzt.") from None
        Updater._sicherung_liste_pruefen(info)
        if ziel is not None and info.get("pfad") and info["pfad"] != str(Path(ziel).resolve()):
            raise UpdateFehler(f"Sicherung gehört zu {info['pfad']}, eingerichtet ist inzwischen {ziel}. "
                               "Nichts zurückgesetzt.")
        inhalt = {}
        summen = info.get("sha256")
        for name in info["vorhanden"]:
            daten = _lies_regulaer(sicherung / name)
            soll = summen.get(name) if summen is not None else None
            if daten is None or (summen is not None and sha256(daten) != soll):
                raise UpdateFehler(f"Sicherung von {name} ist beschädigt. Nichts zurückgesetzt.")
            inhalt[name] = daten
        return info, inhalt

    @staticmethod
    def _sicherung_liste_pruefen(info):
        """dateien steuert Zurückschreiben und Entfernen, vorhanden das Lesen: beide müssen zusammenpassen.
        Im neuen Format (mit sha256) braucht jede vorhandene Datei genau eine gültige Prüfsumme."""
        def namen(x):
            return (isinstance(x, list) and all(isinstance(n, str) and NAME_MUSTER.fullmatch(n) for n in x)
                    and len(set(x)) == len(x))
        if not isinstance(info, dict) or not namen(info.get("dateien")) or not namen(info.get("vorhanden")) \
                or not set(info["vorhanden"]) <= set(info["dateien"]) or not info["dateien"]:
            raise UpdateFehler("Sicherungsliste ist widersprüchlich. Nichts zurückgesetzt.")
        if "sha256" in info:
            summen = info["sha256"]
            if (not isinstance(summen, dict) or set(summen) != set(info["vorhanden"])
                    or not all(isinstance(v, str) and re.fullmatch(r"[0-9a-f]{64}", v) for v in summen.values())):
                raise UpdateFehler("Prüfsummen der Sicherung sind unvollständig. Nichts zurückgesetzt.")
        if info.get("pfad") is not None and not isinstance(info["pfad"], str):
            raise UpdateFehler("Sicherungsliste ist widersprüchlich. Nichts zurückgesetzt.")

    @staticmethod
    def _rueckgabe_vorbereiten(ziel, gelesen, vor_einsetzen=False):
        """Schreibt alle Rückgabedateien als temporäre Dateien in den Zielordner, ersetzt noch nichts.
        Ein schreibgeschützter oder voller Ordner fällt so vor der ersten Ersetzung auf.
        Mit vor_einsetzen stehen auch Dateien im Plan, die erst das neue Release anlegt."""
        info, inhalt = gelesen
        plan, vorbereitet = [], []
        try:
            for name in info["dateien"]:
                if name in inhalt:
                    fd, tmp = tempfile.mkstemp(dir=str(ziel), prefix=".tmp-update-rueck-")
                    vorbereitet.append(tmp)
                    with os.fdopen(fd, "wb") as f:
                        f.write(inhalt[name])
                        f.flush()
                        os.fsync(f.fileno())
                    os.chmod(tmp, 0o600)
                    plan.append((tmp, ziel / name))
                elif vor_einsetzen or (ziel / name).exists() and not (ziel / name).is_symlink():
                    plan.append((None, ziel / name))
            if not os.access(str(ziel), os.W_OK | os.X_OK):
                raise PermissionError(f"{ziel} ist nicht beschreibbar")
        except BaseException:
            Updater._rueckgabe_verwerfen(vorbereitet)
            raise
        return plan

    @staticmethod
    def _rueckgabe_verwerfen(tmps):
        for tmp in tmps:
            with contextlib.suppress(OSError):
                os.unlink(tmp)

    @staticmethod
    def _rueckgabe_umsetzen(plan):
        try:
            for tmp, ziel in plan:
                if tmp is None:
                    if not ziel.is_symlink():  # Ein Symlink stammt nie vom Updater.
                        with contextlib.suppress(FileNotFoundError):
                            os.unlink(str(ziel))
                else:
                    os.replace(tmp, str(ziel))
        finally:
            Updater._rueckgabe_verwerfen([t for t, _ in plan if t and os.path.exists(t)])
        ordner = {str(z.parent) for _, z in plan}
        for o in ordner:
            fd = os.open(o, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)

    @classmethod
    def _wiederherstellen(cls, sicherung, ziel, gelesen=None):
        gelesen = gelesen or cls._sicherung_lesen(sicherung)
        cls._rueckgabe_umsetzen(cls._rueckgabe_vorbereiten(ziel, gelesen))

    @staticmethod
    def _reste_entfernen(ziel):
        """Eigene temporäre Dateien eines hart abgebrochenen Updates. Nur unter der Updatesperre aufrufen."""
        for eintrag in ziel.iterdir():
            if TMP_NAME.fullmatch(eintrag.name) and eintrag.is_file() and not eintrag.is_symlink():
                eintrag.unlink()

    @staticmethod
    def _arbeit_entfernen(arbeit):
        """Die Marke geht zuletzt. Ein harter Abbruch lässt so entweder einen markierten oder einen leeren Ordner."""
        if not arbeit.exists():
            return
        for eintrag in arbeit.iterdir():
            if eintrag.name == ARBEIT_MARKE:
                continue
            if eintrag.is_dir() and not eintrag.is_symlink():
                shutil.rmtree(str(eintrag))
            else:
                eintrag.unlink()
        with contextlib.suppress(FileNotFoundError):
            (arbeit / ARBEIT_MARKE).unlink()
        arbeit.rmdir()

    @staticmethod
    def _nur_pakete(eintraege):
        """Der Updater legt in zustand/arbeit außer der Marke nur Paketordner an."""
        return all(e.name in PAKETE and e.is_dir() and not e.is_symlink() for e in eintraege)

    def _arbeit_uebernehmen(self, arbeit):
        """Rest eines abgebrochenen Laufs wegräumen. Gelöscht wird nur, was sicher vom Updater stammt."""
        fremd = UpdateFehler("zustand/arbeit gehört nicht dem Updater. Nichts geändert.")
        if arbeit.is_symlink() or not arbeit.is_dir():
            raise fremd
        eintraege = list(arbeit.iterdir())
        marke = arbeit / ARBEIT_MARKE
        markiert = marke in eintraege and not marke.is_symlink() and _lies_regulaer(marke) == b""
        inhalt = [e for e in eintraege if not (markiert and e == marke)]
        eigen = self._nur_pakete(inhalt)
        if markiert and eigen:
            self._arbeit_entfernen(arbeit)
            return
        if not inhalt and not markiert:
            arbeit.rmdir()  # Abbruch zwischen Anlegen und Marke. rmdir löscht nur einen leeren Ordner.
            return
        if not markiert and not eigen:
            raise fremd
        # Entweder fehlt die Marke (Updater bis 1.3.x löschten sie unter Umständen zuerst) oder daneben liegt
        # etwas Unbekanntes. Beiseitelegen statt löschen.
        for n in range(1, 1000):
            ziel = arbeit.with_name(f"arbeit-rest-{n}")
            if not ziel.exists() and not ziel.is_symlink():
                os.rename(str(arbeit), str(ziel))
                return
        raise fremd

    def _aufraeumen(self, d):
        ordner = self.z / "sicherungen"
        if not ordner.is_dir():
            return
        behalten = {e["ordner"] for e in d.get("installationen_verlauf", [])[-SICHERUNGEN_BEHALTEN:]}
        li = d.get("letzte_installation") or {}
        behalten.add(li.get("ordner"))
        behalten |= set((li.get("sicherungen") or {}).values())
        eigene = {e["ordner"] for e in d.get("installationen_verlauf", [])}
        for eintrag in ordner.iterdir():
            # Nur selbst angelegte Sicherungen entfernen, nie fremde Ordner.
            if (eintrag.name not in behalten and eintrag.name in eigene and SICHERUNG_NAME.fullmatch(eintrag.name)
                    and eintrag.is_dir() and not eintrag.is_symlink()):
                shutil.rmtree(str(eintrag))

    def _rueckstufung_pruefen(self, d, m, pakete):
        """Kein Paket auf eine ältere Version setzen. Nur zurueck darf das."""
        for paket in pakete:
            pfad, _ = self._install(d, paket)
            alt = _versions_schluessel(Updater.installierte_version(pfad, PAKETE[paket][1]))
            neu = _versions_schluessel(m["pakete"][paket]["version"])
            if alt is not None and neu is not None and neu < alt:
                raise UpdateFehler(f"{paket}: Release {m['release']} enthält eine ältere Version als die "
                                   "installierte. Nichts installiert.")
        hoechst = _hoechstes_release(d)
        if m["release"] < hoechst:
            raise UpdateFehler(f"Release {m['release']} ist älter als bereits installierte Teile "
                               f"(Release {hoechst}). Nichts installiert.")

    def installieren(self, d, m, ausgabe):
        """Installiert alle geänderten Pakete. Rückgabe: Liste der installierten Pakete."""
        pakete = self.geaenderte_pakete(d, m)
        if not pakete:
            d["release"] = max(d.get("release", 0), m["release"])
            d.pop("angebot", None)
            self.speichern(d)
            ausgabe(f"AKTUELL: Release {m['release']} ist bereits installiert.")
            return []
        try:
            self.ueberschneidung_pruefen(d)
            self._rueckstufung_pruefen(d, m, pakete)
        except UpdateFehler:
            # Dauerhaft: ein automatischer Lauf versucht dieses Release nicht erneut.
            if m["release"] not in d.setdefault("fehlgeschlagen", []):
                d["fehlgeschlagen"].append(m["release"])
            d.setdefault("verlauf", []).append({"zeit": jetzt(), "aktion": "installieren", "release": m["release"],
                                                "pakete": [], "ergebnis": "abgelehnt"})
            self.speichern(d)
            raise
        self._zustand_ordner()
        marke = _zeitmarke() + f"-r{m['release']}"
        basis_marke, n = marke, 1
        while (self.z / "sicherungen" / marke).exists() or (self.z / "sicherungen" / marke).is_symlink():
            # Zweiter Versuch in derselben Sekunde: eigener Sicherungsordner, der erste bleibt unberührt.
            if n > 999:
                raise UpdateFehler("Kein freier Name für die Sicherung. Später erneut versuchen.")
            marke, n = f"{basis_marke}-{n}", n + 1
        arbeit = self.z / "arbeit"
        if arbeit.exists() or arbeit.is_symlink():
            self._arbeit_uebernehmen(arbeit)
        arbeit.mkdir(mode=0o700)
        kennung = _ordner_kennung(arbeit)
        try:
            (arbeit / ARBEIT_MARKE).write_bytes(b"")
        except OSError:
            # Ohne Marke hielte der nächste Lauf den eigenen Ordner für fremd.
            with contextlib.suppress(OSError):
                (arbeit / ARBEIT_MARKE).unlink()
            with contextlib.suppress(OSError):
                arbeit.rmdir()
            raise
        sicherungen = self.z / "sicherungen" / marke
        erledigt = []
        li_vorher = d.get("letzte_installation")
        if li_vorher and li_vorher.get("release") == m["release"]:
            # Fortsetzung desselben Releases: Sicherungen des ersten Versuchs bleiben der Rückweg.
            li = json.loads(json.dumps(li_vorher))
            li.setdefault("sicherungen", {p: li["ordner"] for p in li["pakete"]})
            li.setdefault("pfade", {})
        else:
            li = {"release": m["release"], "vorher_release": d.get("release", 0), "ordner": marke,
                  "pakete": [], "zeit": jetzt(), "pfade": {}, "sicherungen": {}}
        try:
            # 1. Alles laden und offline prüfen, bevor irgendetwas ersetzt wird.
            geprueft = {}
            for paket in pakete:
                ziel, python = self._install(d, paket)
                geprueft[paket] = self._laden_und_pruefen(arbeit / paket, m, paket)
                self.tests(paket, arbeit / paket, python, m["pakete"][paket]["version"])
            # 2. Einsetzen, Paket für Paket, mit Sicherung und Prüfung am Zielort.
            for paket in pakete:
                ziel, python = self._install(d, paket)
                summen = geprueft[paket]
                dateien = list(summen)
                sperre = self.mail_sperre(ziel) if paket == "mail" else contextlib.nullcontext()
                with sperre:
                    if paket == "mail":
                        self.mail_bereit(arbeit / paket, ziel, python, summen)
                    if not any(e.get("ordner") == marke for e in d.get("installationen_verlauf", [])):
                        d.setdefault("installationen_verlauf", []).append({"ordner": marke, "release": m["release"]})
                    # Rückweg speichern, bevor die erste Datei ersetzt wird. Steht das Paket schon im
                    # Rückweg (zweiter Versuch), bleibt dessen Sicherung maßgeblich, auch für das sofortige
                    # Zurücksetzen. Der Zielordner kann dann schon ein gemischter Stand sein.
                    neu_im_rueckweg = paket not in li["sicherungen"]
                    if neu_im_rueckweg:
                        self._sichern(ziel, sicherungen / paket, dateien)
                        li["pakete"].append(paket)
                        li["sicherungen"][paket] = marke
                        li["pfade"][paket] = str(ziel.resolve())
                    rueckweg = self.z / "sicherungen" / li["sicherungen"][paket] / paket
                    gelesen = self._sicherung_lesen(rueckweg, ziel)
                    li.setdefault("summen", {})[paket] = dict(summen)
                    li["zeit"] = jetzt()
                    d["letzte_installation"] = li
                    self.speichern(d)
                    rueckgabe = None
                    try:
                        # Den Rückweg vor dem ersten Austausch bereitlegen. Zurücksetzen braucht dann nur noch
                        # Umbenennungen und gelingt auch auf einer inzwischen vollen Platte.
                        self._reste_entfernen(ziel)
                        rueckgabe = self._rueckgabe_vorbereiten(ziel, gelesen, vor_einsetzen=True)
                        self._einsetzen(arbeit / paket, ziel, summen)
                        self.tests(paket, ziel, python, m["pakete"][paket]["version"])
                        self._ziel_pruefen(ziel, summen)
                        self._rueckgabe_verwerfen([t for t, _ in rueckgabe if t])
                    except BaseException as ex:
                        try:
                            if rueckgabe is not None:
                                self._rueckgabe_umsetzen(rueckgabe)
                            elif not neu_im_rueckweg:
                                self._wiederherstellen(rueckweg, ziel, gelesen)
                        except BaseException:
                            # Der gespeicherte Rückweg bleibt, zurueck bringt den alten Stand.
                            raise UpdateFehler(
                                f"{paket}: Einsetzen gescheitert ({type(ex).__name__}) und Wiederherstellung "
                                "ebenfalls. Gemischter Stand möglich. Ursache beheben, dann zurueck ausführen."
                            ) from None
                        if neu_im_rueckweg:
                            li["pakete"].remove(paket)
                            li["sicherungen"].pop(paket)
                            li["pfade"].pop(paket)
                            li.get("summen", {}).pop(paket, None)
                            d["letzte_installation"] = li if li["pakete"] else li_vorher
                        raise
                erledigt.append(paket)
                d.setdefault("paket_release", {})[paket] = m["release"]
                ausgabe(f"INSTALLIERT: {paket} {m['pakete'][paket]['version']}")
        except (UpdateFehler, OSError) as ex:
            # Lokale Schreibfehler enden wie ein Testfehler: Teilerfolg mit Sicherung festhalten.
            if _platte_voll(ex):
                ex = Spaeter(PLATTE_VOLL)
            elif not isinstance(ex, UpdateFehler):
                ex = UpdateFehler(f"Lokaler Dateifehler ({type(ex).__name__}).")
            # Vorübergehende Gründe sperren das Release nicht, ein automatischer Lauf versucht es später erneut.
            if not isinstance(ex, Spaeter) and m["release"] not in d.setdefault("fehlgeschlagen", []):
                d["fehlgeschlagen"].append(m["release"])
            # Lässt sich auch das nicht speichern, zählt der eigentliche Grund. Der Rückweg steht schon fest.
            with contextlib.suppress(OSError):
                self._abschluss(d, m, marke, erledigt, vollstaendig=False)
            rest = f" Bereits installiert: {', '.join(erledigt)}." if erledigt else (
                "" if "Gemischter Stand" in str(ex) else " Nichts installiert.")
            raise UpdateFehler(f"{ex}{rest}") from None
        finally:
            # Was sich nicht löschen lässt, räumt der nächste Lauf weg. Das Ergebnis steht trotzdem fest.
            # Ein inzwischen ausgetauschter Ordner oder unbekannter Inhalt bleibt unberührt.
            with contextlib.suppress(OSError):
                if _ordner_kennung(arbeit) == kennung and self._nur_pakete(
                        e for e in arbeit.iterdir() if e.name != ARBEIT_MARKE):
                    self._arbeit_entfernen(arbeit)
        self._abschluss(d, m, marke, erledigt, vollstaendig=True)
        return erledigt

    def _abschluss(self, d, m, marke, erledigt, vollstaendig):
        # letzte_installation steht schon seit dem Austausch in update.json.
        if vollstaendig:
            d["release"] = m["release"]
            d.pop("angebot", None)
        d.setdefault("verlauf", []).append({"zeit": jetzt(), "aktion": "installieren", "release": m["release"],
                                            "pakete": erledigt, "ergebnis": "ok" if vollstaendig else "fehler"})
        self.speichern(d)
        self._aufraeumen(d)


# ---------- Befehle ----------

def _angebot_text(d, m, upd):
    zeilen = [f"NEU: Release {m['release']} vom {m['datum']}"]
    for paket in upd.geaenderte_pakete(d, m):
        pfad, _ = upd._install(d, paket)
        alt = Updater.installierte_version(pfad, PAKETE[paket][1]) or "nicht installiert"
        neu = m["pakete"][paket]["version"]
        zeilen.append(f"  {paket}: {neu} (gleiche Version, nur Begleitdateien)" if alt == neu
                      else f"  {paket}: {alt} -> {neu}")
    if m["aenderungen"]:
        zeilen.append("Änderungen:")
        zeilen += [f"  - {z}" for z in m["aenderungen"]]
    zeilen.append(f"Antworten: installieren --release {m['release']} | ueberspringen --release {m['release']}"
                  " | modus automatisch")
    return "\n".join(zeilen)


def cmd_einrichten(a, upd):
    # Erst ohne Schreiben prüfen, damit ein unzulässiger Zustandsort nicht angelegt wird. Dann unter
    # der Updatesperre neu lesen, prüfen und speichern: kein paralleler Lauf überschreibt die Änderung.
    _einrichten_plan(a, upd)
    with _sperre_updater(upd):
        d = _einrichten_plan(a, upd)
        d.setdefault("verlauf", []).append({"zeit": jetzt(), "aktion": "einrichten"})
        upd.speichern(d)
    print("EINGERICHTET: " + ", ".join(f"{k} in {v['pfad']} ({v['python']})" for k, v in sorted(d["installationen"].items())))
    print(f"Modus: {d['modus']}. Als Nächstes: pruefen --jetzt")


def _einrichten_plan(a, upd):
    if upd.eingerichtet():
        d = upd.laden()  # Beschädigt oder unvollständig: Fehler, die Datei bleibt unverändert.
    else:
        d = {"format": 1, "modus": "fragen", "release": 0, "uebersprungen": [], "installationen": {}}
    li = d.get("letzte_installation")
    if li:
        # Rückweg aus 1.0.0 ohne Pfadangabe: die noch geltende Zuordnung festhalten, bevor sie sich ändert.
        pfade = li.setdefault("pfade", {})
        for paket in li["pakete"]:
            if paket not in pfade and d["installationen"].get(paket):
                pfade[paket] = str(Path(d["installationen"][paket]["pfad"]).resolve())
    eigene = Path(__file__).resolve().parent
    wuensche = {"mail": a.mail, "kalender": a.kalender, "update": a.update or str(eigene)}
    pythons = {"mail": a.python_mail, "kalender": a.python_kalender, "update": a.python_update}
    if not a.mail and not a.kalender and not d["installationen"].get("mail") and not d["installationen"].get("kalender"):
        raise UpdateFehler("Mindestens --mail oder --kalender angeben.")
    for paket, pfad in wuensche.items():
        if not pfad:
            continue
        p = Path(pfad).expanduser().resolve()
        _ordner_pruefen(p, f"Installationsordner {paket}")
        if _lies_regulaer(p / PAKETE[paket][1]) is None:
            raise UpdateFehler(f"In {p} fehlt {PAKETE[paket][1]}.")
        alt = d["installationen"].get(paket) or {}
        d["installationen"][paket] = {"pfad": str(p), "python": pythons[paket] or alt.get("python") or PAKETE[paket][2]}
    upd.ueberschneidung_pruefen(d)
    return d


def cmd_status(a, upd):
    d = upd.laden()
    print(f"Updater {VERSION} · Modus {d['modus']} · installiertes Release {d.get('release', 0)}")
    for paket in REIHENFOLGE:
        inst = d["installationen"].get(paket)
        if inst:
            v = Updater.installierte_version(Path(inst["pfad"]), PAKETE[paket][1])
            print(f"  {paket}: {v or 'fehlt'} in {inst['pfad']}")
            # Nach einem harten Abbruch kann das Hauptprogramm schon neu sein, der Rest aber nicht.
            li = d.get("letzte_installation") or {}
            summen = (li.get("summen") or {}).get(paket)
            if summen:
                daten = {name: _lies_regulaer(Path(inst["pfad"]) / name) for name in summen}
                passt = all(daten[n] is not None and hashlib.sha256(daten[n]).hexdigest() == h for n, h in summen.items())
                if (d.get("paket_release") or {}).get(paket) != li["release"]:
                    print(f"    UNVOLLSTÄNDIG: Release {li['release']} wurde hier nicht fertig installiert. "
                          f"installieren --release {li['release']} wiederholen oder zurueck ausführen.")
                elif not passt:
                    print(f"    ABWEICHEND: Dateien passen nicht zu Release {li['release']}.")
    if d.get("uebersprungen"):
        print("Übersprungen: " + ", ".join(map(str, d["uebersprungen"])))
    if d.get("fehlgeschlagen"):
        print("Fehlgeschlagen: " + ", ".join(map(str, d["fehlgeschlagen"])))
    if d.get("letzte_installation"):
        li = d["letzte_installation"]
        print(f"Zurücksetzbar: Release {li['release']} -> {li['vorher_release']} ({', '.join(li['pakete'])})")
    bereit = mldsa87 is not None and RELEASE_SCHLUESSEL_P521 and RELEASE_SCHLUESSEL_MLDSA87
    print("Signaturprüfung: " + ("ML-DSA-87 und ECDSA P-521" if bereit else
                                 "NICHT BEREIT, es wird kein Release angenommen"))
    print(f"Letzte Prüfung: {d.get('letzte_pruefung') or 'nie'}")


def cmd_pruefen(a, upd):
    with _sperre_updater(upd):
        d = upd.laden()
        if not a.jetzt and d.get("letzte_pruefung") == heute():
            if d.get("angebot"):
                print(f"OFFEN: Release {d['angebot']} wartet auf eine Antwort. Heute schon geprüft.")
            else:
                print("HEUTE-SCHON-GEPRUEFT: Nichts zu tun.")
            return 0
        m = upd.manifest_holen()
        d["letzte_pruefung"] = heute()
        if m["release"] < _hoechstes_release(d):
            upd.speichern(d)
            print(f"AKTUELL: Angebotenes Release {m['release']} ist älter als das installierte "
                  f"{_hoechstes_release(d)}. Nichts geändert.")
            return 0
        geaendert = upd.geaenderte_pakete(d, m)
        if not geaendert:
            d["release"] = m["release"]
            d.pop("angebot", None)
            upd.speichern(d)
            print(f"AKTUELL: Release {m['release']} ist installiert. Beide Signaturen gültig.")
            return 0
        if m["release"] in d.get("uebersprungen", []):
            upd.speichern(d)
            print(f"UEBERSPRUNGEN: Release {m['release']} wurde übersprungen. Nichts zu tun.")
            return 0
        if d["modus"] == "automatisch" and m["release"] not in d.get("fehlgeschlagen", []):
            # Vorher speichern: Sonst versucht es bei nicht schreibbarem Zustand jeder Aufruf erneut.
            upd.speichern(d)
            print(f"AUTOMATISCH: Release {m['release']} vom {m['datum']} wird installiert.")
            upd.installieren(d, m, print)
            print(f"FERTIG: Release {m['release']} automatisch installiert. Nutzer kurz informieren.")
            return 0
        d["angebot"] = m["release"]
        upd.speichern(d)
        if m["release"] in d.get("fehlgeschlagen", []):
            print(f"FEHLGESCHLAGEN: Release {m['release']} ließ sich zuletzt nicht installieren. "
                  "Nur nach Rückfrage erneut mit installieren versuchen.")
        print(_angebot_text(d, m, upd))
        return 0


def _release_nummer(a):
    if a.release < 1:
        raise UpdateFehler("Release-Nummer muss mindestens 1 sein. Nichts geändert.")


def cmd_installieren(a, upd):
    _release_nummer(a)
    with _sperre_updater(upd):
        d = upd.laden()
        m = upd.manifest_holen()
        if m["release"] != a.release:
            raise UpdateFehler(f"Aktuell signiert ist Release {m['release']}, nicht {a.release}. Nichts installiert.")
        if m["release"] < _hoechstes_release(d):
            raise UpdateFehler("Älteres Release als das installierte. Nichts installiert.")
        d["letzte_pruefung"] = heute()
        if m["release"] in d.get("uebersprungen", []):
            d["uebersprungen"].remove(m["release"])
        if m["release"] in d.get("fehlgeschlagen", []):
            d["fehlgeschlagen"].remove(m["release"])
        upd.installieren(d, m, print)
        print(f"FERTIG: Release {m['release']} installiert.")


def cmd_ueberspringen(a, upd):
    _release_nummer(a)
    with _sperre_updater(upd):
        d = upd.laden()
        if a.release not in d.setdefault("uebersprungen", []):
            d["uebersprungen"].append(a.release)
        if d.get("angebot") == a.release:
            d.pop("angebot")
        d.setdefault("verlauf", []).append({"zeit": jetzt(), "aktion": "ueberspringen", "release": a.release})
        upd.speichern(d)
        print(f"UEBERSPRUNGEN: Release {a.release} wird nicht mehr angeboten. Das nächste schon.")


def cmd_modus(a, upd):
    with _sperre_updater(upd):
        d = upd.laden()
        d["modus"] = a.modus
        d.setdefault("verlauf", []).append({"zeit": jetzt(), "aktion": "modus", "modus": a.modus})
        upd.speichern(d)
        print(f"MODUS: {a.modus}" + (" (nur signierte Releases mit bestandenen Tests)" if a.modus == "automatisch" else ""))


def cmd_zurueck(a, upd):
    with _sperre_updater(upd):
        d = upd.laden()
        li = d.get("letzte_installation")
        if not li:
            raise UpdateFehler("Keine Installation zum Zurücksetzen gespeichert.")
        # Erst alles prüfen: Zielordner unverändert, Sicherungen unversehrt, Mail bereit. Dann schreiben.
        plan = []
        for paket in reversed(li["pakete"]):
            basis = upd.z / "sicherungen" / (li.get("sicherungen") or {}).get(paket, li["ordner"])
            _ordner_pruefen(basis, "Sicherung")
            inst = upd._install(d, paket)
            if inst is None:
                raise UpdateFehler(f"{paket} ist nicht mehr eingerichtet. Nichts zurückgesetzt.")
            ziel, python = inst
            frueher = (li.get("pfade") or {}).get(paket)
            if frueher and frueher != str(ziel.resolve()):
                raise UpdateFehler(f"{paket} ist inzwischen in {ziel} eingerichtet, gesichert wurde {frueher}. "
                                   "Nichts zurückgesetzt.")
            plan.append((paket, ziel, python, upd._sicherung_lesen(basis / paket, ziel)))
        with contextlib.ExitStack() as stapel:
            for paket, ziel, python, _ in plan:
                if paket == "mail":
                    stapel.enter_context(upd.mail_sperre(ziel))
                    upd.mail_bereit_zurueck(li, ziel, python, gelesen_mail(plan))
            # Alle Rückgabedateien in allen Zielordnern vorbereiten, bevor die erste ersetzt wird.
            vorbereitet = []
            try:
                for paket, ziel, python, gelesen in plan:
                    upd._reste_entfernen(ziel)
                    vorbereitet.append(upd._rueckgabe_vorbereiten(ziel, gelesen))
            except OSError as ex:
                for teil in vorbereitet:
                    upd._rueckgabe_verwerfen([t for t, _ in teil if t])
                raise UpdateFehler(f"Zielordner nicht beschreibbar ({type(ex).__name__}). Nichts zurückgesetzt.") from None
            try:
                for i, (paket, ziel, python, gelesen) in enumerate(plan):
                    upd._rueckgabe_umsetzen(vorbereitet[i])
                    d.get("paket_release", {}).pop(paket, None)
                    print(f"ZURUECKGESETZT: {paket} {Updater.installierte_version(ziel, PAKETE[paket][1])}")
            except OSError as ex:
                for teil in vorbereitet:
                    upd._rueckgabe_verwerfen([t for t, _ in teil if t and os.path.exists(t)])
                raise UpdateFehler(f"Zurücksetzen unvollständig ({type(ex).__name__}). Der Rückweg bleibt "
                                   "gespeichert. Ursache beheben, dann zurueck erneut ausführen.") from None
        if li["release"] not in d.setdefault("uebersprungen", []):
            d["uebersprungen"].append(li["release"])
        d["release"] = li["vorher_release"]
        d["letzte_installation"] = None
        d.setdefault("verlauf", []).append({"zeit": jetzt(), "aktion": "zurueck", "release": li["release"]})
        upd.speichern(d)
        print(f"FERTIG: Release {li['release']} zurückgesetzt und übersprungen. Danach verbindung von Mail und "
              "Kalender prüfen: Eine ältere Version liest neuere Zustandsformate unter Umständen nicht.")
        if li["release"] == UEBERGANG_RELEASE and "update" in li["pakete"]:
            print(f"WICHTIG: Der alte Updater kennt nur Release {UEBERGANG_RELEASE} und meldet spätere Releases nie. "
                  f"Dem Nutzer sagen: Neue Updates gibt es erst wieder nach installieren --release {UEBERGANG_RELEASE}.")


def gelesen_mail(plan):
    return next(g for p, _, _, g in plan if p == "mail")


@contextlib.contextmanager
def _sperre_updater(upd):
    upd._zustand_ordner()
    with _sperre(upd.z / "update.sperre", "Ein anderer Update-Lauf ist aktiv. Nichts geändert."):
        yield


def main(argv=None):
    # Eine Ausgabe mit Umlaut darf auf einem Rechner ohne UTF-8 keine Installation abbrechen.
    for strom in (sys.stdout, sys.stderr):
        if hasattr(strom, "reconfigure"):
            strom.reconfigure(encoding="utf-8", errors="replace")
    p = argparse.ArgumentParser(description=__doc__, allow_abbrev=False,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--zustand", default=str(Path(__file__).resolve().parent / "zustand"))
    p.add_argument("--version", action="version", version=VERSION)
    p.add_argument("--aenderungen", action="version", version=AENDERUNGEN)
    s = p.add_subparsers(dest="befehl", required=True)
    x = s.add_parser("einrichten", help="Installationsordner festlegen")
    for n in ("mail", "kalender", "update"):
        x.add_argument(f"--{n}", metavar="ORDNER")
        x.add_argument(f"--python-{n}", metavar="PROGRAMM")
    s.add_parser("status")
    x = s.add_parser("pruefen", help="Höchstens einmal am Tag nach einem neuen signierten Release sehen")
    x.add_argument("--jetzt", action="store_true", help="Auch wenn heute schon geprüft wurde")
    x = s.add_parser("installieren")
    x.add_argument("--release", type=int, required=True)
    x = s.add_parser("ueberspringen")
    x.add_argument("--release", type=int, required=True)
    x = s.add_parser("modus")
    x.add_argument("modus", choices=("fragen", "automatisch"))
    s.add_parser("zurueck", help="Letzte Installation zurücksetzen (nur Programmdateien)")
    for parser in s.choices.values():
        parser.allow_abbrev = False
    a = p.parse_args(argv)
    os.umask(0o077)
    upd = Updater(a.zustand)
    try:
        return globals()["cmd_" + a.befehl](a, upd) or 0
    except SignaturFehler as ex:
        print(f"GESTOPPT: SIGNATUR UNGÜLTIG ({ex}). Nichts installiert. Nutzer informieren, nicht wiederholen.",
              file=sys.stderr)
    except UpdateFehler as ex:
        print(f"GESTOPPT: {ex}", file=sys.stderr)
    except (OSError, ValueError, KeyError, TypeError) as ex:
        print(f"GESTOPPT: {PLATTE_VOLL}" if _platte_voll(ex) else
              f"GESTOPPT: technischer Fehler ({type(ex).__name__})", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
