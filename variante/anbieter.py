"""Bestätigter Anbieter der IMAP/CalDAV-Fassung, gemeinsam für Mail und Kalender.

Der Server steht nur in zustand/anbieter.json. Diese Datei schreibt allein der Befehl
`anbieter --festlegen` mit ausdrücklicher Bestätigung. Es gibt keine Umgebungsvariable und keinen
Schalter, der den Server zur Laufzeit ändert. Das gespeicherte Kennwort ist mit dem Server verschlüsselt
(kontext): Nach einem Serverwechsel lässt es sich nicht mehr entschlüsseln und geht nie an einen
anderen Server.
"""
import datetime as dt
import json
import os
import re
import stat
import tempfile
from pathlib import Path

DATEI = "anbieter.json"
PLATZHALTER = "anbieter.nicht-festgelegt.invalid"  # Nie erreichbar: nichts geht versehentlich an iCloud.
KENNWORT = re.compile(r"[!-~]{8,64}")  # druckbares ASCII ohne Leerzeichen
_HOST = re.compile(r"(?=.{4,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}")
_NAME = re.compile(r"[0-9A-Za-zÄÖÜäöüß][0-9A-Za-zÄÖÜäöüß .&-]{0,38}[0-9A-Za-zÄÖÜäöüß.]")
_PFAD = re.compile(r"/(?:[A-Za-z0-9._~%-]+/?)*")
_GESPERRT = ("localhost", ".localhost", ".local", ".internal", ".lan", ".home.arpa")
_FELDER = {
    "imap": {"format", "art", "name", "host", "authserv_id", "bestaetigt_von", "bestaetigt_utc"},
    "caldav": {"format", "art", "name", "host", "start", "bestaetigt_von", "bestaetigt_utc"},
}


class AnbieterFehler(Exception):
    pass


def host_pruefen(host, feld="host"):
    h = host.strip().lower().rstrip(".") if isinstance(host, str) else ""
    if not _HOST.fullmatch(h) or h == PLATZHALTER or h == _GESPERRT[0] or h.endswith(_GESPERRT[1:]):
        raise AnbieterFehler(f"{feld}: nur ein öffentlicher Servername wie imap.example.com, "
                             "keine IP-Adresse, kein lokaler Name.")
    return h


def name_pruefen(name):
    if not isinstance(name, str) or not _NAME.fullmatch(name.strip()):
        raise AnbieterFehler("name: 2 bis 40 Zeichen, etwa IONOS.")
    return name.strip()


def pfad_pruefen(pfad):
    if not isinstance(pfad, str) or len(pfad) > 200 or not _PFAD.fullmatch(pfad) or "/../" in pfad + "/":
        raise AnbieterFehler("start: ein Pfad wie / oder /.well-known/caldav.")
    return pfad


def kontext(art, host):
    """Verschlüsselungskontext des Zugangs: an Fassung und Server gebunden."""
    return f"imap-caldav-muse/zugang/1/{art}/{host}".encode("ascii") + b"\0"


def _bestaetigt(wer):
    if not isinstance(wer, str) or not wer.strip() or len(wer) > 60 or not wer.isprintable():
        raise AnbieterFehler("--bestaetigt NAME fehlt: Wer hat den Server bestätigt?")
    return wer.strip()


def neu(art, name, host, bestaetigt_von, authserv_id=None, start="/"):
    daten = {"format": 1, "art": art, "name": name_pruefen(name), "host": host_pruefen(host),
             "bestaetigt_von": _bestaetigt(bestaetigt_von),
             "bestaetigt_utc": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}
    if art == "imap":
        daten["authserv_id"] = host_pruefen(authserv_id, "authserv-id") if authserv_id else None
    else:
        daten["start"] = pfad_pruefen(start)
    return pruefen(daten, art)


def pruefen(daten, art):
    if (not isinstance(daten, dict) or set(daten) != _FELDER[art] or daten.get("format") != 1
            or daten.get("art") != art):
        raise AnbieterFehler("anbieter.json ist unvollständig oder gehört zur anderen Fassung. "
                             "Mit anbieter --festlegen neu bestätigen.")
    name_pruefen(daten["name"])
    if host_pruefen(daten["host"]) != daten["host"]:
        raise AnbieterFehler("anbieter.json: host ist nicht normalisiert.")
    _bestaetigt(daten["bestaetigt_von"])
    if not isinstance(daten["bestaetigt_utc"], str) or not re.fullmatch(
            r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", daten["bestaetigt_utc"]):
        raise AnbieterFehler("anbieter.json: bestaetigt_utc fehlt.")
    if art == "imap":
        if daten["authserv_id"] is not None and host_pruefen(daten["authserv_id"], "authserv-id") != daten["authserv_id"]:
            raise AnbieterFehler("anbieter.json: authserv_id ist nicht normalisiert.")
    else:
        pfad_pruefen(daten["start"])
    return daten


def lesen(zustand, art):
    """anbieter.json oder None. Nur eine eigene reguläre Datei mit Rechten 600, ohne Symlink."""
    pfad = Path(zustand) / DATEI
    if Path(zustand).is_symlink() or pfad.is_symlink():
        raise AnbieterFehler("zustand/ und anbieter.json dürfen keine Symlinks sein.")
    if not pfad.exists():
        return None
    try:
        fd = os.open(pfad, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError:
        raise AnbieterFehler("anbieter.json ist nicht lesbar.") from None
    with os.fdopen(fd, "rb") as f:
        info = os.fstat(f.fileno())
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_nlink != 1
                or info.st_mode & 0o077 or info.st_size > 4096):
            raise AnbieterFehler("Nur eine eigene reguläre anbieter.json mit Rechten 600 ist zulässig.")
        roh = f.read(4097)
    try:
        daten = json.loads(roh.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise AnbieterFehler("anbieter.json ist kein gültiges JSON.") from None
    return pruefen(daten, art)


def schreiben(zustand, daten, datei=DATEI):
    zustand = Path(zustand)
    if zustand.is_symlink() or (zustand / datei).is_symlink():
        raise AnbieterFehler(f"zustand/ und {datei} dürfen keine Symlinks sein.")
    zustand.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=zustand, prefix=f".{datei}.")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(daten, f, ensure_ascii=False, indent=1)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, 0o600)
        os.replace(tmp, zustand / datei)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


_ERSETZEN = (
    ("app-spezifisches Passwort (16 bis 19 Zeichen), nicht das Apple-ID-Kennwort",
     "Kennwort mit 8 bis 64 Zeichen ohne Leerzeichen"),
    ("kein app-spezifisches Passwort (16 Zeichen, oft xxxx-xxxx-xxxx-xxxx). Nie das Apple-Passwort verwenden.",
     "kein gültiges Kennwort (8 bis 64 Zeichen ohne Leerzeichen)."),
    ("Apple-ID-Kennwort", "Kennwort"), ("App-Passwort", "Kennwort"), ("app_kennwort", "kennwort"),
    ("apple_id", "benutzername"), ("Apple-Account", "Benutzername"), ("Apple-ID", "Benutzername"),
)


def umschreiben(text, name):
    """Meldungen der iCloud-Fassung für den bestätigten Anbieter."""
    for alt, neu_text in _ERSETZEN:
        text = text.replace(alt, neu_text)
    return text.replace("iCloud", name or "der Anbieter")
