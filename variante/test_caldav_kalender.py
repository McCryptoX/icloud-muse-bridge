"""Offline-Tests der CalDAV-Fassung. Kein Netz, keine echten Zugangsdaten. python3 -B -m unittest"""
import contextlib
import io
import json
import os
import re
import shutil
import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from html import escape
from pathlib import Path
from unittest import mock

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import caldav_kalender as v  # noqa: E402
import anbieter as A  # noqa: E402

k = v.k
WURZEL = "https://dav.example.com"
HOME = "/kal/"


class Nachbau:
    """CalDAV wie bei IONOS: Versionskennungen ohne Anführungszeichen, If-Match in beiden Formen."""

    def __init__(self, ohne_anfuehrung=True, ignoriert_if_match=False):
        self.ohne, self.ignoriert = ohne_anfuehrung, ignoriert_if_match
        self.res, self.n, self.log = {}, 0, []

    def _etag(self):
        self.n += 1
        return f"120279809-{self.n}-1797611103510" if self.ohne else f'"e{self.n}"'

    @staticmethod
    def _ms(inhalt):
        return ('<multistatus xmlns="DAV:" xmlns:C="urn:ietf:params:xml:ns:caldav">'
                f"{inhalt}</multistatus>").encode()

    def _passt(self, url, wert):
        return wert in (self.res[url]["etag"], f'"{self.res[url]["etag"]}"'.replace('""', '"'))

    def anfrage(self, sitzung, methode, url, koerper=None, tiefe=None, kopf=None):
        kopf, body = kopf or {}, (koerper or b"").decode()
        self.log.append((methode, url[len(WURZEL):]))
        if methode == "PROPFIND":
            pfad = url[len(WURZEL):]
            if pfad in ("/", "/.well-known/caldav"):
                return 207, "", self._ms("<response><href>/</href><propstat><prop><current-user-principal>"
                                         "<href>/p/</href></current-user-principal></prop></propstat></response>")
            if pfad == "/p/":
                return 207, "", self._ms("<response><href>/p/</href><propstat><prop><C:calendar-home-set>"
                                         f"<href>{HOME}</href></C:calendar-home-set></prop></propstat></response>")
            if pfad == HOME:
                return 207, "", self._ms(
                    f"<response><href>{HOME}</href><propstat><prop><resourcetype><collection/></resourcetype>"
                    f"</prop></propstat></response><response><href>{HOME}privat/</href><propstat><prop>"
                    "<displayname>Privat</displayname><resourcetype><collection/><C:calendar/></resourcetype>"
                    "</prop></propstat></response>")
            if url in self.res:
                return 207, "", self._ms(f"<response><href>{pfad}</href><propstat><prop><getetag>"
                                         f"{self.res[url]['etag']}</getetag></prop></propstat></response>")
            raise k.Fehler("HTTP-Fehler 404 bei PROPFIND.", "server", 404)
        if methode == "REPORT":
            inhalt = "".join(
                f"<response><href>{u[len(WURZEL):]}</href><propstat><prop><getetag>{r['etag']}</getetag>"
                f"<C:calendar-data>{escape(r['ics'])}</C:calendar-data></prop></propstat></response>"
                for u, r in self.res.items() if u.startswith(url))
            return 207, "", self._ms(inhalt)
        if methode == "DELETE":
            if url not in self.res:
                raise k.Fehler("HTTP-Fehler 404 bei DELETE.", "server", 404)
            if not self.ignoriert and not self._passt(url, kopf.get("If-Match")):
                raise k.Fehler("HTTP-Fehler 412 bei DELETE.", "server", 412)
            del self.res[url]
            return 204, "", b""
        if methode == "PUT":
            da = url in self.res
            if kopf.get("If-None-Match") == "*" and da:
                raise k.Fehler("HTTP-Fehler 412 bei PUT.", "server", 412)
            if "If-Match" in kopf and (not da or (not self.ignoriert and not self._passt(url, kopf["If-Match"]))):
                raise k.Fehler("HTTP-Fehler 412 bei PUT.", "server", 412)
            self.res[url] = {"etag": self._etag(), "ics": body}
            return 201, "", b""
        raise AssertionError(methode)


class Basis(unittest.TestCase):
    server_art = {}

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="caldav-variante-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        z = self.zustand = self.tmp / "zustand"
        self.server = Nachbau(**self.server_art)
        server = self.server
        for p in (mock.patch.dict(os.environ, {"ICLOUD_MUSE_SCHLUESSEL": str(self.tmp / "schluessel" / "s")}),
                  mock.patch.object(v, "ZUSTAND", z), mock.patch.object(v, "ANBIETER", None),
                  mock.patch.object(k, "ZUGANG", z / "zugang.json"), mock.patch.object(k, "CACHE", z / "cache.json"),
                  mock.patch.object(k, "IDS", z / "ids.json"), mock.patch.object(k, "EINSTELLUNGEN", z / "einstellungen.json"),
                  mock.patch.object(k, "START_HOST", A.PLATZHALTER),
                  mock.patch.object(k, "_KRYPTO_KONTEXT", A.kontext("caldav", A.PLATZHALTER)),
                  mock.patch.object(k, "ERLAUBTE_KALENDER", set()), mock.patch.object(k, "SCHREIB_KALENDER", set()),
                  mock.patch.object(k, "VORSCHAU_TAGE", {}),
                  mock.patch.object(k.Sitzung, "anfrage", lambda self_, *a, **kw: server.anfrage(self_, *a, **kw))):
            p.start()
            self.addCleanup(p.stop)

    def lauf(self, *argv):
        aus = io.StringIO()
        with mock.patch.object(sys, "argv", ["caldav_kalender.py", *map(str, argv)]), contextlib.redirect_stdout(aus):
            try:
                code = v.main()
            except SystemExit as e:
                code = e.code
        text = aus.getvalue().strip()
        self.assertEqual(len(text.splitlines()), 1, text)
        return code, json.loads(text)

    def ok(self, *argv):
        code, d = self.lauf(*argv)
        self.assertEqual((code, d.get("ok")), (0, True), d)
        return d

    def einrichten(self, host="dav.example.com", start="/"):
        self.ok("anbieter", "--festlegen", "--name", "Beispiel", "--host", host, "--start", start,
                "--bestaetigt", "Nutzer")
        up = self.tmp / "upload.json"
        up.write_text(json.dumps({"benutzername": "konto@example.com", "kennwort": "Geheim-Wort.42"}))
        code, d = self.lauf("zugang", "--einlesen", up)
        self.assertEqual(code, 0, d)
        (self.zustand / "einstellungen.json").write_text(json.dumps({"lesen": ["Privat"], "schreiben": ["Privat"]}))

    def morgen(self):
        return (datetime.now(k.BERLIN).date() + timedelta(days=1)).isoformat()


class Anbieter(Basis):
    def test_ohne_anbieter_startet_nichts(self):
        code, d = self.lauf("verbindung")
        self.assertEqual(code, 1)
        self.assertIn("Kein Anbieter", d["fehler"])
        self.assertEqual(self.server.log, [])

    def test_nur_der_bestaetigte_server(self):
        self.einrichten()
        self.assertTrue(k._url_erlaubt("https://dav.example.com/kal/privat/x.ics"))
        for url in ("http://dav.example.com/", "https://caldav.icloud.com/", "https://p01-caldav.icloud.com/",
                    "https://dav.example.com.evil.example/", "https://evil.example/"):
            self.assertFalse(k._url_erlaubt(url), url)

    def test_startpfad_well_known(self):
        self.einrichten(start="/.well-known/caldav")
        d = self.ok("verbindung")
        self.assertEqual(d["kalender_gesamt"], ["Privat"])
        self.assertEqual(self.server.log[0], ("PROPFIND", "/.well-known/caldav"))

    def test_zugang_an_den_server_gebunden(self):
        self.einrichten()
        self.assertEqual(k.zugang_laden()[1], "Geheim-Wort.42")
        self.ok("anbieter", "--festlegen", "--name", "Beispiel", "--host", "dav.anderer.example.com",
                "--bestaetigt", "Nutzer")
        v.anwenden(A.lesen(self.zustand, "caldav"))
        with self.assertRaises(k.Fehler):
            k.zugang_laden()

    def test_meldungen_nennen_den_anbieter(self):
        self.einrichten()
        v.anwenden(A.lesen(self.zustand, "caldav"))
        self.assertEqual(str(k.Fehler("iCloud voruebergehend nicht verfuegbar")),
                         "Beispiel voruebergehend nicht verfuegbar")


class Versionskennung(unittest.TestCase):
    def test_normalisieren(self):
        self.assertEqual(v.etag_normalisieren("120279809-5-1797611103510"), '"120279809-5-1797611103510"')
        self.assertEqual(v.etag_normalisieren('"abc"'), '"abc"')
        for schwach in ('W/"abc"', "W/abc", "", "a b"):
            self.assertFalse(k._starker_etag(v.etag_normalisieren(schwach)), schwach)


class Schreiben(Basis):
    def test_schreiben_erst_nach_bestandener_probe(self):
        self.einrichten()
        code, d = self.lauf("anlegen", "--kalender", "Privat", "--titel", "Zahnarzt", "--datum", self.morgen(),
                            "--von", "10:00")
        self.assertEqual((code, d["fehlerart"]), (1, "konfiguration"), d)
        self.assertIn("schreibprobe", d["fehler"])
        self.assertEqual(self.server.res, {})
        self.assertEqual(self.server.log, [])  # Gesperrt vor jeder Anfrage.
        # Auch die harte Sperre direkt vor dem Schreiben greift.
        with self.assertRaises(k.Fehler):
            k._schreiben(None, "PUT", WURZEL + HOME + "privat/x.ics", b"", kopf={"If-None-Match": "*"})
        d = self.ok("schreibprobe", "--kalender", "Privat")
        self.assertEqual((d["schreiben"], d["etag_mit_anfuehrungszeichen"]), ("frei", False))
        self.assertEqual(self.server.res, {})  # Probetermin ist wieder weg.
        self.assertEqual([m for m, _ in self.server.log if m in ("PUT", "DELETE")], ["PUT", "DELETE", "DELETE"])
        self.ok("anlegen", "--kalender", "Privat", "--titel", "Zahnarzt", "--datum", self.morgen(), "--von", "10:00")
        termine = self.ok("termine", "--datum", self.morgen())["termine"]
        tid = next(t["id"] for t in termine if t["titel"] == "Zahnarzt")
        self.ok("aendern", "--kalender", "Privat", "--id", tid, "--von", "11:00")
        self.ok("loeschen", "--kalender", "Privat", "--id", tid)
        self.assertEqual(self.server.res, {})

    def test_neuer_server_braucht_neue_probe(self):
        self.einrichten()
        self.ok("schreibprobe", "--kalender", "Privat")
        self.einrichten(host="dav.anderer.example.com")
        code, d = self.lauf("anlegen", "--kalender", "Privat", "--titel", "X", "--datum", self.morgen())
        self.assertEqual(code, 1, d)
        self.assertIn("schreibprobe", d["fehler"])


class SchreibenOhneIfMatch(Basis):
    server_art = {"ignoriert_if_match": True}

    def test_server_ohne_pruefung_bleibt_gesperrt(self):
        self.einrichten()
        code, d = self.lauf("schreibprobe", "--kalender", "Privat")
        self.assertEqual((code, d["ok"], d["schreiben"]), (1, False, "gesperrt"), d)
        self.assertIn("prüft If-Match nicht", d["grund"])
        self.assertTrue(d["aufgeraeumt"])
        self.assertEqual(self.server.res, {})
        code, d = self.lauf("anlegen", "--kalender", "Privat", "--titel", "X", "--datum", self.morgen())
        self.assertEqual(code, 1, d)
        self.assertEqual(self.server.res, {})


class SchreibenMitAnfuehrung(Basis):
    server_art = {"ohne_anfuehrung": False}

    def test_rfc_form_bleibt_unveraendert(self):
        self.einrichten()
        d = self.ok("schreibprobe", "--kalender", "Privat")
        self.assertTrue(d["etag_mit_anfuehrungszeichen"])


if __name__ == "__main__":
    unittest.main()
