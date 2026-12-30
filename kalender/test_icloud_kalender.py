#!/usr/bin/env python3
"""Offline-Tests fuer icloud_kalender.py gegen einen iCloud-Nachbau im Speicher.

Kein Netzzugriff, keine echten Zugangsdaten. Der Nachbau verhaelt sich wie
iCloud in den bisher beobachteten Punkten: Discovery ueber Principal und
calendar-home-set, ETags, If-Match/If-None-Match, UID-Filter (text-match)
wird mit HTTP 412 abgelehnt, calendar-multiget funktioniert.

Aufruf: python3 -B -m unittest -q   (im Ordner kalender/)
"""
from __future__ import annotations

import atexit
import base64
import shutil
import contextlib
import email.message
import io
import json
import os
import re
import sys
import tempfile
import unittest
import urllib.error
from datetime import date, datetime, timedelta
from pathlib import Path
from unittest import mock
from xml.sax.saxutils import escape

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import icloud_kalender as k  # noqa: E402


# Kein Test darf den echten Schlüssel im Benutzerprofil anlegen oder lesen.
_SCHLUESSEL_TMP = tempfile.mkdtemp(prefix="icloud-schluessel-test-")
os.environ["ICLOUD_MUSE_SCHLUESSEL"] = os.path.join(_SCHLUESSEL_TMP, "schluessel")
# Ein Assistent mit eigenem Kennwortspeicher startet die Tests vielleicht mit gesetzten Variablen.
for _name in ("ICLOUD_KONTO", "ICLOUD_APP_PASSWORT"):
    os.environ.pop(_name, None)
atexit.register(shutil.rmtree, _SCHLUESSEL_TMP, True)

HOST = "https://p42-caldav.icloud.com:443"
HOME = "/123456/calendars/"
KALENDER = {"home": "Privat", "fam": "Familie", "work": "Arbeit",
            "muell": "Abfallkalender", "other": "Geburtstage"}


def ics(uid, start, ende=None, titel="Termin", extra="", ganz=False):
    if ganz:
        zeit = f"DTSTART;VALUE=DATE:{start:%Y%m%d}\r\nDTEND;VALUE=DATE:{ende:%Y%m%d}\r\n"
    else:
        utc = "%Y%m%dT%H%M%SZ"
        zeit = (f"DTSTART:{start.astimezone(k.timezone.utc).strftime(utc)}\r\n"
                f"DTEND:{ende.astimezone(k.timezone.utc).strftime(utc)}\r\n")
    return ("BEGIN:VCALENDAR\r\nVERSION:2.0\r\nBEGIN:VEVENT\r\n"
            f"UID:{uid}\r\n{zeit}SUMMARY:{titel}\r\n{extra}END:VEVENT\r\nEND:VCALENDAR\r\n")


# Entspricht einem eingerichteten Konto (frueher die festen Standardwerte).
STANDARD_EINSTELLUNGEN = {"lesen": ["Privat", "Familie", "Arbeit", "Abfallkalender"],
                          "schreiben": ["Privat", "Familie", "Arbeit"]}


class ICloudNachbau:
    """Minimaler CalDAV-Server im Speicher."""

    def __init__(self):
        self.res: dict[str, dict] = {}  # volle URL -> {"etag", "ics"}
        self.n = 0
        self.log: list[str] = []
        self.fremd_aendern = False  # simuliert parallele Aenderung vor PUT/DELETE

    def ablegen(self, kal, name, text):
        self.n += 1
        self.res[f"{HOST}{HOME}{kal}/{name}"] = {"etag": f'"e{self.n}"', "ics": text}

    @staticmethod
    def _ms(inhalt):
        return ('<multistatus xmlns="DAV:" xmlns:C="urn:ietf:params:xml:ns:caldav">'
                f"{inhalt}</multistatus>").encode()

    def _antwort(self, url):
        r = self.res[url]
        return (f"<response><href>{url[len(HOST):]}</href><propstat><prop>"
                f"<getetag>{r['etag']}</getetag><C:calendar-data>{escape(r['ics'])}"
                "</C:calendar-data></prop></propstat></response>")

    def _im_zeitraum(self, text, von, bis):
        termine, _ = k._ics_auswerten(text, "x")
        if not termine:
            return False
        t = termine[0]
        if t["ganztaegig"]:
            beginn = datetime.combine(date.fromisoformat(t["start"]), k.time.min, k.BERLIN)
        else:
            beginn = datetime.fromisoformat(t["start"])
        return von <= beginn < bis

    def anfrage(self, sitzung, methode, url, koerper=None, tiefe=None, kopf=None):
        kopf = kopf or {}
        body = (koerper or b"").decode()
        if methode == "PROPFIND":
            self.log.append("PROPFIND")
            if url.endswith("icloud.com/"):
                return 207, "", self._ms("<response><href>/</href><propstat><prop><current-user-principal>"
                                         "<href>/123456/principal/</href></current-user-principal>"
                                         "</prop></propstat></response>")
            if "principal" in url:
                return 207, "", self._ms("<response><href>/123456/principal/</href><propstat><prop>"
                                         f"<C:calendar-home-set><href>{HOST}{HOME}</href>"
                                         "</C:calendar-home-set></prop></propstat></response>")
            teile = "".join(
                f"<response><href>{HOME}{kurz}/</href><propstat><prop><displayname>{name}</displayname>"
                "<resourcetype><collection/><C:calendar/></resourcetype></prop></propstat></response>"
                for kurz, name in KALENDER.items())
            return 207, "", self._ms(f"<response><href>{HOME}</href><propstat><prop><resourcetype>"
                                     f"<collection/></resourcetype></prop></propstat></response>{teile}")
        if methode == "REPORT":
            if not any(url == f"{HOST}{HOME}{kurz}/" for kurz in KALENDER):
                self.log.append("REPORT:404")
                raise k.Fehler("HTTP-Fehler 404 bei REPORT.", "server", 404)
            if "text-match" in body:  # wie iCloud
                self.log.append("REPORT:text-match")
                raise k.Fehler("HTTP-Fehler 412 bei REPORT.", "server", 412)
            if "calendar-multiget" in body:
                self.log.append("REPORT:multiget")
                inhalt = ""
                for href in re.findall(r"<D:href>([^<]*)</D:href>", body):
                    u = HOST + href
                    inhalt += self._antwort(u) if u in self.res else (
                        f"<response><href>{href}</href><status>HTTP/1.1 404 Not Found</status></response>")
                return 207, "", self._ms(inhalt)
            self.log.append("REPORT:zeitraum")
            m = re.search(r'time-range start="(\w+)" end="(\w+)"', body)
            von, bis = (datetime.strptime(x, "%Y%m%dT%H%M%SZ").replace(tzinfo=k.timezone.utc)
                        for x in m.groups())
            treffer = [u for u, r in self.res.items()
                       if u.startswith(url) and self._im_zeitraum(r["ics"], von, bis)]
            return 207, "", self._ms("".join(self._antwort(u) for u in treffer))
        if methode in ("PUT", "DELETE"):
            self.log.append(methode)
            if self.fremd_aendern:
                for r in self.res.values():
                    self.n += 1
                    r["etag"] = f'"fremd{self.n}"'
            if "/muell/" in url:
                raise k.Fehler(f"HTTP-Fehler 403 bei {methode}.", "server", 403)
            da = url in self.res
            if methode == "DELETE":
                if not da:
                    raise k.Fehler("HTTP-Fehler 404 bei DELETE.", "server", 404)
                if self.res[url]["etag"] != kopf.get("If-Match"):
                    raise k.Fehler("HTTP-Fehler 412 bei DELETE.", "server", 412)
                del self.res[url]
                return 204, "", b""
            if kopf.get("If-None-Match") == "*" and da:
                raise k.Fehler("HTTP-Fehler 412 bei PUT.", "server", 412)
            if "If-Match" in kopf and (not da or self.res[url]["etag"] != kopf["If-Match"]):
                raise k.Fehler("HTTP-Fehler 412 bei PUT.", "server", 412)
            self.n += 1
            self.res[url] = {"etag": f'"e{self.n}"', "ics": body}
            return 201, "", b""
        raise AssertionError(methode)


class Basis(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        zustand = self.tmp / "zustand"
        zustand.mkdir()
        zugang = zustand / "zugang.json"
        zugang.write_text(json.dumps({"benutzername": "konto@example.invalid",
                                      "app_kennwort": "abcd-efgh-ijkl-mnop"}), encoding="utf-8")
        zugang.chmod(0o600)
        (zustand / "einstellungen.json").write_text(json.dumps(STANDARD_EINSTELLUNGEN), encoding="utf-8")
        self.server = ICloudNachbau()
        server = self.server
        self.patches = [
            mock.patch.dict(os.environ, {"ICLOUD_MUSE_SCHLUESSEL": str(self.tmp / "schluessel" / "schluessel")}),
            mock.patch.object(k, "ZUGANG", zugang),
            mock.patch.object(k, "CACHE", zustand / "cache.json"),
            mock.patch.object(k, "IDS", zustand / "ids.json"),
            mock.patch.object(k, "EINSTELLUNGEN", zustand / "einstellungen.json"),
            mock.patch.object(k, "ERLAUBTE_KALENDER", set(k.ERLAUBTE_KALENDER)),
            mock.patch.object(k, "SCHREIB_KALENDER", set(k.SCHREIB_KALENDER)),
            mock.patch.object(k, "VORSCHAU_TAGE", dict(k.VORSCHAU_TAGE)),
            mock.patch.object(k.Sitzung, "anfrage",
                              lambda self_, *a, **kw: server.anfrage(self_, *a, **kw)),
        ]
        for p in self.patches:
            p.start()
        self.zustand = zustand

    def tearDown(self):
        for p in reversed(self.patches):
            p.stop()

    def lauf(self, *argv):
        aus = io.StringIO()
        with mock.patch.object(sys, "argv", ["icloud_kalender.py", *map(str, argv)]), \
                contextlib.redirect_stdout(aus):
            try:
                code = k.main()
            except SystemExit as e:
                code = e.code
        text = aus.getvalue().strip()
        self.assertEqual(len(text.splitlines()), 1, f"genau eine JSON-Zeile erwartet: {text!r}")
        return code, json.loads(text)

    def ok(self, *argv):
        code, d = self.lauf(*argv)
        self.assertEqual((code, d.get("ok")), (0, True), d)
        return d

    def fehler(self, art, *argv):
        code, d = self.lauf(*argv)
        self.assertNotEqual(code, 0, d)
        self.assertEqual((d["ok"], d["fehlerart"]), (False, art), d)
        return d

    @staticmethod
    def tag(n=1):
        return datetime.now(k.BERLIN).date() + timedelta(days=n)

    def um(self, n, h, mi=0):
        return datetime.combine(self.tag(n), k.time(h, mi), k.BERLIN)


class Lesen(Basis):
    def test_verbindung_listet_kalender(self):
        d = self.ok("verbindung")
        self.assertEqual(d["kalender_gesamt"], list(KALENDER.values()))
        self.assertNotIn("Geburtstage", d["kalender_erlaubt"])
        self.assertEqual(d["kalender_fehlend"], [])

    def test_titel_ort_und_sonderzeichen(self):
        extra = ('LOCATION;ALTREP="https://x.example/raum":Praxis\\; 2. OG\r\n'
                 "BEGIN:VALARM\r\nACTION:EMAIL\r\nSUMMARY:Erinnerung\r\nTRIGGER:-PT15M\r\nEND:VALARM\r\n")
        self.server.ablegen("home", "a.ics", ics("A", self.um(1, 9), self.um(1, 10),
                                                 "Arzt\\, Dr. Müller", extra))
        t = self.ok("termine", "--datum", "morgen", "--kalender", "Privat")["termine"][0]
        self.assertEqual((t["titel"], t["ort"], t["uhrzeit"]), ("Arzt, Dr. Müller", "Praxis; 2. OG", "09:00–10:00"))
        self.assertEqual(t["erinnerungen_min"], [15])
        self.assertEqual(t["id"], "A")

    def test_ganztaegig_und_doppelt(self):
        text = ics("G", self.tag(1), self.tag(2), "Ferien", ganz=True)
        self.server.ablegen("home", "g.ics", text)
        self.server.ablegen("fam", "g.ics", text)
        d = self.ok("termine", "--datum", "morgen")
        self.assertEqual(len(d["termine"]), 1)
        t = d["termine"][0]
        self.assertEqual((t["uhrzeit"], t["ende_inklusiv"], t["auch_in"]),
                         ("ganztägig", self.tag(1).isoformat(), ["Familie"]))

    def test_nicht_freigegebener_kalender_wird_nicht_gelesen(self):
        self.server.ablegen("other", "b.ics", ics("B", self.um(1, 8), self.um(1, 9), "Geburtstag"))
        self.assertEqual(self.ok("termine", "--datum", "morgen")["termine"], [])
        self.fehler("aufruf", "termine", "--datum", "morgen", "--kalender", "Geburtstage")

    def test_cache_spart_anfragen_und_erneuert_sich(self):
        self.ok("termine", "--datum", "morgen", "--kalender", "Privat")
        self.server.log.clear()
        d = self.ok("termine", "--datum", "morgen", "--kalender", "Privat")
        self.assertEqual((d["kalender_quelle"], self.server.log), ("cache", ["REPORT:zeitraum"]))
        cache = json.loads(k.CACHE.read_text(encoding="utf-8"))
        cache["kalender"][0]["url"] = cache["kalender"][0]["url"].replace("/home/", "/alt/")
        k.CACHE.write_text(json.dumps(cache), encoding="utf-8")
        d = self.ok("termine", "--datum", "morgen", "--kalender", "Privat")
        self.assertEqual(d["kalender_quelle"], "frisch")
        self.assertEqual(oct(k.CACHE.stat().st_mode & 0o777), "0o600")

    def test_zeitraum_ueber_zeitumstellung(self):
        start, ende = k._zeitraum(date(2026, 10, 24), 2)
        self.assertEqual((start.hour, ende.hour, (ende - start).total_seconds() / 3600), (22, 23, 49))

    def test_aufruffehler_als_json(self):
        self.fehler("aufruf", "termine", "--datum", "17.12.")
        code, d = self.lauf("termine")
        self.assertEqual((code, d["fehlerart"]), (2, "aufruf"))

    def test_zugang_mit_offenen_rechten(self):
        k.ZUGANG.chmod(0o644)
        self.assertIn("600", self.fehler("konfiguration", "verbindung")["fehler"])

    def test_einstellungen_listen(self):
        k.EINSTELLUNGEN.write_text(json.dumps({"lesen": ["Privat", "Geburtstage"], "schreiben": ["Privat"]}), encoding="utf-8")
        self.server.ablegen("other", "b.ics", ics("B", self.um(1, 8), self.um(1, 9), "Geburtstag"))
        d = self.ok("termine", "--datum", "morgen", "--kalender", "Geburtstage")
        self.assertEqual(d["termine"][0]["titel"], "Geburtstag")
        self.fehler("aufruf", "anlegen", "--kalender", "Arbeit", "--titel", "X", "--datum", "morgen")
        k.EINSTELLUNGEN.write_text(json.dumps({"lesen": ["Privat"], "schreiben": ["Arbeit"]}), encoding="utf-8")
        self.fehler("konfiguration", "verbindung")


class Einrichtung(Basis):
    def test_cache_ersetzt_keine_fremde_datei(self):
        fremd = self.tmp / "fremd"
        fremd.write_bytes(b"unveraendert")
        k.CACHE.with_name(k.CACHE.name + ".tmp").symlink_to(fremd)
        self.ok("verbindung")
        self.assertEqual(fremd.read_bytes(), b"unveraendert")
        self.assertFalse(k.CACHE.is_symlink())

    def test_einstellungen_eigene_temporaere_datei(self):
        self.ok("verbindung")
        vorher = k.EINSTELLUNGEN.read_bytes()
        tmp = k.EINSTELLUNGEN.with_name(k.EINSTELLUNGEN.name + ".tmp")
        os.link(k.EINSTELLUNGEN, tmp)
        self.ok("einrichten", "--speichern", self.antwort(lesen=["Privat"], schreiben=[]))
        self.assertEqual(tmp.read_bytes(), vorher)
        self.assertFalse(k.EINSTELLUNGEN.is_symlink())

    def antwort(self, **daten):
        pfad = self.tmp / "antwort.json"
        pfad.write_text(json.dumps(daten, ensure_ascii=False), encoding="utf-8")
        return pfad

    def test_ohne_einstellungen_nur_verbindung(self):
        k.EINSTELLUNGEN.unlink()
        d = self.ok("verbindung")
        self.assertFalse(d["eingerichtet"])
        self.assertEqual(d["kalender_erlaubt"], [])
        self.assertIn("Geburtstage", d["kalender_gesamt"])
        self.assertIn("einrichten", self.fehler("konfiguration", "termine", "--datum", "heute")["fehler"])
        self.fehler("konfiguration", "anlegen", "--kalender", "Privat", "--titel", "X", "--datum", "morgen")
        self.assertFalse(any(x.startswith("PUT") for x in self.server.log))

    def test_fragen_brauchen_aktuelle_liste(self):
        k.EINSTELLUNGEN.unlink()
        self.fehler("konfiguration", "einrichten", "--fragen")
        self.ok("verbindung")
        d = self.ok("einrichten", "--fragen")
        self.assertEqual([f["schluessel"] for f in d["fragen"]], ["lesen", "schreiben", "vorschau_tage"])
        self.assertEqual(d["kalender_vorhanden"], sorted(d["kalender_vorhanden"]))
        self.assertIn("Geburtstage", d["fragen"][0]["optionen"])

    def test_auswahl_speichern_und_wirksam(self):
        k.EINSTELLUNGEN.unlink()
        self.ok("verbindung")
        d = self.ok("einrichten", "--speichern", self.antwort(lesen=["Privat", "Geburtstage"], schreiben=["Privat"]))
        self.assertEqual((d["lesen"], d["schreiben"]), (["Geburtstage", "Privat"], ["Privat"]))
        self.assertEqual(k.EINSTELLUNGEN.stat().st_mode & 0o777, 0o600)
        self.assertEqual(json.loads(k.EINSTELLUNGEN.read_text(encoding="utf-8")), {"lesen": ["Geburtstage", "Privat"],
                                                                   "schreiben": ["Privat"]})
        self.fehler("aufruf", "termine", "--datum", "heute", "--kalender", "Familie")
        self.fehler("aufruf", "anlegen", "--kalender", "Arbeit", "--titel", "X", "--datum", "morgen")
        d = self.ok("verbindung")
        self.assertEqual((d["kalender_erlaubt"], d["kalender_schreiben"]), (["Privat", "Geburtstage"], ["Privat"]))
        z = self.ok("einrichten", "--zeigen")
        self.assertTrue(z["eingerichtet"])

    def test_falsche_auswahl_speichert_nichts(self):
        self.ok("verbindung")
        vorher = k.EINSTELLUNGEN.read_bytes()
        for falsch in ({"lesen": ["Gibtsnicht"]}, {"lesen": ["Privat"], "schreiben": ["Arbeit"]},
                       {"lesen": []}, {"lesen": "Privat"}, {"lesen": ["Privat"], "extra": 1},
                       {"lesen": ["Privat"], "vorschau_tage": {"Privat": 9}},
                       {"lesen": ["Privat"], "vorschau_tage": {"Arbeit": 2}}):
            with self.subTest(falsch):
                code, d = self.lauf("einrichten", "--speichern", self.antwort(**falsch))
                self.assertNotEqual(code, 0, d)
                self.assertFalse(d["ok"])
                self.assertEqual(k.EINSTELLUNGEN.read_bytes(), vorher)

    def test_vorschau_tage_je_kalender(self):
        self.ok("verbindung")
        self.ok("einrichten", "--speichern", self.antwort(vorschau_tage={"Abfallkalender": 2}))
        self.assertEqual(self.ok("termine", "--datum", "heute", "--kalender", "Abfallkalender")["tage"], 2)
        self.assertEqual(self.ok("termine", "--datum", "heute", "--kalender", "Privat")["tage"], 1)
        self.assertEqual(self.ok("termine", "--datum", "heute", "--kalender", "Abfallkalender", "--tage", "1")["tage"], 1)

    def test_kaputte_datei_ueber_einrichten_ersetzbar(self):
        self.ok("verbindung")
        k.EINSTELLUNGEN.write_text('{"lesen": ["Privat"], "schreiben": ["Arbeit"]}', encoding="utf-8")
        self.fehler("konfiguration", "termine", "--datum", "heute")
        self.ok("einrichten", "--speichern", self.antwort(lesen=["Privat"], schreiben=["Privat"]))
        self.ok("termine", "--datum", "heute")


class Schreiben(Basis):
    def test_termin_und_aufgabe_nie_gemeinsam_loeschen(self):
        text = ics("A", self.um(1, 8), self.um(1, 9)).replace(
            "END:VCALENDAR", "BEGIN:VTODO\r\nUID:B\r\nEND:VTODO\r\nEND:VCALENDAR")
        self.server.ablegen("home", "A.ics", text)
        self.assertNotEqual(self.lauf("loeschen", "--kalender", "Privat", "--id", "A")[0], 0)
        self.assertNotIn("DELETE", self.server.log)

    def test_dauer_aus_ics_bei_zeitumstellung(self):
        text = ("BEGIN:VCALENDAR\r\nBEGIN:VEVENT\r\nUID:A\r\n"
                "DTSTART:20990329T003000Z\r\nDURATION:PT2H\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n")
        termin = k._ics_auswerten(text, "Privat")[0][0]
        self.assertEqual(termin["ende"], "2099-03-29T04:30:00+02:00")


    def test_ganzer_tag_als_dauer_bei_utc_beginn_sind_24_stunden(self):
        # Prüfbericht 17: P1D ab UTC-Beginn über die Zeitumstellung.
        text = ("BEGIN:VCALENDAR\r\nBEGIN:VEVENT\r\nUID:A\r\n"
                "DTSTART:20991024T120000Z\r\nDURATION:P1D\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n")
        t = k._ics_auswerten(text, "Privat")[0][0]
        self.assertEqual(datetime.fromisoformat(t["ende"]) - datetime.fromisoformat(t["start"]), timedelta(hours=24))
        # Mit Berliner TZID ist P1D derselbe Ortszeitpunkt am Folgetag (25 Stunden).
        text = text.replace("DTSTART:20991024T120000Z", "DTSTART;TZID=Europe/Berlin:20991024T140000")
        t = k._ics_auswerten(text, "Privat")[0][0]
        self.assertEqual(t["ende"], "2099-10-25T14:00:00+01:00")

    def test_unbekannte_zeitzone_wird_gekennzeichnet(self):
        # Prüfbericht 18: nicht still als Berliner Zeit ausgeben.
        text = ("BEGIN:VCALENDAR\r\nBEGIN:VEVENT\r\nUID:A\r\n"
                "DTSTART;TZID=Nirgendwo Standardzeit:20991024T140000\r\n"
                "DTEND;TZID=Nirgendwo Standardzeit:20991024T150000\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n")
        t = k._ics_auswerten(text, "Privat")[0][0]
        self.assertEqual(t["zeitzone_unbekannt"], "Nirgendwo Standardzeit")
        self.assertIn("Berliner Zeit angenommen", t["hinweis_zeitzone"])
        t = k._ics_auswerten(ics("B", self.um(1, 8), self.um(1, 9)), "Privat")[0][0]
        self.assertNotIn("zeitzone_unbekannt", t)

    def test_termin_ohne_ende_bleibt_beim_verschieben_ohne_ende(self):
        # Prüfbericht 19: kein erfundenes Ende von einer Stunde.
        utc = "%Y%m%dT%H%M%SZ"
        text = ("BEGIN:VCALENDAR\r\nVERSION:2.0\r\nBEGIN:VEVENT\r\nUID:A\r\n"
                f"DTSTART:{self.um(1, 8).astimezone(k.timezone.utc).strftime(utc)}\r\n"
                "SUMMARY:Erinnerung\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n")
        self.server.ablegen("home", "A.ics", text)
        d = self.ok("verschieben", "--kalender", "Privat", "--id", "A", "--von", "09:30")
        self.assertIsNone(d["nachher"]["ende"])
        neu = next(r["ics"] for r in self.server.res.values() if "UID:A" in r["ics"])
        self.assertNotIn("DTEND", neu)
        self.assertNotIn("DURATION", neu)
        self.assertIn(f"DTSTART:{self.um(1, 9, 30).astimezone(k.timezone.utc).strftime(utc)}", neu)
        # Mit ausdrücklicher Dauer bekommt er ein Ende.
        d = self.ok("verschieben", "--kalender", "Privat", "--id", "A", "--dauer", 30)
        self.assertEqual(datetime.fromisoformat(d["nachher"]["ende"]), self.um(1, 10))

    def test_k1_kennung_mit_leerzeichen_am_rand_wird_nicht_verwechselt(self):
        # Prüfbericht Release 6, K1: "K" und "K " sind zwei Termine.
        self.server.ablegen("home", "eins.ics", ics("K", self.um(1, 8), self.um(1, 9), "Eins"))
        self.server.ablegen("home", "zwei.ics", ics("K ", self.um(2, 8), self.um(2, 9), "Zwei"))
        eins = self.ok("termine", "--datum", self.tag(1).isoformat(), "--kalender", "Privat")["termine"][0]
        self.assertEqual(eins["id"], "K")
        d = self.ok("loeschen", "--kalender", "Privat", "--id", "K", "--probe")
        self.assertEqual(d["termin"]["titel"], "Eins")
        zwei = self.ok("termine", "--datum", self.tag(2).isoformat(), "--kalender", "Privat")["termine"][0]
        self.assertNotIn("id", zwei)
        self.assertIn("Kalender-App", zwei["hinweis_id"])
        for befehl in (("aendern", "--titel", "Ersetzt"), ("loeschen",)):
            with self.subTest(befehl=befehl[0]):
                self.ok(befehl[0], "--kalender", "Privat", "--id", "K", "--probe", *befehl[1:])
        self.assertEqual(self.ok("loeschen", "--kalender", "Privat", "--id", "K")["termin"]["titel"], "Eins")
        self.assertEqual([u.rsplit("/", 1)[1] for u in self.server.res], ["zwei.ics"])
        self.fehler("nicht_gefunden", "loeschen", "--kalender", "Privat", "--id", "K")
        self.assertIn("UID:K \r\n", self.server.res[f"{HOST}{HOME}home/zwei.ics"]["ics"])

    def test_k2_dublettenpruefung_mit_unlesbarem_termin_oder_serie(self):
        # Prüfbericht Release 6, K2: ohne vollständiges Bild kein stilles Anlegen.
        utc = "%Y%m%dT%H%M%SZ"
        self.server._im_zeitraum = lambda text, von, bis: True
        defekt = ("BEGIN:VCALENDAR\r\nVERSION:2.0\r\nBEGIN:VEVENT\r\nUID:D\r\n"
                  f"DTSTART:{self.um(1, 10).astimezone(k.timezone.utc).strftime(utc)}\r\n"
                  "DTEND:kaputt\r\nSUMMARY:Pruefung\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n")
        serie = ics("S", self.um(0, 23, 30), self.um(0, 23, 45), "Training", extra="RRULE:FREQ=DAILY;COUNT=3\r\n")
        for text, titel in ((defekt, "Pruefung"), (serie, "Training")):
            with self.subTest(titel=titel):
                self.server.res.clear()
                self.server.log.clear()
                self.server.ablegen("home", "x.ics", text)
                d = self.fehler("konflikt", "anlegen", "--kalender", "Privat", "--titel", titel,
                                "--datum", self.tag(1).isoformat(), "--von", "10:00")
                self.assertIn("Dublette", d["fehler"])
                self.assertNotIn("PUT", self.server.log)
                self.ok("anlegen", "--kalender", "Privat", "--titel", titel, "--datum", self.tag(1).isoformat(),
                        "--von", "10:00", "--trotzdem")
                self.assertEqual(self.server.log.count("PUT"), 1)
        # Ein fehlerfreier, leerer Zeitraum legt weiter an.
        self.server.res.clear()
        self.assertTrue(self.ok("anlegen", "--kalender", "Privat", "--titel", "Neu", "--datum",
                                self.tag(1).isoformat(), "--von", "11:00")["angelegt"])

    def test_k3_ganzer_tag_als_dauer_bleibt_beim_verschieben_ein_kalendertag(self):
        # Prüfbericht Release 6, K3: P1D über die Zeitumstellung, Herbst und Frühjahr.
        for alt, neu, ende in (("20991023", "2099-10-24", datetime(2099, 10, 25, 14, tzinfo=k.BERLIN)),
                               ("20990327", "2099-03-28", datetime(2099, 3, 29, 14, tzinfo=k.BERLIN))):
            with self.subTest(neu=neu):
                self.server.res.clear()
                self.server.ablegen("home", "P.ics", "BEGIN:VCALENDAR\r\nVERSION:2.0\r\nBEGIN:VEVENT\r\nUID:P\r\n"
                                    f"DTSTART;TZID=Europe/Berlin:{alt}T140000\r\nDURATION:P1D\r\n"
                                    "SUMMARY:Tag\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n")
                d = self.ok("verschieben", "--kalender", "Privat", "--id", "P", "--datum", neu)
                self.assertEqual(datetime.fromisoformat(d["nachher"]["ende"]), ende)
                neu_ics = next(iter(self.server.res.values()))["ics"]
                self.assertEqual(datetime.fromisoformat(k._nur_ein_termin(neu_ics, "Privat")["ende"]), ende)
        # PT24H sind 24 Stunden, auch über die Umstellung.
        self.server.res.clear()
        self.server.ablegen("home", "P.ics", "BEGIN:VCALENDAR\r\nVERSION:2.0\r\nBEGIN:VEVENT\r\nUID:P\r\n"
                            "DTSTART;TZID=Europe/Berlin:20991023T140000\r\nDURATION:PT24H\r\n"
                            "SUMMARY:Tag\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n")
        d = self.ok("verschieben", "--kalender", "Privat", "--id", "P", "--datum", "2099-10-24")
        self.assertEqual(datetime.fromisoformat(d["nachher"]["ende"]), datetime(2099, 10, 25, 13, tzinfo=k.BERLIN))

    def test_k4_vorschau_zeigt_die_notiz(self):
        # Prüfbericht Release 6, K4.
        self.server.ablegen("home", "A.ics", ics("A", self.um(1, 8), self.um(1, 9), extra="DESCRIPTION:Test A\r\n"))
        d = self.ok("aendern", "--kalender", "Privat", "--id", "A", "--notiz", "Test B", "--probe")
        self.assertEqual(d["notiz"], {"vorher": "Test A", "nachher": "Test B"})
        d = self.ok("aendern", "--kalender", "Privat", "--id", "A", "--notiz", "", "--probe")
        self.assertEqual(d["notiz"], {"vorher": "Test A", "nachher": None})
        self.assertNotIn("PUT", self.server.log)
        self.assertNotIn("notiz", self.ok("aendern", "--kalender", "Privat", "--id", "A", "--titel", "X", "--probe"))
        self.assertNotIn("_notiz", json.dumps(self.ok("termine", "--datum", "morgen")))

    def test_k5_ganztaegig_ohne_ende_bleibt_ohne_ende(self):
        # Prüfbericht Release 6, K5.
        self.server.ablegen("home", "G.ics", "BEGIN:VCALENDAR\r\nVERSION:2.0\r\nBEGIN:VEVENT\r\nUID:G\r\n"
                            f"DTSTART;VALUE=DATE:{self.tag(2):%Y%m%d}\r\nSUMMARY:Frei\r\n"
                            "END:VEVENT\r\nEND:VCALENDAR\r\n")
        d = self.ok("verschieben", "--kalender", "Privat", "--id", "G", "--datum", self.tag(5).isoformat())
        self.assertIsNone(d["nachher"]["ende"])
        neu = next(r["ics"] for r in self.server.res.values() if "UID:G" in r["ics"])
        self.assertNotIn("DTEND", neu)
        self.assertIn(f"DTSTART;VALUE=DATE:{self.tag(5):%Y%m%d}", neu)
        d = self.ok("verschieben", "--kalender", "Privat", "--id", "G", "--tage", 2)
        self.assertEqual(d["nachher"]["ende"], (self.tag(5) + timedelta(days=2)).isoformat())

    def test_einzeltermin_mit_zeitzonenregel(self):
        zone = ("BEGIN:VTIMEZONE\r\nTZID:Europe/Berlin\r\nBEGIN:STANDARD\r\n"
                "DTSTART:19701025T030000\r\nTZOFFSETFROM:+0200\r\nTZOFFSETTO:+0100\r\n"
                "RRULE:FREQ=YEARLY;BYMONTH=10;BYDAY=-1SU\r\nEND:STANDARD\r\nEND:VTIMEZONE\r\n")
        text = ics("A", self.um(1, 8), self.um(1, 9)).replace("BEGIN:VEVENT", zone + "BEGIN:VEVENT")
        self.server.ablegen("home", "A.ics", text)
        self.ok("aendern", "--kalender", "Privat", "--id", "A", "--titel", "Test")
        self.assertIn(zone, next(iter(self.server.res.values()))["ics"])

    def test_eigenschaften_vor_alarm(self):
        termin = self.neu("--erinnerung", "5")["termin"]
        self.ok("aendern", "--kalender", "Privat", "--id", termin["id"], "--titel", "Neu")
        text = next(iter(self.server.res.values()))["ics"]
        self.assertLess(text.index("SUMMARY:Neu"), text.index("BEGIN:VALARM"))

    def test_zwei_uids_im_termin_sperren(self):
        self.server.ablegen("home", "A.ics", ics("A", self.um(1, 8), self.um(1, 9), extra="UID:B\r\n"))
        self.assertNotEqual(self.lauf("loeschen", "--kalender", "Privat", "--id", "A")[0], 0)
        self.assertNotIn("DELETE", self.server.log)

    def test_unbekannte_zeitzone_nicht_umschreiben(self):
        text = ics("A", self.um(1, 8), self.um(1, 9))
        text = re.sub(r"DTSTART:(\d+T\d+)Z", r"DTSTART;TZID=Unbekannt:\1", text)
        self.server.ablegen("home", "A.ics", text)
        self.assertNotEqual(self.lauf("verschieben", "--kalender", "Privat", "--id", "A",
                                      "--datum", "uebermorgen")[0], 0)
        self.assertNotIn("PUT", self.server.log)

    def test_teilfehler_im_multistatus_verhindert_doppeltes_anlegen(self):
        # Prüfbericht 10: 207 mit einer Ressource im Status 503 ist kein leeres Ergebnis.
        self.server.ablegen("home", "A.ics", ics("A", self.um(1, 10), self.um(1, 11), "Zahnarzt"))
        echt = self.server.anfrage
        teil = ('<response><href>/123456/calendars/home/kaputt.ics</href>'
                '<status>HTTP/1.1 503 Service Unavailable</status></response>')

        def anfrage(sitzung, methode, url, koerper=None, tiefe=None, kopf=None):
            if methode == "REPORT" and b"calendar-query" in (koerper or b""):
                return 207, "", self.server._ms(teil)
            return echt(sitzung, methode, url, koerper, tiefe, kopf)
        with mock.patch.object(self.server, "anfrage", anfrage):
            d = self.fehler("server", "anlegen", "--kalender", "Privat", "--titel", "Zahnarzt",
                            "--datum", "morgen", "--von", "10:00")
            self.assertIn("Teilfehler", d["fehler"])
            self.fehler("server", "termine", "--datum", "morgen")
        self.assertNotIn("PUT", self.server.log)
        # 404 einer einzelnen Eigenschaft ist kein Teilfehler.
        k._multistatus_pruefen(self.server._ms(
            "<response><href>/x.ics</href><propstat><prop><getetag/></prop>"
            "<status>HTTP/1.1 404 Not Found</status></propstat></response>"))
        with self.assertRaises(k.Fehler):
            k._multistatus_pruefen(self.server._ms(
                "<response><href>/x.ics</href><propstat><prop><C:calendar-data/></prop>"
                "<status>HTTP/1.1 500 Internal Server Error</status></propstat></response>"))

    def test_teilfehler_in_der_kalenderliste_stoppt(self):
        # Prüfbericht Release 5, B4: Ein Kalender mit Fehlerstatus fehlt sonst still.
        echt = self.server.anfrage
        kaputt = ('<response><href>/123456/calendars/b/</href><propstat><prop><displayname/>'
                  '<resourcetype/></prop><status>HTTP/1.1 500 Internal Server Error</status></propstat></response>')

        def anfrage(sitzung, methode, url, koerper=None, tiefe=None, kopf=None):
            code, kopfzeilen, daten = echt(sitzung, methode, url, koerper, tiefe, kopf)
            if methode == "PROPFIND" and url.endswith("/calendars/"):
                daten = daten.replace(b"</multistatus>", kaputt.encode() + b"</multistatus>")
            return code, kopfzeilen, daten
        with mock.patch.object(self.server, "anfrage", anfrage):
            d = self.fehler("server", "verbindung")
        self.assertIn("Teilfehler", d["fehler"])
        # Eine einzelne nicht lesbare oder fehlende Eigenschaft ist kein Teilfehler.
        for code in ("403 Forbidden", "404 Not Found"):
            k._multistatus_pruefen(self.server._ms(
                f"<response><href>/x/</href><propstat><prop><displayname/></prop>"
                f"<status>HTTP/1.1 {code}</status></propstat></response>"), eigenschaft_ok=(403, 404))

    def test_sommerzeit_dauer_ist_echte_zeit(self):
        for tag in ("2099-03-29", "2099-10-25"):
            with self.subTest(tag=tag):
                t = self.ok("anlegen", "--kalender", "Privat", "--titel", "Test",
                            "--datum", tag, "--von", "01:30", "--dauer", 120, "--probe")["termin"]
                self.assertEqual(datetime.fromisoformat(t["ende"]) - datetime.fromisoformat(t["start"]),
                                 timedelta(minutes=120))

    def test_unmoegliche_oder_doppelte_ortszeit_stoppt(self):
        for tag in ("2099-03-29", "2099-10-25"):
            with self.subTest(tag=tag):
                self.fehler("aufruf", "anlegen", "--kalender", "Privat", "--titel", "Test",
                            "--datum", tag, "--von", "02:30", "--probe")

    def test_keine_widerspruechlichen_zeitoptionen(self):
        self.fehler("aufruf", "anlegen", "--kalender", "Privat", "--titel", "Test",
                    "--datum", "morgen", "--von", "10:00", "--tage", 2)
        self.server.ablegen("home", "A.ics", ics("A", self.um(1, 8), self.um(1, 9)))
        self.fehler("aufruf", "aendern", "--kalender", "Privat", "--id", "A",
                    "--ganztaegig", "--von", "08:00")

    def test_vergangenheit_heute_kein_schreiben(self):
        class Uhr(datetime):
            @classmethod
            def now(cls, tz):
                return cls(2030, 5, 1, 12, tzinfo=tz)

        with mock.patch.object(k, "datetime", Uhr):
            self.fehler("aufruf", "anlegen", "--kalender", "Privat", "--titel", "Test",
                        "--datum", "heute", "--von", "09:00")
        self.assertNotIn("PUT", self.server.log)

    def test_loeschen_nach_umbenennung_nicht_aus_altem_cache(self):
        self.server.ablegen("home", "A.ics", ics("A", self.um(1, 8), self.um(1, 9)))
        self.ok("verbindung")
        with mock.patch.dict(KALENDER, home="Archiv"):
            self.fehler("konfiguration", "loeschen", "--kalender", "Privat", "--id", "A")
        self.assertNotIn("DELETE", self.server.log)

    def test_schreiben_mehrdeutiger_name_stoppt(self):
        with mock.patch.dict(KALENDER, other="Privat"):
            self.fehler("konfiguration", "anlegen", "--kalender", "Privat",
                        "--datum", "morgen", "--titel", "Test")
        self.assertFalse(self.server.res)

    def test_fremder_kalender_in_ids_kein_delete(self):
        self.server.ablegen("muell", "A.ics", ics("A", self.um(1, 8), self.um(1, 9)))
        k.ids_merken("konto@example.invalid", {"A": {"kalender": "Privat",
                     "href": HOST + HOME + "muell/A.ics"}})
        self.assertNotEqual(self.lauf("loeschen", "--kalender", "Privat", "--id", "A")[0], 0)
        self.assertNotIn("DELETE", self.server.log)

    def test_alarm_uid_bezeichnet_nicht_den_termin(self):
        alarm = "BEGIN:VALARM\r\nUID:B\r\nACTION:DISPLAY\r\nTRIGGER:-PT5M\r\nEND:VALARM\r\n"
        self.server.ablegen("home", "A.ics", ics("A", self.um(1, 8), self.um(1, 9), extra=alarm))
        self.fehler("nicht_gefunden", "loeschen", "--kalender", "Privat", "--id", "B")
        self.assertNotIn("DELETE", self.server.log)

    def test_keine_aenderung_bei_zwei_uid_treffern(self):
        for name in ("eins.ics", "zwei.ics"):
            self.server.ablegen("home", name, ics("A", self.um(1, 8), self.um(1, 9)))
        self.fehler("konflikt", "loeschen", "--kalender", "Privat", "--id", "A")
        self.assertNotIn("DELETE", self.server.log)

    def test_umzug_ohne_put_bestaetigung_behaelt_original(self):
        for status in (404, 412, 202, 207):
            with self.subTest(status=status):
                self.server.ablegen("home", "A.ics", ics("A", self.um(1, 8), self.um(1, 9)))
                echt = self.server.anfrage

                def antwort(sitzung, methode, *a, **kw):
                    if methode == "PUT":
                        return status, "", b""
                    return echt(sitzung, methode, *a, **kw)
                with mock.patch.object(self.server, "anfrage", antwort):
                    code, _ = self.lauf("verschieben", "--kalender", "Privat", "--id", "A",
                                        "--in-kalender", "Arbeit")
                self.assertIn(HOST + HOME + "home/A.ics", self.server.res)
                self.assertNotEqual(code, 0)

    def test_umzug_ziel_vor_delete_noch_vorhanden(self):
        self.server.ablegen("home", "A.ics", ics("A", self.um(1, 8), self.um(1, 9)))
        echt = self.server.anfrage

        def anderer_client(sitzung, methode, url, *a, **kw):
            ergebnis = echt(sitzung, methode, url, *a, **kw)
            if methode == "PUT":
                del self.server.res[url]
            return ergebnis
        with mock.patch.object(self.server, "anfrage", anderer_client):
            code, _ = self.lauf("verschieben", "--kalender", "Privat", "--id", "A",
                                "--in-kalender", "Arbeit")
        self.assertIn(HOST + HOME + "home/A.ics", self.server.res)
        self.assertNotEqual(code, 0)

    def test_umzug_abbruch_vor_delete_keine_zweite_kopie(self):
        self.server.ablegen("home", "A.ics", ics("A", self.um(1, 8), self.um(1, 9)))
        echt = self.server.anfrage

        def abbruch(sitzung, methode, *a, **kw):
            if methode == "DELETE":
                raise k.Fehler("Abbruch", "netzwerk")
            return echt(sitzung, methode, *a, **kw)
        args = ("verschieben", "--kalender", "Privat", "--id", "A", "--in-kalender", "Arbeit")
        with mock.patch.object(self.server, "anfrage", abbruch):
            self.assertNotEqual(self.lauf(*args)[0], 0)
        self.assertEqual(len(self.server.res), 2)
        self.assertNotEqual(self.lauf(*args)[0], 0)
        self.assertEqual(len(self.server.res), 2)
        self.assertIn(HOST + HOME + "home/A.ics", self.server.res)

    def test_loeschen_kein_erfolg_bei_unklarer_antwort(self):
        self.server.ablegen("home", "A.ics", ics("A", self.um(1, 8), self.um(1, 9)))
        echt = self.server.anfrage

        def unklar(sitzung, methode, *a, **kw):
            if methode == "DELETE":
                return 412, "", b""
            return echt(sitzung, methode, *a, **kw)
        with mock.patch.object(self.server, "anfrage", unklar):
            self.assertNotEqual(self.lauf("loeschen", "--kalender", "Privat", "--id", "A")[0], 0)

    def neu(self, *extra):
        return self.ok("anlegen", "--kalender", "Privat", "--titel", "TEST", "--datum", "uebermorgen",
                       "--von", "06:10", "--dauer", "20", "--ort", "Test; Raum 1, EG", *extra)

    def test_kompletter_ablauf(self):
        """Entspricht dem 14-Schritte-Schreibtest gegen das echte iCloud."""
        self.assertTrue(self.neu("--probe")["probe"])
        self.assertEqual(self.server.res, {})
        self.assertTrue(self.neu("--erinnerung", "5")["angelegt"])
        self.assertTrue(self.neu()["bereits_vorhanden"])
        t = self.ok("termine", "--datum", "uebermorgen", "--kalender", "Privat")["termine"][0]
        self.assertEqual((t["uhrzeit"], t["ort"], t["erinnerungen_min"]), ("06:10–06:30", "Test; Raum 1, EG", [5]))
        uid = t["id"]
        d = self.ok("aendern", "--kalender", "Privat", "--id", uid, "--titel", "TEST geändert", "--probe")
        self.assertEqual((d["vorher"]["titel"], d["nachher"]["titel"], d["geaendert"]), ("TEST", "TEST geändert", False))
        self.ok("aendern", "--kalender", "Privat", "--id", uid, "--titel", "TEST geändert")
        d = self.ok("verschieben", "--kalender", "Privat", "--id", uid, "--von", "06:40")
        self.assertEqual((d["nachher"]["uhrzeit"], d["nachher"]["erinnerungen_min"]), ("06:40–07:00", [5]))
        d = self.ok("verschieben", "--kalender", "Privat", "--id", uid, "--in-kalender", "Arbeit")
        neue = d["nachher"]["id"]
        self.assertNotEqual(neue, uid)
        d = self.ok("termine", "--datum", "uebermorgen", "--kalender", "Privat,Arbeit")
        self.assertEqual([(t["kalender"], t["titel"]) for t in d["termine"]], [("Arbeit", "TEST geändert")])
        self.assertFalse(self.ok("loeschen", "--kalender", "Arbeit", "--id", neue, "--probe")["geloescht"])
        self.assertTrue(self.ok("löschen", "--kalender", "Arbeit", "--id", neue)["geloescht"])
        self.assertEqual(self.server.res, {})
        self.fehler("nicht_gefunden", "loeschen", "--kalender", "Arbeit", "--id", neue)
        self.fehler("aufruf", "loeschen", "--kalender", "Abfallkalender", "--id", "egal")
        self.assertNotIn("REPORT:text-match", self.server.log)
        self.assertEqual(oct(k.IDS.stat().st_mode & 0o777), "0o600")

    def test_aenderung_erhaelt_unbekannte_felder(self):
        self.neu("--notiz", "Zeile 1\nZeile 2", "--erinnerung", "10")
        uid = self.ok("termine", "--datum", "uebermorgen")["termine"][0]["id"]
        self.ok("verschieben", "--kalender", "Privat", "--id", uid, "--datum", "morgen")
        gespeichert = next(iter(self.server.res.values()))["ics"]
        self.assertIn("DESCRIPTION:Zeile 1\\nZeile 2", gespeichert)
        self.assertIn("TRIGGER:-PT10M", gespeichert)
        self.assertIn("SEQUENCE:1", gespeichert)
        t = self.ok("termine", "--datum", "morgen")["termine"][0]
        self.assertEqual(t["uhrzeit"], "06:10–06:30")

    def test_ganztaegig_und_zurueck(self):
        self.neu()
        uid = self.ok("termine", "--datum", "uebermorgen")["termine"][0]["id"]
        d = self.ok("aendern", "--kalender", "Privat", "--id", uid, "--ganztaegig", "--tage", "2")
        self.assertTrue(d["nachher"]["ganztaegig"])
        d = self.ok("aendern", "--kalender", "Privat", "--id", uid, "--von", "18:00", "--bis", "20:00")
        self.assertEqual(d["nachher"]["uhrzeit"], "18:00–20:00")
        self.fehler("aufruf", "aendern", "--kalender", "Privat", "--id", uid, "--bis", "10:00")
        self.fehler("aufruf", "aendern", "--kalender", "Privat", "--id", uid)

    def test_eingabepruefung_beim_anlegen(self):
        self.fehler("aufruf", "anlegen", "--kalender", "Privat", "--titel", "X", "--datum", "gestern")
        self.fehler("aufruf", "anlegen", "--kalender", "Abfallkalender", "--titel", "X", "--datum", "morgen")
        self.fehler("aufruf", "anlegen", "--kalender", "Privat", "--titel", "X", "--datum", "morgen",
                    "--von", "10:00", "--bis", "09:00")
        self.assertEqual(self.server.log, [])

    def test_termine_aus_der_apple_app(self):
        """Adresse weicht von <id>.ics ab: gemerkte Adresse, sonst Zeitraumsuche."""
        self.server.ablegen("fam", "ABC123.ics", ics("apple-1@icloud", self.um(1, 15), self.um(1, 16), "Zahnarzt"))
        self.server.ablegen("fam", "XYZ987.ics", ics("apple-2@icloud", self.um(1, 17), self.um(1, 18), "Friseur"))
        self.ok("termine", "--datum", "morgen", "--kalender", "Familie")
        self.server.log.clear()
        self.ok("aendern", "--kalender", "Familie", "--id", "apple-1@icloud", "--ort", "Praxis")
        self.assertEqual(self.server.log, ["PROPFIND"] * 3 + ["REPORT:multiget", "PUT"])
        k.IDS.unlink()
        self.server.log.clear()
        self.ok("loeschen", "--kalender", "Familie", "--id", "apple-2@icloud")
        self.assertEqual(self.server.log, ["PROPFIND"] * 3 + ["REPORT:multiget", "REPORT:zeitraum", "DELETE"])

    def test_konflikt_bei_paralleler_aenderung(self):
        self.neu()
        uid = self.ok("termine", "--datum", "uebermorgen")["termine"][0]["id"]
        self.server.fremd_aendern = True
        self.fehler("konflikt", "aendern", "--kalender", "Privat", "--id", uid, "--titel", "Neu")
        self.fehler("konflikt", "loeschen", "--kalender", "Privat", "--id", uid)
        self.assertEqual(len(self.server.res), 1)

    def test_serie_und_einladung_gesperrt(self):
        self.server.ablegen("fam", "s.ics", ics("SERIE", self.um(1, 8), self.um(1, 9), "Serie",
                                                 "RRULE:FREQ=WEEKLY\r\n"))
        self.server.ablegen("fam", "e.ics", ics("EINL", self.um(1, 8), self.um(1, 9), "Meeting",
                                                 "ORGANIZER:mailto:chef@example.invalid\r\n"
                                                 "ATTENDEE:mailto:ich@example.invalid\r\n"))
        self.fehler("nicht_erlaubt", "loeschen", "--kalender", "Familie", "--id", "SERIE")
        self.fehler("nicht_erlaubt", "verschieben", "--kalender", "Familie", "--id", "EINL", "--von", "12:00")
        self.assertEqual(len(self.server.res), 2)


class HttpSchicht(unittest.TestCase):
    """Sitzung.anfrage gegen ein nachgebautes urlopen."""
    def test_keine_schreibweiterleitung(self):
        erg, aufrufe = self.ablauf([self.fehler(307, Location="/anderer/b.ics"), self.Antwort()],
                                   methode="DELETE", url=HOST + HOME + "home/a.ics",
                                   kopf={"If-Match": '"abc"'})
        self.assertIsInstance(erg, k.Fehler)
        self.assertEqual(len(aufrufe), 1)

    def test_schreiben_verlangt_einzelnen_starken_etag(self):
        for wert in ("*", 'W/"abc"', '"a", "b"'):
            with self.subTest(wert=wert):
                erg, aufrufe = self.ablauf([self.Antwort()], methode="DELETE",
                                           url=HOST + HOME + "home/a.ics", kopf={"If-Match": wert})
                self.assertIsInstance(erg, k.Fehler)
                self.assertEqual(aufrufe, [])


    def setUp(self):
        p = mock.patch.object(k, "WIEDERHOLEN_NACH_S", 0)
        p.start()
        self.addCleanup(p.stop)

    @staticmethod
    def kopf(**werte):
        m = email.message.Message()
        for name, wert in werte.items():
            m[name] = wert
        return m

    def fehler(self, code, **h):
        return urllib.error.HTTPError("x", code, "m", self.kopf(**h), io.BytesIO())

    class Antwort:
        status = 207
        headers = email.message.Message()

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self, n=-1):
            return b"<ok/>"

    def ablauf(self, folge, methode="REPORT", url="https://p42-caldav.icloud.com/a/b/", **kw):
        aufrufe = []

        def urlopen(req, timeout):
            aufrufe.append((req.get_method(), req.full_url))
            x = folge.pop(0)
            if isinstance(x, Exception):
                raise x
            return x

        with mock.patch.object(k.urllib.request, "urlopen", urlopen):
            try:
                return k.Sitzung("u", "p").anfrage(methode, url, **kw), aufrufe
            except k.Fehler as e:
                return e, aufrufe

    def test_ein_zweiter_versuch(self):
        erg, aufrufe = self.ablauf([self.fehler(503), self.Antwort()])
        self.assertEqual((erg[0], len(aufrufe)), (207, 2))
        erg, aufrufe = self.ablauf([self.fehler(503), self.fehler(503)])
        self.assertEqual((erg.art, len(aufrufe)), ("server", 2))
        erg, aufrufe = self.ablauf([urllib.error.URLError("dns"), urllib.error.URLError("dns")])
        self.assertEqual((erg.art, len(aufrufe)), ("netzwerk", 2))

    def test_401_sofort_ohne_wiederholung(self):
        erg, aufrufe = self.ablauf([self.fehler(401), self.Antwort()])
        self.assertEqual((erg.art, len(aufrufe)), ("anmeldung", 1))

    def test_weiterleitungen(self):
        erg, aufrufe = self.ablauf([self.fehler(301, Location="/neu/"), self.Antwort()])
        self.assertEqual(aufrufe[-1][1], "https://p42-caldav.icloud.com/neu/")
        erg, aufrufe = self.ablauf([self.fehler(302, Location="https://boese.example/")])
        self.assertIn("nicht erlaubt", str(erg))
        erg, _ = self.ablauf([self.fehler(301, Location="/x/")] * 5)
        self.assertIn("Zu viele", str(erg))

    def test_schreibsperren(self):
        s = k.Sitzung("u", "p")
        for methode, kopf, url in (("PUT", {}, "a.ics"), ("PUT", {"If-Match": " "}, "a.ics"),
                                   ("DELETE", {}, "a.ics"), ("PUT", {"If-None-Match": "*"}, ""),
                                   ("MOVE", {}, "a.ics"), ("POST", {}, "a.ics")):
            with self.assertRaises(k.Fehler):
                s.anfrage(methode, "https://p42-caldav.icloud.com/1/x/" + url, b"", kopf=kopf)

    def test_put_wiederholung_mit_412_gilt_als_angekommen(self):
        erg, aufrufe = self.ablauf([self.fehler(503), self.fehler(412)], methode="PUT",
                                   url="https://p42-caldav.icloud.com/1/x/a.ics",
                                   koerper=b"x", kopf={"If-None-Match": "*"})
        self.assertEqual((erg[0], len(aufrufe)), (412, 2))


    def echte_antwort(self, inhalt, laenge=None):
        """HTTPResponse der Standardbibliothek, ohne Netz."""
        class Buchse:
            def makefile(self, *a, **kw):
                return io.BytesIO(b"HTTP/1.1 207 X\r\nContent-Length: %d\r\n\r\n" % (laenge or len(inhalt)) + inhalt)
        ant = k.http.client.HTTPResponse(Buchse())
        ant.begin()
        return ant

    def test_antwort_mit_grenze_und_abbruch(self):
        with mock.patch.object(k, "MAX_ANTWORT", 100):
            erg, aufrufe = self.ablauf([self.echte_antwort(b"x" * 100)])
            self.assertEqual((erg[2], len(aufrufe)), (b"x" * 100, 1))
            erg, aufrufe = self.ablauf([self.echte_antwort(b"x" * 101)])
            self.assertEqual((erg.art, len(aufrufe)), ("server", 1))
            self.assertIn("größer als", str(erg))
            # Nach einem PUT zählt nur der Status, der Termin ist schon gespeichert.
            erg, _ = self.ablauf([self.echte_antwort(b"x" * 101)], methode="PUT", url=HOST + HOME + "home/a.ics",
                                 koerper=b"x", kopf={"If-None-Match": "*"})
            self.assertEqual(erg[0], 207)
        # Bestätigt, dann Abbruch im ungenutzten Text: nie ein zweites Mal senden.
        for methode, kopf in (("PUT", {"If-None-Match": "*"}), ("DELETE", {"If-Match": '"abc"'})):
            erg, aufrufe = self.ablauf([self.echte_antwort(b"<halb", 50), self.fehler(412)], methode=methode,
                                       url=HOST + HOME + "home/a.ics", koerper=b"x", kopf=kopf)
            self.assertEqual((erg[0], len(aufrufe)), (207, 1), methode)
        # Abbruch mitten in der Antwort: zweiter Versuch, nie die halbe Antwort liefern.
        erg, aufrufe = self.ablauf([self.echte_antwort(b"<halb", 50), self.echte_antwort(b"<ok/>")])
        self.assertEqual((erg[2], len(aufrufe)), (b"<ok/>", 2))


class Parser(unittest.TestCase):
    BEGINN = "DTSTART:20261231T100000Z\r\n"

    @staticmethod
    def termin(uid, inhalt, ende="END:VEVENT\r\n"):
        return f"BEGIN:VEVENT\r\nUID:{uid}\r\n{inhalt}{ende}"

    def test_defekter_termin_verdeckt_keinen_anderen(self):
        b, gut = self.BEGINN, self.termin("gut", self.BEGINN)
        for name, schlecht in {
            "Dauer in Tagen": self.termin("x", b + "DURATION:P99999999999D\r\n"),
            "Dauer in Wochen": self.termin("x", b + "DURATION:-P999999999999W\r\n"),
            "Ende über Datumsbereich": self.termin("x", b + "DURATION:P9999999D\r\n"),
            "Beginn 9999": self.termin("x", "DTSTART:99991231T235900Z\r\n"),
            "DTEND 9999": self.termin("x", b + "DTEND:99991231T235900Z\r\n"),
            "ganztägig 9999": self.termin("x", "DTSTART;VALUE=DATE:99991231\r\nDURATION:P1D\r\n"),
            "Jahr 1 östlich": self.termin("x", "DTSTART;TZID=Asia/Tokyo:00010101T000000\r\n"),
            "ohne Beginn": self.termin("x", ""),
            "ohne Ende": self.termin("x", b, ende=""),
            "fremdes Ende": self.termin("x", b + "BEGIN:VALARM\r\nSTATUS:CANCELLED\r\nEND:VLOCATION\r\n"),
            "Erinnerung offen": self.termin("x", b + "BEGIN:VALARM\r\nTRIGGER:-PT5M\r\n"),
        }.items():
            for text in (schlecht + gut, gut + schlecht):
                with self.subTest(name, zuerst=text[:20]):
                    termine, defekt = k._ics_auswerten(f"BEGIN:VCALENDAR\r\n{text}END:VCALENDAR\r\n", "K")
                    self.assertEqual(([t["id"] for t in termine], defekt), (["gut"], 1))

    def test_feldname_wie_interner_speicher_stoert_nicht(self):
        # Prüfbericht Runde 4, K1.
        alarm = "BEGIN:VALARM\r\nTRIGGER:-PT5M\r\nEND:VALARM\r\n"
        for feld in ("_ALARME", "_alarme", "_Alarme"):
            for text, minuten in ((f"{feld}:x\r\n" + alarm, [5]), (alarm + f"{feld};A=B:x\r\n", [5]), (f"{feld}:x\r\n", None)):
                with self.subTest(text[:20]):
                    termine, defekt = k._ics_auswerten(self.termin("x", self.BEGINN + text) + self.termin("gut", self.BEGINN), "K")
                    self.assertEqual(([t["id"] for t in termine], defekt), (["x", "gut"], 0))
                    self.assertEqual(termine[0].get("erinnerungen_min"), minuten)

    def test_unsinnige_erinnerung_laesst_termin_lesbar(self):
        text = self.termin("x", self.BEGINN + "BEGIN:VALARM\r\nTRIGGER:-P99999999999D\r\nEND:VALARM\r\n"
                           "BEGIN:VALARM\r\nTRIGGER:-PT5M\r\nEND:VALARM\r\n")
        (t,), defekt = k._ics_auswerten(text, "K")
        self.assertEqual((t["erinnerungen_min"], defekt), ([5], 0))

    def test_entfalten_ist_linear(self):
        # Linear unter 0,1 s, quadratisch weit über 10 s. Rechenzeit statt Uhrzeit, damit Last nicht stört.
        import time as uhr
        text = "DESCRIPTION:a" + "\n bbbbbbbbbb" * 300_000
        beginn = uhr.process_time()
        zeile, = k._entfalten(text)
        self.assertLess(uhr.process_time() - beginn, 5)
        self.assertEqual(zeile, "DESCRIPTION:a" + "bbbbbbbbbb" * 300_000)

    def test_escapes_hin_und_zurueck(self):
        text = "Treffen; Raum 3, 2. OG\nBitte pünktlich \\ danke"
        self.assertEqual(k._text_dekodieren(k._ics_escape(text)), text)

    def test_falten_utf8(self):
        zeile = "SUMMARY:" + "ä" * 60
        gefaltet = k._falten(zeile)
        self.assertTrue(all(len(z.encode()) <= 75 for z in gefaltet.split("\r\n")))
        self.assertEqual(k._entfalten(gefaltet), [zeile])

    def test_keine_python_warnungen(self):
        import warnings
        quelle = Path(k.__file__).read_text(encoding="utf-8")
        with warnings.catch_warnings():
            warnings.simplefilter("error")
            compile(quelle, "icloud_kalender.py", "exec")


class Zugang(Basis):
    KENNWORT = "wxyz-abcd-efgh-ijkl"

    def setUp(self):
        super().setUp()
        k.ZUGANG.unlink()
        self.upload = self.tmp / "upload"
        self.upload.mkdir()

    def _zip(self, name, dateien):
        import zipfile
        ziel = self.upload / name
        with zipfile.ZipFile(ziel, "w") as zf:
            for n, inhalt in dateien.items():
                zf.writestr(n, inhalt)
        return ziel

    def test_zip_einlesen_ohne_kennwort_in_ausgabe(self):
        datei = self._zip("zugang.zip", {"zugang.json": json.dumps(
            {"apple_id": "person@example.invalid", "app_kennwort": self.KENNWORT}), "__MACOSX/._zugang.json": "x"})
        code, d = self.lauf("zugang", "--einlesen", datei)
        self.assertEqual((code, d["zugang"], d["benutzer"]), (0, "gespeichert", "p…@…"))
        self.assertNotIn(self.KENNWORT, json.dumps(d))
        self.assertEqual(k.ZUGANG.stat().st_mode & 0o777, 0o600)
        self.assertEqual(k.zugang_laden(), ("person@example.invalid", self.KENNWORT))
        self.ok("verbindung")

    def test_eigenes_kalenderkennwort_und_altes_format(self):
        datei = self.upload / "z.json"
        datei.write_text(json.dumps({"benutzername": "person@example.invalid", "app_kennwort": "aaaa-bbbb-cccc-dddd",
                                     "app_kennwort_kalender": self.KENNWORT}), encoding="utf-8")
        self.ok("zugang", "--einlesen", datei)
        self.assertEqual(k.zugang_laden()[1], self.KENNWORT)

    def test_ungueltig_schreibt_nichts(self):
        gut = {"apple_id": "person@example.invalid", "app_kennwort": self.KENNWORT}
        for name, dateien in {"zwei": {"a.json": json.dumps(gut), "b.json": json.dumps(gut)},
                              "apple_passwort": {"z.json": json.dumps({**gut, "app_kennwort": "Geheim123!"})},
                              "kaputt": {"z.json": "{"}}.items():
            with self.subTest(name):
                d = self.fehler("konfiguration", "zugang", "--einlesen", self._zip(name + ".zip", dateien))
                self.assertNotIn(self.KENNWORT, json.dumps(d))
                self.assertFalse(k.ZUGANG.exists())


class ZugangVariablen(Basis):
    """Ohne zugang.json aus ICLOUD_KONTO und ICLOUD_APP_PASSWORT. Eine vorhandene Datei gilt immer."""
    KONTO, KENNWORT = "bot@example.invalid", "wxyz-abcd-efgh-ijkl"

    def variablen(self, konto=KONTO, kennwort=KENNWORT):
        werte = {n: w for n, w in zip(k.ZUGANG_VARIABLEN, (konto, kennwort)) if w is not None}
        p = mock.patch.dict(os.environ, werte)
        p.start()
        self.addCleanup(p.stop)

    def lauf(self, *argv):
        code, d = super().lauf(*argv)
        text = json.dumps(d, ensure_ascii=False)
        for geheim in (self.KENNWORT, self.KENNWORT.replace("-", ""), self.KONTO):
            self.assertNotIn(geheim, text)
        return code, d

    def keine_spuren(self):
        self.assertFalse(k.ZUGANG.exists())
        self.assertFalse(Path(os.environ["ICLOUD_MUSE_SCHLUESSEL"]).parent.exists())
        for p in self.tmp.rglob("*"):
            if p.is_file():
                inhalt = p.read_text(encoding="utf-8")
                self.assertNotIn(self.KENNWORT, inhalt, p.name)
                self.assertNotIn(self.KONTO, inhalt, p.name)

    def test_ohne_datei_gelten_beide_variablen(self):
        k.ZUGANG.unlink()
        self.variablen()
        d = self.ok("verbindung")
        self.assertEqual((d["zugang"], d["zugang_verschluesselt"]), ("variable", None))
        self.assertEqual(k.zugang_laden(), (self.KONTO, self.KENNWORT))
        self.ok("termine", "--datum", "heute")
        self.ok("einrichten", "--fragen")
        self.ok("anlegen", "--kalender", "Privat", "--titel", "Test", "--datum", "morgen")
        self.keine_spuren()

    def test_ohne_zustandsordner(self):
        shutil.rmtree(self.zustand)
        self.variablen()
        self.assertEqual(self.ok("verbindung")["zugang"], "variable")
        self.keine_spuren()

    def test_leerraum_wird_entfernt(self):
        k.ZUGANG.unlink()
        self.variablen(f" {self.KONTO}\n", " wxyz abcd\tefgh ijkl\n")
        self.assertEqual(k.zugang_laden(), (self.KONTO, "wxyzabcdefghijkl"))

    def test_unvollstaendig_nennt_die_fehlende(self):
        k.ZUGANG.unlink()
        for konto, kennwort, fehlt in ((None, self.KENNWORT, "ICLOUD_KONTO fehlt"), ("  ", self.KENNWORT, "ICLOUD_KONTO fehlt"),
                                       (self.KONTO, None, "ICLOUD_APP_PASSWORT fehlt"),
                                       (self.KONTO, "", "ICLOUD_APP_PASSWORT fehlt"),
                                       (None, None, "Keine Zugangsdaten"), ("", " ", "Keine Zugangsdaten")):
            with self.subTest(konto=konto, kennwort=kennwort), \
                    mock.patch.dict(os.environ, {n: w for n, w in zip(k.ZUGANG_VARIABLEN, (konto, kennwort)) if w is not None}):
                self.assertIn(fehlt, self.fehler("konfiguration", "verbindung")["fehler"])
        self.assertEqual(self.server.log, [])
        self.keine_spuren()

    def test_ungueltige_werte_stoppen_vor_der_anmeldung(self):
        k.ZUGANG.unlink()
        for konto, kennwort, name in ((self.KONTO, "geheim", "ICLOUD_APP_PASSWORT"), (self.KONTO, "x" * 20, "ICLOUD_APP_PASSWORT"),
                                      ("kein-konto", self.KENNWORT, "ICLOUD_KONTO"), ("a@b.de\x00", self.KENNWORT, "ICLOUD_KONTO"),
                                      (f"{self.KENNWORT}@example.invalid", self.KENNWORT, "ICLOUD_KONTO")):
            if "\x00" in konto:
                konto = konto.replace("\x00", "\x01")  # Umgebungsvariablen können kein Nullbyte enthalten
            with self.subTest(konto=konto, kennwort=kennwort), \
                    mock.patch.dict(os.environ, dict(zip(k.ZUGANG_VARIABLEN, (konto, kennwort)))):
                d = self.fehler("konfiguration", "verbindung")
                self.assertTrue(d["fehler"].startswith(name), d)
                self.assertNotIn(kennwort, d["fehler"])
        self.assertEqual(self.server.log, [])

    def test_vorhandene_datei_gilt_immer(self):
        self.ok("verbindung")  # stellt die Klartextdatei um, wie bisher
        vorher = k.ZUGANG.read_bytes()
        ohne = self.ok("verbindung")
        self.assertEqual((ohne["zugang"], ohne["zugang_verschluesselt"]), ("verschluesselt", True))
        for konto, kennwort in ((self.KONTO, self.KENNWORT), (self.KONTO, None), (None, self.KENNWORT), ("", "falsch")):
            with self.subTest(konto=konto, kennwort=kennwort), \
                    mock.patch.dict(os.environ, {n: w for n, w in zip(k.ZUGANG_VARIABLEN, (konto, kennwort)) if w is not None}):
                self.assertEqual(self.ok("verbindung"), ohne)
                self.assertEqual(k.zugang_laden(), ("konto@example.invalid", "abcd-efgh-ijkl-mnop"))
        self.assertEqual(k.ZUGANG.read_bytes(), vorher)

    def test_unbrauchbare_datei_weicht_nicht_auf_variablen_aus(self):
        self.variablen()
        def kaputt():
            k.ZUGANG.write_text("{", encoding="utf-8")
        def leer():
            k.ZUGANG.write_text("", encoding="utf-8")
        def rechte():
            k.ZUGANG.chmod(0o644)
        def link_ins_leere():
            k.ZUGANG.unlink()
            k.ZUGANG.symlink_to(self.tmp / "fehlt")
        def ordner():
            k.ZUGANG.unlink()
            k.ZUGANG.mkdir()
        for fall in (kaputt, leer, rechte, link_ins_leere, ordner):
            with self.subTest(fall.__name__):
                fall()
                self.server.log.clear()
                code, d = self.lauf("verbindung")
                self.assertEqual((code, d["ok"]), (1, False), d)
                self.assertEqual(self.server.log, [])

    def test_verlinkter_zustandsordner_ohne_datei_stoppt(self):
        k.ZUGANG.unlink()
        self.variablen()
        link = self.tmp / "link"
        link.symlink_to(self.zustand)
        with mock.patch.object(k, "ZUGANG", link / "zugang.json"):
            self.assertIn("Symlinks", self.fehler("konfiguration", "verbindung")["fehler"])

    def test_kontowechsel_nutzt_keinen_fremden_cache(self):
        k.ZUGANG.unlink()
        self.variablen()
        self.ok("verbindung")
        self.assertIsNotNone(k.cache_laden(self.KONTO))
        self.assertIsNone(k.cache_laden("anderes@example.invalid"))

    def test_abgelehnte_anmeldung_nennt_die_quelle(self):
        k.ZUGANG.unlink()
        self.variablen()
        k.zugang_laden()
        antwort = urllib.error.HTTPError("https://caldav.icloud.com/", 401, "nein", {}, io.BytesIO(b""))
        self.addCleanup(antwort.close)
        self.patches[-1].stop()  # echte HTTP-Schicht, ohne Netz
        try:
            sitzung = k.Sitzung(self.KONTO, self.KENNWORT)
            with mock.patch.object(k.urllib.request, "urlopen", side_effect=antwort), self.assertRaises(k.Fehler) as f:
                sitzung.anfrage("PROPFIND", "https://caldav.icloud.com/")
        finally:
            self.patches[-1].start()
        self.assertEqual(f.exception.art, "anmeldung")
        self.assertIn("ICLOUD_APP_PASSWORT", str(f.exception))
        self.assertNotIn(self.KENNWORT, str(f.exception))
        self.assertNotIn(self.KONTO, str(f.exception))


class ZugangPruefbericht(Zugang):
    """Regressionstests aus der externen Prüfung von 1.6.0 (Befunde 3, 6, 7, 11)."""
    def daten(self, adresse="a@example.invalid"):
        return json.dumps({"apple_id": adresse, "app_kennwort": self.KENNWORT})

    def test_passwort_in_adresse_abgelehnt(self):
        d = self.fehler("konfiguration", "zugang", "--einlesen",
                        self._zip("a.zip", {"a.json": self.daten("a@" + self.KENNWORT + ".invalid")}))
        self.assertNotIn(self.KENNWORT, json.dumps(d))
        self.assertFalse(k.ZUGANG.exists())

    def test_json_unter_macosx_zaehlt_mit(self):
        self.fehler("konfiguration", "zugang", "--einlesen",
                    self._zip("a.zip", {"a.json": self.daten(), "__MACOSX/b.json": self.daten()}))

    def test_zustand_als_symlink_abgelehnt(self):
        ziel = self.tmp / "fremd"
        self.zustand.rename(ziel)
        self.zustand.symlink_to(ziel, target_is_directory=True)
        self.fehler("konfiguration", "zugang", "--einlesen", self._zip("a.zip", {"a.json": self.daten()}))
        self.assertFalse((ziel / "zugang.json").exists())

    def test_symlink_upload_abgelehnt(self):
        q = self.upload / "q.json"
        q.write_text(self.daten(), encoding="utf-8")
        link = self.upload / "link.json"
        link.symlink_to(q)
        self.fehler("konfiguration", "zugang", "--einlesen", link)
        self.assertFalse(k.ZUGANG.exists())


class ZugangVerschluesselt(Basis):
    KENNWORT = "abcd-efgh-ijkl-mnop"

    def test_klartext_wird_beim_ersten_lauf_umgestellt(self):
        self.assertIn(self.KENNWORT, k.ZUGANG.read_text(encoding="utf-8"))
        d = self.ok("verbindung")
        self.assertTrue(d["zugang_verschluesselt"])
        text = k.ZUGANG.read_text(encoding="utf-8")
        self.assertNotIn(self.KENNWORT, text)
        self.assertNotIn(self.KENNWORT.replace("-", ""), text)
        self.assertEqual(k.ZUGANG.stat().st_mode & 0o777, 0o600)
        self.assertEqual(k.zugang_laden(), ("konto@example.invalid", self.KENNWORT))
        self.assertTrue(self.ok("verbindung")["zugang_verschluesselt"])

    def test_veraenderung_und_fehlender_schluessel(self):
        self.ok("verbindung")
        echt = json.loads(k.ZUGANG.read_text(encoding="utf-8"))
        k.ZUGANG.write_text(json.dumps({**echt, "benutzername": "andere@example.invalid"}), encoding="utf-8")
        d = self.fehler("konfiguration", "verbindung")
        self.assertNotIn(self.KENNWORT, json.dumps(d))
        k.ZUGANG.write_text(json.dumps(echt), encoding="utf-8")
        Path(os.environ["ICLOUD_MUSE_SCHLUESSEL"]).unlink()
        d = self.fehler("konfiguration", "verbindung")
        self.assertIn("Schlüssel", d["fehler"] if "fehler" in d else json.dumps(d, ensure_ascii=False))


class ZugangPruefbericht16(Basis):
    """Regressionstests aus den Prüfungen von 1.7.0 (Antigravity und ChatGPT)."""
    def test_doppelte_json_felder_stoppen(self):
        self.schreibe({"benutzername": "a@example.invalid", "app_kennwort": self.KENNWORT})
        k.zugang_laden()
        p = k.ZUGANG
        p.write_text(p.read_text(encoding="utf-8").replace('{', '{"format": 99,', 1), encoding="utf-8")
        with self.assertRaises(k.Fehler):
            k.zugang_laden()

    def test_format_2_kontofeld_fest(self):
        self.schreibe({"benutzername": "a@example.invalid", "app_kennwort": self.KENNWORT})
        k.zugang_laden()
        p = k.ZUGANG
        daten = json.loads(p.read_text(encoding="utf-8"))
        daten["konto"] = daten.pop("benutzername")
        p.write_text(json.dumps(daten), encoding="utf-8")
        with self.assertRaises(k.Fehler):
            k.zugang_laden()

    def test_nicht_kanonisches_base64_stoppt(self):
        self.schreibe({"benutzername": "a@example.invalid", "app_kennwort": self.KENNWORT})
        k.zugang_laden()
        p = k.ZUGANG
        daten = json.loads(p.read_text(encoding="utf-8"))
        v = daten["app_kennwort_verschluesselt"]
        # Andere Schreibweise mit unverändertem dekodiertem letztem Byte.
        nonce = v["nonce"]
        v["nonce"] = nonce[:-3] + dict(zip("AQgw", "BRhx"))[nonce[-3]] + "=="
        p.write_text(json.dumps(daten), encoding="utf-8")
        with self.assertRaises(k.Fehler):
            k.zugang_laden()

    def test_upload_mit_vielen_trennzeichen_in_adresse(self):
        pw = "abc-def-ghi-jk--"
        p = self.tmp / "eingabe.json"
        p.write_text(json.dumps({"apple_id": pw + "@example.invalid", "app_kennwort": pw}), encoding="utf-8")
        self.assertEqual(self.lauf("zugang", "--einlesen", p)[0], 1)

    def test_upload_ist_zugangsdatei(self):
        self.schreibe({"benutzername": "a@example.invalid", "app_kennwort": self.KENNWORT})
        p = k.ZUGANG
        vorher = p.read_bytes()
        self.assertEqual(self.lauf("zugang", "--einlesen", p)[0], 1)
        self.assertEqual(p.read_bytes(), vorher)

    def test_schluessel_unter_zustand(self):
        self.schreibe({"benutzername": "a@example.invalid", "app_kennwort": self.KENNWORT})
        p = k.ZUGANG
        schluessel = p.parent / "privat" / "schluessel"
        with mock.patch.dict(os.environ, ICLOUD_MUSE_SCHLUESSEL=str(schluessel)):
            with self.assertRaises(k.Fehler):
                k._schluessel_getrennt(p)

    KENNWORT = "abcd-efgh-ijkl-mnop"
    NEU = "qrst-uvwx-yzab-cdef"

    def schreibe(self, d):
        k.ZUGANG.write_text(json.dumps(d), encoding="utf-8")
        k.ZUGANG.chmod(0o600)

    def test_symlinktes_zustand_wird_abgelehnt(self):
        link = self.tmp / "verlinkt"
        link.symlink_to(self.zustand, target_is_directory=True)
        with mock.patch.object(k, "ZUGANG", link / "zugang.json"), self.assertRaises(k.Fehler):
            k.zugang_laden()
        self.assertIn(self.KENNWORT, k.ZUGANG.read_text(encoding="utf-8"))   # nichts umgestellt

    def test_format2_nur_genau_wie_geschrieben(self):
        k.zugang_laden()
        gut = json.loads(k.ZUGANG.read_text(encoding="utf-8"))
        faelle = {
            "Klartext statt verschlüsselt": {"format": 2, "benutzername": gut["benutzername"], "app_kennwort": self.NEU},
            "Klartext daneben": {**gut, "app_kennwort": self.NEU},
            "unbekanntes Format": {**gut, "format": 99},
            "Steuerzeichen in der Adresse": {**gut, "benutzername": "a\x00b@example.invalid"},
        }
        for name, d in faelle.items():
            with self.subTest(name):
                self.schreibe(d)
                with self.assertRaises(k.Fehler):
                    k.zugang_laden()
                self.assertEqual(json.loads(k.ZUGANG.read_text(encoding="utf-8")), d)

    def test_passwort_wird_auf_apple_format_geprueft(self):
        self.schreibe({"benutzername": "konto@example.invalid", "app_kennwort": "a" * 65})
        with self.assertRaises(k.Fehler):
            k.zugang_laden()

    def test_adresse_mit_passwort_wird_verworfen(self):
        self.schreibe({"benutzername": self.KENNWORT + "@example.invalid", "app_kennwort": self.KENNWORT})
        with self.assertRaises(k.Fehler) as ctx:
            k.zugang_laden()
        self.assertNotIn(self.KENNWORT, str(ctx.exception))
        self.assertNotIn(self.KENNWORT, k.ZUGANG.read_text(encoding="utf-8"))   # Passwort ist trotzdem nicht mehr im Klartext

    def test_upload_prueft_adresse_gegen_alle_passwoerter(self):
        q = self.tmp / "upload.json"
        q.write_text(json.dumps({"apple_id": self.KENNWORT + "@example.invalid", "app_kennwort": self.KENNWORT,
                                 "app_kennwort_mail": self.NEU, "app_kennwort_kalender": self.NEU}), encoding="utf-8")
        vorher = k.ZUGANG.read_text(encoding="utf-8")
        with self.assertRaises(k.Fehler):
            k._zugang_einlesen(q)
        self.assertEqual(k.ZUGANG.read_text(encoding="utf-8"), vorher)

    def test_schluessel_nie_im_ordner_der_zugangsdaten(self):
        # Fehlkonfiguration: Schlüsselpfad zeigt auf die (noch fehlende) Kalender-Zugangsdatei.
        k.ZUGANG.unlink()
        schluessel = b"S" * 32
        k.ZUGANG.write_bytes(schluessel)
        k.ZUGANG.chmod(0o600)
        q = self.tmp / "upload.json"
        q.write_text(json.dumps({"apple_id": "a@example.invalid", "app_kennwort": self.NEU}), encoding="utf-8")
        with mock.patch.dict(os.environ, {"ICLOUD_MUSE_SCHLUESSEL": str(k.ZUGANG)}):
            with self.assertRaises(k.Fehler):
                k._zugang_einlesen(q)
        self.assertEqual(k.ZUGANG.read_bytes(), schluessel)

    def test_umstellung_ueberschreibt_keinen_neueren_import(self):
        echt = k._zugang_sperre
        q = self.tmp / "upload.json"
        q.write_text(json.dumps({"apple_id": "konto@example.invalid", "app_kennwort": self.NEU}), encoding="utf-8")

        @contextlib.contextmanager
        def import_dazwischen(ordner):
            with echt(ordner):
                k._zugang_schreiben("konto@example.invalid", self.NEU)
            with echt(ordner):
                yield
        with mock.patch.object(k, "_zugang_sperre", import_dazwischen):
            self.assertEqual(k.zugang_laden()[1], self.KENNWORT)
        self.assertEqual(k.zugang_laden()[1], self.NEU)

    def test_schluesselordner_ohne_symlink_und_privat(self):
        k._schluessel(True)
        pfad = Path(os.environ["ICLOUD_MUSE_SCHLUESSEL"])
        ordner = pfad.parent
        ordner.rename(ordner.with_name("echt"))
        ordner.symlink_to(ordner.with_name("echt"), target_is_directory=True)
        for erzeugen in (False, True):
            with self.subTest(erzeugen=erzeugen), self.assertRaises(k.Fehler):
                k._schluessel(erzeugen)
        ordner.unlink()
        ordner.mkdir()
        ordner.chmod(0o777)
        k._schluessel(True)
        self.assertEqual(ordner.stat().st_mode & 0o777, 0o700)

    def test_pruefsumme_trennt_benutzer_und_geheimtext(self):
        # Geheimtext mit Nullbyte suchen: Bei /1 ergab „Adresse + \0 + Anfang“ dieselbe Prüfsumme.
        schl, nutzer, klar = b"\x01" * 32, "a@example.invalid", self.KENNWORT.encode()
        for n in (59394, 165352):   # Fundstellen für die beiden Test-Passwörter (Suche wie unten)
            nonce = n.to_bytes(16, "big")
            geheim = bytes(a ^ b for a, b in zip(klar, k._schluesselstrom(k._teilschluessel(schl, b"enc"), nonce, len(klar))))
            j = geheim.find(b"\0", 1)
            if 0 < j < len(geheim) - 1:
                rest = geheim[j + 1:]
                falsch = bytes(a ^ b for a, b in zip(rest, k._schluesselstrom(k._teilschluessel(schl, b"enc"), nonce, len(rest))))
                try:
                    anfang = geheim[:j].decode("utf-8")
                    falsch.decode("utf-8")   # bei /1 käme ein falsches, aber lesbares Passwort heraus
                    break
                except UnicodeDecodeError:
                    pass
        else:
            self.fail("Keine passende Nonce gefunden.")
        z64 = lambda b: base64.b64encode(b).decode()
        v = {"verfahren": k._KRYPTO_VERFAHREN, "nonce": z64(nonce), "daten": z64(geheim[j + 1:]),
             "mac": z64(k._kennwort_mac(schl, nonce, nutzer, geheim))}
        with self.assertRaises(k.Fehler):
            k.kennwort_entschluesseln(v, nutzer + "\x00" + anfang, schl)

    def test_kaputte_lzma_zip_ist_konfigurationsfehler(self):
        import zipfile
        datei = self.tmp / "a.zip"
        with zipfile.ZipFile(datei, "w", zipfile.ZIP_LZMA) as zf:
            zf.writestr("a.json", json.dumps({"apple_id": "a@example.invalid", "app_kennwort": self.NEU}))
        roh = bytearray(datei.read_bytes())
        roh[45] ^= 0x80
        datei.write_bytes(bytes(roh))
        with self.assertRaises(k.Fehler) as ctx:
            k._zugang_upload_lesen(datei, "app_kennwort_kalender")
        self.assertEqual((ctx.exception.art, str(ctx.exception)), ("konfiguration", "ZIP nicht lesbar."))


if __name__ == "__main__":
    unittest.main()
