#!/usr/bin/env python3
"""Ergänzende Offline-Tests für icloud_mail.py mit einem RFC- und iCloud-näheren IMAP-Fake auf 127.0.0.1.

Abweichend vom Fake in test_icloud_mail.py: Flags bleiben bei UID MOVE erhalten, echte Sequenznummern,
\\Recent-Semantik (EXAMINE beansprucht nicht, SELECT schon), COPYUID untagged, tagged oder doppelt,
SEARCH HEADER als Teilstring-Suche, keine SEARCH-Zeile bei null Treffern und APPEND mit zusätzlichem CRLF wie bei iCloud, andere Clients per Hook.
Kein Zugriff auf iCloud, keine echten Mails, nur synthetische Daten. Aufruf: python3 test_icloud_realistisch.py"""
import base64, contextlib, datetime as dt, email, email.policy, hashlib, io, json, os, re, socket, socketserver, ssl, sys, tempfile, threading, unittest
from pathlib import Path
from unittest import mock

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import icloud_mail as m  # noqa: E402
import test_icloud_mail as basis  # noqa: E402

PW = "abcd-efgh-ijkl-mnop"
K = "abcd1234" * 6
VORLAGE = (f"From: Mail check <check@example.invalid>\r\n"
           f"Date: Thu, 17 Dec 2026 06:42:00 +0000\r\n"
           f"Message-ID: <{K}@example.invalid>\r\n"
           f"Subject: Muse MOVE test {K}\r\n"
           "Auto-Submitted: auto-generated\r\n\r\nIMAP MOVE test.\r\n").encode("ascii")
assert len(VORLAGE) == 286


class Box:
    def __init__(self, val, attrs=()):
        self.val, self.next, self.attrs, self.mails = val, 1, list(attrs), {}  # uid -> dict

    def seq(self, uid):
        return sorted(self.mails).index(uid) + 1


class RealServer(socketserver.ThreadingTCPServer):
    allow_reuse_address = daemon_threads = True

    def __init__(self, copyuid="untagged", search="rfc", condstore=True, recent=False, caps_move=False,
                 leere_suche="ohne_zeile", move_loescht_deleted=False):
        super().__init__(("127.0.0.1", 0), RealSitzung)
        self.boxes = {"INBOX": Box(1), "Junk": Box(2, ["\\Junk"]), "Deleted Messages": Box(3, ["\\Trash"]),
                      "Gefiltert": Box(99)}
        self.boxes["Gefiltert"].next = 30
        self.copyuid, self.search, self.condstore, self.recent, self.caps_move = copyuid, search, condstore, recent, caps_move
        # iCloud sendet bei null Treffern keine SEARCH-Zeile (imaplib liefert dann [None]).
        # "zeile": RFC-3501-Verhalten "* SEARCH". "esearch": unerwartete ESEARCH-Antwort.
        self.leere_suche, self.uid_suche_blind = leere_suche, False
        self.move_loescht_deleted = move_loescht_deleted
        self.deleted_suche_fehler = None
        self.modseq = 100
        self.befehle, self.nach = [], []   # nach: Liste von callables(server, befehl, ordnername) nach jedem Befehl
        self.lock = threading.Lock()
        threading.Thread(target=self.serve_forever, args=(0.01,), daemon=True).start()

    def neu(self, box, roh, flags=(), recent=True):
        b = self.boxes[box]
        u = b.next
        b.next += 1
        self.modseq += 1
        b.mails[u] = {"roh": roh, "flags": set(flags), "modseq": self.modseq, "recent": recent,
                      "idate": dt.datetime(2026, 12, 17, 6, 42, tzinfo=dt.timezone.utc)}
        return u

    def aendere(self, box, uid, add=(), remove=()):
        x = self.boxes[box].mails[uid]
        x["flags"] |= set(add)
        x["flags"] -= set(remove)
        self.modseq += 1
        x["modseq"] = self.modseq


class RealSitzung(socketserver.StreamRequestHandler):
    disable_nagle_algorithm = True

    def handle(self):
        s = self.server
        box, name, ro, recent_mine = None, None, True, set()

        def aus(t):
            self.wfile.write((t if isinstance(t, bytes) else t.encode()) + b"\r\n")

        aus("* OK [CAPABILITY IMAP4rev1] bereit")
        for zeile in self.rfile:
            t, _, rest = zeile.decode().rstrip("\r\n").partition(" ")
            cmd = rest.split(" ")[0].upper()
            s.befehle.append((name, rest if cmd != "LOGIN" else "LOGIN"))
            if cmd == "CAPABILITY":
                caps = ["IMAP4rev1", "UIDPLUS", "ESEARCH"] + (["CONDSTORE"] if s.condstore else []) + (["MOVE"] if s.caps_move else [])
                aus("* CAPABILITY " + " ".join(caps)); aus(t + " OK done")
            elif cmd == "LOGIN":
                aus(t + (" OK done" if PW in rest else " NO [AUTHENTICATIONFAILED] x"))
            elif cmd == "LIST":
                for n, b in s.boxes.items():
                    aus(f'* LIST ({" ".join(b.attrs)}) "/" "{n}"')
                aus(t + " OK done")
            elif cmd in ("SELECT", "EXAMINE"):
                name = re.search(r'"(.+)"', rest)[1]
                box, ro = s.boxes[name], cmd == "EXAMINE"
                recent_mine = set()
                with s.lock:
                    for u, x in box.mails.items():
                        if x["recent"]:
                            recent_mine.add(u)
                            if not ro:
                                x["recent"] = False   # read-write Sitzung beansprucht \Recent
                aus(f"* {len(box.mails)} EXISTS")
                aus(f"* {len(recent_mine) if s.recent else 0} RECENT")
                aus(f"* OK [UIDVALIDITY {box.val}] x")
                if s.condstore:
                    aus(f"* OK [HIGHESTMODSEQ {s.modseq}] x")
                aus(t + " OK [READ-" + ("ONLY" if ro else "WRITE") + "] x")
            elif cmd == "APPEND":
                a = re.fullmatch(r'APPEND "([^"]+)" \(\\Seen\) \{(\d+)\}', rest)
                aus("+ go")
                roh = self.rfile.read(int(a[2])); self.rfile.readline()
                u = s.neu(a[1], roh + b"\r\n", [r"\Seen"])   # iCloud-Verhalten: +CRLF
                aus(f"{t} OK [APPENDUID {s.boxes[a[1]].val} {u}] x")
            elif cmd == "UID":
                bef = rest.split(" ")[1].upper()
                if bef == "SEARCH":
                    krit = rest.split(" ", 2)[2]
                    tr = sorted(box.mails)
                    mh = re.fullmatch(r'HEADER Message-ID "((?:[^"\\]|\\.)*)"', krit)
                    if mh:
                        g = re.sub(r"\\(.)", r"\1", mh[1]).lower().encode()
                        def werte(roh):
                            kopf = roh.split(b"\r\n\r\n", 1)[0]
                            return [z.split(b":", 1)[1].strip().lower() for z in kopf.split(b"\r\n")
                                    if z.lower().startswith(b"message-id:")]
                        if s.search == "rfc":
                            tr = [u for u in tr if any(g in w for w in werte(box.mails[u]["roh"]))]
                        elif s.search == "exakt":
                            tr = [u for u in tr if any(g == w for w in werte(box.mails[u]["roh"]))]
                        elif s.search == "rfc_alt":
                            tr = [u for u in tr if any(g in w for w in werte(box.mails[u]["roh"]))]
                    elif krit.startswith("UID "):
                        tr = [u for u in tr if u == int(krit.split()[1])]
                    elif re.fullmatch(r'(FROM|SUBJECT) "(?:[^"\\]|\\.)*"', krit):
                        feld, _, wert = krit.partition(" ")
                        if getattr(s, "suche_fehler", None) == "NO":
                            aus(t + " NO [UNAVAILABLE] x"); continue
                        if getattr(s, "suche_fehler", None) == "BAD":
                            aus(t + " BAD x"); continue
                        if feld in getattr(s, "suche_leer", ()) or name in getattr(s, "index_hinkt", ()):
                            if s.leere_suche == "zeile":
                                aus("* SEARCH")
                            aus(t + " OK done"); continue
                        if getattr(s, "suche_fehler", None) == "muell":
                            aus("* SEARCH 1 x"); aus(t + " OK done"); continue
                        g = re.sub(r"\\(.)", r"\1", wert[1:-1]).lower().encode()
                        def kopfwerte(roh, f=feld.lower().encode()):
                            kopf = roh.split(b"\r\n\r\n", 1)[0]
                            return [z.split(b":", 1)[1].strip().lower() for z in kopf.split(b"\r\n")
                                    if z.lower().startswith(f + b":")]
                        tr = [u for u in tr if any(g in w for w in kopfwerte(box.mails[u]["roh"]))]
                    elif krit == "ALL":
                        pass
                    elif krit == "DELETED":
                        df = getattr(s, "deleted_suche_fehler", None)
                        if df == "NO":
                            aus(t + " NO [UNAVAILABLE] x"); continue
                        if df == "BAD":
                            aus(t + " BAD x"); continue
                        if df == "muell":
                            aus("* SEARCH 1 x"); aus(t + " OK done"); continue
                        if df == "esearch":
                            aus('* ESEARCH (TAG "' + t + '") UID'); aus(t + " OK done"); continue
                        tr = [u for u in tr if any(fl.lower() == "\\deleted" for fl in box.mails[u]["flags"])]
                    else:
                        aus(t + " BAD SEARCH"); continue
                    if krit.startswith("UID ") and s.uid_suche_blind:
                        tr = []
                    if s.leere_suche == "esearch":
                        aus('* ESEARCH (TAG "' + t + '") UID' + (" ALL " + ",".join(map(str, tr)) if tr else ""))
                    elif tr or s.leere_suche == "zeile":
                        aus("* SEARCH" + "".join(f" {u}" for u in tr))
                    aus(t + " OK done")
                elif bef == "FETCH" and "HEADER.FIELDS (FROM SUBJECT)" in rest:
                    for u in map(int, rest.split(" ")[2].split(",")):
                        if u in box.mails:
                            kopf = box.mails[u]["roh"].split(b"\r\n\r\n", 1)[0] + b"\r\n\r\n"
                            aus(f'* {box.seq(u)} FETCH (BODY[HEADER.FIELDS (FROM SUBJECT)] {{{len(kopf)}}}'.encode()
                                + b"\r\n" + kopf + f" UID {u})".encode())
                    aus(t + " OK done")
                elif bef == "FETCH":
                    u = int(rest.split(" ")[2])
                    x = box.mails.get(u)
                    if x:
                        fl = set(x["flags"]) | ({r"\Recent"} if (s.recent and u in recent_mine) else set())
                        ms = f" MODSEQ ({x['modseq']})" if s.condstore else ""
                        idate = x["idate"].strftime("%d-%b-%Y %H:%M:%S +0000")
                        aus(f'* {box.seq(u)} FETCH (UID {u} FLAGS ({" ".join(sorted(fl))}){ms} INTERNALDATE "{idate}" '
                            f'RFC822.SIZE {len(x["roh"])} BODY[] {{{len(x["roh"])}}}'.encode() + b"\r\n" + x["roh"] + b")")
                    aus(t + " OK done")
                elif bef == "MOVE":
                    if ro:
                        aus(t + " NO [READ-ONLY]"); continue
                    u = int(rest.split(" ")[2]); zname = re.search(r'"(.+)"', rest)[1]
                    seq = box.seq(u)
                    with s.lock:
                        x = box.mails.pop(u)
                        k = s.neu(zname, x["roh"], x["flags"])      # Flags bleiben erhalten
                        if s.move_loescht_deleted:
                            for du in [uid_k for uid_k, xm in box.mails.items()
                                       if any(fl.lower() == "\\deleted" for fl in xm["flags"])]:
                                box.mails.pop(du, None)
                    cu = f"[COPYUID {s.boxes[zname].val} {u} {k}]"
                    if s.copyuid in ("untagged", "beide", "widerspruch"):
                        aus(f"* OK {cu} x")
                    aus(f"* {seq} EXPUNGE")
                    if s.copyuid == "widerspruch":
                        cu = f"[COPYUID {s.boxes[zname].val} {u} {k + 1}]"
                    aus(f"{t} OK {cu if s.copyuid in ('tagged', 'beide', 'widerspruch') else ''} x".replace("  ", " "))
                else:
                    aus(t + " BAD")
            elif cmd == "CREATE":
                neu_name = re.search(r'"(.+)"', rest)[1]
                if neu_name in s.boxes:
                    aus(t + " NO [ALREADYEXISTS] x")
                else:
                    s.boxes[neu_name] = Box(200 + len(s.boxes))
                    aus(t + " OK done")
            elif cmd == "STATUS":
                sname = re.search(r'"(.+)"', rest)[1]
                if sname in s.boxes:
                    aus(f'* STATUS "{sname}" (UIDVALIDITY {s.boxes[sname].val})'); aus(t + " OK done")
                else:
                    aus(t + " NO [NONEXISTENT] x")
            elif cmd == "NOOP":
                aus(t + " OK done")
            elif cmd == "LOGOUT":
                aus("* BYE"); aus(t + " OK done"); return
            else:
                aus(t + " BAD")
            for f in list(s.nach):
                f(s, rest, name)


class Basis(unittest.TestCase):
    def starten(self, **kw):
        self.s = RealServer(**kw)
        for p in (mock.patch.object(m, "_TEST_TRANSPORT", m.imaplib.IMAP4),
                  mock.patch.dict(os.environ, {"ICLOUD_APP_PASSWORT": PW, "ICLOUD_MAIL_TESTMODUS": "1",
                                               "ICLOUD_MAIL_TESTSERVER": f"127.0.0.1:{self.s.server_address[1]}"})):
            p.start(); self.addCleanup(p.stop)
        self.addCleanup(self.s.server_close); self.addCleanup(self.s.shutdown)
        t = tempfile.TemporaryDirectory(); self.addCleanup(t.cleanup)
        self.z = Path(t.name)
        self.protokoll = self.z / "MoveNachweis.json"

    def lauf(self, *a):
        o = io.StringIO()
        with contextlib.redirect_stdout(o), contextlib.redirect_stderr(o):
            rc = m.main(["--zustand", str(self.z), *map(str, a)])
        self.aus = o.getvalue()
        self.assertNotIn(PW, self.aus)
        return rc

    def altstand(self):
        """Exakter Produktionszustand: v.1-Journal vor_hinweg, Testmail mit +CRLF in Gefiltert."""
        uid = self.s.neu("Gefiltert", VORLAGE + b"\r\n", [r"\Seen"], recent=False)
        with m.sitzung(self.z) as c:
            bindung = c.move_bindung
        d = {"format": 1, "bindung": bindung, "zeit_utc": "2026-12-17T06:42:00+00:00",
             "sha256": hashlib.sha256(VORLAGE).hexdigest(), "ziel_val": 99, "inbox_val": 1,
             "phase": "vor_hinweg", "append_uid": uid}
        m.schreibe(self.protokoll, d)
        self.s.befehle.clear()
        return d

    def moves(self):
        return [b for _, b in self.s.befehle if b.startswith(("UID MOVE", "APPEND"))]

    def phase(self):
        return m.lade(self.protokoll, {})["phase"]


class TestWiederaufnahmeRealistisch(Basis):
    def test_R1_positiv_flags_erhalten_copyuid_untagged_rfc_suche(self):
        self.starten()
        self.altstand()
        vorher = self.protokoll.read_bytes()
        self.assertEqual(self.lauf("move-test", "--fortsetzen"), 0, self.aus)
        self.assertEqual(self.protokoll.read_bytes(), vorher)
        self.assertEqual(self.lauf("move-test", "--fortsetzen", "--ausfuehren"), 0, self.aus)
        self.assertEqual(self.phase(), "bestaetigt")
        self.assertEqual(len(self.moves()), 2)
        self.assertEqual(self.lauf("verbindung"), 0, self.aus)
        self.assertIn("MOVE=ja", self.aus)

    def test_R2_copyuid_nur_im_tagged_ok(self):
        self.starten(copyuid="tagged")
        self.altstand()
        self.assertEqual(self.lauf("move-test", "--fortsetzen", "--ausfuehren"), 0, self.aus)
        self.assertEqual(self.phase(), "bestaetigt")



    def test_R5_asynchrones_keyword_nach_ankunft_in_inbox(self):
        """Ein anderer Client oder Serverdienst setzt ein Keyword (MODSEQ steigt) kurz nach der Ankunft."""
        self.starten()
        self.altstand()
        gesetzt = []
        def keyword(s, rest, ordner):
            if rest.startswith("UID FETCH") and ordner == "INBOX" and not gesetzt and s.boxes["INBOX"].mails:
                u = max(s.boxes["INBOX"].mails)
                s.aendere("INBOX", u, add={"$NotJunk"}); gesetzt.append(u)
        self.s.nach.append(keyword)
        rc = self.lauf("move-test", "--fortsetzen", "--ausfuehren")
        self.assertEqual(rc, 1, self.aus)
        self.assertEqual(self.phase(), "vor_rueckweg")
        self.assertEqual(len(self.s.boxes["INBOX"].mails), 1)

    def test_R6_anderer_client_verschiebt_testmail_aus_inbox(self):
        """z.B. Junk-Filter oder Regel eines Mail-Clients."""
        self.starten()
        self.altstand()
        def regel(s, rest, ordner):
            if rest.startswith("UID MOVE") and s.boxes["INBOX"].mails:
                u = max(s.boxes["INBOX"].mails)
                x = s.boxes["INBOX"].mails.pop(u)
                s.neu("Junk", x["roh"], x["flags"])
        self.s.nach.append(regel)
        rc = self.lauf("move-test", "--fortsetzen", "--ausfuehren")
        self.assertEqual(rc, 1, self.aus)
        self.assertEqual(self.phase(), "hinweg_gestartet")
        self.assertEqual(len(self.s.boxes["Junk"].mails), 1)
        # Danach ist jeder Folgeversuch dauerhaft gesperrt
        self.assertEqual(self.lauf("move-test", "--fortsetzen"), 1)
        self.assertEqual(self.lauf("verbindung"), 1)

    def test_R7_leere_suche_mit_und_ohne_search_zeile(self):
        """iCloud: keine SEARCH-Zeile bei null Treffern ([None]). RFC 3501: "* SEARCH" ([b""])."""
        for art in ("ohne_zeile", "zeile"):
            with self.subTest(art=art):
                self.starten(leere_suche=art)
                self.altstand()
                vorher = self.protokoll.read_bytes()
                self.assertEqual(self.lauf("move-test", "--fortsetzen"), 0, self.aus)
                self.assertIn("Wiederaufnahme geprüft", self.aus)
                self.assertEqual(self.protokoll.read_bytes(), vorher)
                self.assertEqual(self.lauf("move-test", "--fortsetzen", "--ausfuehren"), 0, self.aus)
                self.assertEqual(self.phase(), "bestaetigt")
                self.assertEqual(len(self.moves()), 2)

    def test_R7b_esearch_statt_search_sperrt_vor_jedem_move(self):
        self.starten(leere_suche="esearch")
        self.altstand()
        vorher = self.protokoll.read_bytes()
        self.assertEqual(self.lauf("move-test", "--fortsetzen"), 1)
        self.assertEqual(self.lauf("move-test", "--fortsetzen", "--ausfuehren"), 1)
        self.assertIn("unerwartetem Format", self.aus)
        self.assertEqual(self.protokoll.read_bytes(), vorher)
        self.assertFalse(self.moves())

    def test_M10_esearch_bei_lesenden_suchen_ist_ein_fehler(self):
        # Prüfbericht Release 6, M10: keine leere Prüfliste, kein „0 Treffer (vollständig)“.
        self.starten(leere_suche="esearch")
        self.s.neu("INBOX", b"From: a@x.test\r\nSubject: Treffer\r\n\r\nx\r\n", recent=False)
        self.assertEqual(self.lauf("pruefen"), 1, self.aus)
        self.assertIn("ESEARCH", self.aus)
        self.assertFalse((self.z / "Pruefliste.json").exists())
        self.assertEqual(self.lauf("suchen", "--ordner", "INBOX", "--betreff", "Treffer", "--max", "0"), 1, self.aus)
        self.assertNotIn("0 Treffer", self.aus)

    def test_R7c_unerwartete_zusaetzliche_uid_sperrt(self):
        doppelt = f"From: a@x.test\r\nMessage-ID: <{K}@example.invalid>\r\n\r\nx\r\n".encode()
        for ordner in ("Gefiltert", "INBOX"):
            with self.subTest(ordner=ordner):
                self.starten()
                self.altstand()
                self.s.neu(ordner, doppelt, recent=False)
                vorher = self.protokoll.read_bytes()
                self.assertEqual(self.lauf("move-test", "--fortsetzen"), 1)
                self.assertEqual(self.lauf("move-test", "--fortsetzen", "--ausfuehren"), 1)
                self.assertIn("nicht eindeutig", self.aus)
                self.assertEqual(self.protokoll.read_bytes(), vorher)
                self.assertFalse(self.moves())

    def test_R7d_quelle_nach_move_per_fetch_noch_sichtbar(self):
        """Server meldet bei UID SEARCH nichts, die Mail liegt aber noch an der alten UID."""
        self.starten()
        self.altstand()
        def bleibt(s, rest, ordner):
            if rest.startswith("UID MOVE 30 "):
                s.boxes["Gefiltert"].mails[30] = dict(s.boxes["INBOX"].mails[max(s.boxes["INBOX"].mails)])
                s.uid_suche_blind = True
        self.s.nach.append(bleibt)
        self.assertEqual(self.lauf("move-test", "--fortsetzen", "--ausfuehren"), 1)
        self.assertIn("Quelle nach Test-MOVE unklar", self.aus)
        self.assertEqual(self.phase(), "hinweg_gestartet")
        self.assertEqual(len(self.moves()), 1)

    def test_R8_flagged_durch_nutzer_kurz_vor_move(self):
        """Der Nutzer markiert die Testmail zwischen letzter Pruefung und MOVE: kein zweiter MOVE, Phase bleibt hinweg_gestartet."""
        self.starten()
        self.altstand()
        orig = m.schreibe
        def schreibe(p, d):
            orig(p, d)
            if isinstance(d, dict) and d.get("phase") == "hinweg_gestartet":
                self.s.aendere("Gefiltert", 30, add={r"\Flagged"})
        with mock.patch.object(m, "schreibe", schreibe):
            rc = self.lauf("move-test", "--fortsetzen", "--ausfuehren")
        self.assertEqual(rc, 1)
        self.assertEqual(len(self.moves()), 1)
        self.assertEqual(self.phase(), "hinweg_gestartet")
        self.assertEqual(len(self.s.boxes["INBOX"].mails), 1)   # markierte Testmail bleibt in INBOX

    def test_R9_rfc_teilstring_suche_mit_fremder_laengerer_message_id(self):
        """Der Original-Fake vergleicht exakt. Nach RFC 3501 ist HEADER eine Teilstring-Suche."""
        self.starten(search="rfc")
        self.altstand()
        self.s.neu("INBOX", f"From: a@x.test\r\nMessage-ID: <{K}@example.invalid> extra\r\n\r\nx\r\n".encode(), recent=False)
        rc = self.lauf("move-test", "--fortsetzen")
        self.assertEqual(rc, 1)   # unter RFC-Semantik blockiert dieser Fall; der Original-Test erwartet 0

    def test_R10_abbruch_zwischen_jedem_schritt_der_ausfuehrung(self):
        """Prozessabbruch (z.B. SIGKILL) nach jedem Journal-Schreibvorgang: nie ein zweiter MOVE derselben Phase."""
        for n in (1, 2, 3):
            with self.subTest(nach_schreibvorgang=n):
                self.starten()
                self.altstand()
                orig, zaehler = m.schreibe, [0]
                def schreibe(p, d):
                    orig(p, d)
                    zaehler[0] += 1
                    if zaehler[0] == n:
                        raise KeyboardInterrupt
                with mock.patch.object(m, "schreibe", schreibe):
                    with self.assertRaises(KeyboardInterrupt):
                        self.lauf("move-test", "--fortsetzen", "--ausfuehren")
                vorher = len(self.moves())
                self.assertEqual(self.lauf("move-test", "--fortsetzen", "--ausfuehren"), 0 if n == 3 else 1, self.aus)
                self.assertEqual(len(self.moves()), vorher)


class TestRegulaerRealistisch(basis.MailTestBasis):
    """Original-Fake mit kopiere_flags=True (realistisch)."""

    def _vorbereiten(self, hook=None):
        self.start(kopiere_flags=True, hook=hook)
        self.s.neu("INBOX", basis.mail("Shop <news@shop.test>", "Rabatt"))
        self.s.neu("INBOX", basis.mail("Shop <news@shop.test>", "Rabatt 2"))
        self.lauf("pruefen")
        self.assertEqual(self.entscheide(*[(e, "aussortieren", "werbung") for e in self.liste()]), 0, self.aus)





    def test_V5_kein_expunge_close_store_copy_im_gesamtablauf(self):
        self._vorbereiten()
        self.assertEqual(self.lauf("verschieben", "--ausfuehren"), 0, self.aus)
        self.assertFalse([b for b in self.s.befehle if re.search(r"\b(EXPUNGE|CLOSE|STORE|COPY|DELETE)\b", b)])


class TestAbmeldeziel(unittest.TestCase):
    def pruefe(self, ips):
        infos = [(None, None, None, None, (ip, 443)) for ip in ips]
        with mock.patch.object(m.socket, "getaddrinfo", return_value=infos):
            return m.abmelde_ziel_pruefen("https://news.example.test/u?x=1")

    def test_A1_interne_adressen_gesperrt(self):
        for ip in ("127.0.0.1", "10.0.0.1", "169.254.169.254", "100.64.0.1", "::1", "fe80::1", "fc00::1",
                   "::ffff:10.0.0.1", "0.0.0.0", "224.0.0.1", "192.0.0.1", "::", "2001:db8::1"):
            with self.subTest(ip=ip):
                with self.assertRaises(m.Stopp):
                    self.pruefe([ip])

    def test_A2_gemischte_aufloesung_gesperrt(self):
        with self.assertRaises(m.Stopp):
            self.pruefe(["93.184.216.34", "10.0.0.1"])


    def test_A3_nat64_praefix_gesperrt(self):
        with self.assertRaises(m.Stopp):
            self.pruefe(["64:ff9b::a00:1"])

    def test_A4_keine_ip_literale_ports_userinfo(self):
        for url in ("https://10.0.0.1/x", "https://[::1]/x", "http://a.test/x", "https://a.test:8443/x",
                    "https://u:p@a.test/x", "https://localhost/x"):
            with self.subTest(url=url):
                with self.assertRaises(m.Stopp):
                    m.abmelde_ziel_pruefen(url)

class FakeC:
    def __init__(self, werte):
        self.werte = werte

    def response(self, code):
        return code, self.werte


class TestUidAntwort(unittest.TestCase):
    def test_identische_werte_zusammengefasst(self):
        self.assertEqual(m._uid_antwort(FakeC([b"99 31 2", b"99 31 2"]), "COPYUID", 3), (99, 31, 2))
        self.assertEqual(m._uid_antwort(FakeC([b"99 31 2", b"99  31 2"]), "COPYUID", 3), (99, 31, 2))
        self.assertEqual(m._uid_antwort(FakeC([b"7", b"7", b"7"]), "UIDVALIDITY", 1), (7,))

    def test_abweichende_oder_ungueltige_werte_gesperrt(self):
        for werte in ([b"99 31 2", b"99 31 3"], [b"99 31 2", None], [None], [], None,
                      [b"7", b"8"], [b"99 31"], [b"99 31 2 5"], [b"0 31 2"], [b"99 31:32 2"],
                      [b"99 31 2", b"99 31 2 "[:-1] + b"x"], [b"4294967296 1 2"]):
            with self.subTest(werte=werte):
                anzahl = 1 if werte and werte[0] in (b"7",) else 3
                self.assertIsNone(m._uid_antwort(FakeC(werte), "COPYUID", anzahl))


class TestHoleDetailRecent(unittest.TestCase):
    def antwort(self, *teile):
        c = mock.Mock(capabilities=("CONDSTORE",))
        c.uid.return_value = ("OK", list(teile))
        return m.hole_detail(c, 31)

    def test_recent_wird_ignoriert_andere_flags_bleiben(self):
        roh = b"a\r\n\r\nb"
        hd = self.antwort((b'1 (UID 31 FLAGS (\\Seen \\Recent \\Flagged) MODSEQ (5) RFC822.SIZE 6 BODY[] {6}', roh), b")")
        self.assertEqual(hd["flags"], {b"\\seen", b"\\flagged"})
        self.assertTrue(hd["flags_ok"])

    def test_widerspruechliche_flags_ausser_recent_bleiben_gesperrt(self):
        roh = b"a\r\n\r\nb"
        hd = self.antwort((b'1 (UID 31 FLAGS (\\Seen \\Recent) MODSEQ (5) RFC822.SIZE 6 BODY[] {6}', roh), b")",
                          b"1 (UID 31 FLAGS (\\Seen))")
        self.assertTrue(hd["flags_ok"])
        hd = self.antwort((b'1 (UID 31 FLAGS (\\Seen) MODSEQ (5) RFC822.SIZE 6 BODY[] {6}', roh), b")",
                          b"1 (UID 31 FLAGS (\\Seen \\Flagged))")
        self.assertFalse(hd["flags_ok"])


class TestPatchLive(Basis):
    def test_P1_copyuid_doppelt_identisch_jetzt_bestaetigt(self):
        self.starten(copyuid="beide")
        self.altstand()
        self.assertEqual(self.lauf("move-test", "--fortsetzen"), 0, self.aus)
        self.assertEqual(self.lauf("move-test", "--fortsetzen", "--ausfuehren"), 0, self.aus)
        self.assertEqual(self.phase(), "bestaetigt")
        self.assertEqual(len(self.moves()), 2)
        self.assertEqual(sorted(self.s.boxes["Gefiltert"].mails), [31])
        self.assertFalse(self.s.boxes["INBOX"].mails)
        self.assertEqual(self.lauf("move-test", "--fortsetzen", "--ausfuehren"), 0, self.aus)
        self.assertIn("bereits bestätigt", self.aus)
        self.assertEqual(len(self.moves()), 2)

    def test_P2_copyuid_widerspruechlich_bleibt_gesperrt(self):
        self.starten(copyuid="widerspruch")
        self.altstand()
        self.assertEqual(self.lauf("move-test", "--fortsetzen", "--ausfuehren"), 1)
        self.assertIn("COPYUID", self.aus)
        self.assertEqual(self.phase(), "hinweg_gestartet")
        self.assertEqual(len(self.moves()), 1)
        self.assertEqual(self.lauf("move-test", "--fortsetzen", "--ausfuehren"), 1)
        self.assertEqual(len(self.moves()), 1)

    def test_P3_recent_von_anderem_client_beansprucht_jetzt_bestaetigt(self):
        self.starten(recent=True)
        self.altstand()
        def anderer_client(s, rest, ordner):
            if rest.startswith("UID FETCH") and ordner == "INBOX":
                for x in s.boxes["INBOX"].mails.values():
                    x["recent"] = False
        self.s.nach.append(anderer_client)
        self.assertEqual(self.lauf("move-test", "--fortsetzen", "--ausfuehren"), 0, self.aus)
        self.assertEqual(self.phase(), "bestaetigt")

    def test_P4_recent_auf_testmail_in_gefiltert_beim_hinweg(self):
        self.starten(recent=True)
        self.altstand()
        self.s.boxes["Gefiltert"].mails[30]["recent"] = True     # noch von keiner Sitzung beansprucht
        self.assertEqual(self.lauf("move-test", "--fortsetzen"), 0, self.aus)
        self.assertEqual(self.lauf("move-test", "--fortsetzen", "--ausfuehren"), 0, self.aus)
        self.assertEqual(self.phase(), "bestaetigt")

    def test_P5_keyword_oder_modseq_aenderung_sperrt_weiterhin(self):
        self.starten()
        self.altstand()
        gesetzt = []
        def keyword(s, rest, ordner):
            if rest.startswith("UID FETCH") and ordner == "INBOX" and not gesetzt and s.boxes["INBOX"].mails:
                u = max(s.boxes["INBOX"].mails)
                s.aendere("INBOX", u, add={"$NotJunk"}); gesetzt.append(u)
        self.s.nach.append(keyword)
        self.assertEqual(self.lauf("move-test", "--fortsetzen", "--ausfuehren"), 1)
        self.assertEqual(self.phase(), "vor_rueckweg")

    def test_P6_flagged_kurz_vor_move_sperrt_weiterhin(self):
        self.starten(recent=True)
        self.altstand()
        orig = m.schreibe
        def schreibe(p, d):
            orig(p, d)
            if isinstance(d, dict) and d.get("phase") == "hinweg_gestartet":
                self.s.aendere("Gefiltert", 30, add={r"\Flagged"})
        with mock.patch.object(m, "schreibe", schreibe):
            self.assertEqual(self.lauf("move-test", "--fortsetzen", "--ausfuehren"), 1)
        self.assertEqual(len(self.moves()), 1)
        self.assertEqual(self.phase(), "hinweg_gestartet")

    def test_P7_deleted_und_flagged_vor_dem_lauf_sperren_weiterhin(self):
        for flag in (r"\Deleted", r"\Flagged"):
            with self.subTest(flag=flag):
                self.starten(recent=True)
                self.altstand()
                self.s.aendere("Gefiltert", 30, add={flag})
                vorher = self.protokoll.read_bytes()
                self.assertEqual(self.lauf("move-test", "--fortsetzen"), 1)
                self.assertEqual(self.lauf("move-test", "--fortsetzen", "--ausfuehren"), 1)
                self.assertEqual(self.protokoll.read_bytes(), vorher)
                self.assertFalse(self.moves())


class TestPatchRegulaer(basis.MailTestBasis):
    def _vorbereiten(self):
        self.start(kopiere_flags=True)
        self.s.neu("INBOX", basis.mail("Shop <news@shop.test>", "Rabatt"))
        self.lauf("pruefen")
        self.assertEqual(self.entscheide(*[(e, "aussortieren", "werbung") for e in self.liste()]), 0, self.aus)

    def _mit_copyuid(self, zusatz):
        orig = m._uid_antwort
        def mehrfach(c, code, anzahl):
            if code == "COPYUID":
                w = c.untagged_responses.get("COPYUID")
                if w:
                    w.append(zusatz(w[0]))
            return orig(c, code, anzahl)
        return mock.patch.object(m, "_uid_antwort", mehrfach)

    def test_P8_regulaer_identisches_copyuid_doppelt_verschoben(self):
        self._vorbereiten()
        with self._mit_copyuid(lambda w: w):
            self.assertEqual(self.lauf("verschieben", "--ausfuehren"), 0, self.aus)
        verlauf = json.loads((self.z / "Verlauf.json").read_text(encoding="utf-8"))
        self.assertEqual([v["status"] for v in verlauf.values()], ["verschoben"])
        self.assertFalse(any("transfer" in v for v in verlauf.values()))

    def test_P9_regulaer_abweichendes_copyuid_bleibt_unklar(self):
        self._vorbereiten()
        with self._mit_copyuid(lambda w: w[:-1] + b"9"):
            self.assertEqual(self.lauf("verschieben", "--ausfuehren"), 1)
        verlauf = json.loads((self.z / "Verlauf.json").read_text(encoding="utf-8"))
        self.assertEqual([v["status"] for v in verlauf.values()], ["in_arbeit"])
        self.assertEqual(self.lauf("verschieben", "--ausfuehren"), 1)
        self.assertEqual(sum(b.startswith("UID MOVE") for b in self.s.befehle), 1)


class TestM3KeineZweiteTestmail(Basis):
    def test_blinder_index_kein_zweites_append(self):
        self.starten()
        for _ in range(201):
            self.s.neu("INBOX", b"From: a@example.invalid\r\n\r\nx")
        self.s.neu("INBOX", VORLAGE)
        self.s.suche_leer = {"FROM", "SUBJECT"}
        self.gesperrt()

    def test_testmail_waehrend_ordnersuche_verschoben(self):
        self.starten()
        uid = self.s.neu("Junk", VORLAGE)

        def client(server, cmd, name):
            if name == "Junk" and cmd.startswith("EXAMINE"):
                server.nach.remove(client)
                server.neu("Gefiltert", server.boxes["Junk"].mails.pop(uid)["roh"])
        self.s.nach.append(client)
        self.gesperrt()

    def test_parallele_probe_anderes_zustandsverzeichnis(self):
        self.starten()
        echt = m._test_anlegen
        zweiter_lauf = []

        def dazwischen(*args):
            with tempfile.TemporaryDirectory() as tmp, mock.patch.object(self, "z", Path(tmp)), \
                    mock.patch.object(m, "_test_anlegen", echt):
                zweiter_lauf.append(self.neuer_lauf())
            return echt(*args)
        with mock.patch.object(m, "_test_anlegen", dazwischen):
            self.neuer_lauf()
        self.assertEqual(len(self.appends()), 1)
        self.assertEqual(zweiter_lauf, [1])

    def test_probe_bei_deleted_kein_append_kein_verlust(self):
        self.starten(move_loescht_deleted=True)
        uid = self.s.neu("INBOX", b"From: a@example.invalid\r\n\r\nx", flags=[r"\Deleted"])
        self.neuer_lauf()
        self.assertIn(uid, self.s.boxes["INBOX"].mails)
        self.assertFalse(self.appends())

    def neuer_lauf(self):
        return self.lauf("move-test", "--ausfuehren")

    def appends(self):
        return [b for _, b in self.s.befehle if b.startswith("APPEND")]

    def gesperrt(self):
        self.assertEqual(self.neuer_lauf(), 1, self.aus)
        self.assertFalse(self.appends())
        self.assertFalse(self.protokoll.exists())

    def test_M3_1_fruehere_testmail_in_jedem_ordner_sperrt(self):
        for ordner in ("Gefiltert", "INBOX", "Junk", "Deleted Messages"):
            with self.subTest(ordner=ordner):
                self.starten()
                self.s.neu(ordner, VORLAGE + b"\r\n", [r"\Seen"], recent=False)
                self.gesperrt()
                self.assertIn("Frühere Testmail", self.aus)
                self.assertIn(ordner, self.aus)

    def test_M3_2_ein_merkmal_genuegt(self):
        for roh in (b"From: Mail check <check@example.invalid>\r\nSubject: anders\r\n\r\nx\r\n",
                    b"From: a@x.test\r\nSubject: Muse MOVE test 123\r\n\r\nx\r\n",
                    b"From: CHECK@EXAMPLE.INVALID\r\nSubject: x\r\n\r\nx\r\n"):
            with self.subTest(roh=roh):
                self.starten()
                self.s.neu("Gefiltert", roh, recent=False)
                self.gesperrt()

    def test_M3_3_ohne_fruehere_testmail_genau_eine_probe(self):
        self.starten()
        self.s.neu("INBOX", b"From: a@x.test\r\nSubject: Hallo\r\n\r\nMuse MOVE test check@example.invalid\r\n", recent=False)
        self.s.neu("Gefiltert", b"From: check@other.test\r\nSubject: Muse test\r\n\r\nx\r\n", recent=False)
        self.assertEqual(self.neuer_lauf(), 0, self.aus)
        self.assertEqual(self.phase(), "bestaetigt")
        self.assertEqual(len(self.appends()), 1)
        vor_append = [b for _, b in self.s.befehle[:[b for _, b in self.s.befehle].index(self.appends()[0])]]
        self.assertFalse([b for b in vor_append if b.startswith(("SELECT", "UID MOVE", "CREATE"))])
        self.assertEqual(sum(b.startswith("UID SEARCH FROM") for b in vor_append), len(self.s.boxes))
        self.assertEqual(sum(b.startswith("UID SEARCH SUBJECT") for b in vor_append), len(self.s.boxes))
        self.assertEqual(self.neuer_lauf(), 0, self.aus)
        self.assertIn("bereits bestätigt", self.aus)
        self.assertEqual(len(self.appends()), 1)

    def test_M3_4_nachweis_fehlt_anderes_zustandsverzeichnis(self):
        self.starten()
        self.assertEqual(self.neuer_lauf(), 0, self.aus)
        self.protokoll.unlink()                     # z.B. neuer Arbeitsordner ohne alten Zustand
        self.assertEqual(self.neuer_lauf(), 1, self.aus)
        self.assertIn("Frühere Testmail in „Gefiltert“", self.aus)
        self.assertEqual(len(self.appends()), 1)
        self.assertFalse(self.protokoll.exists())

    def test_M3_5_unklare_suche_sperrt(self):
        for art in ("NO", "muell", "esearch"):
            with self.subTest(art=art):
                self.starten(leere_suche="esearch" if art == "esearch" else "ohne_zeile")
                if art != "esearch":
                    self.s.suche_fehler = art
                self.gesperrt()

    def test_M3_6_fortsetzen_unveraendert_ohne_suche(self):
        self.starten()
        self.altstand()
        self.assertEqual(self.lauf("move-test", "--fortsetzen", "--ausfuehren"), 0, self.aus)
        self.assertFalse([b for _, b in self.s.befehle if b.startswith("APPEND")])
        # Nur die lesende Selbstpruefung im Filterordner, keine Sperrsuche ueber alle Ordner
        self.assertEqual({o for o, b in self.s.befehle if b.startswith(("UID SEARCH FROM", "UID SEARCH SUBJECT"))},
                         {"Gefiltert"})
        self.assertEqual(self.phase(), "bestaetigt")

    def test_M3_7_offener_nachweis_sperrt_vor_jeder_suche(self):
        self.starten()
        self.altstand()
        self.assertEqual(self.neuer_lauf(), 1)
        self.assertIn("Offener MOVE-Test", self.aus)
        self.assertFalse([b for _, b in self.s.befehle if "SEARCH" in b or b.startswith("APPEND")])


class TestSuchsperreSelbstpruefung(Basis):
    def lesend(self):
        vorher = self.protokoll.read_bytes()
        rc = self.lauf("move-test", "--fortsetzen")
        self.assertEqual(self.protokoll.read_bytes(), vorher)
        self.assertFalse([b for _, b in self.s.befehle if b.startswith(("SELECT", "APPEND", "UID MOVE"))])
        return rc

    def test_S1_wirksam_gemeldet_und_lesend(self):
        self.starten()
        self.altstand()
        self.assertEqual(self.lesend(), 0, self.aus)
        self.assertIn("Suchsperre gegen zweite Testmail: wirksam", self.aus)
        self.assertIn("UID 30", self.aus)
        self.assertIn("Wiederaufnahme geprüft", self.aus)
        suchen = [(o, b) for o, b in self.s.befehle if b.startswith(("UID SEARCH FROM", "UID SEARCH SUBJECT"))]
        self.assertEqual(suchen, [("Gefiltert", 'UID SEARCH FROM "check@example.invalid"'),
                                  ("Gefiltert", 'UID SEARCH SUBJECT "Muse MOVE test"')])

    def test_S2_icloud_findet_nichts_meldet_nicht_belegt_ohne_sperre(self):
        for leer in ({"FROM"}, {"SUBJECT"}, {"FROM", "SUBJECT"}):
            with self.subTest(leer=leer):
                self.starten()
                self.altstand()
                self.s.suche_leer = leer
                self.assertEqual(self.lesend(), 0, self.aus)
                self.assertIn("NICHT belegt", self.aus)
                for feld in leer:
                    self.assertIn(f"{feld}: Testmail nicht gefunden", self.aus)
                self.assertNotIn(": wirksam", self.aus)
                self.assertEqual(self.lauf("move-test", "--fortsetzen", "--ausfuehren"), 0, self.aus)
                self.assertEqual(self.phase(), "bestaetigt")

    def test_S3_abgelehnte_oder_unklare_suche(self):
        for art, text in (("NO", "Suche abgelehnt"), ("BAD", "Suche abgelehnt"), ("muell", "Antwort unklar")):
            with self.subTest(art=art):
                self.starten()
                self.altstand()
                self.s.suche_fehler = art
                self.assertEqual(self.lesend(), 0, self.aus)
                self.assertIn("NICHT belegt", self.aus)
                self.assertIn(text, self.aus)

    def test_S4_weitere_treffer_werden_genannt(self):
        self.starten()
        self.altstand()
        self.s.neu("Gefiltert", b"From: Mail check <check@example.invalid>\r\nSubject: alt\r\n\r\nx\r\n", recent=False)
        self.assertEqual(self.lesend(), 0, self.aus)
        self.assertIn("wirksam", self.aus)
        self.assertIn("Weitere passende Mails in „Gefiltert“: UID 31", self.aus)

    def test_S5_uidvalidity_wechsel_vor_selbstpruefung_sperrt(self):
        self.starten()
        self.altstand()
        def wechsel(s, rest, ordner):
            if rest.startswith("UID SEARCH HEADER") and ordner == "INBOX":
                s.boxes["Gefiltert"].val = 100
        self.s.nach.append(wechsel)
        vorher = self.protokoll.read_bytes()
        self.assertEqual(self.lauf("move-test", "--fortsetzen", "--ausfuehren"), 1)
        self.assertIn("UIDVALIDITY", self.aus)
        self.assertEqual(self.protokoll.read_bytes(), vorher)
        self.assertFalse(self.moves())

    def test_S6_verbindungsabbruch_waehrend_selbstpruefung_sperrt(self):
        self.starten()
        self.altstand()
        orig = m.imaplib.IMAP4.uid
        def uid(c, cmd, *args):
            if cmd == "SEARCH" and args and args[0] == "SUBJECT":
                raise m.imaplib.IMAP4.abort("Abbruch")
            return orig(c, cmd, *args)
        vorher = self.protokoll.read_bytes()
        with mock.patch.object(m.imaplib.IMAP4, "uid", uid):
            self.assertEqual(self.lauf("move-test", "--fortsetzen", "--ausfuehren"), 1)
        self.assertEqual(self.protokoll.read_bytes(), vorher)
        self.assertFalse(self.moves())

    def test_S7_ausfuehren_meldet_selbstpruefung_vor_dem_move(self):
        self.starten()
        self.altstand()
        self.assertEqual(self.lauf("move-test", "--fortsetzen", "--ausfuehren"), 0, self.aus)
        self.assertLess(self.aus.index("Suchsperre gegen zweite Testmail: wirksam"), self.aus.index("MOVE bestätigt"))
        befehle = [b for _, b in self.s.befehle]
        self.assertLess(max(i for i, b in enumerate(befehle) if b.startswith("UID SEARCH SUBJECT")),
                        min(i for i, b in enumerate(befehle) if b.startswith("UID MOVE")))



class FakeSuche:
    def __init__(self, daten, esearch=None, typ="OK"):
        self.daten, self.esearch, self.typ = daten, esearch, typ

        self.offen = None

    def uid(self, *args):
        self.offen = self.esearch      # der Server antwortet waehrend des Befehls
        return self.typ, self.daten

    def response(self, code):
        wert, self.offen = self.offen, None
        return code, [wert]


class TestUidSuche(unittest.TestCase):
    def test_leer_in_allen_formen(self):
        for daten in ([None], [], [b""]):
            with self.subTest(daten=daten):
                self.assertEqual(m._uid_suche(FakeSuche(daten), "Test", "ALL"), [])

    def test_treffer_streng(self):
        self.assertEqual(m._uid_suche(FakeSuche([b"31"]), "Test", "ALL"), [31])
        self.assertEqual(m._uid_suche(FakeSuche([b"31 45"]), "Test", "ALL"), [31, 45])
        for daten in ([b"31", b""], [b"31", b"45"], [b"31 31"], [b"abc"], [b"0"], [b"31:45"], [None, None], [(b"x", b"y")]):
            with self.subTest(daten=daten):
                with self.assertRaises(m.Stopp):
                    m._uid_suche(FakeSuche(daten), "Test", "ALL")

    def test_esearch_oder_fehler_sperrt(self):
        with self.assertRaises(m.Stopp):
            m._uid_suche(FakeSuche([None], esearch=b'(TAG "A1") UID'), "Test", "ALL")
        with self.assertRaises(m.Stopp):
            m._uid_suche(FakeSuche([b"no"], typ="NO"), "Test", "ALL")


class TestAbmeldungenZweiStufen(basis.MailTestBasis):
    """abmeldungen lädt erst Kopfzeilen und die ganze Mail nur bei einem Kandidaten (ab 2026-12-17.6)."""

    def einrichten(self):
        self.start()
        datum = (dt.date.today() - dt.timedelta(days=10)).isoformat()
        (self.z / "a.json").write_text(json.dumps([
            {"name": "Shop", "domains": ["shop.test"], "datum": datum, "status": "abgemeldet", "weg": "t", "beleg": "t"},
            {"name": "Verein", "domains": ["verein.test"], "list_ids": ["liste.verein.test"], "datum": datum,
             "status": "angenommen", "weg": "t", "beleg": "t"},
        ]), encoding="utf-8")
        self.assertEqual(self.lauf("abmeldung-eintragen", "--datei", self.z / "a.json"), 0, self.aus)
        mail, groß = basis.mail, "x" * 50000
        doppelt = mail("Shop <news@shop.test>", "Doppelt", tage=1)
        zeit = dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=1)
        kandidaten = [
            ("INBOX", mail("Shop <news@shop.test>", "Angebot 1", tage=2), None),
            ("Junk", mail("Shop <angebote@shop.test>", "Angebot 2", tage=3), None),
            ("INBOX", mail("Liste <post@versand.test>", "Rundbrief", extra="List-ID: Rundbrief <liste.verein.test>\r\n"), None),
            ("INBOX", doppelt, zeit),
            ("Deleted Messages", doppelt, zeit),
            ("INBOX", mail("Shop <news@shop.test", "Kaputter Absender", tage=1), None),
        ]
        fremd = [
            ("INBOX", mail("Bank <info@bank.test>", "Kontoauszug", text=groß)),
            ("INBOX", mail("Shop DE <news@shop.de>", "Andere Domain", tage=4)),
            ("INBOX", mail("Freund <a@freunde.test>", "Hallo", text=groß, anhang="bild.pdf")),
            ("Junk", mail("Spam <x@spam.test>", "Gewinn", text=groß)),
            ("Deleted Messages", mail("Alt <b@alt.test>", "Alt", text=groß)),
            ("INBOX", mail("Liste <post@versand.test>", "Andere Liste", extra="List-ID: <liste.andere.test>\r\n")),
        ]
        for ordner, roh, idate in kandidaten:
            self.s.neu(ordner, roh, internaldate=idate)
        for ordner, roh in fremd:
            self.s.neu(ordner, roh)
        return len(kandidaten), len(kandidaten) + len(fremd)

    def bericht(self):
        self.s.befehle.clear()
        self.assertEqual(self.lauf("abmeldungen"), 0, self.aus)
        fetch = [b for b in self.s.befehle if b.startswith("UID FETCH")]
        voll = sum("BODY.PEEK[]" in b for b in fetch)
        kopf = sum("BODY.PEEK[HEADER]" in b for b in fetch)
        return json.loads((self.z / "Abmeldebericht.json").read_text(encoding="utf-8"))["eintraege"], self.aus, voll, kopf

    def test_A1_gleiches_ergebnis_nur_kandidaten_ganz_geladen(self):
        n_kand, n_alle = self.einrichten()
        neu, aus_neu, voll, kopf = self.bericht()
        self.assertEqual((voll, kopf), (n_kand, n_alle))
        # Gegenprobe: Kopfabruf liefert die ganze Mail, also das Verhalten bis 2026-12-17.5.
        echt = m.hole
        def ganz(c, uid, teil="BODY.PEEK[]"):
            return echt(c, uid, "BODY.PEEK[]")
        with mock.patch.object(m, "hole", ganz):
            alt, aus_alt, voll_alt, _ = self.bericht()
        self.assertEqual(voll_alt, n_alle + n_kand)
        self.assertEqual(neu, alt)
        self.assertEqual(aus_neu, aus_alt)
        funde = {e["id"]: e for e in neu}
        self.assertTrue(funde["shop.test"]["stand"])
        self.assertIn("Rundbrief", json.dumps(funde["verein.test"], ensure_ascii=False))

    def test_A2_kopfabruf_fehlerhaft_sperrt_wie_bisher(self):
        self.einrichten()
        echt = m.hole_detail
        def kaputt(c, uid, teil="BODY.PEEK[]"):
            if teil == "BODY.PEEK[HEADER]":
                raise m.Stopp("Die Mail wurde nicht eindeutig geliefert.")
            return echt(c, uid, teil)
        with mock.patch.object(m, "hole_detail", kaputt):
            self.assertNotEqual(self.lauf("abmeldungen"), 0)
        self.assertIn("nicht eindeutig", self.aus)

    def test_A3_zuordnung_aus_kopfzeilen_gleich_ganzer_mail(self):
        fixtures = json.loads((Path(m.__file__).parent / "header_fixtures.json").read_text(encoding="utf-8"))
        proben = ["\r\n".join(z).encode() + b"\r\n\r\nText\r\n" for z in fixtures.values()]
        proben += [basis.mail(v, "B", extra=x, text="y" * 3000, anhang=a) for v, x, a in (
            ("Shop <news@shop.test>", "", None), ("S <n@mail.shop.de>", "", "a.pdf"),
            ("L <p@versand.test>", "List-ID: R <liste.verein.test>\r\n", None), ("Kaputt <n@shop.test", "", None))]
        eintraege = [{"domains": ["shop.test"]}, {"domains": ["verein.test"], "list_ids": ["liste.verein.test"]},
                     {"domains": ["x.test"], "alias_domains": ["shop.de"]}]
        for roh in proben:
            ganz = email.message_from_bytes(roh, policy=email.policy.default)
            kopf = email.message_from_bytes(roh.split(b"\r\n\r\n")[0] + b"\r\n\r\n", policy=email.policy.default)
            von = m.email.utils.parseaddr(m.kopf(ganz, "From"))[1]
            for e in eintraege + [{"domains": [von.rpartition("@")[2] or "leer.test"]}]:
                with self.subTest(von=von, e=e):
                    self.assertEqual(m.zuordnung(e, kopf), m.zuordnung(e, ganz))


class TestN1SchutzGeloeschterMails(Basis):
    def _mit_move_nachweis(self, **kw):
        self.starten(**kw)
        self.altstand()
        self.assertEqual(self.lauf("move-test", "--fortsetzen", "--ausfuehren"), 0, self.aus)
        self.assertEqual(self.phase(), "bestaetigt")
        self.s.boxes["Gefiltert"].mails.clear()
        self.s.befehle.clear()

    def _liste(self):
        return json.loads((self.z / "Pruefliste.json").read_text(encoding="utf-8"))["eintraege"]

    def _entscheide(self, *paare):
        (self.z / "e.json").write_text(json.dumps([
            {"instanz_id": e["instanz_id"], "sha256": e["sha256"], "entscheidung": w, "art": a, "grund": "Test"}
            for e, w, a in paare
        ]), encoding="utf-8")
        return self.lauf("entscheiden", "--datei", self.z / "e.json")

    def _freigabe_id(self):
        match = re.search(r"Freigabe-ID:\s*([0-9a-f]+)", self.aus)
        self.assertIsNotNone(match, self.aus)
        return match.group(1)

    def test_N1_1_fremde_deleted_in_inbox_stoppt_verschieben(self):
        self._mit_move_nachweis()
        u_werbung = self.s.neu("INBOX", basis.mail("Shop <news@shop.test>", "Rabatt"))
        u_del1 = self.s.neu("INBOX", basis.mail("Freund <a@freunde.test>", "Alt 1"), [r"\Deleted"])
        u_del2 = self.s.neu("INBOX", basis.mail("Freund <b@freunde.test>", "Alt 2"), [r"\Deleted"])
        self.assertEqual(self.lauf("pruefen"), 0, self.aus)
        e = next(x for x in self._liste() if x["uid"] == u_werbung)
        self.assertEqual(self._entscheide((e, "aussortieren", "werbung")), 0, self.aus)
        self.s.befehle.clear()
        rc = self.lauf("verschieben", "--ausfuehren")
        self.assertEqual(rc, 0, self.aus)
        self.assertFalse(self.moves())
        self.assertIn("INBOX", self.aus)
        self.assertIn("2", self.aus)
        self.assertIn("INBOX: 1", self.aus)
        self.assertEqual(set(self.s.boxes["INBOX"].mails), {u_werbung, u_del1, u_del2})
        self.assertEqual(len(self.s.boxes["Gefiltert"].mails), 0)
        verlauf = json.loads((self.z / "Verlauf.json").read_text(encoding="utf-8"))
        self.assertEqual(verlauf[e["instanz_id"]]["status"], "offen")
        self.assertIn("(\\Deleted)", verlauf[e["instanz_id"]]["status_grund"])
        self.assertTrue(verlauf[e["instanz_id"]].get("status_utc"))
        self.assertNotIn("transfer", verlauf[e["instanz_id"]])

    def test_N1_2_fremde_deleted_in_junk_und_gefiltert_stoppt_retten_und_zurueckholen(self):
        # Retten aus Junk
        self._mit_move_nachweis()
        u_ziel = self.s.neu("Junk", basis.mail("Amt <post@behoerde.test>", "Bescheid"))
        u_del = self.s.neu("Junk", basis.mail("Spam <x@spam.test>", "Geloescht"), [r"\Deleted"])
        self.assertEqual(self.lauf("retten", "--uid", u_ziel), 0, self.aus)
        fid = self._freigabe_id()
        self.s.befehle.clear()
        self.assertEqual(self.lauf("retten", "--uid", u_ziel, "--ausfuehren", "--freigabe", fid), 1, self.aus)
        self.assertFalse(self.moves())
        self.assertIn("Junk", self.aus)
        self.assertIn("1", self.aus)
        self.assertEqual(set(self.s.boxes["Junk"].mails), {u_ziel, u_del})
        self.assertEqual(len(self.s.boxes["INBOX"].mails), 0)

        # Zurückholen aus Gefiltert
        self._mit_move_nachweis()
        u_ziel = self.s.neu("Gefiltert", basis.mail("Shop <news@shop.test>", "Bestellung"))
        u_del1 = self.s.neu("Gefiltert", basis.mail("Shop <a@shop.test>", "Del 1"), [r"\Deleted"])
        u_del2 = self.s.neu("Gefiltert", basis.mail("Shop <b@shop.test>", "Del 2"), [r"\Deleted"])
        self.assertEqual(self.lauf("zurueckholen", "--uid", u_ziel), 0, self.aus)
        fid = self._freigabe_id()
        self.s.befehle.clear()
        self.assertEqual(self.lauf("zurueckholen", "--uid", u_ziel, "--ausfuehren", "--freigabe", fid), 1, self.aus)
        self.assertFalse(self.moves())
        self.assertIn("Gefiltert", self.aus)
        self.assertIn("2", self.aus)
        self.assertEqual(set(self.s.boxes["Gefiltert"].mails), {u_ziel, u_del1, u_del2})
        self.assertEqual(len(self.s.boxes["INBOX"].mails), 0)

    def test_N1_3_ohne_deleted_normaler_ablauf_mit_leerer_suche_ohne_zeile(self):
        self._mit_move_nachweis(leere_suche="ohne_zeile")
        u_werbung = self.s.neu("INBOX", basis.mail("Shop <news@shop.test>", "Rabatt"))
        u_normal = self.s.neu("INBOX", basis.mail("Freund <a@freunde.test>", "Hallo"))
        self.assertEqual(self.lauf("pruefen"), 0, self.aus)
        e = next(x for x in self._liste() if x["uid"] == u_werbung)
        self.assertEqual(self._entscheide((e, "aussortieren", "werbung")), 0, self.aus)
        neu_eingetroffen = []
        def eingang_waehrend_move(s, rest, ordner):
            if rest.startswith("UID MOVE") and not neu_eingetroffen:
                neu_eingetroffen.append(s.neu("INBOX", basis.mail("Neu <n@x.test>", "Frisch")))
        self.s.nach.append(eingang_waehrend_move)
        self.s.befehle.clear()
        self.assertEqual(self.lauf("verschieben", "--ausfuehren"), 0, self.aus)
        self.assertIn("UID SEARCH DELETED", [b for _, b in self.s.befehle])
        self.assertIn("UID SEARCH ALL", [b for _, b in self.s.befehle])
        self.assertEqual(len(self.moves()), 1)
        self.assertEqual(set(self.s.boxes["INBOX"].mails), {u_normal, neu_eingetroffen[0]})
        self.assertEqual(len(self.s.boxes["Gefiltert"].mails), 1)
        verlauf = json.loads((self.z / "Verlauf.json").read_text(encoding="utf-8"))
        self.assertEqual(verlauf[e["instanz_id"]]["status"], "verschoben")
        self.assertNotIn("transfer", verlauf[e["instanz_id"]])

    def test_N1_4_deleted_suche_fehlerhaft_oder_abgelehnt_kein_move(self):
        for fehler in ("NO", "BAD", "muell", "esearch"):
            with self.subTest(fehler=fehler):
                self._mit_move_nachweis()
                u_werbung = self.s.neu("INBOX", basis.mail("Shop <news@shop.test>", "Rabatt"))
                self.assertEqual(self.lauf("pruefen"), 0, self.aus)
                e = next(x for x in self._liste() if x["uid"] == u_werbung)
                self.assertEqual(self._entscheide((e, "aussortieren", "werbung")), 0, self.aus)
                self.s.deleted_suche_fehler = fehler
                self.s.befehle.clear()
                self.lauf("verschieben", "--ausfuehren")
                self.assertFalse(self.moves(), self.aus)
                self.assertIn(u_werbung, self.s.boxes["INBOX"].mails)
                self.assertEqual(len(self.s.boxes["Gefiltert"].mails), 0)
                verlauf = json.loads((self.z / "Verlauf.json").read_text(encoding="utf-8"))
                self.assertNotIn("transfer", verlauf[e["instanz_id"]])

    def test_N1_5_gefahrmodell_nachkontrolle_meldet_fehlende_uid_und_stoppt_lauf(self):
        self._mit_move_nachweis(move_loescht_deleted=True, leere_suche="ohne_zeile")
        u_a = self.s.neu("INBOX", basis.mail("Shop <news@shop.test>", "Rabatt A"))
        u_b = self.s.neu("INBOX", basis.mail("Freund <b@freunde.test>", "Wichtige Mail B"))
        u_c = self.s.neu("INBOX", basis.mail("Shop <news@shop.test>", "Rabatt C"))
        self.assertEqual(self.lauf("pruefen"), 0, self.aus)
        e_a = next(x for x in self._liste() if x["uid"] == u_a)
        e_c = next(x for x in self._liste() if x["uid"] == u_c)
        self.assertEqual(self._entscheide((e_a, "aussortieren", "werbung"), (e_c, "aussortieren", "werbung")), 0, self.aus)
        markiert = []
        def markiere_zwischen_pruefung_und_move(s, rest, ordner):
            if rest == "UID SEARCH DELETED" and ordner == "INBOX" and not markiert:
                s.aendere("INBOX", u_b, add={r"\Deleted"})
                markiert.append(u_b)
        self.s.nach.append(markiere_zwischen_pruefung_und_move)
        self.s.befehle.clear()
        self.assertEqual(self.lauf("verschieben", "--ausfuehren"), 1, self.aus)
        self.assertEqual(len(self.moves()), 1)
        self.assertIn(str(u_b), self.aus)
        self.assertIn("Quellkontrolle nach MOVE:", self.aus)
        self.assertNotIn(u_b, self.s.boxes["INBOX"].mails)
        self.assertIn(u_c, self.s.boxes["INBOX"].mails)
        verlauf = json.loads((self.z / "Verlauf.json").read_text(encoding="utf-8"))
        self.assertEqual(verlauf[e_a["instanz_id"]]["status"], "verschoben")
        self.assertEqual(verlauf[e_a["instanz_id"]]["ziel_ordner"], "Gefiltert")
        self.assertEqual(verlauf[e_a["instanz_id"]]["quellalarm"]["fehlende_uids"], [u_b])
        self.assertNotIn("transfer", verlauf[e_a["instanz_id"]])
        self.assertEqual(verlauf[e_c["instanz_id"]]["status"], "offen")
        # Keine dauerhafte Sperre: nächster Lauf verschiebt C ohne weitere \Deleted-Mails
        self.s.befehle.clear()
        self.assertEqual(self.lauf("verschieben", "--ausfuehren"), 0, self.aus)
        self.assertEqual(len(self.moves()), 1)
        self.assertNotIn(u_c, self.s.boxes["INBOX"].mails)
        verlauf = json.loads((self.z / "Verlauf.json").read_text(encoding="utf-8"))
        self.assertEqual(verlauf[e_c["instanz_id"]]["status"], "verschoben")

    def test_N1_6_bestaetige_move_zuruecklegen_sperrt_bei_deleted_in_gefiltert(self):
        self._mit_move_nachweis()
        u_a = self.s.neu("INBOX", basis.mail("Shop <news@shop.test>", "Rabatt"))
        u_del = self.s.neu("Gefiltert", basis.mail("Alt <alt@shop.test>", "Fremd geloescht"), [r"\Deleted"])
        self.assertEqual(self.lauf("pruefen"), 0, self.aus)
        e_a = next(x for x in self._liste() if x["uid"] == u_a)
        self.assertEqual(self._entscheide((e_a, "aussortieren", "werbung")), 0, self.aus)
        geflaggt = []
        def flagge_vor_move(s, rest, ordner):
            if rest == "UID SEARCH ALL" and ordner == "INBOX" and not geflaggt:
                s.aendere("INBOX", u_a, add={r"\Flagged"})
                geflaggt.append(u_a)
        self.s.nach.append(flagge_vor_move)
        self.s.befehle.clear()
        self.assertEqual(self.lauf("verschieben", "--ausfuehren"), 1, self.aus)
        self.assertEqual(len(self.moves()), 1)
        self.assertIn("Gefiltert", self.aus)
        self.assertIn("1", self.aus)
        self.assertIn(u_del, self.s.boxes["Gefiltert"].mails)
        verlauf = json.loads((self.z / "Verlauf.json").read_text(encoding="utf-8"))
        self.assertEqual(verlauf[e_a["instanz_id"]]["status"], "in_arbeit")
        self.assertIn("transfer", verlauf[e_a["instanz_id"]])
        # Direkter Prüfaufruf von _bestaetige_move
        ziel_uid = verlauf[e_a["instanz_id"]]["transfer"]["ziel_uid"]
        with m.sitzung(self.z) as c:
            o = m.ordnerliste(c)
            status, grund, zinfo = m._bestaetige_move(c, o, "INBOX", "Gefiltert", e_a["sha256"], 99, ziel_uid)
        self.assertEqual(status, "fehler")
        self.assertIn("Gefiltert", grund)
        self.assertIsNone(zinfo)

    def test_N1_7_verbindung_zeigt_deleted_je_ordner_nur_lesend(self):
        self._mit_move_nachweis()
        self.s.neu("INBOX", basis.mail("A <a@x.test>", "1"))
        self.s.neu("INBOX", basis.mail("B <b@x.test>", "2"), [r"\Deleted"])
        self.s.neu("INBOX", basis.mail("C <c@x.test>", "3"), [r"\Deleted"])
        self.s.neu("Gefiltert", basis.mail("D <d@x.test>", "4"), [r"\Deleted"])
        self.s.befehle.clear()
        self.assertEqual(self.lauf("verbindung"), 0, self.aus)
        self.assertIn("INBOX: 2 \\Deleted", self.aus)
        self.assertIn("Junk: 0 \\Deleted", self.aus)
        self.assertIn("Gefiltert: 1 \\Deleted", self.aus)
        bef = [b for _, b in self.s.befehle]
        self.assertIn("UID SEARCH DELETED", bef)
        self.assertFalse(any(re.match(r"(SELECT|UID STORE|UID MOVE|UID COPY|EXPUNGE|CLOSE|APPEND)\b", b) for b in bef))


class _TestMixIn(Basis):
    def _mit_move_nachweis(self, **kw):
        self.starten(**kw)
        self.altstand()
        self.assertEqual(self.lauf("move-test", "--fortsetzen", "--ausfuehren"), 0, self.aus)
        self.assertEqual(self.phase(), "bestaetigt")
        self.s.boxes["Gefiltert"].mails.clear()
        self.s.befehle.clear()

    def _liste(self):
        return json.loads((self.z / "Pruefliste.json").read_text(encoding="utf-8"))["eintraege"]

    def _entscheide(self, *paare):
        (self.z / "e.json").write_text(json.dumps([
            {"instanz_id": e["instanz_id"], "sha256": e["sha256"], "entscheidung": w, "art": a, "grund": "Test"}
            for e, w, a in paare
        ]), encoding="utf-8")
        return self.lauf("entscheiden", "--datei", self.z / "e.json")

    def _freigabe_id(self):
        match = re.search(r"Freigabe-ID:\s*([0-9a-f]+)", self.aus)
        self.assertIsNotNone(match, self.aus)
        return match.group(1)


class TestM1RuecklegenJournal(_TestMixIn):
    def test_M1_1_markierung_waehrend_move_status_zurueckgelegt_kein_verwaister_transfer(self):
        self._mit_move_nachweis()
        u_a = self.s.neu("INBOX", basis.mail("Shop <news@shop.test>", "Rabatt A"))
        u_b = self.s.neu("INBOX", basis.mail("Shop <news@shop.test>", "Rabatt B"))
        u_c = self.s.neu("INBOX", basis.mail("Shop <news@shop.test>", "Rabatt C"))
        self.assertEqual(self.lauf("pruefen"), 0, self.aus)
        e_a = next(x for x in self._liste() if x["uid"] == u_a)
        e_b = next(x for x in self._liste() if x["uid"] == u_b)
        self.assertEqual(self._entscheide((e_a, "aussortieren", "werbung"), (e_b, "aussortieren", "werbung")), 0, self.aus)
        geflaggt = []
        def flagge_a(s, rest, ordner):
            if rest == "UID SEARCH ALL" and ordner == "INBOX" and not geflaggt:
                s.aendere("INBOX", u_a, add={r"\Flagged"})
                geflaggt.append(u_a)
        self.s.nach.append(flagge_a)
        self.s.befehle.clear()
        self.assertEqual(self.lauf("verschieben", "--ausfuehren"), 0, self.aus)
        verlauf = json.loads((self.z / "Verlauf.json").read_text(encoding="utf-8"))
        ea = verlauf[e_a["instanz_id"]]
        self.assertEqual(ea["status"], "zurueckgelegt")
        self.assertNotIn("transfer", ea)
        self.assertEqual(ea["uidvalidity"], 1)
        self.assertGreater(ea["uid"], u_c)
        self.assertIn(ea["uid"], self.s.boxes["INBOX"].mails)
        self.assertEqual(verlauf[e_b["instanz_id"]]["status"], "verschoben")
        # Weder move-test --fortsetzen noch Einzelverschiebung von C sind gesperrt
        self.assertEqual(self.lauf("move-test", "--fortsetzen"), 0, self.aus)
        e_c = next(x for x in self._liste() if x["uid"] == u_c)
        self.assertEqual(self._entscheide((e_c, "aussortieren", "werbung")), 0, self.aus)
        self.s.befehle.clear()
        self.assertEqual(self.lauf("verschieben", "--nur-instanz", e_c["instanz_id"], "--ausfuehren"), 0, self.aus)
        self.assertEqual(len(self.moves()), 1)
        # Erneuter Lauf fasst die zurückgelegte Mail nicht wieder an
        self.s.befehle.clear()
        self.assertEqual(self.lauf("verschieben", "--ausfuehren"), 0, self.aus)
        self.assertFalse(self.moves())

    def test_M1_2_abbruch_vor_rueck_move_wiederanlauf_nur_lesend(self):
        self._mit_move_nachweis()
        u_a = self.s.neu("INBOX", basis.mail("Shop <news@shop.test>", "Rabatt"))
        self.assertEqual(self.lauf("pruefen"), 0, self.aus)
        e_a = next(x for x in self._liste() if x["uid"] == u_a)
        self.assertEqual(self._entscheide((e_a, "aussortieren", "werbung")), 0, self.aus)
        def flagge_a(s, rest, ordner):
            if rest == "UID SEARCH ALL" and ordner == "INBOX" and u_a in s.boxes["INBOX"].mails:
                s.aendere("INBOX", u_a, add={r"\Flagged"})
        self.s.nach.append(flagge_a)
        orig_schreibe = m.schreibe
        def abbruch_vor_rueck(pfad, inhalt):
            orig_schreibe(pfad, inhalt)
            if isinstance(inhalt, dict) and any(
                isinstance(v, dict) and (v.get("transfer") or {}).get("phase") == "vor_ruecklegen"
                for v in inhalt.values()
            ):
                raise OSError("Abbruch vor Rück-MOVE")
        with mock.patch.object(m, "schreibe", abbruch_vor_rueck):
            self.assertEqual(self.lauf("verschieben", "--ausfuehren"), 1, self.aus)
        self.assertEqual(len(self.moves()), 1)
        verlauf = json.loads((self.z / "Verlauf.json").read_text(encoding="utf-8"))
        self.assertEqual(verlauf[e_a["instanz_id"]]["transfer"]["phase"], "vor_ruecklegen")
        # Wiederanlauf: Mail noch markiert im Ziel -> kein zweiter Rück-MOVE, status in_arbeit
        self.s.befehle.clear()
        self.assertEqual(self.lauf("verschieben", "--ausfuehren"), 1, self.aus)
        self.assertFalse(self.moves())
        verlauf = json.loads((self.z / "Verlauf.json").read_text(encoding="utf-8"))
        self.assertEqual(verlauf[e_a["instanz_id"]]["status"], "in_arbeit")
        self.assertIn("transfer", verlauf[e_a["instanz_id"]])
        # Nach Entfernen von \Flagged im Ziel löst der lesende Wiederanlauf als verschoben auf
        zu = verlauf[e_a["instanz_id"]]["transfer"]["ziel_uid"]
        self.s.aendere("Gefiltert", zu, remove={r"\Flagged"})
        self.s.befehle.clear()
        self.assertEqual(self.lauf("verschieben", "--ausfuehren"), 0, self.aus)
        self.assertFalse(self.moves())
        verlauf = json.loads((self.z / "Verlauf.json").read_text(encoding="utf-8"))
        self.assertEqual(verlauf[e_a["instanz_id"]]["status"], "verschoben")
        self.assertNotIn("transfer", verlauf[e_a["instanz_id"]])

    def test_M1_3_abbruch_nach_rueck_move_vor_copyuid_wiederanlauf_sperrt(self):
        self._mit_move_nachweis()
        u_a = self.s.neu("INBOX", basis.mail("Shop <news@shop.test>", "Rabatt"))
        self.assertEqual(self.lauf("pruefen"), 0, self.aus)
        e_a = next(x for x in self._liste() if x["uid"] == u_a)
        self.assertEqual(self._entscheide((e_a, "aussortieren", "werbung")), 0, self.aus)
        def flagge_a(s, rest, ordner):
            if rest == "UID SEARCH ALL" and ordner == "INBOX" and u_a in s.boxes["INBOX"].mails:
                s.aendere("INBOX", u_a, add={r"\Flagged"})
        self.s.nach.append(flagge_a)
        orig_cu = m._parse_copyuid
        calls = [0]
        def cu_verlust(c):
            calls[0] += 1
            if calls[0] == 2:
                return None
            return orig_cu(c)
        with mock.patch.object(m, "_parse_copyuid", cu_verlust):
            self.assertEqual(self.lauf("verschieben", "--ausfuehren"), 1, self.aus)
        self.assertEqual(len(self.moves()), 2)
        verlauf = json.loads((self.z / "Verlauf.json").read_text(encoding="utf-8"))
        self.assertEqual(verlauf[e_a["instanz_id"]]["status"], "in_arbeit")
        self.assertEqual(verlauf[e_a["instanz_id"]]["transfer"]["phase"], "vor_ruecklegen")
        self.s.befehle.clear()
        self.assertEqual(self.lauf("verschieben", "--ausfuehren"), 1, self.aus)
        self.assertFalse(self.moves())
        verlauf = json.loads((self.z / "Verlauf.json").read_text(encoding="utf-8"))
        self.assertEqual(verlauf[e_a["instanz_id"]]["status"], "in_arbeit")
        self.assertIn("transfer", verlauf[e_a["instanz_id"]])

    def test_M1_4_abbruch_nach_ruecklegen_bestaetigt_wiederanlauf_schliesst_ab(self):
        self._mit_move_nachweis()
        u_a = self.s.neu("INBOX", basis.mail("Shop <news@shop.test>", "Rabatt"))
        self.assertEqual(self.lauf("pruefen"), 0, self.aus)
        e_a = next(x for x in self._liste() if x["uid"] == u_a)
        self.assertEqual(self._entscheide((e_a, "aussortieren", "werbung")), 0, self.aus)
        def flagge_a(s, rest, ordner):
            if rest == "UID SEARCH ALL" and ordner == "INBOX" and u_a in s.boxes["INBOX"].mails:
                s.aendere("INBOX", u_a, add={r"\Flagged"})
        self.s.nach.append(flagge_a)
        orig_schreibe = m.schreibe
        def abbruch_nach_rb(pfad, inhalt):
            orig_schreibe(pfad, inhalt)
            if isinstance(inhalt, dict) and any(
                isinstance(v, dict) and (v.get("transfer") or {}).get("phase") == "ruecklegen_bestaetigt"
                for v in inhalt.values()
            ):
                raise OSError("Abbruch nach ruecklegen_bestaetigt")
        with mock.patch.object(m, "schreibe", abbruch_nach_rb):
            self.assertEqual(self.lauf("verschieben", "--ausfuehren"), 1, self.aus)
        verlauf = json.loads((self.z / "Verlauf.json").read_text(encoding="utf-8"))
        tr = verlauf[e_a["instanz_id"]]["transfer"]
        self.assertEqual(tr["phase"], "ruecklegen_bestaetigt")
        ru = tr["rueck_uid"]
        self.s.befehle.clear()
        self.assertEqual(self.lauf("verschieben", "--ausfuehren"), 0, self.aus)
        self.assertFalse(self.moves())
        verlauf = json.loads((self.z / "Verlauf.json").read_text(encoding="utf-8"))
        ea = verlauf[e_a["instanz_id"]]
        self.assertEqual(ea["status"], "zurueckgelegt")
        self.assertEqual(ea["uid"], ru)
        self.assertNotIn("transfer", ea)

        # Negativfall: Mail fehlt an rueck_uid -> Fehler, Transfer bleibt
        self._mit_move_nachweis()
        u_2 = self.s.neu("INBOX", basis.mail("Shop <news@shop.test>", "Rabatt 2"))
        self.assertEqual(self.lauf("pruefen"), 0, self.aus)
        e_2 = next(x for x in self._liste() if x["uid"] == u_2)
        self.assertEqual(self._entscheide((e_2, "aussortieren", "werbung")), 0, self.aus)
        def flagge_2(s, rest, ordner):
            if rest == "UID SEARCH ALL" and ordner == "INBOX" and u_2 in s.boxes["INBOX"].mails:
                s.aendere("INBOX", u_2, add={r"\Flagged"})
        self.s.nach.append(flagge_2)
        with mock.patch.object(m, "schreibe", abbruch_nach_rb):
            self.assertEqual(self.lauf("verschieben", "--ausfuehren"), 1, self.aus)
        tr2 = json.loads((self.z / "Verlauf.json").read_text(encoding="utf-8"))[e_2["instanz_id"]]["transfer"]
        self.s.boxes["INBOX"].mails.pop(tr2["rueck_uid"])
        self.s.befehle.clear()
        self.assertEqual(self.lauf("verschieben", "--ausfuehren"), 1, self.aus)
        self.assertFalse(self.moves())
        verlauf2 = json.loads((self.z / "Verlauf.json").read_text(encoding="utf-8"))
        self.assertEqual(verlauf2[e_2["instanz_id"]]["status"], "in_arbeit")
        self.assertIn("transfer", verlauf2[e_2["instanz_id"]])


class TestM2RettenZurueckholenFlagged(_TestMixIn):
    def test_M2_1_bereits_markierte_mail_retten_und_zurueckholen(self):
        # Retten aus Junk mit \Flagged
        self._mit_move_nachweis()
        u_j = self.s.neu("Junk", basis.mail("Amt <post@behoerde.test>", "Bescheid"), [r"\Flagged"])
        self.assertEqual(self.lauf("retten", "--uid", u_j), 0, self.aus)
        fid = self._freigabe_id()
        self.s.befehle.clear()
        self.assertEqual(self.lauf("retten", "--uid", u_j, "--ausfuehren", "--freigabe", fid), 0, self.aus)
        self.assertEqual(len(self.moves()), 1)
        self.assertEqual(len(self.s.boxes["Junk"].mails), 0)
        self.assertEqual(len(self.s.boxes["INBOX"].mails), 1)
        verlauf = json.loads((self.z / "Verlauf.json").read_text(encoding="utf-8"))
        v = next(iter(verlauf.values()))
        self.assertEqual((v["ordner"], v["entscheidung"], v["status"]), ("INBOX", "behalten", "gerettet"))
        self.assertEqual(v["konto_hash"], m._konto_hash())
        self.assertEqual(json.loads((self.z / "Freigaben.json").read_text(encoding="utf-8")), {})

        # Zurückholen aus Gefiltert mit \Flagged
        self._mit_move_nachweis()
        u_g = self.s.neu("Gefiltert", basis.mail("Shop <news@shop.test>", "Bestellung"), [r"\Flagged"])
        self.assertEqual(self.lauf("zurueckholen", "--uid", u_g), 0, self.aus)
        fid2 = self._freigabe_id()
        self.s.befehle.clear()
        self.assertEqual(self.lauf("zurueckholen", "--uid", u_g, "--ausfuehren", "--freigabe", fid2), 0, self.aus)
        self.assertEqual(len(self.moves()), 1)
        self.assertEqual(len(self.s.boxes["Gefiltert"].mails), 0)
        self.assertEqual(len(self.s.boxes["INBOX"].mails), 1)
        verlauf2 = json.loads((self.z / "Verlauf.json").read_text(encoding="utf-8"))
        v2 = next(iter(verlauf2.values()))
        self.assertEqual((v2["ordner"], v2["entscheidung"], v2["status"]), ("INBOX", "behalten", "zurueckgeholt"))
        self.assertEqual(json.loads((self.z / "Freigaben.json").read_text(encoding="utf-8")), {})

    def test_M2_2_markierung_waehrend_rettung_kein_rueck_move(self):
        self._mit_move_nachweis()
        u_j = self.s.neu("Junk", basis.mail("Amt <post@behoerde.test>", "Wichtig"))
        self.assertEqual(self.lauf("retten", "--uid", u_j), 0, self.aus)
        fid = self._freigabe_id()
        geflaggt = []
        def flagge_waehrend_rettung(s, rest, ordner):
            if rest == "UID SEARCH ALL" and ordner == "Junk" and not geflaggt:
                s.aendere("Junk", u_j, add={r"\Flagged"})
                geflaggt.append(u_j)
        self.s.nach.append(flagge_waehrend_rettung)
        self.s.befehle.clear()
        self.assertEqual(self.lauf("retten", "--uid", u_j, "--ausfuehren", "--freigabe", fid), 0, self.aus)
        self.assertEqual(len(self.moves()), 1)
        self.assertEqual(len(self.s.boxes["Junk"].mails), 0)
        inbox_mails = list(self.s.boxes["INBOX"].mails.values())
        self.assertEqual(len(inbox_mails), 1)
        self.assertIn(r"\Flagged", inbox_mails[0]["flags"])
        v = next(iter(json.loads((self.z / "Verlauf.json").read_text(encoding="utf-8")).values()))
        self.assertEqual((v["ordner"], v["entscheidung"], v["status"]), ("INBOX", "behalten", "gerettet"))
        self.assertEqual(json.loads((self.z / "Freigaben.json").read_text(encoding="utf-8")), {})

    def test_M2_3_gerettete_mail_bleibt_im_folgelauf_unberuehrt_und_gleiche_nicht_gerettete_wird_verschoben(self):
        self._mit_move_nachweis()
        roh = basis.mail("Shop <news@shop.test>", "Kopie-Test", text="Identischer Inhalt")
        u_j = self.s.neu("Junk", roh, [r"\Flagged"])
        self.assertEqual(self.lauf("retten", "--uid", u_j), 0, self.aus)
        fid = self._freigabe_id()
        self.assertEqual(self.lauf("retten", "--uid", u_j, "--ausfuehren", "--freigabe", fid), 0, self.aus)
        # Zweite, nie gerettete inhaltsgleiche Mail in INBOX (ohne \Flagged)
        u_gleich = self.s.neu("INBOX", roh)
        self.assertEqual(self.lauf("pruefen"), 0, self.aus)
        offene_e = [e for e in self._liste() if e["uid"] == u_gleich]
        self.assertEqual(len(offene_e), 1)
        self.assertEqual(self._entscheide((offene_e[0], "aussortieren", "werbung")), 0, self.aus)
        self.s.befehle.clear()
        self.assertEqual(self.lauf("verschieben", "--ausfuehren"), 0, self.aus)
        self.assertEqual(len(self.moves()), 1)
        self.assertEqual(len(self.s.boxes["INBOX"].mails), 1)
        self.assertNotIn(u_gleich, self.s.boxes["INBOX"].mails)
        self.assertEqual(len(self.s.boxes["Gefiltert"].mails), 1)

    def test_M2_4_aussortieren_markierter_mail_bleibt_gesperrt(self):
        self._mit_move_nachweis()
        u_a = self.s.neu("INBOX", basis.mail("Shop <news@shop.test>", "Rabatt"))
        self.assertEqual(self.lauf("pruefen"), 0, self.aus)
        e_a = next(x for x in self._liste() if x["uid"] == u_a)
        self.assertEqual(self._entscheide((e_a, "aussortieren", "werbung")), 0, self.aus)
        self.s.aendere("INBOX", u_a, add={r"\Flagged"})
        self.s.befehle.clear()
        self.assertEqual(self.lauf("verschieben", "--ausfuehren"), 0, self.aus)
        self.assertFalse(self.moves())
        verlauf = json.loads((self.z / "Verlauf.json").read_text(encoding="utf-8"))
        self.assertEqual(verlauf[e_a["instanz_id"]]["status"], "uebersprungen")


class _FakeConnectProxy(socketserver.ThreadingTCPServer):
    allow_reuse_address = daemon_threads = True

    def __init__(self, mode="ok", http_code=202):
        self.mode, self.http_code = mode, http_code
        self.connects, self.requests = [], []
        super().__init__(("127.0.0.1", 0), _FakeConnectHandler)
        threading.Thread(target=self.serve_forever, args=(0.01,), daemon=True).start()


class _FakeConnectHandler(socketserver.BaseRequestHandler):
    def handle(self):
        srv = self.server
        buf = bytearray()
        while b"\r\n\r\n" not in buf:
            chunk = self.request.recv(4096)
            if not chunk:
                return
            buf.extend(chunk)
        kopf, _, rest = bytes(buf).partition(b"\r\n\r\n")
        first = kopf.split(b"\r\n", 1)[0].decode("ascii", "replace")
        srv.connects.append(first)
        if srv.mode == "reject":
            self.request.sendall(b"HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\n\r\n")
            return
        self.request.sendall(b"HTTP/1.1 200 Connection Established\r\n\r\n")
        req_buf = bytearray(rest)
        while b"\r\n\r\n" not in req_buf:
            chunk = self.request.recv(4096)
            if not chunk:
                break
            req_buf.extend(chunk)
        # Body falls Content-Length vorhanden mitlesen
        rk, _, rb = bytes(req_buf).partition(b"\r\n\r\n")
        m_cl = re.search(rb"Content-Length:\s*(\d+)", rk, re.I)
        if m_cl:
            soll = int(m_cl[1])
            while len(rb) < soll:
                chunk = self.request.recv(4096)
                if not chunk:
                    break
                rb += chunk
        srv.requests.append(rk + b"\r\n\r\n" + rb)
        if srv.mode == "drop_after_post":
            return
        self.request.sendall(
            f"HTTP/1.1 {srv.http_code} Accepted\r\nContent-Length: 0\r\n\r\n".encode("ascii")
        )


class TestM4OneClickProxyUndFreigabe(_TestMixIn):
    OC = "List-Unsubscribe: <https://abmelden.shop.test/u?t=1>\r\nList-Unsubscribe-Post: List-Unsubscribe=One-Click\r\n"

    def _start_proxy(self, **kw):
        p = _FakeConnectProxy(**kw)
        self.addCleanup(p.server_close)
        self.addCleanup(p.shutdown)
        return p

    def _patch_dns_und_lokalsperre(self, ip, conn_targets=None):
        echt_gai = socket.getaddrinfo
        echt_conn = socket.create_connection
        fam = socket.AF_INET6 if ":" in ip else socket.AF_INET

        def fake_gai(host, port, *args, **kwargs):
            if host == "abmelden.shop.test":
                return [(fam, socket.SOCK_STREAM, 6, "", (ip, int(port)))]
            return echt_gai(host, port, *args, **kwargs)

        def safe_conn(addr, *args, **kwargs):
            if conn_targets is not None:
                conn_targets.append(addr)
            if addr[0] not in ("127.0.0.1", "::1"):
                raise OSError(f"Verbindung nach außen im Test gesperrt: {addr[0]}")
            return echt_conn(addr, *args, **kwargs)

        return contextlib.ExitStack(), fake_gai, safe_conn

    def test_M4_1_proxy_connect_an_gepruefte_ip_nie_hostname(self):
        for ip, erwartetes_ziel in (
            ("93.184.216.34", "93.184.216.34:443"),
            ("2606:2800:220:1:248:1893:25c8:1946", "[2606:2800:220:1:248:1893:25c8:1946]:443"),
        ):
            with self.subTest(ip=ip):
                proxy = self._start_proxy(mode="ok", http_code=202)
                sni_seen = []
                def fake_wrap(ctx_self, sock, server_hostname=None, **kw):
                    sni_seen.append(server_hostname)
                    return sock
                stack, fake_gai, safe_conn = self._patch_dns_und_lokalsperre(ip)
                with stack:
                    stack.enter_context(mock.patch.dict(os.environ, {"https_proxy": f"http://127.0.0.1:{proxy.server_address[1]}"}))
                    stack.enter_context(mock.patch.object(m.socket, "getaddrinfo", side_effect=fake_gai))
                    stack.enter_context(mock.patch.object(m.socket, "create_connection", side_effect=safe_conn))
                    stack.enter_context(mock.patch.object(m.ssl.SSLContext, "wrap_socket", autospec=True, side_effect=fake_wrap))
                    erg = m.abmelde_post("https://abmelden.shop.test/u?t=1")
                self.assertEqual(erg[:2], (202, ""))
                self.assertEqual(proxy.connects, [f"CONNECT {erwartetes_ziel} HTTP/1.1"])
                self.assertEqual(sni_seen, ["abmelden.shop.test"])
                self.assertEqual(len(proxy.requests), 1)
                self.assertIn(b"Host: abmelden.shop.test", proxy.requests[0])
                self.assertIn(b"List-Unsubscribe=One-Click", proxy.requests[0])

    def test_M4_2_proxy_lehnt_ab_kein_direktversuch_freigabe_nicht_gesendet(self):
        self._mit_move_nachweis()
        u_1 = self.s.neu("INBOX", basis.mail("Shop <news@shop.test>", "Rabatt", extra=self.OC, dkim_sign=True))
        proxy = self._start_proxy(mode="reject")
        conn_targets = []
        stack, fake_gai, safe_conn = self._patch_dns_und_lokalsperre("93.184.216.34", conn_targets)
        with stack:
            stack.enter_context(mock.patch.dict(os.environ, {"https_proxy": f"http://127.0.0.1:{proxy.server_address[1]}"}))
            stack.enter_context(mock.patch.object(m.socket, "getaddrinfo", side_effect=fake_gai))
            stack.enter_context(mock.patch.object(m.socket, "create_connection", side_effect=safe_conn))
            self.assertEqual(self.lauf("abmelden", "--ordner", "INBOX", "--uid", u_1), 0, self.aus)
            fid = self._freigabe_id()
            conn_targets.clear()
            self.assertEqual(self.lauf("abmelden", "--ordner", "INBOX", "--uid", u_1, "--ausfuehren", "--freigabe", fid), 1, self.aus)
        self.assertEqual(len(proxy.connects), 1)
        self.assertEqual(proxy.requests, [])
        self.assertEqual([a for a in conn_targets if a != ("127.0.0.1", self.s.server_address[1])],
                         [("127.0.0.1", proxy.server_address[1])])
        reg = json.loads((self.z / "Freigaben.json").read_text(encoding="utf-8"))
        self.assertEqual(reg[fid]["status"], "nicht_gesendet")
        self.assertEqual(self.lauf("move-test", "--fortsetzen"), 0, self.aus)
        with mock.patch.object(m, "abmelde_ziel_pruefen", return_value=(None, ["93.184.216.34"])):
            self.assertEqual(self.lauf("abmelden", "--ordner", "INBOX", "--uid", u_1), 0, self.aus)

    def test_M4_3_private_lokale_und_nat64_ip_kein_connect(self):
        proxy = self._start_proxy(mode="ok")
        for ip in ("127.0.0.1", "10.0.0.1", "169.254.169.254", "::1", "fe80::1",
                   "64:ff9b::127.0.0.1", "64:ff9b::93.184.216.34", "64:ff9b:1::10.0.0.1"):
            with self.subTest(ip=ip):
                stack, fake_gai, safe_conn = self._patch_dns_und_lokalsperre(ip)
                with stack:
                    stack.enter_context(mock.patch.dict(os.environ, {"https_proxy": f"http://127.0.0.1:{proxy.server_address[1]}"}))
                    stack.enter_context(mock.patch.object(m.socket, "getaddrinfo", side_effect=fake_gai))
                    stack.enter_context(mock.patch.object(m.socket, "create_connection", side_effect=safe_conn))
                    with self.assertRaises(m.Stopp):
                        m.abmelde_post("https://abmelden.shop.test/u?t=1")
        self.assertEqual(proxy.connects, [])

    def test_M4_4_abbruch_nach_senden_unklar_sperrt_und_klaerschalter_loest(self):
        self._mit_move_nachweis()
        u_1 = self.s.neu("INBOX", basis.mail("Shop <news@shop.test>", "Rabatt", extra=self.OC, dkim_sign=True))
        proxy = self._start_proxy(mode="drop_after_post")
        def fake_wrap(ctx_self, sock, server_hostname=None, **kw):
            return sock
        stack, fake_gai, safe_conn = self._patch_dns_und_lokalsperre("93.184.216.34")
        with stack:
            stack.enter_context(mock.patch.dict(os.environ, {"https_proxy": f"http://127.0.0.1:{proxy.server_address[1]}"}))
            stack.enter_context(mock.patch.object(m.socket, "getaddrinfo", side_effect=fake_gai))
            stack.enter_context(mock.patch.object(m.socket, "create_connection", side_effect=safe_conn))
            stack.enter_context(mock.patch.object(m.ssl.SSLContext, "wrap_socket", autospec=True, side_effect=fake_wrap))
            self.assertEqual(self.lauf("abmelden", "--ordner", "INBOX", "--uid", u_1), 0, self.aus)
            fid = self._freigabe_id()
            self.assertEqual(self.lauf("abmelden", "--ordner", "INBOX", "--uid", u_1, "--ausfuehren", "--freigabe", fid), 1, self.aus)
        self.assertEqual(len(proxy.requests), 1)
        reg = json.loads((self.z / "Freigaben.json").read_text(encoding="utf-8"))
        self.assertEqual(reg[fid]["status"], "unklar")
        # Sperrt neuen Probelauf und move-test
        with mock.patch.object(m, "abmelde_ziel_pruefen", return_value=(None, ["93.184.216.34"])):
            self.assertEqual(self.lauf("abmelden", "--ordner", "INBOX", "--uid", u_1), 1, self.aus)
        self.assertEqual(self.lauf("move-test", "--fortsetzen"), 1, self.aus)
        # Klärschalter als nicht_gesendet (sendet nichts!)
        with mock.patch.object(m, "abmelde_post", side_effect=AssertionError("kein POST erlaubt")):
            self.assertEqual(self.lauf("abmelden", "--klaeren", "--freigabe", fid, "--als", "nicht_gesendet"), 0, self.aus)
        reg = json.loads((self.z / "Freigaben.json").read_text(encoding="utf-8"))
        self.assertEqual(reg[fid]["status"], "nicht_gesendet")
        self.assertEqual(reg[fid]["geklaert_als"], "nicht_gesendet")
        self.assertTrue(reg[fid].get("geklaert_utc"))
        self.assertTrue(reg[fid].get("geklaert_von"))
        self.assertEqual(self.lauf("move-test", "--fortsetzen"), 0, self.aus)
        with mock.patch.object(m, "abmelde_ziel_pruefen", return_value=(None, ["93.184.216.34"])):
            self.assertEqual(self.lauf("abmelden", "--ordner", "INBOX", "--uid", u_1), 0, self.aus)
            fid2 = self._freigabe_id()
        # Zweiter Fall: unklar -> --klaeren --als angenommen
        stack2, fake_gai2, safe_conn2 = self._patch_dns_und_lokalsperre("93.184.216.34")
        with stack2:
            stack2.enter_context(mock.patch.dict(os.environ, {"https_proxy": f"http://127.0.0.1:{proxy.server_address[1]}"}))
            stack2.enter_context(mock.patch.object(m.socket, "getaddrinfo", side_effect=fake_gai2))
            stack2.enter_context(mock.patch.object(m.socket, "create_connection", side_effect=safe_conn2))
            stack2.enter_context(mock.patch.object(m.ssl.SSLContext, "wrap_socket", autospec=True, side_effect=fake_wrap))
            self.assertEqual(self.lauf("abmelden", "--ordner", "INBOX", "--uid", u_1, "--ausfuehren", "--freigabe", fid2), 1, self.aus)
        with mock.patch.object(m, "abmelde_post", side_effect=AssertionError("kein POST erlaubt")):
            self.assertEqual(self.lauf("abmelden", "--klaeren", "--freigabe", fid2, "--als", "angenommen"), 0, self.aus)
        abm = json.loads((self.z / "Abmeldungen.json").read_text(encoding="utf-8"))["eintraege"]
        self.assertEqual(abm[0]["status"], "angenommen")
        self.assertIn("angenommen", abm[0]["beleg"])
        self.assertEqual(self.lauf("move-test", "--fortsetzen"), 0, self.aus)

    def test_M12_freigabe_in_arbeit_nennt_absenderdomain(self):
        # Prüfbericht Release 6, M12: Vor dem Senden steht die geprüfte Absenderdomain in der Freigabe.
        self._mit_move_nachweis()
        u_1 = self.s.neu("INBOX", basis.mail("Shop <news@shop.test>", "Rabatt", extra=self.OC, dkim_sign=True))
        with mock.patch.object(m, "abmelde_ziel_pruefen", return_value=(None, ["93.184.216.34"])):
            self.assertEqual(self.lauf("abmelden", "--ordner", "INBOX", "--uid", u_1), 0, self.aus)
            fid = self._freigabe_id()
            with mock.patch.object(m, "abmelde_post", side_effect=RuntimeError("Absturz nach dem Senden")):
                with self.assertRaises(RuntimeError):
                    self.lauf("abmelden", "--ordner", "INBOX", "--uid", u_1, "--ausfuehren", "--freigabe", fid)
        f = json.loads((self.z / "Freigaben.json").read_text(encoding="utf-8"))[fid]
        self.assertEqual((f["status"], f["domain"]), ("in_arbeit", "shop.test"))

    def test_M4_5_ohne_oder_mit_fremder_oder_verbrauchter_freigabe_kein_post(self):
        self._mit_move_nachweis()
        u_1 = self.s.neu("INBOX", basis.mail("Shop <news@shop.test>", "Rabatt", extra=self.OC, dkim_sign=True))
        with mock.patch.object(m, "abmelde_ziel_pruefen", return_value=(None, ["93.184.216.34"])), \
             mock.patch.object(m, "abmelde_post", return_value=(202, "", "antwort")) as post:
            self.assertEqual(self.lauf("abmelden", "--ordner", "INBOX", "--uid", u_1, "--ausfuehren"), 1, self.aus)
            self.assertEqual(self.lauf("abmelden", "--ordner", "INBOX", "--uid", u_1, "--ausfuehren", "--freigabe", "fremde-id"), 1, self.aus)
            post.assert_not_called()
            self.assertEqual(self.lauf("abmelden", "--ordner", "INBOX", "--uid", u_1), 0, self.aus)
            fid = self._freigabe_id()
            self.assertEqual(self.lauf("abmelden", "--ordner", "INBOX", "--uid", u_1, "--ausfuehren", "--freigabe", fid), 0, self.aus)
            self.assertEqual(post.call_count, 1)
            self.assertEqual(self.lauf("abmelden", "--ordner", "INBOX", "--uid", u_1, "--ausfuehren", "--freigabe", fid), 1, self.aus)
            self.assertEqual(post.call_count, 1)


class TestRestpunkteR1R2R3(_TestMixIn):
    def test_R1_deleted_skip_bleibt_offen_und_wird_nachgeholt_andere_bleiben_terminal(self):
        self._mit_move_nachweis()
        u_a = self.s.neu("INBOX", basis.mail("Shop <news@shop.test>", "Rabatt A"))
        u_c = self.s.neu("INBOX", basis.mail("Shop <news@shop.test>", "Rabatt C"))
        u_del = self.s.neu("INBOX", basis.mail("Freund <a@freunde.test>", "Alt"), [r"\Deleted"])
        self.assertEqual(self.lauf("pruefen"), 0, self.aus)
        e_a = next(x for x in self._liste() if x["uid"] == u_a)
        e_c = next(x for x in self._liste() if x["uid"] == u_c)
        self.assertEqual(self._entscheide((e_a, "aussortieren", "werbung"), (e_c, "aussortieren", "werbung")), 0, self.aus)
        self.assertEqual(self.lauf("verschieben", "--ausfuehren"), 0, self.aus)
        self.assertIn("INBOX: 2", self.aus)
        verlauf = json.loads((self.z / "Verlauf.json").read_text(encoding="utf-8"))
        self.assertEqual(verlauf[e_a["instanz_id"]]["status"], "offen")
        self.assertIn("(\\Deleted)", verlauf[e_a["instanz_id"]]["status_grund"])
        self.assertTrue(verlauf[e_a["instanz_id"]].get("status_utc"))
        # \Deleted entfernen, aber Mail C selbst mit \Flagged markieren -> C bleibt terminal uebersprungen, A wird nachgeholt
        self.s.aendere("INBOX", u_del, remove={r"\Deleted"})
        self.s.aendere("INBOX", u_c, add={r"\Flagged"})
        self.s.befehle.clear()
        self.assertEqual(self.lauf("verschieben", "--ausfuehren"), 0, self.aus)
        self.assertEqual(len(self.moves()), 1)
        verlauf = json.loads((self.z / "Verlauf.json").read_text(encoding="utf-8"))
        self.assertEqual(verlauf[e_a["instanz_id"]]["status"], "verschoben")
        self.assertEqual(verlauf[e_c["instanz_id"]]["status"], "uebersprungen")
        self.s.befehle.clear()
        self.assertEqual(self.lauf("verschieben", "--ausfuehren"), 0, self.aus)
        self.assertFalse(self.moves())

    def test_R2_freigabe_abgebrochen_nach_geprueftem_nicht_verschieben(self):
        for ordner, befehl in (("Junk", "retten"), ("Gefiltert", "zurueckholen")):
            with self.subTest(ordner=ordner, befehl=befehl):
                self._mit_move_nachweis()
                u_ziel = self.s.neu(ordner, basis.mail("Amt <post@behoerde.test>", "Wichtig"))
                u_del = self.s.neu(ordner, basis.mail("Alt <a@x.test>", "Alt"), [r"\Deleted"])
                self.assertEqual(self.lauf(befehl, "--uid", u_ziel), 0, self.aus)
                fid = self._freigabe_id()
                self.s.befehle.clear()
                self.assertEqual(self.lauf(befehl, "--uid", u_ziel, "--ausfuehren", "--freigabe", fid), 1, self.aus)
                self.assertFalse(self.moves())
                reg = json.loads((self.z / "Freigaben.json").read_text(encoding="utf-8"))
                self.assertEqual(reg[fid]["status"], "abgebrochen")
                self.assertIn("(\\Deleted)", reg[fid].get("grund", ""))
                self.assertEqual(self.lauf("move-test", "--fortsetzen"), 0, self.aus)
                self.assertEqual(self.lauf(befehl, "--uid", u_ziel), 0, self.aus)

    def test_R3_quellalarm_behaelt_wahren_status_und_verbraucht_freigabe(self):
        # 1) Aussortieren
        self._mit_move_nachweis(move_loescht_deleted=True)
        u_a = self.s.neu("INBOX", basis.mail("Shop <news@shop.test>", "Rabatt"))
        u_b = self.s.neu("INBOX", basis.mail("Freund <b@freunde.test>", "Fremd"))
        self.assertEqual(self.lauf("pruefen"), 0, self.aus)
        e_a = next(x for x in self._liste() if x["uid"] == u_a)
        self.assertEqual(self._entscheide((e_a, "aussortieren", "werbung")), 0, self.aus)
        markiert = []
        def markiere(s, rest, ordner):
            if rest == "UID SEARCH DELETED" and ordner == "INBOX" and not markiert:
                s.aendere("INBOX", u_b, add={r"\Deleted"}); markiert.append(u_b)
        self.s.nach.append(markiere)
        self.assertEqual(self.lauf("verschieben", "--ausfuehren"), 1, self.aus)
        ea = json.loads((self.z / "Verlauf.json").read_text(encoding="utf-8"))[e_a["instanz_id"]]
        self.assertEqual(ea["status"], "verschoben")
        self.assertEqual(ea["ziel_ordner"], "Gefiltert")
        self.assertNotIn("transfer", ea)
        self.assertEqual(ea["quellalarm"]["fehlende_uids"], [u_b])

        # 2) Retten und Zurückholen
        for ordner, befehl, ziel_status in (("Junk", "retten", "gerettet"), ("Gefiltert", "zurueckholen", "zurueckgeholt")):
            with self.subTest(ordner=ordner, befehl=befehl):
                self._mit_move_nachweis(move_loescht_deleted=True)
                u_z = self.s.neu(ordner, basis.mail("Amt <post@behoerde.test>", "Bescheid"))
                u_f = self.s.neu(ordner, basis.mail("Freund <b@freunde.test>", "Fremd"))
                self.assertEqual(self.lauf(befehl, "--uid", u_z), 0, self.aus)
                fid = self._freigabe_id()
                flag = []
                def markiere_ordner(s, rest, cur, o=ordner, uf=u_f, fl=flag):
                    if rest == "UID SEARCH DELETED" and cur == o and not fl:
                        s.aendere(o, uf, add={r"\Deleted"}); fl.append(uf)
                self.s.nach.append(markiere_ordner)
                self.assertEqual(self.lauf(befehl, "--uid", u_z, "--ausfuehren", "--freigabe", fid), 1, self.aus)
                self.assertEqual(json.loads((self.z / "Freigaben.json").read_text(encoding="utf-8")), {})
                verlauf = json.loads((self.z / "Verlauf.json").read_text(encoding="utf-8"))
                ve = next(iter(verlauf.values()))
                self.assertEqual((ve["ordner"], ve["status"], ve["entscheidung"]), ("INBOX", ziel_status, "behalten"))
                self.assertEqual(ve["quellalarm"]["fehlende_uids"], [u_f])


def _direktkopf(von="Bank <news@email.bank.test>", dmarc_from="email.bank.test",
                dkim_d="email.bank.test", sig_d=None, mailfrom="bounces@bounces.email.bank.test",
                spf="pass", dkim="pass", extra_sig=False, fremder_hop=False):
    """Aufbau wie eine echte iCloud-Direktzustellung (synthetische Werte, Dezember 2026)."""
    sig_d = sig_d or dkim_d
    z = [
        "Return-path: <" + mailfrom + ">",
        "Original-recipient: rfc822;konto@example.invalid",
        "Received: from p00-icloudmta-smtpin-sample by p179-mailgateway-smtp-sample (mailgateway 1) with SMTP id 1 for <konto@example.invalid>; Thu, 17 Dec 2026 15:14:29 GMT",
        "X-Apple-MoveToFolder: INBOX",
        "X-Apple-Action: MOVE_TO_FOLDER/INBOX",
        "X-Apple-UUID: 1",
        "Received: from mta-1.versand.test (mta-1.versand.test [192.0.2.10]) by p00-icloudmta-smtpin-sample (Postfix) with ESMTPS id 1 for <konto@example.invalid>; Thu, 17 Dec 2026 15:14:22 +0000 (UTC)",
        "X-ICL-RepId: 1", "X-ICL-Info: AAAA", "X-ICL-Score: 2.3",
        "Authentication-Results: bimi.icloud.com; bimi=none",
        "X-ARC-Info: policy=fail; arc=none; r1=-20; r2=0",
        "Authentication-Results: arc.icloud.com; arc=none",
        "Authentication-Results: dmarc.icloud.com; dmarc=pass header.from=" + dmarc_from,
        "X-DMARC-Policy: v=DMARC1; p=reject;",
        "X-DMARC-Info: pass=pass; dmarc-policy=reject; s=r1; d=r1; pdomain=bank.test",
    ]
    if fremder_hop:
        z.append("Received: from sender.test by fremd.test")
    z += [
        f"Authentication-Results: dkim-verifier.icloud.com; dkim={dkim} header.d={dkim_d} header.i=@{dkim_d} header.b=Qk9vX1Rl",
        f"Received-SPF: {spf} (spf.icloud.com: domain of {mailfrom} designates 192.0.2.10 as permitted sender)",
        f"Authentication-Results: spf.icloud.com; spf={spf} (spf.icloud.com: local) smtp.mailfrom={mailfrom}",
        "X-MSFBL: AAAA",
    ]
    if extra_sig:
        z.append(f"DKIM-Signature: v=1; a=rsa-sha256; d={sig_d}; s=boese; h=From:To; bh=x; b=Qk9vX1RlZZZZ")
    z += [
        f"DKIM-Signature: v=1; a=rsa-sha256; c=relaxed/relaxed; d={sig_d}; s=sel2026; i=@{sig_d}; bh=AAAA;",
        "\th=Content-Type:To:Message-ID:Date:Subject:From:List-Unsubscribe; b=Qk9vX1RlVl5CMrJbWR/Fn+i+LPxm2wlo",
        "Received: from [10.0.0.1] ([10.0.0.1]) by mta3.versand.test (ecelerity) with REST id B0; Thu, 17 Dec 2026 15:14:13 +0000",
        "Content-Type: text/html; charset=\"UTF-8\"",
        "To: konto@example.invalid",
        "Message-ID: <B0@mta3.versand.test>",
        "Date: Thu, 17 Dec 2026 15:14:13 +0000",
        "MIME-Version: 1.0",
        "Subject: Tagesgeld",
        "From: " + von,
        "", "x",
    ]
    return email.message_from_bytes("\r\n".join(z).encode(), policy=email.policy.default)


class TestEchtheitDirektAusrichtung(unittest.TestCase):
    """Fehlalarm 17.12.2026: Bounce-Subdomain und Weiterleitung (SRS) bei direkter Zustellung."""

    def urteil(self, **k):
        return m.header_pruefung(_direktkopf(**k))

    def test_E1_bounce_subdomain_ok(self):
        h = self.urteil()
        self.assertEqual((h["urteil"], h["warnungen"]), ("ok", []))
        self.assertEqual((h["dmarc"], h["dkim"], h["spf"], h["originaldomain"]), ("pass", "pass", "pass", "email.bank.test"))

    def test_E2_weiterleitung_srs_ok(self):
        h = self.urteil(von="iCloud <noreply@email.apple.com>", dmarc_from="email.apple.com", dkim_d="email.apple.com",
                        mailfrom="SRS0=AbCd=XY=email.apple.com=noreply@srs2.weiterleiter.test")
        self.assertEqual((h["urteil"], h["warnungen"]), ("ok", []))

    def test_E3_spf_exakt_wie_bisher_ok(self):
        self.assertEqual(self.urteil(mailfrom="bounces@email.bank.test")["urteil"], "ok")

    def test_E4_gegenproben_sperren(self):
        faelle = {
            "DKIM nur für Versanddienst": dict(dkim_d="versand.test"),
            "DKIM nur Elterndomain bei fremdem SPF": dict(dkim_d="bank.test"),
            "DMARC header.from fremd": dict(dmarc_from="andere.test"),
            "From fremde Domain": dict(von="Bank <news@boese.test>"),
            "From Nachbardomain": dict(von="Bank <news@mail.bank.test>"),
            "SPF fail": dict(spf="fail"),
            "DKIM fail": dict(dkim="fail"),
            "fremder Hop im Block": dict(fremder_hop=True),
            "zweite Signatur gleiches b-Präfix": dict(extra_sig=True),
            "Signatur einer anderen Domain": dict(sig_d="versand.test"),
            "SPF ohne Domain": dict(mailfrom="bounces"),
        }
        for name, k in faelle.items():
            with self.subTest(name):
                self.assertEqual(self.urteil(**k)["urteil"], "auffaellig")

    def test_E5_bestehende_fixtures_unveraendert(self):
        faelle = json.loads((Path(m.__file__).parent / "header_fixtures.json").read_text(encoding="utf-8"))
        for name, zeilen in faelle.items():
            with self.subTest(name):
                mail = email.message_from_bytes("\r\n".join(zeilen).encode("ascii"), policy=email.policy.default)
                soll = "ok" if name in ("relay-a", "relay-b", "direkt") else "auffaellig"
                self.assertEqual(m.header_pruefung(mail)["urteil"], soll)


class TestBestandMitEinstellungen(unittest.TestCase):
    def test_bestand_nutzt_dropbox_ausschluss(self):
        with tempfile.TemporaryDirectory() as t:
            z = Path(t) / "zustand"; z.mkdir(mode=0o700)
            (z / "einstellungen.json").write_text(json.dumps({"dropbox_ausschluss": [["archiv", "sicherungen"]]}), encoding="utf-8")
            gesehen = []
            alt = m._DROPBOX
            try:
                with mock.patch.object(m.inventar, "run", lambda a, spec, d, zz: gesehen.append(spec.exclude) or 0):
                    m.main(["--zustand", str(z), "bestand", "--seiten", str(Path(t) / "s"), "--ausgabe", str(Path(t) / "l.json")])
            finally:
                m.einstellungen_anwenden({"dropbox_ausschluss": [list(x) for x in alt.exclude]})
            self.assertEqual(gesehen, [(("archiv", "sicherungen"),)])


_EINSTELLUNGS_GLOBALS = ("KONTO", "NUTZER", "IMMER_BEHALTEN", "_DROPBOX", "ZIEL", "UEBERWACHT",
                         "SORTIEREN", "AUSSORTIEREN", "TESTORDNER", "FRUEHERE_ZIEL")


class _EinrichtungMixIn(_TestMixIn):
    def setUp(self):
        p = mock.patch.multiple(m, **{k: getattr(m, k) for k in _EINSTELLUNGS_GLOBALS})
        p.start(); self.addCleanup(p.stop)

    def speichern(self, **antworten):
        (self.z / "antwort.json").write_text(json.dumps(antworten, ensure_ascii=False), encoding="utf-8")
        return self.lauf("einrichten", "--speichern", self.z / "antwort.json")

    def _drei_werbemails(self):
        uids = [self.s.neu("INBOX", basis.mail("Shop <news@shop.test>", f"Rabatt {i}")) for i in "ABC"]
        self.assertEqual(self.lauf("pruefen"), 0, self.aus)
        return [next(x for x in self._liste() if x["uid"] == u) for u in uids]


class TestEinrichtungEinstellungen(unittest.TestCase):
    def setUp(self):
        p = mock.patch.multiple(m, **{k: getattr(m, k) for k in _EINSTELLUNGS_GLOBALS})
        p.start(); self.addCleanup(p.stop)

    def test_E1_ohne_neue_schluessel_bisheriges_verhalten(self):
        m.einstellungen_anwenden(basis.TEST_EINSTELLUNGEN)
        self.assertEqual((m.ZIEL, m.SORTIEREN, m.AUSSORTIEREN), ("Gefiltert", "automatisch", m.AUSSORTIERBAR))
        self.assertEqual(m.AUSSORTIERBAR, frozenset(m.ARTEN - m.BEHALTEN_ARTEN))

    def test_E2_zielname(self):
        for gut in ("Gefiltert", "Aussortiert", "Werbung 2026", "Müll_und-Co", "Ä", "A.B", "A&B"):
            with self.subTest(gut):
                self.assertEqual(m.zielname_pruefen(gut), gut)
        for schlecht in ("", " Gefiltert", "Gefiltert ", "A/B", ".AB", "INBOX", "junk", "Deleted Messages",
                         "Papierkorb", "Archive", "x" * 65, "A\nB", 5, None, "Werbung*"):
            with self.subTest(schlecht):
                with self.assertRaises(m.Stopp):
                    m.zielname_pruefen(schlecht)

    def test_E3_utf7_hin_und_zurueck(self):
        for name in ("Gefiltert", "Aussortiert Ü", "Müll", "äöüß", "A&B", "日本"):
            with self.subTest(name):
                roh = m.utf7_schreiben(name)
                self.assertTrue(roh.isascii())
                self.assertEqual(m.utf7_lesen(roh), name)
        self.assertEqual(m.utf7_schreiben("Müll"), b"M&APw-ll")

    def test_E4_ungueltige_werte_sperren(self):
        for daten in ({"sortieren": "immer"}, {"sortieren": True}, {"aussortieren": ["rechnung"]},
                      {"aussortieren": "werbung"}, {"aussortieren": ["werbung", "vertrag"]},
                      {"zielordner": "INBOX"}, {"zielordner": ["Gefiltert"]}):
            with self.subTest(daten):
                with self.assertRaises(m.Stopp):
                    m.einstellungen_anwenden(daten)

    def test_E5_ueberwachte_ordner_folgen_dem_ziel(self):
        m.einstellungen_anwenden({"zielordner": "Aussortiert"})
        self.assertIn("Aussortiert", m.UEBERWACHT)
        self.assertNotIn("Gefiltert", m.UEBERWACHT)


class TestEinrichtungDialog(_EinrichtungMixIn):
    def test_D1_fragen_vollstaendig_und_ohne_anmeldung(self):
        self.starten()
        self.assertEqual(self.lauf("einrichten", "--fragen"), 0, self.aus)
        daten = json.loads(self.aus)
        self.assertEqual([f["schluessel"] for f in daten["fragen"]], list(m._EINRICHTUNG_SCHLUESSEL))
        self.assertFalse(self.s.befehle)
        frage = {f["schluessel"]: f for f in daten["fragen"]}
        self.assertEqual(frage["sortieren"]["standard"], "vorschlagen")
        self.assertTrue(set(frage["aussortieren"]["optionen"]).isdisjoint(m.BEHALTEN_ARTEN))
        self.assertTrue(frage["zielordner"]["aenderbar"])

    def test_D2_speichern_rechte_und_zusammenfuehren(self):
        self.starten()
        self.assertEqual(self.speichern(konto="neu@example.invalid", sortieren="aus"), 0, self.aus)
        self.assertEqual(self.speichern(name="Alex"), 0, self.aus)
        pfad = self.z / "einstellungen.json"
        self.assertEqual(pfad.stat().st_mode & 0o777, 0o600)
        daten = json.loads(pfad.read_text(encoding="utf-8"))
        self.assertEqual(daten, {"konto": "neu@example.invalid", "sortieren": "aus", "name": "Alex"})

    def test_D3_fehler_speichert_nichts(self):
        self.starten()
        self.assertEqual(self.speichern(sortieren="vorschlagen"), 0, self.aus)
        vorher = (self.z / "einstellungen.json").read_bytes()
        for falsch in ({"zielordner": "Junk"}, {"aussortieren": ["rechnung"]}, {"unbekannt": 1},
                       {"konto": "keine-adresse"}, {"sortieren": "vorschlagen", "zielordner": "A/B"}):
            with self.subTest(falsch):
                self.assertEqual(self.speichern(**falsch), 1, self.aus)
                self.assertEqual((self.z / "einstellungen.json").read_bytes(), vorher)

    def test_D4_zielordner_nach_move_test_aenderbar_nachweis_bleibt(self):
        self._mit_move_nachweis()
        self.assertEqual(self.speichern(zielordner="Aussortiert"), 0, self.aus)
        self.assertIn("Testmail liegt noch in „Gefiltert“", self.aus)
        daten = json.loads((self.z / "einstellungen.json").read_text(encoding="utf-8"))
        self.assertEqual((daten["zielordner"], daten["testordner"], daten["fruehere_zielordner"]),
                         ("Aussortiert", "Gefiltert", ["Gefiltert"]))
        self.assertEqual(self.lauf("einrichten", "--fragen"), 0, self.aus)
        frage = {f["schluessel"]: f for f in json.loads(self.aus)["fragen"]}
        self.assertTrue(frage["zielordner"]["aenderbar"])
        # Nachweis gilt weiter, keine zweite Testmail
        self.s.befehle.clear()
        self.assertEqual(self.lauf("move-test", "--ausfuehren"), 0, self.aus)
        self.assertIn("bereits bestätigt", self.aus)
        self.assertFalse(self.moves())
        # Zurück auf den alten Namen: frühere Liste ohne den aktuellen Ordner
        self.assertEqual(self.speichern(zielordner="Gefiltert"), 0, self.aus)
        daten = json.loads((self.z / "einstellungen.json").read_text(encoding="utf-8"))
        self.assertEqual((daten["testordner"], daten["fruehere_zielordner"]), ("Gefiltert", ["Aussortiert"]))
        self.assertEqual(self.lauf("move-test", "--fortsetzen"), 0, self.aus)
        self.assertIn("bereits bestätigt", self.aus)

    def test_D4b_ohne_nachweis_kein_testordner(self):
        self.starten()
        self.assertEqual(self.speichern(zielordner="Aussortiert"), 0, self.aus)
        self.assertEqual(self.speichern(zielordner="Ablage"), 0, self.aus)
        daten = json.loads((self.z / "einstellungen.json").read_text(encoding="utf-8"))
        self.assertNotIn("testordner", daten)
        # Frühere Zielordner werden auch ohne lokalen MOVE-Nachweis gemerkt (Prüfbericht Nr. 8).
        self.assertEqual(daten["fruehere_zielordner"], ["Gefiltert", "Aussortiert"])

    def test_D4c_interne_schluessel_nicht_ueber_dialog(self):
        self.starten()
        for falsch in ({"testordner": "X"}, {"fruehere_zielordner": ["X"]}):
            with self.subTest(falsch):
                self.assertEqual(self.speichern(**falsch), 1, self.aus)
                self.assertIn("Unbekannte Einstellung", self.aus)

    def test_D5_kaputte_datei_ueber_dialog_reparierbar(self):
        self.starten()
        (self.z / "einstellungen.json").write_text(json.dumps({"konto": "a@example.invalid", "sortieren": "x"}), encoding="utf-8")
        self.assertEqual(self.lauf("verbindung"), 1, self.aus)
        self.assertEqual(self.speichern(sortieren="aus"), 0, self.aus)
        self.assertEqual(json.loads((self.z / "einstellungen.json").read_text(encoding="utf-8"))["sortieren"], "aus")


class TestZielordner(_EinrichtungMixIn):
    def test_Z1_vorhandener_ordner_wird_uebernommen(self):
        self.starten()
        self.assertEqual(self.lauf("zielordner", "--anlegen"), 0, self.aus)
        self.assertIn("vorhanden und wird übernommen", self.aus)
        self.assertFalse([b for _, b in self.s.befehle if b.startswith("CREATE")])

    def test_Z2_neuer_ordner_mit_umlaut_erst_nach_anlegen(self):
        self.starten()
        self.assertEqual(self.speichern(zielordner="Aussortiert Ü"), 0, self.aus)
        self.assertEqual(self.lauf("zielordner"), 0, self.aus)
        self.assertIn("fehlt", self.aus)
        self.assertFalse([b for _, b in self.s.befehle if b.startswith("CREATE")])
        self.assertEqual(self.lauf("zielordner", "--anlegen"), 0, self.aus)
        self.assertIn("angelegt", self.aus)
        self.assertEqual([b for _, b in self.s.befehle if b.startswith("CREATE")], ['CREATE "Aussortiert &ANw-"'])
        self.assertIn("Aussortiert &ANw-", self.s.boxes)
        self.assertFalse(self.moves())
        self.s.befehle.clear()
        self.assertEqual(self.lauf("zielordner", "--anlegen"), 0, self.aus)
        self.assertIn("übernommen", self.aus)
        self.assertFalse([b for _, b in self.s.befehle if b.startswith("CREATE")])

    def test_Z3_systemordner_und_andere_schreibweise_sperren(self):
        self.starten()
        self.s.boxes["Ablage"] = Box(150, ["\\Archive"])
        self.s.boxes["werbung"] = Box(151)
        for name in ("Ablage", "Werbung"):
            with self.subTest(name):
                self.assertEqual(self.speichern(zielordner=name), 0, self.aus)
                self.s.befehle.clear()
                self.assertEqual(self.lauf("zielordner", "--anlegen"), 1, self.aus)
                self.assertFalse([b for _, b in self.s.befehle if b.startswith("CREATE")])

    def test_Z4_verschieben_in_eigenen_zielordner(self):
        self.starten()
        self.assertEqual(self.speichern(zielordner="Aussortiert"), 0, self.aus)
        self.s.boxes["Aussortiert"] = self.s.boxes["Gefiltert"]
        self.altstand()
        del self.s.boxes["Gefiltert"]
        self.assertEqual(self.lauf("move-test", "--fortsetzen", "--ausfuehren"), 0, self.aus)
        self.s.boxes["Aussortiert"].mails.clear()
        e = self._drei_werbemails()
        self.assertEqual(self._entscheide((e[0], "aussortieren", "newsletter")), 0, self.aus)
        self.s.befehle.clear()
        self.assertEqual(self.lauf("verschieben", "--ausfuehren"), 0, self.aus)
        self.assertEqual(len(self.moves()), 1)
        self.assertEqual(len(self.s.boxes["Aussortiert"].mails), 1)


class TestSortierModus(_EinrichtungMixIn):
    def test_inbox_waehrend_rettung_ersetzt(self):
        self.starten(caps_move=True)
        uid = self.s.neu("Junk", b"From: a@example.invalid\r\n\r\nx")
        self.assertEqual(self.lauf("retten", "--uid", uid), 0)
        fid = self._freigabe_id()

        def wechsel(server, cmd, name):
            if name == "Junk" and cmd == "UID SEARCH ALL":
                server.boxes["INBOX"] = Box(777)
        self.s.nach.append(wechsel)
        self.assertEqual(self.lauf("retten", "--uid", uid, "--ausfuehren", "--freigabe", fid), 1)
        self.assertFalse(self.moves())

    def test_alte_vormerkung_ohne_konto_erst_nach_korrektur(self):
        self._mit_move_nachweis()
        a, _, _ = self._drei_werbemails()
        self.assertEqual(self._entscheide((a, "aussortieren", "werbung")), 0)
        p = self.z / "Verlauf.json"
        d = m.lade(p, {})
        d[a["instanz_id"]].pop("konto_hash", None)
        m.schreibe(p, d)
        self.assertEqual(self.lauf("verschieben", "--ausfuehren"), 1)
        self.assertFalse(self.moves())
        self.assertEqual(self.lauf("korrigieren", "--ordner", "INBOX", "--uid", a["uid"], "--sha256", a["sha256"],
                                   "--entscheidung", "aussortieren", "--art", "werbung", "--grund", "Test"), 0)
        self.assertEqual(self.lauf("verschieben", "--ausfuehren"), 0)
        self.assertEqual(len(self.moves()), 1)

    def test_kontowechsel_nach_pruefen_stoppt_entscheidung(self):
        self.starten(caps_move=True)
        a, _, _ = self._drei_werbemails()
        with mock.patch.dict(os.environ, ICLOUD_KONTO="zweites@example.invalid"):
            self.assertEqual(self._entscheide((a, "aussortieren", "werbung")), 1)
        self.assertFalse(m.lade(self.z / "Verlauf.json", {}))

    def test_offene_freigabe_in_arbeit_sperrt_sammel_move(self):
        self._mit_move_nachweis()
        a, _, _ = self._drei_werbemails()
        self.assertEqual(self._entscheide((a, "aussortieren", "werbung")), 0)
        m.schreibe(self.z / "Freigaben.json", {"alt": {"aktion": "retten", "status": "in_arbeit"}})
        self.assertEqual(self.lauf("verschieben", "--ausfuehren"), 1)
        self.assertFalse(self.moves())

    def test_korrigieren_beachtet_sortierregeln(self):
        self._mit_move_nachweis()
        a, _, _ = self._drei_werbemails()
        for regel in ({"sortieren": "aus"}, {"sortieren": "automatisch", "aussortieren": []}):
            with self.subTest(regel=regel):
                self.assertEqual(self.speichern(**regel), 0)
                self.assertEqual(self.lauf("korrigieren", "--ordner", "INBOX", "--uid", a["uid"], "--sha256", a["sha256"],
                                           "--entscheidung", "aussortieren", "--art", "werbung",
                                           "--grund", "Test"), 1)
                self.assertFalse(m.lade(self.z / "Verlauf.json", {}))

    def test_unbekannte_art_nie_automatisch_verschieben(self):
        self._mit_move_nachweis()
        a, _, _ = self._drei_werbemails()
        self.assertEqual(self._entscheide((a, "aussortieren", "werbung")), 0)
        p = self.z / "Verlauf.json"
        d = m.lade(p, {})
        d[a["instanz_id"]]["art"] = "unbekannt"
        m.schreibe(p, d)
        self.lauf("verschieben", "--ausfuehren")
        self.assertFalse(self.moves())

    def test_sammellauf_widerspruechliche_instanz_sperrt(self):
        self._mit_move_nachweis()
        a, _, _ = self._drei_werbemails()
        self.assertEqual(self._entscheide((a, "aussortieren", "werbung")), 0)
        p = self.z / "Verlauf.json"
        d = m.lade(p, {})
        mail = self.s.boxes["INBOX"].mails[a["uid"]]
        d[a["instanz_id"]]["uid"] = self.s.neu("INBOX", mail["roh"])
        m.schreibe(p, d)
        self.assertEqual(self.lauf("verschieben", "--ausfuehren"), 1)
        self.assertFalse(self.moves())

    def test_anderes_konto_nutzt_keine_vormerkung(self):
        self.starten(caps_move=True)
        a, _, _ = self._drei_werbemails()
        self.assertEqual(self._entscheide((a, "aussortieren", "werbung")), 0)
        with mock.patch.dict(os.environ, ICLOUD_KONTO="zweites@example.invalid"):
            self.assertEqual(self.lauf("verschieben", "--ausfuehren"), 1)
        self.assertFalse(self.moves())

    def test_keine_rettung_bei_offenem_transfer(self):
        self._mit_move_nachweis()
        uid = self.s.neu("Junk", b"From: a@example.invalid\r\n\r\nx")
        self.assertEqual(self.lauf("retten", "--uid", uid), 0)
        fid = self._freigabe_id()
        m.schreibe(self.z / "Verlauf.json", {"alt": {"status": "in_arbeit", "transfer": {"phase": "vor_move"}}})
        self.assertEqual(self.lauf("retten", "--uid", uid, "--ausfuehren", "--freigabe", fid), 1)
        self.assertFalse(self.moves())

    def test_retten_sperrt_testmail_in_junk(self):
        self.starten()
        self.altstand()
        self.assertEqual(self.lauf("move-test", "--fortsetzen", "--ausfuehren"), 0)
        alt = self.s.boxes["Gefiltert"].mails
        uid = self.s.neu("Junk", alt.pop(next(iter(alt)))["roh"])
        self.assertEqual(self.lauf("retten", "--uid", uid), 1)
        self.assertFalse(m.lade(self.z / "Freigaben.json", {}))

    def test_ruecklegen_nicht_in_ersetzte_quelle(self):
        self._mit_move_nachweis()
        a, _, _ = self._drei_werbemails()
        self.assertEqual(self._entscheide((a, "aussortieren", "werbung")), 0)

        def client(server, cmd, name):
            if name == "INBOX" and cmd == "UID SEARCH ALL":
                server.aendere("INBOX", a["uid"], add=[r"\Flagged"])
            if cmd.startswith("UID MOVE"):
                server.nach.remove(client)
                server.boxes["INBOX"] = Box(777)
        self.s.nach.append(client)
        self.assertEqual(self.lauf("verschieben", "--ausfuehren"), 1)
        self.assertEqual(len(self.moves()), 1)
        self.assertFalse(self.s.boxes["INBOX"].mails)

    def test_S1_vorschlagen_nur_einzeln(self):
        self._mit_move_nachweis()
        self.assertEqual(self.speichern(sortieren="vorschlagen"), 0, self.aus)
        a, b, _ = self._drei_werbemails()
        self.assertEqual(self._entscheide((a, "aussortieren", "werbung"), (b, "aussortieren", "werbung")), 0, self.aus)
        self.assertIn("2 Entscheidungen übernommen", self.aus)
        self.s.befehle.clear()
        self.assertEqual(self.lauf("verschieben", "--ausfuehren"), 1, self.aus)
        self.assertIn("sortieren: vorschlagen", self.aus)
        self.assertFalse(self.moves())
        self.assertEqual(self.lauf("verschieben"), 0, self.aus)
        self.assertIn("2 Mails würden", self.aus)
        self.assertEqual(self.lauf("verschieben", "--nur-instanz", a["instanz_id"], "--ausfuehren"), 0, self.aus)
        self.assertEqual(len(self.moves()), 1)

    def test_S2_aus_merkt_nichts_vor(self):
        self._mit_move_nachweis()
        self.assertEqual(self.speichern(sortieren="aus"), 0, self.aus)
        a, b, _ = self._drei_werbemails()
        self.assertEqual(self._entscheide((a, "aussortieren", "werbung"), (b, "behalten", "werbung")), 1, self.aus)
        self.assertIn("1 Entscheidungen übernommen: 1 behalten, 0 aussortieren", self.aus)
        self.assertIn("abgeschaltet", self.aus)
        self.s.befehle.clear()
        self.assertEqual(self.lauf("verschieben", "--nur-instanz", a["instanz_id"], "--ausfuehren"), 1, self.aus)
        self.assertFalse(self.moves())

    def test_S3_nur_freigegebene_arten(self):
        self._mit_move_nachweis()
        self.assertEqual(self.speichern(aussortieren=["newsletter"]), 0, self.aus)
        a, b, _ = self._drei_werbemails()
        self.assertEqual(self._entscheide((a, "aussortieren", "werbung"), (b, "aussortieren", "newsletter")), 1, self.aus)
        self.assertIn("nicht zum Aussortieren freigegeben", self.aus)
        self.assertIn("1 aussortieren", self.aus)

    def test_S4_spaeter_eingeschraenkt_bleibt_liegen(self):
        self._mit_move_nachweis()
        a, b, _ = self._drei_werbemails()
        self.assertEqual(self._entscheide((a, "aussortieren", "werbung"), (b, "aussortieren", "newsletter")), 0, self.aus)
        self.assertEqual(self.speichern(aussortieren=["newsletter"]), 0, self.aus)
        self.s.befehle.clear()
        self.assertEqual(self.lauf("verschieben", "--ausfuehren"), 0, self.aus)
        self.assertIn("1 vorgemerkte Mail(s) übersprungen", self.aus)
        self.assertEqual(len(self.moves()), 1)
        verlauf = json.loads((self.z / "Verlauf.json").read_text(encoding="utf-8"))
        self.assertEqual(verlauf[a["instanz_id"]]["status"], "offen")
        self.assertIn(a["uid"], self.s.boxes["INBOX"].mails)

    def test_S5_automatisch_wie_bisher(self):
        self._mit_move_nachweis()
        self.assertEqual(self.speichern(sortieren="automatisch"), 0, self.aus)
        a, b, _ = self._drei_werbemails()
        self.assertEqual(self._entscheide((a, "aussortieren", "werbung"), (b, "aussortieren", "spam")), 0, self.aus)
        self.s.befehle.clear()
        self.assertEqual(self.lauf("verschieben", "--ausfuehren"), 0, self.aus)
        self.assertEqual(len(self.moves()), 2)


class TestZielordnerWechsel(_EinrichtungMixIn):
    def _wechsel_nach_sortieren(self):
        """Eine Mail liegt schon in Gefiltert, danach Wechsel auf Aussortiert."""
        self._mit_move_nachweis()
        a, b, c = self._drei_werbemails()
        self.assertEqual(self._entscheide((a, "aussortieren", "werbung")), 0, self.aus)
        self.assertEqual(self.lauf("verschieben", "--ausfuehren"), 0, self.aus)
        self.assertEqual(len(self.s.boxes["Gefiltert"].mails), 1)
        self.assertEqual(self.speichern(zielordner="Aussortiert"), 0, self.aus)
        return a, b, c

    def test_W1_neue_mails_in_neuen_ordner_alte_bleiben(self):
        _, b, _ = self._wechsel_nach_sortieren()
        self.assertEqual(self.lauf("zielordner", "--anlegen"), 0, self.aus)
        self.assertEqual(self._entscheide((b, "aussortieren", "newsletter")), 0, self.aus)
        self.s.befehle.clear()
        self.assertEqual(self.lauf("verschieben", "--ausfuehren"), 0, self.aus)
        self.assertEqual(len(self.moves()), 1)
        self.assertEqual(len(self.s.boxes["Aussortiert"].mails), 1)
        self.assertEqual(len(self.s.boxes["Gefiltert"].mails), 1)
        self.assertFalse([x for _, x in self.s.befehle if x.startswith("APPEND")])

    def test_W2_wechsel_mit_offener_vormerkung_gesperrt(self):
        self._mit_move_nachweis()
        a, _, _ = self._drei_werbemails()
        self.assertEqual(self._entscheide((a, "aussortieren", "werbung")), 0, self.aus)
        self.assertEqual(self.speichern(zielordner="Aussortiert"), 1, self.aus)
        self.assertIn("Offene Vormerkungen", self.aus)
        self.assertFalse((self.z / "einstellungen.json").exists())
        self.assertEqual(self.lauf("einrichten", "--zeigen"), 0, self.aus)
        self.assertFalse(json.loads(self.aus)["zielordner_aenderbar"])
        self.assertEqual(self.lauf("verschieben", "--ausfuehren"), 0, self.aus)
        self.assertEqual(self.speichern(zielordner="Aussortiert"), 0, self.aus)

    def test_W3_zurueckholen_aus_frueherem_ordner(self):
        a, _, _ = self._wechsel_nach_sortieren()
        uid = next(iter(self.s.boxes["Gefiltert"].mails))
        self.assertEqual(self.lauf("zurueckholen", "--ordner", "Gefiltert", "--uid", uid), 0, self.aus)
        fid = self._freigabe_id()
        self.s.befehle.clear()
        self.assertEqual(self.lauf("zurueckholen", "--ordner", "Gefiltert", "--uid", uid,
                                   "--ausfuehren", "--freigabe", fid), 0, self.aus)
        self.assertEqual(len(self.moves()), 1)
        self.assertFalse(self.s.boxes["Gefiltert"].mails)
        for falsch in ("INBOX", "Junk", "Deleted Messages", "Irgendwas"):
            with self.subTest(falsch):
                self.assertEqual(self.lauf("zurueckholen", "--ordner", falsch, "--uid", 1), 1, self.aus)
                self.assertIn("nur aus dem Zielordner", self.aus)

    def test_W4_freigabe_gilt_nur_fuer_ihren_ordner(self):
        self._wechsel_nach_sortieren()
        self.assertEqual(self.lauf("zielordner", "--anlegen"), 0, self.aus)
        uid = next(iter(self.s.boxes["Gefiltert"].mails))
        self.assertEqual(self.lauf("zurueckholen", "--ordner", "Gefiltert", "--uid", uid), 0, self.aus)
        fid = self._freigabe_id()
        self.s.befehle.clear()
        self.assertEqual(self.lauf("zurueckholen", "--uid", uid, "--ausfuehren", "--freigabe", fid), 1, self.aus)
        self.assertFalse(self.moves())

    def test_W5_testordner_geloescht_sperrt(self):
        _, b, _ = self._wechsel_nach_sortieren()
        self.assertEqual(self.lauf("zielordner", "--anlegen"), 0, self.aus)
        self.assertEqual(self._entscheide((b, "aussortieren", "werbung")), 0, self.aus)
        del self.s.boxes["Gefiltert"]
        self.s.befehle.clear()
        self.assertEqual(self.lauf("verschieben", "--ausfuehren"), 1, self.aus)
        self.assertFalse(self.moves())

    def test_W6_ueberwachung_und_quellen(self):
        self._wechsel_nach_sortieren()
        self.assertEqual(m.UEBERWACHT, ("INBOX", "Junk", "Aussortiert", "Deleted Messages", "Gefiltert"))
        with self.assertRaises(m.Stopp):
            m.einstellungen_anwenden({"fruehere_zielordner": ["Junk"]})
        with self.assertRaises(m.Stopp):
            m.einstellungen_anwenden({"fruehere_zielordner": [f"Ordner {i}" for i in range(21)]})


class TestTestmailUmzug(_EinrichtungMixIn):
    def _mit_testmail(self):
        """Bestätigter Nachweis, Testmail liegt (wie bei echten Installationen) weiter in Gefiltert."""
        self.starten()
        self.altstand()
        self.assertEqual(self.lauf("move-test", "--fortsetzen", "--ausfuehren"), 0, self.aus)
        self.assertEqual(self.phase(), "bestaetigt")
        self.assertEqual(len(self.s.boxes["Gefiltert"].mails), 1)
        self.s.befehle.clear()

    def _wechseln(self):
        self._mit_testmail()
        self.assertEqual(self.speichern(zielordner="Aussortiert"), 0, self.aus)
        self.s.befehle.clear()

    def _nur_moves(self):
        return [b for _, b in self.s.befehle if b.startswith(("UID MOVE", "APPEND", "CREATE"))]

    def test_U1_umzug_alter_ordner_danach_entbehrlich(self):
        self._wechseln()
        self.assertEqual(self.lauf("zielordner", "--anlegen", "--umziehen"), 0, self.aus)
        self.assertIn("umgezogen", self.aus)
        self.assertEqual(len(self._nur_moves()), 2)
        self.assertEqual(self._nur_moves()[0], 'CREATE "Aussortiert"')
        self.assertRegex(self._nur_moves()[1], r'^UID MOVE \d+ "Aussortiert"$')
        self.assertFalse(self.s.boxes["Gefiltert"].mails)
        self.assertEqual(len(self.s.boxes["Aussortiert"].mails), 1)
        daten = json.loads((self.z / "einstellungen.json").read_text(encoding="utf-8"))
        self.assertNotIn("testordner", daten)
        d = m.lade(self.protokoll, {})
        self.assertNotIn("umzug", d)
        self.assertEqual(d["standort"]["ordner_val"], self.s.boxes["Aussortiert"].val)
        # Der alte Ordner darf jetzt weg. Nachweis gilt, keine zweite Testmail, Sortieren läuft.
        del self.s.boxes["Gefiltert"]
        self.s.befehle.clear()
        self.assertEqual(self.lauf("move-test", "--ausfuehren"), 0, self.aus)
        self.assertIn("bereits bestätigt", self.aus)
        a, _, _ = self._drei_werbemails()
        self.assertEqual(self._entscheide((a, "aussortieren", "werbung")), 0, self.aus)
        self.assertEqual(self.lauf("verschieben", "--ausfuehren"), 0, self.aus)
        self.assertEqual(len(self.s.boxes["Aussortiert"].mails), 2)
        self.assertFalse([x for x in self._nur_moves() if x.startswith(("APPEND", "CREATE"))])
        self.assertEqual(self.lauf("zielordner", "--umziehen"), 0, self.aus)
        self.assertIn("bereits im Zielordner", self.aus)

    def test_U2_abbruch_nach_move_wird_abgeschlossen(self):
        self._wechseln()
        self.assertEqual(self.lauf("zielordner", "--anlegen"), 0, self.aus)
        with mock.patch.object(m, "_umzug_abschliessen", side_effect=m.Stopp("Abbruch simuliert")):
            self.assertEqual(self.lauf("zielordner", "--umziehen"), 1, self.aus)
        self.assertEqual(m.lade(self.protokoll, {})["umzug"]["phase"], "vor_move")
        self.assertEqual(len(self.s.boxes["Aussortiert"].mails), 1)
        # Bis zum Abschluss: kein Sortieren, keine Einstellungsänderung
        a, _, _ = self._drei_werbemails()
        self.assertEqual(self._entscheide((a, "aussortieren", "werbung")), 0, self.aus)
        self.assertEqual(self.lauf("verschieben", "--ausfuehren"), 1, self.aus)
        self.assertIn("Umzug der Testmail nicht abgeschlossen", self.aus)
        self.assertEqual(self.speichern(zielordner="Ablage"), 1, self.aus)
        self.assertIn("Umzug der Testmail nicht abgeschlossen", self.aus)
        self.s.befehle.clear()
        self.assertEqual(self.lauf("zielordner", "--umziehen"), 0, self.aus)
        self.assertIn("umgezogen", self.aus)
        self.assertFalse(self._nur_moves())
        self.assertNotIn("umzug", m.lade(self.protokoll, {}))
        self.assertEqual(self.lauf("move-test", "--ausfuehren"), 0, self.aus)
        self.assertIn("bereits bestätigt", self.aus)
        self.assertEqual(self.lauf("verschieben", "--ausfuehren"), 0, self.aus)
        self.assertEqual(len(self.s.boxes["Aussortiert"].mails), 2)

    def test_U3_abbruch_vor_move_nichts_passiert(self):
        self._wechseln()
        self.assertEqual(self.lauf("zielordner", "--anlegen"), 0, self.aus)
        echt = m._test_schritt

        def abbruch(*args, vor_move=None, **kw):
            vor_move()
            raise m.Stopp("Verbindung weg")
        with mock.patch.object(m, "_test_schritt", side_effect=abbruch):
            self.assertEqual(self.lauf("zielordner", "--umziehen"), 1, self.aus)
        self.assertEqual(m.lade(self.protokoll, {})["umzug"]["phase"], "vor_move")
        self.s.befehle.clear()
        self.assertEqual(self.lauf("zielordner", "--umziehen"), 0, self.aus)
        self.assertIn("nicht stattgefunden", self.aus)
        self.assertFalse(self._nur_moves())
        self.assertNotIn("umzug", m.lade(self.protokoll, {}))
        self.assertIs(m._test_schritt, echt)
        self.assertEqual(self.lauf("zielordner", "--umziehen"), 0, self.aus)
        self.assertIn("umgezogen", self.aus)
        self.assertEqual(len(self.s.boxes["Aussortiert"].mails), 1)

    def test_U4_unklarer_stand_stoppt(self):
        self._wechseln()
        self.assertEqual(self.lauf("zielordner", "--anlegen"), 0, self.aus)

        def abbruch(*args, vor_move=None, **kw):
            vor_move()
            raise m.Stopp("Verbindung weg")
        with mock.patch.object(m, "_test_schritt", side_effect=abbruch):
            self.lauf("zielordner", "--umziehen")
        kopie = next(iter(self.s.boxes["Gefiltert"].mails.values()))
        self.s.neu("Aussortiert", kopie["roh"], [r"\Seen"], recent=False)
        self.s.befehle.clear()
        self.assertEqual(self.lauf("zielordner", "--umziehen"), 1, self.aus)
        self.assertIn("nicht eindeutig", self.aus)
        self.assertFalse(self._nur_moves())

    def test_M9_kopie_im_ziel_trotz_hinkendem_suchindex(self):
        # Prüfbericht Release 6, M9: Die Kopie im neuen Ordner fehlt noch in der FROM-Suche.
        self._wechseln()
        self.assertEqual(self.lauf("zielordner", "--anlegen"), 0, self.aus)
        kopie = next(iter(self.s.boxes["Gefiltert"].mails.values()))
        self.s.neu("Aussortiert", kopie["roh"], [r"\Seen"], recent=False)
        self.s.index_hinkt = {"Aussortiert"}
        vorher = self.protokoll.read_bytes()
        self.s.befehle.clear()
        self.assertEqual(self.lauf("zielordner", "--umziehen"), 1, self.aus)
        self.assertIn("nicht eindeutig", self.aus)
        self.assertFalse(self._nur_moves())
        self.assertEqual(self.protokoll.read_bytes(), vorher)
        # Ohne Kopie zieht die Testmail trotz hinkendem Index um.
        self.s.boxes["Aussortiert"].mails.clear()
        self.assertEqual(self.lauf("zielordner", "--umziehen"), 0, self.aus)
        self.assertIn("umgezogen", self.aus)

    def test_U5_umzug_gesperrt_bei_offener_vormerkung_und_fehlendem_ziel(self):
        self._wechseln()
        self.assertEqual(self.lauf("zielordner", "--umziehen"), 1, self.aus)
        self.assertIn("Erst zielordner --anlegen", self.aus)
        self.assertEqual(self.lauf("zielordner", "--anlegen"), 0, self.aus)
        self.assertIn("zielordner --umziehen", self.aus)
        a, _, _ = self._drei_werbemails()
        self.assertEqual(self._entscheide((a, "aussortieren", "werbung")), 0, self.aus)
        self.s.befehle.clear()
        self.assertEqual(self.lauf("zielordner", "--umziehen"), 1, self.aus)
        self.assertIn("Offene Vormerkungen", self.aus)
        self.assertFalse(self._nur_moves())

    def test_U6_ohne_umzug_alter_ordner_pflicht(self):
        self._wechseln()
        self.assertEqual(self.lauf("zielordner", "--anlegen"), 0, self.aus)
        del self.s.boxes["Gefiltert"]
        a, _, _ = self._drei_werbemails()
        self.assertEqual(self._entscheide((a, "aussortieren", "werbung")), 0, self.aus)
        self.s.befehle.clear()
        self.assertEqual(self.lauf("verschieben", "--ausfuehren"), 1, self.aus)
        self.assertFalse(self._nur_moves())


class TestZielordnerSchutz(_EinrichtungMixIn):
    def test_N1_fehlender_zielordner_wird_nicht_still_angelegt(self):
        self._mit_move_nachweis()
        a, _, _ = self._drei_werbemails()
        self.assertEqual(self._entscheide((a, "aussortieren", "werbung")), 0, self.aus)
        self.s.boxes["Umbenannt"] = self.s.boxes.pop("Gefiltert")
        self.s.befehle.clear()
        self.assertEqual(self.lauf("verschieben", "--ausfuehren"), 1, self.aus)
        self.assertIn("umbenannt", self.aus)
        self.assertFalse([b for _, b in self.s.befehle if b.startswith(("CREATE", "UID MOVE"))])

    def test_N2_ersetzter_zielordner_stoppt_bis_bestaetigt(self):
        self._mit_move_nachweis()
        a, b, _ = self._drei_werbemails()
        self.assertEqual(self._entscheide((a, "aussortieren", "werbung")), 0, self.aus)
        self.assertEqual(self.lauf("verschieben", "--ausfuehren"), 0, self.aus)
        self.assertEqual(m.lade(self.z / "Zielordner.json", {})["uidvalidity"], self.s.boxes["Gefiltert"].val)
        self.assertEqual(self._entscheide((b, "aussortieren", "werbung")), 0, self.aus)
        self.s.boxes["Gefiltert"].val += 1000
        self.s.befehle.clear()
        self.assertEqual(self.lauf("verschieben", "--ausfuehren"), 1, self.aus)
        self.assertFalse([x for _, x in self.s.befehle if x.startswith("UID MOVE")])


def _zip(ziel, dateien):
    import zipfile
    with zipfile.ZipFile(ziel, "w") as zf:
        for name, inhalt in dateien.items():
            zf.writestr(name, inhalt)
    return ziel


class _ZugangBasis(unittest.TestCase):
    KENNWORT = "wxyz-abcd-efgh-ijkl"

    def setUp(self):
        p = mock.patch.multiple(m, **{k: getattr(m, k) for k in _EINSTELLUNGS_GLOBALS})
        p.start(); self.addCleanup(p.stop)
        sk = tempfile.TemporaryDirectory(); self.addCleanup(sk.cleanup)
        self.schluessel = Path(sk.name) / "cfg" / "schluessel"
        e = mock.patch.dict(os.environ, {"ICLOUD_MAIL_TESTMODUS": "1",
                                         "ICLOUD_MUSE_SCHLUESSEL": str(self.schluessel)}, clear=False)
        e.start(); self.addCleanup(e.stop)
        os.environ.pop("ICLOUD_APP_PASSWORT", None)
        t = tempfile.TemporaryDirectory(); self.addCleanup(t.cleanup)
        self.tmp = Path(t.name)
        self.z = self.tmp / "zustand"
        self.upload = self.tmp / "upload"
        self.upload.mkdir()

    def lauf(self, *a):
        o = io.StringIO()
        with contextlib.redirect_stdout(o), contextlib.redirect_stderr(o):
            rc = m.main(["--zustand", str(self.z), *map(str, a)])
        self.aus = o.getvalue()
        self.assertNotIn(self.KENNWORT, self.aus)
        self.assertNotIn(self.KENNWORT.replace("-", ""), self.aus)
        return rc

    def eingabe(self, adresse="a@example.invalid"):
        p = self.upload / "a.json"
        p.write_text(json.dumps({"apple_id": adresse, "app_kennwort": self.KENNWORT}), encoding="utf-8")
        return p


class TestZugangEinlesen(_ZugangBasis):
    def test_Z1_mac_zip_wird_uebernommen_600_ohne_ausgabe(self):
        inhalt = json.dumps({"apple_id": "person@example.invalid", "app_kennwort": self.KENNWORT})
        datei = _zip(self.upload / "zugang.zip", {"zugang.json": inhalt, "__MACOSX/._zugang.json": "x",
                                                  ".DS_Store": "x"})
        self.assertEqual(self.lauf("zugang", "--einlesen", datei), 0, self.aus)
        self.assertIn("gespeichert für p…@…", self.aus)
        pfad = self.z / "zugang.json"
        self.assertEqual(pfad.stat().st_mode & 0o777, 0o600)
        self.assertEqual(m.passwort(self.z), self.KENNWORT)
        self.assertEqual(m._zugang_konto(self.z), "person@example.invalid")
        # Kontofrage bekommt den Apple-Account als Vorschlag
        self.assertEqual(self.lauf("einrichten", "--fragen"), 0, self.aus)
        konto = next(f for f in json.loads(self.aus)["fragen"] if f["schluessel"] == "konto")
        self.assertEqual(konto["standard"], "person@example.invalid")
        # Erneut einlesen ersetzt, z. B. nach neuem App-Passwort
        self.assertEqual(self.lauf("zugang", "--einlesen", datei), 0, self.aus)
        self.assertIn("ersetzt", self.aus)

    def test_Z2_json_direkt_und_eigenes_mailkennwort(self):
        datei = self.upload / "zugang.json"
        datei.write_text(json.dumps({"apple_id": "person@example.invalid", "app_kennwort": "aaaa-bbbb-cccc-dddd",
                                     "app_kennwort_mail": self.KENNWORT}), encoding="utf-8")
        self.assertEqual(self.lauf("zugang", "--einlesen", datei), 0, self.aus)
        self.assertEqual(m.passwort(self.z), self.KENNWORT)

    def test_Z3_ungueltig_schreibt_nichts(self):
        gut = {"apple_id": "person@example.invalid", "app_kennwort": self.KENNWORT}
        faelle = {
            "zwei": _zip(self.upload / "zwei.zip", {"a.json": json.dumps(gut), "b.json": json.dumps(gut)}),
            "keine_json": _zip(self.upload / "txt.zip", {"zugang.txt": json.dumps(gut)}),
            "apple_passwort": _zip(self.upload / "pw.zip", {"z.json": json.dumps({**gut, "app_kennwort": "Geheim123!"})}),
            "ohne_konto": _zip(self.upload / "ok.zip", {"z.json": json.dumps({"app_kennwort": self.KENNWORT})}),
            "kaputt": _zip(self.upload / "k.zip", {"z.json": "{kein json"}),
            "liste": _zip(self.upload / "l.zip", {"z.json": "[]"}),
        }
        link = self.upload / "link.zip"
        link.symlink_to(faelle["zwei"])
        faelle["symlink"] = link
        for name, datei in faelle.items():
            with self.subTest(name):
                self.assertEqual(self.lauf("zugang", "--einlesen", datei), 1, self.aus)
                self.assertIn("GESTOPPT", self.aus)
                self.assertFalse((self.z / "zugang.json").exists())


class TestPruefberichtUmzug(_EinrichtungMixIn):
    """Regressionstests aus der externen Prüfung von .13 (Befunde 1, 2, 4, 5, 8)."""
    def _ziel(self):
        self.starten()
        self.altstand()
        self.assertEqual(self.lauf("move-test", "--fortsetzen", "--ausfuehren"), 0, self.aus)
        self.assertEqual(self.speichern(zielordner="Aussortiert"), 0, self.aus)
        self.assertEqual(self.lauf("zielordner", "--anlegen"), 0, self.aus)
        self.s.befehle.clear()

    def test_P1_zielordner_im_lauf_ersetzt_stoppt(self):
        self._ziel()
        a, b, _ = self._drei_werbemails()
        self.assertEqual(self._entscheide((a, "aussortieren", "werbung"), (b, "aussortieren", "werbung")), 0)
        echt = m.verschiebe

        def ersetzen(*args, **kw):
            r = echt(*args, **kw)
            if self.s.boxes["Aussortiert"].val != 777:
                self.s.boxes["Aussortiert"] = Box(777)
            return r
        with mock.patch.object(m, "verschiebe", ersetzen):
            self.assertEqual(self.lauf("verschieben", "--ausfuehren"), 1, self.aus)
        self.assertIn("ersetzt", self.aus)
        self.assertFalse(self.s.boxes["Aussortiert"].mails)

    def test_P1b_copyuid_mit_fremder_kennung_ist_unklar(self):
        self._ziel()
        a, _, _ = self._drei_werbemails()
        self.assertEqual(self._entscheide((a, "aussortieren", "werbung")), 0)
        echt = m._parse_copyuid
        with mock.patch.object(m, "_parse_copyuid", lambda c: (lambda cu: cu and (cu[0] + 1, *cu[1:]))(echt(c))):
            self.assertEqual(self.lauf("verschieben", "--ausfuehren"), 1, self.aus)
        self.assertIn("ersetzt", self.aus)
        self.assertIn("Transfer unklar", self.aus)

    def test_umzug_mit_vorhandener_kopie_im_neuen_ziel_stoppt(self):
        # Prüfbericht 14: liegt die Testmail schon im neuen Zielordner, entstünde eine zweite.
        self._ziel()
        quelle = next(mm for mm in self.s.boxes["Gefiltert"].mails.values())
        self.s.neu("Aussortiert", quelle["roh"], quelle["flags"])
        vorher = {n: sorted(b.mails) for n, b in self.s.boxes.items()}
        self.assertEqual(self.lauf("zielordner", "--umziehen"), 1, self.aus)
        self.assertIn("nicht eindeutig", self.aus)
        self.assertFalse(self.moves())
        self.assertEqual({n: sorted(b.mails) for n, b in self.s.boxes.items()}, vorher)

    def test_P2_zurueckholen_nicht_aus_systemordner(self):
        self._ziel()
        self.assertEqual(self.lauf("zielordner", "--umziehen"), 0, self.aus)
        self.s.boxes["Gefiltert"] = Box(777, [r"\Trash"])
        uid = self.s.neu("Gefiltert", basis.mail("Shop <news@shop.test>", "A"))
        self.s.befehle.clear()
        self.assertEqual(self.lauf("zurueckholen", "--ordner", "Gefiltert", "--uid", uid), 1, self.aus)
        self.assertIn("Systemordner", self.aus)
        self.assertFalse(self.moves())

    def test_P4_abschluss_ohne_testmail_stoppt(self):
        self._ziel()
        echt = m.schreibe

        def abbruch(p, d):
            if p == self.protokoll and "umzug" not in d:
                raise m.Stopp("Abbruch simuliert")
            echt(p, d)
        with mock.patch.object(m, "schreibe", abbruch):
            self.assertEqual(self.lauf("zielordner", "--umziehen"), 1, self.aus)
        self.assertNotIn("testordner", m.lade(self.z / "einstellungen.json", {}))
        # Unverändertes Postfach: Wiederaufnahme schließt ohne MOVE ab
        self.s.befehle.clear()
        self.assertEqual(self.lauf("zielordner", "--umziehen"), 0, self.aus)
        self.assertFalse(self.moves())

    def test_P4b_abschluss_mit_fehlender_testmail_stoppt(self):
        self._ziel()
        echt = m.schreibe

        def abbruch(p, d):
            if p == self.protokoll and "umzug" not in d:
                raise m.Stopp("Abbruch simuliert")
            echt(p, d)
        with mock.patch.object(m, "schreibe", abbruch):
            self.lauf("zielordner", "--umziehen")
        self.s.boxes["Aussortiert"].mails.clear()
        self.assertEqual(self.lauf("zielordner", "--umziehen"), 1, self.aus)
        self.assertIn("nicht an der erwarteten Stelle", self.aus)
        self.assertEqual(self.lauf("move-test", "--ausfuehren"), 1, self.aus)

    def test_P5_testmail_nicht_zurueckholbar(self):
        self._ziel()
        uid = next(iter(self.s.boxes["Gefiltert"].mails))
        self.assertEqual(self.lauf("zurueckholen", "--ordner", "Gefiltert", "--uid", uid), 1, self.aus)
        self.assertIn("Testmail des MOVE-Nachweises", self.aus)
        self.assertFalse(self.moves())

    def test_P8_fruehere_ordner_auch_ohne_lokalen_nachweis(self):
        self.starten(caps_move=True)
        a, _, _ = self._drei_werbemails()
        self.assertEqual(self._entscheide((a, "aussortieren", "werbung")), 0)
        self.assertEqual(self.lauf("verschieben", "--ausfuehren"), 0, self.aus)
        self.assertEqual(self.speichern(zielordner="Neu"), 0, self.aus)
        uid = next(iter(self.s.boxes["Gefiltert"].mails))
        self.assertEqual(self.lauf("zurueckholen", "--ordner", "Gefiltert", "--uid", uid), 0, self.aus)


class TestPruefberichtZugang(_ZugangBasis):
    """Regressionstests aus der externen Prüfung von .13 (Befunde 3, 6, 9, 11, 12)."""
    def test_Q3_passwort_in_adresse_abgelehnt(self):
        for adresse in ("a@" + self.KENNWORT + ".invalid", "a@" + self.KENNWORT.replace("-", "") + ".invalid"):
            with self.subTest(adresse):
                self.assertEqual(self.lauf("zugang", "--einlesen", self.eingabe(adresse)), 1, self.aus)
                self.assertFalse((self.z / "zugang.json").exists())

    def test_Q3b_fremde_domain_wird_nicht_angezeigt(self):
        self.assertEqual(self.lauf("zugang", "--einlesen", self.eingabe("anna@firma.invalid")), 0, self.aus)
        self.assertNotIn("firma", self.aus)

    def test_Q6_symlink_upload_abgelehnt(self):
        q = self.eingabe()
        link = self.upload / "link.json"
        link.symlink_to(q)
        self.assertEqual(self.lauf("zugang", "--einlesen", link), 1, self.aus)
        self.assertFalse((self.z / "zugang.json").exists())

    def test_Q9_ueberlange_adresse_abgelehnt(self):
        self.assertEqual(self.lauf("zugang", "--einlesen", self.eingabe("a" * 4100 + "@example.invalid")), 1)
        self.assertFalse((self.z / "zugang.json").exists())

    def test_Q11_json_unter_macosx_zaehlt_mit(self):
        daten = self.eingabe().read_bytes()
        datei = _zip(self.upload / "a.zip", {"a.json": daten, "__MACOSX/b.json": daten})
        self.assertEqual(self.lauf("zugang", "--einlesen", datei), 1, self.aus)

    def test_Q12_kaputter_datenstrom_ohne_traceback(self):
        import zipfile
        datei = self.upload / "a.zip"
        with zipfile.ZipFile(datei, "w", zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("a.json", self.eingabe().read_bytes())
        b = bytearray(datei.read_bytes())
        b[36] |= 6
        datei.write_bytes(b)
        self.assertEqual(self.lauf("zugang", "--einlesen", datei), 1, self.aus)
        self.assertIn("ZIP nicht lesbar", self.aus)


class TestZugangVerschluesselt(_ZugangBasis):
    def _zugang(self):
        return json.loads((self.z / "zugang.json").read_text(encoding="utf-8"))

    def _ohne_klartext(self):
        text = (self.z / "zugang.json").read_text(encoding="utf-8")
        self.assertNotIn(self.KENNWORT, text)
        self.assertNotIn(self.KENNWORT.replace("-", ""), text)

    def test_V1_einlesen_speichert_verschluesselt(self):
        self.assertEqual(self.lauf("zugang", "--einlesen", self.eingabe()), 0, self.aus)
        self.assertIn("verschlüsselt", self.aus)
        self._ohne_klartext()
        self.assertEqual(self._zugang()["app_kennwort_verschluesselt"]["verfahren"], "hmac-sha256-ctr/2")
        self.assertEqual(self.schluessel.stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.schluessel.parent.stat().st_mode & 0o777, 0o700)
        self.assertEqual(self.schluessel.stat().st_size, 32)
        self.assertEqual(m.passwort(self.z), self.KENNWORT)
        self.assertEqual(m.ZUGANG_ART, "verschlüsselt")
        erste = self._zugang()["app_kennwort_verschluesselt"]
        self.assertEqual(self.lauf("zugang", "--einlesen", self.eingabe()), 0, self.aus)
        self.assertNotEqual(self._zugang()["app_kennwort_verschluesselt"]["daten"], erste["daten"])

    def test_V2_bestehende_klartextdatei_wird_umgestellt(self):
        self.z.mkdir()
        m.schreibe(self.z / "zugang.json", {"icloud_app_passwort": self.KENNWORT})
        self.assertEqual(m.passwort(self.z), self.KENNWORT)
        self.assertEqual(m.ZUGANG_ART, "verschlüsselt (eben umgestellt)")
        self._ohne_klartext()
        self.assertEqual(m.passwort(self.z), self.KENNWORT)
        self.assertEqual(m.ZUGANG_ART, "verschlüsselt")
        self.assertEqual((self.z / "zugang.json").stat().st_mode & 0o777, 0o600)

    def test_V3_veraenderung_wird_erkannt(self):
        self.assertEqual(self.lauf("zugang", "--einlesen", self.eingabe()), 0, self.aus)
        echt = self._zugang()
        geheim = echt["app_kennwort_verschluesselt"]
        roh = bytearray(base64.b64decode(geheim["daten"]))
        roh[0] ^= 1
        for falsch in ({**echt, "app_kennwort_verschluesselt": {**geheim, "daten": base64.b64encode(roh).decode()}},
                       {**echt, "apple_id": "andere@example.invalid"},
                       {**echt, "app_kennwort_verschluesselt": {**geheim, "verfahren": "xor"}},
                       {**echt, "app_kennwort_verschluesselt": "kaputt"}):
            with self.subTest(falsch):
                m.schreibe(self.z / "zugang.json", falsch)
                with self.assertRaises(m.Stopp) as fehler:
                    m.passwort(self.z)
                self.assertNotIn(self.KENNWORT, str(fehler.exception))

    def test_V4_schluessel_fehlt_falsch_oder_offen(self):
        self.assertEqual(self.lauf("zugang", "--einlesen", self.eingabe()), 0, self.aus)
        echt = self.schluessel.read_bytes()
        faelle = {
            "fehlt": lambda: self.schluessel.unlink(),
            "anderer": lambda: self.schluessel.write_bytes(b"x" * 32),
            "zu_kurz": lambda: self.schluessel.write_bytes(b"x" * 31),
            "offen": lambda: self.schluessel.chmod(0o644),
        }
        for name, aendern in faelle.items():
            with self.subTest(name):
                self.schluessel.unlink(missing_ok=True)
                self.schluessel.write_bytes(echt); self.schluessel.chmod(0o600)
                aendern()
                with self.assertRaises(m.Stopp):
                    m.passwort(self.z)
        self.schluessel.unlink()
        ziel = self.schluessel.parent / "echt"
        ziel.write_bytes(echt); ziel.chmod(0o600)
        self.schluessel.symlink_to(ziel)
        with self.assertRaises(m.Stopp):
            m.passwort(self.z)

    def test_V5_testmodus_ohne_schluesselpfad_nie_ins_profil(self):
        with mock.patch.dict(os.environ, {"ICLOUD_MUSE_SCHLUESSEL": ""}):
            self.assertEqual(self.lauf("zugang", "--einlesen", self.eingabe()), 1, self.aus)
            self.assertIn("ICLOUD_MUSE_SCHLUESSEL", self.aus)
        self.assertFalse((self.z / "zugang.json").exists())

    def test_V6_umstellung_scheitert_betrieb_laeuft_weiter(self):
        self.z.mkdir()
        m.schreibe(self.z / "zugang.json", {"icloud_app_passwort": self.KENNWORT})
        blockiert = self.upload / "datei"
        blockiert.write_text("x", encoding="utf-8")
        with mock.patch.dict(os.environ, {"ICLOUD_MUSE_SCHLUESSEL": str(blockiert / "unter" / "schluessel")}):
            fehler = io.StringIO()
            with contextlib.redirect_stderr(fehler):
                self.assertEqual(m.passwort(self.z), self.KENNWORT)
        self.assertEqual(m.ZUGANG_ART, "Klartext")
        self.assertIn("bleibt im Klartext", fehler.getvalue())
        self.assertNotIn(self.KENNWORT, fehler.getvalue())


class TestPruefbericht16Zugang(_ZugangBasis):
    """Regressionstests aus den Prüfungen von .15 (Antigravity und ChatGPT): Zugang und Schlüssel."""
    def test_umgebung_keine_datei_auch_im_dialog(self):
        self.alt()
        with mock.patch.dict(os.environ, ICLOUD_APP_PASSWORT=self.NEU), \
                mock.patch.object(m, "_zugang_roh", wraps=m._zugang_roh) as lesen:
            self.assertEqual(self.lauf("einrichten", "--fragen"), 0)
            lesen.assert_not_called()
        self.assertNotIn("a@example.invalid", self.aus)

    def test_umstellung_zeigt_keine_fremden_fehlertexte(self):
        self.alt()
        buf = io.StringIO()
        with mock.patch.object(m, "schreibe", side_effect=OSError("Fehler in " + self.KENNWORT)), \
                contextlib.redirect_stderr(buf):
            self.assertEqual(m.passwort(self.z), self.KENNWORT)
        self.assertNotIn(self.KENNWORT, buf.getvalue())
        self.assertIn("bleibt im Klartext", buf.getvalue())

    def test_doppelte_json_felder_stoppen(self):
        self.alt()
        m.passwort(self.z)
        p = self.z / "zugang.json"
        p.write_text(p.read_text(encoding="utf-8").replace('{', '{"format": 99,', 1), encoding="utf-8")
        with self.assertRaises(m.Stopp):
            m.passwort(self.z)

    def test_format_2_kontofeld_fest(self):
        self.alt()
        m.passwort(self.z)
        p = self.z / "zugang.json"
        daten = json.loads(p.read_text(encoding="utf-8"))
        daten["konto"] = daten.pop("apple_id")
        p.write_text(json.dumps(daten), encoding="utf-8")
        with self.assertRaises(m.Stopp):
            m.passwort(self.z)

    def test_nicht_kanonisches_base64_stoppt(self):
        self.alt()
        m.passwort(self.z)
        p = self.z / "zugang.json"
        daten = json.loads(p.read_text(encoding="utf-8"))
        v = daten["app_kennwort_verschluesselt"]
        # Andere Schreibweise mit unverändertem dekodiertem letztem Byte.
        nonce = v["nonce"]
        v["nonce"] = nonce[:-3] + dict(zip("AQgw", "BRhx"))[nonce[-3]] + "=="
        p.write_text(json.dumps(daten), encoding="utf-8")
        with self.assertRaises(m.Stopp):
            m.passwort(self.z)

    def test_upload_mit_vielen_trennzeichen_in_adresse(self):
        pw = "abc-def-ghi-jk--"
        p = self.tmp / "eingabe.json"
        p.write_text(json.dumps({"apple_id": pw + "@example.invalid", "app_kennwort": pw}), encoding="utf-8")
        self.assertEqual(self.lauf("zugang", "--einlesen", p), 1)

    def test_upload_ist_zugangsdatei(self):
        self.alt()
        p = self.z / "zugang.json"
        vorher = p.read_bytes()
        self.assertEqual(self.lauf("zugang", "--einlesen", p), 1)
        self.assertEqual(p.read_bytes(), vorher)

    def test_schluessel_unter_zustand(self):
        self.alt()
        p = self.z / "zugang.json"
        schluessel = p.parent / "privat" / "schluessel"
        with mock.patch.dict(os.environ, ICLOUD_MUSE_SCHLUESSEL=str(schluessel)):
            with self.assertRaises(m.Stopp):
                m._schluessel_getrennt(p)

    NEU = "qrst-uvwx-yzab-cdef"

    def alt(self, **felder):
        self.z.mkdir(mode=0o700, exist_ok=True)
        m.schreibe(self.z / "zugang.json", {"apple_id": "a@example.invalid", "app_kennwort": self.KENNWORT, **felder})

    def datei(self):
        return json.loads((self.z / "zugang.json").read_text(encoding="utf-8"))

    def test_R1_adresse_mit_passwort_wird_verworfen_und_nie_vorgeschlagen(self):
        self.alt(apple_id=self.KENNWORT + "@example.invalid")
        self.assertEqual(m.passwort(self.z), self.KENNWORT)
        self.assertNotIn(self.KENNWORT, (self.z / "zugang.json").read_text(encoding="utf-8"))
        self.assertEqual(self.datei()["apple_id"], "")
        self.assertEqual(self.lauf("einrichten", "--fragen"), 0, self.aus)   # lauf() prüft: kein Passwort in der Ausgabe
        self.assertEqual(m.passwort(self.z), self.KENNWORT)

    def test_R1b_alte_format2_datei_mit_passwort_in_der_adresse(self):
        self.z.mkdir(mode=0o700)
        m.schreibe(self.z / "zugang.json", m._zugang_verschluesselt(self.KENNWORT + "@example.invalid", self.KENNWORT))
        self.assertEqual(self.lauf("einrichten", "--fragen"), 0, self.aus)
        self.assertEqual(m.passwort(self.z), self.KENNWORT)
        self.assertEqual(self.datei()["apple_id"], "")

    def test_R2_upload_prueft_adresse_gegen_alle_passwoerter(self):
        p = self.upload / "a.json"
        p.write_text(json.dumps({"apple_id": self.KENNWORT + "@example.invalid", "app_kennwort": self.KENNWORT,
                                 "app_kennwort_mail": self.NEU, "app_kennwort_kalender": self.NEU}), encoding="utf-8")
        self.assertEqual(self.lauf("zugang", "--einlesen", p), 1, self.aus)
        self.assertIn("enthält ein Passwort", self.aus)
        self.assertFalse((self.z / "zugang.json").exists())

    def test_R3_veraenderte_apple_id_wird_nicht_vorgeschlagen(self):
        self.assertEqual(self.lauf("zugang", "--einlesen", self.eingabe("a@example.invalid")), 0, self.aus)
        d = self.datei()
        d["apple_id"] = "fremd@example.invalid"
        m.schreibe(self.z / "zugang.json", d)
        with self.assertRaises(m.Stopp):
            m.passwort(self.z)
        self.assertEqual(self.lauf("einrichten", "--fragen"), 0, self.aus)
        self.assertNotIn("fremd@example.invalid", self.aus)

    def test_R4_format2_nur_genau_wie_geschrieben(self):
        self.assertEqual(self.lauf("zugang", "--einlesen", self.eingabe()), 0, self.aus)
        gut = self.datei()
        faelle = {
            "Klartext statt verschlüsselt": {k: v for k, v in gut.items() if k != "app_kennwort_verschluesselt"}
                                            | {"app_kennwort": self.NEU},
            "Klartext daneben": {**gut, "app_kennwort": self.NEU},
            "unbekanntes Format": {**gut, "format": 99},
            "verschlüsselt ohne Format": {k: v for k, v in gut.items() if k != "format"},
            "zwei Adressfelder": {**gut, "benutzername": "b@example.invalid"},
            "Steuerzeichen in der Adresse": {**gut, "apple_id": "a\x00b@example.invalid"},
        }
        for name, d in faelle.items():
            with self.subTest(name):
                m.schreibe(self.z / "zugang.json", d)
                with self.assertRaises(m.Stopp):
                    m.passwort(self.z)
                self.assertEqual(self.datei(), d)   # nichts umgestellt

    def test_R5_schluessel_nie_im_ordner_der_zugangsdaten(self):
        self.z.mkdir(mode=0o700)
        with mock.patch.dict(os.environ, {"ICLOUD_MUSE_SCHLUESSEL": str(self.z / "zugang.json")}):
            self.assertEqual(self.lauf("zugang", "--einlesen", self.eingabe()), 1, self.aus)
        self.assertIn("nicht im Ordner der Zugangsdaten", self.aus)
        self.assertFalse((self.z / "zugang.json").exists())

    def test_R6_umstellung_ueberschreibt_keinen_neueren_import(self):
        self.alt()
        echt = m._zugang_sperre

        @contextlib.contextmanager
        def import_dazwischen(ordner):
            # Ein zweiter Lauf liest gerade eine neue Zugangsdatei ein, bevor die Umstellung die Sperre bekommt.
            m.schreibe(ordner / "zugang.json", m._zugang_verschluesselt("a@example.invalid", self.NEU))
            with echt(ordner):
                yield
        with mock.patch.object(m, "_zugang_sperre", import_dazwischen):
            self.assertEqual(m.passwort(self.z), self.KENNWORT)   # dieser Lauf nutzt, was er gelesen hat
        self.assertEqual(m.passwort(self.z), self.NEU)            # der neue Import bleibt

    def test_R6b_import_wartet_auf_laufende_umstellung(self):
        import fcntl
        self.z.mkdir(mode=0o700)
        fd = os.open(self.z / ".zugang.sperre", os.O_WRONLY | os.O_CREAT, 0o600)
        self.addCleanup(os.close, fd)
        fcntl.flock(fd, fcntl.LOCK_EX)
        with mock.patch.object(m, "_schlafen", lambda s: None):
            self.assertEqual(self.lauf("zugang", "--einlesen", self.eingabe()), 1, self.aus)
        self.assertIn("gerade von einem anderen Lauf", self.aus)
        self.assertFalse((self.z / "zugang.json").exists())

    def test_R7_schluesselordner_ohne_symlink_und_privat(self):
        m._schluessel(True)
        ordner = self.schluessel.parent
        ordner.rename(ordner.with_name("echt"))
        ordner.symlink_to(ordner.with_name("echt"), target_is_directory=True)
        for erzeugen in (False, True):
            with self.subTest(erzeugen=erzeugen), self.assertRaises(m.Stopp):
                m._schluessel(erzeugen)
        ordner.unlink()
        ordner.mkdir()
        ordner.chmod(0o777)
        m._schluessel(True)
        self.assertEqual(ordner.stat().st_mode & 0o777, 0o700)
        with mock.patch.object(os, "getuid", return_value=os.getuid() + 1), self.assertRaises(m.Stopp):
            m._schluessel(False)

    def test_R7b_gleichzeitiger_erster_start_behaelt_den_ersten_schluessel(self):
        echt = os.link
        fremd = b"F" * 32

        def schneller(src, dst, **kw):
            # Ein anderer Lauf legt seinen Schlüssel genau vor diesem an.
            fd = os.open(dst, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600, dir_fd=kw["dst_dir_fd"])
            os.write(fd, fremd); os.close(fd)
            return echt(src, dst, **kw)
        with mock.patch.object(os, "link", schneller):
            self.assertEqual(m._schluessel(True), fremd)
        self.assertEqual(self.schluessel.read_bytes(), fremd)
        self.assertEqual([p.name for p in self.schluessel.parent.iterdir()], ["schluessel"])

    def test_R8_pruefsumme_trennt_apple_id_und_geheimtext(self):
        # Geheimtext mit Nullbyte suchen: Bei /1 ergab „Adresse + \0 + Anfang“ dieselbe Prüfsumme.
        schl, nutzer, klar = b"\x01" * 32, "a@example.invalid", self.KENNWORT.encode()
        for n in (59394, 165352):   # Fundstellen für die beiden Test-Passwörter (Suche wie unten)
            nonce = n.to_bytes(16, "big")
            geheim = bytes(a ^ b for a, b in zip(klar, m._schluesselstrom(m._teilschluessel(schl, b"enc"), nonce, len(klar))))
            j = geheim.find(b"\0", 1)
            if 0 < j < len(geheim) - 1:
                rest = geheim[j + 1:]
                falsch = bytes(a ^ b for a, b in zip(rest, m._schluesselstrom(m._teilschluessel(schl, b"enc"), nonce, len(rest))))
                try:
                    anfang = geheim[:j].decode("utf-8")
                    falsch.decode("utf-8")   # bei /1 käme ein falsches, aber lesbares Passwort heraus
                    break
                except UnicodeDecodeError:
                    pass
        else:
            self.fail("Keine passende Nonce gefunden.")
        z64 = lambda b: base64.b64encode(b).decode()
        v = {"verfahren": m._KRYPTO_VERFAHREN, "nonce": z64(nonce), "daten": z64(geheim[j + 1:]),
             "mac": z64(m._kennwort_mac(schl, nonce, nutzer, geheim))}
        with self.assertRaises(m.Stopp):
            m.kennwort_entschluesseln(v, nutzer + "\x00" + anfang, schl)

    def test_R8b_verfahren_1_wird_gelesen_und_auf_2_umgestellt(self):
        self.z.mkdir(mode=0o700)
        k = m._schluessel(True)
        nonce = os.urandom(16)
        klar = self.KENNWORT.encode()
        geheim = bytes(a ^ b for a, b in zip(klar, m._schluesselstrom(m._teilschluessel(k, b"enc"), nonce, len(klar))))
        z64 = lambda b: base64.b64encode(b).decode()
        v1 = {"verfahren": "hmac-sha256-ctr/1", "nonce": z64(nonce), "daten": z64(geheim),
              "mac": z64(m._kennwort_mac(k, nonce, "a@example.invalid", geheim, "hmac-sha256-ctr/1"))}
        m.schreibe(self.z / "zugang.json", {"format": 2, "apple_id": "a@example.invalid", "app_kennwort_verschluesselt": v1})
        self.assertEqual(m.passwort(self.z), self.KENNWORT)
        self.assertEqual(self.datei()["app_kennwort_verschluesselt"]["verfahren"], "hmac-sha256-ctr/2")
        self.assertEqual(m.passwort(self.z), self.KENNWORT)
        # /1 mit Nullbyte in der Adresse (die frühere Lücke) wird abgelehnt
        m.schreibe(self.z / "zugang.json", {"format": 2, "apple_id": "a\x00@example.invalid", "app_kennwort_verschluesselt": v1})
        with self.assertRaises(m.Stopp):
            m.passwort(self.z)

    def test_R9_zu_grosse_altdatei_bleibt_lesbar(self):
        self.alt(apple_id="a" * 3850 + "@example.invalid")
        self.assertLess((self.z / "zugang.json").stat().st_size, 4096)
        self.assertEqual(m.passwort(self.z), self.KENNWORT)
        self.assertEqual(m.passwort(self.z), self.KENNWORT)

    def test_R10_kaputte_lzma_zip_ohne_traceback(self):
        import zipfile
        datei = self.upload / "a.zip"
        with zipfile.ZipFile(datei, "w", zipfile.ZIP_LZMA) as zf:
            zf.writestr("a.json", json.dumps({"apple_id": "a@example.invalid", "app_kennwort": self.KENNWORT}))
        roh = bytearray(datei.read_bytes())
        roh[45] ^= 0x80
        datei.write_bytes(bytes(roh))
        self.assertEqual(self.lauf("zugang", "--einlesen", datei), 1, self.aus)
        self.assertIn("ZIP nicht lesbar", self.aus)

    def test_R11_sync_fehler_nach_ersetzen_meldet_keinen_klartext(self):
        import stat as st
        self.alt()
        m._schluessel(True)   # Schlüssel besteht schon; scheitern soll nur der Sync nach dem Ersetzen
        echt = os.fsync

        def sync(fd):
            if st.S_ISDIR(os.fstat(fd).st_mode):
                raise OSError("Verzeichnis nicht synchronisiert")
            echt(fd)
        fehler = io.StringIO()
        with mock.patch.object(os, "fsync", sync), contextlib.redirect_stderr(fehler):
            self.assertEqual(m.passwort(self.z), self.KENNWORT)
        self.assertNotIn("Klartext", fehler.getvalue())
        self.assertEqual(m.ZUGANG_ART, "verschlüsselt (eben umgestellt)")
        self.assertNotIn(self.KENNWORT, (self.z / "zugang.json").read_text(encoding="utf-8"))


class TestPruefbericht16Umzug(_EinrichtungMixIn):
    """Regressionstests aus den Prüfungen von .15: Testmail, Umzug und MOVE."""
    def test_fortsetzung_bei_deleted_keine_fremde_loeschung(self):
        self.starten(move_loescht_deleted=True)
        self.altstand()
        uid = self.s.neu("Gefiltert", b"From: a@example.invalid\r\n\r\nx", flags=[r"\Deleted"])
        self.lauf("move-test", "--fortsetzen", "--ausfuehren")
        self.assertIn(uid, self.s.boxes["Gefiltert"].mails)
        self.assertFalse(self.moves())

    def test_umzug_ziel_nach_quellpruefung_ersetzt(self):
        self._ziel()
        schreibend = []

        def wechsel(server, cmd, name):
            # Erst in der Quellprüfung unmittelbar vor dem MOVE (drittes schreibendes Öffnen der Quelle),
            # nach der lesenden Vorprüfung beider Ordner.
            if name == "Gefiltert" and cmd.startswith("SELECT"):
                schreibend.append(1)
            if len(schreibend) >= 3 and name == "Gefiltert" and cmd.startswith("UID FETCH"):
                server.nach.remove(wechsel)
                server.boxes["Aussortiert"] = Box(777)
        self.s.nach.append(wechsel)
        self.assertEqual(self.lauf("zielordner", "--umziehen"), 1)
        self.assertFalse(self.moves())

    def test_umzug_markierte_testmail_bleibt_offen(self):
        self._abbruch_nach_move()
        uid = next(iter(self.s.boxes["Aussortiert"].mails))
        self.s.aendere("Aussortiert", uid, add=[r"\Flagged"])
        self.assertEqual(self.lauf("zielordner", "--umziehen"), 1)
        self.assertIn("umzug", m.lade(self.protokoll, {}))

    _ziel = TestPruefberichtUmzug._ziel

    def _abbruch_nach_move(self):
        self._ziel()
        echt = m.schreibe

        def stop(p, d):
            if p == self.protokoll and "umzug" not in d:
                raise m.Stopp("Abbruch simuliert")
            echt(p, d)
        with mock.patch.object(m, "schreibe", stop):
            self.assertEqual(self.lauf("zielordner", "--umziehen"), 1, self.aus)
        self.assertEqual(m.lade(self.protokoll, {})["umzug"]["phase"], "verschoben")
        self.s.befehle.clear()

    def test_U7_kopie_im_alten_ordner_stoppt_den_abschluss(self):
        self._abbruch_nach_move()
        roh = next(iter(self.s.boxes["Aussortiert"].mails.values()))["roh"]
        self.s.neu("Gefiltert", roh)
        self.assertEqual(self.lauf("zielordner", "--umziehen"), 1, self.aus)
        self.assertIn("umzug", m.lade(self.protokoll, {}))

    def test_U8_geloescht_markierte_testmail_stoppt_den_abschluss(self):
        self._abbruch_nach_move()
        uid = next(iter(self.s.boxes["Aussortiert"].mails))
        self.s.aendere("Aussortiert", uid, add=[r"\Deleted"])
        self.assertEqual(self.lauf("zielordner", "--umziehen"), 1, self.aus)
        self.assertIn("zum Löschen markiert", self.aus)

    def test_U9_anlegen_erst_nach_wiederaufnahme(self):
        self._abbruch_nach_move()
        del self.s.boxes["Aussortiert"]
        self.assertEqual(self.lauf("zielordner", "--anlegen", "--umziehen"), 1, self.aus)
        self.assertNotIn("Aussortiert", self.s.boxes)
        self.assertFalse([b for _, b in self.s.befehle if b.startswith("CREATE")])

    def test_N3_testmail_mit_neuer_uid_bleibt_gesperrt(self):
        self._ziel()
        alt = self.s.boxes["Gefiltert"].mails
        roh = alt.pop(next(iter(alt)))["roh"]
        uid = self.s.neu("Gefiltert", roh)
        self.assertEqual(self.lauf("zurueckholen", "--ordner", "Gefiltert", "--uid", uid), 1, self.aus)
        self.assertIn("Testmail des MOVE-Nachweises", self.aus)
        self.assertFalse(m.lade(self.z / "Freigaben.json", {}))

    def test_N4_sperre_bei_offenem_test_und_umzug(self):
        self.starten()
        self.altstand()
        d = m.lade(self.protokoll, {})
        self.assertIn(d["phase"], ("vor_hinweg", "append_bestaetigt"))
        with self.assertRaises(m.Stopp):
            m._testmail_sperre(self.z, m.testordner(), d["ziel_val"], d["append_uid"])
        self._abbruch_nach_move()
        u = m.lade(self.protokoll, {})["umzug"]
        for ort in ((u["von"], u["von_val"], u["uid"]), (u["nach"], u["nach_val"], u["neue_uid"])):
            with self.subTest(ort=ort), self.assertRaises(m.Stopp):
                m._testmail_sperre(self.z, *ort)

    def test_P9_ziel_ersetzt_zwischen_quellpruefung_und_move(self):
        self._ziel()
        a, b, _ = self._drei_werbemails()
        self.assertEqual(self._entscheide((a, "aussortieren", "werbung"), (b, "aussortieren", "werbung")), 0)

        def wechsel(server, cmd, name):
            if name == "INBOX" and cmd.startswith("UID FETCH"):
                server.nach.remove(wechsel)
                server.boxes["Aussortiert"] = Box(777)
        self.s.nach.append(wechsel)
        self.assertEqual(self.lauf("verschieben", "--ausfuehren"), 1, self.aus)
        self.assertIn("ersetzt", self.aus)
        self.assertFalse(self.moves())
        self.assertFalse(self.s.boxes["Aussortiert"].mails)


if __name__ == "__main__":
    unittest.main()
