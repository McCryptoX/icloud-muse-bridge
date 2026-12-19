"""Offline-Selbsttest von live_test_variante.py gegen die Nachbauten. Kein Netz, keine echten Zugangsdaten.

Aufruf (aus dem Repository): python3.12 -B variante/selbsttest_live.py
Die Pakete in dist-variante/ müssen gebaut sein (variante/paket_bauen.py).
"""
import contextlib
import importlib
import imaplib
import io
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HIER = Path(__file__).resolve().parent
sys.dont_write_bytecode = True
sys.path[:0] = [str(HIER), str(HIER.parent / "mail")]
import live_test_variante as L  # noqa: E402
import test_icloud_realistisch as mfake  # noqa: E402
import test_caldav_kalender as kfake  # noqa: E402

KENNUNG = "mx.example.com"
EMPFANG = "Received: from out.example.org by mx.example.com with ESMTPS; Mon, 1 Jan 2029 10:00:00 +0000"
GUT = (f"Authentication-Results: {KENNUNG}; dkim=pass header.d=brief.example.org header.s=s1 header.b=abcd1234; "
       "spf=pass smtp.mailfrom=brief.example.org; dmarc=pass header.from=brief.example.org")


def brief(betreff):
    return ["From: Brief <post@brief.example.org>", "To: konto@example.com", f"Subject: {betreff}",
            "Date: Mon, 1 Jan 2029 10:00:00 +0000", f"Message-ID: <{betreff}@brief.example.org>"]


class Klar(imaplib.IMAP4):
    def __init__(self, host, port, ssl_context=None, timeout=None):
        super().__init__(host, port, timeout=timeout)


class Ablauf(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="livetest-variante-selbst-"))
        self.s = mfake.RealServer()
        self.s.boxes["Spam"] = self.s.boxes.pop("Junk")
        self.s.boxes["Papierkorb"] = self.s.boxes.pop("Deleted Messages")
        self.s.neu("INBOX", "\r\n".join([GUT, EMPFANG, *brief("Erste"), "", "x"]).encode(), [r"\Seen"])
        self.s.neu("INBOX", "\r\n".join([GUT, EMPFANG, *brief("Zweite"), "", "x"]).encode())
        self.addCleanup(self.s.server_close)
        self.addCleanup(self.s.shutdown)
        self.kal = kfake.Nachbau()
        self.module = {}
        port = self.s.server_address[1]
        for p in (mock.patch.object(L, "B", L.Bericht()), mock.patch.object(L, "BERICHT_ORDNER", self.tmp),
                  mock.patch.object(L, "imap_oeffnen", lambda host: imaplib.IMAP4("127.0.0.1", port)),
                  mock.patch.object(L, "programm", self.programm)):
            p.start()
            self.addCleanup(p.stop)

    def laden(self, ordner, name):
        if (ordner, name) not in self.module:
            for mod in ("anbieter", "icloud_mail", "icloud_kalender", "bestand", name):
                sys.modules.pop(mod, None)
            sys.path.insert(0, str(ordner))
            try:
                self.module[(ordner, name)] = importlib.import_module(name)
            finally:
                sys.path.remove(str(ordner))
        return self.module[(ordner, name)]

    def programm(self, ordner, skript, argv, umgebung):
        """Wie ein eigener Prozess, aber im Selbsttest mit Nachbau statt Netz."""
        mod = self.laden(ordner, skript[:-3])
        env = dict(umgebung)
        out, err = io.StringIO(), io.StringIO()
        with contextlib.ExitStack() as st:
            if skript == "imap_mail.py":
                env.update(ICLOUD_MAIL_TESTMODUS="1", ICLOUD_MAIL_TESTSERVER=f"127.0.0.1:{self.s.server_address[1]}")
                st.enter_context(mock.patch.object(mod.m, "_TEST_TRANSPORT", imaplib.IMAP4))
            else:
                kal = self.kal
                st.enter_context(mock.patch.object(kfake, "k", mod.k))  # gleiche Fehlerklasse wie im Paket
                st.enter_context(mock.patch.object(sys, "argv", [skript, *map(str, argv)]))
                st.enter_context(mock.patch.object(mod.k.Sitzung, "anfrage",
                                                   lambda self_, *a, **kw: kal.anfrage(self_, *a, **kw)))
            st.enter_context(mock.patch.dict(os.environ, env, clear=True))
            st.enter_context(contextlib.redirect_stdout(out))
            st.enter_context(contextlib.redirect_stderr(err))
            try:
                code = mod.main([str(x) for x in argv]) if skript == "imap_mail.py" else mod.main()
            except SystemExit as e:
                code = e.code
        return code, out.getvalue(), err.getvalue()

    def test_ganzer_ablauf(self):
        antworten = iter(["konto@example.com", "imap.example.com", "TEST", "ja",
                          "https://dav.example.com/", "Privat"])
        with mock.patch.object(L, "EINGABE", lambda text: next(antworten)), \
                mock.patch.object(L, "KENNWORT_EINGABE", lambda text: mfake.PW), \
                contextlib.redirect_stdout(io.StringIO()):
            code = L.main([])
        text = "\n".join(L.B.zeilen)
        self.assertEqual(code, 0, text)
        self.assertNotIn(mfake.PW, text)
        self.assertNotIn("konto@example.com", text)
        for erwartet in ("Ohne Kennung ist keine Mail belegt.", f"genau eine Authentication-Results-Zeile von {KENNUNG}",
                         "authserv-id mx.example.com festgelegt.", "INBOX UID 1: ok (absender)",
                         "Gelesen-Status aller Mails unverändert.", "Ohne Schreibprobe ist Schreiben gesperrt.",
                         "schreibprobe: Server prüft If-Match, Schreiben frei.", "Doppelter Termin wird erkannt, nichts angelegt.",
                         "Änderung ist auf dem Server.", "Keine Testtermine übrig.", "Ersatz-Profil leer"):
            self.assertIn(erwartet, text)
        self.assertNotIn("ABWEICHUNG", text)
        self.assertEqual(self.kal.res, {})
        befehle = " ".join(b for _, b in self.s.befehle)
        for verboten in ("MOVE", "STORE", "APPEND", "CREATE", "EXPUNGE"):
            self.assertNotIn(verboten, befehle)
        bericht = list(self.tmp.glob("ergebnis-variante-*.txt"))
        self.assertEqual(len(bericht), 1)
        self.assertEqual(bericht[0].stat().st_mode & 0o777, 0o600)


if __name__ == "__main__":
    unittest.main()
