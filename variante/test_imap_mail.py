"""Offline-Tests der IMAP-Fassung. Kein Netz, keine echten Zugangsdaten. python3.12 -B -m unittest"""
import contextlib
import email
import email.policy
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import imap_mail as v  # noqa: E402
import anbieter as A  # noqa: E402

m = v.m
KENNUNG = "mx.example.com"
EMPFANG = "Received: from out.example.org by mx.example.com with ESMTPS; Mon, 1 Jan 2029 10:00:00 +0000"
GUT = (f"Authentication-Results: {KENNUNG}; dkim=pass header.d=brief.example.org header.s=s1 header.b=abcd1234; "
       "spf=pass smtp.mailfrom=brief.example.org; dmarc=pass header.from=brief.example.org")
BRIEF = ["From: Brief <post@brief.example.org>", "To: konto@example.com", "Subject: Rechnung",
         "Date: Mon, 1 Jan 2029 10:00:00 +0000", "Message-ID: <a@brief.example.org>"]


def mail(*zeilen):
    return email.message_from_bytes("\r\n".join([*zeilen, "", "Text"]).encode(), policy=email.policy.default)


class Basis(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="imap-variante-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.z = self.tmp / "zustand"
        for p in (mock.patch.dict(os.environ, {"ICLOUD_MUSE_SCHLUESSEL": str(self.tmp / "schluessel" / "s")}),
                  mock.patch.object(v, "ANBIETER", None), mock.patch.object(m, "HOST", A.PLATZHALTER),
                  mock.patch.object(m, "_KRYPTO_KONTEXT", A.kontext("imap", A.PLATZHALTER)),
                  mock.patch.object(m, "KONTO", m.KONTO)):
            p.start()
            self.addCleanup(p.stop)
        os.environ.pop("ICLOUD_APP_PASSWORT", None)

    def lauf(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = v.main(["--zustand", str(self.z), *map(str, argv)])
            except SystemExit as e:
                code = e.code
        return code, out.getvalue() + err.getvalue()

    def festlegen(self, host="imap.example.com", kennung=KENNUNG):
        argv = ["anbieter", "--festlegen", "--name", "Beispiel", "--host", host, "--bestaetigt", "Nutzer"]
        if kennung:
            argv += ["--authserv-id", kennung]
        code, text = self.lauf(*argv)
        self.assertEqual(code, 0, text)
        v.anwenden(A.lesen(self.z, "imap"))
        return text


class Anbieter(Basis):
    def test_ohne_anbieter_startet_nichts(self):
        code, text = self.lauf("pruefen")
        self.assertEqual(code, 1)
        self.assertIn("Kein Anbieter festgelegt", text)
        self.assertEqual(m.HOST, A.PLATZHALTER)

    def test_nur_bestaetigte_oeffentliche_server(self):
        for host in ("127.0.0.1", "localhost", "imap.local", "nas.home.arpa", "x", "imap.example.com:143"):
            with self.subTest(host=host):
                code, text = self.lauf("anbieter", "--festlegen", "--name", "Beispiel", "--host", host,
                                       "--bestaetigt", "Nutzer")
                self.assertEqual(code, 1, text)
                self.assertFalse((self.z / "anbieter.json").exists())
        code, text = self.lauf("anbieter", "--festlegen", "--name", "Beispiel", "--host", "imap.example.com")
        self.assertEqual(code, 1, text)
        self.assertIn("bestaetigt", text)

    def test_festlegen_schreibt_600_und_setzt_den_server(self):
        self.festlegen("IMAP.Example.com.")
        self.assertEqual((self.z / "anbieter.json").stat().st_mode & 0o777, 0o600)
        self.assertEqual((m.HOST, m.PORT), ("imap.example.com", 993))
        self.assertEqual(m._KRYPTO_KONTEXT, A.kontext("imap", "imap.example.com"))
        code, text = self.lauf("anbieter", "--zeigen")
        self.assertEqual(json.loads(text)["authserv_id"], KENNUNG)

    def test_veraenderte_oder_offene_anbieterdatei_wird_abgelehnt(self):
        self.festlegen()
        p = self.z / "anbieter.json"
        d = json.loads(p.read_text())
        d["host"] = "127.0.0.1"
        p.write_text(json.dumps(d))
        self.assertEqual(self.lauf("pruefen")[0], 1)
        self.festlegen()
        p.chmod(0o644)
        code, text = self.lauf("pruefen")
        self.assertEqual(code, 1)
        self.assertIn("600", text)


class Zugang(Basis):
    def einlesen(self, kennwort="Geheim-Wort.42"):
        up = self.tmp / "upload.json"
        up.write_text(json.dumps({"benutzername": "konto@example.com", "kennwort": kennwort}))
        return self.lauf("zugang", "--einlesen", up)

    def test_beliebiges_kennwort_verschluesselt_und_an_den_server_gebunden(self):
        self.festlegen()
        code, text = self.einlesen()
        self.assertEqual(code, 0, text)
        self.assertNotIn("Apple", text)
        roh = (self.z / "zugang.json").read_text()
        self.assertNotIn("Geheim-Wort.42", roh)
        self.assertEqual(m.passwort(self.z), "Geheim-Wort.42")
        # Ein anderer Server kann das Kennwort nicht entschlüsseln.
        text = self.festlegen("imap.anderer.example.com")
        self.assertIn("neu übernehmen", text)
        with self.assertRaises(m.Stopp) as ctx:
            m.passwort(self.z)
        self.assertNotIn("Geheim", str(ctx.exception))

    def test_zu_kurzes_kennwort_wird_abgelehnt(self):
        self.festlegen()
        code, text = self.einlesen("kurz")
        self.assertEqual(code, 1, text)
        self.assertIn("8 bis 64 Zeichen", text)
        self.assertNotIn("Apple", text)

    def test_umgebungsvariable_und_klartext_gelten_nicht(self):
        self.festlegen()
        with mock.patch.dict(os.environ, {"ICLOUD_APP_PASSWORT": "Geheim-Wort.42"}):
            with self.assertRaises(m.Stopp):
                m.passwort(self.z)
        self.z.mkdir(exist_ok=True)
        p = self.z / "zugang.json"
        p.write_text(json.dumps({"benutzername": "konto@example.com", "kennwort": "Geheim-Wort.42"}))
        p.chmod(0o600)
        with self.assertRaises(m.Stopp) as ctx:
            m.passwort(self.z)
        self.assertIn("nicht verschlüsselt", str(ctx.exception))


class Echtheit(Basis):
    def urteil(self, *zeilen):
        return m.header_pruefung(mail(*zeilen))

    def test_ergebnis_ueber_der_obersten_empfangszeile_gilt(self):
        self.festlegen()
        e = self.urteil(GUT, EMPFANG, *BRIEF)
        self.assertEqual((e["urteil"], e["beleg"], e["dmarc"]), ("ok", "absender", "pass"))

    def test_alles_andere_bleibt_auffaellig(self):
        self.festlegen()
        faelle = {
            "unter der Empfangszeile": (EMPFANG, GUT, *BRIEF),
            "zweite Zeile darunter": (GUT, EMPFANG, GUT, *BRIEF),
            "andere Kennung": (GUT.replace(KENNUNG, "mx.fremd.example"), EMPFANG, *BRIEF),
            "ohne Empfangszeile": (GUT, *BRIEF),
            "zwei Methoden in einer Klausel": (GUT.replace("spf=pass", "spf=pass dkim=pass"), EMPFANG, *BRIEF),
            "dmarc fail": (GUT.replace("dmarc=pass", "dmarc=fail"), EMPFANG, *BRIEF),
        }
        for name, zeilen in faelle.items():
            with self.subTest(name):
                self.assertEqual(self.urteil(*zeilen)["urteil"], "auffaellig")

    def test_ohne_bestaetigte_kennung_ist_nichts_belegt(self):
        self.festlegen(kennung=None)
        e = self.urteil(GUT, EMPFANG, *BRIEF)
        self.assertEqual((e["urteil"], e["beleg"]), ("auffaellig", "keiner"))
        self.assertFalse(m.anhaenge_erlaubt(e))

    def test_vorab_prueft_beide_ketten(self):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            self.assertEqual(v.main(["--vorab"]), 0, err.getvalue())
        self.assertIn("Headervergleich 6/6 OK", out.getvalue())
        self.assertIn("Anbieterkette 5/5 OK", out.getvalue())
        self.assertIs(m._vertrauenswuerdige_auth_header, v.vertrauenswuerdige_auth_header)


class IonosKette(Basis):
    """Aufbau der Kopfzeilen, wie ihn der Live-Test bei IONOS am 19.12.2026 gezeigt hat. Werte synthetisch."""
    ID = "kundenserver.de"
    OBEN = ["Return-Path: <post@brief.example.org>",
            f"Authentication-Results: {ID}; dkim=pass header.d=brief.example.org header.s=s1 header.b=abcd1234; "
            "spf=pass smtp.mailfrom=brief.example.org; dmarc=pass header.from=brief.example.org",
            "Received: from out.example.org by mx.kundenserver.de with ESMTPS; Mon, 1 Jan 2029 10:00:00 +0000",
            "Received: by out.example.org with SMTP; Mon, 1 Jan 2029 09:59:59 +0000"]
    UNTEN = ["ARC-Seal: i=1; a=rsa-sha256; t=1; cv=none; d=example.org; s=a1; b=abcd",
             "ARC-Message-Signature: i=1; a=rsa-sha256; d=example.org; s=a1; h=from; bh=x; b=abcd",
             "ARC-Authentication-Results: i=1; mx.example.org; arc=none",
             "DKIM-Signature: v=1; a=rsa-sha256; d=brief.example.org; s=s1; h=from; bh=x; b=abcd1234",
             "X-Received: by 2002:a05::1 with SMTP id x; Mon, 1 Jan 2029 09:59:59 +0000",
             "MIME-Version: 1.0"]

    def urteil(self, *zeilen):
        return m.header_pruefung(mail(*zeilen))

    def test_beobachteter_aufbau_gilt_mit_bestaetigter_kennung(self):
        self.festlegen(host="imap.ionos.de", kennung=self.ID)
        e = self.urteil(*self.OBEN, *self.UNTEN, *BRIEF)
        self.assertEqual((e["urteil"], e["beleg"], e["dmarc"]), ("ok", "absender", "pass"))
        self.assertTrue(m.anhaenge_erlaubt(e))

    def test_ohne_kennung_bleibt_er_auffaellig(self):
        self.festlegen(host="imap.ionos.de", kennung=None)
        self.assertEqual(self.urteil(*self.OBEN, *self.UNTEN, *BRIEF)["urteil"], "auffaellig")

    def test_faelschungen_und_abweichungen_bleiben_auffaellig(self):
        self.festlegen(host="imap.ionos.de", kennung=self.ID)
        ar, *empfang = self.OBEN[1:]
        faelle = {
            "nur gefälschte Zeile im Absenderteil": (self.OBEN[0], *empfang, ar, *self.UNTEN, *BRIEF),
            "echte Zeile plus Fälschung darunter": (*self.OBEN, ar, *self.UNTEN, *BRIEF),
            "Kennung des Mailservers statt kundenserver.de":
                (self.OBEN[0], ar.replace(f" {self.ID};", " mx.kundenserver.de;"), *empfang, *self.UNTEN, *BRIEF),
            "ARC-Ergebnis mit der Kennung statt eigener Zeile":
                (self.OBEN[0], "ARC-" + ar.replace(": ", ": i=1; ", 1), *empfang, *self.UNTEN, *BRIEF),
            "DKIM-Signatur über der Prüfzeile": (self.UNTEN[3], *self.OBEN, *self.UNTEN[:3], *BRIEF),
            "dmarc fail": (self.OBEN[0], ar.replace("dmarc=pass", "dmarc=fail"), *empfang, *self.UNTEN, *BRIEF),
        }
        for name, zeilen in faelle.items():
            with self.subTest(name):
                self.assertEqual(self.urteil(*zeilen)["urteil"], "auffaellig")


class Sonstiges(Basis):
    def test_papierkorb_am_merkmal(self):
        o = {"INBOX": ("INBOX", set()), "Papierkorb": ("Papierkorb", {b"\\trash"}),
             "Spam": ("Spam", {b"\\junk"})}
        self.assertEqual(m.finde_ordner(o, "Deleted Messages"), "Papierkorb")
        self.assertEqual(m.finde_ordner(o, "Junk", b"\\junk"), "Spam")

    def test_meldungen_nennen_den_anbieter(self):
        self.festlegen()
        self.assertEqual(str(m.Stopp("iCloud hat das App-Passwort abgelehnt.")),
                         "Beispiel hat das Kennwort abgelehnt.")

    def test_kopfkette_zeigt_keine_adressen(self):
        self.festlegen()
        roh = "\r\n".join([GUT, EMPFANG, "Received: from [192.0.2.7] by out.example.org; x", *BRIEF, "", ""]).encode()

        @contextlib.contextmanager
        def sitzung(z):
            yield object()
        with mock.patch.object(m, "sitzung", sitzung), mock.patch.object(m, "ordnerliste", lambda c: {"INBOX": ("INBOX", set())}), \
                mock.patch.object(m, "oeffne", lambda *a: 1), mock.patch.object(m, "hole", lambda c, uid, teil: (roh, set(), None)):
            code, text = self.lauf("kopfkette", "--uid", 3)
        self.assertEqual(code, 0, text)
        d = json.loads(text)
        self.assertEqual(d["urteil"], "ok")
        self.assertEqual(d["kette"][0], {"kopf": "Authentication-Results", "dienst": KENNUNG,
                                         "ergebnisse": ["dkim=pass", "spf=pass", "dmarc=pass"]})
        self.assertEqual(d["kette"][2]["von"], "?")
        for verboten in ("post@", "konto@", "Rechnung", "192.0.2.7"):
            self.assertNotIn(verboten, text)


class Ablauf(Basis):
    """Ganzer Ablauf gegen den nachgebauten IMAP-Server der Mail-Tests, mit Ordnernamen wie bei IONOS."""

    def setUp(self):
        super().setUp()
        sys.path.insert(0, str(Path(m.__file__).parent))
        import test_icloud_realistisch as fake
        self.fake = fake
        self.s = fake.RealServer()
        self.s.boxes["Spam"] = self.s.boxes.pop("Junk")
        self.s.boxes["Papierkorb"] = self.s.boxes.pop("Deleted Messages")
        for p in (mock.patch.object(m, "_TEST_TRANSPORT", m.imaplib.IMAP4),
                  mock.patch.dict(os.environ, {"ICLOUD_MAIL_TESTMODUS": "1",
                                               "ICLOUD_MAIL_TESTSERVER": f"127.0.0.1:{self.s.server_address[1]}"})):
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(self.s.server_close)
        self.addCleanup(self.s.shutdown)

    def test_pruefen_erkennt_echte_mails_des_anbieters(self):
        self.festlegen()
        up = self.tmp / "upload.json"
        up.write_text(json.dumps({"benutzername": "konto@example.com", "kennwort": self.fake.PW}))
        code, text = self.lauf("zugang", "--einlesen", up)
        self.assertEqual(code, 0, text)
        self.s.neu("INBOX", "\r\n".join([GUT, EMPFANG, *BRIEF, "", "Rechnung anbei."]).encode())
        self.s.neu("INBOX", "\r\n".join([EMPFANG, GUT, *BRIEF, "", "Gefälscht."]).encode())
        self.s.neu("Spam", "\r\n".join([GUT, EMPFANG, *BRIEF, "", "Im Spam."]).encode())
        code, text = self.lauf("pruefen")
        self.assertEqual(code, 0, text)
        self.assertNotIn(self.fake.PW, text)
        liste = json.loads((self.z / "Pruefliste.json").read_text())
        eintraege = liste["eintraege"]
        urteile = sorted((e["ordner"], e["echtheit"]["urteil"]) for e in eintraege)
        self.assertEqual(urteile, [("INBOX", "auffaellig"), ("INBOX", "ok"), ("Spam", "ok")])
        befehle = " ".join(b for _, b in self.s.befehle)
        self.assertNotIn("MOVE", befehle)
        self.assertNotIn("STORE", befehle)


if __name__ == "__main__":
    unittest.main()
