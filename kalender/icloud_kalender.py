#!/usr/bin/env python3
"""iCloud-Kalender per CalDAV: lesen, anlegen, aendern/verschieben, loeschen.

Erlaubte HTTP-Methoden: PROPFIND, REPORT, PUT und DELETE (kein POST/MOVE/
MKCALENDAR). Schreibzugriffe sind abgesichert:
  - PUT nur mit If-None-Match: * (neu anlegen) oder If-Match: <ETag>
    (aendern genau der gelesenen Fassung), DELETE nur mit If-Match.
    Hat jemand den Termin zwischenzeitlich geaendert, bricht das Script mit
    fehlerart "konflikt" ab, statt fremde Aenderungen zu ueberschreiben.
  - Serientermine und Einladungen (ORGANIZER/ATTENDEE) werden nie geaendert
    oder geloescht, damit iCloud keine Nachrichten an Teilnehmer verschickt.
  - Jede Schreibaktion kann mit --probe vorab angezeigt werden.
Gelesen und beschrieben werden nur die Kalender, die in
zustand/einstellungen.json unter "lesen" und "schreiben" stehen. "schreiben"
muss eine Teilmenge von "lesen" sein. Ohne Einstellungen sind "zugang",
"verbindung" (Kalender auflisten) und "einrichten" moeglich. Die Auswahl
trifft man mit "einrichten --fragen" und "einrichten --speichern DATEI".

Zugangsdaten kommen aus zustand/zugang.json (Rechte 600) mit den Schluesseln
"benutzername" und "app_kennwort_verschluesselt". Fehlt die Datei, gelten die
Umgebungsvariablen ICLOUD_KONTO und ICLOUD_APP_PASSWORT, fuer Assistenten mit
eigenem Kennwortspeicher. Eine vorhandene Datei hat immer Vorrang. Das
Passwort wird nie ausgegeben oder protokolliert.

Die Adressen der Kalender werden in zustand/cache.json (Rechte 600, ohne
Zugangsdaten) bis zu 7 Tage zwischengespeichert und bei Bedarf automatisch
neu ermittelt. Vor Schreibzugriffen werden sie immer neu abgefragt.

Ausgabe: immer genau ein JSON-Objekt auf stdout. Im Fehlerfall
{"ok": false, "fehlerart": "...", "fehler": "..."} mit fehlerart
  anmeldung      Zugang abgelehnt -> NICHT erneut versuchen, Nutzer informieren
  netzwerk       Verbindung gestoert -> spaeter erneut versuchen
  server         iCloud hat unerwartet geantwortet -> spaeter erneut versuchen
  konfiguration  Einrichtung fehlerhaft (Zugang, Kalender, Zeitzone)
  aufruf         Parameter falsch
  nicht_gefunden Termin mit dieser id existiert (dort) nicht -> neu suchen
  nicht_erlaubt  Termin darf nicht geaendert werden (Serie, Einladung)
  konflikt       Termin wurde zwischenzeitlich geaendert -> neu lesen
  intern         unerwarteter Fehler im Script
Exit-Code 0 = ok, 1 = Fehler, 2 = Aufruf falsch.
Benoetigt Python >= 3.9 und Zeitzonendaten (System oder Paket "tzdata").
"""
from __future__ import annotations

import argparse
import base64
import binascii
import contextlib
import fcntl
import hashlib
import hmac
import http.client
import io
import json
import os
import re
import secrets
import stat
import sys
import tempfile
import urllib.error
import urllib.request
import uuid
import zipfile
import zlib
from xml.sax.saxutils import escape as xml_escape
import xml.etree.ElementTree as ET
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from time import sleep
from urllib.parse import quote, unquote, urljoin, urlparse

try:
    from zoneinfo import ZoneInfo
    BERLIN = ZoneInfo("Europe/Berlin")
except Exception:  # Python < 3.9 oder keine Zeitzonendaten installiert
    ZoneInfo = None  # type: ignore[assignment]
    BERLIN = None

BASIS = Path(__file__).resolve().parent
ZUGANG = BASIS / "zustand" / "zugang.json"
EINSTELLUNGEN = BASIS / "zustand" / "einstellungen.json"
CACHE = BASIS / "zustand" / "cache.json"
CACHE_MAX_ALTER = timedelta(days=7)
# Fehlt ein Kalender, wird die Liste neu geholt, wenn der Cache aelter ist als:
CACHE_NEU_PRUEFEN_AB = timedelta(hours=1)
# Merkt sich, unter welcher Adresse ein Termin (id) liegt:
IDS = BASIS / "zustand" / "ids.json"
IDS_MAX = 2000
# Letzte Suchstufe fuer eine id: Zeitraum heute -365 bis +730 Tage
SUCHE_TAGE_ZURUECK = 365
SUCHE_TAGE_VOR = 730
START_HOST = "caldav.icloud.com"
ERLAUBTE_METHODEN = {"PROPFIND", "REPORT", "PUT", "DELETE"}
ERLAUBTE_KALENDER: set[str] = set()   # aus einstellungen.json "lesen"
SCHREIB_KALENDER: set[str] = set()    # aus einstellungen.json "schreiben"
VORSCHAU_TAGE: dict[str, int] = {}    # aus "vorschau_tage", z. B. {"Abfallkalender": 2}
EINSTELLUNGS_SCHLUESSEL = ("lesen", "schreiben", "vorschau_tage")
NS = {"D": "DAV:", "C": "urn:ietf:params:xml:ns:caldav"}
VERSION = "1.9.0"
USER_AGENT = f"icloud-kalender/{VERSION}"
PRODID = "-//icloud-kalender//Muse//DE"
TIMEOUT_S = 20
MAX_ANTWORT = 32 * 1024 * 1024  # Bytes je Serverantwort
WIEDERHOLEN_NACH_S = 2
WOCHENTAGE = ["Montag", "Dienstag", "Mittwoch", "Donnerstag",
              "Freitag", "Samstag", "Sonntag"]
RELATIVE_TAGE = {"gestern": -1, "heute": 0, "morgen": 1,
                 "uebermorgen": 2, "übermorgen": 2}


class Fehler(Exception):
    def __init__(self, text: str, art: str = "intern", code: int | None = None):
        super().__init__(text)
        self.art = art
        self.code = code


def host_erlaubt(host: str) -> bool:
    if host == START_HOST:
        return True
    return re.fullmatch(r"p\d+-caldav\.icloud\.com", host or "") is not None


def _url_erlaubt(url: str) -> bool:
    teil = urlparse(url)
    return teil.scheme == "https" and host_erlaubt(teil.hostname or "")


def einstellungen_pruefen(daten) -> tuple[set[str], set[str], dict[str, int]]:
    """Prueft lesen/schreiben/vorschau_tage und gibt sie zurueck. Aendert nichts."""
    if not isinstance(daten, dict):
        raise Fehler("einstellungen.json muss ein JSON-Objekt sein.", "konfiguration")
    fremd = sorted(set(daten) - set(EINSTELLUNGS_SCHLUESSEL))
    if fremd:
        raise Fehler("Unbekannte Einstellung: " + ", ".join(fremd), "konfiguration")

    def liste(schluessel: str) -> set[str]:
        wert = daten.get(schluessel, [])
        if (not isinstance(wert, list) or len(wert) > 50
                or not all(isinstance(x, str) and x.strip() and len(x) <= 100 for x in wert)):
            raise Fehler(f'"{schluessel}" muss eine Liste von Kalendernamen sein.',
                         "konfiguration")
        return {x.strip() for x in wert}

    lesen, schreiben = liste("lesen"), liste("schreiben")
    if not lesen:
        raise Fehler('"lesen" braucht mindestens einen Kalender.', "konfiguration")
    if not schreiben <= lesen:
        raise Fehler('"schreiben" darf nur Kalender aus "lesen" enthalten.', "konfiguration")
    tage = daten.get("vorschau_tage", {})
    if (not isinstance(tage, dict) or not set(tage) <= lesen
            or not all(type(v) is int and 1 <= v <= 7 for v in tage.values())):
        raise Fehler('"vorschau_tage" braucht Kalender aus "lesen" mit 1 bis 7 Tagen.',
                     "konfiguration")
    return lesen, schreiben, dict(tage)


def _einstellungen_roh() -> dict | None:
    if EINSTELLUNGEN.is_symlink():
        raise Fehler("einstellungen.json darf kein Symlink sein.", "konfiguration")
    if not EINSTELLUNGEN.is_file():
        return None
    try:
        return json.loads(EINSTELLUNGEN.read_text(encoding="utf-8"))
    except (ValueError, OSError):
        raise Fehler("einstellungen.json ist kein gueltiges JSON.", "konfiguration") from None


def einstellungen_laden() -> bool:
    """Kalenderauswahl aus zustand/einstellungen.json uebernehmen. False = noch nicht eingerichtet."""
    global ERLAUBTE_KALENDER, SCHREIB_KALENDER, VORSCHAU_TAGE
    daten = _einstellungen_roh()
    if daten is None:
        ERLAUBTE_KALENDER, SCHREIB_KALENDER, VORSCHAU_TAGE = set(), set(), {}
        return False
    ERLAUBTE_KALENDER, SCHREIB_KALENDER, VORSCHAU_TAGE = einstellungen_pruefen(daten)
    return True


def _einrichten(benutzer: str, args) -> dict:
    """Fragen, Anzeige oder Speichern der Kalenderauswahl. Kein Netzzugriff."""
    zwischen = cache_laden(benutzer)
    vorhanden = sorted({k["name"] for k in zwischen[0]}) if zwischen else []
    doppelt = sorted({k["name"] for k in zwischen[0]
                      if [x["name"] for x in zwischen[0]].count(k["name"]) > 1}) if zwischen else []
    roh = _einstellungen_roh()
    aktuell = {"lesen": sorted(ERLAUBTE_KALENDER), "schreiben": sorted(SCHREIB_KALENDER),
               "vorschau_tage": dict(VORSCHAU_TAGE)}
    if args.zeigen:
        return {"ok": True, "eingerichtet": roh is not None, **aktuell, "kalender_vorhanden": vorhanden}
    if not vorhanden:
        raise Fehler("Keine aktuelle Kalenderliste. Zuerst 'verbindung' ausfuehren.", "konfiguration")
    if args.fragen:
        return {"ok": True, "version": VERSION, "kalender_vorhanden": vorhanden, "fragen": [
            {"schluessel": "lesen", "typ": "mehrfach", "optionen": vorhanden, "pflicht": True,
             "aktuell": aktuell["lesen"],
             "frage": "Welche Kalender soll ich lesen? Alle anderen ignoriere ich vollstaendig."},
            {"schluessel": "schreiben", "typ": "mehrfach", "optionen": "aus lesen",
             "aktuell": aktuell["schreiben"],
             "frage": "In welche davon darf ich auch Termine eintragen, aendern oder loeschen? "
                      "Aendern und Loeschen zeige ich dir immer vorher."},
            {"schluessel": "vorschau_tage", "typ": "zuordnung", "werte": "1-7", "standard": {},
             "aktuell": aktuell["vorschau_tage"],
             "frage": "Soll ich bei einem Kalender standardmaessig mehrere Tage zeigen? "
                      "Zum Beispiel Abfall: 2 Tage. Sonst zeige ich einen Tag."},
        ]}
    quelle = Path(args.speichern)
    if quelle.is_symlink() or not quelle.is_file() or quelle.stat().st_size > 65536:
        raise Fehler("Antwortdatei fehlt oder ist zu gross.", "aufruf")
    try:
        neu = json.loads(quelle.read_text(encoding="utf-8"))
    except (ValueError, OSError):
        raise Fehler("Antwortdatei ist kein gueltiges JSON.", "aufruf") from None
    if not isinstance(neu, dict):
        raise Fehler("Antwortdatei muss ein JSON-Objekt sein.", "aufruf")
    zusammen = {**(roh if isinstance(roh, dict) else {}), **neu}
    lesen, schreiben, tage = einstellungen_pruefen(zusammen)
    unbekannt = sorted(lesen - set(vorhanden))
    if unbekannt:
        raise Fehler("Diese Kalender gibt es nicht: " + ", ".join(unbekannt)
                     + ". Namen genau wie bei 'verbindung' angeben.", "konfiguration")
    mehrdeutig = sorted(lesen & set(doppelt))
    if mehrdeutig:
        raise Fehler("Mehrere Kalender heissen gleich: " + ", ".join(mehrdeutig)
                     + ". Bitte in der Kalender-App umbenennen.", "konfiguration")
    gespeichert = {"lesen": sorted(lesen), "schreiben": sorted(schreiben)}
    if tage:
        gespeichert["vorschau_tage"] = tage
    _json_atom(EINSTELLUNGEN, gespeichert)
    return {"ok": True, "gespeichert": True, **gespeichert}


def _einstellungen_tolerant() -> bool:
    """Fuer 'einrichten': eine fehlerhafte Datei soll sich ueberschreiben lassen."""
    try:
        return einstellungen_laden()
    except Fehler:
        return False



def _zf(text):
    return Fehler(text, "konfiguration")


_schlafen = sleep


# ---------- App-Passwort verschlüsselt ablegen ----------
# Schützt vor versehentlichem Anzeigen von zugang.json und vor Kopien von zustand/. Der Schlüssel
# liegt getrennt davon im Benutzerprofil. Wer beide Dateien lesen kann, kann entschlüsseln.
_KRYPTO_VERFAHREN = "hmac-sha256-ctr/2"
_KRYPTO_VERFAHREN_ALT = "hmac-sha256-ctr/1"  # nur noch lesen; wird beim nächsten Lauf auf /2 umgestellt
_KRYPTO_KONTEXT = b"icloud-muse-bridge/zugang/1\0"
_APP_KENNWORT = re.compile(r"[A-Za-z0-9-]{16,19}")
_ADRESSE = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")


def _schluessel_pfad():
    p = os.environ.get("ICLOUD_MUSE_SCHLUESSEL")
    if p:
        return Path(p)
    if False:
        return None
    return Path.home() / ".config" / "icloud-muse-bridge" / "schluessel"


def _schluesselordner(pfad, anlegen):
    """Ordner der Schlüsseldatei ohne Symlink öffnen. Nur ein eigener Ordner; offene Rechte werden auf 700 gesetzt."""
    if anlegen:
        try:
            pfad.parent.mkdir(mode=0o700, parents=True)
        except FileExistsError:
            pass
    try:
        dfd = os.open(pfad.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    except FileNotFoundError:
        raise
    except OSError:
        raise _zf("Schlüsselordner ist ein Symlink oder nicht lesbar.") from None
    try:
        info = os.fstat(dfd)
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid():
            raise _zf("Schlüsselordner gehört nicht diesem Benutzer.")
        if info.st_mode & 0o077:
            os.fchmod(dfd, 0o700)
    except BaseException:
        os.close(dfd)
        raise
    return dfd


def _schluessel_lesen(dfd, name):
    fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=dfd)
    with os.fdopen(fd, "rb") as f:
        info = os.fstat(f.fileno())
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                or info.st_mode & 0o077 or info.st_size != 32):
            raise _zf("Schlüsseldatei ungültig (eigene Datei, Rechte 600, genau 32 Byte).")
        k = f.read(33)
    if len(k) != 32:
        raise _zf("Schlüsseldatei ungültig.")
    return k


def _schluessel(erzeugen):
    """Schlüssel lesen. Mit erzeugen=True einmalig anlegen; os.link verhindert ein halbes oder doppeltes Anlegen."""
    pfad = _schluessel_pfad()
    if pfad is None:
        raise _zf("Im Testmodus ist ICLOUD_MUSE_SCHLUESSEL erforderlich.")
    fehlt = ("Schlüssel für die Zugangsdaten fehlt. Zugangsdatei neu hochladen und "
             "mit zugang --einlesen übernehmen.")
    try:
        dfd = _schluesselordner(pfad, erzeugen)
    except FileNotFoundError:
        raise _zf(fehlt) from None
    except OSError:
        raise _zf("Schlüsselordner konnte nicht angelegt werden.") from None
    try:
        try:
            return _schluessel_lesen(dfd, pfad.name)
        except FileNotFoundError:
            if not erzeugen:
                raise _zf(fehlt) from None
        except OSError:
            raise _zf("Schlüsseldatei nicht lesbar oder ein Symlink.") from None
        try:
            tmp = ".tmp-" + secrets.token_hex(8)
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=dfd)
            try:
                with os.fdopen(fd, "wb") as f:
                    f.write(secrets.token_bytes(32))
                    f.flush()
                    os.fsync(f.fileno())
                try:
                    os.link(tmp, pfad.name, src_dir_fd=dfd, dst_dir_fd=dfd)
                except FileExistsError:
                    pass  # ein anderer Lauf war schneller, dessen Schlüssel gilt
            finally:
                os.unlink(tmp, dir_fd=dfd)
            os.fsync(dfd)
            return _schluessel_lesen(dfd, pfad.name)
        except OSError:
            raise _zf("Schlüsseldatei konnte nicht angelegt werden.") from None
    finally:
        os.close(dfd)


def _schluessel_getrennt(ziel):
    """Der Schlüssel darf nie die Zugangsdatei sein oder neben ihr liegen (sonst überschreibt ein Import ihn)."""
    p = _schluessel_pfad()
    if p is None:
        return
    k, z = os.path.realpath(p), os.path.realpath(ziel)
    if os.path.commonpath((k, os.path.dirname(z))) == os.path.dirname(z):
        raise _zf("Der Schlüssel darf nicht im Ordner der Zugangsdaten liegen. ICLOUD_MUSE_SCHLUESSEL prüfen. "
                  "Nichts geändert.")


def _teilschluessel(k, zweck):
    return hmac.new(k, _KRYPTO_KONTEXT + zweck, hashlib.sha256).digest()


def _schluesselstrom(k, nonce, laenge):
    strom = bytearray()
    zaehler = 0
    while len(strom) < laenge:
        strom += hmac.new(k, nonce + zaehler.to_bytes(8, "big"), hashlib.sha256).digest()
        zaehler += 1
    return bytes(strom[:laenge])


def _kennwort_mac(k, nonce, nutzer, geheim, verfahren=_KRYPTO_VERFAHREN):
    n = nutzer.encode("utf-8")
    if verfahren == _KRYPTO_VERFAHREN_ALT:
        return hmac.new(_teilschluessel(k, b"mac"), nonce + n + b"\0" + geheim, hashlib.sha256).digest()
    # /2: Felder mit Längenangabe, damit sich Apple-ID und Geheimtext nicht gegeneinander verschieben lassen.
    inhalt = nonce + len(n).to_bytes(4, "big") + n + len(geheim).to_bytes(4, "big") + geheim
    return hmac.new(_teilschluessel(k, b"mac/2"), inhalt, hashlib.sha256).digest()


def kennwort_verschluesseln(kennwort, nutzer, k):
    nonce = secrets.token_bytes(16)
    klar = kennwort.encode("utf-8")
    geheim = bytes(a ^ b for a, b in zip(klar, _schluesselstrom(_teilschluessel(k, b"enc"), nonce, len(klar))))
    zeichen = lambda b: base64.b64encode(b).decode("ascii")
    return {"verfahren": _KRYPTO_VERFAHREN, "nonce": zeichen(nonce), "daten": zeichen(geheim),
            "mac": zeichen(_kennwort_mac(k, nonce, nutzer, geheim))}


def kennwort_entschluesseln(v, nutzer, k):
    try:
        if (not isinstance(v, dict) or set(v) != {"verfahren", "nonce", "daten", "mac"}
                or v["verfahren"] not in (_KRYPTO_VERFAHREN, _KRYPTO_VERFAHREN_ALT)):
            raise ValueError
        nonce, geheim, mac = (base64.b64decode(v[x], validate=True) for x in ("nonce", "daten", "mac"))
        for feld, wert in (("nonce", nonce), ("daten", geheim), ("mac", mac)):
            if v[feld] != base64.b64encode(wert).decode("ascii"):
                raise ValueError
        if len(nonce) != 16 or len(mac) != 32 or not 0 < len(geheim) <= 64:
            raise ValueError
    except (KeyError, TypeError, ValueError, binascii.Error):
        raise _zf("Verschlüsselte Zugangsdaten beschädigt. Zugangsdatei neu hochladen.") from None
    if not hmac.compare_digest(mac, _kennwort_mac(k, nonce, nutzer, geheim, v["verfahren"])):
        raise _zf("Zugangsdaten passen nicht zum Schlüssel oder wurden verändert. "
                  "Zugangsdatei neu hochladen.")
    klar = bytes(a ^ b for a, b in zip(geheim, _schluesselstrom(_teilschluessel(k, b"enc"), nonce, len(geheim))))
    try:
        return klar.decode("utf-8")
    except UnicodeDecodeError:
        raise _zf("Verschlüsselte Zugangsdaten beschädigt.") from None


# ---------- Zugangsdaten aus einer hochgeladenen Datei (ZIP oder JSON) ----------
_ZUGANG_NUTZER = ("apple_id", "benutzername", "konto")
_ZUGANG_KENNWORT = ("app_kennwort", "icloud_app_passwort")
_ZUGANG_ALLE_KENNWOERTER = (*_ZUGANG_KENNWORT, "app_kennwort_mail", "app_kennwort_kalender")
try:
    import lzma as _lzma
    _ZIP_FEHLER = (_lzma.LZMAError,)
except ImportError:
    _ZIP_FEHLER = ()


def _ohne_trenner(text):
    return re.sub(r"[\s-]", "", text).casefold()


def _adresse_mit_kennwort(nutzer, daten, kennwort):
    """True, wenn die Adresse das gewählte oder irgendein anderes Passwort aus der Datei enthält."""
    n = _ohne_trenner(nutzer)
    for w in (kennwort, *(daten.get(feld) for feld in _ZUGANG_ALLE_KENNWOERTER)):
        if isinstance(w, str):
            kompakt = re.sub(r"\s", "", w)
            normal = _ohne_trenner(kompakt)
            if _APP_KENNWORT.fullmatch(kompakt) and kompakt.casefold() in nutzer.casefold():
                return True
            if normal and (len(normal) >= 12 or _APP_KENNWORT.fullmatch(kompakt)) and normal in n:
                return True
    return False


def _nutzer_gueltig(nutzer):
    return (isinstance(nutzer, str) and len(nutzer) <= 254 and nutzer.isprintable()
            and (nutzer == "" or _ADRESSE.fullmatch(nutzer) is not None))


def _zugang_json(roh):
    def eindeutig(paare):
        daten = dict(paare)
        if len(daten) != len(paare):
            raise _zf("Doppelte Felder in den Zugangsdaten. Datei prüfen.")
        return daten

    return json.loads(roh.decode("utf-8"), object_pairs_hook=eindeutig)


def _zugang_auswerten(daten, schluessel):
    """Gespeicherte zugang.json prüfen. Liefert (Apple-ID, Passwort, neu_schreiben).

    Format 2 nur genau so, wie das Programm es schreibt. Klartext (Altformat) nur ohne Formatfeld.
    Enthält die Adresse ein Passwort, wird sie verworfen (leer) und die Datei neu geschrieben.
    """
    if not isinstance(daten, dict):
        raise _zf("zugang.json muss ein JSON-Objekt sein.")
    if "format" in daten or "app_kennwort_verschluesselt" in daten:
        if (type(daten.get("format")) is not int or daten["format"] != 2
                or set(daten) != {"format", "benutzername", "app_kennwort_verschluesselt"}
                or not _nutzer_gueltig(daten["benutzername"])):
            raise _zf("zugang.json hat ein unbekanntes oder gemischtes Format. Zugangsdatei neu hochladen.")
        nutzer = daten["benutzername"]
        v = daten["app_kennwort_verschluesselt"]
        kennwort = kennwort_entschluesseln(v, nutzer, schluessel())
        neu = v["verfahren"] != _KRYPTO_VERFAHREN
        pruefen = {}
    else:
        nutzer = next((daten[x].strip() for x in _ZUGANG_NUTZER if isinstance(daten.get(x), str) and daten[x].strip()), "")
        kennwort = next((daten[x] for x in _ZUGANG_KENNWORT if daten.get(x)), None)
        if not isinstance(kennwort, str):
            raise _zf("zugang.json enthält kein App-Passwort. Zugangsdatei neu hochladen.")
        neu, pruefen = True, daten
    kennwort = re.sub(r"\s", "", kennwort)
    if not _APP_KENNWORT.fullmatch(kennwort):
        raise _zf("Erwartet wird ein app-spezifisches Passwort (16 bis 19 Zeichen), nicht das Apple-ID-Kennwort.")
    if _adresse_mit_kennwort(nutzer, pruefen, kennwort):
        nutzer, neu = "", True
    elif not _nutzer_gueltig(nutzer):
        nutzer, neu = "", True
    return nutzer, kennwort, neu


@contextlib.contextmanager
def _zugang_sperre(ordner):
    """Import und Umstellung von zugang.json nie gleichzeitig (wartet bis zu 10 s)."""
    fd = os.open(ordner / ".zugang.sperre", os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    try:
        for _ in range(200):
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                _schlafen(0.05)
        else:
            raise _zf("Zugangsdaten werden gerade von einem anderen Lauf geändert. Später erneut. Nichts geändert.")
        yield
    finally:
        os.close(fd)


def _zugang_upload_lesen(pfad, eigenes_kennwort):
    """Liest Apple-Account und app-spezifisches Passwort, ohne etwas zu entpacken oder auszugeben.

    Erlaubt: eine JSON-Datei oder eine ZIP mit genau einer JSON-Datei. Ignoriert werden nur
    Mac-Beidateien (__MACOSX/._*, .DS_Store). Geöffnet wird ohne Symlinks, gelesen über denselben Deskriptor.
    """
    try:
        fd = os.open(pfad, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError:
        raise _zf("Upload fehlt, ist ein Symlink oder nicht lesbar.") from None
    with os.fdopen(fd, "rb") as f:
        info = os.fstat(f.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_size > 65536:
            raise _zf("Upload ist keine reguläre Datei oder zu groß.")
        roh = f.read(65537)
    if len(roh) > 65536:
        raise _zf("Upload ist zu groß.")
    if roh[:4] == b"PK\x03\x04":
        try:
            with zipfile.ZipFile(io.BytesIO(roh)) as zf:
                teile = [i for i in zf.infolist() if not i.is_dir()
                         and not (i.filename.startswith("__MACOSX/") and Path(i.filename).name.startswith("._"))
                         and Path(i.filename).name != ".DS_Store"]
                if len(teile) != 1 or not teile[0].filename.lower().endswith(".json"):
                    raise _zf("Die ZIP muss genau eine JSON-Datei enthalten.")
                eintrag = teile[0]
                if eintrag.flag_bits & 0x1:
                    raise _zf("Verschlüsselte ZIP wird nicht unterstützt.")
                if eintrag.file_size > 4096 or ".." in Path(eintrag.filename).parts:
                    raise _zf("Die JSON-Datei in der ZIP ist ungültig.")
                roh = zf.read(eintrag)
        except (zipfile.BadZipFile, zlib.error, EOFError, RuntimeError, NotImplementedError, ValueError, OSError,
                *_ZIP_FEHLER):
            raise _zf("ZIP nicht lesbar.") from None
    try:
        daten = _zugang_json(roh.removeprefix(b"\xef\xbb\xbf"))
    except (UnicodeDecodeError, ValueError):
        raise _zf("Zugangsdatei ist kein gültiges JSON.") from None
    if not isinstance(daten, dict):
        raise _zf("Zugangsdatei muss ein JSON-Objekt sein.")
    nutzer = next((daten[x] for x in _ZUGANG_NUTZER if daten.get(x)), "")
    kennwort = next((daten[x] for x in (eigenes_kennwort, *_ZUGANG_KENNWORT) if daten.get(x)), "")
    nutzer = nutzer.strip() if isinstance(nutzer, str) else ""
    if not nutzer or not _nutzer_gueltig(nutzer):
        raise _zf("apple_id fehlt oder ist keine Mailadresse.")
    kennwort = re.sub(r"\s", "", kennwort) if isinstance(kennwort, str) else ""
    if not _APP_KENNWORT.fullmatch(kennwort):
        raise _zf("app_kennwort fehlt oder ist kein app-spezifisches Passwort "
                  "(16 Zeichen, oft xxxx-xxxx-xxxx-xxxx). Nie das Apple-Passwort verwenden.")
    if _adresse_mit_kennwort(nutzer, daten, kennwort):
        raise _zf("apple_id enthält ein Passwort. Datei prüfen und neu hochladen.")
    return nutzer, kennwort


def _maskiert(adresse):
    """Nur erster Buchstabe und, bei Apple-Domains, die Domain. Nichts sonst aus dem Upload."""
    name, _, domain = adresse.partition("@")
    domain = domain.casefold()
    return f"{name[:1]}…@" + (domain if domain in ("icloud.com", "me.com", "mac.com") else "…")


def _zugang_einlesen(pfad) -> dict:
    nutzer, kennwort = _zugang_upload_lesen(pfad, "app_kennwort_kalender")
    if Path(pfad).resolve() == ZUGANG.resolve():
        raise _zf("Upload und zugang.json müssen getrennte Dateien sein. Nichts löschen.")
    if ZUGANG.parent.is_symlink() or ZUGANG.is_symlink():
        raise Fehler("zustand/ und zustand/zugang.json dürfen keine Symlinks sein.", "konfiguration")
    ZUGANG.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    if ZUGANG.parent.is_symlink() or not ZUGANG.parent.is_dir():
        raise Fehler("zustand/ ist kein normaler Ordner.", "konfiguration")
    with _zugang_sperre(ZUGANG.parent):
        vorher = ZUGANG.exists()
        _zugang_schreiben(nutzer, kennwort)
    return {"ok": True, "zugang": "ersetzt" if vorher else "gespeichert", "verschluesselt": True,
            "benutzer": _maskiert(nutzer), "hinweis": "Die hochgeladene Datei jetzt löschen."}


def _zugang_schreiben(nutzer, kennwort) -> None:
    """zustand/zugang.json atomar mit verschlüsseltem Passwort (600) schreiben."""
    _schluessel_getrennt(ZUGANG)
    daten = {"format": 2, "benutzername": nutzer,
             "app_kennwort_verschluesselt": kennwort_verschluesseln(kennwort, nutzer, _schluessel(True))}
    _json_atom(ZUGANG, daten)


def _json_atom(pfad, daten):
    """Erst in eine eigene Datei schreiben, auch bei parallelen Cache-Aktualisierungen."""
    fd, tmp = tempfile.mkstemp(dir=pfad.parent, prefix=".tmp-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(daten, f, ensure_ascii=False, indent=1)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, 0o600)
        os.replace(tmp, pfad)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def _zugang_roh() -> bytes:
    """zugang.json ohne Symlink über einen Deskriptor lesen: eigene reguläre Datei, 600, ein Link, höchstens 4 KiB."""
    if ZUGANG.parent.is_symlink() or ZUGANG.is_symlink():
        raise Fehler("zustand/ und zustand/zugang.json dürfen keine Symlinks sein.", "konfiguration")
    if not ZUGANG.exists():
        raise Fehler("Keine Zugangsdaten hinterlegt (zustand/zugang.json fehlt).",
                     "konfiguration")
    try:
        fd = os.open(ZUGANG, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError:
        raise Fehler("zugang.json nicht lesbar.", "konfiguration") from None
    with os.fdopen(fd, "rb") as f:
        info = os.fstat(f.fileno())
        modus = info.st_mode & 0o777
        if modus & 0o077:
            raise Fehler(f"zugang.json hat zu offene Rechte ({oct(modus)}), erwartet 600.",
                         "konfiguration")
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                or info.st_nlink != 1 or info.st_size > 4096):
            raise Fehler("Nur eine eigene reguläre zugang.json ohne weitere Links (höchstens 4 KiB) ist zulässig.",
                         "konfiguration")
        return f.read(4097)


ZUGANG_VERSCHLUESSELT: bool | None = False  # None: Zugang aus den Variablen, keine Datei
ZUGANG_VARIABLEN = ("ICLOUD_KONTO", "ICLOUD_APP_PASSWORT")


def _zugang_aus_variablen() -> tuple[str, str]:
    """Zugang aus beiden Variablen, nie gemischt mit einer Datei. Schreibt nichts und nennt keinen Wert."""
    nutzer, kennwort = (os.environ.get(n, "") for n in ZUGANG_VARIABLEN)
    nutzer, kennwort = nutzer.strip(), re.sub(r"\s", "", kennwort)
    fehlt = [n for n, wert in zip(ZUGANG_VARIABLEN, (nutzer, kennwort)) if not wert]
    if len(fehlt) == 2:
        raise Fehler("Keine Zugangsdaten hinterlegt (zustand/zugang.json fehlt). Zugangsdatei mit zugang --einlesen "
                     "übernehmen oder ICLOUD_KONTO und ICLOUD_APP_PASSWORT setzen.", "konfiguration")
    if fehlt:
        raise Fehler(f"{fehlt[0]} fehlt oder ist leer. Ohne zustand/zugang.json sind ICLOUD_KONTO und "
                     "ICLOUD_APP_PASSWORT beide nötig.", "konfiguration")
    if not _APP_KENNWORT.fullmatch(kennwort):
        raise Fehler("ICLOUD_APP_PASSWORT: Erwartet wird ein app-spezifisches Passwort (16 bis 19 Zeichen), "
                     "nicht das Apple-ID-Kennwort.", "konfiguration")
    if not _nutzer_gueltig(nutzer) or _adresse_mit_kennwort(nutzer, {}, kennwort):
        raise Fehler("ICLOUD_KONTO ist keine gültige Apple-Account-Adresse.", "konfiguration")
    return nutzer, kennwort


def zugang_art() -> str:
    """Woher der zuletzt geladene Zugang stammt."""
    if ZUGANG_VERSCHLUESSELT is None:
        return "variable"
    return "verschluesselt" if ZUGANG_VERSCHLUESSELT else "klartext"


def zugang_laden() -> tuple[str, str]:
    global ZUGANG_VERSCHLUESSELT
    # Nur wenn wirklich keine Datei da ist. Eine beschädigte oder verlinkte stoppt weiter, statt still auszuweichen.
    if not os.path.lexists(ZUGANG) and not ZUGANG.parent.is_symlink():
        zugang = _zugang_aus_variablen()
        ZUGANG_VERSCHLUESSELT = None
        return zugang
    _schluessel_getrennt(ZUGANG)
    roh = _zugang_roh()
    try:
        daten = _zugang_json(roh)
    except (ValueError, UnicodeDecodeError):
        raise Fehler("zugang.json ist kein gueltiges JSON oder nicht lesbar.",
                     "konfiguration") from None
    benutzer, kennwort, neu = _zugang_auswerten(daten, lambda: _schluessel(False))
    ZUGANG_VERSCHLUESSELT = "app_kennwort_verschluesselt" in daten
    if neu:
        # Klartext, Verfahren /1 oder eine Adresse mit Passwort einmalig neu schreiben. Nur unter der
        # Zugangssperre und nur, wenn die Datei seit dem Lesen unverändert ist. Scheitert das, läuft alles weiter.
        try:
            with _zugang_sperre(ZUGANG.parent):
                if _zugang_roh() == roh:
                    _zugang_schreiben(benutzer, kennwort)
        except (Fehler, OSError):
            pass
        try:
            ZUGANG_VERSCHLUESSELT = ZUGANG_VERSCHLUESSELT or _zugang_roh() != roh
        except (Fehler, OSError):
            pass
    if not benutzer:
        raise Fehler("zugang.json ohne gültige Apple-ID. Zugangsdatei neu hochladen.", "konfiguration")
    return benutzer, kennwort


def _starker_etag(wert):
    return re.fullmatch(r'"[!#-~\x80-\xff]*"', wert) is not None


class Sitzung:
    def __init__(self, benutzer: str, kennwort: str):
        self._auth = "Basic " + base64.b64encode(
            f"{benutzer}:{kennwort}".encode("utf-8")).decode("ascii")

    def anfrage(self, methode: str, url: str, koerper: bytes | None = None,
                tiefe: str | None = None,
                kopf: dict[str, str] | None = None) -> tuple[int, str, bytes]:
        if methode not in ERLAUBTE_METHODEN:
            raise Fehler(f"Methode {methode} ist nicht erlaubt.")
        kopf = dict(kopf or {})
        if methode in ("PUT", "DELETE"):
            # Harte Sperre: Schreiben nur auf einzelne Termine und nur bedingt
            # (neu anlegen oder genau die gelesene Fassung aendern/loeschen).
            neu = methode == "PUT" and kopf.get("If-None-Match") == "*"
            gezielt = _starker_etag(kopf.get("If-Match", ""))
            if neu and "If-Match" in kopf or not neu and "If-None-Match" in kopf:
                raise Fehler("Widerspruechliche Schreibbedingung.")
            if not urlparse(url).path.endswith(".ics") or not (neu or gezielt):
                raise Fehler(f"{methode} ohne Absicherung ist nicht erlaubt.")
        kopf.setdefault("Content-Type", "application/xml; charset=utf-8")
        weiterleitungen = 0
        wiederholung_frei = True  # genau ein zweiter Versuch bei kurzen Stoerungen

        while True:
            if not _url_erlaubt(url):
                teil = urlparse(url)
                raise Fehler(f"Ziel nicht erlaubt: {teil.scheme}://{teil.hostname}",
                             "server")
            req = urllib.request.Request(url, data=koerper, method=methode)
            req.add_header("Authorization", self._auth)
            req.add_header("User-Agent", USER_AGENT)
            for name, wert in kopf.items():
                req.add_header(name, wert)
            if tiefe is not None:
                req.add_header("Depth", tiefe)

            stoerung: Fehler
            try:
                with urllib.request.urlopen(req, timeout=TIMEOUT_S) as ant:
                    if methode in ("PUT", "DELETE") and 200 <= ant.status < 300:
                        # Der Status bestätigt das Schreiben. Den ungenutzten Text nicht lesen: Ein Abbruch
                        # dort würde sonst eine schon ausgeführte Aktion wiederholen.
                        return ant.status, ant.headers.get("Location", ""), b""
                    daten = ant.read(MAX_ANTWORT + 1)
                    if len(daten) > MAX_ANTWORT:
                        raise Fehler(f"Antwort des Servers ist größer als {MAX_ANTWORT // 1048576} MB. "
                                     "Kürzeren Zeitraum oder weniger Kalender abfragen.", "server")
                    if len(daten) <= MAX_ANTWORT and getattr(ant, "length", None):
                        # read(n) meldet einen Abbruch mitten in der Antwort nicht selbst, read() schon.
                        raise http.client.IncompleteRead(daten, ant.length)
                    return ant.status, ant.headers.get("Location", ""), daten
            except urllib.error.HTTPError as e:
                e.close()
                if e.code in (301, 302, 307, 308):
                    if methode in ("PUT", "DELETE"):
                        raise Fehler("Schreibziel wurde umgeleitet. Kalender neu pruefen.", "konflikt")
                    ort = e.headers.get("Location", "")
                    if not ort:
                        raise Fehler(f"HTTP {e.code} ohne Weiterleitungsziel.",
                                     "server", e.code)
                    weiterleitungen += 1
                    if weiterleitungen > 3:
                        raise Fehler("Zu viele Weiterleitungen.", "server", e.code)
                    url = urljoin(url, ort)  # Location darf relativ sein
                    continue
                if e.code == 401:
                    raise Fehler("Anmeldung abgelehnt (HTTP 401). Nicht erneut versuchen."
                                 + (" Der Zugang stammt aus ICLOUD_KONTO und ICLOUD_APP_PASSWORT."
                                    if ZUGANG_VERSCHLUESSELT is None else ""),
                                 "anmeldung", 401)
                if (e.code in (404, 412) and methode in ("PUT", "DELETE")
                        and not wiederholung_frei):
                    # Erster Versuch ungewiss. Status für die strikte Schreibprüfung erhalten.
                    return e.code, "", b""
                if e.code == 429 or e.code >= 500:
                    stoerung = Fehler(f"iCloud voruebergehend nicht verfuegbar "
                                      f"(HTTP {e.code}).", "server", e.code)
                else:
                    raise Fehler(f"HTTP-Fehler {e.code} bei {methode}.", "server", e.code)
            except urllib.error.URLError as e:
                stoerung = Fehler(f"Verbindungsfehler: {e.reason}", "netzwerk")
            except (OSError, http.client.HTTPException) as e:
                # u. a. Zeitueberschreitung beim Lesen, Verbindungsabbruch
                stoerung = Fehler(f"Verbindungsfehler ({type(e).__name__}).", "netzwerk")

            if not wiederholung_frei:
                raise stoerung
            wiederholung_frei = False
            sleep(WIEDERHOLEN_NACH_S)


def _xml(daten: bytes):
    try:
        return ET.fromstring(daten)
    except ET.ParseError:
        raise Fehler("Antwort des Servers ist kein gueltiges XML.", "server") from None


def _multistatus_pruefen(daten: bytes, *, fehlend_ok: bool = False,
                         eigenschaft_ok: tuple[int, ...] = (404,)) -> None:
    """Eine 207-Antwort ist nur vollständig, wenn keine Ressource einen Fehler meldet.

    Erlaubt sind 2xx, für eine einzelne Eigenschaft die Codes aus eigenschaft_ok (404,
    bei PROPFIND auch 403 für eine nicht lesbare Eigenschaft) und, nur bei
    calendar-multiget, 404 für eine angefragte Adresse, die es nicht gibt."""
    for antwort in _xml(daten).iter("{DAV:}response"):
        stati = [(x.text or "", (404,) if fehlend_ok else ()) for x in antwort.findall("D:status", NS)]
        stati += [(x.text or "", eigenschaft_ok) for x in antwort.findall("D:propstat/D:status", NS)]
        for text, erlaubt in stati:
            m = re.search(r"HTTP/\d(?:\.\d)?\s+(\d{3})", text)
            code = int(m[1]) if m else None
            if code is not None and (200 <= code < 300 or code in erlaubt):
                continue
            raise Fehler(f"Kalender meldet einen Teilfehler ({text.strip() or 'Status unlesbar'}). "
                         "Ergebnis unvollständig, nichts geändert.", "server", code)


def _text(element, pfad: str) -> str:
    gefunden = element.find(pfad, NS)
    return (gefunden.text or "").strip() if gefunden is not None else ""


def entdecken(sitzung: Sitzung) -> str:
    """Liefert die calendar-home-URL des Kontos."""
    start_url = f"https://{START_HOST}/"
    koerper = (b'<?xml version="1.0" encoding="utf-8"?>'
               b'<D:propfind xmlns:D="DAV:"><D:prop>'
               b'<D:current-user-principal/></D:prop></D:propfind>')
    _, _, daten = sitzung.anfrage("PROPFIND", start_url, koerper, tiefe="0")
    # Gezielt das href INNERHALB von current-user-principal lesen, nicht das
    # href der <response> selbst.
    principal = _text(_xml(daten), ".//D:current-user-principal/D:href")
    if not principal:
        raise Fehler("Principal-URL nicht gefunden.", "server")
    principal_url = urljoin(start_url, principal)

    koerper2 = (b'<?xml version="1.0" encoding="utf-8"?>'
                b'<D:propfind xmlns:D="DAV:" xmlns:C="urn:ietf:params:xml:ns:caldav">'
                b'<D:prop><C:calendar-home-set/></D:prop></D:propfind>')
    _, _, daten2 = sitzung.anfrage("PROPFIND", principal_url, koerper2, tiefe="0")
    home = _text(_xml(daten2), ".//C:calendar-home-set/D:href")
    if not home:
        raise Fehler("Calendar-Home nicht gefunden.", "server")
    return urljoin(principal_url, home)


def kalender_liste(sitzung: Sitzung, home_url: str) -> list[dict]:
    koerper = (b'<?xml version="1.0" encoding="utf-8"?>'
               b'<D:propfind xmlns:D="DAV:" xmlns:C="urn:ietf:params:xml:ns:caldav">'
               b'<D:prop><D:displayname/><D:resourcetype/></D:prop></D:propfind>')
    _, _, daten = sitzung.anfrage("PROPFIND", home_url, koerper, tiefe="1")
    # Sonst fehlte ein Kalender mit Teilfehler still in der Liste.
    _multistatus_pruefen(daten, eigenschaft_ok=(403, 404))
    ergebnis = []
    for antwort in _xml(daten).iter("{DAV:}response"):
        href = _text(antwort, "D:href")
        name = _text(antwort, ".//D:displayname")
        ist_kalender = antwort.find(".//D:resourcetype/C:calendar", NS) is not None
        if ist_kalender and name and href:
            ergebnis.append({"name": name, "url": urljoin(home_url, href)})
    return ergebnis


# -------------------------------------------------------------------- Cache --

def _konto_kennung(benutzer: str) -> str:
    return hashlib.sha256(benutzer.lower().encode("utf-8")).hexdigest()[:16]


def cache_laden(benutzer: str) -> tuple[list[dict], datetime] | None:
    try:
        daten = json.loads(CACHE.read_text(encoding="utf-8"))
        if daten.get("konto") != _konto_kennung(benutzer):
            return None
        erstellt = datetime.fromisoformat(daten["erstellt"])
        alter = datetime.now(timezone.utc) - erstellt
        if not timedelta(0) <= alter <= CACHE_MAX_ALTER:
            return None
        kalender = [{"name": str(k["name"]), "url": str(k["url"])}
                    for k in daten["kalender"]]
        if not kalender or not all(_url_erlaubt(k["url"]) for k in kalender):
            return None
        return kalender, erstellt
    except Exception:
        return None


def _json_600_schreiben(pfad: Path, daten: dict) -> None:
    """Schreibt atomar mit Rechten 600; Fehler werden ignoriert (nur Cache)."""
    try:
        _json_atom(pfad, daten)
    except OSError:
        pass  # ohne Cache geht es auch, nur langsamer


def cache_speichern(benutzer: str, kalender: list[dict]) -> None:
    """Speichert nur Kalendernamen und -adressen, nie Zugangsdaten."""
    _json_600_schreiben(CACHE, {"konto": _konto_kennung(benutzer),
                                "erstellt": datetime.now(timezone.utc).isoformat(),
                                "kalender": kalender})


def ids_laden(benutzer: str) -> dict[str, dict]:
    try:
        daten = json.loads(IDS.read_text(encoding="utf-8"))
        if daten.get("konto") != _konto_kennung(benutzer):
            return {}
        return {str(k): v for k, v in daten.get("ids", {}).items()
                if isinstance(v, dict) and _url_erlaubt(str(v.get("href", "")))}
    except Exception:
        return {}


def ids_merken(benutzer: str, neu: dict[str, dict | None]) -> None:
    """Merkt sich je id Kalender und Adresse (None = vergessen)."""
    if not neu:
        return
    ids = ids_laden(benutzer)
    for uid, eintrag in neu.items():
        ids.pop(uid, None)  # neu einsortieren = zuletzt gesehen
        if eintrag is not None:
            ids[uid] = eintrag
    if len(ids) > IDS_MAX:
        ids = dict(list(ids.items())[-IDS_MAX:])
    _json_600_schreiben(IDS, {"konto": _konto_kennung(benutzer), "ids": ids})


def cache_loeschen() -> None:
    try:
        CACHE.unlink()
    except OSError:
        pass


def kalender_ermitteln(sitzung: Sitzung, benutzer: str,
                       frisch: bool = False) -> tuple[list[dict], datetime | None]:
    """(Kalenderliste, Zeitpunkt des Caches oder None wenn frisch geholt)."""
    if not frisch:
        gespeichert = cache_laden(benutzer)
        if gespeichert is not None:
            return gespeichert
    kalender = kalender_liste(sitzung, entdecken(sitzung))
    cache_speichern(benutzer, kalender)
    return kalender, None


# ---------------------------------------------------------------- iCalendar --

def _entfalten(text: str) -> list[str]:
    zeilen: list[list[str]] = []  # Stücke erst am Ende verbinden, sonst quadratische Laufzeit
    for roh in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        if roh.startswith((" ", "\t")) and zeilen:
            zeilen[-1].append(roh[1:])
        elif roh.strip():
            zeilen.append([roh])
    return ["".join(stuecke) for stuecke in zeilen]


def _zeile_zerlegen(zeile: str) -> tuple[str, dict[str, str], str] | None:
    """NAME;PARAM=WERT;...:WERT -> (NAME, {PARAM: WERT}, WERT).

    Doppelpunkte/Semikolons in Parameterwerten mit Anfuehrungszeichen
    (z. B. ALTREP="https://...") werden korrekt behandelt.
    """
    in_quote = False
    teile: list[str] = []
    stueck = ""
    for i, z in enumerate(zeile):
        if z == '"':
            in_quote = not in_quote
            stueck += z
        elif z == ";" and not in_quote:
            teile.append(stueck)
            stueck = ""
        elif z == ":" and not in_quote:
            teile.append(stueck)
            name = teile[0].upper()
            parameter: dict[str, str] = {}
            for p in teile[1:]:
                if "=" in p:
                    k, v = p.split("=", 1)
                    parameter[k.upper()] = v.strip('"')
            return name, parameter, zeile[i + 1:]
        else:
            stueck += z
    return None


def _text_dekodieren(wert: str) -> str:
    """Entfernt iCalendar-Escapes: \\, \\; \\n \\\\"""
    return re.sub(r"\\([\\,;nN])",
                  lambda m: "\n" if m.group(1) in "nN" else m.group(1), wert)


def _zeitpunkt(wert: str, parameter: dict[str, str]) -> tuple[datetime | date, bool]:
    """Gibt (Zeitpunkt in Europe/Berlin bzw. Datum, ganztaegig) zurueck."""
    wert = wert.strip()
    if parameter.get("VALUE", "").upper() == "DATE" or re.fullmatch(r"\d{8}", wert):
        return date(int(wert[0:4]), int(wert[4:6]), int(wert[6:8])), True
    tz, _ = _zone(wert, parameter)
    dt = datetime.strptime(wert.rstrip("Z"), "%Y%m%dT%H%M%S").replace(tzinfo=tz)
    return dt.astimezone(BERLIN), False


def _zone(wert: str, parameter: dict[str, str]):
    """(Zeitzone des Werts, unbekannte TZID oder None). Ohne Angabe gilt Berliner Zeit."""
    if wert.strip().endswith("Z"):
        return timezone.utc, None
    tzid = parameter.get("TZID", "").strip()
    if not tzid:
        return BERLIN, None
    try:
        return ZoneInfo(tzid), None
    except Exception:
        # Unbekannte oder Windows-TZID: als Berliner Zeit anzeigen und kennzeichnen.
        return BERLIN, tzid


def _dauer(wert: str) -> timedelta | None:
    m = re.fullmatch(r"([+-])?P(?:(\d+)W)?(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?)?",
                     wert.strip())
    if not m:
        return None
    vz, w, d, h, mi, s = m.groups()
    td = timedelta(weeks=int(w or 0), days=int(d or 0), hours=int(h or 0),
                   minutes=int(mi or 0), seconds=int(s or 0))
    return -td if vz == "-" else td


def _lesbar(beginn: datetime | date, ende: datetime | date | None, ganz: bool) -> dict:
    """Menschenlesbare Zusatzfelder (uhrzeit, wochentag, ende_inklusiv)."""
    tag = beginn.date() if isinstance(beginn, datetime) else beginn
    felder: dict = {"wochentag": WOCHENTAGE[tag.weekday()]}
    if ganz:
        if isinstance(ende, datetime):
            ende = ende.date()
        letzter = max(tag, ende - timedelta(days=1)) if ende is not None else tag
        felder["ende_inklusiv"] = letzter.isoformat()
        felder["uhrzeit"] = ("ganztägig" if letzter == tag else
                             f"ganztägig ({tag:%d.%m.}–{letzter:%d.%m.})")
        return felder
    von = beginn.strftime("%H:%M")
    if not isinstance(ende, datetime):
        felder["uhrzeit"] = von
    elif ende.date() == tag:
        felder["uhrzeit"] = f"{von}–{ende:%H:%M}"
    elif ende.date() == tag + timedelta(days=1) and ende.time() == time.min:
        felder["uhrzeit"] = f"{von}–24:00"
    else:
        felder["uhrzeit"] = f"{tag:%d.%m.} {von} – {ende:%d.%m. %H:%M}"
    return felder


def _sortierschluessel(termin: dict) -> datetime:
    wert = termin["start"]
    if termin["ganztaegig"]:
        return datetime.combine(date.fromisoformat(wert), time.min, BERLIN)
    return datetime.fromisoformat(wert)


def _termine_auswerten(wurzel, kalendername: str) -> tuple[list[dict], int]:
    """Liefert (Termine, Anzahl nicht lesbarer Termine) aus einer REPORT-Antwort."""
    ergebnisse: list[dict] = []
    defekt = 0
    for knoten in wurzel.iter("{urn:ietf:params:xml:ns:caldav}calendar-data"):
        termine, d = _ics_auswerten(knoten.text or "", kalendername)
        ergebnisse.extend(termine)
        defekt += d
    return ergebnisse, defekt


def _ics_auswerten(text: str, kalendername: str) -> tuple[list[dict], int]:
    """Liefert (Termine, Anzahl nicht lesbarer Termine) aus iCalendar-Text.

    Jeder begonnene Termin wird entweder geliefert oder als nicht lesbar gezählt."""
    ergebnisse: list[dict] = []
    defekt = 0
    props: dict | None = None
    stapel: list[str] = []  # Unterkomponenten im VEVENT (VALARM usw.)
    for zeile in _entfalten(text):
        teil = _zeile_zerlegen(zeile)
        if teil is None:
            continue
        name, param, wert = teil
        if name == "BEGIN":
            if wert.strip().upper() == "VEVENT":
                if props is not None:
                    defekt += 1  # voriger Termin ohne Ende
                props, stapel = {}, []
            elif props is not None:
                stapel.append(wert.strip().upper())
            continue
        if name == "END" and props is not None:
            if wert.strip().upper() == "VEVENT":
                try:
                    # Bei offener Unterkomponente (VALARM ohne Ende) können Angaben fehlen, etwa die Absage.
                    termin = None if stapel else _termin_bauen(props, kalendername)
                except Exception:  # Ein einzelner Termin darf nie die ganze Abfrage beenden.
                    termin = None
                if termin is not None:
                    ergebnisse.append(termin)
                else:
                    defekt += 1
                props = None
            elif stapel and stapel[-1] == wert.strip().upper():
                stapel.pop()  # Ein unpassendes END lässt die Unterkomponente offen, der Termin zählt dann als defekt.
            continue
        if props is None:
            continue
        if not stapel and name not in props:
            props[name] = (wert, param)
        elif stapel == ["VALARM"] and name == "TRIGGER":
            # Feldnamen aus dem Text sind immer groß geschrieben, dieser Schlüssel ist von außen nie belegbar.
            props.setdefault("_alarme", []).append((wert, param))
    if props is not None:
        defekt += 1  # Text endet mitten im Termin
    return ergebnisse, defekt


def _termin_bauen(props: dict, kalendername: str) -> dict | None:
    if "DTSTART" not in props:
        return None
    beginn, ganz = _zeitpunkt(*props["DTSTART"])
    ende: datetime | date | None = None
    dauer_info = None
    if "DTEND" in props:
        ende, _ = _zeitpunkt(*props["DTEND"])
    elif "DURATION" in props:
        wert = props["DURATION"][0]
        dauer = _dauer(wert)
        if dauer is not None:
            if isinstance(beginn, datetime):
                # Kalendertage in der Zeitzone von DTSTART (bei UTC genau 24 Stunden),
                # dann tatsächlich verstrichene Stunden.
                zone, _ = _zone(*props["DTSTART"])
                tage = _dauer(wert.partition("T")[0]) or timedelta()
                ende = _nach_dauer(beginn.astimezone(zone) + tage, dauer - tage)
                dauer_info = (zone, tage, dauer - tage)
            else:
                ende = beginn + dauer
    termin = {
        "kalender": kalendername,
        "titel": _text_dekodieren(props.get("SUMMARY", ("", {}))[0]),
        "ort": _text_dekodieren(props.get("LOCATION", ("", {}))[0]),
        "ganztaegig": ganz,
        "start": beginn.isoformat(),
        # Bei ganztaegigen Terminen ist "ende" nach RFC 5545 EXKLUSIV
        # (eintaegiger Termin am 17.12. -> ende 2026-12-18); siehe ende_inklusiv.
        "ende": ende.isoformat() if ende is not None else None,
    }
    termin.update(_lesbar(beginn, ende, ganz))
    unbekannt = sorted({z for f in ("DTSTART", "DTEND") if f in props for z in [_zone(*props[f])[1]] if z})
    if unbekannt and not ganz:
        termin["zeitzone_unbekannt"] = ", ".join(unbekannt)
        termin["hinweis_zeitzone"] = "Zeitzone unbekannt, Uhrzeit als Berliner Zeit angenommen. In der Kalender-App prüfen."
    status = props.get("STATUS", ("", {}))[0].strip().upper()
    if status == "CANCELLED":
        termin["abgesagt"] = True
    if "RRULE" in props:
        # Server hat die Serie nicht expandiert: "start" ist der Serienbeginn,
        # nicht das Datum im abgefragten Zeitraum.
        termin["serie_nicht_expandiert"] = True
    minuten = []
    for wert, param in props.get("_alarme", []):
        if (param.get("VALUE", "").upper() == "DATE-TIME"
                or param.get("RELATED", "START").upper() != "START"):
            continue  # nur "x Minuten vor Beginn" auswerten
        try:
            td = _dauer(wert)
        except OverflowError:
            continue  # unsinnige Erinnerung, der Termin selbst bleibt lesbar
        if td is not None and td <= timedelta(0):
            minuten.append(int(-td.total_seconds() // 60))
    if minuten:
        termin["erinnerungen_min"] = sorted(set(minuten))
    if "RECURRENCE-ID" in props:
        termin["serie"] = True  # Einzeltermin einer Serie
    uid_roh = props.get("UID", ("", {}))[0]
    uid = uid_roh.strip()
    if uid and uid == uid_roh:
        termin["id"] = uid
    elif uid:
        # Leerraum am Rand: Zwei verschiedene UIDs sähen sonst gleich aus. Nicht änderbar.
        termin["hinweis_id"] = "Kennung mit Leerzeichen am Rand. Ändern oder Löschen nur in der Kalender-App."
    termin["_schluessel"] = (uid_roh, termin["start"]) if uid else None
    if dauer_info is not None:
        termin["_dauer"] = dauer_info
    termin["_notiz"] = _text_dekodieren(props.get("DESCRIPTION", ("", {}))[0])
    return termin


def _ohne_intern(termin: dict) -> dict:
    for k in ("_schluessel", "_dauer", "_notiz"):
        termin.pop(k, None)
    return termin


# ------------------------------------------------------------------ Abfrage --

def _zeitraum(tag: date, tage: int) -> tuple[datetime, datetime]:
    # Grenzen in Ortszeit bilden, dann nach UTC (korrekt ueber Zeitumstellung)
    start = datetime.combine(tag, time.min, BERLIN)
    ende = datetime.combine(tag + timedelta(days=tage), time.min, BERLIN)
    return start.astimezone(timezone.utc), ende.astimezone(timezone.utc)


def _abfrage_koerper(tag: date, tage: int) -> bytes:
    start, ende = _zeitraum(tag, tage)
    fmt = "%Y%m%dT%H%M%SZ"
    von, bis = start.strftime(fmt), ende.strftime(fmt)
    return (
        '<?xml version="1.0" encoding="utf-8"?>'
        '<C:calendar-query xmlns:D="DAV:" xmlns:C="urn:ietf:params:xml:ns:caldav">'
        '<D:prop><C:calendar-data>'
        f'<C:expand start="{von}" end="{bis}"/>'
        '</C:calendar-data></D:prop>'
        '<C:filter><C:comp-filter name="VCALENDAR"><C:comp-filter name="VEVENT">'
        f'<C:time-range start="{von}" end="{bis}"/>'
        '</C:comp-filter></C:comp-filter></C:filter></C:calendar-query>'
    ).encode("utf-8")


def _auswaehlen(kalender: list[dict], wunsch: set[str]) -> tuple[list[dict], list[str]]:
    """(abzufragende Kalender, gewuenschte aber nicht gefundene Namen)."""
    auswahl = [k for k in kalender if k["name"] in wunsch]
    fehlend = sorted(wunsch - {k["name"] for k in auswahl})
    return auswahl, fehlend


def _antworten(daten: bytes, basis_url: str):
    """Liefert (Termin-URL, ETag, iCalendar-Text) je Antwort mit Kalenderdaten."""
    for antwort in _xml(daten).iter("{DAV:}response"):
        href = _text(antwort, "D:href")
        ics = _text(antwort, ".//C:calendar-data")
        if href and ics:
            yield urljoin(basis_url, href), _text(antwort, ".//D:getetag"), ics


def _termin_url(basis, url):
    """Nur direkte Ressourcen desselben Kalenders, auch bei alten Cache-Einträgen."""
    a, b = urlparse(basis), urlparse(url)
    ordner, _, name = b.path.rpartition("/")
    return (_url_erlaubt(url) and a.hostname == b.hostname and (a.port or 443) == (b.port or 443)
            and ordner == a.path.rstrip("/") and name.endswith(".ics")
            and "/" not in unquote(name) and not (b.params or b.query or b.fragment or b.username))


def _eindeutiger_termin(daten, basis, uid):
    treffer = []
    for url, etag, ics in _antworten(daten, basis):
        # Auch VALARM kann eine eigene UID haben. Nur VEVENT entscheidet.
        termine, _ = _ics_auswerten(ics, "")
        if any(t.get("id") == uid for t in termine):
            if not _termin_url(basis, url) or treffer:
                raise Fehler("Terminadresse ist fremd oder mehrdeutig.", "konflikt")
            treffer.append((url, etag, ics))
    return treffer[0] if treffer else None


def _abrufen(sitzung: Sitzung, auswahl: list[dict],
             koerper: bytes) -> tuple[list[dict], int, dict[str, dict]]:
    """Fragt alle Kalender ab und fasst doppelte Termine zusammen.

    Liefert (Termine, Anzahl defekter Termine, {id: {kalender, href}})."""
    termine: list[dict] = []
    gesehen: dict[tuple, dict] = {}
    defekt_gesamt = 0
    adressen: dict[str, dict] = {}
    for k in auswahl:
        # REPORT je Kalender (Wiederholungen expandiert der Server)
        _, _, daten = sitzung.anfrage("REPORT", k["url"], koerper, tiefe="1")
        _multistatus_pruefen(daten)
        gefunden: list[dict] = []
        for url, _, ics in _antworten(daten, k["url"]):
            teil, defekt = _ics_auswerten(ics, k["name"])
            defekt_gesamt += defekt
            for t in teil:
                if t.get("id"):
                    adressen[t["id"]] = {"kalender": k["name"], "href": url}
            gefunden.extend(teil)
        for t in gefunden:
            schluessel = t.pop("_schluessel")
            _ohne_intern(t)
            if schluessel is not None and schluessel in gesehen:
                erster = gesehen[schluessel]
                if t["kalender"] != erster["kalender"]:
                    auch = erster.setdefault("auch_in", [])
                    if t["kalender"] not in auch:
                        auch.append(t["kalender"])
                continue
            if schluessel is not None:
                gesehen[schluessel] = t
            termine.append(t)
    termine.sort(key=_sortierschluessel)
    return termine, defekt_gesamt, adressen


def _datum_lesen(text: str) -> date:
    eingabe = text.strip().lower()
    if eingabe in RELATIVE_TAGE:
        return datetime.now(BERLIN).date() + timedelta(days=RELATIVE_TAGE[eingabe])
    try:
        return date.fromisoformat(eingabe)
    except ValueError:
        raise Fehler(f"Ungueltiges Datum '{text}', erwartet YYYY-MM-DD, "
                     "heute, morgen, uebermorgen oder gestern.", "aufruf") from None


# ------------------------------------------------- Aendern / Verschieben / Loeschen --

def _termin_finden(sitzung: Sitzung, benutzer: str, kalender: dict,
                   uid: str) -> tuple[str, str, str]:
    """Liefert (Termin-URL, ETag, iCalendar-Text) des Termins mit genau dieser id.

    iCloud lehnt die Suche per UID-Filter (text-match) mit HTTP 412 ab.
    Deshalb in drei Stufen, die iCloud unterstuetzt:
      1. gemerkte Adresse aus ids.json (von "termine"/"anlegen")
      2. uebliche Adresse <id>.ics (Apple und dieses Script legen so an)
      beide zusammen in einem calendar-multiget,
      3. Zeitraum-Abfrage heute -365 bis +730 Tage und UID vergleichen.
    """
    basis = kalender["url"].rstrip("/") + "/"
    kandidaten: list[str] = []
    eintrag = ids_laden(benutzer).get(uid)
    if (eintrag and eintrag.get("kalender") == kalender["name"]
            and _termin_url(basis, eintrag["href"])):
        kandidaten.append(eintrag["href"])
    direkt = urljoin(basis, quote(uid, safe="@-_.") + ".ics")
    if direkt not in kandidaten:
        kandidaten.append(direkt)

    treffer = _multiget_suchen(sitzung, kalender, kandidaten, uid)
    if treffer is None:
        treffer = _zeitraum_suchen(sitzung, kalender, uid)
    if treffer is None:
        raise Fehler(f"Termin mit id '{uid}' in '{kalender['name']}' nicht gefunden.",
                     "nicht_gefunden")
    url, etag, ics = treffer
    if not _starker_etag(etag):
        raise Fehler("iCloud liefert keinen eindeutigen starken ETag; Aenderung waere unsicher.", "server")
    ids_merken(benutzer, {uid: {"kalender": kalender["name"], "href": url}})
    return url, etag, ics


def _multiget_suchen(sitzung: Sitzung, kalender: dict, kandidaten: list[str],
                     uid: str) -> tuple[str, str, str] | None:
    hrefs = "".join(f"<D:href>{xml_escape(urlparse(u).path)}</D:href>"
                    for u in kandidaten)
    koerper = (
        '<?xml version="1.0" encoding="utf-8"?>'
        '<C:calendar-multiget xmlns:D="DAV:" xmlns:C="urn:ietf:params:xml:ns:caldav">'
        '<D:prop><D:getetag/><C:calendar-data/></D:prop>'
        f'{hrefs}</C:calendar-multiget>'
    ).encode("utf-8")
    try:
        _, _, daten = sitzung.anfrage("REPORT", kalender["url"], koerper, tiefe="1")
    except Fehler as e:
        if e.code in (400, 403, 404, 412, 415, 422, 501):
            return None  # naechste Suchstufe versuchen
        raise
    _multistatus_pruefen(daten, fehlend_ok=True)
    return _eindeutiger_termin(daten, kalender["url"], uid)


def _zeitraum_suchen(sitzung: Sitzung, kalender: dict,
                     uid: str) -> tuple[str, str, str] | None:
    heute = datetime.now(BERLIN).date()
    start, ende = _zeitraum(heute - timedelta(days=SUCHE_TAGE_ZURUECK),
                            SUCHE_TAGE_ZURUECK + SUCHE_TAGE_VOR)
    fmt = "%Y%m%dT%H%M%SZ"
    koerper = (
        '<?xml version="1.0" encoding="utf-8"?>'
        '<C:calendar-query xmlns:D="DAV:" xmlns:C="urn:ietf:params:xml:ns:caldav">'
        '<D:prop><D:getetag/><C:calendar-data/></D:prop>'
        '<C:filter><C:comp-filter name="VCALENDAR"><C:comp-filter name="VEVENT">'
        f'<C:time-range start="{start.strftime(fmt)}" end="{ende.strftime(fmt)}"/>'
        '</C:comp-filter></C:comp-filter></C:filter></C:calendar-query>'
    ).encode("utf-8")
    _, _, daten = sitzung.anfrage("REPORT", kalender["url"], koerper, tiefe="1")
    _multistatus_pruefen(daten)
    return _eindeutiger_termin(daten, kalender["url"], uid)


def _aenderbar_pruefen(ics: str) -> None:
    stapel = []
    termine = uids = 0
    for zeile in _entfalten(ics):
        teil = _zeile_zerlegen(zeile)
        if not teil:
            raise Fehler("Unlesbare Kalenderzeile.", "nicht_erlaubt")
        name, param, wert = teil
        art = wert.strip().upper()
        if name == "BEGIN":
            if stapel == ["VCALENDAR"] and art not in ("VEVENT", "VTIMEZONE"):
                raise Fehler("Weitere Komponente im Kalenderobjekt.", "nicht_erlaubt")
            if art == "VEVENT":
                if stapel != ["VCALENDAR"]:
                    raise Fehler("Unerwartete Verschachtelung.", "nicht_erlaubt")
                termine += 1
            stapel.append(art)
        elif name == "END":
            if not stapel or stapel.pop() != art:
                raise Fehler("Kalenderobjekt nicht eindeutig.", "nicht_erlaubt")
        elif name in ("ORGANIZER", "ATTENDEE"):
            raise Fehler("Einladung mit Teilnehmern: Aendern/Loeschen nur in der "
                         "Kalender-App (sonst gehen Nachrichten an Teilnehmer).",
                         "nicht_erlaubt")
        elif name in ("RRULE", "RDATE", "RECURRENCE-ID"):
            # Regeln der Zeitzone machen den Termin nicht zur Serie.
            if stapel[:2] != ["VCALENDAR", "VTIMEZONE"]:
                raise Fehler("Serientermin: Aendern/Loeschen nur in der Kalender-App.",
                             "nicht_erlaubt")
        elif stapel == ["VCALENDAR", "VEVENT"]:
            if name == "UID":
                uids += 1
            if name in ("DTSTART", "DTEND") and "TZID" in param:
                try:
                    ZoneInfo(param["TZID"])
                except (KeyError, ValueError):
                    raise Fehler("Unbekannte Zeitzone. Bitte Kalender-App verwenden.",
                                 "nicht_erlaubt") from None
    if stapel or termine != 1 or uids != 1:
        raise Fehler("Genau ein Einzeltermin mit einer UID erforderlich.", "nicht_erlaubt")


def _ics_umschreiben(ics: str, entfernen: set[str], neu: list[str]) -> str:
    """Entfernt Eigenschaften des VEVENT (nicht aus VALARM usw.) und haengt
    neue Zeilen vor der ersten Unterkomponente an. Alles andere (Erinnerungen, Notizen, Anhaenge) bleibt."""
    ausgabe: list[str] = []
    im_termin, tiefe = False, 0
    for zeile in _entfalten(ics):
        teil = _zeile_zerlegen(zeile)
        name, wert = (teil[0], teil[2].strip().upper()) if teil else ("", "")
        if name == "BEGIN" and wert == "VEVENT" and not im_termin:
            im_termin, tiefe = True, 0
        elif im_termin and name == "BEGIN":
            if tiefe == 0 and neu:
                ausgabe.extend(neu)
                neu = []
            tiefe += 1
        elif im_termin and name == "END" and tiefe > 0:
            tiefe -= 1
        elif im_termin and name == "END" and wert == "VEVENT":
            ausgabe.extend(neu)
            im_termin = False
        elif im_termin and tiefe == 0 and name in entfernen:
            continue
        ausgabe.append(zeile)
    return "\r\n".join(_falten(z) for z in ausgabe) + "\r\n"


def _ortszeit(tag, uhr):
    zeit = datetime.combine(tag, uhr, BERLIN)
    if zeit.replace(fold=0).utcoffset() != zeit.replace(fold=1).utcoffset():
        raise Fehler("Uhrzeit fehlt oder ist doppelt wegen der Zeitumstellung.", "aufruf")
    return zeit


def _nach_dauer(beginn, dauer):
    # Minuten sind verstrichene Zeit, auch über die Zeitumstellung hinweg.
    return (beginn.astimezone(timezone.utc) + dauer).astimezone(BERLIN)


def _neue_zeit(alt: dict, args, dauer_info=None) -> tuple[datetime | date, datetime | date | None, bool] | None:
    """Berechnet neuen Beginn/Ende aus den Argumenten; None = Zeit unveraendert.

    dauer_info: (Zone, ganze Tage, Rest) aus einer DURATION. Ganze Tage zaehlen am neuen
    Beginn als Kalendertage in dieser Zone, wie beim Lesen."""
    if not any([args.datum, args.von, args.bis, args.dauer is not None,
                args.tage is not None, args.ganztaegig]):
        return None
    alt_ganz = alt["ganztaegig"]
    if alt_ganz:
        alt_beginn: datetime | date = date.fromisoformat(alt["start"])
        alt_tage = max(1, (date.fromisoformat(alt["ende"]) - alt_beginn).days) \
            if alt["ende"] else 1
        alt_dauer = timedelta(minutes=60)
    else:
        alt_beginn = datetime.fromisoformat(alt["start"])
        alt_tage = 1
        alt_dauer = (datetime.fromisoformat(alt["ende"]) - alt_beginn) \
            if alt["ende"] else timedelta(minutes=60)
    tag = _datum_lesen(args.datum) if args.datum else (
        alt_beginn if alt_ganz else alt_beginn.date())
    if args.datum and tag < datetime.now(BERLIN).date():
        raise Fehler(f"Datum {tag.isoformat()} liegt in der Vergangenheit.", "aufruf")
    if args.bis and args.dauer is not None:
        raise Fehler("Bitte nur --bis ODER --dauer angeben.", "aufruf")

    if args.ganztaegig and args.von:
        raise Fehler("--ganztaegig und --von widersprechen sich.", "aufruf")
    if args.ganztaegig or (alt_ganz and not args.von):
        if args.bis or args.dauer is not None:
            raise Fehler("--bis/--dauer gelten nicht fuer ganztaegige Termine; "
                         "fuer eine Uhrzeit --von angeben.", "aufruf")
        tage = args.tage if args.tage is not None else alt_tage
        if not 1 <= tage <= 14:
            raise Fehler("--tage muss zwischen 1 und 14 liegen.", "aufruf")
        if alt_ganz and not alt["ende"] and args.tage is None:
            return tag, None, True  # ganztaegig ohne Ende bleibt ohne Ende (RFC 5545: ein Tag)
        return tag, tag + timedelta(days=tage), True

    if args.tage is not None:
        raise Fehler("--tage gilt nur fuer ganztaegige Termine.", "aufruf")
    von = _uhrzeit_lesen(args.von, "--von") if args.von else alt_beginn.timetz().replace(tzinfo=None)
    beginn = _ortszeit(tag, von)
    if args.bis:
        ende = _ortszeit(tag, _uhrzeit_lesen(args.bis, "--bis"))
        if ende <= beginn:
            raise Fehler("--bis liegt nicht nach dem Beginn. Fuer Termine ueber "
                         "Mitternacht --dauer verwenden.", "aufruf")
    elif args.dauer is not None:
        if not 1 <= args.dauer <= 7 * 1440:
            raise Fehler("--dauer muss zwischen 1 und 10080 Minuten liegen.", "aufruf")
        ende = _nach_dauer(beginn, timedelta(minutes=args.dauer))
    elif not alt_ganz and not alt["ende"]:
        ende = None  # Termin ohne Ende bleibt ohne Ende (RFC 5545: Dauer null)
    elif dauer_info is not None:
        zone, tage, rest = dauer_info
        ende = _nach_dauer(beginn.astimezone(zone) + tage, rest)  # Kalendertage, dann Stunden
    else:
        ende = _nach_dauer(beginn, alt_dauer)  # Dauer beibehalten
    return beginn, ende, False


def _zeit_zeilen(beginn: datetime | date, ende: datetime | date | None, ganz: bool) -> list[str]:
    if ganz:
        return [f"DTSTART;VALUE=DATE:{beginn:%Y%m%d}"] + (
            [f"DTEND;VALUE=DATE:{ende:%Y%m%d}"] if ende is not None else [])
    utc = "%Y%m%dT%H%M%SZ"
    zeilen = [f"DTSTART:{beginn.astimezone(timezone.utc).strftime(utc)}"]
    if ende is not None:
        zeilen.append(f"DTEND:{ende.astimezone(timezone.utc).strftime(utc)}")
    return zeilen


def _nur_ein_termin(ics: str, kal: str) -> dict:
    termine, _ = _ics_auswerten(ics, kal)
    if len(termine) != 1:
        raise Fehler("Termin ist nicht lesbar.", "server")
    return _ohne_intern(termine[0])


def _schreiben(sitzung, methode, url, koerper=None, *, kopf):
    """Auch nach einem Wiederholungsversuch ist nur eine eindeutige Bestätigung gültig."""
    status, _, _ = sitzung.anfrage(methode, url, koerper, kopf=kopf)
    if status not in ((200, 201, 204) if methode == "PUT" else (200, 204)):
        raise Fehler(f"{methode} nicht eindeutig bestaetigt (HTTP {status}). "
                     "Vor jeder weiteren Aktion Kalender pruefen.", "konflikt")


def _schreibfehler(e: Fehler, kal: str) -> Fehler:
    if e.code == 412:
        return Fehler("Termin wurde zwischenzeitlich geaendert. Bitte neu lesen.",
                      "konflikt", None)
    if e.code == 403:
        return Fehler(f"Kalender '{kal}' ist schreibgeschuetzt oder der Zugang darf "
                      "nicht schreiben (HTTP 403).", "konfiguration", 403)
    return e


def _schreib_kalender_pruefen(name: str, feld: str) -> str:
    name = name.strip()
    if name not in SCHREIB_KALENDER:
        raise Fehler(f"{feld}: In '{name}' darf nicht geschrieben werden. Erlaubt: "
                     + ", ".join(sorted(SCHREIB_KALENDER)), "aufruf")
    return name


def _aendern(sitzung: Sitzung, benutzer: str, args) -> dict:
    kal = _schreib_kalender_pruefen(args.kalender, "--kalender")
    ziel = _schreib_kalender_pruefen(args.in_kalender, "--in-kalender") \
        if args.in_kalender else kal
    if args.titel is not None and not args.titel.strip():
        raise Fehler("--titel darf nicht leer sein.", "aufruf")
    uid = args.id.strip()
    if not uid:
        raise Fehler("--id fehlt.", "aufruf")
    if ziel == kal and not any([
            args.titel is not None, args.ort is not None, args.notiz is not None,
            args.datum, args.von, args.bis, args.dauer is not None,
            args.tage is not None, args.ganztaegig]):
        raise Fehler("Keine Aenderung angegeben.", "aufruf")

    def aktion(auswahl: list[dict]) -> dict:
        nach_name = {k["name"]: k for k in auswahl}
        if ziel not in nach_name:
            raise Fehler(f"Kalender '{ziel}' nicht gefunden.", "konfiguration")
        url, etag, ics = _termin_finden(sitzung, benutzer, nach_name[kal], uid)
        _aenderbar_pruefen(ics)
        vorher = _nur_ein_termin(ics, kal)
        intern = _ics_auswerten(ics, kal)[0][0]

        entfernen = {"DTSTAMP", "LAST-MODIFIED", "SEQUENCE"}
        neu: list[str] = []
        for name, wert in (("SUMMARY", args.titel), ("LOCATION", args.ort),
                           ("DESCRIPTION", args.notiz)):
            if wert is not None:
                entfernen.add(name)
                if wert.strip():  # leerer Wert = Feld entfernen
                    neu.append(f"{name}:{_ics_escape(wert.strip())}")
        zeit = _neue_zeit(vorher, args, intern.get("_dauer"))
        if zeit is not None:
            entfernen |= {"DTSTART", "DTEND", "DURATION"}
            neu += _zeit_zeilen(*zeit)
        seq = re.search(r"^SEQUENCE:(\d+)", ics, re.M | re.I)
        jetzt = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        neu += [f"DTSTAMP:{jetzt}", f"LAST-MODIFIED:{jetzt}",
                f"SEQUENCE:{int(seq.group(1)) + 1 if seq else 1}"]
        neue_uid = uid
        neue_url = url
        if ziel != kal:
            # Anderer Kalender: als neuer Termin anlegen, dann Original loeschen
            # Gleiche Quelle und gleiches Ziel ergeben auch nach Abbruch dieselbe
            # Adresse. If-None-Match verhindert dann eine zweite Zielkopie.
            bindung = json.dumps([_konto_kennung(benutzer), kal, uid, ziel])
            neue_uid = str(uuid.uuid5(uuid.NAMESPACE_URL, bindung)).upper()
            entfernen.add("UID")
            neu.insert(0, f"UID:{neue_uid}")
        neues_ics = _ics_umschreiben(ics, entfernen, neu)
        nachher = _nur_ein_termin(neues_ics, ziel)
        ergebnis = {"vorher": vorher, "nachher": nachher}
        if args.notiz is not None:
            # Die Notiz steht nicht in vorher/nachher. Bei einer Aenderung zeigen, was ersetzt wird.
            ergebnis["notiz"] = {"vorher": intern.get("_notiz") or None, "nachher": args.notiz.strip() or None}
        if args.probe:
            return {"probe": True, "geaendert": False, **ergebnis}

        try:
            if ziel == kal:
                _schreiben(sitzung, "PUT", url, neues_ics.encode("utf-8"), kopf={
                    "If-Match": etag, "Content-Type": "text/calendar; charset=utf-8"})
            else:
                basis = nach_name[ziel]["url"].rstrip("/") + "/"
                neue_url = urljoin(basis, f"{neue_uid}.ics")
                ids_merken(benutzer, {neue_uid: {"kalender": ziel, "href": neue_url}})
                _schreiben(sitzung, "PUT", neue_url,
                                neues_ics.encode("utf-8"), kopf={
                                    "If-None-Match": "*",
                                    "Content-Type": "text/calendar; charset=utf-8"})
        except Fehler as e:
            raise _schreibfehler(e, ziel) from None
        if ziel != kal:
            kopie = _multiget_suchen(sitzung, nach_name[ziel], [neue_url], neue_uid)
            if (not kopie or kopie[0] != neue_url or not kopie[1]
                    or _entfalten(kopie[2]) != _entfalten(neues_ics)):
                raise Fehler("Zielkopie fehlt oder weicht ab. Original bleibt erhalten. "
                             "Beide Kalender pruefen.", "konflikt")
            try:
                _schreiben(sitzung, "DELETE", url, kopf={"If-Match": etag})
            except Fehler as e:
                raise Fehler(f"Termin wurde nach '{ziel}' kopiert. "
                             f"Loeschstatus in '{kal}' ist unklar ({e}). "
                             "Beide Kalender pruefen. Nicht blind wiederholen.", "konflikt") from None
        if ziel != kal:
            ids_merken(benutzer, {uid: None})
        return {"geaendert": True, **ergebnis}

    wunsch = {kal, ziel}
    ergebnis = _schreibauswahl(sitzung, benutzer, wunsch, aktion)
    return {"ok": True, **ergebnis}


def _loeschen(sitzung: Sitzung, benutzer: str, args) -> dict:
    kal = _schreib_kalender_pruefen(args.kalender, "--kalender")
    uid = args.id.strip()
    if not uid:
        raise Fehler("--id fehlt.", "aufruf")

    def aktion(auswahl: list[dict]) -> dict:
        url, etag, ics = _termin_finden(sitzung, benutzer, auswahl[0], uid)
        _aenderbar_pruefen(ics)
        termin = _nur_ein_termin(ics, kal)
        if args.probe:
            return {"probe": True, "geloescht": False, "termin": termin}
        try:
            _schreiben(sitzung, "DELETE", url, kopf={"If-Match": etag})
        except Fehler as e:
            raise _schreibfehler(e, kal) from None
        ids_merken(benutzer, {uid: None})
        return {"geloescht": True, "termin": termin}

    ergebnis = _schreibauswahl(sitzung, benutzer, {kal}, aktion)
    return {"ok": True, **ergebnis}


# --------------------------------------------------------------------- main --

def _fehler_ausgeben(text: str, art: str) -> None:
    print(json.dumps({"ok": False, "fehlerart": art, "fehler": text}, ensure_ascii=False))


class _JsonParser(argparse.ArgumentParser):
    """Gibt auch Aufruffehler als JSON aus (fuer automatisierte Aufrufer)."""

    def error(self, message):
        _fehler_ausgeben(f"Aufruf ungueltig: {message}", "aufruf")
        sys.exit(2)


def _schreibauswahl(sitzung, benutzer, wunsch, aktion):
    # Keine Schreibaktion mit veralteter Namenszuordnung oder automatischer Wiederholung.
    kalender, _ = kalender_ermitteln(sitzung, benutzer, frisch=True)
    auswahl, fehlend = _auswaehlen(kalender, wunsch)
    if fehlend or len(auswahl) != len(wunsch) or len({k["url"] for k in auswahl}) != len(wunsch):
        raise Fehler("Kalender fehlt oder ist nicht eindeutig. Auswahl pruefen.", "konfiguration")
    return aktion(auswahl)


def _mit_kalendern(sitzung: Sitzung, benutzer: str, wunsch: set[str], aktion):
    """Fuehrt aktion(auswahl) aus und kuemmert sich um veraltete Cache-Eintraege.

    Liefert (ergebnis, auswahl, fehlend, quelle).
    """
    kalender, cache_zeit = kalender_ermitteln(sitzung, benutzer)
    auswahl, fehlend = _auswaehlen(kalender, wunsch)
    if cache_zeit is not None and (not auswahl or (
            fehlend and datetime.now(timezone.utc) - cache_zeit > CACHE_NEU_PRUEFEN_AB)):
        # Kalender evtl. neu angelegt/umbenannt: Liste frisch holen
        kalender, cache_zeit = kalender_ermitteln(sitzung, benutzer, frisch=True)
        auswahl, fehlend = _auswaehlen(kalender, wunsch)
    if not auswahl:
        raise Fehler("Keiner der angefragten Kalender gefunden: " + ", ".join(fehlend),
                     "konfiguration")
    try:
        ergebnis = aktion(auswahl)
    except Fehler as e:
        if cache_zeit is None or e.code not in (403, 404, 410):
            raise
        # Gespeicherte Adresse veraltet: einmal neu ermitteln und wiederholen
        cache_loeschen()
        kalender, cache_zeit = kalender_ermitteln(sitzung, benutzer, frisch=True)
        auswahl, fehlend = _auswaehlen(kalender, wunsch)
        if not auswahl:
            raise Fehler("Keiner der angefragten Kalender gefunden: " + ", ".join(fehlend),
                         "konfiguration") from None
        ergebnis = aktion(auswahl)
    return ergebnis, auswahl, fehlend, ("cache" if cache_zeit is not None else "frisch")


def _termine(sitzung: Sitzung, benutzer: str, args) -> dict:
    tag = _datum_lesen(args.datum)
    if args.kalender:
        angefragt = {x.strip() for x in args.kalender.split(",") if x.strip()}
    else:
        angefragt = set(ERLAUBTE_KALENDER)
    if args.tage is None:
        tage = VORSCHAU_TAGE.get(next(iter(angefragt)), 1) if len(angefragt) == 1 else 1
    else:
        tage = max(1, min(args.tage, 7))
    nicht_erlaubt = sorted(angefragt - ERLAUBTE_KALENDER)
    wunsch = angefragt & ERLAUBTE_KALENDER
    if not wunsch:
        raise Fehler("Keiner der angefragten Kalender ist erlaubt: "
                     + ", ".join(nicht_erlaubt), "aufruf")

    koerper = _abfrage_koerper(tag, tage)
    (termine, defekt, adressen), auswahl, fehlend, quelle = _mit_kalendern(
        sitzung, benutzer, wunsch, lambda auswahl: _abrufen(sitzung, auswahl, koerper))
    ids_merken(benutzer, adressen)

    ausgabe = {"ok": True, "datum": tag.isoformat(),
               "wochentag": WOCHENTAGE[tag.weekday()], "tage": tage,
               "kalender": [k["name"] for k in auswahl],
               "kalender_quelle": quelle,
               "termine": termine}
    if fehlend:
        ausgabe["kalender_fehlend"] = fehlend
    if nicht_erlaubt:
        ausgabe["kalender_nicht_erlaubt"] = nicht_erlaubt
    if defekt:
        ausgabe["termine_nicht_lesbar"] = defekt
    return ausgabe


# ------------------------------------------------------------------ Anlegen --

def _ics_escape(wert: str) -> str:
    return (wert.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,")
            .replace("\r\n", "\\n").replace("\n", "\\n").replace("\r", "\\n"))


def _falten(zeile: str) -> str:
    """Zeilen nach RFC 5545 bei 75 Byte umbrechen (UTF-8-sicher)."""
    teile: list[str] = []
    aktuell, laenge, grenze = "", 0, 75
    for z in zeile:
        n = len(z.encode("utf-8"))
        if laenge + n > grenze:
            teile.append(aktuell)
            aktuell, laenge, grenze = z, n, 74  # Folgezeilen beginnen mit Leerzeichen
        else:
            aktuell += z
            laenge += n
    teile.append(aktuell)
    return "\r\n ".join(teile)


def ics_bauen(uid: str, titel: str, beginn: datetime | date, ende: datetime | date,
              ganz: bool, ort: str = "", notiz: str = "",
              erinnerung_min: int | None = None) -> str:
    utc = "%Y%m%dT%H%M%SZ"
    jetzt = datetime.now(timezone.utc).strftime(utc)
    zeilen = ["BEGIN:VCALENDAR", "VERSION:2.0", f"PRODID:{PRODID}", "CALSCALE:GREGORIAN",
              "BEGIN:VEVENT", f"UID:{uid}", f"DTSTAMP:{jetzt}", f"CREATED:{jetzt}"]
    # Uhrzeiten in UTC: braucht keine VTIMEZONE, Apple zeigt Ortszeit an
    zeilen += _zeit_zeilen(beginn, ende, ganz)
    zeilen.append(f"SUMMARY:{_ics_escape(titel)}")
    if ort:
        zeilen.append(f"LOCATION:{_ics_escape(ort)}")
    if notiz:
        zeilen.append(f"DESCRIPTION:{_ics_escape(notiz)}")
    if erinnerung_min is not None:
        zeilen += ["BEGIN:VALARM", "ACTION:DISPLAY", f"DESCRIPTION:{_ics_escape(titel)}",
                   f"TRIGGER:-PT{erinnerung_min}M", "END:VALARM"]
    zeilen += ["END:VEVENT", "END:VCALENDAR"]
    return "\r\n".join(_falten(z) for z in zeilen) + "\r\n"


def _uhrzeit_lesen(text: str, feld: str) -> time:
    m = re.fullmatch(r"(\d{1,2})[:.](\d{2})", text.strip())
    if not m or int(m.group(1)) > 23 or int(m.group(2)) > 59:
        raise Fehler(f"Ungueltige Uhrzeit bei {feld}: '{text}', erwartet HH:MM.", "aufruf")
    return time(int(m.group(1)), int(m.group(2)))


def _doppelt_suchen(sitzung: Sitzung, kalender: dict, neu: dict,
                    tag: date, tage: int) -> dict | None:
    """Sucht einen bestehenden Termin mit gleichem Titel und gleichem Beginn."""
    _, _, daten = sitzung.anfrage("REPORT", kalender["url"],
                                  _abfrage_koerper(tag, tage), tiefe="1")
    _multistatus_pruefen(daten)
    vorhandene, defekt = _termine_auswerten(_xml(daten), kalender["name"])
    if defekt:
        raise Fehler("Im Zeitraum ist mindestens ein Termin nicht lesbar. Eine Dublette ist nicht "
                     "auszuschliessen. In der Kalender-App pruefen oder bewusst mit --trotzdem anlegen.",
                     "konflikt")
    titel = neu["titel"].strip().casefold()
    for t in vorhandene:
        _ohne_intern(t)
        if t["titel"].strip().casefold() != titel:
            continue
        if t["start"] == neu["start"]:
            return t
        if t.get("serie_nicht_expandiert"):
            raise Fehler("Eine gleichnamige Serie hat der Server nicht aufgeloest. Eine Dublette ist "
                         "nicht auszuschliessen. In der Kalender-App pruefen oder bewusst mit --trotzdem "
                         "anlegen.", "konflikt")
    return None


def _anlegen(sitzung: Sitzung, benutzer: str, args) -> dict:
    kal = args.kalender.strip()
    if kal not in SCHREIB_KALENDER:
        raise Fehler(f"In '{kal}' darf nicht angelegt werden. Erlaubt: "
                     + ", ".join(sorted(SCHREIB_KALENDER)), "aufruf")
    titel = args.titel.strip()
    if not titel:
        raise Fehler("--titel darf nicht leer sein.", "aufruf")
    tag = _datum_lesen(args.datum)
    if tag < datetime.now(BERLIN).date():
        raise Fehler(f"Datum {tag.isoformat()} liegt in der Vergangenheit.", "aufruf")
    if args.erinnerung is not None and not 0 <= args.erinnerung <= 10080:
        raise Fehler("--erinnerung muss zwischen 0 und 10080 Minuten liegen.", "aufruf")

    if args.von:
        if args.bis and args.dauer is not None:
            raise Fehler("Bitte nur --bis ODER --dauer angeben.", "aufruf")
        if args.tage is not None:
            raise Fehler("--tage gilt nur fuer ganztaegige Termine.", "aufruf")
        beginn = _ortszeit(tag, _uhrzeit_lesen(args.von, "--von"))
        if beginn.astimezone(timezone.utc) < datetime.now(timezone.utc):
            raise Fehler("Beginn liegt in der Vergangenheit.", "aufruf")
        if args.bis:
            ende = _ortszeit(tag, _uhrzeit_lesen(args.bis, "--bis"))
            if ende <= beginn:
                raise Fehler("--bis liegt nicht nach --von. Fuer Termine ueber "
                             "Mitternacht --dauer verwenden.", "aufruf")
        else:
            dauer = 60 if args.dauer is None else args.dauer
            if not 1 <= dauer <= 7 * 1440:
                raise Fehler("--dauer muss zwischen 1 und 10080 Minuten liegen.", "aufruf")
            ende = _nach_dauer(beginn, timedelta(minutes=dauer))
        ganz = False
        such_tage = (ende.astimezone(BERLIN).date() - tag).days + 1
    else:
        if args.bis or args.dauer is not None:
            raise Fehler("--bis/--dauer nur zusammen mit --von (sonst ganztaegig).", "aufruf")
        tage = 1 if args.tage is None else args.tage
        if not 1 <= tage <= 14:
            raise Fehler("--tage muss zwischen 1 und 14 liegen.", "aufruf")
        beginn, ende, ganz = tag, tag + timedelta(days=tage), True
        such_tage = tage

    uid = str(uuid.uuid4()).upper()
    ics = ics_bauen(uid, titel, beginn, ende, ganz, args.ort.strip(),
                    args.notiz.strip(), args.erinnerung)
    termin = _ohne_intern(_ics_auswerten(ics, kal)[0][0])

    if args.probe:
        return {"ok": True, "probe": True, "angelegt": False, "termin": termin}

    def aktion(auswahl: list[dict]) -> dict:
        k = auswahl[0]
        if not args.trotzdem:
            vorhanden = _doppelt_suchen(sitzung, k, termin, tag, min(such_tage, 14))
            if vorhanden is not None:
                return {"angelegt": False, "bereits_vorhanden": True, "termin": vorhanden}
        basis = k["url"] if k["url"].endswith("/") else k["url"] + "/"
        neue_url = urljoin(basis, f"{uid}.ics")
        try:
            _schreiben(sitzung, "PUT", neue_url, ics.encode("utf-8"),
                kopf={"If-None-Match": "*",
                      "Content-Type": "text/calendar; charset=utf-8"})
        except Fehler as e:
            if e.code == 403:
                raise Fehler(f"Kalender '{kal}' ist schreibgeschuetzt oder der Zugang "
                             "darf nicht schreiben (HTTP 403).", "konfiguration", 403) from None
            if e.code == 412:
                raise Fehler("Termin-Kennung existiert bereits (HTTP 412).", "server", 412) from None
            raise
        ids_merken(benutzer, {uid: {"kalender": kal, "href": neue_url}})
        return {"angelegt": True, "termin": termin}

    ergebnis = _schreibauswahl(sitzung, benutzer, {kal}, aktion)
    return {"ok": True, **ergebnis}


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    parser = _JsonParser(description="iCloud-Kalender (CalDAV)")
    parser.add_argument("--version", action="version", version=VERSION)
    sub = parser.add_subparsers(dest="befehl", required=True)
    sub.add_parser("verbindung", help="Verbindung testen und Kalenderliste neu holen")
    p_zug = sub.add_parser("zugang", help="Hochgeladene Zugangsdatei (ZIP oder JSON) übernehmen")
    p_zug.add_argument("--einlesen", metavar="DATEI", required=True)
    p_ein = sub.add_parser("einrichten", help="Kalenderauswahl abfragen, zeigen oder speichern")
    g_ein = p_ein.add_mutually_exclusive_group(required=True)
    g_ein.add_argument("--fragen", action="store_true")
    g_ein.add_argument("--zeigen", action="store_true")
    g_ein.add_argument("--speichern", metavar="DATEI")
    p_term = sub.add_parser("termine")
    p_term.add_argument("--datum", required=True,
                        help="YYYY-MM-DD oder heute/morgen/uebermorgen/gestern "
                             "(Europe/Berlin)")
    p_term.add_argument("--tage", type=int, default=None,
                        help="Anzahl Tage ab --datum (1-7, Standard 1 oder vorschau_tage)")
    p_term.add_argument("--kalender", default="",
                        help="Kommaliste als Filter, z. B. 'Privat,Familie'")
    p_neu = sub.add_parser("anlegen", help="Neuen Termin anlegen")
    p_neu.add_argument("--kalender", required=True, help="ein Kalender aus \"schreiben\"")
    p_neu.add_argument("--titel", required=True)
    p_neu.add_argument("--datum", required=True,
                       help="YYYY-MM-DD oder heute/morgen/uebermorgen")
    p_neu.add_argument("--von", default="", help="HH:MM; ohne --von ganztaegig")
    p_neu.add_argument("--bis", default="", help="HH:MM am selben Tag")
    p_neu.add_argument("--dauer", type=int, default=None,
                       help="Dauer in Minuten (statt --bis, Standard 60)")
    p_neu.add_argument("--tage", type=int, default=None,
                       help="nur ganztaegig: Anzahl Tage (1-14, Standard 1)")
    p_neu.add_argument("--ort", default="")
    p_neu.add_argument("--notiz", default="")
    p_neu.add_argument("--erinnerung", type=int, default=None,
                       help="Erinnerung in Minuten vor Beginn")
    p_neu.add_argument("--probe", action="store_true",
                       help="nur pruefen und anzeigen, nichts anlegen")
    p_neu.add_argument("--trotzdem", action="store_true",
                       help="auch anlegen, wenn ein gleicher Termin schon existiert")
    for befehl, alias in (("aendern", ["verschieben", "ändern"]),):
        p_aend = sub.add_parser(befehl, aliases=alias,
                                help="Termin aendern/verschieben (Einzeltermine ohne Teilnehmer)")
        p_aend.add_argument("--kalender", required=True, help="Kalender, in dem der Termin liegt")
        p_aend.add_argument("--id", required=True, help="id aus der Ausgabe von 'termine'")
        p_aend.add_argument("--titel", default=None)
        p_aend.add_argument("--datum", default="", help="neues Datum (YYYY-MM-DD/heute/morgen)")
        p_aend.add_argument("--von", default="", help="neue Beginnzeit HH:MM")
        p_aend.add_argument("--bis", default="", help="neue Endzeit HH:MM")
        p_aend.add_argument("--dauer", type=int, default=None, help="neue Dauer in Minuten")
        p_aend.add_argument("--tage", type=int, default=None, help="ganztaegig: Anzahl Tage")
        p_aend.add_argument("--ganztaegig", action="store_true", help="in ganztaegig umwandeln")
        p_aend.add_argument("--ort", default=None, help="neuer Ort ('' = entfernen)")
        p_aend.add_argument("--notiz", default=None, help="neue Notiz ('' = entfernen)")
        p_aend.add_argument("--in-kalender", dest="in_kalender", default="",
                            help="in anderen Kalender verschieben")
        p_aend.add_argument("--probe", action="store_true",
                            help="nur vorher/nachher anzeigen, nichts aendern")
    p_del = sub.add_parser("loeschen", aliases=["löschen"],
                           help="Termin loeschen (Einzeltermine ohne Teilnehmer)")
    p_del.add_argument("--kalender", required=True)
    p_del.add_argument("--id", required=True, help="id aus der Ausgabe von 'termine'")
    p_del.add_argument("--probe", action="store_true", help="nur anzeigen, nichts loeschen")
    args = parser.parse_args()
    befehl = {"verschieben": "aendern", "ändern": "aendern",
              "löschen": "loeschen"}.get(args.befehl, args.befehl)
    try:
        if befehl == "zugang":
            print(json.dumps(_zugang_einlesen(args.einlesen), ensure_ascii=False))
            return 0
        if BERLIN is None:
            raise Fehler("Zeitzone Europe/Berlin nicht verfuegbar "
                         "(Python >= 3.9 und Paket 'tzdata' erforderlich).", "konfiguration")
        eingerichtet = einstellungen_laden() if befehl != "einrichten" else _einstellungen_tolerant()
        if not eingerichtet and befehl not in ("verbindung", "einrichten"):
            raise Fehler("Noch keine Kalender ausgewaehlt. Zuerst 'verbindung', dann "
                         "'einrichten --fragen' und 'einrichten --speichern'.", "konfiguration")
        if getattr(args, "datum", ""):
            _datum_lesen(args.datum)  # Aufruffehler vor jedem Netzzugriff melden
        benutzer, kennwort = zugang_laden()
        sitzung = Sitzung(benutzer, kennwort)

        if befehl == "einrichten":
            print(json.dumps(_einrichten(benutzer, args), ensure_ascii=False))
            return 0

        if befehl == "verbindung":
            kalender, _ = kalender_ermitteln(sitzung, benutzer, frisch=True)
            erlaubt = [k for k in kalender if k["name"] in ERLAUBTE_KALENDER]
            print(json.dumps({
                "ok": True,
                "eingerichtet": eingerichtet,
                "zugang": zugang_art(),
                "zugang_verschluesselt": ZUGANG_VERSCHLUESSELT,
                "kalender_gesamt": [k["name"] for k in kalender],
                "kalender_erlaubt": [k["name"] for k in erlaubt],
                "kalender_schreiben": sorted(SCHREIB_KALENDER & {k["name"] for k in erlaubt}),
                "kalender_fehlend": sorted(ERLAUBTE_KALENDER - {k["name"] for k in erlaubt}),
            }, ensure_ascii=False))
            return 0

        aktionen = {"anlegen": _anlegen, "aendern": _aendern, "loeschen": _loeschen}
        if befehl in aktionen:
            print(json.dumps(aktionen[befehl](sitzung, benutzer, args), ensure_ascii=False))
            return 0

        print(json.dumps(_termine(sitzung, benutzer, args), ensure_ascii=False))
        return 0
    except Fehler as e:
        _fehler_ausgeben(str(e), e.art)
        return 1
    except Exception as e:  # nie Traceback (koennte Interna enthalten)
        _fehler_ausgeben(f"Unerwarteter Fehler ({type(e).__name__}).", "intern")
        return 1


if __name__ == "__main__":
    sys.exit(main())
