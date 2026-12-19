#!/usr/bin/env python3
"""CalDAV-Fassung des Kalenderprogramms für andere Anbieter, etwa IONOS.

Liegt neben einer unveränderten icloud_kalender.py und ersetzt nur, was dort fest auf iCloud steht:
den Server, das Kennwortformat und die Meldungstexte. Dazu kommen zwei Sicherungen:
  - Versionskennungen (ETag) ohne Anführungszeichen werden in die Form nach RFC 7232 gebracht.
    Schwache Kennungen (W/...) bleiben gesperrt.
  - Schreiben ist erst frei, wenn eine Schreibprobe gezeigt hat, dass der Server If-Match prüft.

Zusätzlich:
  anbieter --zeigen
  anbieter --festlegen --name N --host H [--start PFAD] --bestaetigt WER
  schreibprobe --kalender NAME   legt einen eigenen Probetermin an und löscht ihn wieder
Alle anderen Befehle sind die der iCloud-Fassung.
"""
import argparse
import json
import os
import re
import secrets
import sys
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urljoin

HIER = Path(__file__).resolve().parent
sys.dont_write_bytecode = True
for _ort in (HIER, HIER.parent / "kalender"):
    if (_ort / "icloud_kalender.py").is_file():
        sys.path.insert(0, str(_ort))
        break
sys.path.insert(0, str(HIER))
import anbieter as A  # noqa: E402
import icloud_kalender as k  # noqa: E402

VARIANTE = "0.1.2"
VERSION = f"{VARIANTE} (Basis {k.VERSION})"
ART = "caldav"
ANBIETER = None
ZUSTAND = HIER / "zustand"
PROBE = "schreibprobe.json"

# Eigene Pfade neben dieser Datei, nie die der iCloud-Fassung.
k.BASIS = HIER
k.ZUGANG = ZUSTAND / "zugang.json"
k.EINSTELLUNGEN = ZUSTAND / "einstellungen.json"
k.CACHE = ZUSTAND / "cache.json"
k.IDS = ZUSTAND / "ids.json"
k.START_HOST = A.PLATZHALTER
k.USER_AGENT = f"caldav-kalender/{VARIANTE}"
k._KRYPTO_KONTEXT = A.kontext(ART, A.PLATZHALTER)
k._APP_KENNWORT = A.KENNWORT
k._ZUGANG_KENNWORT = ("kennwort_kalender", "kennwort", "app_kennwort")
k._ZUGANG_ALLE_KENNWOERTER = ("kennwort", "kennwort_mail", "kennwort_kalender", "app_kennwort",
                              "app_kennwort_mail", "app_kennwort_kalender", "icloud_app_passwort")
_str_original = k.Fehler.__str__
k.Fehler.__str__ = lambda self: A.umschreiben(_str_original(self), (ANBIETER or {}).get("name"))


def _schluessel_pfad():
    p = os.environ.get("ICLOUD_MUSE_SCHLUESSEL")
    if p:
        return Path(p)
    return Path.home() / ".config" / "imap-caldav-muse" / "schluessel"


def host_erlaubt(host):
    return ANBIETER is not None and host == ANBIETER["host"]


_auswerten_original = k._zugang_auswerten


def _zugang_auswerten(daten, schluessel):
    if not isinstance(daten, dict) or "format" not in daten:
        raise k._zf("zugang.json ist nicht verschlüsselt. Zugangsdatei mit zugang --einlesen neu übernehmen.")
    return _auswerten_original(daten, schluessel)


def etag_normalisieren(wert):
    """Kennung ohne Anführungszeichen (etwa bei IONOS) in die Form "…" bringen. Sonst unverändert."""
    if isinstance(wert, str) and re.fullmatch(r"[!#-~\x80-\xff]+", wert) and not wert.startswith("W/"):
        return f'"{wert}"'
    return wert


_antworten_original = k._antworten


def _antworten(daten, basis_url):
    for url, etag, ics in _antworten_original(daten, basis_url):
        yield url, etag_normalisieren(etag), ics


def entdecken(sitzung):
    """Wie in der iCloud-Fassung, aber ab dem bestätigten Startpfad (/ oder /.well-known/caldav)."""
    start_url = f"https://{k.START_HOST}{ANBIETER['start']}"
    koerper = (b'<?xml version="1.0" encoding="utf-8"?>'
               b'<D:propfind xmlns:D="DAV:"><D:prop>'
               b'<D:current-user-principal/></D:prop></D:propfind>')
    _, _, daten = sitzung.anfrage("PROPFIND", start_url, koerper, tiefe="0")
    principal = k._text(k._xml(daten), ".//D:current-user-principal/D:href")
    if not principal:
        raise k.Fehler("Principal-URL nicht gefunden.", "server")
    principal_url = urljoin(start_url, principal)
    koerper2 = (b'<?xml version="1.0" encoding="utf-8"?>'
                b'<D:propfind xmlns:D="DAV:" xmlns:C="urn:ietf:params:xml:ns:caldav">'
                b'<D:prop><C:calendar-home-set/></D:prop></D:propfind>')
    _, _, daten2 = sitzung.anfrage("PROPFIND", principal_url, koerper2, tiefe="0")
    home = k._text(k._xml(daten2), ".//C:calendar-home-set/D:href")
    if not home:
        raise k.Fehler("Calendar-Home nicht gefunden.", "server")
    return urljoin(principal_url, home)


def probe_bestanden():
    pfad = ZUSTAND / PROBE
    try:
        if pfad.is_symlink():
            return False
        d = json.loads(pfad.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return (isinstance(d, dict) and ANBIETER is not None and d.get("host") == ANBIETER["host"]
            and d.get("if_match_geprueft") is True)


_schreiben_original = k._schreiben
SCHREIBBEFEHLE = ("anlegen", "aendern", "verschieben", "ändern", "loeschen", "löschen")
SPERRE = ("Schreiben ist gesperrt, bis schreibprobe gezeigt hat, dass dieser Server Versionskennungen "
          "prüft. Nichts geändert.")


def _schreiben(sitzung, methode, url, koerper=None, *, kopf):
    if not probe_bestanden():
        raise k.Fehler(SPERRE, "konfiguration")
    return _schreiben_original(sitzung, methode, url, koerper, kopf=kopf)


k._schluessel_pfad = _schluessel_pfad
k.host_erlaubt = host_erlaubt
k._zugang_auswerten = _zugang_auswerten
k._antworten = _antworten
k.entdecken = entdecken
k._schreiben = _schreiben


def anwenden(daten):
    global ANBIETER
    ANBIETER = daten
    k.START_HOST = daten["host"]
    k._KRYPTO_KONTEXT = A.kontext(ART, daten["host"])


def _ausgabe(d):
    print(json.dumps(d, ensure_ascii=False))


def cmd_anbieter(argv):
    p = k._JsonParser(prog="caldav_kalender.py anbieter")
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument("--zeigen", action="store_true")
    g.add_argument("--festlegen", action="store_true")
    p.add_argument("--name")
    p.add_argument("--host")
    p.add_argument("--start", default="/")
    p.add_argument("--bestaetigt", metavar="WER")
    a = p.parse_args(argv)
    try:
        vorher = A.lesen(ZUSTAND, ART)
    except A.AnbieterFehler:
        if a.zeigen:
            raise
        vorher = {"host": None}  # Beschädigt: neu festlegen repariert, der alte Zugang gilt dann nicht.
    if a.zeigen:
        _ausgabe({"ok": True, "anbieter": vorher})
        return 0
    daten = A.neu(ART, a.name, a.host, a.bestaetigt, start=a.start)
    A.schreiben(ZUSTAND, daten)
    hinweise = ["Schreiben bleibt gesperrt, bis schreibprobe bestanden ist."]
    if vorher and vorher["host"] != daten["host"] and k.ZUGANG.exists():
        hinweise.append("Der Server ist neu. Der gespeicherte Zugang gilt nur für den alten Server. "
                        "Zugangsdatei mit zugang --einlesen neu übernehmen.")
    _ausgabe({"ok": True, "anbieter": daten, "hinweise": hinweise})
    return 0


_PROBE_ICS = ("BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:-//caldav-kalender//Muse//DE\r\nBEGIN:VEVENT\r\n"
              "UID:{uid}\r\nDTSTAMP:{jetzt}\r\nDTSTART;VALUE=DATE:20000101\r\nDTEND;VALUE=DATE:20000102\r\n"
              "SUMMARY:Muse Schreibprobe (wird sofort geloescht)\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n")


def _etag_lesen(sitzung, url):
    koerper = (b'<?xml version="1.0" encoding="utf-8"?>'
               b'<D:propfind xmlns:D="DAV:"><D:prop><D:getetag/></D:prop></D:propfind>')
    _, _, daten = sitzung.anfrage("PROPFIND", url, koerper, tiefe="0")
    return k._text(k._xml(daten), ".//D:getetag")


def _noch_da(sitzung, url):
    try:
        _etag_lesen(sitzung, url)
        return True
    except k.Fehler as e:
        if e.code == 404:
            return False
        raise


def schreibprobe(sitzung, kalender_url):
    """Eigener Probetermin am 1.1.2000: anlegen, mit falscher Kennung löschen (muss 412 ergeben),
    mit richtiger Kennung löschen. Fremde Termine werden nie berührt."""
    uid = "muse-schreibprobe-" + secrets.token_hex(8)
    url = urljoin(kalender_url if kalender_url.endswith("/") else kalender_url + "/", uid + ".ics")
    jetzt = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    status, _, _ = sitzung.anfrage("PUT", url, _PROBE_ICS.format(uid=uid, jetzt=jetzt).encode(),
                                   kopf={"If-None-Match": "*", "Content-Type": "text/calendar; charset=utf-8"})
    if status not in (200, 201, 204):
        raise k.Fehler(f"Probetermin nicht eindeutig angelegt (HTTP {status}). Kalender prüfen: "
                       "„Muse Schreibprobe“ am 1.1.2000.", "konflikt")
    roh = _etag_lesen(sitzung, url)
    etag = etag_normalisieren(roh)
    ergebnis = {"host": ANBIETER["host"], "utc": jetzt, "etag_mit_anfuehrungszeichen": roh == etag,
                "if_match_geprueft": False, "aufgeraeumt": False}
    if not k._starker_etag(etag):
        ergebnis["grund"] = "Der Server liefert keine starke Versionskennung."
        return ergebnis
    falsch = f'"muse-gegenprobe-{secrets.token_hex(6)}"'
    try:
        sitzung.anfrage("DELETE", url, kopf={"If-Match": falsch})
        ergebnis["grund"] = "Der Server hat mit falscher Versionskennung gelöscht. Er prüft If-Match nicht."
        ergebnis["aufgeraeumt"] = not _noch_da(sitzung, url)
        return ergebnis
    except k.Fehler as e:
        if e.code != 412:
            raise k.Fehler(f"Gegenprobe ohne eindeutige Antwort (HTTP {e.code}). Probetermin "
                           "„Muse Schreibprobe“ am 1.1.2000 prüfen.", "konflikt") from None
    status, _, _ = sitzung.anfrage("DELETE", url, kopf={"If-Match": etag})
    ergebnis["aufgeraeumt"] = status in (200, 204) and not _noch_da(sitzung, url)
    ergebnis["if_match_geprueft"] = ergebnis["aufgeraeumt"]
    if not ergebnis["aufgeraeumt"]:
        ergebnis["grund"] = "Der Probetermin ließ sich mit richtiger Kennung nicht löschen."
    return ergebnis


def cmd_schreibprobe(argv):
    p = k._JsonParser(prog="caldav_kalender.py schreibprobe")
    p.add_argument("--kalender", required=True, help="ein Kalender aus \"schreiben\"")
    a = p.parse_args(argv)
    if not k.einstellungen_laden():
        raise k.Fehler("Noch keine Kalender ausgewählt. Zuerst einrichten.", "konfiguration")
    name = k._schreib_kalender_pruefen(a.kalender, "--kalender")
    benutzer, kennwort = k.zugang_laden()
    sitzung = k.Sitzung(benutzer, kennwort)
    kalender, _ = k.kalender_ermitteln(sitzung, benutzer, frisch=True)
    ziel = next((x for x in kalender if x["name"] == name), None)
    if ziel is None:
        raise k.Fehler(f"Kalender '{name}' nicht gefunden.", "konfiguration")
    ergebnis = schreibprobe(sitzung, ziel["url"])
    A.schreiben(ZUSTAND, {"format": 1, **ergebnis, "kalender": name}, PROBE)
    _ausgabe({"ok": ergebnis["if_match_geprueft"], **ergebnis,
              "schreiben": "frei" if ergebnis["if_match_geprueft"] else "gesperrt"})
    return 0 if ergebnis["if_match_geprueft"] else 1


def main():
    argv = sys.argv[1:]
    if argv == ["--version"]:
        print(VERSION)
        return 0
    befehl = argv[0] if argv else ""
    try:
        if befehl == "anbieter":
            return cmd_anbieter(argv[1:])
        daten = A.lesen(ZUSTAND, ART)
        if daten is None and befehl not in ("-h", "--help"):
            raise A.AnbieterFehler("Kein Anbieter festgelegt. Zuerst anbieter --festlegen mit dem "
                                   "bestätigten Server.")
        if daten is not None:
            anwenden(daten)
        if befehl == "schreibprobe":
            return cmd_schreibprobe(argv[1:])
        if befehl in SCHREIBBEFEHLE and "--probe" not in argv and not probe_bestanden():
            raise k.Fehler(SPERRE, "konfiguration")  # vor jeder Anfrage; _schreiben sperrt zusätzlich
    except A.AnbieterFehler as e:
        k._fehler_ausgeben(str(e), "konfiguration")
        return 1
    except k.Fehler as e:
        k._fehler_ausgeben(str(e), e.art)
        return 1
    except Exception as e:  # nie Traceback
        k._fehler_ausgeben(f"Unerwarteter Fehler ({type(e).__name__}).", "intern")
        return 1
    return k.main()


if __name__ == "__main__":
    sys.exit(main())
