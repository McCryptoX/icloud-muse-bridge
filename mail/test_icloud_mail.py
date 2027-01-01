#!/usr/bin/env python3
"""Offline-Tests für icloud_mail.py gegen einen nachgebauten IMAP-Server auf 127.0.0.1.
Kein Zugriff auf iCloud, keine echten Mails. Aufruf: python3 test_icloud_mail.py"""
import atexit, contextlib, copy, datetime as dt, email, email.policy, errno, hashlib, io, json, os, random, re, shutil, signal, socket, socketserver, sys, tempfile, threading, unicodedata, unittest
from pathlib import Path
from unittest import mock

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import icloud_mail as m

# Feste Zeitgrenzen gelten nur in der CI. Bei einer Installation laufen diese Tests auf dem Rechner des Nutzers.
# Eine kurze Last dort darf ein gültiges Release nicht sperren.
ZEITMESSUNG = os.environ.get("GITHUB_ACTIONS") == "true"


# Kein Test darf den echten Schlüssel im Benutzerprofil anlegen oder lesen.
_SCHLUESSEL_TMP = tempfile.mkdtemp(prefix="icloud-schluessel-test-")
os.environ["ICLOUD_MUSE_SCHLUESSEL"] = os.path.join(_SCHLUESSEL_TMP, "schluessel")
atexit.register(shutil.rmtree, _SCHLUESSEL_TMP, True)

# Testprofil: entspricht einer typischen einstellungen.json (synthetische Werte).
TEST_EINSTELLUNGEN = {
    "konto": "konto@example.invalid",
    "name": "Testnutzer",
    "immer_behalten": ["versicherung", "elster", "finanzamt", "finanzverwaltung"],
    "dropbox_ausschluss": [["privat & haus", "zugangsdaten"], ["archiv", "sicherungen"],
                           ["alte-backups"]],
}
m.einstellungen_anwenden(TEST_EINSTELLUNGEN)

PW = "abcd-efgh-ijkl-mnop"
# Abmeldedaten zählt das Programm in Berliner Zeit, nicht in der Zeitzone des Rechners.
HEUTE = dt.datetime.now(m.BERLIN).date()


def mail(von, betreff, tage=0, text="Hallo", extra="", auth="dmarc=pass", html=None, anhang=None, mid=None,
         auth_host="bimi.icloud.com", dkim_sign=False):
    d = dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=tage)
    dom = re.search(r"@([^>]+)", von)[1]
    a = ""
    if auth:
        hf = f" header.from={dom}" if ("header.from=" not in auth and "dmarc=" in auth) else ""
        dk_auth = f"; dkim=pass header.d={dom} header.s=s1 header.b=y" if (dkim_sign and "dkim=" not in auth) else ""
        a = f"Authentication-Results: {auth_host}; {auth}{hf}{dk_auth}\r\n"
    dk = ""
    if dkim_sign:
        dk = f"DKIM-Signature: v=1; a=rsa-sha256; d={dom}; s=s1; h=from:subject:list-unsubscribe:list-unsubscribe-post; bh=x; b=y\r\n"
    kopf = (f"{a}Received: from sender.test by mx.icloud.com\r\nFrom: {von}\r\nTo: user@example.test\r\nSubject: {betreff}\r\nDate: {d.strftime('%a, %d %b %Y %H:%M:%S +0000')}\r\n"
            f"Message-ID: <{mid or hashlib.md5((von + betreff + str(tage)).encode()).hexdigest()}@mail.test>\r\n{dk}{extra}MIME-Version: 1.0\r\n")
    if anhang:
        kopf += 'Content-Type: multipart/mixed; boundary="B"\r\n\r\n'
        kopf += f"--B\r\nContent-Type: text/plain; charset=utf-8\r\n\r\n{text}\r\n--B\r\nContent-Type: application/pdf\r\nContent-Disposition: attachment; filename=\"{anhang}\"\r\nContent-Transfer-Encoding: base64\r\n\r\nJVBERi0xLjQ=\r\n--B--\r\n"
    elif html:
        kopf += f"Content-Type: text/html; charset=utf-8\r\n\r\n{html}\r\n"
    else:
        kopf += f"Content-Type: text/plain; charset=utf-8\r\n\r\n{text}\r\n"
    return kopf.encode()


class Server(socketserver.ThreadingTCPServer):
    allow_reuse_address = daemon_threads = True

    def __init__(self, move=True, uidplus=True, condstore=True, kopie_kaputt=False, kopiere_flags=False,
                 copyuid_senden=True, falsche_copyuid_src=False, abbruch_bei=None, hook=None,
                 gemischtes_fetch=None, login_ablehnen=False, ohne_flags=False, nachgereicht_flags=None,
                 list_literal=None, move_capability=None, iscream=False, append_transform=None,
                 exakte_message_id_suche=True, ziel=True):
        super().__init__(("127.0.0.1", 0), Sitzung)
        self.ordner = {
            "INBOX": {"val": 1, "next": 1, "modseq": 1, "attrs": ["\\HasNoChildren"], "mails": {}},
            "Junk": {"val": 2, "next": 1, "modseq": 1, "attrs": ["\\HasNoChildren", "\\Junk"], "mails": {}},
            "Deleted Messages": {"val": 3, "next": 1, "modseq": 1, "attrs": ["\\HasNoChildren", "\\Trash"], "mails": {}},
            "Entw&APw-rfe": {"val": 4, "next": 1, "modseq": 1, "attrs": ["\\HasNoChildren", "\\Drafts"], "mails": {}},
        }
        if ziel:
            # Seit .13 legt verschieben keinen Zielordner mehr an. Eingerichtet ist er vorhanden.
            self.ordner["Gefiltert"] = {"val": 5, "next": 1, "modseq": 1, "attrs": ["\\HasNoChildren"], "mails": {}}
        self.move, self.uidplus, self.condstore, self.kopie_kaputt = move, uidplus, condstore, kopie_kaputt
        self.move_capability = move if move_capability is None else move_capability
        self.iscream = iscream
        self.append_transform = append_transform
        self.exakte_message_id_suche = exakte_message_id_suche
        self.kopiere_flags, self.copyuid_senden, self.falsche_copyuid_src = kopiere_flags, copyuid_senden, falsche_copyuid_src
        self.abbruch_bei, self.hook, self.gemischtes_fetch = abbruch_bei, hook, gemischtes_fetch
        self.login_ablehnen, self.ohne_flags = login_ablehnen, ohne_flags
        self.nachgereicht_flags, self.list_literal = nachgereicht_flags, list_literal
        self.trenner = '"/"'     # Hierarchie-Trennzeichen in LIST, je Ordner mit "trenner" überschreibbar
        self.ohne_groesse = ()   # Für diese UIDs fehlt die Antwort auf RFC822.SIZE.
        self.create_nein = ()    # Diese Ordner legt der Server nicht an.
        self.befehle = []
        threading.Thread(target=self.serve_forever, args=(0.01,), daemon=True).start()

    def neu(self, ordner, roh, flags=(), internaldate=None):
        o = self.ordner[ordner]
        u = o["next"]
        o["next"] += 1
        o["modseq"] = o.get("modseq", 1) + 1
        idate = internaldate or dt.datetime.now(dt.timezone.utc)
        o["mails"][u] = [roh, set(flags), idate, o["modseq"]]
        return u


def _header_werte(roh, feld):
    """Liest nur echte Headerzeilen bis zur ersten Leerzeile und gibt getrimmte Feldwerte zurück."""
    kopf = roh.split(b"\r\n\r\n", 1)[0]
    zeilen = []
    for zeile in kopf.split(b"\r\n"):
        if zeile[:1] in (b" ", b"\t") and zeilen:
            zeilen[-1] += b" " + zeile.strip(b" \t")
        else:
            zeilen.append(zeile)
    ziel = feld.lower()
    werte = []
    for zeile in zeilen:
        if b":" not in zeile:
            continue
        name, _, wert = zeile.partition(b":")
        if name.strip(b" \t").lower() == ziel:
            werte.append(wert.strip(b" \t"))
    return werte


class Sitzung(socketserver.StreamRequestHandler):
    # Kleine IMAP-Antworten sofort senden, auch wenn Linux ACKs verzögert.
    disable_nagle_algorithm = True

    def handle(self):
        s, aktuell, aktueller_name, ro = self.server, None, None, True

        def aus(t):
            self.wfile.write((t if isinstance(t, bytes) else t.encode()) + b"\r\n")

        def pruefe_abbruch(punkt):
            if s.abbruch_bei == punkt:
                s.abbruch_bei = None
                raise ConnectionResetError("Simulierter Abbruch bei " + punkt)

        aus("* OK (TEST) p00-iscream-test bereit" if s.iscream else "* OK bereit")
        for zeile in self.rfile:
            t, _, rest = zeile.decode().strip().partition(" ")
            s.befehle.append(rest if not rest.startswith("LOGIN") else "LOGIN")
            b = rest.split(" ")[0].upper()
            if s.hook:
                s.hook(b, rest, s, aktueller_name, aktuell)
            if b == "CAPABILITY":
                caps = ["IMAP4rev1"] + (["MOVE"] if s.move_capability else []) + (["UIDPLUS"] if s.uidplus else []) + (["CONDSTORE"] if s.condstore else [])
                aus("* CAPABILITY " + " ".join(caps))
                aus(t + " OK fertig")
            elif b == "LOGIN":
                if s.login_ablehnen:
                    aus(t + " NO [AUTHENTICATIONFAILED] abgelehnt")
                else:
                    aus(t + (" OK angemeldet" if PW in rest else " NO falsch"))
            elif b == "LIST":
                for n, info in s.ordner.items():
                    tr = info.get("trenner", s.trenner)
                    if s.list_literal and n == s.list_literal:
                        nb = n.encode("ascii")
                        aus(f'* LIST ({" ".join(info["attrs"])}) {tr} {{{len(nb)}}}\r\n'.encode() + nb)
                    else:
                        aus(f'* LIST ({" ".join(info["attrs"])}) {tr} "{n}"')
                aus(t + " OK fertig")
            elif b == "APPEND":
                angabe = re.fullmatch(r'APPEND "([^"]+)" \(\\Seen\) \{(\d+)\}', rest)
                if not angabe or angabe[1] not in s.ordner:
                    aus(t + " BAD APPEND"); continue
                ziel, size = angabe[1], int(angabe[2])
                aus("+ weiter")
                roh = self.rfile.read(size)
                if len(roh) != size or self.rfile.readline() != b"\r\n":
                    aus(t + " BAD Literal"); continue
                if s.append_transform:
                    roh = s.append_transform(roh)
                uid = s.neu(ziel, roh, [r"\Seen"])
                response = getattr(s, "append_response", f"[APPENDUID {s.ordner[ziel]['val']} {uid}]")
                aus(f"{t} OK {response} fertig")
            elif b == "CREATE":
                n = re.search(r'"(.+)"', rest)[1]
                if n in s.ordner or n in s.create_nein:
                    aus(t + " NO nicht angelegt"); continue
                s.ordner[n] = {"val": 99, "next": 1, "modseq": 1, "attrs": ["\\HasNoChildren"], "mails": {}}
                aus(t + " OK fertig")
            elif b in ("SELECT", "EXAMINE"):
                n = re.search(r'"(.+)"', rest)[1]
                aktuell, aktueller_name, ro = s.ordner[n], n, (b == "EXAMINE")
                aus(f"* {len(aktuell['mails'])} EXISTS")
                aus(f"* OK [UIDVALIDITY {aktuell['val']}] ok")
                if getattr(s, "unstable", False):
                    aus("* OK [UIDNOTSTICKY] transient")
                if s.condstore:
                    aus(f"* OK [HIGHESTMODSEQ {aktuell.get('modseq', 1)}] ok")
                aus(t + " OK [READ-" + ("ONLY]" if ro else "WRITE]"))
            elif b == "EXPUNGE":
                if ro:
                    aus(t + " NO schreibgeschuetzt"); continue
                for u in [u for u, x in aktuell["mails"].items() if "\\Deleted" in x[1]]:
                    del aktuell["mails"][u]
                aus(t + " OK fertig")
            elif b == "UID":
                teile = rest.split(" ", 3)
                bef = teile[1].upper()
                if bef == "SEARCH":
                    krit = rest.split(" ", 2)[2]
                    tr = list(aktuell["mails"])
                    if krit.startswith("SINCE"):
                        ab = dt.datetime.strptime(krit.split()[1], "%d-%b-%Y").date()
                        tr = [u for u in tr if aktuell["mails"][u][2].date() >= ab]
                    elif krit.startswith("HEADER "):
                        suche = re.fullmatch(r'HEADER Message-ID "((?:[^"\\\r\n]|\\["\\])*)"', krit)
                        if not suche:
                            aus(t + " BAD HEADER"); continue
                        gesucht = re.sub(r'\\(["\\])', r'\1', suche[1]).encode("ascii")
                        if s.exakte_message_id_suche:
                            tr = [u for u in tr
                                  if any(w.lower() == gesucht.lower()
                                         for w in _header_werte(aktuell["mails"][u][0], b"message-id"))]
                        else:
                            tr = [u for u in tr
                                  if any(gesucht.lower() in w.lower()
                                         for w in _header_werte(aktuell["mails"][u][0], b"message-id"))]
                    elif krit.startswith("UID "):
                        tr = [u for u in tr if u == int(krit.split()[1])]
                    elif re.fullmatch(r'(FROM|SUBJECT) "(?:[^"\\]|\\.)*"', krit):
                        # RFC 3501: Teilstring ohne Groß-/Kleinschreibung im jeweiligen Kopffeld.
                        feld, _, wert = krit.partition(" ")
                        gesucht = re.sub(r'\\(.)', r'\1', wert[1:-1]).encode("ascii").lower()
                        tr = [u for u in tr if any(gesucht in w.lower() for w in
                                                   _header_werte(aktuell["mails"][u][0], feld.lower().encode()))]
                    elif krit == "ALL":
                        pass
                    elif krit == "DELETED":
                        tr = [u for u in tr if any(fl.lower() == "\\deleted" for fl in aktuell["mails"][u][1])]
                    else:
                        aus(t + " BAD SEARCH"); continue
                    if krit.startswith("HEADER ") and aktueller_name in getattr(s, "header_antwort", {}):
                        for antwort in s.header_antwort[aktueller_name]:
                            aus("* SEARCH " + antwort)
                    else:
                        aus("* SEARCH " + " ".join(map(str, tr)))
                    aus(t + " OK fertig")
                elif bef == "FETCH" and teile[3] == "(UID RFC822.SIZE)":
                    for u in map(int, teile[2].split(",")):
                        if u in aktuell["mails"] and u not in s.ohne_groesse:
                            aus(f"* 1 FETCH (UID {u} RFC822.SIZE {len(aktuell['mails'][u][0])})")
                    aus(t + " OK fertig")
                elif bef == "FETCH" and "," in teile[2]:
                    # Köpfe mehrerer Mails in einem Abruf, wie bei der Suche nach der Testmail.
                    assert "BODY.PEEK[HEADER.FIELDS (" in rest
                    for u in map(int, teile[2].split(",")):
                        if u in aktuell["mails"]:
                            roh = aktuell["mails"][u][0].split(b"\r\n\r\n")[0] + b"\r\n\r\n"
                            aus(f"* 1 FETCH (UID {u} BODY[HEADER.FIELDS (FROM SUBJECT)] {{{len(roh)}}}".encode() + b"\r\n" + roh + b")")
                    aus(t + " OK fertig")
                elif bef == "FETCH":
                    u = int(teile[2])
                    x = aktuell["mails"].get(u)
                    assert "BODY.PEEK" in rest
                    if s.gemischtes_fetch:
                        aus(s.gemischtes_fetch)
                    if x:
                        roh = x[0] if "PEEK[]" in rest else x[0].split(b"\r\n\r\n")[0] + b"\r\n\r\n"
                        id_str = x[2].strftime("%d-%b-%Y %H:%M:%S +0000")
                        fl_part = "" if s.ohne_flags else f'FLAGS ({" ".join(sorted(x[1]))}) '
                        ms_part = f"MODSEQ ({x[3]}) " if s.condstore else ""
                        aus(f'* 1 FETCH (UID {u} {fl_part}{ms_part}INTERNALDATE "{id_str}" RFC822.SIZE {len(x[0])} BODY[] {{{len(roh)}}}'.encode() + b"\r\n" + roh + b")")
                        if s.nachgereicht_flags:
                            aus(s.nachgereicht_flags(u, x) if callable(s.nachgereicht_flags) else s.nachgereicht_flags)
                    aus(t + " OK fertig")
                elif bef == "COPY":
                    u = int(teile[2])
                    z = re.search(r'"(.+)"', rest)[1]
                    pruefe_abbruch("copy_vor")
                    src_entry = aktuell["mails"][u]
                    fl = set(src_entry[1]) if s.kopiere_flags else set()
                    k = s.neu(z, b"kaputt\r\n\r\nx" if s.kopie_kaputt else src_entry[0], fl, src_entry[2])
                    pruefe_abbruch("copy_nach")
                    if s.uidplus and s.copyuid_senden:
                        src_cu = (u + 99) if s.falsche_copyuid_src else u
                        aus(f"* OK [COPYUID {s.ordner[z]['val']} {src_cu} {k}] kopiert")
                    aus(t + " OK fertig")
                elif bef == "MOVE":
                    if not s.move:
                        aus(t + " BAD MOVE nicht unterstuetzt"); continue
                    if ro:
                        aus(t + " NO schreibgeschuetzt"); continue
                    u = int(teile[2])
                    z = re.search(r'"(.+)"', rest)[1]
                    pruefe_abbruch("move_vor")
                    src_entry = aktuell["mails"].pop(u)
                    fl = set(src_entry[1]) if s.kopiere_flags else set()
                    k = s.neu(z, b"kaputt\r\n\r\nx" if s.kopie_kaputt else src_entry[0], fl, src_entry[2])
                    pruefe_abbruch("move_nach")
                    if s.copyuid_senden:
                        src_cu = (u + 99) if s.falsche_copyuid_src else u
                        aus(f"* OK [COPYUID {s.ordner[z]['val']} {src_cu} {k}] bewegt")
                    aus(f"* {u} EXPUNGE")
                    aus(t + " OK fertig")
                elif bef == "STORE":
                    if ro:
                        aus(t + " NO schreibgeschuetzt"); continue
                    u = int(teile[2])
                    pruefe_abbruch("store_vor")
                    x = aktuell["mails"].get(u)
                    m_unch = re.search(r"UNCHANGEDSINCE\s+(\d+)", rest, re.I)
                    if m_unch and s.condstore and (not x or x[3] > int(m_unch.group(1))):
                        aus(f"{t} OK [MODIFIED {u}] geaendert")
                        continue
                    if x:
                        fm = re.search(r"([+-]?FLAGS(?:\.SILENT)?)\s*\(([^)]*)\)", rest, re.I)
                        op = (fm.group(1) if fm else "+FLAGS").upper()
                        fls = fm.group(2).split() if (fm and fm.group(2).strip()) else ["\\Deleted"]
                        if op.startswith("-"):
                            for fl in fls:
                                x[1].discard(fl)
                        else:
                            for fl in fls:
                                x[1].add(fl)
                        aktuell["modseq"] = aktuell.get("modseq", 1) + 1
                        x[3] = aktuell["modseq"]
                    pruefe_abbruch("store_nach")
                    aus(t + " OK fertig")
                elif bef == "EXPUNGE":
                    if not s.uidplus:
                        aus(t + " BAD UID EXPUNGE braucht UIDPLUS"); continue
                    u = int(teile[2])
                    pruefe_abbruch("expunge_vor")
                    x = aktuell["mails"].get(u)
                    if x and any(fl.lower() == "\\deleted" for fl in x[1]):
                        aktuell["mails"].pop(u, None)
                    pruefe_abbruch("expunge_nach")
                    aus(t + " OK fertig")
            elif b == "STATUS":
                n = re.search(r'"(.+)"', rest)[1]
                if n in s.ordner:
                    aus(f'* STATUS "{n}" (UIDVALIDITY {s.ordner[n]["val"]})'); aus(t + " OK fertig")
                else:
                    aus(t + " NO fehlt")
            elif b == "LOGOUT":
                return
            else:
                aus(t + " BAD unbekannt")


class MailTestBasis(unittest.TestCase):
    def start(self, **k):
        self.s = Server(**k)
        transport = mock.patch.object(m, "_TEST_TRANSPORT", m.imaplib.IMAP4)
        transport.start()
        self.addCleanup(transport.stop)
        self.addCleanup(self.s.server_close)
        self.addCleanup(self.s.shutdown)
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.z = Path(t.name) / "zustand"  # Der Ordner darüber gehört nur diesem Test, auch bei parallelen Läufen.
        self.z.mkdir(mode=0o700)
        p = mock.patch.dict(os.environ, {
            "ICLOUD_APP_PASSWORT": PW,
            "ICLOUD_MAIL_TESTMODUS": "1",
            "ICLOUD_MAIL_TESTSERVER": f"127.0.0.1:{self.s.server_address[1]}",
        })
        p.start()
        self.addCleanup(p.stop)

    def lauf(self, *a):
        o, e = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(o), contextlib.redirect_stderr(e):
            rc = m.main(["--zustand", str(self.z), *map(str, a)])
        self.aus = o.getvalue() + e.getvalue()
        self.assertNotIn(PW, self.aus)
        return rc

    def liste(self):
        return json.loads((self.z / "Pruefliste.json").read_text(encoding="utf-8"))["eintraege"]

    def entscheide(self, *paare):
        (self.z / "e.json").write_text(json.dumps([
            {"instanz_id": e["instanz_id"], "sha256": e["sha256"], "entscheidung": w, "art": a, "grund": "Test"}
            for e, w, a in paare
        ]), encoding="utf-8")
        return self.lauf("entscheiden", "--datei", self.z / "e.json")

    def freigabe_id(self):
        match = re.search(r"Freigabe-ID:\s*([0-9a-f]+)", self.aus)
        self.assertIsNotNone(match, self.aus)
        return match.group(1)


class Test(MailTestBasis):
    def test_widerspruch_im_selben_json_objekt(self):
        self.start()
        self.s.neu("INBOX", mail("a@example.invalid", "Test"))
        self.assertEqual(self.lauf("pruefen"), 0)
        eintrag = {"instanz_id": self.liste()[0]["instanz_id"], "entscheidung": "aussortieren",
                   "art": "werbung", "grund": "Test"}
        p = self.z / "antwort.json"
        p.write_text(json.dumps([eintrag]).replace("{", '{"entscheidung":"behalten",', 1), encoding="utf-8")
        self.assertEqual(self.lauf("entscheiden", "--datei", p), 1)
        self.assertFalse(m.lade(self.z / "Verlauf.json", {}))

    def _arbeitskopie(self):
        self.start()
        self.s.neu("INBOX", mail("a@example.invalid", "Test", anhang="Test.pdf"))
        self.assertEqual(self.lauf("pruefen"), 0)
        self.assertEqual(self.entscheide((self.liste()[0], "behalten", "rechnung")), 0)
        self.assertEqual(self.lauf("anhaenge", "--ordner", "INBOX", "--uid", 1), 0, self.aus)
        e = json.loads(self.aus.split("\nHinweis")[0])[0]
        p = self.z / "beleg.json"
        m.schreibe(p, {"sha256": e["sha256"], "status": "nicht_noetig", "grund": "Test"})
        return Path(e["datei"]), p

    def test_wiederholtes_entscheiden_aendert_nichts(self):
        # Prüfbericht 15: dieselbe Entscheidungsdatei zweimal einlesen.
        datei, p = self._arbeitskopie()
        self.assertEqual(self.lauf("anhang-fertig", "--datei", p), 0, self.aus)
        verlauf = json.loads((self.z / "Verlauf.json").read_text(encoding="utf-8"))
        lern = json.loads((self.z / "Lernregeln.json").read_text(encoding="utf-8"))
        self.assertEqual(next(iter(verlauf.values()))["anhaenge_status"], "fertig")
        self.assertEqual(self.lauf("entscheiden", "--datei", self.z / "e.json"), 0, self.aus)
        self.assertIn("schon genauso entschieden", self.aus)
        self.assertEqual(json.loads((self.z / "Verlauf.json").read_text(encoding="utf-8")), verlauf)
        self.assertEqual(json.loads((self.z / "Lernregeln.json").read_text(encoding="utf-8")), lern)

    def test_entscheiden_laesst_abgeschlossene_und_fertige_staende(self):
        # Prüfbericht Release 5, B3.
        datei, p = self._arbeitskopie()
        self.assertEqual(self.lauf("anhang-fertig", "--datei", p), 0, self.aus)
        e = self.liste()[0]
        self.assertEqual(self.entscheide((e, "behalten", "vertrag")), 0, self.aus)
        v = next(iter(json.loads((self.z / "Verlauf.json").read_text(encoding="utf-8")).values()))
        self.assertEqual((v["art"], v["anhaenge_status"]), ("vertrag", "fertig"))
        self.assertTrue(v["anhaenge"])
        # Verschobene Mail: dieselbe Entscheidung aus einer alten Prüfliste setzt nichts zurück.
        verlauf = json.loads((self.z / "Verlauf.json").read_text(encoding="utf-8"))
        k = next(iter(verlauf))
        verlauf[k].update(entscheidung="aussortieren", art="werbung", status="verschoben",
                          ziel_ordner="Gefiltert", ziel_uid=99)
        m.schreibe(self.z / "Verlauf.json", verlauf)
        self.assertEqual(self.entscheide((e, "aussortieren", "werbung")), 1, self.aus)
        self.assertIn("bereits abgeschlossen (verschoben)", self.aus)
        self.assertEqual(json.loads((self.z / "Verlauf.json").read_text(encoding="utf-8")), verlauf)

    def test_entscheiden_behandelt_eintrag_eines_anderen_kontos_nicht_als_eigenen(self):
        # Prüfbericht Release 5, B2.
        self.start()
        self.s.neu("INBOX", mail("Shop <a@shop.test>", "Rechnung A"))
        self.lauf("pruefen"); self.entscheide((self.liste()[0], "behalten", "rechnung"))
        with mock.patch.object(m, "KONTO", "anderes@example.invalid"):
            self.assertEqual(self.lauf("pruefen"), 0, self.aus)
            e = self.liste()[0]
            self.assertEqual(self.entscheide((e, "behalten", "rechnung")), 0, self.aus)
            self.assertNotIn("schon genauso entschieden", self.aus)
            v = json.loads((self.z / "Verlauf.json").read_text(encoding="utf-8"))[e["instanz_id"]]
            self.assertEqual(v["konto_hash"], m._konto_hash())
        # Ein offener Transfer des anderen Kontos wird nie überschrieben.
        verlauf = json.loads((self.z / "Verlauf.json").read_text(encoding="utf-8"))
        verlauf[e["instanz_id"]]["transfer"] = {"phase": "vor_move"}
        m.schreibe(self.z / "Verlauf.json", verlauf)
        # Prüfbericht Release 6, M14: Prüfliste des aktiven Kontos, damit die Transfersperre greift.
        self.assertEqual(self.lauf("pruefen"), 0, self.aus)
        verlauf = json.loads((self.z / "Verlauf.json").read_text(encoding="utf-8"))
        self.assertEqual(self.entscheide((e, "behalten", "vertrag")), 1, self.aus)
        self.assertIn("Transfer ungeklärt", self.aus)
        self.assertEqual(json.loads((self.z / "Verlauf.json").read_text(encoding="utf-8")), verlauf)

    def test_journalfehler_behaelt_arbeitskopie(self):
        datei, p = self._arbeitskopie()
        with mock.patch.object(m, "schreibe", side_effect=OSError("Abbruch")):
            self.assertEqual(self.lauf("anhang-fertig", "--datei", p), 1)
        self.assertTrue(datei.exists())
        self.assertEqual(self.lauf("anhang-fertig", "--datei", p), 0)
        self.assertFalse(datei.exists())

    def test_doppelte_felder_im_beleg_keine_loeschung(self):
        datei, p = self._arbeitskopie()
        p.write_text(p.read_text(encoding="utf-8").replace("{", '{"status":"unklar",', 1), encoding="utf-8")
        self.assertEqual(self.lauf("anhang-fertig", "--datei", p), 1)
        self.assertTrue(datei.exists())

    def test_grund_muss_text_sein(self):
        datei, p = self._arbeitskopie()
        m.schreibe(p, {**m.lade(p, {}), "grund": True})
        self.assertEqual(self.lauf("anhang-fertig", "--datei", p), 1)
        self.assertTrue(datei.exists())

    def test_01_verbindung_nur_lesend(self):
        self.start(move=True, uidplus=True)
        self.s.neu("INBOX", mail("A <a@x.test>", "1"))
        self.assertEqual(self.lauf("verbindung"), 0)
        self.assertIn("MOVE=ja, UIDPLUS=ja", self.aus)
        self.assertIn("INBOX: 1", self.aus)
        self.assertIn("Entwürfe: 0", self.aus)
        self.assertFalse([b for b in self.s.befehle if re.match("SELECT|UID STORE|UID COPY|UID MOVE|CREATE|EXPUNGE", b)])

    def test_02_falsches_passwort(self):
        self.start()
        with mock.patch.dict(os.environ, {"ICLOUD_APP_PASSWORT": "zzzz-zzzz-zzzz-zzzz"}):
            self.assertEqual(self.lauf("verbindung"), 1)
            self.assertIn(m.KONTO, self.aus)
            self.assertNotIn("zzzz", self.aus)
        with mock.patch.dict(os.environ, {"ICLOUD_APP_PASSWORT": "kurz!"}):
            self.assertEqual(self.lauf("verbindung"), 1)
            self.assertNotIn("kurz!", self.aus)

    def test_03_passwortdatei_braucht_600(self):
        self.start()
        p = self.z / "zugang.json"
        p.write_text(json.dumps({"icloud_app_passwort": PW}), encoding="utf-8")
        with mock.patch.dict(os.environ, {"ICLOUD_APP_PASSWORT": ""}):
            p.chmod(0o644); self.assertEqual(self.lauf("verbindung"), 1)
            p.chmod(0o600); self.assertEqual(self.lauf("verbindung"), 0)

    def test_04_vollstaendig_lesen(self):
        self.start()
        lang = "Zeile äöü € " * 900 + "ENDE"
        self.s.neu("INBOX", mail("A <a@x.test>", "lang", text=lang))
        self.s.neu("INBOX", mail("B <b@x.test>", "html", html="<head><style>p{}</style><body><p>Gr&uuml;&szlig;e</p><a href='https://x.test/unsubscribe?u=1'>hier abmelden</a>"))
        self.s.neu("INBOX", mail("C <c@x.test>", "pdf", anhang="../Rechnung.pdf"))
        self.lauf("pruefen")
        l = {e["betreff"]: e for e in self.liste()}
        self.assertIn("gekuerzt", l["lang"])
        self.assertIn("Grüße", l["html"]["html_als_text"])
        self.assertEqual(l["html"]["abmeldelinks"][0]["ziel"], "https://x.test/unsubscribe?u=1")
        self.assertEqual(l["pdf"]["anhaenge"][0]["bytes"], 8)
        self.assertEqual(self.lauf("lesen", "--ordner", "INBOX", "--uid", 1), 0); self.assertIn("ENDE", self.aus)
        self.assertEqual(self.lauf("lesen", "--ordner", "INBOX", "--uid", 3, "--anhaenge", self.z / "anh"), 0)
        self.assertEqual([p.name for p in (self.z / "anh").iterdir()], ["Rechnung.pdf"])

    def test_05_ablauf_verschieben(self):
        self.start()
        self.s.neu("INBOX", mail("Shop <news@shop.test>", "20% Rabatt"))
        self.s.neu("Junk", mail("Los <x@los.test>", "Gewinn"))
        self.s.neu("INBOX", mail("Shop <news@shop.test>", "Ihre Rechnung"))
        self.lauf("pruefen")
        l = {e["betreff"]: e for e in self.liste()}
        self.assertEqual(self.entscheide((l["20% Rabatt"], "aussortieren", "werbung"), (l["Gewinn"], "aussortieren", "spam"), (l["Ihre Rechnung"], "behalten", "rechnung")), 0)
        self.assertEqual(self.lauf("verschieben"), 0); self.assertEqual(len(self.s.ordner["INBOX"]["mails"]), 2)
        self.assertEqual(self.lauf("verschieben", "--ausfuehren"), 0, self.aus)
        self.assertEqual(len(self.s.ordner["INBOX"]["mails"]), 1)
        self.assertEqual(len(self.s.ordner["Junk"]["mails"]), 0)
        self.assertEqual(len(self.s.ordner["Gefiltert"]["mails"]), 2)
        self.assertEqual(len(self.s.ordner["Deleted Messages"]["mails"]), 0)
        self.lauf("verschieben", "--ausfuehren"); self.assertIn("Nichts zu verschieben", self.aus)
        self.lauf("pruefen"); self.assertEqual(self.liste(), [])
        # zurückholen braucht Freigabe aus dem Probelauf
        self.assertEqual(self.lauf("zurueckholen", "--uid", 1), 0)
        fid = self.freigabe_id()
        self.assertEqual(self.lauf("zurueckholen", "--uid", 1, "--ausfuehren", "--freigabe", fid), 0, self.aus)
        self.assertEqual(len(self.s.ordner["INBOX"]["mails"]), 2)
        self.lauf("pruefen"); self.assertEqual(self.liste(), [])
        self.lauf("verschieben"); self.assertIn("Nichts", self.aus)

    def test_06_schutzregeln(self):
        self.start()
        self.s.neu("INBOX", mail("Versicherung <info@mail.versicherung.test>", "Werbung Versicherung"))
        self.s.neu("INBOX", mail("Bank <a@bank.test>", "Phishing", auth="dmarc=fail"))
        self.s.neu("INBOX", mail("X <a@x.test>", "Markiert"), {"\\Flagged"})
        self.lauf("pruefen")
        self.assertEqual(self.entscheide(*[(e, "aussortieren", "werbung") for e in self.liste()]), 1)
        self.assertEqual(self.aus.count("NICHT übernommen"), 3)
        self.assertIn("Noch ohne Entscheidung: 3", self.aus)
        self.lauf("pruefen"); self.assertEqual(len(self.liste()), 3)

    def vorbereitet(self, **k):
        self.start(**k)
        self.s.neu("INBOX", mail("Shop <news@shop.test>", "Rabatt"))
        self.lauf("pruefen")
        self.entscheide((self.liste()[0], "aussortieren", "werbung"))

    def test_suchfehler_vor_move_ist_fehler_und_bleibt_vorgemerkt(self):
        # Prüfbericht 16: eine abgebrochene Suche vor dem MOVE ist ein Fehler, kein Befund.
        for stelle in ("Prüfung auf \\Deleted in INBOX", "Quellbestand vor MOVE in INBOX"):
            with self.subTest(stelle):
                self.vorbereitet()
                original = m._uid_suche
                gescheitert = []

                def suche(c, was, *kriterien):
                    if was == stelle and not gescheitert:
                        gescheitert.append(1)
                        raise m.imaplib.IMAP4.abort("simuliert")
                    return original(c, was, *kriterien)
                with mock.patch.object(m, "_uid_suche", suche):
                    self.assertEqual(self.lauf("verschieben", "--ausfuehren"), 1, self.aus)
                self.assertTrue(gescheitert)
                self.assertIn("Suche fehlgeschlagen", self.aus)
                self.assertNotIn("Wegen markierter", self.aus)
                self.assertFalse(self.s.ordner["Gefiltert"]["mails"])
                v = next(iter(json.loads((self.z / "Verlauf.json").read_text(encoding="utf-8")).values()))
                self.assertEqual(v["status"], "offen")
                self.assertEqual(self.lauf("verschieben", "--ausfuehren"), 0, self.aus)
                self.assertEqual(len(self.s.ordner["Gefiltert"]["mails"]), 1)
                self.doCleanups()

    def test_07_abweichender_zielhash_keine_weitere_bewegung(self):
        self.vorbereitet(move=True, kopie_kaputt=True)
        self.assertEqual(self.lauf("verschieben", "--ausfuehren"), 1)
        self.assertIn("nicht eindeutig", self.aus)
        self.assertEqual(self.lauf("verschieben", "--ausfuehren"), 1)
        self.assertEqual(sum(b.startswith("UID MOVE") for b in self.s.befehle), 1)

    def test_08_uidvalidity_und_flagge_seit_pruefung(self):
        self.vorbereitet(); self.s.ordner["INBOX"]["val"] = 77
        self.lauf("verschieben", "--ausfuehren"); self.assertIn("uebersprungen", self.aus)
        self.assertEqual(len(self.s.ordner["INBOX"]["mails"]), 1)
        self.vorbereitet(); self.s.ordner["INBOX"]["mails"][1][1].add("\\Flagged")
        self.lauf("verschieben", "--ausfuehren"); self.assertIn("markiert", self.aus)
        self.assertEqual(len(self.s.ordner["INBOX"]["mails"]), 1)

    def test_09_ohne_move_und_uidplus_stoppt_sicher(self):
        self.vorbereitet(move=False, uidplus=False)
        self.s.neu("INBOX", mail("F <f@f.test>", "fremd"), {"\\Deleted"})
        self.assertEqual(self.lauf("verschieben", "--ausfuehren"), 1, self.aus)
        self.assertIn("kein atomares MOVE", self.aus)
        self.assertEqual(len(self.s.ordner["INBOX"]["mails"]), 2)
        self.assertFalse([b for b in self.s.befehle if b.startswith("EXPUNGE")])
        self.vorbereitet(move=False, uidplus=True)
        for args in ([], ["--erlaube-uidplus"]):
            self.assertEqual(self.lauf("verschieben", "--ausfuehren", *args), 1, self.aus)
        self.assertIn(1, self.s.ordner["INBOX"]["mails"])
        self.assertFalse(self.s.ordner["Gefiltert"]["mails"])
        self.assertFalse(any(re.match("UID (STORE|COPY|MOVE|EXPUNGE)|CREATE|EXPUNGE", x) for x in self.s.befehle))

    def test_10_hoechstens_20(self):
        self.start()
        for i in range(23):
            self.s.neu("INBOX", mail("Shop <news@shop.test>", f"Rabatt {i}"))
        self.lauf("pruefen", "--max", 15); self.assertIn("8 weitere", self.aus)
        self.entscheide(*[(e, "aussortieren", "werbung") for e in self.liste()])
        self.lauf("pruefen"); self.assertEqual(len(self.liste()), 8)
        self.entscheide(*[(e, "aussortieren", "werbung") for e in self.liste()])
        self.lauf("verschieben", "--ausfuehren")
        self.assertEqual(len(self.s.ordner["Gefiltert"]["mails"]), 20); self.assertIn("3 weitere", self.aus)

    def test_11_altbestand_wird_nicht_neu_gemeldet(self):
        self.start(); roh = mail("A <a@x.test>", "alt"); self.s.neu("INBOX", roh)
        (self.z / "Altbestand.json").write_text(json.dumps({"sha256": [m.sha(roh)]}), encoding="utf-8")
        self.lauf("pruefen"); self.assertEqual(self.liste(), [])

    def test_12_suchen_mit_umlaut(self):
        self.start(); self.s.neu("Entw&APw-rfe", mail("A <a@x.test>", "x", text="Kündigung zum Jahresende"))
        self.assertEqual(self.lauf("suchen", "--text", "kündigung"), 0); self.assertIn("1 Treffer", self.aus)
        self.lauf("suchen", "--von", "gibtsnicht", "--seit", "2020-01-01"); self.assertIn("0 Treffer", self.aus)

    OC = "List-Unsubscribe: <mailto:u@shop.test>, <https://abmelden.shop.test/u?t=1>\r\nList-Unsubscribe-Post: List-Unsubscribe=One-Click\r\n"

    def test_13_abmelden(self):
        self.start()
        self.s.neu("INBOX", mail("Shop <news@shop.test>", "Rabatt", extra=self.OC, dkim_sign=True))
        self.s.neu("INBOX", mail("Y <n@y.test>", "ohne"))
        self.s.neu("INBOX", mail("B <n@bank.test>", "falsch", auth="dmarc=fail", extra=self.OC, dkim_sign=True))
        with mock.patch.object(m, "abmelde_ziel_pruefen", return_value=(None, ["93.184.216.34"])):
            with mock.patch.object(m, "abmelde_post", return_value=(202, "")) as post:
                self.assertEqual(self.lauf("abmelden", "--ordner", "INBOX", "--uid", 1), 0)
                post.assert_not_called()
                fid = self.freigabe_id()
                self.assertEqual(self.lauf("abmelden", "--ordner", "INBOX", "--uid", 1, "--ausfuehren", "--freigabe", fid), 0, self.aus)
                post.assert_called_once_with("https://abmelden.shop.test/u?t=1")
                self.assertIn("Versandende unbestätigt", self.aus)
                self.assertEqual(self.lauf("abmelden", "--ordner", "INBOX", "--uid", 2, "--ausfuehren", "--freigabe", fid), 1)
                self.assertEqual(self.lauf("abmelden", "--ordner", "INBOX", "--uid", 3, "--ausfuehren", "--freigabe", fid), 1)
                self.assertEqual(post.call_count, 1)
            e = json.loads((self.z / "Abmeldungen.json").read_text(encoding="utf-8"))["eintraege"]
            self.assertEqual((len(e), e[0]["status"], e[0]["versandende_bestaetigt"]), (1, "angenommen", False))
            e[0]["status"] = "ausgenommen"
            (self.z / "Abmeldungen.json").write_text(json.dumps({"eintraege": e}), encoding="utf-8")
            self.assertEqual(self.lauf("abmelden", "--ordner", "INBOX", "--uid", 1), 1)
            self.assertIn("ausgenommen", self.aus)

    def test_14_abmeldeziel_nur_https_und_global_ip(self):
        for u in ("http://x.test/a", "https://127.0.0.1/a", "https://[::1]/", "https://localhost/", "https://a:b@x.test/", "https://x.test:8443/"):
            with self.assertRaises(m.Stopp):
                m.abmelde_post(u)

    def test_15_ueberwachung(self):
        self.start()
        ab = (HEUTE - dt.timedelta(days=20)).isoformat()
        def e(n, d, st="abgemeldet"):
            return {"name": n, "domains": [d], "datum": ab, "status": st, "weg": "t", "beleg": "t"}
        (self.z / "n.json").write_text(json.dumps([
            e("Spaet", "spaet.test"), e("Frueh", "frueh.test"), e("Ruhig", "ruhig.test"), e("Laden", "demo-laden.test"),
            e("Offen", "offen.test", "offen"), e("Konto", "spotify.com"), e("Beleg", "beleg.test"),
        ]), encoding="utf-8")
        self.assertEqual(self.lauf("abmeldung-eintragen", "--datei", self.z / "n.json"), 0)
        U = "List-Unsubscribe: <https://x.test/u>\r\n"
        def dt_vor(tage): return dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=tage)
        self.s.neu("INBOX", mail("S <n@spaet.test>", "Werbung spät", 2, extra=U), internaldate=dt_vor(2))
        self.s.neu("INBOX", mail("F <n@frueh.test>", "Werbung früh", 15, extra=U), internaldate=dt_vor(15))
        self.s.neu("INBOX", mail("S <n@spaet.test>", "vor Abmeldung", 25, extra=U), internaldate=dt_vor(25))
        self.s.neu("INBOX", mail("R <n@ruhig.test>", "vor Abmeldung 21", 21, extra=U), internaldate=dt_vor(21))
        self.s.neu("Junk", mail("N <nl_at_news_demo-laden_test_sample1234_demo5678@privaterelay.appleid.com>", "Coupons", 3, extra=U, auth=""), internaldate=dt_vor(3))
        self.s.neu("INBOX", mail("Sp <no-reply@alerts.spotify.com>", "Anmeldung", 1), internaldate=dt_vor(1))
        self.s.neu("INBOX", mail("B <a@beleg.test>", "Ihre Bestellung", 1), internaldate=dt_vor(1))
        self.lauf("pruefen"); l = {x["betreff"]: x for x in self.liste()}
        self.assertTrue(l["Coupons"]["bereits_abgemeldet"])
        self.entscheide((l["Werbung spät"], "aussortieren", "newsletter"), (l["Werbung früh"], "aussortieren", "werbung"),
                       (l["Anmeldung"], "behalten", "konto"), (l["Ihre Bestellung"], "behalten", "bestellung"))
        self.lauf("verschieben", "--ausfuehren")
        self.assertEqual(self.lauf("abmeldungen"), 0, self.aus)
        b = {x["name"]: x for x in json.loads((self.z / "Abmeldebericht.json").read_text(encoding="utf-8"))["eintraege"]}
        self.assertEqual({k: v["stand"] for k, v in b.items()}, {
            "Spaet": "TROTZ ABMELDUNG WERBUNG",
            "Frueh": "Nachzügler innerhalb 14 Tagen",
            "Ruhig": "ruhig",
            "Laden": "neue Mail, noch zu prüfen",
            "Offen": "Abmeldung offen",
            "Konto": "ruhig",
            "Beleg": "ruhig",
        })
        self.assertEqual(b["Spaet"]["mails"][0]["ordner"], "Gefiltert")

    def test_16_parallellauf_gesperrt(self):
        self.start()
        with m.sperre(self.z):
            self.assertEqual(self.lauf("pruefen"), 1)
            self.assertIn("bereits aktiv", self.aus)

    def test_17_echtheit(self):
        import email, email.policy
        def h(x):
            return m.header_pruefung(email.message_from_bytes(x, policy=email.policy.default))
        self.assertEqual(h(mail("A <a@x.test>", "1"))["urteil"], "ok")
        self.assertEqual(h(mail("A <a@x.test>", "1", auth=""))["urteil"], "auffaellig")
        self.assertEqual(h(mail("A <a@x.test>", "1", auth="spf=pass smtp.mailfrom=a@x.test"))["urteil"], "ok")
        self.assertEqual(h(mail("A <a@x.test>", "1", auth="spf=softfail smtp.mailfrom=a@x.test"))["urteil"], "auffaellig")

    def test_18_proxy_tunnel(self):
        class P(socketserver.StreamRequestHandler):
            def handle(self):
                z = self.rfile.readline().decode()
                while self.rfile.readline().strip():
                    pass
                self.wfile.write(b"HTTP/1.1 200 OK\r\n\r\nGRUSS" if "erlaubt" in z else b"HTTP/1.1 403 Forbidden\r\n\r\n")
        s = socketserver.ThreadingTCPServer(("127.0.0.1", 0), P); s.daemon_threads = True
        threading.Thread(target=s.serve_forever, args=(0.01,), daemon=True).start(); self.addCleanup(s.server_close); self.addCleanup(s.shutdown)
        with mock.patch.dict(os.environ, {"https_proxy": f"http://127.0.0.1:{s.server_address[1]}"}):
            t = m._tunnel("erlaubt.test", 993, 5); self.assertEqual(t.makefile("rb").read(5), b"GRUSS"); t.close()
            with self.assertRaisesRegex(m.Stopp, "Direkte Netzwerkprotokolle"):
                m._tunnel("gesperrt.test", 993, 5)

    def test_19_kaputte_mail_bricht_nicht_ab(self):
        self.start()
        self.s.neu("INBOX", b"From: =?utf-8?q?=ff?= <\r\nSubject: \xff\xfe roh\r\nDate: Quatsch\r\nMessage-ID: <[kaputt\r\nContent-Type: text/plain; charset=gibtsnicht\r\n\r\nInhalt \xe4\r\n")
        self.s.neu("INBOX", b"nur muell"); self.s.neu("INBOX", mail("A <a@x.test>", "gut"))
        self.assertEqual(self.lauf("pruefen"), 0, self.aus); self.assertEqual(len(self.liste()), 3)
        self.assertIn("Inhalt", self.liste()[0]["text"]); self.assertEqual(self.liste()[0]["echtheit"]["urteil"], "auffaellig")

    def test_20_anhaenge_ablegen(self):
        self.start()
        self.s.neu("INBOX", mail("Shop <r@shop.test>", "Rechnung", anhang="Rechnung.pdf"))
        self.s.neu("INBOX", mail("Shop <r@shop.test>", "Kopie", anhang="Nochmal.pdf"))
        self.s.neu("INBOX", mail("Bank <a@bank.test>", "Phishing", anhang="x.pdf", auth="dmarc=fail"))
        self.s.neu("INBOX", mail("A <a@x.test>", "ohne"))
        self.lauf("pruefen"); self.entscheide(*[(e, "behalten", "rechnung") for e in self.liste()])
        self.lauf("anhaenge-offen"); self.assertIn("2 Mails", self.aus); self.assertNotIn("Phishing", self.aus)
        self.assertEqual(self.lauf("anhaenge", "--ordner", "INBOX", "--uid", 3), 1); self.assertIn("auffällig", self.aus)
        self.assertEqual(self.lauf("anhaenge", "--ordner", "INBOX", "--uid", 1), 0)
        e = json.loads(self.aus.split("\nHinweis")[0])[0]
        self.assertEqual(Path(e["datei"]).read_bytes(), b"%PDF-1.4")
        def fertig(**k):
            (self.z / "f.json").write_text(json.dumps([{"sha256": e["sha256"], "status": "abgelegt", "dropbox_pfad": "/Rechnungen/x.pdf", "size": 8, "content_hash": e["content_hash"], "dropbox_id": "id:abc123", **k}]), encoding="utf-8")
            return self.lauf("anhang-fertig", "--datei", self.z / "f.json")
        self.assertEqual(fertig(content_hash="0" * 64), 1); self.assertEqual(fertig(size=9), 1); self.assertEqual(fertig(status="nicht_noetig"), 1)
        self.assertTrue(Path(e["datei"]).exists())
        self.assertEqual(fertig(status="unklar", grund="Anbieter unklar"), 0); self.lauf("anhaenge-offen"); self.assertIn(f"wartet auf {m.NUTZER}", self.aus)
        self.assertEqual(fertig(), 0); self.assertFalse(Path(e["datei"]).exists()); self.lauf("anhaenge-offen"); self.assertIn("1 Mails", self.aus)
        self.lauf("anhaenge", "--ordner", "INBOX", "--uid", 2); self.assertIn("/Rechnungen/x.pdf", self.aus); self.lauf("anhaenge-offen"); self.assertIn("0 Mails", self.aus)
        self.assertEqual(len(self.s.ordner["INBOX"]["mails"]), 4)

    def test_21_anhang_liegt_schon_in_dropbox(self):
        self.start(); self.s.neu("INBOX", mail("Shop <r@shop.test>", "Rechnung", anhang="R.pdf"))
        self.lauf("pruefen"); self.entscheide((self.liste()[0], "behalten", "rechnung"))
        (self.z / "b.json").write_text(json.dumps({"has_more": False, "entries": [{"path_display": "/Alt/R.pdf", "size": 8, "content_hash": m.content_hash(b"%PDF-1.4")}, {".tag": "folder", "path_display": "/Ordner"}]}), encoding="utf-8")
        self.lauf("anhaenge", "--ordner", "INBOX", "--uid", 1, "--bestand", self.z / "b.json")
        self.assertIn("/Alt/R.pdf", self.aus); self.assertNotIn('"datei"', self.aus)
        self.lauf("anhaenge-offen"); self.assertIn("0 Mails", self.aus)

    def test_22_eingebettetes_bild_wird_geprueft(self):
        self.start()
        roh = mail("Shop <r@shop.test>", "Ticket-Bild", anhang="ticket.png").replace(b"application/pdf", b"image/png").replace(b"Content-Disposition: attachment", b"Content-ID: <1>\r\nContent-Disposition: inline")
        self.s.neu("INBOX", roh); self.lauf("pruefen"); self.entscheide((self.liste()[0], "behalten", "bestellung"))
        self.assertEqual(self.lauf("anhaenge", "--ordner", "INBOX", "--uid", 1), 0)
        erg = json.loads(self.aus.split("\nHinweis")[0])
        self.assertEqual(erg[0]["status"], "offen")
        self.assertTrue(erg[0]["eingebettet_cid"])
        self.lauf("anhaenge-offen"); self.assertIn("1 Mails", self.aus)

    # ---------- Neue Regressionstests für Etappe B (Funde 1-6, 8-12, 18) ----------
    def test_f01_kein_globales_expunge_bei_zweitem_client(self):
        def client2_hook(cmd, rest, srv, ordner_name, aktuell):
            if rest.startswith("UID MOVE") and ordner_name == "INBOX":
                aktuell["mails"][2][1].add("\\Deleted")
        self.vorbereitet(hook=client2_hook)
        self.s.neu("INBOX", mail("Fremd <f@x.test>", "Fremde Mail"))
        self.assertEqual(self.lauf("verschieben", "--ausfuehren"), 0, self.aus)
        self.assertEqual(set(self.s.ordner["INBOX"]["mails"]), {2})
        self.assertIn("\\Deleted", self.s.ordner["INBOX"]["mails"][2][1])
        self.assertFalse(any("EXPUNGE" in cmd for cmd in self.s.befehle))

    def test_f02_strenge_copyuid_und_uid_move(self):
        for opts in (dict(copyuid_senden=False), dict(falsche_copyuid_src=True)):
            self.vorbereitet(**opts)
            self.assertEqual(self.lauf("verschieben", "--ausfuehren"), 1)
            self.assertIn("COPYUID", self.aus)
            self.assertEqual(len(self.s.ordner["Gefiltert"]["mails"]), 1)
            self.assertNotIn("ziel_uid", next(iter(m.lade(self.z / "Verlauf.json", {}).values())))
        self.vorbereitet(move=True, uidplus=False)
        self.assertEqual(self.lauf("verschieben", "--ausfuehren"), 0)
        self.assertEqual(len(self.s.ordner["Gefiltert"]["mails"]), 1)

    def test_f03_deleted_und_flagged_vor_abschluss_pruefen(self):
        self.vorbereitet()
        self.s.ordner["INBOX"]["mails"][1][1].add("\\Deleted")
        self.assertEqual(self.lauf("verschieben", "--ausfuehren"), 0)
        self.assertIn("uebersprungen", self.aus)
        self.assertIn(1, self.s.ordner["INBOX"]["mails"])
        def spaet(cmd, rest, srv, name, aktuell):
            if rest.startswith("UID MOVE") and name == "INBOX":
                aktuell["mails"][1][1].add("\\Flagged")
        self.vorbereitet(kopiere_flags=True, hook=spaet)
        self.assertEqual(self.lauf("verschieben", "--ausfuehren"), 0, self.aus)
        self.assertIn("zurückgelegt", self.aus)
        self.assertEqual(len(self.s.ordner["INBOX"]["mails"]), 1)
        self.assertEqual(len(self.s.ordner["Gefiltert"]["mails"]), 0)

    def test_f04_gebundene_freigabe_gegen_uid_wechsel(self):
        # F4: Ändert sich UIDVALIDITY oder Mailhash zwischen Vorschau und --ausfuehren, muss Freigabe scheitern
        self.start()
        self.s.neu("INBOX", mail("Anbieter A <a@a.test>", "NL A", extra=self.OC, dkim_sign=True))
        with mock.patch.object(m, "abmelde_ziel_pruefen", return_value=(None, ["93.184.216.34"])):
            with mock.patch.object(m, "abmelde_post", return_value=(200, "")) as post:
                self.assertEqual(self.lauf("abmelden", "--ordner", "INBOX", "--uid", 1), 0)
                fid = self.freigabe_id()
                # Mail unter UID 1 wird durch Anbieter B ersetzt
                self.s.ordner["INBOX"]["val"] = 99
                self.s.ordner["INBOX"]["mails"][1][0] = mail("Anbieter B <b@b.test>", "NL B", extra=self.OC, dkim_sign=True)
                self.assertEqual(self.lauf("abmelden", "--ordner", "INBOX", "--uid", 1, "--ausfuehren", "--freigabe", fid), 1)
                post.assert_not_called()
                self.assertIn("Freigabe", self.aus)

    def test_f05_echtheit_fakes_und_apple_relay_beide_richtungen(self):
        import email, email.policy
        def h(x):
            return m.header_pruefung(email.message_from_bytes(x, policy=email.policy.default))

        # Spoofed Auth unterhalb fremder Received-Zeile -> auffällig
        spoof = (b"Received: from mx.icloud.com by mail.icloud.com\r\n"
                 b"Received: from attacker.evil by mx.attacker.evil\r\n"
                 b"Authentication-Results: attacker.evil; dmarc=pass header.from=bank.test\r\n"
                 b"From: Bank <s@bank.test>\r\nSubject: Test\r\n\r\nhi")
        self.assertEqual(h(spoof)["urteil"], "auffaellig")

        # pass vor fail -> fail gewinnt
        pass_vor_fail = mail("B <a@bank.test>", "x", auth="dmarc=pass header.from=bank.test; dmarc=fail header.from=bank.test")
        self.assertEqual(h(pass_vor_fail)["urteil"], "auffaellig")

        # dmarc = pass mit Leerzeichen -> ok
        leerzeichen = mail("B <a@shop.test>", "x", auth="dmarc = pass header.from = shop.test")
        self.assertEqual(h(leerzeichen)["urteil"], "ok")

        # Fremder SPF-pass für andere Domain -> auffällig
        fremd_spf = mail("B <a@bank.test>", "x", auth="spf=pass smtp.mailfrom=evil.test")
        self.assertEqual(h(fremd_spf)["urteil"], "auffaellig")

        # Abweichende Domain ohne Apple-Relay ist KEIN Apple-Relay und wird auffällig
        kein_relay = mail("B <a@bank.test>", "x", auth="dmarc=pass header.from=other.test")
        self.assertFalse(h(kein_relay)["ueber_apple_relay"])
        self.assertEqual(h(kein_relay)["urteil"], "auffaellig")

        # Apple-Relay Richtung 1: echte Mail über privaterelay.appleid.com mit belegter Auth -> ok + ueber_apple_relay=True
        relay_ok = mail("Shop <info_at_shop_test_abc12345@privaterelay.appleid.com>", "Angebot",
                        auth="dmarc=pass header.from=shop.test; dkim=pass header.d=shop.test; spf=pass smtp.mailfrom=privaterelay.appleid.com")
        r1 = h(relay_ok)
        self.assertTrue(r1["ueber_apple_relay"])
        self.assertEqual(r1["urteil"], "ok")

        # Apple-Relay Richtung 2: Mail an privaterelay.appleid.com mit dmarc=fail oder fehlender Auth -> auffällig
        relay_bad = mail("Shop <info_at_shop_test_abc12345@privaterelay.appleid.com>", "Fake", auth="dmarc=fail header.from=shop.test")
        self.assertEqual(h(relay_bad)["urteil"], "auffaellig")
        relay_none = mail("Shop <info_at_shop_test_abc12345@privaterelay.appleid.com>", "Unklar", auth="")
        self.assertEqual(h(relay_none)["urteil"], "auffaellig")

        # Abmeldung aus Junk und ohne DKIM auf List-Unsubscribe -> gesperrt
        self.start()
        self.s.neu("Junk", mail("Shop <news@shop.test>", "Spam", extra=self.OC, dkim_sign=True))
        self.s.neu("INBOX", mail("Shop <news@shop.test>", "Ohne DKIM", extra=self.OC, dkim_sign=False))
        self.assertEqual(self.lauf("abmelden", "--ordner", "Junk", "--uid", 1), 1)
        self.assertIn("Spamordner", self.aus)
        self.assertEqual(self.lauf("abmelden", "--ordner", "INBOX", "--uid", 1), 1)
        self.assertIn("DKIM", self.aus)

    def test_f06_junk_behalten_wird_erneut_gemeldet_und_retten(self):
        self.start()
        self.s.neu("Junk", mail("Amt <bescheid@amt.test>", "Wichtige Rechnung"))
        self.lauf("pruefen"); self.entscheide((self.liste()[0], "behalten", "rechnung"))
        # Beim nächsten Lauf weiterhin als junk_offen gemeldet!
        self.assertEqual(self.lauf("pruefen"), 0, self.aus)
        self.assertEqual(len(self.liste()), 1)
        self.assertTrue(self.liste()[0]["junk_offen"])
        self.assertIn("30-Tage", self.aus)
        # Retten nach INBOX mit Freigabe
        self.assertEqual(self.lauf("retten", "--uid", 1), 0)
        fid = self.freigabe_id()
        self.assertEqual(self.lauf("retten", "--uid", 1, "--ausfuehren", "--freigabe", fid), 0, self.aus)
        self.assertEqual(len(self.s.ordner["Junk"]["mails"]), 0)
        self.assertEqual(len(self.s.ordner["INBOX"]["mails"]), 1)
        self.lauf("pruefen"); self.assertEqual(self.liste(), [])

    def test_f08_einmalcodes_maskiert(self):
        self.start()
        self.s.neu("INBOX", mail("Login <no@x.test>", "Ihr Einmalcode 482910",
                                 text="Code: 991234 und Link https://x.test/auth?token=SECRET12345"))
        self.assertEqual(self.lauf("pruefen"), 0, self.aus)
        self.assertNotIn("482910", self.aus)
        self.assertNotIn("991234", self.aus)
        self.assertNotIn("SECRET12345", self.aus)
        pr = (self.z / "Pruefliste.json").read_text(encoding="utf-8")
        self.assertNotIn("482910", pr)
        self.assertNotIn("991234", pr)
        self.assertNotIn("SECRET12345", pr)

    def test_f09_lokale_dateisicherheit(self):
        self.start()
        long_name = "ä" * 80 + ".pdf"
        self.s.neu("INBOX", mail("Shop <r@shop.test>", "Rechnung", anhang="../../evil.pdf"))
        self.s.neu("INBOX", mail("Shop <r@shop.test>", "Lang", anhang=long_name))
        self.lauf("pruefen"); self.entscheide(*[(e, "behalten", "rechnung") for e in self.liste()])
        # Symlink im Zielordner wird abgelehnt
        anh = self.z / "anhaenge"; anh.mkdir()
        target = self.z / "fremd.txt"; target.write_text("UNVERAENDERT", encoding="utf-8")
        h2 = m.sha(b"%PDF-1.4")
        (anh / h2[:16]).mkdir()
        (anh / h2[:16] / "evil.pdf").symlink_to(target)
        # Symlink im Zielordner muss abgelehnt werden und target bleibt unberührt
        self.assertEqual(self.lauf("anhaenge", "--ordner", "INBOX", "--uid", 1), 1)
        self.assertIn("Symlink", self.aus)
        self.assertEqual(target.read_text(encoding="utf-8"), "UNVERAENDERT")
        (anh / h2[:16] / "evil.pdf").unlink()
        self.assertEqual(self.lauf("anhaenge", "--ordner", "INBOX", "--uid", 1), 0)
        # Fremddatei im Arbeitsunterordner bleibt bei anhang-fertig erhalten
        e = json.loads(self.aus.split("\nHinweis")[0])[0]
        fremd_im_dir = Path(e["datei"]).parent / "fremd_behalten.txt"
        fremd_im_dir.write_text("BLEIBT", encoding="utf-8")
        (self.z / "f.json").write_text(json.dumps([{"sha256": e["sha256"], "status": "nicht_noetig", "grund": "Test"}]), encoding="utf-8")
        self.assertEqual(self.lauf("anhang-fertig", "--datei", self.z / "f.json"), 0)
        self.assertTrue(fremd_im_dir.exists())
        self.assertFalse(Path(e["datei"]).exists())
        # Byte-Länge <= 120
        dn = m.dateiname(type("T", (), {"get_filename": lambda self: long_name})())
        self.assertLessEqual(len(dn.encode("utf-8")), 120)

    def test_f10_abbruch_und_wiederholung_nie_verlust_nie_dublette(self):
        for abbruch in ("move_vor", "move_nach"):
            with self.subTest(abbruch=abbruch):
                self.vorbereitet(abbruch_bei=abbruch)
                self.s.neu("INBOX", mail("Fremd <f@x.test>", "Bleibt da"))
                # Der Folgelauf klärt den Abbruch nur lesend. Fand der MOVE nicht statt, folgt er im Lauf danach.
                for nr, (code, moves) in enumerate(((1, 1), (0, 1), (0, 2 if abbruch == "move_vor" else 1))):
                    self.assertEqual(self.lauf("verschieben", "--ausfuehren"), code, self.aus)
                    if nr == 1:
                        self.assertIn("hat nicht stattgefunden" if abbruch == "move_vor" else "im Ziel bestätigt", self.aus)
                        self.assertEqual(self.lauf("update-bereit"), 0, self.aus)
                    self.assertIn(2, self.s.ordner["INBOX"]["mails"])
                    self.assertEqual(sum(b"Rabatt" in x[0] for box in self.s.ordner.values()
                                         for x in box["mails"].values()), 1)
                    self.assertEqual(sum(b.startswith("UID MOVE") for b in self.s.befehle), moves)
                self.assertEqual(len(self.s.ordner["Gefiltert"]["mails"]), 1)

    def test_abbruch_bleibt_gesperrt_wenn_lesen_ihn_nicht_klaert(self):
        def verschwunden(s, roh):
            s.ordner["Gefiltert"]["mails"].clear()

        def doppelt(s, roh):
            s.neu("Gefiltert", roh)

        def in_beiden(s, roh):
            s.ordner["INBOX"]["mails"][1] = s.ordner["Gefiltert"]["mails"][1]

        def markiert(s, roh):
            s.ordner["Gefiltert"]["mails"][1][1].add("\\Flagged")

        def ohne_stand(s, roh):  # Abbruch noch unter Release 12
            v = m.lade(self.z / "Verlauf.json", {})
            for e in v.values():
                e.pop("ziel_stand_uid", None)
            m.schreibe(self.z / "Verlauf.json", v)
        for fall in (verschwunden, doppelt, in_beiden, markiert, ohne_stand):
            with self.subTest(fall.__name__):
                self.vorbereitet(abbruch_bei="move_nach")
                roh = self.s.ordner["INBOX"]["mails"][1][0]
                self.assertEqual(self.lauf("verschieben", "--ausfuehren"), 1)
                fall(self.s, roh)
                for _ in range(2):
                    self.assertEqual(self.lauf("verschieben", "--ausfuehren"), 1, self.aus)
                    self.assertIn("Transfer unklar", self.aus)
                self.assertEqual(sum(b.startswith("UID MOVE") for b in self.s.befehle), 1)
                self.assertEqual(self.lauf("update-bereit"), 1)

    def test_verspaeteter_move_wird_erkannt(self):
        # Der Server nimmt den MOVE an, die Verbindung reißt, ausgeführt wird er erst nach der Klärung.
        for alte_kopie in (False, True):
            with self.subTest(alte_kopie=alte_kopie):
                self.vorbereitet(abbruch_bei="move_vor")
                roh = self.s.ordner["INBOX"]["mails"][1][0]
                if alte_kopie:
                    self.s.neu("Gefiltert", roh)
                self.assertEqual(self.lauf("verschieben", "--ausfuehren"), 1)
                self.assertEqual(self.lauf("verschieben", "--ausfuehren"), 0, self.aus)
                self.assertIn("nicht stattgefunden", self.aus)
                self.s.ordner["INBOX"]["mails"].clear()
                self.s.neu("Gefiltert", roh)
                self.assertEqual(self.lauf("verschieben", "--ausfuehren"), 0, self.aus)
                v, = json.loads((self.z / "Verlauf.json").read_text(encoding="utf-8")).values()
                self.assertEqual((v["status"], v["ziel_ordner"], v["ziel_uid"]), ("verschoben", "Gefiltert", 1 + alte_kopie))
                self.assertNotIn("move_versucht", v)
                self.assertEqual(sum(b.startswith("UID MOVE") for b in self.s.befehle), 1)

    def test_alte_kopie_im_ziel_belegt_keinen_verspaeteten_move(self):
        self.vorbereitet(abbruch_bei="move_vor")
        self.s.neu("Gefiltert", self.s.ordner["INBOX"]["mails"][1][0])
        for code in (1, 0):
            self.assertEqual(self.lauf("verschieben", "--ausfuehren"), code, self.aus)
        self.s.ordner["INBOX"]["mails"].clear()  # vom Nutzer gelöscht
        self.lauf("verschieben", "--ausfuehren")
        v, = json.loads((self.z / "Verlauf.json").read_text(encoding="utf-8")).values()
        self.assertEqual(v["status"], "uebersprungen")
        self.assertNotIn("ziel_uid", v)

    def klaeren(self, code, *mehr):
        """klaeren darf auf dem Server nur lesen."""
        ab = len(self.s.befehle)
        self.assertEqual(self.lauf("klaeren", *mehr), code, self.aus)
        for b in self.s.befehle[ab:]:
            self.assertNotRegex(b, r"^(UID (MOVE|COPY|STORE|EXPUNGE)|SELECT|APPEND|CREATE|DELETE|RENAME|EXPUNGE|CLOSE)")
        return self.aus

    def verlauf_eins(self):
        v, = json.loads((self.z / "Verlauf.json").read_text(encoding="utf-8")).items()
        return v

    def test_klaeren_ohne_offenen_vorgang(self):
        self.vorbereitet()
        self.assertIn("Nichts zu klären", self.klaeren(0))
        for mehr in (("--vorgang", "x"), ("--als", "erledigt"), ("--vorgang", "x", "--als", "erledigt")):
            self.klaeren(1, *mehr)
        self.assertEqual(self.verlauf_eins()[1]["status"], "offen")

    def test_klaeren_eindeutige_transfers(self):
        for abbruch, status in (("move_vor", "offen"), ("move_nach", "verschoben")):
            with self.subTest(abbruch):
                self.vorbereitet(abbruch_bei=abbruch)
                self.assertEqual(self.lauf("verschieben", "--ausfuehren"), 1)
                self.assertIn("Mit klaeren", self.aus)
                self.klaeren(0)
                k, v = self.verlauf_eins()
                self.assertEqual(v["status"], status)
                self.assertEqual("move_versucht" in v, status == "offen")
                self.assertFalse({"transfer", "ziel_stand_uid", "ziel_stand_val"} & set(v))
                self.assertEqual(self.lauf("update-bereit"), 0, self.aus)
                self.assertEqual(self.lauf("verschieben", "--ausfuehren"), 0, self.aus)
                self.assertEqual(len(self.s.ordner["Gefiltert"]["mails"]), 1)

    def test_klaeren_nach_angabe_des_nutzers(self):
        def widerspruch(s, roh, v):
            v["transfer"]["copyuid_widerspruch"] = True

        def ohne_stand(s, roh, v):  # Abbruch unter Release 12
            del v["ziel_stand_uid"], v["ziel_stand_val"]

        def doppelt(s, roh, v):
            s.neu("Gefiltert", roh)

        def in_beiden(s, roh, v):
            s.ordner["INBOX"]["mails"][1] = s.ordner["Gefiltert"]["mails"][1]

        def verschwunden(s, roh, v):
            s.ordner["Gefiltert"]["mails"].clear()

        def fremder_nachweis(s, roh, v):
            v["transfer"] = {"phase": "kopiert"}

        def ohne_nachweis(s, roh, v):
            del v["transfer"]
        faelle = ((widerspruch, "angekommen", "nicht_bewegt", "verschoben"), (ohne_stand, "angekommen", "nicht_bewegt", "verschoben"),
                  (doppelt, "angekommen", "nicht_bewegt", "verschoben"), (in_beiden, "nicht_bewegt", "angekommen", "offen"),
                  (verschwunden, "erledigt", "angekommen", "uebersprungen"), (fremder_nachweis, "erledigt", "angekommen", "uebersprungen"),
                  (ohne_nachweis, "erledigt", "nicht_bewegt", "uebersprungen"))
        for fall, richtig, falsch, status in faelle:
            with self.subTest(fall.__name__):
                self.vorbereitet(abbruch_bei="move_nach")
                roh = self.s.ordner["INBOX"]["mails"][1][0]
                self.assertEqual(self.lauf("verschieben", "--ausfuehren"), 1)
                k, v = self.verlauf_eins()
                fall(self.s, roh, v)
                m.schreibe(self.z / "Verlauf.json", {k: v})
                self.assertIn("Den Nutzer fragen", self.klaeren(1))
                self.assertIn(k, self.aus)
                self.assertIn(richtig, self.aus)
                self.assertIn("widerspricht", self.klaeren(1, "--vorgang", k, "--als", falsch))
                self.assertEqual(self.verlauf_eins(), (k, v))
                self.klaeren(0, "--vorgang", k, "--als", richtig)
                neu = self.verlauf_eins()[1]
                self.assertEqual((neu["status"], neu["klaerung"]["als"]), (status, richtig))
                self.assertEqual("ziel_uid" in neu, richtig == "angekommen")
                self.assertEqual(self.lauf("update-bereit"), 0, self.aus)
                self.assertEqual(sum(b.startswith("UID MOVE") for b in self.s.befehle), 1)

    def test_klaeren_fremdes_konto_bleibt_gesperrt(self):
        self.vorbereitet(abbruch_bei="move_nach")
        self.lauf("verschieben", "--ausfuehren")
        k, v = self.verlauf_eins()
        v["konto_hash"] = "0" * 64
        m.schreibe(self.z / "Verlauf.json", {k: v})
        self.assertIn("anderen Konto", self.klaeren(1, "--vorgang", k, "--als", "angekommen"))
        self.assertEqual(self.verlauf_eins(), (k, v))

    def test_klaeren_quelle_nicht_lesbar(self):
        self.vorbereitet(abbruch_bei="move_nach")
        self.lauf("verschieben", "--ausfuehren")
        k, _ = self.verlauf_eins()
        original = m.hole_detail

        def kaputt(c, uid, **kw):
            if c.quelle:
                raise m.MailUnlesbar("NO")
            return original(c, uid, **kw)
        oeffne = m.oeffne

        def merke(c, o, name, **kw):
            c.quelle = name == "INBOX"
            return oeffne(c, o, name, **kw)
        with mock.patch.object(m, "hole_detail", kaputt), mock.patch.object(m, "oeffne", merke):
            self.assertIn("liefert die Mail nicht", self.klaeren(1))
            self.klaeren(0, "--vorgang", k, "--als", "erledigt")
        self.assertEqual(self.verlauf_eins()[1]["status"], "uebersprungen")

    def test_klaeren_rettung_und_rueckholung(self):
        for aktion, quelle in (("retten", "Junk"), ("zurueckholen", "Gefiltert")):
            for abbruch in ("move_vor", "move_nach"):
                with self.subTest(aktion=aktion, abbruch=abbruch):
                    self.start()
                    self.s.neu("INBOX", mail("Fremd <f@x.test>", "Bleibt da"))
                    self.s.neu(quelle, mail("Amt <a@amt.test>", "Wichtig"))
                    self.assertEqual(self.lauf(aktion, "--uid", 1), 0, self.aus)
                    fid = self.freigabe_id()
                    self.s.abbruch_bei = abbruch
                    self.assertEqual(self.lauf(aktion, "--uid", 1, "--ausfuehren", "--freigabe", fid), 1)
                    self.assertIn("Mit klaeren", self.aus)
                    self.assertEqual(self.lauf("update-bereit"), 1)
                    self.assertEqual(self.lauf(aktion, "--uid", 1), 1)
                    self.assertIn("Erst klaeren", self.aus)
                    self.klaeren(0)
                    self.assertEqual(self.lauf("update-bereit"), 0, self.aus)
                    if abbruch == "move_nach":
                        v = self.verlauf_eins()[1]
                        self.assertEqual((v["status"], v["ordner"], v["uid"], v["entscheidung"]),
                                         ("gerettet" if aktion == "retten" else "zurueckgeholt", "INBOX", 2, "behalten"))
                        self.assertEqual(json.loads((self.z / "Freigaben.json").read_text(encoding="utf-8")), {})
                    else:
                        self.assertEqual(self.lauf(aktion, "--uid", 1), 0, self.aus)
                        self.assertEqual(self.lauf(aktion, "--uid", 1, "--ausfuehren", "--freigabe", self.freigabe_id()), 0, self.aus)
                    self.assertEqual(len(self.s.ordner["INBOX"]["mails"]), 2)

    def verspaetete_rettung(self, aktion, quelle, vorher=None):
        """Abbruch, klaeren sagt nicht bewegt."""
        self.start()
        self.s.neu("INBOX", vorher or mail("Fremd <f@x.test>", "Bleibt da"))
        self.s.neu(quelle, mail("Amt <a@amt.test>", "Wichtig"))
        self.lauf(aktion, "--uid", 1)
        self.s.abbruch_bei = "move_vor"
        self.lauf(aktion, "--uid", 1, "--ausfuehren", "--freigabe", self.freigabe_id())
        self.klaeren(0)
        self.assertIn("nicht bewegt", self.aus)

    def test_verspaetete_rettung_und_rueckholung_wird_verbucht(self):
        for aktion, quelle, status in (("retten", "Junk", "gerettet"), ("zurueckholen", "Gefiltert", "zurueckgeholt")):
            for weg in ("pruefen", "klaeren", "nochmal", "neuer_probelauf", "verworfen"):
                with self.subTest(aktion=aktion, weg=weg):
                    self.verspaetete_rettung(aktion, quelle)
                    self.assertIn("Nichts zu klären", self.klaeren(0))
                    if weg in ("neuer_probelauf", "verworfen"):
                        self.assertEqual(self.lauf(aktion, "--uid", 1), 0, self.aus)
                        if weg == "verworfen":
                            self.assertEqual(self.lauf("freigabe-verwerfen", "--freigabe", self.freigabe_id()), 0, self.aus)
                    # Der Server führt den MOVE erst jetzt aus.
                    self.s.neu("INBOX", self.s.ordner[quelle]["mails"].pop(1)[0])
                    if weg == "nochmal":
                        self.assertEqual(self.lauf(aktion, "--uid", 1), 1)
                    elif weg == "klaeren":
                        self.klaeren(0)
                    else:
                        self.assertEqual(self.lauf("pruefen"), 0, self.aus)
                        self.assertEqual([e["betreff"] for e in self.liste()], ["Bleibt da"])
                    self.assertIn("verspätet", self.aus)
                    v, = (v for v in json.loads((self.z / "Verlauf.json").read_text(encoding="utf-8")).values() if v.get("betreff") == "Wichtig")
                    self.assertEqual((v["status"], v["ordner"], v["uid"], v["entscheidung"]), (status, "INBOX", 2, "behalten"))
                    self.assertEqual(json.loads((self.z / "Freigaben.json").read_text(encoding="utf-8")), {})
                    self.assertEqual(sum(b.startswith("UID MOVE") for b in self.s.befehle), 1)

    def test_verspaetete_rettung_nur_mit_beleg_und_frist(self):
        # Vom Nutzer gelöscht, nur eine andere neue Mail in der INBOX: nichts verbuchen.
        self.verspaetete_rettung("retten", "Junk")
        roh = self.s.ordner["Junk"]["mails"].pop(1)[0]
        self.s.neu("INBOX", mail("Neu <n@x.test>", "Andere"))
        self.assertEqual(self.lauf("pruefen"), 0, self.aus)
        self.assertNotIn("verspätet", self.aus)
        # Zwei gleiche neue Mails sind nicht eindeutig.
        doppelt = self.s.neu("INBOX", roh), self.s.neu("INBOX", roh)
        self.assertEqual(self.lauf("pruefen"), 0, self.aus)
        self.assertNotIn("verspätet", self.aus)
        del self.s.ordner["INBOX"]["mails"][doppelt[1]]
        # Nach sieben Tagen wird nicht mehr nachgesehen.
        reg = json.loads((self.z / "Freigaben.json").read_text(encoding="utf-8"))
        for f in reg.values():
            f["move_versucht"]["zeit_utc"] = "2020-01-01T00:00:00+00:00"
        m.schreibe(self.z / "Freigaben.json", reg)
        self.assertIn("Nichts zu klären", self.klaeren(0))

    def test_alte_gleiche_mail_belegt_keine_verspaetete_rettung(self):
        self.verspaetete_rettung("retten", "Junk", vorher=mail("Amt <a@amt.test>", "Wichtig"))
        self.assertEqual(*(self.s.ordner[o]["mails"][1][0] for o in ("INBOX", "Junk")))
        self.s.ordner["Junk"]["mails"].clear()
        self.assertEqual(self.lauf("pruefen"), 0, self.aus)
        self.assertNotIn("verspätet", self.aus)
        self.assertEqual(len(self.liste()), 1)

    def test_verspaetete_rettung_liest_begrenzt(self):
        # Viel neue Post darf pruefen nicht aufhalten: höchstens RETTUNG_LESEN unbekannte Mails, bekannte gar nicht.
        self.verspaetete_rettung("retten", "Junk")
        self.s.ordner["Junk"]["mails"].clear()
        for i in range(6):
            self.s.neu("INBOX", mail("Neu <n@x.test>", f"Neu {i}"))

        def gelesen():
            ab = len(self.s.befehle)
            with mock.patch.object(m, "RETTUNG_LESEN", 4):
                self.klaeren(0)
            return sum(b.startswith("UID FETCH") and "BODY.PEEK[]" in b for b in self.s.befehle[ab:])
        self.assertEqual(gelesen(), 4)
        self.assertEqual(self.lauf("pruefen"), 0, self.aus)
        self.assertEqual(gelesen(), 0)

    def test_verspaetete_rettung_hinter_viel_neuer_post_steht_nie_als_neu_in_der_liste(self):
        # Beim ersten Nachsehen nicht gefunden: zu viel neue Post, oder der Server führt den MOVE erst im Lauf aus.
        for aktion, quelle, status in (("retten", "Junk", "gerettet"), ("zurueckholen", "Gefiltert", "zurueckgeholt")):
            for frist in (False, True):
                with self.subTest(aktion=aktion, frist=frist):
                    self.verspaetete_rettung(aktion, quelle)
                    for i in range(6):
                        self.s.neu("INBOX", mail("Neu <n@x.test>", f"Neu {i}"))
                    self.s.neu("INBOX", self.s.ordner[quelle]["mails"].pop(1)[0])
                    echt, gelesen = m._pruefe_frist, []

                    def pruefe_frist(c):
                        gelesen.append(1)
                        if frist and len(gelesen) > 5:  # Drei älteste und zwei neueste sind gelesen, auch die späte.
                            raise m.LaufzeitAbgelaufen("Testfrist")
                        return echt(c)
                    with mock.patch.object(m, "RETTUNG_LESEN", 4), mock.patch.object(m, "_pruefe_frist", pruefe_frist):
                        self.assertEqual(self.lauf("pruefen", "--max", 6 if frist else 40), 0, self.aus)
                    index = json.loads((self.z / "UidIndex.json").read_text(encoding="utf-8"))
                    self.assertIn(8, [int(k.split("|")[2]) for k in index if k.startswith("INBOX|")])
                    self.assertNotIn("Wichtig", [e["betreff"] for e in self.liste()])
                    self.assertEqual("verspätet" in self.aus, not frist)
                    self.assertEqual(self.lauf("pruefen"), 0, self.aus)
                    self.assertEqual("verspätet" in self.aus, frist)
                    self.assertNotIn("Wichtig", [e["betreff"] for e in self.liste()])
                    self.assertEqual(len(self.liste()), 7)
                    v, = json.loads((self.z / "Verlauf.json").read_text(encoding="utf-8")).values()
                    self.assertEqual((v["betreff"], v["status"], v["ordner"], v["uid"]), ("Wichtig", status, "INBOX", 8))
                    self.assertEqual(json.loads((self.z / "Freigaben.json").read_text(encoding="utf-8")), {})

    def test_verspaeteter_move_nach_unvollstaendigem_vergleich(self):
        with mock.patch.object(m, "MAX_KLAER_LESEN", 5):
            self.vorbereitet(abbruch_bei="move_vor")
            roh = self.s.ordner["INBOX"]["mails"][1][0]
            self.s.neu("Gefiltert", roh)  # ältere gleiche Mail
            for i in range(8):
                self.s.neu("Gefiltert", mail("x@x.test", f"Füllung {i}"))
            self.lauf("verschieben", "--ausfuehren")
            k, v = self.verlauf_eins()
            del v["ziel_stand_uid"], v["ziel_stand_val"]  # Abbruch unter Release 12
            m.schreibe(self.z / "Verlauf.json", {k: v})
            self.assertIn("neuesten 5", self.klaeren(1))
            self.klaeren(0, "--vorgang", k, "--als", "nicht_bewegt")
            self.s.ordner["INBOX"]["mails"].clear()
            self.s.neu("Gefiltert", roh)
            self.assertEqual(self.lauf("verschieben", "--ausfuehren"), 0, self.aus)
            v = self.verlauf_eins()[1]
            self.assertEqual((v["status"], v["ziel_uid"]), ("verschoben", 10))

    def test_klaeren_rettung_nach_angabe_des_nutzers(self):
        for als, status in (("angekommen", None), ("erledigt", "erledigt")):
            with self.subTest(als):
                self.start()
                self.s.neu("Junk", mail("Amt <a@amt.test>", "Wichtig"))
                self.lauf("retten", "--uid", 1)
                fid = self.freigabe_id()
                self.s.abbruch_bei = "move_nach"
                self.lauf("retten", "--uid", 1, "--ausfuehren", "--freigabe", fid)
                reg = json.loads((self.z / "Freigaben.json").read_text(encoding="utf-8"))
                del reg[fid]["ziel_stand_uid"], reg[fid]["ziel_stand_val"]  # Abbruch unter Release 12
                m.schreibe(self.z / "Freigaben.json", reg)
                self.klaeren(1)
                self.assertIn("widerspricht", self.klaeren(1, "--vorgang", fid, "--als", "nicht_bewegt"))
                self.klaeren(0, "--vorgang", fid, "--als", als)
                self.assertEqual((json.loads((self.z / "Freigaben.json").read_text(encoding="utf-8")).get(fid) or {}).get("status"), status)
                self.assertEqual(self.lauf("update-bereit"), 0, self.aus)

    def test_f11_bytegleiche_mails_und_gemischtes_fetch(self):
        # Zwei bytegleiche Mails + unaufgefordertes FETCH einer anderen UID mit \Flagged
        roh = mail("Shop <news@shop.test>", "Kopie-Newsletter")
        self.start(gemischtes_fetch=b"* 99 FETCH (UID 99 FLAGS (\\Flagged))")
        self.s.neu("INBOX", roh)
        self.s.neu("INBOX", roh)
        self.assertEqual(self.lauf("pruefen"), 0, self.aus)
        l = self.liste()
        self.assertEqual(len(l), 2)
        self.assertFalse(l[0]["markiert"])  # fremde UID 99 Flags dürfen nicht durchschlagen
        # Erste behalten, zweite aussortieren -> kollidieren nicht
        self.assertEqual(self.entscheide((l[0], "behalten", "info" if False else "vorgang"), (l[1], "aussortieren", "werbung")), 0)
        self.assertEqual(self.lauf("verschieben", "--ausfuehren"), 0, self.aus)
        self.assertEqual(len(self.s.ordner["INBOX"]["mails"]), 1)
        self.assertEqual(len(self.s.ordner["Gefiltert"]["mails"]), 1)

    def test_f12_abmeldeziel_interne_dns_ip_blockiert(self):
        with mock.patch("socket.getaddrinfo", return_value=[(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", 443))]):
            with self.assertRaises(m.Stopp):
                m.abmelde_post("https://evil.example/unsub")
        with mock.patch("socket.getaddrinfo", return_value=[(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("10.0.0.5", 443))]):
            with self.assertRaises(m.Stopp):
                m.abmelde_post("https://internal.example/unsub")

    def test_f18_testserver_nur_mit_testmodus_und_kein_debug(self):
        self.start()
        with mock.patch.dict(os.environ, {"ICLOUD_MAIL_TESTMODUS": "0"}):
            self.assertEqual(self.lauf("verbindung"), 1)
            self.assertIn("Testserver im Normalbetrieb gesperrt", self.aus)
        m.imaplib.Debug = 4
        self.assertEqual(self.lauf("verbindung"), 0)
        self.assertEqual(m.imaplib.Debug, 0)



    # ---------- Neue Regressionstests für Etappe C (Funde 13-17, 25, 29) ----------
    def test_f13_ueberwachung_public_suffix_mid_alias_und_verwandt(self):
        # F13a: co.uk darf keine fremden Domains als verwandt verknüpfen
        self.assertNotEqual(m.stamm("shop.co.uk"), m.stamm("other.co.uk"))
        self.start()
        ab = (HEUTE - dt.timedelta(days=20)).isoformat()
        (self.z / "a.json").write_text(json.dumps([
            {"name": "UKShop", "domains": ["ukshop.co.uk"], "alias_domains": ["mail.ukbrand.test"],
             "list_ids": ["nl.ukshop.co.uk"], "datum": ab, "status": "abgemeldet", "weg": "t", "beleg": "t"},
            {"name": "Anbieter", "domains": ["anbieter.test"], "datum": ab, "status": "abgemeldet", "weg": "t", "beleg": "t"},
        ]), encoding="utf-8")
        self.assertEqual(self.lauf("abmeldung-eintragen", "--datei", self.z / "a.json"), 0)
        # Fremder co.uk-Shop darf NICHT zugeordnet werden
        self.s.neu("INBOX", mail("Fremd <news@fremd.co.uk>", "UK Werbung", 2))
        # Verwandte Unterdomain ohne List-Unsubscribe muss "zu_pruefen" bleiben (nicht pauschal keine_werbung!)
        self.s.neu("INBOX", mail("Sub <info@sub.anbieter.test>", "Info ohne Listenkopf", 2))
        # Neue Hauptdomain per alias_domains / List-ID erkannt
        self.s.neu("INBOX", mail("Brand <news@mail.ukbrand.test>", "Alias-Werbung", 2, extra="List-ID: <nl.ukshop.co.uk>\r\n"))
        # Gleiche Message-ID bei zwei Mails: zuerst Rechnung, dann Werbung -> erste darf nicht überschrieben werden
        self.s.neu("INBOX", mail("Anbieter <rechnung@anbieter.test>", "Rechnung", 5, mid="gleiche-mid"))
        self.s.neu("INBOX", mail("Anbieter <news@anbieter.test>", "Werbung danach", 1, mid="gleiche-mid"))
        self.lauf("pruefen"); l = {x["betreff"]: x for x in self.liste()}
        self.entscheide((l["Rechnung"], "behalten", "rechnung"), (l["Werbung danach"], "aussortieren", "werbung"))
        self.assertEqual(self.lauf("abmeldungen"), 0, self.aus)
        b = {x["name"]: x for x in json.loads((self.z / "Abmeldebericht.json").read_text(encoding="utf-8"))["eintraege"]}
        self.assertEqual(b["UKShop"]["stand"], "neue Mail, noch zu prüfen")
        self.assertEqual(b["Anbieter"]["stand"], "TROTZ ABMELDUNG WERBUNG")
        # Rechnung mit gleicher Message-ID darf nicht als Werbung im Bericht stehen, aber sub.anbieter.test schon als zu_pruefen
        betreffs = [x["betreff"] for x in b["Anbieter"]["mails"]]
        self.assertNotIn("Rechnung", betreffs)
        self.assertIn("Info ohne Listenkopf", betreffs)
        self.assertIn("Werbung danach", betreffs)

    def test_f14_internaldate_berlin_und_fehlende_ordner(self):
        # F14: 00:20 Uhr Berliner Zeit am 15. Tag (23:20 UTC am Vortag) muss als Tag 15 (> 14) zählen
        self.start()
        del self.s.ordner["Deleted Messages"]  # fehlender überwachter Ordner muss gemeldet werden
        ab_datum = dt.date(2026, 12, 1)
        (self.z / "a.json").write_text(json.dumps([
            {"name": "SpaetBerlin", "domains": ["berlin.test"], "datum": ab_datum.isoformat(),
             "status": "abgemeldet", "weg": "t", "beleg": "t"},
        ]), encoding="utf-8")
        self.lauf("abmeldung-eintragen", "--datei", self.z / "a.json")
        # 15.12.2026 23:20 UTC == 16.12.2026 00:20 Europe/Berlin -> 15 Tage nach 01.12.2026!
        utc_ts = dt.datetime(2026, 12, 15, 23, 20, tzinfo=dt.timezone.utc)
        raw_m = mail("B <n@berlin.test>", "Mitternacht Berlin", tage=0, extra="List-Unsubscribe: <https://berlin.test/u>\r\n")
        self.s.neu("INBOX", raw_m, internaldate=utc_ts)
        self.lauf("pruefen"); self.entscheide((self.liste()[0], "aussortieren", "werbung"))
        self.assertEqual(self.lauf("abmeldungen"), 0, self.aus)
        rep = json.loads((self.z / "Abmeldebericht.json").read_text(encoding="utf-8"))
        self.assertIn("Deleted Messages", rep["fehlende_ordner"])
        self.assertEqual(rep["eintraege"][0]["stand"], "TROTZ ABMELDUNG WERBUNG")
        self.assertEqual(rep["eintraege"][0]["mails"][0]["tage_danach"], 15)

    def test_f15_anhaenge_schutz_uid_wechsel_und_nachbewertung(self):
        # F15: lesen --anhaenge & anhaenge verweigern gesperrte/falsche UID; retten/zurueckholen bewertet Anhänge neu
        self.start()
        self.s.neu("INBOX", mail("Bank <a@bank.test>", "Phishing", anhang="evil.pdf", auth="dmarc=fail"))
        self.s.neu("Junk", mail("Amt <r@amt.test>", "Bescheid", anhang="bescheid.pdf"))
        self.lauf("pruefen"); l = {x["betreff"]: x for x in self.liste()}
        self.entscheide((l["Phishing"], "behalten", "sicherheit"), (l["Bescheid"], "aussortieren", "sonstiges"))
        # lesen --anhaenge auf auffällige Mail blockiert
        self.assertEqual(self.lauf("lesen", "--ordner", "INBOX", "--uid", 1, "--anhaenge", self.z / "out"), 1)
        # Retten aus Junk in INBOX mit Freigabe -> muss anhaenge_status="offen" setzen
        self.assertEqual(self.lauf("retten", "--uid", 1), 0)
        fid = self.freigabe_id()
        self.assertEqual(self.lauf("retten", "--uid", 1, "--ausfuehren", "--freigabe", fid), 0, self.aus)
        self.lauf("anhaenge-offen"); self.assertIn("Bescheid", self.aus)
        # UID-Wechsel / Fremdmail unter UID 1 in INBOX wird abgelehnt
        self.s.ordner["INBOX"]["mails"][1][0] = mail("Andere <x@x.test>", "Andere Mail", anhang="fremd.pdf")
        self.assertEqual(self.lauf("anhaenge", "--ordner", "INBOX", "--uid", 1), 1)

    def test_korrigieren_nach_uidvalidity_wechsel_trifft_keine_andere_mail(self):
        # Prüfbericht 01: A geprüft und behalten, dann neue UIDVALIDITY und unter UID 1 liegt B.
        self.start()
        self.s.neu("INBOX", mail("Shop <a@shop.test>", "Rechnung A", extra="List-Unsubscribe: <https://shop.test/u>\r\n"))
        self.lauf("pruefen"); a = self.liste()[0]
        self.entscheide((a, "behalten", "rechnung"))
        b = mail("Shop <b@shop.test>", "Angebot B", tage=1)
        self.s.ordner["INBOX"].update(val=2, next=2, mails={1: [b, set(), dt.datetime.now(dt.timezone.utc), 5]})
        self.assertEqual(self.lauf("korrigieren", "--ordner", "INBOX", "--uid", 1, "--entscheidung", "aussortieren",
                                   "--art", "werbung", "--grund", "A", "--sha256", a["sha256"]), 1)
        self.assertIn("andere Mail als erwartet", self.aus)
        # Ohne --sha256 nimmt korrigieren keine Korrektur an (Prüfbericht Release 6, M1).
        with self.assertRaises(SystemExit) as fehler, contextlib.redirect_stderr(io.StringIO()):
            m.main(["--zustand", str(self.z), "korrigieren", "--ordner", "INBOX", "--uid", "1",
                    "--entscheidung", "aussortieren", "--art", "werbung", "--grund", "A"])
        self.assertEqual(fehler.exception.code, 2)
        # Auch wenn die neue Mail unter UID 1 inzwischen selbst entschieden ist (M1).
        self.lauf("pruefen"); b_e = self.liste()[0]
        self.entscheide((b_e, "behalten", "info"))
        self.assertEqual(self.lauf("korrigieren", "--ordner", "INBOX", "--uid", 1, "--entscheidung", "aussortieren",
                                   "--art", "werbung", "--grund", "A", "--sha256", a["sha256"]), 1)
        self.assertIn("andere Mail als erwartet", self.aus)
        self.assertEqual(self.lauf("verschieben", "--ausfuehren"), 0, self.aus)
        self.assertEqual(len(self.s.ordner["INBOX"]["mails"]), 1)
        self.assertFalse(self.s.ordner["Gefiltert"]["mails"])
        verlauf = json.loads((self.z / "Verlauf.json").read_text(encoding="utf-8"))
        self.assertFalse([v for v in verlauf.values() if v.get("status") == "offen"])

    def test_korrigieren_mit_sha256_bindet_an_die_gepruefte_mail(self):
        self.start()
        self.s.neu("INBOX", mail("Shop <a@shop.test>", "Rechnung A"))
        self.lauf("pruefen"); a = self.liste()[0]
        self.entscheide((a, "behalten", "rechnung"))
        self.assertEqual(self.lauf("korrigieren", "--ordner", "INBOX", "--uid", 1, "--entscheidung", "behalten",
                                   "--art", "rechnung", "--grund", "x", "--sha256", "0" * 64), 1)
        self.assertIn("andere Mail als erwartet", self.aus)
        self.assertEqual(self.lauf("korrigieren", "--ordner", "INBOX", "--uid", 1, "--entscheidung", "behalten",
                                   "--art", "sicherheit", "--grund", "x", "--sha256", a["sha256"]), 0, self.aus)

    def test_kontowechsel_blendet_neue_mails_nicht_aus(self):
        # Prüfbericht 09: gleicher Zustandsordner, anderes Konto, gleiche UIDVALIDITY und UID.
        self.start()
        mail_a = mail("Shop <a@shop.test>", "Rechnung A")  # einmal bauen, sonst weicht Date je nach Sekunde ab
        self.s.neu("INBOX", mail_a)
        self.lauf("pruefen"); self.entscheide((self.liste()[0], "behalten", "rechnung"))
        self.s.ordner["INBOX"]["mails"][1][0] = mail("Bank <b@bank.test>", "Mail B")
        with mock.patch.object(m, "KONTO", "anderes@example.invalid"):
            self.assertEqual(self.lauf("pruefen"), 0, self.aus)
            self.assertEqual([e["betreff"] for e in self.liste()], ["Mail B"])
        # Zurück im ersten Konto: Index des anderen Kontos gilt nicht, A ist über den Verlauf bekannt.
        self.s.ordner["INBOX"]["mails"][1][0] = mail_a
        self.assertEqual(self.lauf("pruefen"), 0, self.aus)
        self.assertEqual(self.liste(), [])

    def test_f16_alle_mime_teile_inline_pdf_eml_und_alt_text(self):
        # F16: namenloses Inline-PDF, angehängte EML, img alt-Text und normale Links
        self.start()
        raw = (
            b"From: Shop <s@shop.test>\r\nTo: user@example.test\r\nSubject: Komplett\r\n"
            b"Date: Tue, 15 Dec 2026 10:00:00 +0000\r\nMessage-ID: <f16@mail.test>\r\n"
            b"Authentication-Results: bimi.icloud.com; dmarc=pass header.from=shop.test\r\n"
            b"MIME-Version: 1.0\r\nContent-Type: multipart/mixed; boundary=\"M\"\r\n\r\n"
            b"--M\r\nContent-Type: text/html; charset=utf-8\r\n\r\n"
            b"<p>Hallo</p><img alt=\"QR-Code Ticket\"><a href=\"https://shop.test/rechnung/1\">Zur Rechnung</a>\r\n"
            b"--M\r\nContent-Type: application/pdf\r\nContent-Disposition: inline\r\nContent-Transfer-Encoding: base64\r\n\r\n"
            b"JVBERi0xLjQ=\r\n"
            b"--M\r\nContent-Type: message/rfc822\r\n\r\n"
            b"From: Inner <i@x.test>\r\nSubject: Eingebettet\r\n\r\nInnerer Text\r\n"
            b"--M--\r\n"
        )
        self.s.neu("INBOX", raw)
        self.lauf("pruefen"); e = self.liste()[0]
        self.assertIn("QR-Code Ticket", e["html_als_text"])
        self.assertEqual(e["alle_links"][0]["ziel"], "https://shop.test/rechnung/1")
        self.assertEqual(len(e["anhaenge"]), 2)
        typen = {a["typ"] for a in e["anhaenge"]}
        self.assertEqual(typen, {"application/pdf", "message/rfc822"})

    def test_f17_dropbox_bestand_size_has_more_und_beleg(self):
        self.start()
        self.s.neu("INBOX", mail("Shop <r@shop.test>", "Rechnung", anhang="R.pdf"))
        self.lauf("pruefen"); self.entscheide((self.liste()[0], "behalten", "rechnung"))
        # has_more=true wird abgelehnt
        (self.z / "b_more.json").write_text(json.dumps({"has_more": True, "entries": []}), encoding="utf-8")
        self.assertEqual(self.lauf("anhaenge", "--ordner", "INBOX", "--uid", 1, "--bestand", self.z / "b_more.json"), 1)
        # falscher size trotz gleichem hash zählt nicht als vorhanden
        (self.z / "b_wrong_size.json").write_text(json.dumps({"has_more": False, "entries": [
            {"path_display": "/R.pdf", "size": 999, "content_hash": m.content_hash(b"%PDF-1.4")}
        ]}), encoding="utf-8")
        self.assertEqual(self.lauf("anhaenge", "--ordner", "INBOX", "--uid", 1, "--bestand", self.z / "b_wrong_size.json"), 0)
        erg = json.loads(self.aus.split("\nHinweis")[0])
        self.assertEqual(erg[0]["status"], "offen")
        # anhang-fertig ohne dropbox_id/rev und in verbotenem Ordner abgelehnt
        (self.z / "f_no_id.json").write_text(json.dumps([{"sha256": erg[0]["sha256"], "status": "abgelegt", "dropbox_pfad": "/R.pdf", "size": 8, "content_hash": erg[0]["content_hash"]}]), encoding="utf-8")
        self.assertEqual(self.lauf("anhang-fertig", "--datei", self.z / "f_no_id.json"), 1)
        (self.z / "f_forbid.json").write_text(json.dumps([{"sha256": erg[0]["sha256"], "status": "abgelegt", "dropbox_pfad": "/Privat & Haus/Zugangsdaten/R.pdf", "size": 8, "content_hash": erg[0]["content_hash"], "dropbox_id": "id:1"}]), encoding="utf-8")
        self.assertEqual(self.lauf("anhang-fertig", "--datei", self.z / "f_forbid.json"), 1)
        # Korrekt ablegen, dann mit leerem vollständigen Bestand prüfen -> alter Ablagestatus wird wieder offen
        (self.z / "f_ok.json").write_text(json.dumps([{"sha256": erg[0]["sha256"], "status": "abgelegt", "dropbox_pfad": "/Rechnungen/R.pdf", "size": 8, "content_hash": erg[0]["content_hash"], "dropbox_id": "id:1"}]), encoding="utf-8")
        self.assertEqual(self.lauf("anhang-fertig", "--datei", self.z / "f_ok.json"), 0)
        (self.z / "b_empty.json").write_text(json.dumps({"has_more": False, "entries": []}), encoding="utf-8")
        self.assertEqual(self.lauf("anhaenge", "--ordner", "INBOX", "--uid", 1, "--bestand", self.z / "b_empty.json"), 0)
        erg2 = json.loads(self.aus.split("\nHinweis")[0])
        self.assertEqual(erg2[0]["status"], "offen")

    def test_f25_widerspruch_und_korrigieren(self):
        self.start()
        self.s.neu("INBOX", mail("Shop <r@shop.test>", "Rechnung 123"))
        self.lauf("pruefen")
        # aussortieren mit art='rechnung' wird als widersprüchlich abgelehnt
        self.assertEqual(self.entscheide((self.liste()[0], "aussortieren", "rechnung")), 1)
        self.assertIn("Widerspruch", self.aus)
        self.assertEqual(self.entscheide((self.liste()[0], "aussortieren", "werbung")), 0)
        # korrigieren dreht Entscheidung auf behalten und protokolliert Lernregel
        self.assertEqual(self.lauf("korrigieren", "--ordner", "INBOX", "--uid", 1, "--sha256", self.liste()[0]["sha256"],
                                   "--entscheidung", "behalten", "--art", "rechnung", "--grund", "War doch eine Rechnung"), 0, self.aus)
        lern = json.loads((self.z / "Lernregeln.json").read_text(encoding="utf-8"))["shop.test"]
        self.assertEqual(lern["behalten"], 1)
        self.assertEqual(lern["aussortieren"], 0)
        self.assertEqual(len(lern["korrekturen"]), 1)

    def test_f29_suchen_unbegrenzt_und_warnung(self):
        self.start()
        for i in range(3):
            self.s.neu("INBOX", mail("Meta <p@meta.com>", f"Antwort {i}"))
        self.assertEqual(self.lauf("suchen", "--von", "meta", "--max", 2), 0)
        self.assertIn("UNVOLLSTÄNDIG", self.aus)
        self.assertEqual(self.lauf("suchen", "--von", "meta", "--max", 0), 0)
        self.assertIn("3 Treffer (vollständig durchsucht)", self.aus)

    # ---------- Neue Regressionstests Runde 2 (Funde 1-4, 7-15, 20-29, 38) ----------
    def test_r2_01_08_race_delete_ziel_und_condstore_flagged(self):
        # Ohne MOVE gibt es auch bei vorhandenem UIDPLUS keinerlei Schreibbefehl.
        self.vorbereitet(move=False, uidplus=True)
        self.assertEqual(self.lauf("verschieben", "--ausfuehren"), 1)
        self.assertFalse(any(cmd.startswith(("CREATE", "UID STORE", "UID MOVE", "UID COPY", "UID EXPUNGE"))
                             for cmd in self.s.befehle))
        for flag in ("\\Flagged", "\\Deleted", None):
            self.vorbereitet()
            reads = []
            def change(cmd, rest, srv, name, box):
                if rest.startswith("UID FETCH") and name == "INBOX":
                    reads.append(1)
                    if len(reads) == 2:
                        if flag:
                            box["mails"][1][1].add(flag)
                        box["mails"][1][3] += 1
            self.s.hook = change
            self.assertEqual(self.lauf("verschieben", "--ausfuehren"), 0 if flag else 1)
            self.assertFalse(any(cmd.startswith("UID MOVE") for cmd in self.s.befehle))
            self.assertIn(1, self.s.ordner["INBOX"]["mails"])

    def test_r2_02_wiederaufnahme_verwechselt_keine_alte_zielkopie(self):
        self.vorbereitet(abbruch_bei="move_vor")
        roh = self.s.ordner["INBOX"]["mails"][1][0]
        self.s.ordner["Gefiltert"] = {"val": 99, "next": 1, "modseq": 1, "attrs": [], "mails": {}}
        self.s.neu("Gefiltert", roh)
        self.assertEqual(self.lauf("verschieben", "--ausfuehren"), 1)
        self.assertEqual(self.lauf("verschieben", "--ausfuehren"), 0, self.aus)
        self.assertIn("hat nicht stattgefunden", self.aus)  # die alte Kopie gilt nicht als angekommen
        self.assertIn(1, self.s.ordner["INBOX"]["mails"])
        self.assertEqual(len(self.s.ordner["Gefiltert"]["mails"]), 1)

    def test_r2_03_23_entscheiden_keine_hash_verwechslung_und_dubletten_sperre(self):
        # Fund 3: Entscheidung mit bekannter sha256 aber ungültiger instanz_id wird auf neue UID NICHT per Hash übertragen
        roh = mail("Shop <news@shop.test>", "Kopie")
        self.start()
        self.s.neu("INBOX", roh)
        self.lauf("pruefen")
        e1 = self.liste()[0]
        # UID 1 verschwindet, UID 2 mit identischen Bytes erscheint
        del self.s.ordner["INBOX"]["mails"][1]
        self.s.neu("INBOX", roh)
        self.lauf("pruefen")
        (self.z / "e.json").write_text(json.dumps([
            {"instanz_id": e1["instanz_id"], "sha256": e1["sha256"], "entscheidung": "aussortieren", "art": "werbung", "grund": "Alt"},
        ]), encoding="utf-8")
        self.assertEqual(self.lauf("entscheiden", "--datei", self.z / "e.json"), 1, self.aus)
        self.assertIn("instanz_id steht nicht in der Prüfliste", self.aus)

        # Fund 23: Doppelte instanz_id im selben Entscheidungs-Stapel wird abgelehnt
        e2 = self.liste()[0]
        (self.z / "dup.json").write_text(json.dumps([
            {"instanz_id": e2["instanz_id"], "sha256": e2["sha256"], "entscheidung": "behalten", "art": "vorgang", "grund": "Erst"},
            {"instanz_id": e2["instanz_id"], "sha256": e2["sha256"], "entscheidung": "aussortieren", "art": "werbung", "grund": "Dann"},
        ]), encoding="utf-8")
        self.assertEqual(self.lauf("entscheiden", "--datei", self.z / "dup.json"), 1, self.aus)
        self.assertIn("doppelte", self.aus)

    def test_r2_04_arbeitsdatei_manipulation_und_symlink_eltern_verhindert(self):
        # Fund 4: Manipulation der exportierten Arbeitsdatei oder Austausch des Unterordners gegen Symlink blockiert Löschen
        self.start()
        self.s.neu("INBOX", mail("Shop <r@shop.test>", "Rechnung 1", anhang="R1.pdf"))
        self.s.neu("INBOX", mail("Shop <r@shop.test>", "Rechnung 2", anhang="R2.pdf").replace(b"JVBERi0xLjQ=", b"JVBERi0xLjU="))
        self.lauf("pruefen"); self.entscheide(*[(e, "behalten", "rechnung") for e in self.liste()])
        # Fall A: Dateiinhalt nach Export ersetzt
        self.assertEqual(self.lauf("anhaenge", "--ordner", "INBOX", "--uid", 1), 0)
        e1 = json.loads(self.aus.split("\nHinweis")[0])[0]
        Path(e1["datei"]).write_bytes(b"FREMDE DATEI")
        (self.z / "f1.json").write_text(json.dumps([{"sha256": e1["sha256"], "status": "nicht_noetig", "grund": "Test"}]), encoding="utf-8")
        self.assertEqual(self.lauf("anhang-fertig", "--datei", self.z / "f1.json"), 1, self.aus)
        self.assertIn("verändert", self.aus)
        self.assertEqual(Path(e1["datei"]).read_bytes(), b"FREMDE DATEI")
        # Fall B: Unterordner durch Symlink auf echtes Verzeichnis mit Opferdatei ersetzt
        self.assertEqual(self.lauf("anhaenge", "--ordner", "INBOX", "--uid", 2), 0)
        e2 = json.loads(self.aus.split("\nHinweis")[0])[0]
        p2 = Path(e2["datei"])
        sub_dir = p2.parent
        opfer_dir = self.z / "opfer_ziel"; opfer_dir.mkdir()
        (opfer_dir / p2.name).write_bytes(b"%PDF-1.4")
        p2.unlink(); sub_dir.rmdir()
        sub_dir.symlink_to(opfer_dir)
        (self.z / "f2.json").write_text(json.dumps([{"sha256": e2["sha256"], "status": "nicht_noetig", "grund": "Test"}]), encoding="utf-8")
        self.assertEqual(self.lauf("anhang-fertig", "--datei", self.z / "f2.json"), 1, self.aus)
        self.assertTrue((opfer_dir / p2.name).exists())

    def test_r2_07_nachgereichte_und_fehlende_flags(self):
        # Fund 7a: Nach BODY separat nachgereichtes FETCH derselben UID mit \Flagged wird erkannt
        self.start(nachgereicht_flags=b"* 1 FETCH (UID 1 FLAGS (\\Flagged))")
        self.s.neu("INBOX", mail("Shop <news@shop.test>", "Späte Flagge"))
        self.assertEqual(self.lauf("pruefen"), 0, self.aus)
        self.assertTrue(self.liste()[0]["markiert"])

        # Fund 7b: Fehlende FLAGS in FETCH-Antwort sperren Schreibaktionen (nicht als leer werten!)
        self.vorbereitet()
        self.s.ohne_flags = True
        self.assertEqual(self.lauf("verschieben", "--ausfuehren"), 1, self.aus)
        self.assertIn("keine FLAGS", self.aus)
        self.assertEqual(len(self.s.ordner["INBOX"]["mails"]), 1)

    def test_r2_09_10_11_auth_boundary_relay_und_dkim_selektor(self):
        import email, email.policy
        def h(x):
            return m.header_pruefung(email.message_from_bytes(x, policy=email.policy.default))
        # Fund 9: Echtes dmarc=none + untergeschobener Apple-Benannter Header -> auffaellig; mehrdeutig -> auffaellig
        spoof_apple = (
            b"Received: from mx.icloud.com by mail.icloud.com\r\n"
            b"Authentication-Results: mx.icloud.com; dmarc=none header.from=bank.test\r\n"
            b"Received: from evil.example by mail.evil.example\r\n"
            b"Authentication-Results: mail.apple.com; dmarc=pass header.from=bank.test\r\n"
            b"From: Bank <s@bank.test>\r\nSubject: Test\r\n\r\nhi"
        )
        self.assertEqual(h(spoof_apple)["urteil"], "auffaellig")
        ambig = mail("Bank <s@bank.test>", "Test", auth="dmarc=none header.from=bank.test; dmarc=pass header.from=bank.test")
        self.assertEqual(h(ambig)["urteil"], "auffaellig")

        # Fund 10: Apple Relay nennt shop.test, authentifizierte Domain ist other.test -> auffaellig
        relay_mismatch = mail("Shop <info_at_shop_test_abc12345@privaterelay.appleid.com>", "Fake Relay",
                              auth="dmarc=none header.from=other.test; dkim=pass header.d=other.test")
        self.assertEqual(h(relay_mismatch)["urteil"], "auffaellig")

        # Fund 11: Zwei DKIM-Signaturen für shop.test: pass-Signatur signiert Abmeldeheader NICHT, fail-Signatur schon -> blockiert!
        roh_dkim = (
            b"From: Shop <news@shop.test>\r\nSubject: Angebot\r\n"
            b"List-Unsubscribe: <https://abmelden.shop.test/u?t=1>\r\n"
            b"List-Unsubscribe-Post: List-Unsubscribe=One-Click\r\n"
            b"Authentication-Results: bimi.icloud.com; dmarc=pass header.from=shop.test; "
            b"dkim=pass header.d=shop.test header.s=good header.b=GGGGGGGG; "
            b"dkim=fail header.d=shop.test header.s=bad header.b=BBBBBBBB\r\n"
            b"DKIM-Signature: v=1; a=rsa-sha256; d=shop.test; s=good; h=from:subject; bh=x; b=GGGGGGGGYYYY\r\n"
            b"DKIM-Signature: v=1; a=rsa-sha256; d=shop.test; s=bad; h=from:list-unsubscribe:list-unsubscribe-post; bh=x; b=BBBBBBBBYYYY\r\n"
            b"MIME-Version: 1.0\r\nContent-Type: text/plain\r\n\r\nhi"
        )
        self.assertFalse(m.oneclick_dkim_ok(email.message_from_bytes(roh_dkim, policy=email.policy.default)))

    def test_r2_12_https_proxy_tls(self):
        # Fund 12: https:// Proxy nutzt TLS-Wrap; unbekanntes Schema wird abgelehnt
        called = {}
        fake_sock = mock.MagicMock()
        fake_tls = mock.MagicMock()
        fake_tls.recv.side_effect = [bytes([b]) for b in b"HTTP/1.1 200 Connection established\r\n\r\n"]
        fake_ctx = mock.MagicMock()
        def wrap(sock, server_hostname=None):
            called["wrapped"] = server_hostname
            return fake_tls
        fake_ctx.wrap_socket.side_effect = wrap
        with mock.patch.dict(os.environ, {"https_proxy": "https://user:pw@proxy.local:8443"}):
            with mock.patch("socket.create_connection", return_value=fake_sock):
                with mock.patch("ssl.create_default_context", return_value=fake_ctx):
                    res = m._tunnel("imap.mail.me.com", 993, 5)
        self.assertIs(res, fake_tls)
        self.assertEqual(called["wrapped"], "proxy.local")
        with mock.patch.dict(os.environ, {"https_proxy": "socks5://proxy.local:1080"}):
            with self.assertRaises(m.Stopp):
                m._tunnel("imap.mail.me.com", 993, 5)

    def test_r2_13_28_instanz_verlauf_und_gleiche_mid_spam(self):
        # Fund 13: Entscheidete INBOX-Mail unterdrückt keine neue bytegleiche Instanz in Junk!
        self.start()
        roh = mail("Shop <news@shop.test>", "Kopie-Newsletter")
        self.s.neu("INBOX", roh)
        self.lauf("pruefen")
        self.assertEqual(self.entscheide((self.liste()[0], "behalten", "vorgang")), 0, self.aus)
        self.s.neu("Junk", roh)
        self.lauf("pruefen")
        self.assertEqual(len(self.liste()), 1)
        self.assertEqual(self.liste()[0]["ordner"], "Junk")

        # Fund 28: Alte Rechnung und neue Werbung mit identischer Message-ID -> Werbung wird nicht als keine_werbung maskiert!
        ab = (HEUTE - dt.timedelta(days=20)).isoformat()
        (self.z / "ab.json").write_text(json.dumps([
            {"name": "Shop", "domains": ["shop.test"], "datum": ab, "status": "abgemeldet", "weg": "t", "beleg": "t"}
        ]), encoding="utf-8")
        self.lauf("abmeldung-eintragen", "--datei", self.z / "ab.json")
        self.s.neu("INBOX", mail("Shop <rechnung@shop.test>", "Alte Rechnung", 5, mid="shared-mid"))
        self.s.neu("INBOX", mail("Shop <news@shop.test>", "Neue Werbung", 1, mid="shared-mid"))
        # Nur die Rechnung im Verlauf entscheiden; die Neue Werbung ist noch unentschieden
        self.lauf("pruefen")
        re_e = [x for x in self.liste() if x["betreff"] == "Alte Rechnung"][0]
        self.entscheide((re_e, "behalten", "rechnung"))
        self.assertEqual(self.lauf("abmeldungen"), 0, self.aus)
        rep = json.loads((self.z / "Abmeldebericht.json").read_text(encoding="utf-8"))["eintraege"][0]
        self.assertEqual(rep["stand"], "neue Mail, noch zu prüfen")
        self.assertEqual([x["betreff"] for x in rep["mails"]], ["Neue Werbung"])

    def test_r2_14_freigabe_in_arbeit_nach_abbruch(self):
        # Fund 14a: Abbruch nach Start von retten sperrt erneute Nutzung derselben Freigabe-ID
        self.start(abbruch_bei="move_vor")
        self.s.neu("Junk", mail("Amt <a@amt.test>", "Wichtig"))
        self.lauf("pruefen"); self.entscheide((self.liste()[0], "aussortieren", "sonstiges"))
        self.assertEqual(self.lauf("retten", "--uid", 1), 0)
        fid = self.freigabe_id()
        self.assertEqual(self.lauf("retten", "--uid", 1, "--ausfuehren", "--freigabe", fid), 1)
        self.assertEqual(self.lauf("retten", "--uid", 1, "--ausfuehren", "--freigabe", fid), 1, self.aus)
        self.assertIn("in_arbeit", self.aus)

        # Fund 14b: Abbruch bei One-Click POST sperrt erneute Nutzung derselben Freigabe-ID
        self.start()
        self.s.neu("INBOX", mail("Shop <news@shop.test>", "Rabatt", extra=self.OC, dkim_sign=True))
        with mock.patch.object(m, "abmelde_ziel_pruefen", return_value=(None, ["93.184.216.34"])):
            self.assertEqual(self.lauf("abmelden", "--ordner", "INBOX", "--uid", 1), 0)
            fid2 = self.freigabe_id()
            with mock.patch.object(m, "abmelde_post", side_effect=OSError("Abbruch nach POST")):
                self.assertEqual(self.lauf("abmelden", "--ordner", "INBOX", "--uid", 1, "--ausfuehren", "--freigabe", fid2), 1)
            with mock.patch.object(m, "abmelde_post", return_value=(202, "")) as post2:
                self.assertEqual(self.lauf("abmelden", "--ordner", "INBOX", "--uid", 1, "--ausfuehren", "--freigabe", fid2), 1, self.aus)
                post2.assert_not_called()
                self.assertIn("in_arbeit", self.aus)

    def test_r2_15_einmalcodes_gruppiert_und_kleinbuchstaben(self):
        # Fund 15: Satzzeichen, zusammengesetzte Begriffe, gruppierte Codes und Kleinbuchstaben-Codes werden maskiert; ISO-Datum bleibt
        self.start()
        self.s.neu("INBOX", mail("Auth <no@x.test>", "Ihr Bestätigungscode lautet: 123456. Vom 2026-12-16",
                                 text="Code: 1234-5678, Login-Code: ab12cd34 am 2026-12-16."))
        self.assertEqual(self.lauf("pruefen"), 0, self.aus)
        pr = (self.z / "Pruefliste.json").read_text(encoding="utf-8")
        for geheim in ("123456", "1234-5678", "5678", "ab12cd34"):
            self.assertNotIn(geheim, self.aus)
            self.assertNotIn(geheim, pr)
        self.assertIn("2026-12-16", pr)

    def test_r2_20_21_22_list_literal_spam_und_korrigieren_flagged(self):
        # Fund 20 & 21: LIST mit Literal (erzeugt b'' in imaplib) und Ordnername "Spam" mit \Junk funktioniert durchgehend
        self.start(list_literal="Spam")
        self.s.ordner["Spam"] = self.s.ordner.pop("Junk")
        self.s.neu("Spam", mail("Shop <news@shop.test>", "Spam-Werbung"))
        self.s.neu("Spam", mail("Amt <a@amt.test>", "Falsch in Spam"))
        self.assertEqual(self.lauf("pruefen"), 0, self.aus)
        l = {e["betreff"]: e for e in self.liste()}
        self.entscheide((l["Spam-Werbung"], "aussortieren", "werbung"), (l["Falsch in Spam"], "behalten", "sonstiges"))
        self.assertEqual(self.lauf("verschieben", "--ausfuehren"), 0, self.aus)
        self.assertEqual(len(self.s.ordner["Spam"]["mails"]), 1)
        self.assertEqual(len(self.s.ordner["Gefiltert"]["mails"]), 1)
        # Retten aus Special-Use \Junk ("Spam")
        self.assertEqual(self.lauf("retten", "--uid", 2), 0, self.aus)
        fid = self.freigabe_id()
        self.assertEqual(self.lauf("retten", "--uid", 2, "--ausfuehren", "--freigabe", fid), 0, self.aus)
        self.assertEqual(len(self.s.ordner["INBOX"]["mails"]), 1)

        # Fund 22: korrigieren darf markierte Mail NICHT zum Aussortieren freigeben
        self.s.neu("INBOX", mail("VIP <v@x.test>", "Wichtig"), {"\\Flagged"})
        self.lauf("pruefen"); e_vip = self.liste()[0]
        self.entscheide((e_vip, "behalten", "info"))
        self.assertEqual(self.lauf("korrigieren", "--ordner", "INBOX", "--uid", 2, "--sha256", e_vip["sha256"],
                                   "--entscheidung", "aussortieren", "--art", "werbung", "--grund", "Test"), 1, self.aus)
        self.assertIn("markiert", self.aus)

    def test_r2_24_25_26_defekt_mime_offen_rueckrechnung_dateiname(self):
        # Fund 24: Defektes Base64 wird als "unklar" (nicht "nicht_noetig") geführt
        self.start()
        kaputt = (
            b"Authentication-Results: bimi.icloud.com; dmarc=pass header.from=shop.test\r\n"
            b"Received: from sender.test by mx.icloud.com\r\n"
            b"From: Shop <r@shop.test>\r\nSubject: Kaputtes PDF\r\nDate: Tue, 15 Dec 2026 10:00:00 +0000\r\n"
            b"Message-ID: <kaputt@mail.test>\r\n"
            b"MIME-Version: 1.0\r\nContent-Type: multipart/mixed; boundary=\"B\"\r\n\r\n"
            b"--B\r\nContent-Type: application/pdf\r\nContent-Disposition: attachment; filename=\"kaputt.pdf\"\r\n"
            b"Content-Transfer-Encoding: base64\r\n\r\n!!!KAPUTT!!!\r\n--B--\r\n"
        )
        self.s.neu("INBOX", kaputt)
        self.lauf("pruefen"); self.entscheide((self.liste()[0], "behalten", "rechnung"))
        self.assertEqual(self.lauf("anhaenge", "--ordner", "INBOX", "--uid", 1), 0)
        erg = json.loads(self.aus.split("\nHinweis")[0])
        self.assertEqual(erg[0]["status"], "unklar")
        self.assertNotIn("datei", erg[0])
        self.assertTrue(erg[0]["defekt"])

        # Fund 25: Wenn Anhang im Dropbox-Bestand fehlt -> Mailstatus fällt von "fertig" auf "offen" zurück
        self.s.neu("INBOX", mail("Shop <r@shop.test>", "Sauber", anhang="ok.pdf"))
        self.lauf("pruefen"); self.entscheide((self.liste()[0], "behalten", "rechnung"))
        self.assertEqual(self.lauf("anhaenge", "--ordner", "INBOX", "--uid", 2), 0)
        e2 = json.loads(self.aus.split("\nHinweis")[0])[0]
        (self.z / "f.json").write_text(json.dumps([{"sha256": e2["sha256"], "status": "abgelegt", "dropbox_pfad": "/Rechnungen/ok.pdf", "size": 8, "content_hash": e2["content_hash"], "dropbox_id": "id:1"}]), encoding="utf-8")
        self.assertEqual(self.lauf("anhang-fertig", "--datei", self.z / "f.json"), 0)
        (self.z / "leer.json").write_text(json.dumps({"has_more": False, "entries": []}), encoding="utf-8")
        self.assertEqual(self.lauf("anhaenge", "--ordner", "INBOX", "--uid", 2, "--bestand", self.z / "leer.json"), 0)
        self.lauf("anhaenge-offen"); self.assertIn("Sauber", self.aus)

        # Fund 26: Namenskollision bei bereits 120 Byte langem Dateinamen
        lang = "a" * 116 + ".pdf"
        names = set()
        for idx in range(5):
            p, k = m._schreibe_exklusiv(self.z / "namenstest", lang, f"d{idx}".encode())
            self.assertLessEqual(len(k.encode("utf-8")), 120)
            self.assertTrue(k.endswith(".pdf"))
            names.add(k)
        self.assertEqual(len(names), 5)

    def test_r2_27_ueberwachung_abmeldetag_berlin_since_puffer(self):
        # Fund 27: Abmeldung am 16.12.2026 00:10 Berlin, Mail um 00:20 Berlin = 15.12.2026 23:20 UTC
        self.start()
        (self.z / "a.json").write_text(json.dumps([
            {"name": "Mitternacht", "domains": ["mitternacht.test"], "datum": "2026-12-16", "status": "abgemeldet", "weg": "t", "beleg": "t"}
        ]), encoding="utf-8")
        self.lauf("abmeldung-eintragen", "--datei", self.z / "a.json")
        utc_ts = dt.datetime(2026, 12, 15, 23, 20, tzinfo=dt.timezone.utc)
        self.s.neu("INBOX", mail("M <n@mitternacht.test>", "Um 00:20 Berlin", extra="List-Unsubscribe: <https://x.test/u>\r\n"), internaldate=utc_ts)
        self.assertEqual(self.lauf("abmeldungen"), 0, self.aus)
        self.assertIn("SINCE 15-Dec-2026", " ".join(self.s.befehle))
        rep = json.loads((self.z / "Abmeldebericht.json").read_text(encoding="utf-8"))["eintraege"][0]
        self.assertEqual(rep["stand"], "neue Mail, noch zu prüfen")

    def test_r2_38_mock_uid_expunge_braucht_deleted(self):
        # Fund 38: Mock-UID-EXPUNGE löscht ohne \Deleted NICHT
        self.start(move=False, uidplus=True)
        self.s.neu("INBOX", mail("A <a@x.test>", "Unmarkiert"))
        with m.sitzung(self.z) as c:
            m.oeffne(c, m.ordnerliste(c), "INBOX", schreiben=True)
            c.uid("EXPUNGE", "1")
        self.assertIn(1, self.s.ordner["INBOX"]["mails"])


    def test_r3_unvollstaendiger_bestand_setzt_keine_ablage_zurueck(self):
        self.start()
        f = self.z / "bestand.json"
        eintrag = {"path_display": "/A.pdf", "size": 1, "content_hash": m.content_hash(b"a")}
        for fehler in ([], {}, {"entries": []}, {"has_more": False},
                       {"entries": [{"path_display": "/A.pdf", "size": 1, "content_hash": "zz"}], "has_more": False},
                       {"entries": [eintrag, dict(eintrag, size=9)], "has_more": False}):
            f.write_text(json.dumps(fehler), encoding="utf-8")
            with self.subTest(fehler=fehler), self.assertRaises(m.Stopp):
                m._lade_bestand(f)
        f.write_text(json.dumps({"has_more": False, "entries": [eintrag]}), encoding="utf-8")
        self.assertEqual(m._lade_bestand(f), {(m.content_hash(b"a"), 1): "/A.pdf"})
        # Patch 16.12. abends (Runde 5): Eintrag OHNE content_hash wird geladen
        # (Connector liefert keinen), landet aber nur in der Verdachtsliste.
        f.write_text(json.dumps({"has_more": False, "entries": [{"path_display": "/A.pdf", "size": 1}]}), encoding="utf-8")
        b = m._lade_bestand(f)
        self.assertEqual(b, {})
        self.assertEqual(b.ohne_hash, ((1, "a.pdf", "/A.pdf"),))

    def test_r3_fehlende_copyuid_stoppt_auch_folgelauf(self):
        self.start(copyuid_senden=False)
        for nr in (1, 2):
            self.s.neu("INBOX", mail("Shop <news@shop.test>", f"Werbung {nr}", nr))
        self.assertEqual(self.lauf("pruefen"), 0)
        self.assertEqual(len(self.liste()), 2)
        self.assertEqual(self.entscheide(*[(e, "aussortieren", "werbung") for e in self.liste()]), 0)
        # Je Lauf höchstens ein MOVE ohne Bestätigung. Der nächste klärt ihn zuerst durch Lesen.
        for code, rest, moves in ((1, 1, 1), (1, 0, 2), (0, 0, 2)):
            self.assertEqual(self.lauf("verschieben", "--ausfuehren"), code, self.aus)
            self.assertEqual("unklar" in self.aus, code == 1)
            self.assertEqual(len(self.s.ordner["INBOX"]["mails"]), rest)
            self.assertEqual(sum(cmd.startswith("UID MOVE") for cmd in self.s.befehle), moves)
        self.assertEqual(len(self.s.ordner["Gefiltert"]["mails"]), 2)

    def test_r3_wiederaufnahme_nur_mit_gebundener_uid(self):
        self.vorbereitet()
        with mock.patch.object(m, "_bestaetige_move", side_effect=OSError("Abbruch")):
            self.assertEqual(self.lauf("verschieben", "--ausfuehren"), 1)
        self.assertEqual(self.lauf("verschieben", "--ausfuehren"), 0)
        self.assertIn("nach Abbruch im Ziel bestätigt", self.aus)
        self.assertEqual(sum(cmd.startswith("UID MOVE") for cmd in self.s.befehle), 1)

    def test_r3_legacy_transfer_kein_expunge(self):
        self.vorbereitet()
        v = m.lade(self.z / "Verlauf.json", {})
        next(iter(v.values())).update(status="in_arbeit", transfer=dict(phase="kopiert", ziel_val=99, ziel_uid=1))
        m.schreibe(self.z / "Verlauf.json", v)
        self.assertEqual(self.lauf("verschieben", "--ausfuehren"), 1)
        self.assertIn(1, self.s.ordner["INBOX"]["mails"])
        self.assertFalse(any(x.startswith(("UID COPY", "UID STORE", "UID MOVE", "UID EXPUNGE")) for x in self.s.befehle))

    def test_r3_junk_anderer_name(self):
        self.start()
        self.s.ordner["Unerwuenscht"] = self.s.ordner.pop("Junk")
        self.s.neu("Unerwuenscht", mail("a@shop.test", "Test"))
        self.assertEqual(self.lauf("pruefen"), 0)
        self.assertEqual(self.entscheide((self.liste()[0], "aussortieren", "werbung")), 0)
        self.assertEqual(self.lauf("verschieben", "--ausfuehren"), 0)
        self.assertEqual(len(self.s.ordner["Gefiltert"]["mails"]), 1)

    def test_r3_strikte_instanz(self):
        self.start()
        self.s.neu("INBOX", mail("a@shop.test", "Test"))
        self.lauf("pruefen")
        e = self.liste()[0]
        for daten in ({"sha256": e["sha256"]}, {"instanz_id": e["instanz_id"], "sha256": "0"*64}, {}):
            m.schreibe(self.z / "e", [dict(daten, entscheidung="aussortieren", art="spam", grund="Test")])
            self.assertEqual(self.lauf("entscheiden", "--datei", self.z / "e"), 1)
            self.assertFalse(m.lade(self.z / "Verlauf.json", {}))

    def test_r3_mehrdeutige_signaturen(self):
        import email, email.policy
        def parsed(h):
            return email.message_from_bytes(h.encode(), policy=email.policy.default)
        h = ("Authentication-Results: mx.icloud.com; dmarc=pass header.from=shop.test; "
             "dkim=pass header.d=shop.test header.s=shared; dkim=fail header.d=shop.test header.s=shared header.b=ABCDefgh\r\n"
             "Received: from sender.test by mx.icloud.com\r\nFrom: a@shop.test\r\nDKIM-Signature: v=1; d=shop.test; s=shared; h=from; b=ABCDefgh\r\n"
             "DKIM-Signature: v=1; d=shop.test; s=shared; h=from:list-unsubscribe:list-unsubscribe-post; b=abcdefgh\r\n"
             + self.OC + "\r\n")
        self.assertFalse(m.oneclick_dkim_ok(parsed(h)))
        self.assertFalse(m.oneclick_dkim_ok(parsed(h.replace("shared;", "shared header.b=ABCDefgh;", 1))))
        self.assertTrue(m.oneclick_dkim_ok(parsed(h.replace("shared;", "shared header.b=abcdefgh;", 1))))
        self.assertFalse(m.oneclick_dkim_ok(parsed(h.replace("From:", self.OC + "From:"))))
        for gesch in (";none", "mx.icloud.com; dmarc=pass", "mx.icloud.com; spf=none (dmarc=pass header.from=shop.test)"):
            meldung = parsed("Authentication-Results: " + gesch + "\r\nFrom: a@shop.test\r\n\r\n")
            self.assertEqual(m.header_pruefung(meldung)["urteil"], "auffaellig")

    def test_r3_wechsel_waehrend_aufraeumen(self):
        self.start()
        h = m.sha(b"abc")
        sub = self.z / h[:16]
        sub.mkdir()
        datei = sub / "a"
        datei.write_bytes(b"abc")
        orig = os.rename
        def wechsel(*args, **kwargs):
            (sub / "neu").write_bytes(b"fremd")
            os.replace(sub / "neu", datei)
            return orig(*args, **kwargs)
        with mock.patch.object(os, "rename", side_effect=wechsel), self.assertRaises(m.Stopp):
            m._loesche_eigene_arbeitsdatei(self.z, h[:16], "a", h, 3)
        self.assertEqual([x.read_bytes() for x in sub.rglob("inhalt")], [b"fremd"])


    def test_r3_abbruch_blockiert_neue_freigabe(self):
        self.start()
        self.s.neu("INBOX", mail("a@shop.test", "Test", extra=self.OC, dkim_sign=True))
        args = ["abmelden", "--ordner", "INBOX", "--uid", 1]
        with mock.patch.object(m, "abmelde_ziel_pruefen"), mock.patch.object(m, "abmelde_post", return_value=(None, "timeout")) as post:
            self.assertEqual(self.lauf(*args), 0)
            fid = self.freigabe_id()
            self.assertEqual(self.lauf(*args, "--ausfuehren", "--freigabe", fid), 1)
            self.assertEqual(self.lauf(*args), 1)
            self.assertIn("unklar", self.aus)
            self.assertEqual(post.call_count, 1)

    def test_r3_ablage_grenzen(self):
        self.assertTrue(m._ablage_erlaubt("/Rechnungen/a.pdf"))
        for pfad in ("/Archiv/Sicherungen/x", "/Alte-Backups/test", "/x/../y", "x.pdf",
                     "/Privat & Haus/Zugangsdaten/info"):
            self.assertFalse(m._ablage_erlaubt(pfad))
        self.assertFalse(m._ist_globale_ip("224.0.0.1"))
        self.assertFalse(m._ist_globale_ip("::ffff:127.0.0.1"))

    def test_r3_keine_auth_ohne_transportschicht(self):
        import email, email.policy
        for roh in (b"Authentication-Results: mx.icloud.com; dmarc=pass header.from=shop.test\r\nFrom: a@shop.test\r\n\r\n",
                    b"Received: from sender.test by mx.icloud.com\r\nAuthentication-Results: mx.icloud.com; dmarc=pass header.from=shop.test\r\nFrom: a@shop.test\r\n\r\n"):
            self.assertEqual(m.header_pruefung(email.message_from_bytes(roh, policy=email.policy.default))["urteil"], "auffaellig")


    # ---------- Runde 4: iCloud-Sonderfälle, live beobachtet am 16.12.2026 ----------

    def test_r4_serverbegruessung_ist_kein_move_nachweis(self):
        self.vorbereitet(move=True, move_capability=False, iscream=True)
        self.assertEqual(self.lauf("verbindung"), 0)
        self.assertIn("MOVE=nein", self.aus)
        self.assertEqual(self.lauf("verschieben", "--ausfuehren"), 1, self.aus)
        self.assertEqual(len(self.s.ordner["INBOX"]["mails"]), 1)
        self.assertFalse(any(re.match("APPEND|CREATE|UID (MOVE|COPY|STORE|EXPUNGE)", b) for b in self.s.befehle))

    def test_r4_move_ohne_capability_und_ohne_nachweis_blockiert(self):
        # Server könnte MOVE, bewirbt es aber nicht. Ohne Nachweis gilt für jeden
        # iCloud-Server: kein einziger MOVE-Befehl, Mail bleibt liegen.
        self.vorbereitet(move=True, move_capability=False, iscream=False)
        self.assertEqual(self.lauf("verschieben", "--ausfuehren"), 1)
        self.assertIn("kein atomares MOVE", self.aus)
        self.assertEqual(len(self.s.ordner["INBOX"]["mails"]), 1)
        self.assertFalse(any(b.startswith("UID MOVE") for b in self.s.befehle))

    def test_r4_apple_einzelheader_echte_kette_ok(self):
        import email, email.policy
        def h(x):
            return m.header_pruefung(email.message_from_bytes(x, policy=email.policy.default))
        # Aufbau wie live bei iCloud: interne Apple-Hops ohne öffentliche Domain,
        # fünf Einzel-Authentication-Results zwischen den Received-Zeilen, alle pass.
        roh = (b"Return-path: <bounces@shop.test>\r\n"
               b"Received: from p00-icloudmta-smtpin-test by p179-mailgateway-smtp-test\r\n"
               b"Received: from mail.shop.test by p00-icloudmta-smtpin-test\r\n"
               b"Authentication-Results: bimi.icloud.com; bimi=pass header.d=shop.test\r\n"
               b"Authentication-Results: arc.icloud.com; arc=none\r\n"
               b"Authentication-Results: dmarc.icloud.com; dmarc=pass header.from=shop.test\r\n"
               b"Authentication-Results: dkim-verifier.icloud.com; dkim=pass header.d=shop.test header.s=s1 header.b=yyyy\r\n"
               b"Authentication-Results: spf.icloud.com; spf=pass smtp.mailfrom=news@shop.test\r\n"
               b"DKIM-Signature: v=1; a=rsa-sha256; d=shop.test; s=s1; h=from:subject; bh=x; b=yyyy\r\n"
               b"Received: from intern.shop.test by mta.shop.test\r\n"
               b"From: Shop <news@shop.test>\r\nSubject: Angebot\r\n\r\nhi")
        e = h(roh)
        self.assertEqual(e["urteil"], "ok", e)
        self.assertEqual(e["dmarc"], "pass")
        self.assertEqual(e["spf"], "pass")
        self.assertEqual(e["dkim"], "pass")

    def test_r4_apple_einzelheader_widerspruch_auffaellig(self):
        import email, email.policy
        def h(x):
            return m.header_pruefung(email.message_from_bytes(x, policy=email.policy.default))
        # Zwei Apple-DMARC-Einzelheader mit widersprüchlichen Ergebnissen -> auffällig.
        roh = (b"Received: from p00-icloudmta-smtpin-test by p179-mailgateway-smtp-test\r\n"
               b"Received: from mail.shop.test by p00-icloudmta-smtpin-test\r\n"
               b"Authentication-Results: dmarc.icloud.com; dmarc=pass header.from=shop.test\r\n"
               b"Authentication-Results: dmarc.icloud.com; dmarc=fail header.from=shop.test\r\n"
               b"Received: from intern.shop.test by mta.shop.test\r\n"
               b"From: Shop <news@shop.test>\r\nSubject: Angebot\r\n\r\nhi")
        self.assertEqual(h(roh)["urteil"], "auffaellig")

    def test_r4_gefaketer_apple_header_unter_fremder_grenze_auffaellig(self):
        import email, email.policy
        def h(x):
            return m.header_pruefung(email.message_from_bytes(x, policy=email.policy.default))
        # Echte Apple-Kette meldet dmarc=none; ein darunter (Senderzone) gefälschter
        # Apple-Header mit dmarc=pass darf nicht zählen -> auffällig.
        roh = (b"Received: from p00-icloudmta-smtpin-test by p179-mailgateway-smtp-test\r\n"
               b"Received: from mail.shop.test by p00-icloudmta-smtpin-test\r\n"
               b"Authentication-Results: dmarc.icloud.com; dmarc=none header.from=shop.test\r\n"
               b"Received: from evil.example by mail.evil.example\r\n"
               b"Authentication-Results: mail.apple.com; dmarc=pass header.from=shop.test\r\n"
               b"From: Shop <news@shop.test>\r\nSubject: Angebot\r\n\r\nhi")
        self.assertEqual(h(roh)["urteil"], "auffaellig")

    def test_r4_einzelheader_ohne_received_darunter_auffaellig(self):
        import email, email.policy
        def h(x):
            return m.header_pruefung(email.message_from_bytes(x, policy=email.policy.default))
        # Apple-Einzelheader direkt über den eigenen Kopfzeilen, ohne Received-Zeile
        # darunter: Senderzone, keine Transportkette -> auffällig.
        roh = (b"Received: from mail.shop.test by p00-icloudmta-smtpin-test\r\n"
               b"Authentication-Results: dmarc.icloud.com; dmarc=pass header.from=shop.test\r\n"
               b"Authentication-Results: dkim-verifier.icloud.com; dkim=pass header.d=shop.test header.s=s1 header.b=yyyy\r\n"
               b"From: Shop <news@shop.test>\r\nSubject: Angebot\r\n\r\nhi")
        self.assertEqual(h(roh)["urteil"], "auffaellig")


    def test_r4_apple_relay_layout_mit_dkim_gegenprobe_ok(self):
        import email, email.policy
        def h(x):
            return m.header_pruefung(email.message_from_bytes(x, policy=email.policy.default))
        # Relay-Layout wie live bei Beispiel A/B: zwei Apple-Hops, Einzelheader,
        # keine Received-Zeile unter den Ergebnissen, Date steht vor From.
        # Die DKIM-Angabe passt zur echten DKIM-Signature der Mail.
        roh = (b"Return-path: <nr_at_rp_mailing_shop_test_abc@icloud.com>\r\n"
               b"Received: from p00-icloudmta-smtpin-test by p179-mailgateway-smtp-test\r\n"
               b"Received: from mout.shop.test by p00-icloudmta-smtpin-test\r\n"
               b"Authentication-Results: dmarc.icloud.com; dmarc=pass header.from=mailing.shop.test\r\n"
               b"Authentication-Results: dkim-verifier.icloud.com; dkim=pass header.d=mailing.shop.test header.s=s1 header.b=ABCD1234\r\n"
               b"Authentication-Results: spf.icloud.com; spf=pass smtp.mailfrom=nr@rp.mailing.shop.test\r\n"
               b"DKIM-Signature: v=1; a=rsa-sha256; d=mailing.shop.test; s=s1; h=from:subject:date; bh=x; b=ABCD1234efgh\r\n"
               b"Date: Wed, 16 Dec 2026 18:00:00 +0100\r\n"
               b"To: Hide My Email <user@example.test>\r\n"
               b"From: Shop <ebon_at_mailing_shop_test_abc12345@icloud.com>\r\n"
               b"Subject: Dein Bon\r\n\r\nhi")
        e = h(roh)
        self.assertEqual(e["urteil"], "ok", e)

    def test_r4_apple_relay_layout_falsche_dkim_angabe_auffaellig(self):
        import email, email.policy
        def h(x):
            return m.header_pruefung(email.message_from_bytes(x, policy=email.policy.default))
        # Gleiches Relay-Layout, aber die DKIM-Angabe im Ergebnis-Header passt zu
        # keiner echten Signatur (Signatur ist von fremder Domain) -> auffällig.
        roh = (b"Return-path: <nr_at_rp_mailing_shop_test_abc@icloud.com>\r\n"
               b"Received: from p00-icloudmta-smtpin-test by p179-mailgateway-smtp-test\r\n"
               b"Received: from mout.shop.test by p00-icloudmta-smtpin-test\r\n"
               b"Authentication-Results: dmarc.icloud.com; dmarc=pass header.from=mailing.shop.test\r\n"
               b"Authentication-Results: dkim-verifier.icloud.com; dkim=pass header.d=mailing.shop.test header.s=s1 header.b=ABCD1234\r\n"
               b"Authentication-Results: spf.icloud.com; spf=pass smtp.mailfrom=nr@rp.mailing.shop.test\r\n"
               b"DKIM-Signature: v=1; a=rsa-sha256; d=fremd.example; s=s1; h=from:subject:date; bh=x; b=ABCD1234efgh\r\n"
               b"Date: Wed, 16 Dec 2026 18:00:00 +0100\r\n"
               b"To: Hide My Email <user@example.test>\r\n"
               b"From: Shop <ebon_at_mailing_shop_test_abc12345@icloud.com>\r\n"
               b"Subject: Dein Bon\r\n\r\nhi")
        self.assertEqual(h(roh)["urteil"], "auffaellig")


    def test_r4_relay_zwei_kennungen_ok(self):
        import email, email.policy
        def h(x):
            return m.header_pruefung(email.message_from_bytes(x, policy=email.policy.default))
        # Apple-Relay-Adresse mit zwei angehängten Kennungen (Beispiel A).
        # Domain ist mailing.shop.test, nicht mailing.shop.test.<Kennung>.
        roh = (b"Authentication-Results: bimi.icloud.com; dmarc=pass header.from=mailing.shop.test; "
               b"dkim=pass header.d=mailing.shop.test header.s=s1 header.b=yyyy\r\n"
               b"Received: from sender.test by mx.icloud.com\r\n"
               b"From: Shop <info_at_mailing_shop_test_test0001_sample02@icloud.com>\r\n"
               b"Subject: Bon\r\n\r\nhi")
        e = h(roh)
        self.assertEqual(e["urteil"], "ok", e)
        self.assertEqual(e["originaldomain"], "mailing.shop.test")
        self.assertEqual(m._relay_claim("info_at_mailing_shop_test_test0001_sample02@icloud.com"),
                         "mailing.shop.test")
        self.assertEqual(m._relay_claim("info_at_shop_test_abc12345@privaterelay.appleid.com"), "shop.test")

    def test_r4_relay_zwei_kennungen_fremde_domain_auffaellig(self):
        import email, email.policy
        def h(x):
            return m.header_pruefung(email.message_from_bytes(x, policy=email.policy.default))
        # Relay-Adresse nennt mailing.shop.test, authentifiziert ist fremd.test -> auffällig.
        roh = (b"Authentication-Results: bimi.icloud.com; dmarc=pass header.from=fremd.test; "
               b"dkim=pass header.d=fremd.test header.s=s1 header.b=yyyy\r\n"
               b"Received: from sender.test by mx.icloud.com\r\n"
               b"From: Shop <info_at_mailing_shop_test_test0001_sample02@icloud.com>\r\n"
               b"Subject: Bon\r\n\r\nhi")
        self.assertEqual(h(roh)["urteil"], "auffaellig")



    def test_iscream_ohne_copyuid_stoppt_ohne_ersatz(self):
        self.vorbereitet(move=True, move_capability=True, iscream=True, copyuid_senden=False)
        for code in (1, 0):  # ohne COPYUID erst Stopp, dann durch Lesen geklärt
            self.assertEqual(self.lauf("verschieben", "--ausfuehren"), code, self.aus)
        self.assertEqual(sum(cmd.startswith("UID MOVE") for cmd in self.s.befehle), 1)
        self.assertFalse(any(cmd.startswith(("UID COPY", "UID STORE", "UID EXPUNGE", "EXPUNGE")) for cmd in self.s.befehle))
        self.assertEqual(len(self.s.ordner["Gefiltert"]["mails"]), 1)


class PatchSchutz(unittest.TestCase):
    # Lokale, rein synthetische Nachrichten und gemockte Server. Keine DNS-Anfragen.
    kopf = ("Received: from p00-icloudmta-smtpin-test by p179-mailgateway-smtp-test\r\n"
            "Received: from mx.shop.test by p00-icloudmta-smtpin-test\r\n")
    dmarc = "Authentication-Results: dmarc.icloud.com; dmarc=pass header.from=shop.test\r\n"
    dkim = "Authentication-Results: dkim-verifier.icloud.com; dkim=pass header.d=shop.test header.s=aa header.b=ABCD1234\r\n"
    spf = "Authentication-Results: spf.icloud.com; spf=pass smtp.mailfrom=shop.test\r\n"
    signatur = "DKIM-Signature: v=1; d=shop.test; s=aa; h=from:date; b=ABCD1234efgh\r\n"
    von = "From: Shop <mail@shop.test>\r\n\r\nTest"
    extern = "Received: from relay.test by mx.shop.test\r\n"
    def pruefe(self, kopf):
        import email, email.policy
        return m.header_pruefung(email.message_from_bytes((kopf + self.von).encode(), policy=email.policy.default))["urteil"]

    def test_fremde_domain_mit_icloud_im_namen(self):
        for by in ("noticloud.example", "mx.icloud.com.example", "p34-anders.example"):
            with self.subTest(by=by):
                self.assertEqual(self.pruefe(self.dmarc + f"Received: from mx.shop.test by {by}\r\n"), "auffaellig")

    def test_by_host_im_kommentar_ist_kein_empfaenger(self):
        self.assertEqual(self.pruefe(self.dmarc + "Received: from mail.test (by mx.icloud.com) by other.test\r\n"), "auffaellig")

    def test_keine_neue_vertrauenskette_nach_externem_eingang(self):
        roh = ("Received: from extern.test by mx.icloud.com\r\n"
               "Received: from intern.test by mx.icloud.com\r\n")
        self.assertEqual(self.pruefe(roh + self.dmarc + self.extern), "auffaellig")

    def test_ein_einzelner_pass_nach_eingang_genuegt_nicht(self):
        self.assertEqual(self.pruefe(self.kopf + self.dmarc + self.extern), "auffaellig")

    def test_fremde_dkim_signatur_bestaetigt_keinen_absender(self):
        selbst = self.dkim.replace("shop.test", "andere.test")
        sig = self.signatur.replace("shop.test", "andere.test")
        self.assertEqual(self.pruefe(self.kopf + self.dmarc + selbst + self.spf + sig), "auffaellig")

    def test_dkim_im_relay_ohne_zuordnung_gesperrt(self):
        for ohne in (" header.s=aa", " header.b=ABCD1234"):
            with self.subTest(ohne=ohne):
                self.assertEqual(self.pruefe(self.kopf + self.dmarc + self.dkim.replace(ohne, "") + self.spf + self.signatur), "auffaellig")

    def test_uneindeutige_dkim_signatur_gesperrt(self):
        for sig in (self.signatur * 2, self.signatur.replace("s=aa", "s=bb; s=aa")):
            with self.subTest(sig=sig):
                self.assertEqual(self.pruefe(self.kopf + self.dmarc + self.dkim + self.spf + sig), "auffaellig")

    def test_unpassende_pruefstelle(self):
        self.assertEqual(self.pruefe(self.kopf + self.dmarc.replace("dmarc.icloud", "spf.icloud") + self.dkim + self.spf + self.signatur), "auffaellig")

    def test_spf_widerspruch(self):
        self.assertEqual(self.pruefe(self.kopf + self.dmarc + self.dkim + self.spf + self.spf.replace("=pass", "=fail") + self.signatur), "auffaellig")

    def test_beschaedigte_transportkette(self):
        kopf = self.kopf.replace("by p00-icloudmta", "by p101-icloudmta")
        self.assertEqual(self.pruefe(kopf + self.dmarc + self.dkim + self.spf + self.signatur), "auffaellig")

    def test_widerspruch_zwischen_den_bloecken(self):
        richtung = self.dmarc + self.kopf + self.dmarc.replace("=pass", "=fail")
        self.assertEqual(self.pruefe(richtung + self.dkim + self.spf + self.signatur), "auffaellig")

    def test_doppelte_dkim_parameter_nicht_eindeutig(self):
        ar = self.dkim.replace("header.s=aa", "header.s=aa header.s=bb")
        self.assertEqual(self.pruefe(self.kopf + self.dmarc + ar + self.spf + self.signatur), "auffaellig")

    def test_interne_zeilenumbrueche_und_kommentare(self):
        kopf = self.kopf.replace(" by ", " (Transport)\r\n\tby ")
        self.assertEqual(self.pruefe(kopf + self.dmarc + self.dkim + self.spf + self.signatur), "ok")

    def test_keine_abweichende_host_oder_begruessungsausnahme(self):
        for host, port, begruessung in (("anders.test", 993, b"* OK iscream ready"),
                                       ("imap.mail.me.com", 143, b"* OK iscream ready"),
                                       ("imap.mail.me.com", 993, b"* OK notiscreamservice ready")):
            with self.subTest(host=host, port=port, begruessung=begruessung):
                c = mock.Mock(host=host, port=port, welcome=begruessung)
                c.capability.return_value = ("OK", [b"IMAP4rev1 UIDPLUS"])
                with mock.patch.dict(os.environ, {"ICLOUD_MAIL_TESTSERVER": ""}), \
                     mock.patch.object(m, "passwort", return_value=PW), mock.patch.object(m, "TunnelIMAP", return_value=c):
                    self.assertFalse(m.hat_move(m.verbinde(None)))

    def test_auch_tls_und_servername_ersetzen_keinen_nachweis(self):
        c = mock.Mock(host="imap.mail.me.com", port=993, welcome=b"* OK p00-iscream-test ready")
        c.capability.return_value = ("OK", [b"IMAP4rev1 UIDPLUS"])
        with mock.patch.dict(os.environ, {"ICLOUD_MAIL_TESTSERVER": ""}), \
             mock.patch.object(m, "passwort", return_value=PW), mock.patch.object(m, "TunnelIMAP", return_value=c) as connect:
            self.assertFalse(m.hat_move(m.verbinde(None)))
            self.assertTrue(connect.call_args.kwargs["ssl_context"].check_hostname)
            c.uid.assert_not_called()

# ================= Runde 5: Bestand ohne content_hash (Connector) =================

class TestBestandOhneHash(MailTestBasis):
    def _mail_mit_anhang(self):
        self.start(); self.s.neu("INBOX", mail("Shop <r@shop.test>", "Rechnung", anhang="R.pdf"))
        self.lauf("pruefen"); self.entscheide((self.liste()[0], "behalten", "rechnung"))

    def _bestand(self, eintraege):
        f = self.z / "b_hashlos.json"
        f.write_text(json.dumps({"has_more": False, "entries": eintraege}), encoding="utf-8")
        return f

    def test_r5_hashlos_ohne_treffer_wird_bereitgelegt(self):
        self._mail_mit_anhang()
        f = self._bestand([{"path_display": "/Alt/Anders.pdf", "size": 12345}])
        self.assertEqual(self.lauf("anhaenge", "--ordner", "INBOX", "--uid", 1, "--bestand", f), 0)
        erg = json.loads(self.aus.split("\nHinweis")[0])
        self.assertEqual(erg[0]["status"], "offen")
        self.assertTrue(Path(erg[0]["datei"]).exists())

    def test_r5_hashlos_gleicher_name_und_groesse_ist_verdacht(self):
        # "R.pdf" hat im Fake 8 Byte ("%PDF-1.4"). Gleicher Name + gleiche Größe ohne
        # Hash -> NICHT kopieren, Status unklar mit Verdachtspfad, keine Arbeitsdatei.
        self._mail_mit_anhang()
        f = self._bestand([{"path_display": "/Alt/R.pdf", "size": 8}])
        self.assertEqual(self.lauf("anhaenge", "--ordner", "INBOX", "--uid", 1, "--bestand", f), 0)
        erg = json.loads(self.aus.split("\nHinweis")[0])
        self.assertEqual(erg[0]["status"], "unklar")
        self.assertEqual(erg[0]["duplikat_verdacht"], "/Alt/R.pdf")
        self.assertNotIn("datei", erg[0])

    def test_r5_hashlos_gleiche_groesse_anderer_name_pruefen(self):
        self._mail_mit_anhang()
        f = self._bestand([{"path_display": "/Alt/GanzAnders.pdf", "size": 8}])
        self.assertEqual(self.lauf("anhaenge", "--ordner", "INBOX", "--uid", 1, "--bestand", f), 0)
        erg = json.loads(self.aus.split("\nHinweis")[0])
        self.assertEqual(erg[0]["status"], "unklar")
        self.assertEqual(erg[0]["duplikat_verdacht"], "/Alt/GanzAnders.pdf")
        self.assertNotIn("datei", erg[0])

    def test_r5_verdacht_loest_sich_mit_hash_im_bestand(self):
        # Nach Download-Vergleich trägt der Agent den berechneten Hash ein:
        # identisch -> schon_in_dropbox.
        self._mail_mit_anhang()
        f = self._bestand([{"path_display": "/Alt/R.pdf", "size": 8}])
        self.lauf("anhaenge", "--ordner", "INBOX", "--uid", 1, "--bestand", f)
        f2 = self._bestand([{"path_display": "/Alt/R.pdf", "size": 8, "content_hash": m.content_hash(b"%PDF-1.4")}])
        self.assertEqual(self.lauf("anhaenge", "--ordner", "INBOX", "--uid", 1, "--bestand", f2), 0)
        erg = json.loads(self.aus.split("\nHinweis")[0])
        self.assertEqual(erg[0]["status"], "schon_in_dropbox")
        self.assertEqual(erg[0]["hinweis"], "/Alt/R.pdf")



    def _mit_liste(self, *eintraege):
        args = ("anhaenge", "--ordner", "INBOX", "--uid", 1, "--bestand", self._bestand(eintraege))
        self.assertEqual(self.lauf(*args), 0, self.aus)
        return json.loads(self.aus)[0]

    def _melden(self, e, *args, **metadaten):
        beleg = dict(sha256=e["sha256"], status="abgelegt", size=8, rev="123",
                     dropbox_pfad="/Test/Abgelegt.pdf", content_hash=e["content_hash"])
        beleg.update(metadaten)
        datei = self.z / "beleg.json"
        datei.write_text(json.dumps([beleg]), encoding="utf-8")
        return self.lauf("anhang-fertig", "--datei", datei, *args)

    def test_r5_alle_kandidaten_und_identischer_hinter_fremdem(self):
        self._mail_mit_anhang()
        a = dict(path_display="/Alt/R.pdf", size=8)
        b = dict(path_display="/Belege/Umbenannt.pdf", size=8)
        e = self._mit_liste(a, b)
        self.assertEqual(e.get("duplikat_kandidaten"), [a["path_display"], b["path_display"]])
        self.assertNotIn("datei", e)
        self.assertEqual(self.lauf("anhaenge-offen"), 0)
        self.assertNotIn(f"wartet auf {m.NUTZER}", self.aus)
        a["content_hash"] = m.content_hash(b"%PDF-1.3")
        e = self._mit_liste(a, b)
        self.assertEqual(e["duplikat_kandidaten"], [b["path_display"]])
        b["content_hash"] = m.content_hash(b"%PDF-1.4")
        e = self._mit_liste(a, b)
        self.assertEqual((e["status"], e["hinweis"]), ("schon_in_dropbox", b["path_display"]))
        self.assertNotIn("datei", e)

    def test_r5_bereits_abgelegt_erneut_ohne_hash_keine_zweite_kopie(self):
        self._mail_mit_anhang()
        e = self._mit_liste()
        self.assertEqual(self._melden(e), 0)
        e = self._mit_liste(dict(path_display="/Test/Abgelegt.pdf", size=8))
        self.assertEqual(e["status"], "unklar")
        self.assertNotIn("datei", e)
        e = self._mit_liste(dict(path_display="/Test/Abgelegt.pdf", size=8, content_hash=e["content_hash"]))
        self.assertEqual(e["status"], "schon_in_dropbox")
        self.assertNotIn("datei", e)

    def test_r5_verschiedener_hash_loest_sperre(self):
        self._mail_mit_anhang()
        k = dict(path_display="/Test/R.pdf", size=8)
        self.assertEqual(self._mit_liste(k)["status"], "unklar")
        e = self._mit_liste(dict(k, content_hash=m.content_hash(b"%PDF-1.3")))
        self.assertEqual(e["status"], "offen")
        self.assertEqual(Path(e["datei"]).read_bytes(), b"%PDF-1.4")

    def test_r5_kein_umgehen_des_verdachts_ohne_bestand(self):
        self._mail_mit_anhang()
        e = self._mit_liste(dict(path_display="/Test/R.pdf", size=8))
        self.assertEqual(self.lauf("anhaenge", "--ordner", "INBOX", "--uid", 1), 1)
        self.assertEqual(self._melden(e), 1)
        self.assertEqual(m.lade(self.z/"AnhangJournal.json", {})[e["sha256"]]["status"], "unklar")

    def test_r5_manuelle_rueckfrage_bleibt_erhalten(self):
        self._mail_mit_anhang()
        e = self._mit_liste()
        self.assertEqual(self._melden(e, status="unklar", grund="Zuordnung offen"), 0)
        k = dict(path_display="/Test/R.pdf", size=8)
        self._mit_liste(k)
        e = self._mit_liste(dict(k, content_hash=m.content_hash(b"%PDF-1.3")))
        j = m.lade(self.z/"AnhangJournal.json", {})[e["sha256"]]
        self.assertEqual((j["status"],j.get("grund")), ("unklar","Zuordnung offen"))

    def test_r5_keine_inkonsistenten_bestandsdaten(self):
        self.start()
        for k in (".tag", "object_type"):
            self.assertEqual(m._lade_bestand(self._bestand([{k: "folder", "path_display": "/Ordner", "size": 0}])), {})
        for x in ({".tag":"folder","object_type":"file","size":8},{"size":False},{"size":-1},{},
                  {"size":8,"content_hash":""},{"size":8,"path_lower":"/anders.pdf"}):
            with self.subTest(x=x), self.assertRaises(m.Stopp):
                m._lade_bestand(self._bestand([dict(x, path_display="/A.pdf")]))

    def test_r5_keine_leeren_uploadbelege(self):
        self._mail_mit_anhang()
        e = self._mit_liste()
        for ung in (" ", True, {}, []):
            self.assertEqual(self._melden(e,rev=ung), 1)
            self.assertTrue(Path(e["datei"]).is_file())

    def test_r5_rueckdownload_prueft_unabhaengige_datei(self):
        self._mail_mit_anhang()
        e = self._mit_liste()
        datei = Path(e["datei"])
        ziel = self.z / "download.pdf"
        def pruefen(**kw):
            return self._melden(e, "--rueckdownload", ziel, content_hash=None, **kw)
        self.assertEqual(self._melden(e, "--rueckdownload", datei, content_hash=None), 1)
        self.assertEqual(self._melden(e, content_hash=None), 1)
        ziel.write_bytes(b"%PDF-1.3")
        self.assertEqual(pruefen(), 1)
        ziel.unlink()
        ziel.symlink_to(datei)
        self.assertEqual(pruefen(), 1)
        ziel.unlink()
        os.link(datei, ziel)
        self.assertEqual(pruefen(), 1)
        ziel.unlink()
        ziel.write_bytes(datei.read_bytes())
        self.assertEqual(pruefen(rev=""), 1)
        self.assertEqual(self._melden(e, "--rueckdownload", ziel, content_hash="0"*64), 1)
        self.assertTrue(datei.exists())
        self.assertEqual(pruefen(), 0)
        self.assertTrue(ziel.is_file())
        self.assertFalse(datei.exists())

    def test_r5_hash_grenzen_und_symlink(self):
        self.start()
        p = self.z / "Download.bin"
        block = 4*1024*1024
        for n in (0, 1, block-1, block, block+1, 2*block):
            b = b"x"*n
            p.write_bytes(b)
            self.assertEqual(self.lauf("dropbox-hash", "--datei", p), 0)
            self.assertEqual(json.loads(self.aus), {"size":n, "content_hash":m.content_hash(b)})
        l = self.z/"Link"
        l.symlink_to(p)
        self.assertEqual(self.lauf("dropbox-hash", "--datei", l), 1)


class TestRelayLayout(unittest.TestCase):
    # Die beiden anonymisierten Reihenfolgen stammen aus der Diagnose.
    # Werte, Signaturen, Adressen und die nicht benannten Felder sind synthetisch.
    @staticmethod
    def beispiel(variante):
        felder = [
            "Return-Path: <test@example.test>",
            "Envelope-To: test@example.test",
            "Received: from p00-icloudmta-smtpin-sample by p179-mailgateway-smtp-sample",
            "X-Apple-Test: 1", "X-iCloud-Test: 2", "X-Apple-Test: 3",
            "Received: from mx.example.test by p00-icloudmta-smtpin-sample",
            "X-Test: 1", "X-Test: 2", "X-Test: 3",
            "Authentication-Results: bimi.icloud.com; bimi=none",
        ]
        if variante == "A":
            felder += ["BIMI-Location: omitted", "X-Test: 4"]
        felder += [
            "X-Test: 5",
            "Authentication-Results: arc.icloud.com; arc=none",
            "Authentication-Results: dmarc.icloud.com; dmarc=pass header.from=shop.test",
            "X-Test: 6", "X-Test: 7",
            "Authentication-Results: dkim-verifier.icloud.com; dkim=pass header.d=service.test header.s=send header.b=SERV1234",
            "Authentication-Results: dkim-verifier.icloud.com; dkim=pass header.d=shop.test header.s=mail header.b=SHOP1234",
            "Received-SPF: pass (local result)",
            "Authentication-Results: spf.icloud.com; spf=pass smtp.mailfrom=shop.test",
            "DKIM-Signature: v=1; d=shop.test; s=mail; h=from:date; b=SHOP1234abcd",
            "DKIM-Signature: v=1; d=service.test; s=send; h=from:date; b=SERV1234abcd",
        ]
        if variante == "A":
            felder += ["Date: Wed, 16 Dec 2026 18:00:00 +0100"]
        else:
            felder += ["List-ID: <shop.test>", "List-Help: omitted", "Feedback-ID: omitted", "MIME-Version: 1.0"]
        felder += ["From: Info <info_at_shop_test_abc12345_def67890@icloud.com>", "Subject: Test", "", ""]
        return "\r\n".join(felder)

    @staticmethod
    def parse(text):
        return m.email.message_from_bytes(text.encode(), policy=m.email.policy.default)

    def bestaetigt(self, text):
        result = m.header_pruefung(self.parse(text))
        self.assertEqual(result["urteil"], "ok", result["warnungen"])
        self.assertTrue(result["ueber_apple_relay"])
        self.assertEqual(result["originaldomain"], "shop.test")
        self.assertEqual({e["d"] for e in result["dkim_eintraege"]}, {"shop.test", "service.test"})
        self.assertEqual(len(result["dkim_eintraege"]), 2)

    def gesperrt(self, text):
        mail = self.parse(text)
        self.assertEqual(m.header_pruefung(mail)["urteil"], "auffaellig")
        self.assertFalse(m.oneclick_dkim_ok(mail))

    def test_layout_a(self):
        self.bestaetigt(self.beispiel("A"))

    def test_layout_b(self):
        self.bestaetigt(self.beispiel("B"))

    def test_dkim_reihenfolge_und_faltung(self):
        feld = self.beispiel("B").split("\r\n")
        i, j = [n for n, z in enumerate(feld) if z.startswith("Authentication-Results: dkim-")]
        feld[i], feld[j] = feld[j], feld[i]
        self.bestaetigt("\r\n".join(feld).replace(" header.s=", "\r\n\theader.s="))

    def test_kein_ueberqueren_einer_weiteren_empfangsgrenze(self):
        s = self.beispiel("A")
        for zusatz in ("Received: from sender.test by fremd.test", "Received: from mx.test by mx.icloud.com",
                       "From: Fremd <mail@example.test>", "Subject: Ende", "Message-ID: <test@invalid>",
                       "DKIM-Signature: v=1; d=a.test; s=a; h=from; b=abcd"):
            with self.subTest(feld=zusatz.split(":")[0]):
                self.gesperrt(s.replace("X-Test: 6", zusatz))

    def test_unbekannte_pruefstelle_und_fremder_empfaenger(self):
        s = self.beispiel("A")
        self.gesperrt(s.replace("by p00-icloudmta-smtpin-sample", "by fakeicloud.example"))
        self.gesperrt(s.replace("dkim-verifier.icloud.com", "dkim-verifier.icloud.com.test", 1))
        self.gesperrt(s.replace("BIMI-Location: omitted", "Authentication-Results: fremd.test; bimi=pass"))

    def test_metadaten_duerfen_keine_ergebnisse_ersetzen(self):
        s = self.beispiel("B")
        for name in ("dmarc", "spf", "dkim-verifier"):
            with self.subTest(name=name):
                self.gesperrt(s.replace("Authentication-Results: " + name, "X-Authentication-Results: " + name))

    def test_ungueltige_oder_unvollstaendige_zweite_signatur(self):
        s = self.beispiel("A")
        for alt, neu in (("SHOP1234abcd", "SHOP5678abcd"), ("SERV1234abcd", "SERV5678abcd"),
                         ("header.s=mail ", "header.s=wrong "), ("header.b=SHOP1234", "header.b=abc"),
                         ("s=mail; h=from", "s=mail; h=to"), ("SHOP1234abcd", "shop1234abcd")):
            with self.subTest(alt=alt):
                self.gesperrt(s.replace(alt, neu))

    def test_dkim_kollision_statt_zweiter_unabhaengiger_pruefung(self):
        s = self.beispiel("A")
        ursprung = "header.d=service.test header.s=send header.b=SERV1234"
        ziel = "header.d=shop.test header.s=mail header.b=SHOP1234"
        self.gesperrt(s.replace(ursprung, ziel))
        self.gesperrt(s.replace(ursprung, ziel[:-2]))
        self.gesperrt(s.replace("pass "+ursprung, "fail "+ziel))

    def test_doppelte_dmarc_spf_und_falsche_methode(self):
        s = self.beispiel("A")
        self.gesperrt(s.replace("X-Test: 6", "Authentication-Results: dmarc.icloud.com; dmarc=fail header.from=shop.test"))
        self.gesperrt(s.replace("X-Test: 6", "Authentication-Results: spf.icloud.com; spf=fail"))
        self.gesperrt(s.replace("spf.icloud.com; spf=", "spf.icloud.com; dmarc="))
        self.gesperrt(s.replace("dmarc=pass", "dmarc=fail"))

    def test_kein_beliebiges_ueberspringen(self):
        s = self.beispiel("A")
        self.gesperrt(s.replace("X-Test: 6", "Unknown-Header: value"))
        self.gesperrt(s.replace("X-Test: 1", "Authentication-Results: mx.icloud.com; dmarc=pass header.from=shop.test"))
        self.gesperrt(s.replace("X-Test: 6", "Received-SPF: pass"))
        self.gesperrt(s.replace("X-Test: 1", "X-Test: a\r\n" * 100))

    def test_kein_positiver_befund_fuer_fremde_relay_domain(self):
        self.gesperrt(self.beispiel("B").replace("_at_shop_test_", "_at_fremd_test_"))

    def test_oneclick_nur_zugeordnete_unterschrift(self):
        suffix = ":list-unsubscribe:list-unsubscribe-post"
        header = "List-Unsubscribe: <https://example.test/unsub>\r\nList-Unsubscribe-Post: List-Unsubscribe=One-Click\r\n"
        s = self.beispiel("B").replace("Subject:", header + "Subject:")
        fremd = s.replace("s=send; h=from:date", "s=send; h=from:date"+suffix)
        self.assertFalse(m.oneclick_dkim_ok(self.parse(fremd)))
        korrekt = s.replace("s=mail; h=from:date", "s=mail; h=from:date"+suffix)
        self.assertTrue(m.oneclick_dkim_ok(self.parse(korrekt)))


    def ohne_selektor(self, variante="A"):
        # Apple meldet header.d und header.b. Die Signaturen selbst haben weiterhin s=.
        return self.beispiel(variante).replace("header.s=send ", "").replace("header.s=mail ", "")

    def test_apple_ohne_gemeldeten_selektor_a(self):
        self.bestaetigt(self.ohne_selektor())

    def test_apple_ohne_gemeldeten_selektor_b(self):
        self.bestaetigt(self.ohne_selektor("B"))

    def test_ein_gemeldeter_selektor_bleibt_verbindlich(self):
        s = self.beispiel("B")
        for selector in ("mail", "send"):
            with self.subTest(selector=selector):
                ohnes = s.replace(f"header.s={selector} ", "")
                self.bestaetigt(ohnes)
                self.gesperrt(ohnes.replace("header.s=", "header.s=falsch"))

    def test_apple_keine_zuordnung_mit_zu_kurzem_praefix(self):
        for prefix in ("", "S", "SHOP", "SHOP123", "shop1234", "SHOP1235"):
            with self.subTest(laenge=len(prefix)):
                self.gesperrt(self.ohne_selektor().replace("header.b=SHOP1234", "header.b=" + prefix))

    def test_apple_praefix_muss_global_eindeutig_sein(self):
        s = self.ohne_selektor()
        self.gesperrt(s.replace("SERV1234", "SHOP1234"))
        self.gesperrt(s.replace("SERV1234abcd", "SHOP1234efgh").replace("header.b=SERV1234","header.b=SHOP1234efgh"))

    def test_apple_zugeordnete_signatur_braucht_selektor_und_from(self):
        s = self.ohne_selektor()
        self.gesperrt(s.replace("s=mail; ", ""))
        self.gesperrt(s.replace("s=mail;", "s=;"))
        self.gesperrt(s.replace("s=mail; h=from:date", "s=mail; h=date"))

    def test_apple_kein_ausweichen_bei_leerem_oder_falschem_selektor(self):
        s = self.ohne_selektor()
        for wert in ("", '""', "falsch", "send"):
            with self.subTest(wert=wert):
                self.gesperrt(s.replace("header.b=SHOP1234","header.b=SHOP1234 header.s="+wert))

    def test_apple_kein_treffer_bei_vertauschten_domains(self):
        s = self.ohne_selektor("B")
        self.gesperrt(s.replace("header.d=shop.test", "header.d=service.test"))
        self.gesperrt(s.replace("header.d=shop.test ", ""))
        self.gesperrt(s.replace("header.d=service.test", "header.d=other.test"))
        self.gesperrt(s.replace("_at_shop_test_", "_at_fremd_test_"))

    def test_apple_konflikt_selbe_signatur_ohne_selektor(self):
        s = self.ohne_selektor()
        eintrag = "Authentication-Results: dkim-verifier.icloud.com; dkim=fail header.d=shop.test header.b=SHOP1234"
        self.gesperrt(s.replace("Received-SPF:", eintrag+"\r\nReceived-SPF:"))
        self.gesperrt(s.replace("Received-SPF:", eintrag.replace("dkim=fail","dkim=pass")+"\r\nReceived-SPF:"))

    def test_apple_kein_lockern_der_eingangsgrenze(self):
        s = self.ohne_selektor("B")
        self.gesperrt(s.replace("X-Test: 7", "Received: from sender.test by fremd.test"))
        self.gesperrt(s.replace("dkim-verifier.icloud.com", "dkim-verifier.icloud.com.test", 1))
        self.gesperrt(s.replace("dmarc=pass", "dmarc=fail"))
        self.gesperrt(s.replace("dmarc=pass", "dmarc=none"))

    def test_apple_ohne_selektor_kein_neuer_abmeldeweg(self):
        anhang = ":list-unsubscribe:list-unsubscribe-post"
        header = "List-Unsubscribe: <https://example.test/abo>\r\nList-Unsubscribe-Post: List-Unsubscribe=One-Click\r\n"
        s = self.ohne_selektor().replace("Subject:", header + "Subject:")
        fremd = s.replace("s=send; h=from:date", "s=send; h=from:date"+anhang)
        self.bestaetigt(fremd)
        self.assertFalse(m.oneclick_dkim_ok(self.parse(fremd)))
        korrekt = s.replace("s=mail; h=from:date", "s=mail; h=from:date"+anhang)
        self.bestaetigt(korrekt)
        self.assertTrue(m.oneclick_dkim_ok(self.parse(korrekt)))
        self.assertFalse(m.oneclick_dkim_ok(self.parse(korrekt.replace("header.b=SHOP1234", "header.b=SHOP"))))


class TestDirekteAppleMail(unittest.TestCase):
    # Synthetisch. Apple nennt den Selektor nur in der Signatur selbst.
    @staticmethod
    def beispiel():
        return "\r\n".join([
            "Return-Path: <post@brief.example.test>",
            "Envelope-To: test@example.test",
            "Received: from p00-icloudmta-smtpin-sample by p179-mailgateway-smtp-sample",
            "X-Apple-Test: 1", "X-Apple-Test: 2", "X-iCloud-Test: 3",
            "Received: from mx.example.test by p00-icloudmta-smtpin-sample",
            "X-Test: 1", "X-Test: 2", "X-Test: 3",
            "Authentication-Results: bimi.icloud.com; bimi=none",
            "X-Test: 4",
            "Authentication-Results: arc.icloud.com; arc=none",
            "Authentication-Results: dmarc.icloud.com; dmarc=pass header.from=brief.example.test",
            "X-Test: 5", "X-Test: 6",
            "Authentication-Results: dkim-verifier.icloud.com; dkim=pass header.d=example.test header.i=@example.test header.b=Aa1+/Bb2",
            "Received-SPF: pass (local result)",
            "Authentication-Results: spf.icloud.com; spf=pass smtp.mailfrom=post@brief.example.test",
            "DKIM-Signature: v=1; a=rsa-sha256; d=example.test; s=versand; i=@example.test;",
            "\th=from:to:subject:date:message-id; bh=AAAA; b=Aa1+/Bb2abcD",
            "X-Test: 7", "X-Test: 8",
            "Date: Wed, 16 Dec 2026 20:30:00 +0100",
            "From: info@brief.example.test",
            "To: test@example.test",
            "Subject: Mitteilung",
            "Message-ID: <beispiel@example.test>", "", "Text",
        ])

    def auswertung(self, text):
        msg = m.email.message_from_bytes(text.encode(), policy=m.email.policy.default)
        return m.header_pruefung(msg)

    def bestaetigt(self, text):
        e = self.auswertung(text)
        self.assertEqual(e["urteil"], "ok", e["warnungen"])
        self.assertFalse(e["ueber_apple_relay"])
        self.assertEqual([e[k] for k in ("dmarc", "spf", "dkim")], ["pass"] * 3)
        self.assertEqual(e["originaldomain"], "brief.example.test")

    def gesperrt(self, *aenderungen):
        original = self.beispiel()
        for alt, neu in aenderungen:
            with self.subTest(alt=alt, neu=neu):
                self.assertIn(alt, original)
                self.assertEqual(self.auswertung(original.replace(alt, neu))["urteil"], "auffaellig")

    def test_direkt_domain_der_signatur_ist_elterndomain(self):
        self.bestaetigt(self.beispiel())

    def test_direkt_gleiche_domain_faltung_und_anzeigename(self):
        text = self.beispiel().replace("d=example.test", "d=brief.example.test")
        text = text.replace("i=@example.test", "i=@brief.example.test")
        text = text.replace("header.b=Aa1+/Bb2", '\r\n\theader.b = "Aa1+/Bb2"')
        text = text.replace("From: info@brief.example.test", "From: Dienst <info@brief.example.test>")
        self.bestaetigt(text)

    def test_direkt_dmarc_muss_exakt_passen(self):
        self.gesperrt(("dmarc=pass", "dmarc=none"), ("dmarc=pass", "dmarc=fail"),
                       ("header.from=brief.example.test", "header.from=example.test"),
                       ("header.from=brief.example.test", "header.from=fremd.test"),
                       ("header.from=", "header.from=fremd.test header.from="))

    def test_direkt_spf_muss_exakt_passen(self):
        self.gesperrt(("spf=pass", "spf=softfail"), ("spf=pass", "spf=fail"),
                       ("smtp.mailfrom=post@brief.example.test", "smtp.mailfrom=post@example.test"),
                       ("smtp.mailfrom=post@brief.example.test", "smtp.mailfrom=post@brief.example.test.fake"),
                       ("smtp.mailfrom=post@brief.example.test", ""))

    def test_direkt_dkim_ist_unverzichtbar(self):
        self.gesperrt(("dkim=pass", "dkim=none"), ("dkim=pass", "dkim=fail"),
                       ("header.d=example.test", "header.d=fremd.test"),
                       ("d=example.test", "d=fremd.test"), ("h=from:", "h="),
                       ("s=versand;", ""), ("s=versand;", "s=;"), ("s=versand;", "s=bad!;"))

    def test_direkt_selektor_nie_ignorieren(self):
        self.bestaetigt(self.beispiel().replace("header.b=", "header.s=versand header.b="))
        for wert in ("", "falsch", '""', "versand header.s=anders"):
            self.gesperrt(("header.b=", "header.s=" + wert + " header.b="))

    def test_direkt_praefix_genau_und_lang_genug(self):
        for wert in ("", "Aa1+", "Aa1+/Bb", "aa1+/Bb2", "Aa1+/Bb3", "Aa1+/Bb2aBcD", "Aa1+/Bb2!"):
            self.gesperrt(("header.b=Aa1+/Bb2", "header.b=" + wert))
        self.bestaetigt(self.beispiel().replace("header.b=Aa1+/Bb2", "header.b=Aa1+/Bb2abcD"))

    def test_direkt_ungueltige_parameter_gesperrt(self):
        for wert in ('"Aa1+/Bb2', 'Aa1+/Bb2"', '<Aa1+/Bb2>', '<"Aa1+/Bb2">'):
            self.gesperrt(("header.b=Aa1+/Bb2", "header.b=" + wert))
        self.gesperrt(("header.d=example.test", "header.d=<example.test>"),
                       ("header.b=Aa1+/Bb2", "header.b=Aa1+/Bb2 header.b=Aa1+/Bb2"))

    def test_direkt_kein_mehrdeutiger_praefix(self):
        for dom in ("example.test", "fremd.test"):
            sig = f"DKIM-Signature: d={dom}; s=zweite; h=from; b=Aa1+/Bb2ZZZZ"
            self.gesperrt(("X-Test: 7", sig))

    def test_direkt_identitaet(self):
        self.gesperrt(("header.i=@example.test", "header.i=@fremd.test"),
                       ("i=@example.test", "i=@fremd.test"),
                       ("header.i=@example.test", "header.i=@example.test header.i=@fremd.test"))
        self.bestaetigt(self.beispiel().replace("header.i=@example.test ", ""))

    def test_direkt_eindeutiger_absender(self):
        self.gesperrt(("From: info@", "From: info@brief.example.test\r\nFrom: info@"),
                       ("From: info@", "From: info@brief.example.test, person@"),
                       ("From: info@", "From: person@fremd.test, info@"))

    def test_direkt_nur_am_apple_eingang(self):
        self.gesperrt(("X-Test: 3", "Received: from mail.test by fremd.test"),
                       ("X-Test: 5", "Received: from fremd.test by mx.icloud.com"),
                       ("X-Test: 6", "Subject: Kopfende"),
                       ("by p00-icloudmta-smtpin-sample", "by p12-icloudmta-smtpin-sample"),
                       ("dkim-verifier.icloud.com;", "dkim-verifier.icloud.com.example;"),
                       ("bimi.icloud.com; bimi=none", "fremd.test; bimi=none"))

    def test_direkt_kein_zweiter_befund_fuer_dieselbe_signatur(self):
        zeile = next(z for z in self.beispiel().splitlines() if "dkim=pass" in z)
        for status in ("pass", "fail", "temperror"):
            self.gesperrt((zeile, zeile + "\r\n" + zeile.replace("pass", status)))

    def test_direkt_keine_zusaetzliche_one_click_freigabe(self):
        text = self.beispiel().replace("h=from:", "h=from:list-unsubscribe:list-unsubscribe-post:")
        text = text.replace("Subject:", "List-Unsubscribe: <https://example.test/abo>\r\n"
                             "List-Unsubscribe-Post: List-Unsubscribe=One-Click\r\nSubject:")
        self.bestaetigt(text)
        msg = m.email.message_from_bytes(text.encode(), policy=m.email.policy.default)
        self.assertFalse(m.oneclick_dkim_ok(msg))


class TestDirektAblauf(MailTestBasis):
    def test_apple_direkt_vorschau_und_journal_am_testserver(self):
        self.start(move=True, move_capability=True)
        roh = TestDirekteAppleMail.beispiel().encode()
        self.s.neu("INBOX", roh)
        self.s.neu("INBOX", roh.replace(b"header.b=Aa1+", b"header.b=aa1+"))
        self.assertEqual(self.lauf("pruefen"), 0, self.aus)
        a, b = self.liste()
        self.assertEqual((a["echtheit"]["urteil"], b["echtheit"]["urteil"]), ("ok", "auffaellig"))
        self.assertEqual(self.entscheide((b, "aussortieren", "newsletter")), 1)
        self.assertEqual(self.entscheide((a, "aussortieren", "newsletter")), 0)
        self.assertEqual(self.lauf("verschieben"), 0)
        self.assertFalse(any(c.startswith(("UID MOVE", "CREATE")) for c in self.s.befehle))
        self.assertEqual(self.lauf("verschieben", "--ausfuehren"), 0, self.aus)
        verlauf = m.lade(self.z/"Verlauf.json", {})
        self.assertEqual(verlauf[a["instanz_id"]]["status"], "verschoben")
        self.assertEqual(set(self.s.ordner["INBOX"]["mails"]), {2})
        self.assertEqual(self.s.ordner["Gefiltert"]["mails"][1][0], roh)
        self.assertEqual(sum(c.startswith("UID MOVE") for c in self.s.befehle), 1)
        self.assertFalse(any(c.startswith(("EXPUNGE", "UID EXPUNGE", "UID COPY", "UID STORE")) for c in self.s.befehle))

    def zwei_offene(self):
        self.start()
        roh = TestDirekteAppleMail.beispiel().encode()
        # Selbst zwei bytegleiche Exemplare müssen getrennt bleiben.
        self.s.neu("INBOX", roh)
        self.s.neu("INBOX", roh)
        self.assertEqual(self.lauf("pruefen"), 0)
        a, b = self.liste()
        self.assertEqual(a["sha256"], b["sha256"])
        self.assertNotEqual(a["instanz_id"], b["instanz_id"])
        self.assertEqual(self.entscheide((a, "aussortieren", "newsletter"),
                                        (b, "aussortieren", "newsletter")), 0)
        return a["instanz_id"], b["instanz_id"]

    def test_nur_instanz_auch_bei_identischen_mails(self):
        a, b = self.zwei_offene()
        args = ("verschieben", "--nur-instanz", b)
        self.assertEqual(self.lauf(*args), 0)
        self.assertIn("1 Mail würde", self.aus)
        self.assertFalse(any(c.startswith(("CREATE", "UID MOVE")) for c in self.s.befehle))
        self.assertEqual(self.lauf(*args, "--ausfuehren"), 0, self.aus)
        self.assertEqual(set(self.s.ordner["INBOX"]["mails"]), {1})
        verlauf = m.lade(self.z/"Verlauf.json", {})
        self.assertEqual((verlauf[a]["status"], verlauf[b]["status"]), ("offen", "verschoben"))
        self.assertEqual(self.lauf(*args, "--ausfuehren"), 1)
        self.assertEqual(sum(c.startswith("UID MOVE") for c in self.s.befehle), 1)

    def test_nur_instanz_ohne_treffer_oder_vertauscht(self):
        a, b = self.zwei_offene()
        self.assertEqual(self.lauf("verschieben", "--nur-instanz", a, "--nur-instanz", b, "--ausfuehren"), 1)
        for wert in ("", "INBOX", a[-64:], a + "x"):
            self.assertEqual(self.lauf("verschieben", "--nur-instanz", wert, "--ausfuehren"), 1)
        verlauf = m.lade(self.z/"Verlauf.json", {})
        verlauf[b]["uid"] = verlauf[a]["uid"]
        m.schreibe(self.z/"Verlauf.json", verlauf)
        self.assertEqual(self.lauf("verschieben", "--nur-instanz", b, "--ausfuehren"), 1)
        self.assertFalse(any(c.startswith(("CREATE", "UID MOVE")) for c in self.s.befehle))

    def test_nur_instanz_kein_umgehen_eines_anderen_transfers(self):
        a, b = self.zwei_offene()
        verlauf = m.lade(self.z/"Verlauf.json", {})
        for unklar in ({"status": "in_arbeit"}, {"status": "fehler", "transfer": {"phase": "vor_move"}}):
            verlauf[a].update(unklar)
            m.schreibe(self.z/"Verlauf.json", verlauf)
            self.assertEqual(self.lauf("verschieben", "--nur-instanz", b, "--ausfuehren"), 1)
        self.assertFalse(any(c.startswith(("CREATE", "UID MOVE")) for c in self.s.befehle))


class TestOhneDmarcRegel(unittest.TestCase):
    """dmarc=none: Die Domain hat keine DMARC-Regel, Apple nennt keinen Selektor.

    Aufbau wie bei einer echten Hide-My-Email-Mail vom 19.12.2026 (Debug-Fall), alle Werte synthetisch.
    Belegt nur, wenn SPF und jedes DKIM-Ergebnis exakt für die Ursprungsdomain bestehen.
    """
    VON = "Shop Pay <pay_at_shop_test_abc12345_def67890@icloud.com>"

    @classmethod
    def beispiel(cls, von=None):
        return "\r\n".join([
            "Return-path: <no-reply_at_shop_test_xyz98765_def67890@icloud.com>",
            "Original-recipient: rfc822;test@example.test",
            "Received: from p00-icloudmta-smtpin-sample by p179-mailgateway-smtp-sample (mailgateway 1) with SMTP id x",
            "X-Apple-MoveToFolder: INBOX", "X-Apple-Action: MOVE_TO_FOLDER/INBOX", "X-Apple-UUID: x",
            "Received: from mta1.versand.example.test (mta1.versand.example.test [192.0.2.10]) by "
            "p00-icloudmta-smtpin-sample (Postfix) with ESMTPS id A1",
            "X-ICL-RepId: x", "X-ICL-Info: x", "X-ICL-Score: 0",
            'Authentication-Results: bimi.icloud.com; bimi=skipped reason="insufficient dmarc"',
            "X-ARC-Info: policy=fail",
            "Authentication-Results: arc.icloud.com; arc=none",
            "Authentication-Results: dmarc.icloud.com; dmarc=none header.from=shop.test",
            "X-DMARC-Policy: v=none", "X-DMARC-Info: none",
            "Authentication-Results: dkim-verifier.icloud.com; dkim=pass header.d=shop.test header.i=@shop.test header.b=Shop5678",
            "Received-SPF: pass (spf.icloud.com: domain of no-reply@shop.test designates 192.0.2.10 as permitted sender)",
            "Authentication-Results: spf.icloud.com; spf=pass (spf.icloud.com: domain of no-reply@shop.test "
            "designates 192.0.2.10 as permitted sender) smtp.mailfrom=no-reply@shop.test",
            "Received: from relay2.versand.example.test by relay1.versand.example.test with ESMTPS id B2",
            "DKIM-Signature: v=1; a=rsa-sha256; c=relaxed/relaxed; d=shop.test; s=versand; t=1;",
            "\tbh=AAAA; h=Date:From:Reply-To:To:Subject; b=Shop5678abcdEFGH",
            "Received: from app.shop.test by relay2.versand.example.test with ESMTPSA id C3",
            "Date: Sat, 19 Dec 2026 14:33:16 +0100",
            "From: " + (von or cls.VON),
            "Reply-To: hilfe_at_dienst_test_qwe45678_def67890@icloud.com",
            "To: test@example.test",
            "Message-ID: <beispiel@shop.test>",
            "Subject: Zahlung bestätigt",
            "MIME-Version: 1.0", "", "Text",
        ])

    @staticmethod
    def auswertung(text):
        return m.header_pruefung(m.email.message_from_bytes(text.encode(), policy=m.email.policy.default))

    def test_hide_my_email_ohne_dmarc_regel_ist_belegt(self):
        e = self.auswertung(self.beispiel())
        self.assertEqual((e["urteil"], e["beleg"]), ("ok", "absender"), e["warnungen"])
        self.assertEqual((e["dmarc"], e["spf"], e["dkim"], e["originaldomain"]), ("none", "pass", "pass", "shop.test"))
        self.assertTrue(e["ueber_apple_relay"])
        self.assertTrue(m.anhaenge_erlaubt(e))
        self.assertTrue(m.echtheit_voll(e))

    def test_jede_abweichung_bleibt_auffaellig(self):
        s = self.beispiel()
        spf = "smtp.mailfrom=no-reply@shop.test"
        dkim = "dkim=pass header.d=shop.test header.i=@shop.test header.b=Shop5678"
        fremde = ("Authentication-Results: dkim-verifier.icloud.com; dkim=pass header.d=dienst.test header.b=Dien1234\r\n"
                  "Received-SPF:")
        faelle = {
            "SPF für Bounce-Domain": (spf, "smtp.mailfrom=bounce@bounces.versand.example.test"),
            "SPF für Unterdomain": (spf, "smtp.mailfrom=no-reply@mail.shop.test"),
            "SPF softfail": ("spf=pass (spf", "spf=softfail (spf"),
            "SPF fail": ("spf=pass (spf", "spf=fail (spf"),
            "SPF none": ("spf=pass (spf", "spf=none (spf"),
            "DKIM für Unterdomain": (dkim, dkim.replace("header.d=shop.test", "header.d=mail.shop.test")),
            "DKIM fail": (dkim, dkim.replace("dkim=pass", "dkim=fail")),
            "DKIM neutral": (dkim, dkim.replace("dkim=pass", "dkim=neutral")),
            "DKIM mit Selektor eines anderen Schlüssels": (dkim, dkim + " header.s=anders"),
            "zusätzliche Signatur eines Dritten": ("Received-SPF:", fremde),
            "DMARC fail": ("dmarc=none", "dmarc=fail"),
            "DMARC temperror": ("dmarc=none", "dmarc=temperror"),
            "DMARC permerror": ("dmarc=none", "dmarc=permerror"),
            "DMARC für fremde Domain": ("dmarc=none header.from=shop.test", "dmarc=none header.from=fremd.test"),
            "zweite DMARC-Zeile": ("X-DMARC-Policy: v=none",
                                   "Authentication-Results: dmarc.icloud.com; dmarc=none header.from=shop.test"),
            "Relay-Adresse für fremde Domain": ("pay_at_shop_test_", "pay_at_fremd_test_"),
            "Signaturanfang zu kurz": ("header.b=Shop5678", "header.b=Shop567"),
            "Signatur ohne From": ("h=Date:From:Reply-To", "h=Date:Reply-To"),
            "Signatur einer Unterdomain": ("d=shop.test; s=versand", "d=mail.shop.test; s=versand"),
            "zweite Signatur mit gleichem Anfang": ("\tbh=AAAA; h=Date:From:Reply-To:To:Subject; b=Shop5678abcdEFGH",
                                                    "\tbh=AAAA; h=Date:From:Reply-To:To:Subject; b=Shop5678abcdEFGH\r\n"
                                                    "DKIM-Signature: v=1; d=shop.test; s=zwei; h=from; b=Shop5678zzzz"),
            "Apple-Block unter fremder Zustellung": ("X-ICL-RepId: x", "Received: from fremd.test by mx.fremd.test\r\nX-ICL-RepId: x"),
            "SPF-Zeile fehlt": ("Authentication-Results: spf.icloud.com; spf=pass", "X-SPF: spf=pass"),
        }
        for name, (alt, ersatz) in faelle.items():
            with self.subTest(name):
                self.assertEqual(s.count(alt), 1, alt)
                self.assertEqual(self.auswertung(s.replace(alt, ersatz))["urteil"], "auffaellig")

    def test_kein_neuer_abmeldeweg(self):
        kopf = "List-Unsubscribe: <https://shop.test/abo>\r\nList-Unsubscribe-Post: List-Unsubscribe=One-Click\r\nSubject:"
        s = self.beispiel().replace("Subject:", kopf)
        msg = m.email.message_from_bytes(s.encode(), policy=m.email.policy.default)
        self.assertEqual(m.header_pruefung(msg)["urteil"], "ok")
        self.assertFalse(m.oneclick_dkim_ok(msg))
        # Auch eine Signatur über beide Abmeldefelder öffnet über diese Ausnahme keinen One-Click-Weg.
        s = s.replace("h=Date:From:Reply-To:To:Subject", "h=Date:From:To:Subject:List-Unsubscribe:List-Unsubscribe-Post")
        msg = m.email.message_from_bytes(s.encode(), policy=m.email.policy.default)
        self.assertEqual(m.header_pruefung(msg)["urteil"], "ok")
        self.assertFalse(m.oneclick_dkim_ok(msg))

    def test_direkte_mail_ohne_dmarc_regel(self):
        direkt = self.beispiel("Shop <pay@shop.test>")
        e = self.auswertung(direkt)
        self.assertEqual((e["urteil"], e["beleg"], e["dmarc"]), ("ok", "absender", "none"), e["warnungen"])
        self.assertFalse(e["ueber_apple_relay"])
        faelle = {
            "Signatur der übergeordneten Domain": [("header.d=shop.test", "header.d=example.test"),
                                                   ("header.i=@shop.test", "header.i=@example.test"),
                                                   ("d=shop.test; s=versand", "d=example.test; s=versand"),
                                                   ("pay@shop.test", "pay@brief.example.test"),
                                                   ("header.from=shop.test", "header.from=brief.example.test"),
                                                   ("no-reply@shop.test", "no-reply@brief.example.test")],
            "SPF nur für Bounce-Domain": [("smtp.mailfrom=no-reply@shop.test", "smtp.mailfrom=b@bounces.shop.test")],
            "DMARC für andere Domain": [("header.from=shop.test", "header.from=fremd.test")],
        }
        for name, ersetzungen in faelle.items():
            with self.subTest(name):
                text = direkt
                for alt, ersatz in ersetzungen:
                    self.assertIn(alt, text)
                    text = text.replace(alt, ersatz)
                self.assertEqual(self.auswertung(text)["urteil"], "auffaellig")
        # Mit DMARC-pass bleibt die bisherige, weitere Regel für die übergeordnete Domain bestehen.
        text = direkt.replace("dmarc=none", "dmarc=pass")
        for alt, ersatz in faelle["Signatur der übergeordneten Domain"]:
            text = text.replace(alt, ersatz)
        self.assertEqual(self.auswertung(text)["urteil"], "ok")


class TestBestandsvertrag(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.z = self.root/"state"
        self.pages = self.root/"pages"
        self.pages.mkdir()
        self.spec = m._DROPBOX
        self.top = self.spec.root.rstrip("/")
        self.dest = self.root/"result.json"
        self.entry = {"kind":"file", self.spec.path:self.top+"/a.txt", "id":"a", "rev":"r1", "size":4}
        self.meta = {**self.spec.scope, "entry":self.entry}
        self.args = ["bestand", "--seiten", self.pages, "--ausgabe", self.dest]
        self.data = self.root/"data"
        self.data.write_bytes(b"test")

    def cli(self, *args):
        extra = []
        with contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(io.StringIO()) as err, \
             mock.patch.object(m, "passwort", side_effect=AssertionError), \
             mock.patch.object(m, "sitzung", side_effect=AssertionError):
            result = m.main(list(map(str, [*extra, "--zustand", self.z, *args])))
        self.stdout, self.stderr = out.getvalue(), err.getvalue()
        self.assertFalse(self.z.exists())
        return result

    def request(self):
        self.assertEqual(self.cli(*self.args), 3, self.stderr)
        self.assertFalse(self.dest.exists())
        r = json.loads(self.stdout)
        self.assertEqual(r["status"], "anfrage")
        self.assertNotIn("entries", r)
        self.assertIs(r["request"]["recursive"], False)
        return r["request"], self.pages/r["seite"]

    def save(self, request, name, entries, more=False, **kw):
        name.write_text(json.dumps({"request":request,"entries":entries,"has_more":more, **kw}), encoding="utf-8")

    def test_seiten_und_unterordner_vor_zugriff_filtern(self):
        a, pa = self.request()
        self.assertEqual(a["folder"], self.spec.root)
        def folder(name):
            return {self.spec.path:self.top+"/"+name,"kind":"folder", "id":name}
        blocked = "Alte-Backups"
        parent, child = ("Archiv","Sicherungen")
        self.save(a, pa, [folder(blocked.upper()), folder(parent)], True, cursor="c1")
        b, pb = self.request()
        self.assertEqual((b["folder"], b["cursor"]), (self.spec.root, "c1"))
        self.save(b, pb, [self.entry], cursor="last")
        c, pc = self.request()
        self.assertEqual((c["folder"], c["folder_id"], c["cursor"]), (self.top+"/"+parent, parent, None))
        self.save(c, pc, [folder(parent+"/"+child), {self.spec.path:c["folder"]+"/b", "kind":"file", "size":4}])
        self.assertEqual(self.cli(*self.args), 0, self.stderr)
        raw = json.loads(self.dest.read_text(encoding="utf-8"))
        self.assertEqual((raw["pages"], len(raw["entries"])), (3,3))
        self.assertIs(raw["has_more"], False)
        self.assertIsNone(raw["entries"][-1]["rev"])
        self.assertIsNone(raw["entries"][-1]["id"])
        result = m.inventar.inventory(raw, self.spec)
        self.assertEqual(len(result.ohne_hash), 2)
        self.assertEqual(result.versionen[self.entry[self.spec.path]]["rev"], "r1")
        self.assertEqual(self.cli(*self.args), 1)
        self.assertEqual(json.loads(self.dest.read_text(encoding="utf-8")), raw)

    def test_keine_fremde_seite_keine_endlosschleife(self):
        a, pa = self.request()
        for change in ({"folder":"/wrong"}, {"recursive":True}, {"provider":"other"}, {"cursor":"c1"}):
            self.save(a | change, pa, [])
            self.assertEqual(self.cli(*self.args), 1)
        self.save(a, pa, [], True, cursor="c1")
        b, pb = self.request()
        self.save(b, pb, [], True, cursor="c1")
        self.assertEqual(self.cli(*self.args), 1)
        self.assertFalse(self.dest.exists())

    def test_teilseiten_und_unerwartete_folgeseiten(self):
        a, pa = self.request()
        for kw in (dict(more=True), dict(more=0), dict(nextPageToken="more"), dict(truncated=True),
                   dict(incompleteSearch=True), dict(error="denied"), dict(vollstaendig=False)):
            self.save(a, pa, [], **kw)
            self.assertEqual(self.cli(*self.args), 1, kw)
        self.save(a, pa, [self.entry])
        with self.assertRaises(m.inventar.Fehler):
            m.inventar.inventory(m.inventar.read(pa), self.spec)
        self.save(a, self.pages/"000003.json", [])
        self.assertEqual(self.cli(*self.args), 1)
        self.save(a, self.pages/"000002.json", [])
        self.assertEqual(self.cli(*self.args), 1)
        self.assertFalse(self.dest.exists())

    def test_unzulaessige_dateien(self):
        a, pa = self.request()
        path = self.spec.path
        for change in ({"id":""}, {"rev":0}, {"size":False}, {"kind":"shortcut"}, {"kind":"folder"},
                       {"remote_sha256":"a"*64}, {"content_hash":""}, {"download_proof":{}},
                       {path:self.top+"/b/c"}, {path:self.top+"/.."}, {path:self.top+"/ x"},
                       {"path_lower":"/wrong"}, {"path":"/wrong"}):
            self.save(a, pa, [self.entry | change])
            self.assertEqual(self.cli(*self.args), 1, change)
        for other in ({"id":"b", path:self.top+"/A.txt"}, {path:self.top+"/b"}):
            self.save(a, pa, [self.entry, self.entry | other])
            self.assertEqual(self.cli(*self.args), 1)
        pa.write_text('{"entries":[],"has_more":true,"has_more":false}', encoding="utf-8")
        self.assertEqual(self.cli(*self.args), 1)
        self.assertFalse(self.dest.exists())

    def test_ungueltige_dateipfade_und_symlinks(self):
        a, pa = self.request()
        self.save(a, pa, [self.entry])
        outside = self.root/"outside.json"
        pa.rename(outside)
        pa.symlink_to(outside)
        self.assertEqual(self.cli(*self.args), 1)
        pa.unlink()
        self.save(a, pa, [self.entry])
        self.dest.symlink_to(self.root/"missing")
        self.assertEqual(self.cli(*self.args), 1)
        self.assertFalse((self.root/"missing").exists())

    def setup_download(self):
        req, page = self.request()
        self.save(req, page, [self.entry])
        self.assertEqual(self.cli(*self.args), 0)
        self.before, self.after = self.root/"before.json", self.root/"after.json"
        for p in (self.before, self.after):
            p.write_text(json.dumps(self.meta), encoding="utf-8")
        self.new = self.root/"new.json"
        self.check = ["bestand-hash", "--bestand", self.dest, "--ausgabe", self.new,
                      "--datei", self.data, "--vorher", self.before, "--nachher", self.after]

    def test_cache_nur_bei_exakter_bindung(self):
        self.setup_download()
        self.assertEqual(self.cli(*self.check), 0, self.stderr)
        raw = m.inventar.read(self.new)
        h = m.content_hash(b"test")
        self.assertEqual(raw["entries"][0]["content_hash"], h)
        self.assertEqual(m.inventar.inventory(raw, self.spec), {(h,4): self.entry[self.spec.path]})
        for change in ({}, {"id":"b"}, {"rev":"r2"}, {"rev":None}, {"size":5}, {self.spec.path:self.top+"/z"}):
            req = m.inventar.read(self.pages/"000001.json")["request"]
            self.save(req, self.pages/"000001.json", [self.entry | change])
            p = self.root/"fresh.json"
            self.assertEqual(self.cli(*self.args[:-1], p, "--cache", self.new), 0, self.stderr)
            e = m.inventar.read(p)["entries"][0]
            self.assertEqual(e.get("content_hash"), None if change else h)
            p.unlink()
        self.save(req, self.pages/"000001.json", [dict(self.entry, content_hash="b"*64)])
        self.assertEqual(self.cli(*self.args[:-1], p, "--cache", self.new), 1)

    def test_kein_download_hash_bei_unklarer_version(self):
        self.setup_download()
        for change in ({"id":None}, {"id":"b"}, {"rev":"new"}, {"size":0}, {"content_hash":"0"*64},
                       {self.spec.path:self.top+"/other"}):
            self.after.write_text(json.dumps(dict(self.meta, entry=self.entry | change)), encoding="utf-8")
            self.assertEqual(self.cli(*self.check), 1, change)
        self.after.write_text(json.dumps(dict(self.meta, provider="other")), encoding="utf-8")
        self.assertEqual(self.cli(*self.check), 1)
        self.after.write_text(json.dumps(self.meta), encoding="utf-8")
        self.assertEqual(self.cli(*self.check[:-1], self.before), 1)
        self.data.write_bytes(b"other")
        self.assertEqual(self.cli(*self.check), 1)
        self.assertFalse(self.new.exists())

    def test_beschaedigter_bestand_keine_freigabe(self):
        self.setup_download()
        self.assertEqual(self.cli(*self.check), 0)
        raw = m.inventar.read(self.new)
        raw["entries"][0]["rev"] = "r2"
        with self.assertRaises(m.inventar.Fehler):
            m.inventar.inventory(raw, self.spec)
        raw["inventory_sha256"] = m.inventar._checksum(raw)
        with self.assertRaises(m.inventar.Fehler):
            m.inventar.inventory(raw, self.spec)
        with self.assertRaises(m.inventar.Fehler):
            m.inventar.collect(self.spec, lambda q: {}, {"entries":[], "has_more":False})

    def test_drive_oder_anderer_connector_mit_root_id(self):
        spec = m.inventar.Spec("google_drive", "/Mail", "root")
        folder = {"kind":"folder", "path":"/Mail/Sub", "id":"dir"}
        item = {"kind":"file", "path":"/Mail/Sub/A", "size":4, "id":"f", "rev":"r1"}
        def fetch(q):
            entries = [folder] if q["folder_id"] == "root" else [item]
            return {"request":q, "entries":entries, "has_more":False}
        raw = m.inventar.collect(spec, fetch)
        meta = {**spec.scope, "entry":item}
        digest = hashlib.sha256(b"test").hexdigest()
        updated = m.inventar.bind_download(spec, raw, meta, meta, lambda: {"size":4,"remote_sha256":digest})
        self.assertEqual(m.inventar.inventory(updated, spec), {(digest,4):"/Mail/Sub/A"})
        with self.assertRaises(m.inventar.Fehler):
            m.inventar.inventory(updated, m.inventar.Spec("google_drive", "/Mail", "other"))
        folder.pop("id")
        with self.assertRaises(m.inventar.Fehler):
            m.inventar.collect(spec, fetch)


class TestVorab(unittest.TestCase):
    def test_vorab_offline_ohne_konto_oder_journal(self):
        with mock.patch.object(m, "passwort", side_effect=AssertionError), \
             mock.patch.object(m, "sitzung", side_effect=AssertionError), \
             mock.patch.object(m, "schreibe", side_effect=AssertionError), \
             contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(m.main(["--vorab"]), 0)
            self.assertIn("6/6", out.getvalue())
            self.assertIn(m.VERSION, out.getvalue())
            self.assertTrue(out.getvalue().isascii())  # Der Updater ruft das in jeder Umgebung auf.

    def test_vorab_fehlende_leere_oder_veraenderte_daten(self):
        with tempfile.TemporaryDirectory() as temp, contextlib.redirect_stderr(io.StringIO()):
            p = Path(temp)/"fixtures.json"
            original = m._FIXTURES.read_bytes()
            with mock.patch.object(m, "_FIXTURES", p):
                self.assertEqual(m.main(["--vorab"]), 1)
                for data in (b"{}", original.replace(b"SHOP1234", b"OTHER123")):
                    p.write_bytes(data)
                    self.assertEqual(m.main(["--vorab"]), 1)

    def test_vorab_erkennt_fehlentscheidung(self):
        pruefe = m.header_pruefung
        def fehler(mail):
            e = pruefe(mail)
            e["urteil"] = "ok"
            return e
        with mock.patch.object(m, "header_pruefung", fehler), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(m.main(["--vorab"]), 1)

    def test_vorab_darf_keinen_schreibbefehl_begleiten(self):
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as ex:
            m.main(["--vorab", "move-test", "--ausfuehren"])
        self.assertEqual(ex.exception.code, 2)

    def test_zustandsautomat_luecken_und_widerspruch(self):
        relay = TestRelayLayout()
        text = relay.ohne_selektor()
        for alt, neu in (
                ("dmarc=pass", "dmarc=pass dmarc=fail"),
                ("dmarc=pass", "dmarc=pass header.from=other.test"),
                ("Received-SPF:", "Received-SPF: x\r\nReceived-SPF:"),
                ("DKIM-Signature:", "Other: x\r\nAuthentication-Results: spf.icloud.com; spf=fail\r\nDKIM-Signature:"),
                ("X-Test: 7", "Received: from a.test by p00-icloudmta-smtpin-sample"),
                ("X-Test: 7", "X-Test: 7\r\n" * 40)):
            with self.subTest(feld=alt):
                self.assertIn(alt, text)
                relay.gesperrt(text.replace(alt, neu, 1))

    def test_nur_verknuepfte_apple_hops(self):
        relay = TestRelayLayout()
        z = "Received: from p179-mailgateway-smtp-sample by mx.icloud.com\r\nX-Trace: ok\r\n"
        relay.bestaetigt(z + relay.ohne_selektor())
        relay.gesperrt(z.replace("p179-", "p180-") + relay.ohne_selektor())

    def test_keine_produktion_im_testmodus(self):
        with mock.patch.dict(os.environ, {"ICLOUD_MAIL_TESTMODUS": "1", "ICLOUD_MAIL_TESTSERVER": ""}), \
             mock.patch.object(m, "passwort", side_effect=AssertionError), self.assertRaises(m.Stopp):
            m.verbinde(None)

    def test_kein_testtransport_aus_umgebungsvariablen(self):
        with mock.patch.dict(os.environ, {"ICLOUD_MAIL_TESTMODUS": "1", "ICLOUD_MAIL_TESTSERVER": "127.0.0.1:42"}), \
             mock.patch.object(m, "passwort", side_effect=AssertionError), self.assertRaises(m.Stopp):
            m.verbinde(None)

    def test_passwortdatei_ist_nur_notloesung(self):
        with tempfile.TemporaryDirectory() as td, mock.patch.dict(os.environ, {
                "ICLOUD_APP_PASSWORT": "", "ICLOUD_ALLOW_PASSWORD_FILE": ""}):
            root = Path(td)
            p = root/"zugang.json"
            p.write_text(json.dumps({"icloud_app_passwort": PW}), encoding="utf-8")
            p.chmod(0o600)

            self.assertEqual(m.passwort(root), PW)
            # Die Klartext-Datei ist dabei verschlüsselt ersetzt worden und bleibt lesbar.
            self.assertNotIn(PW, p.read_text(encoding="utf-8"))
            self.assertIn("app_kennwort_verschluesselt", p.read_text(encoding="utf-8"))
            self.assertEqual(m.passwort(root), PW)
            alias = root/"alias"
            os.link(p, alias)
            with self.assertRaises(m.Stopp):
                m.passwort(root)
            p.unlink()
            p.symlink_to(alias)
            with self.assertRaises(m.Stopp):
                m.passwort(root)
            os.environ["ICLOUD_APP_PASSWORT"] = PW
            self.assertEqual(m.passwort(root), PW)


class TestMoveNachweis(MailTestBasis):
    def test_fremde_deleted_sperrt_auch_fortsetzung_vor_hinweg(self):
        self.einrichten()
        self.altstand()
        flags = self.s.ordner["INBOX"]["mails"][1][1]
        flags.add(r"\Deleted")
        vorher = self.protokoll.read_bytes()
        self.assertEqual(self.fortsetzen(True), 1)
        self.assertEqual(self.protokoll.read_bytes(), vorher)
        self.assertIn(r"\Deleted", flags)
        self.assertFalse(self.befehle())

    def einrichten(self, **kw):
        self.start(move_capability=False, **kw)
        self.s.ordner["Gefiltert"] = {"val": 99, "next": 30, "modseq": 1, "attrs": [], "mails": {}}
        self.s.neu("INBOX", b"real\r\n\r\nnot a test", [r"\Answered"])
        self.s.neu("Gefiltert", b"old\r\n\r\nnot a test", [r"\Flagged"])
        self.protokoll = self.z/"MoveNachweis.json"

    def probe(self):
        return self.lauf("move-test", "--ausfuehren")

    def befehle(self):
        return [b for b in self.s.befehle if b.startswith(("APPEND", "UID MOVE"))]

    def header_suchen(self):
        ordner, erg = None, []
        for b in self.s.befehle:
            m_ord = re.fullmatch(r'(?:EXAMINE|SELECT) "([^"]+)"', b)
            if m_ord:
                ordner = m_ord[1]
            elif b.startswith("UID SEARCH HEADER "):
                erg.append((ordner, b))
        return erg

    def sauber(self):
        self.assertFalse(any(re.search(r"\b(CREATE|EXPUNGE|COPY|STORE|CLOSE|DELETE)\b", b)
                             for b in self.s.befehle))
        self.assertEqual(self.s.ordner["INBOX"]["mails"][1][1], {r"\Answered"})
        self.assertEqual(self.s.ordner["Gefiltert"]["mails"][30][1], {r"\Flagged"})

    def altstand(self, ende=b"\r\n"):
        # Feste Vorlage aus 2026-12-17.1. Bewusst unabhängig vom neuen Erzeuger.
        kennung = "abcd1234"*6
        daten = (f"From: Mail check <check@example.invalid>\r\n"
                 f"Date: Thu, 17 Dec 2026 06:42:00 +0000\r\n"
                 f"Message-ID: <{kennung}@example.invalid>\r\n"
                 f"Subject: Muse MOVE test {kennung}\r\n"
                 "Auto-Submitted: auto-generated\r\n\r\nIMAP MOVE test.\r\n").encode("ascii")
        self.assertEqual(len(daten), 286)
        uid = self.s.neu("Gefiltert", daten + ende, [r"\Seen"])
        with m.sitzung(self.z) as c:
            journal = {"format": 1, "bindung": c.move_bindung, "zeit_utc": "2026-12-17T06:42:00+00:00",
                       "sha256": hashlib.sha256(daten).hexdigest(), "ziel_val": 99, "inbox_val": 1,
                       "phase": "vor_hinweg", "append_uid": uid}
        m.schreibe(self.protokoll, journal)
        self.s.befehle.clear()
        return journal

    def fortsetzen(self, ausfuehren=False):
        option = ["--ausfuehren"] if ausfuehren else []
        return self.lauf("move-test", "--fortsetzen", *option)

    def bleibt_gesperrt(self):
        vorher, befehle = self.protokoll.read_bytes(), self.befehle()
        self.assertEqual(self.fortsetzen(), 1, self.aus)
        self.assertEqual(self.fortsetzen(True), 1, self.aus)
        self.assertEqual(self.protokoll.read_bytes(), vorher)
        self.assertEqual(self.befehle(), befehle)
        self.sauber()

    def test_append_ein_zusaetzliches_crlf_nur_am_anfang(self):
        self.einrichten(append_transform=lambda roh: roh + b"\r\n", kopiere_flags=True)
        self.assertEqual(self.probe(), 0, self.aus)
        d = m.lade(self.protokoll, {})
        roh = self.s.ordner["Gefiltert"]["mails"][32][0]
        self.assertEqual(len(roh), 288)
        self.assertEqual(d["sha256"], hashlib.sha256(roh[:-2]).hexdigest())
        self.assertEqual(d["server_sha256"], hashlib.sha256(roh).hexdigest())
        self.assertEqual(d["phase"], "bestaetigt")
        self.assertEqual(self.befehle(), [r'APPEND "Gefiltert" (\Seen) {286}',
                                         'UID MOVE 31 "INBOX"', 'UID MOVE 2 "Gefiltert"'])
        self.sauber()

    def test_append_gleiche_laenge_falscher_inhalt(self):
        self.einrichten(append_transform=lambda roh: roh.replace(b"IMAP MOVE test.", b"IMAP MOVE Test."))
        self.assertEqual(self.probe(), 1)
        self.assertEqual(len(self.s.ordner["Gefiltert"]["mails"][31][0]), 286)
        self.assertEqual(len(self.befehle()), 1)
        self.bleibt_gesperrt()

    def test_append_zwei_zusaetzliche_crlf_und_andere_abweichungen(self):
        for ende in (b"\r\n\r\n", b"\n", b"\r", b" ", b"\t\r\n", b"\0", b" \n"):
            with self.subTest(ende=ende):
                self.einrichten(append_transform=lambda roh: roh + ende)
                self.assertEqual(self.probe(), 1)
                self.assertEqual(len(self.befehle()), 1)
                self.bleibt_gesperrt()
        self.einrichten(append_transform=lambda roh: roh[:-2])
        self.assertEqual(self.probe(), 1)
        self.assertEqual(len(self.befehle()), 1)
        self.bleibt_gesperrt()

    def test_altstand_lesend_dann_nur_protokollierte_testmail(self):
        self.einrichten(kopiere_flags=True)
        d = self.altstand()
        self.s.neu("Deleted Messages", b"Subject: Alte Testmail\r\n\r\nKein Treffer.")
        vorher = self.protokoll.read_bytes()
        self.assertEqual(self.fortsetzen(), 0, self.aus)
        self.assertIn("Wiederaufnahme geprüft", self.aus)
        self.assertFalse(any(b.startswith("SELECT") for b in self.s.befehle))
        erwartete_suche = f'UID SEARCH HEADER Message-ID "<{"abcd1234"*6}@example.invalid>"'
        self.assertEqual(self.header_suchen(), [("Gefiltert", erwartete_suche), ("INBOX", erwartete_suche)])
        self.assertEqual(self.protokoll.read_bytes(), vorher)
        self.assertFalse(self.befehle())
        self.assertEqual(self.probe(), 1)
        self.s.move_capability = True
        self.assertEqual(self.lauf("verbindung"), 1)
        self.assertFalse(self.befehle())
        self.assertEqual(self.fortsetzen(True), 0, self.aus)
        self.assertEqual(self.header_suchen(), [("Gefiltert", erwartete_suche), ("INBOX", erwartete_suche)] * 2)
        fertig = m.lade(self.protokoll, {})
        self.assertEqual(fertig["sha256"], d["sha256"])
        self.assertEqual(fertig["phase"], "bestaetigt")
        self.assertEqual(fertig["hin"], [1,31,2])
        self.assertEqual(fertig["zurueck"], [99,2,32])
        self.assertEqual(self.fortsetzen(True), 0, self.aus)
        self.assertEqual(self.probe(), 0, self.aus)
        self.assertEqual(self.befehle(), ['UID MOVE 31 "INBOX"', 'UID MOVE 2 "Gefiltert"'])
        self.assertEqual(set(self.s.ordner["INBOX"]["mails"]), {1})
        self.assertEqual(set(self.s.ordner["Gefiltert"]["mails"]), {30,32})
        self.assertEqual(set(self.s.ordner["Deleted Messages"]["mails"]), {1})
        self.sauber()

    def test_altstand_ohne_crlf_oder_mit_zwei_crlf_ist_nicht_fortsetzbar(self):
        for ende in (b"", b"\r\n\r\n"):
            with self.subTest(ende=ende):
                self.einrichten()
                self.altstand(ende)
                self.bleibt_gesperrt()

    def test_fortsetzen_ohne_journal_nie_append(self):
        self.einrichten()
        for aus in (False, True):
            self.assertEqual(self.fortsetzen(aus), 1)
            self.assertFalse(self.protokoll.exists())
            self.assertFalse(self.s.befehle)
        self.altstand()
        def verschwunden(b, rest, s, name, aktuell):
            if b == "LOGIN":
                self.protokoll.unlink()
        self.s.hook = verschwunden
        self.assertEqual(self.fortsetzen(True), 1)
        self.assertFalse(self.befehle())
        self.assertFalse(self.protokoll.exists())

    def test_altstand_keine_suche_nach_ersatz_uid(self):
        self.einrichten()
        self.altstand()
        mail = self.s.ordner["Gefiltert"]["mails"].pop(31)
        self.s.neu("Gefiltert", mail[0], mail[1])
        self.bleibt_gesperrt()
        self.assertFalse(any(b.startswith("UID FETCH 32 ") for b in self.s.befehle))

    def test_altstand_doppelte_kennung_in_einem_der_beiden_ordner(self):
        for ordner in ("INBOX", "Gefiltert"):
            with self.subTest(ordner=ordner):
                self.einrichten()
                self.altstand()
                roh = self.s.ordner["Gefiltert"]["mails"][31][0]
                self.s.neu(ordner, roh.replace(b"IMAP MOVE test.", b"Anderer Inhalt."), [r"\Deleted"])
                self.bleibt_gesperrt()

    def test_altstand_ungueltiger_nachweis(self):
        self.einrichten()
        d = self.altstand()
        for patch in ({"format":True}, {"bindung":"a"*64}, {"append_uid":True}, {"append_uid":0},
                      {"append_uid":30}, {"inbox_val":True}, {"ziel_val":100}, {"inbox_val":7},
                      {"sha256":"a"*64}, {"zeit_utc":None}, {"zeit_utc":"2026-13-17T06:42:00+00:00"},
                      {"phase":"vor_append"}, {"phase":"hinweg_gestartet"}, {"phase":"vor_rueckweg"},
                      {"hin":[1,31,2]}, {"server_sha256":"a"*64}, {"inbox_uid":2}):
            with self.subTest(patch=patch):
                m.schreibe(self.protokoll, d | patch)
                self.bleibt_gesperrt()

    def test_altstand_fremde_mail_selbst_mit_passender_pruefsumme_blockiert(self):
        self.einrichten()
        d = self.altstand()
        roh = self.s.ordner["Gefiltert"]["mails"][31][0].replace(b"IMAP MOVE test.", b"Andere Mail.")
        self.s.ordner["Gefiltert"]["mails"][31][0] = roh
        m.schreibe(self.protokoll, d | {"sha256":m.sha(roh[:-2])})
        self.bleibt_gesperrt()

    def test_altstand_erneute_pruefung_nach_lesendem_vorlauf(self):
        for fall in ("INBOX", "Gefiltert", r"\Flagged", r"\Deleted", "Inhalt", "Kopie"):
            with self.subTest(fall=fall):
                self.einrichten()
                self.altstand()
                vorher = self.protokoll.read_bytes()
                self.assertEqual(self.fortsetzen(), 0, self.aus)
                test = self.s.ordner["Gefiltert"]["mails"][31]
                if fall in ("INBOX", "Gefiltert"):
                    self.s.ordner[fall]["val"] += 1
                elif fall == "Inhalt":
                    test[0] = test[0].replace(b"06:42:00", b"06:42:01")
                elif fall == "Kopie":
                    self.s.neu("INBOX", test[0])
                else:
                    test[1].add(fall)
                self.assertEqual(self.fortsetzen(True), 1)
                self.assertEqual(self.protokoll.read_bytes(), vorher)
                self.assertFalse(self.befehle())
                self.sauber()

    def test_altstand_flags_modseq_oder_inhalt_waehrend_pruefung_geaendert(self):
        for fall in ("modseq", "flags", "inhalt"):
            def aendern(b, rest, s, name, aktuell):
                if rest == 'SELECT "Gefiltert"':
                    test = s.ordner["Gefiltert"]["mails"][31]
                    if fall == "modseq":
                        test[3] += 1
                    elif fall == "flags":
                        test[1].clear()
                    else:
                        test[0] = test[0][:-2]
            with self.subTest(fall=fall):
                self.einrichten(hook=aendern)
                self.altstand()
                vorher = self.protokoll.read_bytes()
                self.assertEqual(self.fortsetzen(True), 1)
                self.assertEqual(self.protokoll.read_bytes(), vorher)
                self.assertFalse(self.befehle())
                self.sauber()

    def test_altstand_abbruch_nach_move_nie_nochmal(self):
        for punkt in ("move_vor", "move_nach"):
            with self.subTest(punkt=punkt):
                self.einrichten(abbruch_bei=punkt)
                self.s.handle_error = lambda *args: None
                self.altstand()
                self.assertEqual(self.fortsetzen(True), 1)
                self.assertEqual(self.befehle(), ['UID MOVE 31 "INBOX"'])
                self.assertEqual(m.lade(self.protokoll, {})["phase"], "hinweg_gestartet")
                self.bleibt_gesperrt()

    def test_altstand_keine_schreibfreigabe_bei_journalfehler(self):
        self.einrichten()
        self.altstand()
        vorher = self.protokoll.read_bytes()
        with mock.patch.object(m, "schreibe", side_effect=OSError("Datenträger voll")):
            self.assertEqual(self.fortsetzen(True), 1)
        self.assertEqual(self.protokoll.read_bytes(), vorher)
        self.assertFalse(self.befehle())
        self.sauber()

    def test_neuer_nachweis_nach_append_vor_move_fortsetzbar(self):
        for ende in (b"", b"\r\n"):
            with self.subTest(ende=ende):
                self.einrichten(append_transform=lambda roh: roh + ende)
                with mock.patch.object(m, "hole_detail", side_effect=OSError("Netzfehler")):
                    self.assertEqual(self.probe(), 1)
                self.assertEqual(m.lade(self.protokoll, {})["phase"], "append_bestaetigt")
                self.assertEqual(self.probe(), 1)
                self.assertEqual(self.fortsetzen(), 0, self.aus)
                self.assertEqual(self.fortsetzen(True), 0, self.aus)
                self.assertEqual(len(self.befehle()), 3)
                self.assertEqual(self.befehle()[1:], ['UID MOVE 31 "INBOX"', 'UID MOVE 2 "Gefiltert"'])
                self.sauber()

    def test_crlf_beim_move_bleibt_verboten(self):
        for name, uid, anzahl in (("INBOX", 2, 1), ("Gefiltert", 32, 2)):
            for extra in (True, False):
                def aendern(b, rest, s, aktuell_name, aktuell):
                    if rest.startswith(f"UID FETCH {uid} ") and aktuell_name == name:
                        test = aktuell["mails"][uid]
                        test[0] = test[0] + b"\r\n" if extra else test[0][:-2]
                with self.subTest(name=name, extra=extra):
                    self.einrichten(hook=aendern, append_transform=lambda roh: roh if extra else roh+b"\r\n")
                    self.assertEqual(self.probe(), 1)
                    self.assertEqual(len(self.befehle()), anzahl+1)
                    self.bleibt_gesperrt()

    def test_altstand_quell_uid_nach_move_noch_sichtbar(self):
        def zurueck(b, rest, s, name, aktuell):
            if rest == "UID SEARCH UID 31" and name == "Gefiltert":
                aktuell["mails"][31] = s.ordner["INBOX"]["mails"][2]
        self.einrichten(hook=zurueck)
        self.altstand()
        self.assertEqual(self.fortsetzen(True), 1)
        self.assertEqual(self.befehle(), ['UID MOVE 31 "INBOX"'])
        self.bleibt_gesperrt()

    def test_bestaetigter_altnachweis_weiter_gueltig(self):
        self.einrichten()
        self.assertEqual(self.probe(), 0, self.aus)
        d = m.lade(self.protokoll, {})
        del d["server_sha256"]
        m.schreibe(self.protokoll, d)
        self.assertEqual(self.lauf("verbindung"), 0, self.aus)
        self.assertIn("MOVE=ja", self.aus)
        self.assertEqual(self.fortsetzen(True), 0, self.aus)
        self.assertEqual(len(self.befehle()), 3)
        m.schreibe(self.protokoll, d | {"server_sha256":"ungültig"})
        self.bleibt_gesperrt()

    def test_altstand_darf_offene_transfers_und_laufsperre_nicht_umgehen(self):
        self.einrichten()
        self.altstand()
        with m.sperre(self.z):
            self.bleibt_gesperrt()
        for name, vorgang in (("Verlauf.json", {"transfer":{"phase":"vor_move"}}),
                              ("Freigaben.json", {"status":"in_arbeit"})):
            p = self.z/name
            m.schreibe(p, {"e":vorgang})
            self.bleibt_gesperrt()
            p.unlink()
        self.assertFalse(self.s.befehle)

    def test_modseq_zwischen_ankunft_und_rueckweg_geaendert(self):
        def aendern(b, rest, s, name, aktuell):
            if rest == 'SELECT "INBOX"':
                s.ordner["INBOX"]["mails"][2][3] += 1
        self.einrichten(hook=aendern)
        self.altstand()
        self.assertEqual(self.fortsetzen(True), 1)
        self.assertEqual(self.befehle(), ['UID MOVE 31 "INBOX"'])
        self.assertEqual(m.lade(self.protokoll, {})["phase"], "vor_rueckweg")
        self.bleibt_gesperrt()

    def test_altstand_suche_muss_genau_eine_eindeutige_antwort_liefern(self):
        self.einrichten()
        self.altstand()
        for ordner, antwort in (("Gefiltert", []), ("Gefiltert", ["31 31"]), ("Gefiltert", ["30"]),
                                ("Gefiltert", ["31","31"]), ("INBOX", ["", ""]),
                                ("INBOX", ["?"]), ("INBOX", ["2"])):
            with self.subTest(ordner=ordner, antwort=antwort):
                self.s.header_antwort = {ordner:antwort}
                self.bleibt_gesperrt()
        # iCloud sendet bei null Treffern keine SEARCH-Zeile. Das ist eine leere INBOX, kein Fehler.
        self.s.header_antwort = {"INBOX": []}
        vorher = self.protokoll.read_bytes()
        self.assertEqual(self.fortsetzen(), 0, self.aus)
        self.assertIn("Wiederaufnahme geprüft", self.aus)
        self.assertEqual(self.protokoll.read_bytes(), vorher)

    def test_altstand_sperrt_unsichere_datei_und_doppelte_json_schluessel(self):
        self.einrichten()
        self.altstand()
        p = self.protokoll
        p.chmod(0o644)
        self.bleibt_gesperrt()
        p.chmod(0o600)
        alias = self.z / "Alias"
        os.link(p, alias)
        self.bleibt_gesperrt()
        p.unlink()
        p.symlink_to(alias)
        self.bleibt_gesperrt()
        p.unlink()
        alias.rename(p)
        p.write_text('{"append_uid": 30, ' + p.read_text(encoding="utf-8")[1:], encoding="utf-8")
        self.bleibt_gesperrt()


    def test_vorschau_keine_verbindung_kein_zustand(self):
        self.einrichten()
        self.assertEqual(self.lauf("move-test"), 0)
        self.assertFalse(self.s.befehle)
        self.assertFalse(self.protokoll.exists())
        self.assertFalse((self.z/"Profil.json").exists())
        self.assertIn("Testmail", self.aus)

    def test_nachweis_ohne_capability_keine_wiederholung(self):
        self.einrichten(kopiere_flags=True)
        self.assertEqual(self.probe(), 0, self.aus)
        d = m.lade(self.protokoll, {})
        self.assertEqual((d["phase"], d["hin"], d["zurueck"]), ("bestaetigt", [1,31,2], [99,2,32]))
        self.assertEqual(self.protokoll.stat().st_mode & 0o777, 0o600)
        self.assertEqual(set(self.s.ordner["INBOX"]["mails"]), {1})
        self.assertEqual(set(self.s.ordner["Gefiltert"]["mails"]), {30,32})
        self.assertEqual(self.probe(), 0)
        self.assertEqual(self.lauf("verbindung"), 0)
        self.assertIn("MOVE=ja", self.aus)
        self.assertIn("Selbsttest", self.aus)
        self.assertEqual(self.befehle()[1:], ['UID MOVE 31 "INBOX"', 'UID MOVE 2 "Gefiltert"'])
        self.sauber()

    def test_nachweis_schaltet_gebundenen_transfer_frei(self):
        self.einrichten(iscream=True)
        self.assertEqual(self.probe(), 0, self.aus)
        self.sauber()
        self.s.neu("INBOX", TestDirekteAppleMail.beispiel().encode())
        self.assertEqual(self.lauf("pruefen"), 0, self.aus)
        e = next(e for e in self.liste() if e["uid"] == 3)
        self.assertEqual(self.entscheide((e, "aussortieren", "newsletter")), 0, self.aus)
        self.assertEqual(self.lauf("verschieben", "--nur-instanz", e["instanz_id"], "--ausfuehren"), 0, self.aus)
        self.assertEqual(self.befehle()[-1], 'UID MOVE 3 "Gefiltert"')
        self.assertEqual(len(self.befehle()), 4)
        self.assertFalse(any(re.search(r"\b(CREATE|EXPUNGE|COPY|STORE|CLOSE|DELETE)\b", b) for b in self.s.befehle))
        self.assertIn(1, self.s.ordner["INBOX"]["mails"])
        self.assertEqual(self.s.ordner["Gefiltert"]["mails"][30][1], {r"\Flagged"})

    def test_defekter_nachweis_auch_bei_spaeterer_capability_gesperrt(self):
        self.einrichten()
        self.assertEqual(self.probe(), 0, self.aus)
        d = m.lade(self.protokoll, {})
        self.s.move_capability = True
        for daten in ({"phase":"vor_append"}, {"bindung":"a"*64}, {"inbox_uid":True},
                      {"hin":[1,31,12]}, {"hin":[True,31,2]}, {"format":2}, {"sha256":"?"}):
            m.schreibe(self.protokoll, d | daten)
            self.assertEqual(self.probe(), 1)
            self.assertEqual(self.lauf("verbindung"), 1)
        self.assertEqual(len(self.befehle()), 3)
        self.sauber()

    def test_keine_probe_bei_fluechtigen_uids(self):
        self.einrichten()
        self.s.unstable = True
        self.assertEqual(self.probe(), 1)
        self.assertFalse(self.befehle())

    def test_move_nachweis_nur_am_getesteten_endpunkt(self):
        self.einrichten()
        self.assertEqual(self.probe(), 0, self.aus)
        with m.sitzung(self.z) as c:
            self.assertTrue(m.hat_move(c))
            c.move_bindung = m.sha(b"other-server")
            with self.assertRaises(m.Stopp):
                m.hat_move(c)
        self.assertEqual(len(self.befehle()), 3)
        self.sauber()

    def test_testmail_ohne_flags_oder_mit_modseq_wechsel(self):
        def aendern(b, rest, s, name, aktuell):
            if rest.startswith("UID FETCH 31 ") and name == "Gefiltert":
                aktuell["mails"][31][3] += 1
        for kwargs in ({"ohne_flags":True},{"hook":aendern}):
            with self.subTest(kw=kwargs):
                self.einrichten(**kwargs)
                self.assertEqual(self.probe(), 1)
                self.assertEqual(len(self.befehle()), 1)
                self.sauber()

    def test_uidvalidity_nach_erfolg_geaendert(self):
        self.einrichten()
        self.assertEqual(self.probe(), 0, self.aus)
        self.s.ordner["Gefiltert"]["val"] += 1
        self.assertEqual(self.lauf("verbindung"), 1)
        self.assertEqual(self.probe(), 1)
        self.assertEqual(len(self.befehle()), 3)
        self.sauber()

    def test_kein_append_bei_offenem_transfer(self):
        self.einrichten()
        self.assertEqual(self.lauf("verbindung"), 0)
        for datei in ("Verlauf.json", "Freigaben.json"):
            p = self.z/datei
            m.schreibe(p, {"e": {"status":"in_arbeit"}})
            self.assertEqual(self.probe(), 1)
            p.unlink()
        self.assertFalse(self.befehle())

    def test_kein_append_bei_ungeeignetem_ziel(self):
        self.einrichten()
        self.s.ordner["Gefiltert"]["attrs"] = [r"\Trash"]
        self.assertEqual(self.probe(), 1)
        self.s.ordner.pop("Gefiltert")
        self.assertEqual(self.probe(), 1)
        self.assertFalse(self.befehle())
        self.assertFalse(any(b.startswith("CREATE") for b in self.s.befehle))

    def test_fehlende_falsche_und_mehrdeutige_appenduid(self):
        for response in ("", "[APPENDUID 99 30]", "[APPENDUID 99 31:32]", "[APPENDUID 99 4294967296]",
                         "[APPENDUID 98 31]", "[APPENDUID 99 0]"):
            with self.subTest(response=response):
                self.einrichten()
                self.s.append_response = response
                self.assertEqual(self.probe(), 1, self.aus)
                self.assertEqual(self.probe(), 1)
                self.assertEqual(len(self.befehle()), 1)
                self.sauber()

    def test_fehler_nach_erstem_move_blockiert_folgeaktionen(self):
        for kwargs in ({"copyuid_senden":False}, {"falsche_copyuid_src":True}, {"kopie_kaputt":True},
                       {"move":False}):
            with self.subTest(kw=kwargs):
                self.einrichten(**kwargs)
                self.assertEqual(self.probe(), 1)
                self.assertEqual(self.probe(), 1)
                self.assertEqual(len(self.befehle()), 2)
                self.assertEqual(m.lade(self.protokoll, {})["phase"], "hinweg_gestartet")
                self.sauber()

    def test_keine_rueckbewegung_nach_markierung(self):
        def markieren(b, rest, s, name, aktuell):
            if rest.startswith("UID FETCH 2 ") and name == "INBOX":
                aktuell["mails"][2][1].add(r"\Flagged")
        self.einrichten(hook=markieren)
        self.assertEqual(self.probe(), 1)
        self.assertEqual(len(self.befehle()), 2)
        self.sauber()

    def test_nachweis_erst_nach_beiden_copyuids(self):
        def rueckweg(b, rest, s, name, aktuell):
            if rest.startswith("UID MOVE") and name == "INBOX":
                s.copyuid_senden = False
        self.einrichten(hook=rueckweg)
        self.assertEqual(self.probe(), 1)
        self.assertEqual(self.probe(), 1)
        self.assertEqual(len(self.befehle()), 3)
        self.assertEqual(m.lade(self.protokoll, {})["phase"], "vor_rueckweg")
        self.sauber()

    def test_abbruch_vor_jedem_schreibschritt(self):
        for punkt in ("APPEND", 'UID MOVE 31 "INBOX"', 'UID MOVE 2 "Gefiltert"'):
            def abbruch(b, rest, s, name, aktuell):
                if rest.startswith(punkt):
                    raise OSError("Abbruch")
            with self.subTest(punkt=punkt):
                self.einrichten(hook=abbruch)
                self.s.handle_error = lambda *args: None
                self.assertEqual(self.probe(), 1)
                vorher = self.befehle()
                self.assertEqual(self.probe(), 1)
                self.assertEqual(self.befehle(), vorher)
                self.sauber()

    def test_fake_server_exakte_message_id_suche_gegenprobe(self):
        self.einrichten()
        self.altstand()
        k = "abcd1234" * 6
        self.s.neu("Gefiltert", f"From: A <a@x.test>\r\nSubject: Muse MOVE test {k}\r\nMessage-ID: <other@example.invalid>\r\n\r\nText\r\n".encode("ascii"))
        self.s.neu("Gefiltert", f"From: A <a@x.test>\r\nSubject: Andere Domain\r\nMessage-ID: <{k}@other.invalid>\r\n\r\nText\r\n".encode("ascii"))
        self.s.neu("Gefiltert", f"From: A <a@x.test>\r\nSubject: Nur Body\r\nMessage-ID: <body@example.invalid>\r\n\r\nMessage-ID: <{k}@example.invalid>\r\n".encode("ascii"))
        self.s.neu("Gefiltert", f"From: A <a@x.test>\r\nSubject: Laenger\r\nMessage-ID: <{k}@example.invalid> extra\r\n\r\nText\r\n".encode("ascii"))
        self.s.neu("Gefiltert", f"From: A <a@x.test>\r\nSubject: Laenger Domain\r\nMessage-ID: <{k}@example.invalid.other>\r\n\r\nText\r\n".encode("ascii"))
        with m.sitzung(self.z) as c:
            o = m.ordnerliste(c)
            m.oeffne(c, o, "Gefiltert")
            self.assertEqual(c.uid("SEARCH", "HEADER", "Message-ID", m.zitat(k.encode("ascii"))), ("OK", [b""]))
            self.assertEqual(c.uid("SEARCH", "HEADER", "Message-ID", m.zitat(f"{k}@example.invalid".encode("ascii"))), ("OK", [b""]))
            self.assertEqual(c.uid("SEARCH", "HEADER", "Message-ID", m.zitat(f"<{k}@example.invalid>".encode("ascii"))), ("OK", [b"31"]))

    def test_altstand_fremde_mails_mit_kennung_stoeren_wiederaufnahme_nicht(self):
        self.einrichten(kopiere_flags=True)
        d = self.altstand()
        k = "abcd1234" * 6
        fremde = [
            f"From: A <a@x.test>\r\nSubject: Muse MOVE test {k}\r\nMessage-ID: <subj@example.invalid>\r\n\r\nText\r\n",
            f"From: A <a@x.test>\r\nSubject: Andere Domain\r\nMessage-ID: <{k}@other.invalid>\r\n\r\nText\r\n",
            f"From: A <a@x.test>\r\nSubject: Nur Body\r\nMessage-ID: <body@example.invalid>\r\n\r\nMessage-ID: <{k}@example.invalid>\r\n",
            f"From: A <a@x.test>\r\nSubject: Laenger 1\r\nMessage-ID: <{k}@example.invalid> extra\r\n\r\nText\r\n",
            f"From: A <a@x.test>\r\nSubject: Laenger 2\r\nMessage-ID: <{k}@example.invalid.evil>\r\n\r\nText\r\n",
            f"From: A <a@x.test>\r\nSubject: Prefix\r\nMessage-ID: <x{k}@example.invalid>\r\n\r\nText\r\n",
        ]
        for ordner in ("Gefiltert", "INBOX"):
            for roh in fremde:
                self.s.neu(ordner, roh.encode("ascii"))
        erwartete_suche = f'UID SEARCH HEADER Message-ID "<{k}@example.invalid>"'
        vorher = self.protokoll.read_bytes()
        self.assertEqual(self.fortsetzen(), 0, self.aus)
        self.assertIn("Wiederaufnahme geprüft", self.aus)
        self.assertEqual(self.protokoll.read_bytes(), vorher)
        self.assertFalse(any(b.startswith("SELECT") for b in self.s.befehle))
        self.assertFalse(self.befehle())
        self.assertEqual(self.header_suchen(), [("Gefiltert", erwartete_suche), ("INBOX", erwartete_suche)])
        self.assertEqual(self.fortsetzen(True), 0, self.aus)
        fertig = m.lade(self.protokoll, {})
        self.assertEqual(fertig["sha256"], d["sha256"])
        self.assertEqual(fertig["phase"], "bestaetigt")
        self.assertEqual(self.befehle(), ['UID MOVE 31 "INBOX"', f'UID MOVE {fertig["inbox_uid"]} "Gefiltert"'])
        self.assertEqual(self.header_suchen(), [("Gefiltert", erwartete_suche), ("INBOX", erwartete_suche)] * 2)
        self.assertEqual(self.fortsetzen(True), 0, self.aus)
        self.assertEqual(len(self.befehle()), 2)
        self.sauber()

    def test_altstand_exakte_message_id_duplikat_und_fehlende_uid_blockieren(self):
        k = "abcd1234" * 6
        duplikat = f"From: A <a@x.test>\r\nSubject: Zweite Mail\r\nMessage-ID: <{k}@example.invalid>\r\n\r\nAnders\r\n".encode("ascii")
        for ordner in ("Gefiltert", "INBOX"):
            with self.subTest(ordner=ordner):
                self.einrichten()
                self.altstand()
                self.s.neu(ordner, duplikat, [r"\Deleted"])
                self.bleibt_gesperrt()
        self.einrichten()
        self.altstand()
        self.s.ordner["Gefiltert"]["mails"].pop(31)
        self.bleibt_gesperrt()
        for ordner, antwort in (("Gefiltert", ["31 32"]), ("Gefiltert", ["abc"]), ("Gefiltert", ["31", ""]),
                                ("Gefiltert", [""]), ("INBOX", ["2"])):
            with self.subTest(ordner=ordner, antwort=antwort):
                self.einrichten()
                self.altstand()
                self.s.header_antwort = {ordner: antwort}
                self.bleibt_gesperrt()
        self.einrichten()
        self.altstand()
        vorher = self.protokoll.read_bytes()
        self.assertEqual(self.fortsetzen(), 0, self.aus)
        self.s.neu("Gefiltert", duplikat)
        self.assertEqual(self.fortsetzen(True), 1)
        self.assertEqual(self.protokoll.read_bytes(), vorher)
        self.assertFalse(self.befehle())
        self.sauber()


class TestUpdateBereit(unittest.TestCase):
    """update-bereit liest nur, legt nichts an und sperrt nur bei Vorgängen mitten in einer Aktion."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="icloud-update-bereit-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.z = self.tmp / "zustand"
        self.z.mkdir(mode=0o700)

    def lauf(self, z=None):
        err = io.StringIO()
        with contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(err):
            code = m.main(["--zustand", str(z or self.z), "update-bereit"])
        return code, out.getvalue() + err.getvalue()

    def schreib(self, name, daten):
        (self.z / name).write_text(json.dumps(daten), encoding="utf-8")

    def test_leerer_zustand_ist_bereit(self):
        code, text = self.lauf()
        self.assertEqual(code, 0, text)
        self.assertIn("UPDATE-BEREIT", text)
        self.assertEqual(sorted(p.name for p in self.z.iterdir()), [])

    def test_fehlender_zustand_wird_nicht_angelegt(self):
        code, text = self.lauf(self.tmp / "fehlt")
        self.assertEqual(code, 1)
        self.assertIn("GESTOPPT", text)
        self.assertFalse((self.tmp / "fehlt").exists())

    def test_offene_vormerkung_und_bestaetigter_nachweis_sperren_nicht(self):
        self.schreib("Verlauf.json", {"a": {"status": "offen", "entscheidung": "aussortieren", "transfer": None},
                                       "b": {"status": "verschoben", "transfer": None}})
        self.schreib("Freigaben.json", {"f": {"status": "erledigt"}})
        self.schreib("MoveNachweis.json", {"phase": "bestaetigt"})
        code, text = self.lauf()
        self.assertEqual(code, 0, text)

    def test_vorgaenge_mitten_in_einer_aktion_sperren(self):
        faelle = [
            ("Verlauf.json", {"a": {"status": "in_arbeit"}}, "Transfer"),
            ("Verlauf.json", {"a": {"status": "fehler", "transfer": {"phase": "vor_move"}}}, "Transfer"),
            ("Freigaben.json", {"f": {"status": "unklar"}}, "Freigabe"),
            ("Freigaben.json", {"f": {"status": "in_arbeit", "aktion": "retten"}}, "Freigabe"),
            ("MoveNachweis.json", {"phase": "append_bestaetigt"}, "MOVE-Probe"),
            ("MoveNachweis.json", {"phase": "bestaetigt", "umzug": {"phase": "vor_move"}}, "Umzug"),
        ]
        for name, daten, wort in faelle:
            with self.subTest(name=name, daten=daten):
                for alt in self.z.iterdir():
                    alt.unlink()
                self.schreib(name, daten)
                code, text = self.lauf()
                self.assertEqual(code, 1)
                self.assertIn(wort, text)

    def test_laufsperre_wird_nicht_genommen(self):
        import fcntl
        with open(self.z / "lauf.sperre", "a", encoding="utf-8") as f:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            code, text = self.lauf()
        self.assertEqual(code, 0, text)

    def test_symlink_im_zustand_stoppt(self):
        ziel = self.tmp / "fremd.json"
        ziel.write_text("{}", encoding="utf-8")
        (self.z / "Verlauf.json").symlink_to(ziel)
        code, text = self.lauf()
        self.assertEqual(code, 1)


class TestAppleRelayBeleg(unittest.TestCase):
    """„Mit Apple anmelden“ über Apples Relay: nur der Anbieter ist belegt, nicht die Absenderdomain.

    Aufbau nach dem beobachteten Layout von Apples Relay. Adressen, Kennungen und Signaturen sind synthetisch.
    """

    @staticmethod
    def kopf(von="noreply_at_mail_shop_test_abc123xyz9_1a2b3c4d@privaterelay.appleid.com",
             an=("abc123xyz9@privaterelay.appleid.com",), dmarc_from="privaterelay.appleid.com",
             mailfrom="privaterelay.bounce.abc123xyz9@privaterelay.appleid.com",
             h="Content-Type:Date:From:Mime-Version:Message-ID:Subject:To", extra_ar=(), extra_sig=()):
        felder = [
            "Return-Path: <privaterelay.bounce.abc123xyz9@privaterelay.appleid.com>",
            "Received: from p00-icloudmta-smtpin-sample by p179-mailgateway-smtp-sample",
            "X-Apple-Test: 1",
            "Received: from outbound.pv.icloud.com by p00-icloudmta-smtpin-sample",
            "X-Test: 1",
            "Authentication-Results: bimi.icloud.com; bimi=none",
            "X-Test: 2",
            "Authentication-Results: arc.icloud.com; arc=none",
            f"Authentication-Results: dmarc.icloud.com; dmarc=pass header.from={dmarc_from}",
            "X-Test: 3",
            "Authentication-Results: dkim-verifier.icloud.com; dkim=pass header.d=privaterelay.appleid.com "
            "header.i=@privaterelay.appleid.com header.b=RELAY123",
            *extra_ar,
            f"Received-SPF: pass (spf.icloud.com: domain of {mailfrom} designates 192.0.2.1 as permitted sender)",
            f"Authentication-Results: spf.icloud.com; spf=pass (spf.icloud.com: domain of {mailfrom} designates "
            f"192.0.2.1 as permitted sender) smtp.mailfrom={mailfrom}",
            f"DKIM-Signature: v=1; a=rsa-sha256; d=privaterelay.appleid.com; s=prv2019; h={h}; b=RELAY123abcdef",
            "Received: from mx.shop.test by outbound.pv.icloud.com",
            *extra_sig,
            "Date: Fri, 18 Dec 2026 07:15:47 +0000",
            f"From: Shop <{von}>",
            "Subject: Test",
            *[f"To: {x}" for x in an],
        ]
        return email.message_from_bytes("\r\n".join(felder).encode(), policy=email.policy.default)

    def test_apple_relay_gilt_mit_eingeschraenktem_beleg(self):
        mail = self.kopf()
        e = m.header_pruefung(mail)
        self.assertEqual((e["urteil"], e["beleg"], e["ueber_apple_relay"], e["originaldomain"]),
                         ("ok", "apple-relay", True, "mail.shop.test"), e["warnungen"])
        self.assertFalse(m.echtheit_voll(e))
        self.assertFalse(m.oneclick_dkim_ok(mail, e))

    def test_kaputte_signatur_des_absenders_ist_toleriert(self):
        # Apples Relay verändert die Mail. Eine dadurch ungültige Absendersignatur ist zu erwarten.
        e = m.header_pruefung(self.kopf(
            extra_ar=("Authentication-Results: dkim-verifier.icloud.com; dkim=fail reason=\"signature did not verify\" "
                      "header.d=shop.test header.i=@shop.test header.b=SHOP1234",),
            extra_sig=("DKIM-Signature: v=1; d=shop.test; s=mail; h=from:to; b=SHOP1234abcd",)))
        self.assertEqual((e["urteil"], e["beleg"]), ("ok", "apple-relay"), e["warnungen"])

    def test_abweichungen_bleiben_auffaellig(self):
        faelle = {
            "andere Relay-Kennung in To": dict(an=("zzz999yyy8@privaterelay.appleid.com",)),
            "zwei Empfänger": dict(an=("abc123xyz9@privaterelay.appleid.com", "x@example.test")),
            "To nicht signiert": dict(h="Content-Type:Date:From:Subject"),
            "Hide My Email unter icloud.com": dict(von="noreply_at_mail_shop_test_abc123xyz9_1a2b3c4d@icloud.com"),
            "SPF für fremde Domain": dict(mailfrom="bounce@other.test"),
            "DMARC für fremde Domain": dict(dmarc_from="other.test"),
            "zweite DMARC-Zeile": dict(extra_ar=("Authentication-Results: dmarc.icloud.com; dmarc=pass "
                                                 "header.from=privaterelay.appleid.com",)),
            "Kennung nicht am Ende": dict(von="abc123xyz9_at_mail_shop_test_q1w2e3r4t5_1a2b3c4d@privaterelay.appleid.com"),
        }
        for name, abw in faelle.items():
            with self.subTest(name):
                e = m.header_pruefung(self.kopf(**abw))
                self.assertEqual(e["urteil"], "auffaellig", (name, e))
                self.assertFalse(m.echtheit_voll(e) and e["beleg"] == "apple-relay")

    def test_ohne_apple_signatur_kein_beleg(self):
        mail = self.kopf(h="Content-Type:Date:From:To")
        roh = mail.as_bytes().replace(b"d=privaterelay.appleid.com; s=prv2019", b"d=other.test; s=prv2019")
        e = m.header_pruefung(email.message_from_bytes(roh, policy=email.policy.default))
        self.assertEqual(e["urteil"], "auffaellig")

    def test_beleg_prueft_auch_direkt_uebergebene_ergebnisse(self):
        # Die Kette verwirft doppelte Ergebnisse schon vorher. Die Prüfung selbst muss sie trotzdem ablehnen.
        mail = self.kopf()
        dmarc = "dmarc.icloud.com; dmarc=pass header.from=privaterelay.appleid.com"
        dkim = ("dkim-verifier.icloud.com; dkim=pass header.d=privaterelay.appleid.com "
                "header.i=@privaterelay.appleid.com header.b=RELAY123")
        spf = "spf.icloud.com; spf=pass smtp.mailfrom=privaterelay.bounce.abc123xyz9@privaterelay.appleid.com"
        self.assertTrue(m._apple_relay_beleg(mail, [dmarc, dkim, spf]))
        for name, auth in {"zwei DMARC": [dmarc, dmarc, dkim, spf], "zwei SPF": [dmarc, dkim, spf, spf],
                           "DMARC fremd": [dmarc.replace("privaterelay.appleid.com", "other.test"), dkim, spf],
                           "DMARC fail": [dmarc.replace("=pass", "=fail"), dkim, spf],
                           "ohne SPF": [dmarc, dkim], "ohne DKIM": [dmarc, spf]}.items():
            with self.subTest(name):
                self.assertFalse(m._apple_relay_beleg(mail, auth))

    @staticmethod
    def neue_domain(mail, *, ziel="private.icloud.com", ausser=()):
        """Dieselbe Mail unter einer anderen Domain, wahlweise mit einzelnen Kopfzeilen unverändert."""
        zeilen = []
        for k, v in mail.raw_items():
            z = f"{k}: {v}"
            if not z.lower().startswith(tuple(ausser)):
                z = z.replace("privaterelay.appleid.com", ziel)
            zeilen.append(z)
        return email.message_from_bytes("\r\n".join(zeilen).encode(), policy=email.policy.default)

    def test_neue_relay_domain_gilt_wie_die_alte(self):
        mail = self.neue_domain(self.kopf())
        e = m.header_pruefung(mail)
        self.assertEqual((e["urteil"], e["beleg"], e["ueber_apple_relay"], e["originaldomain"]),
                         ("ok", "apple-relay", True, "mail.shop.test"), e["warnungen"])
        self.assertFalse(m.echtheit_voll(e))
        self.assertFalse(m.oneclick_dkim_ok(mail, e))
        self.assertEqual(m._relay_claim("noreply_at_mail_shop_test_abc123xyz9_1a2b3c4d@private.icloud.com"),
                         "mail.shop.test")
        d, endung = m.absender_domains(mail)
        self.assertNotIn("private.icloud.com", d)
        self.assertEqual(endung, ".mail.shop.test")

    def test_neue_relay_domain_mit_abweichungen_bleibt_auffaellig(self):
        for name, abw in {"andere Relay-Kennung in To": dict(an=("zzz999yyy8@privaterelay.appleid.com",)),
                          "To nicht signiert": dict(h="Content-Type:Date:From:Subject"),
                          "DMARC für fremde Domain": dict(dmarc_from="other.test"),
                          "SPF für fremde Domain": dict(mailfrom="bounce@other.test")}.items():
            with self.subTest(name):
                e = m.header_pruefung(self.neue_domain(self.kopf(**abw)))
                self.assertEqual(e["urteil"], "auffaellig", (name, e))

    def test_relay_domains_nicht_gemischt(self):
        # Alles unter der neuen Domain bis auf eine Stelle: Jede Prüfung muss dieselbe Relay-Domain nennen.
        for teil in ("to:", "authentication-results: dmarc", "authentication-results: spf",
                     "authentication-results: dkim", "dkim-signature"):
            with self.subTest(teil):
                e = m.header_pruefung(self.neue_domain(self.kopf(), ausser=(teil,)))
                self.assertEqual(e["urteil"], "auffaellig", (teil, e))
        # Ergebnis und Signatur beide noch unter der alten Domain: passen zueinander, aber nicht zum Absender.
        e = m.header_pruefung(self.neue_domain(self.kopf(), ausser=("authentication-results: dkim", "dkim-signature")))
        self.assertEqual(e["urteil"], "auffaellig", e)

    def test_uebergeordnete_domain_der_relays_nicht_durch_apples_nachweise_belegt(self):
        # Kodierte Herkunft icloud.com bzw. appleid.com: Apples Relay-Signatur ist kein Beleg für die Elterndomain.
        for ziel, kod in (("private.icloud.com", "icloud_com"), ("privaterelay.appleid.com", "appleid_com")):
            von = f"noreply_at_{kod}_abc123xyz9_1a2b3c4d@privaterelay.appleid.com"
            with self.subTest(ziel):
                e = m.header_pruefung(self.neue_domain(self.kopf(von=von), ziel=ziel))
                self.assertEqual((e["urteil"], e["beleg"]), ("ok", "apple-relay"), e)
                self.assertFalse(m.echtheit_voll(e))
                for name, abw in {"To fremd": dict(an=("zzz999yyy8@privaterelay.appleid.com",)),
                                  "To doppelt": dict(an=("abc123xyz9@privaterelay.appleid.com",) * 2),
                                  "To unsigniert": dict(h="Content-Type:Date:From:Subject")}.items():
                    with self.subTest(ziel + " " + name):
                        e = m.header_pruefung(self.neue_domain(self.kopf(von=von, **abw), ziel=ziel))
                        self.assertEqual((e["urteil"], e["beleg"]), ("auffaellig", "keiner"), e)
                        self.assertFalse(m.anhaenge_erlaubt(e) or m.echtheit_voll(e))

    @staticmethod
    def nachweise_unter(mail, domain):
        """Alle Echtheitsnachweise (DMARC, DKIM, SPF, Signatur) unter einer anderen Domain, From und To bleiben."""
        zeilen = []
        for k, v in mail.raw_items():
            z = f"{k}: {v}"
            if k.lower() in ("authentication-results", "dkim-signature", "received-spf", "return-path"):
                z = z.replace("privaterelay.appleid.com", domain)
            zeilen.append(z)
        return email.message_from_bytes("\r\n".join(zeilen).encode(), policy=email.policy.default)

    def test_apples_transportdomains_belegen_keine_kodierte_ursprungsdomain(self):
        # Prüfbericht Release 5, B1: icloud.com und Subdomains der Relays sind Apples Transport.
        faelle = {
            "Hide My Email, Ursprung icloud.com": (
                "support_at_icloud_com_abc123xyz9@icloud.com", "icloud.com", ("other@example.invalid",)),
            "Hide My Email, Ursprung Subdomain": (
                "support_at_foo_icloud_com_abc123xyz9@icloud.com", "icloud.com", ("abc123xyz9@icloud.com",)),
            "private.icloud.com, Nachweis Subdomain": (
                "x_at_icloud_com_abc123xyz9@private.icloud.com", "bounce.private.icloud.com",
                ("abc123xyz9@private.icloud.com",)),
            "privaterelay, Nachweis Subdomain": (
                "x_at_privaterelay_appleid_com_abc123xyz9@privaterelay.appleid.com", "sub.privaterelay.appleid.com",
                ("abc123xyz9@privaterelay.appleid.com",)),
            "private.icloud.com, Nachweis icloud.com": (
                "x_at_mail_icloud_com_abc123xyz9@private.icloud.com", "icloud.com",
                ("abc123xyz9@private.icloud.com",)),
        }
        for name, (von, domain, an) in faelle.items():
            with self.subTest(name):
                mail = self.nachweise_unter(self.kopf(von=von, an=an, dmarc_from="privaterelay.appleid.com",
                                                      mailfrom="b@privaterelay.appleid.com"), domain)
                e = m.header_pruefung(mail)
                self.assertFalse(m.echtheit_voll(e), (name, e))
                self.assertNotEqual(e["beleg"], "absender", (name, e))
                self.assertFalse(m.oneclick_dkim_ok(mail, e), name)
        # Gegenprobe: Hide My Email mit eigener Signatur des Absenders bleibt belegt.
        mail = self.nachweise_unter(self.kopf(von="news_at_shop_test_abc123xyz9@icloud.com", an=("abc123xyz9@icloud.com",),
                                              dmarc_from="privaterelay.appleid.com", mailfrom="b@privaterelay.appleid.com"),
                                    "shop.test")
        e = m.header_pruefung(mail)
        self.assertEqual((e["urteil"], e["beleg"], e["originaldomain"]), ("ok", "absender", "shop.test"), e)

    def test_hide_my_email_auch_mit_stimmigen_ergebnissen_ohne_beleg(self):
        # Hide My Email liegt unter icloud.com. Dorthin darf jeder schreiben, auch wenn alles zusammenpasst.
        e = m.header_pruefung(self.neue_domain(self.kopf(), ziel="icloud.com"))
        self.assertNotEqual(e["beleg"], "apple-relay", e)
        if e["urteil"] == "auffaellig":
            self.assertEqual(e["beleg"], "keiner", e)
        self.assertFalse(m.echtheit_voll(e) and e["urteil"] == "ok" and e["ueber_apple_relay"], e)

    def test_echtheit_voll(self):
        self.assertTrue(m.echtheit_voll({"urteil": "ok", "beleg": "absender"}))
        self.assertFalse(m.echtheit_voll({"urteil": "ok", "beleg": "apple-relay"}))
        self.assertFalse(m.echtheit_voll({"urteil": "auffaellig", "beleg": "absender"}))
        self.assertFalse(m.echtheit_voll({"urteil": "ok"}))

    def test_relay_kennung_mit_beliebiger_endung(self):
        self.assertEqual(m._relay_claim("hello_at_news_shop_app_k3n8p2r6t9w4ab_9x2c7v1m@icloud.com"), "news.shop.app")
        self.assertEqual(m._relay_claim("noreply_at_tm_example_io_q7m2k9x4v1_5e8a1c3b@privaterelay.appleid.com"),
                         "tm.example.io")
        self.assertEqual(m._relay_claim("info_at_shop_test_abc12345@privaterelay.appleid.com"), "shop.test")



class TestAppleRelayAnhaenge(MailTestBasis):
    """Anhänge über Apples Relay: bereitlegen erlaubt, Lernregel weiter gesperrt. Auffälliges bleibt gesperrt."""

    @staticmethod
    def roh(domain="privaterelay.appleid.com", anhang="Beleg.pdf", **abw):
        kopf = TestAppleRelayBeleg.neue_domain(TestAppleRelayBeleg.kopf(**abw), ziel=domain)
        datum = email.utils.format_datetime(dt.datetime.now(dt.timezone.utc))
        zeilen = [f"{k}: {datum if k.lower() == 'date' else v}" for k, v in kopf.raw_items()]
        zeilen += [f"Message-ID: <relay-{hashlib.md5((domain + anhang).encode()).hexdigest()}@mail.test>",
                   "MIME-Version: 1.0", 'Content-Type: multipart/mixed; boundary="B"', "",
                   "--B", "Content-Type: text/plain; charset=utf-8", "", "Hallo",
                   "--B", "Content-Type: application/pdf",
                   f'Content-Disposition: attachment; filename="{anhang}"',
                   "Content-Transfer-Encoding: base64", "", "JVBERi0xLjQ=", "--B--", ""]
        return "\r\n".join(zeilen).encode()

    def behalten(self, roh):
        self.start()
        self.s.neu("INBOX", roh)
        self.assertEqual(self.lauf("pruefen"), 0, self.aus)
        e = self.liste()[0]
        self.assertEqual(self.entscheide((e, "behalten", "rechnung")), 0, self.aus)
        verlauf = json.loads((self.z / "Verlauf.json").read_text(encoding="utf-8"))
        return e, next(iter(verlauf.values()))

    def test_relay_anhaenge_fuer_beide_domains(self):
        for domain in ("privaterelay.appleid.com", "private.icloud.com"):
            with self.subTest(domain):
                e, v = self.behalten(self.roh(domain))
                self.assertEqual((e["echtheit"]["urteil"], e["echtheit"]["beleg"]), ("ok", "apple-relay"), e["echtheit"])
                self.assertEqual(v["anhaenge_status"], "offen")
                self.assertEqual(self.lauf("lesen", "--ordner", "INBOX", "--uid", 1, "--anhaenge", self.z / "out"), 0, self.aus)
                self.assertIn("Anhang gespeichert", self.aus)
                self.assertIn("Über Apple-Relay, Absenderdomain nicht belegt", self.aus)
                self.assertEqual(self.lauf("anhaenge", "--ordner", "INBOX", "--uid", 1), 0, self.aus)
                self.assertIn("Beleg.pdf", self.aus)
                self.assertIn("Über Apple-Relay, Absenderdomain nicht belegt", self.aus)
                self.assertEqual(self.lauf("anhaenge-offen"), 0, self.aus)
                self.assertIn("1 Mails mit offenen Anhängen", self.aus)
                # Keine Lernregel für die nicht belegte Absenderdomain
                lern = json.loads((self.z / "Lernregeln.json").read_text(encoding="utf-8")) if (self.z / "Lernregeln.json").exists() else {}
                self.assertEqual(lern, {})
                self.doCleanups()

    def test_auffaellige_anhaenge_bleiben_gesperrt(self):
        faelle = {
            "Hide My Email unter icloud.com": self.roh("icloud.com"),
            "To unter der alten Domain": TestAppleRelayBeleg.neue_domain(
                email.message_from_bytes(self.roh("private.icloud.com"), policy=email.policy.default),
                ziel="private.icloud.com").as_bytes().replace(b"To: abc123xyz9@private.icloud.com",
                                                              b"To: abc123xyz9@privaterelay.appleid.com"),
            "DMARC für fremde Domain": self.roh("private.icloud.com", dmarc_from="other.test"),
            "fremde Relay-Kennung": self.roh(an=("zzz999yyy8@privaterelay.appleid.com",)),
            "gewöhnliche Mail mit dmarc=fail": mail("Bank <a@bank.test>", "Phishing", anhang="evil.pdf", auth="dmarc=fail"),
        }
        for name, roh in faelle.items():
            with self.subTest(name):
                e, v = self.behalten(roh)
                self.assertEqual(e["echtheit"]["urteil"], "auffaellig", (name, e["echtheit"]))
                self.assertEqual(v["anhaenge_status"], "gesperrt")
                self.assertEqual(self.lauf("lesen", "--ordner", "INBOX", "--uid", 1, "--anhaenge", self.z / "out"), 1)
                self.assertNotIn("Anhang gespeichert", self.aus)
                self.assertEqual(self.lauf("anhaenge", "--ordner", "INBOX", "--uid", 1), 1)
                self.assertFalse((self.z / "anhaenge").exists() and any((self.z / "anhaenge").rglob("*.pdf")))
                self.doCleanups()

    def test_frueher_gesperrte_relay_anhaenge_per_korrigieren_freigeben(self):
        # Vor .21 entschiedene Relay-Mails stehen mit „gesperrt“ im Verlauf. Erneutes „behalten“ bewertet neu.
        self.behalten(self.roh("private.icloud.com"))
        pfad = self.z / "Verlauf.json"
        verlauf = json.loads(pfad.read_text(encoding="utf-8"))
        for v in verlauf.values():
            v["anhaenge_status"] = "gesperrt"
        pfad.write_text(json.dumps(verlauf), encoding="utf-8")
        self.assertEqual(self.lauf("anhaenge", "--ordner", "INBOX", "--uid", 1), 1)
        self.assertEqual(self.lauf("korrigieren", "--ordner", "INBOX", "--uid", 1, "--entscheidung", "behalten",
                                   "--art", "rechnung", "--grund", "Anhang sichern",
                                   "--sha256", next(iter(verlauf.values()))["sha256"]), 0, self.aus)
        self.assertEqual(next(iter(json.loads(pfad.read_text(encoding="utf-8")).values()))["anhaenge_status"], "offen")
        self.assertEqual(self.lauf("anhaenge", "--ordner", "INBOX", "--uid", 1), 0, self.aus)
        lern = json.loads((self.z / "Lernregeln.json").read_text(encoding="utf-8")) if (self.z / "Lernregeln.json").exists() else {}
        self.assertEqual(lern, {})

    def test_unbekannter_beleg_sperrt_anhaenge(self):
        # Zweite Sperre hinter „urteil ok“: Nur bekannte Belege geben Anhänge frei.
        echt = m.header_pruefung
        self.behalten(self.roh())
        with mock.patch.object(m, "header_pruefung", lambda mail: {**echt(mail), "beleg": "unbekannt"}):
            self.assertEqual(self.lauf("lesen", "--ordner", "INBOX", "--uid", 1, "--anhaenge", self.z / "out"), 1)
            self.assertNotIn("Anhang gespeichert", self.aus)
            self.assertEqual(self.lauf("anhaenge", "--ordner", "INBOX", "--uid", 1), 1)
            self.assertIn("Echtheit nicht belegt", self.aus)

    def test_anhaenge_erlaubt(self):
        self.assertTrue(m.anhaenge_erlaubt({"urteil": "ok", "beleg": "absender"}))
        self.assertTrue(m.anhaenge_erlaubt({"urteil": "ok", "beleg": "apple-relay"}))
        self.assertFalse(m.anhaenge_erlaubt({"urteil": "auffaellig", "beleg": "absender"}))
        self.assertFalse(m.anhaenge_erlaubt({"urteil": "auffaellig", "beleg": "apple-relay"}))
        self.assertFalse(m.anhaenge_erlaubt({"urteil": "ok"}))
        self.assertFalse(m.anhaenge_erlaubt({"urteil": "ok", "beleg": "sonstwas"}))


class TestPruefbericht6(MailTestBasis):
    """Prüfbericht Release 6 (ChatGPT): Mail-Befunde M2 bis M16."""

    def _verlauf(self):
        return json.loads((self.z / "Verlauf.json").read_text(encoding="utf-8"))

    def _lern(self):
        p = self.z / "Lernregeln.json"
        return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}

    def _moves(self):
        return [b for b in self.s.befehle if b.startswith("UID MOVE")]

    def _arbeitskopie(self):
        self.start()
        self.s.neu("INBOX", mail("a@example.invalid", "Test", anhang="Test.pdf"))
        self.assertEqual(self.lauf("pruefen"), 0)
        self.assertEqual(self.entscheide((self.liste()[0], "behalten", "rechnung")), 0)
        self.assertEqual(self.lauf("anhaenge", "--ordner", "INBOX", "--uid", 1), 0, self.aus)
        e = json.loads(self.aus.split("\nHinweis")[0])[0]
        p = self.z / "beleg.json"
        m.schreibe(p, {"sha256": e["sha256"], "status": "nicht_noetig", "grund": "Test"})
        return Path(e["datei"]), p

    def test_m2_anderes_konto_schliesst_offenen_transfer_nicht_ab(self):
        self.start()
        self.s.neu("INBOX", mail("Shop <news@shop.test>", "Rabatt"))
        self.lauf("pruefen")
        self.assertEqual(self.entscheide((self.liste()[0], "aussortieren", "werbung")), 0, self.aus)
        with mock.patch.object(m, "_bestaetige_move", side_effect=OSError("Abbruch")):
            self.assertEqual(self.lauf("verschieben", "--ausfuehren"), 1, self.aus)
        self.assertEqual(len(self._moves()), 1)
        self.assertIsNotNone(next(iter(self._verlauf().values())).get("transfer"))
        vorher = (self.z / "Verlauf.json").read_bytes()
        with mock.patch.object(m, "KONTO", "anderes@example.invalid"):
            self.assertEqual(self.lauf("verschieben", "--ausfuehren"), 1, self.aus)
        self.assertIn("anderen Kontos", self.aus)
        self.assertEqual((self.z / "Verlauf.json").read_bytes(), vorher)
        self.assertEqual(self.lauf("verschieben", "--ausfuehren"), 0, self.aus)
        self.assertEqual(len(self._moves()), 1)
        self.assertEqual(next(iter(self._verlauf().values()))["status"], "verschoben")

    def test_m3_anhaenge_eines_anderen_kontos_bleiben_unberuehrt(self):
        datei, p = self._arbeitskopie()
        vorher = {n: (self.z / n).read_bytes() for n in ("Verlauf.json", "AnhangJournal.json")}
        with mock.patch.object(m, "KONTO", "anderes@example.invalid"):
            self.assertEqual(self.lauf("anhaenge-offen"), 0, self.aus)
            self.assertIn("0 Mails mit offenen Anhängen", self.aus)
            self.assertEqual(self.lauf("anhang-fertig", "--datei", p), 1, self.aus)
            self.assertIn("anderen Kontos", self.aus)
        self.assertEqual({n: (self.z / n).read_bytes() for n in vorher}, vorher)
        self.assertTrue(datei.exists())
        # Dieselbe PDF in einer Mail des anderen Kontos übernimmt nicht den Stand von A.
        self.assertEqual(self.lauf("anhang-fertig", "--datei", p), 0, self.aus)
        self.s.neu("INBOX", mail("b@example.invalid", "Anderes", anhang="Test.pdf", tage=1))
        with mock.patch.object(m, "KONTO", "anderes@example.invalid"):
            self.lauf("pruefen")
            neu = [x for x in self.liste() if x["uid"] == 2][0]
            self.assertEqual(self.entscheide((neu, "behalten", "rechnung")), 0, self.aus)
            vorher = (self.z / "AnhangJournal.json").read_bytes()
            self.assertEqual(self.lauf("anhaenge", "--ordner", "INBOX", "--uid", 2), 1, self.aus)
            self.assertIn("anderen Konto", self.aus)
        self.assertEqual((self.z / "AnhangJournal.json").read_bytes(), vorher)
        self.assertEqual([x for x in self._verlauf().values() if x.get("uid") == 2][0]["anhaenge_status"], "offen")

    def test_m3_altes_journal_ohne_konto_hash_bleibt_beim_ersten_konto(self):
        # Antigravity zu Release 9, Befund 4: Journaleinträge aus .23 tragen noch kein konto_hash.
        datei, p = self._arbeitskopie()
        journal = json.loads((self.z / "AnhangJournal.json").read_text(encoding="utf-8"))
        for j in journal.values():
            j.pop("konto_hash", None)
        m.schreibe(self.z / "AnhangJournal.json", journal)
        vorher = (self.z / "AnhangJournal.json").read_bytes()
        self.s.neu("INBOX", mail("b@example.invalid", "Anderes", anhang="Test.pdf", tage=1))
        with mock.patch.object(m, "KONTO", "anderes@example.invalid"):
            self.lauf("pruefen")
            neu = [x for x in self.liste() if x["uid"] == 2][0]
            self.assertEqual(self.entscheide((neu, "behalten", "rechnung")), 0, self.aus)
            self.assertEqual(self.lauf("anhaenge", "--ordner", "INBOX", "--uid", 2), 1, self.aus)
            self.assertIn("anderen Konto", self.aus)
            self.assertEqual(self.lauf("anhang-fertig", "--datei", p), 1, self.aus)
            self.assertIn("anderen Kontos", self.aus)
        self.assertEqual((self.z / "AnhangJournal.json").read_bytes(), vorher)
        self.assertTrue(datei.exists())
        # Das erste Konto arbeitet mit seinem alten Eintrag normal weiter.
        self.assertEqual(self.lauf("anhang-fertig", "--datei", p), 0, self.aus)

    def test_m4_alte_entscheidungsdatei_nach_rettung(self):
        self.start()
        self.s.neu("Junk", mail("Amt <bescheid@amt.test>", "Rechnung"))
        self.lauf("pruefen")
        self.assertEqual(self.entscheide((self.liste()[0], "behalten", "rechnung")), 0, self.aus)
        self.assertEqual(self.lauf("retten", "--uid", 1), 0, self.aus)
        fid = self.freigabe_id()
        self.assertEqual(self.lauf("retten", "--uid", 1, "--ausfuehren", "--freigabe", fid), 0, self.aus)
        verlauf, lern = self._verlauf(), self._lern()
        self.assertEqual(lern["amt.test"]["behalten"], 1)
        self.assertEqual(self.lauf("entscheiden", "--datei", self.z / "e.json"), 1, self.aus)
        self.assertIn("bereits abgeschlossen", self.aus)
        self.assertNotIn("Noch ohne Entscheidung", self.aus)
        self.assertEqual((self._verlauf(), self._lern()), (verlauf, lern))
        self.assertEqual(len(self._moves()), 1)

    def test_m5_zurueckholen_ersetzt_die_aussortierung(self):
        self.start()
        self.s.neu("INBOX", mail("Shop <news@shop.test>", "Rabatt"))
        self.lauf("pruefen")
        self.assertEqual(self.entscheide((self.liste()[0], "aussortieren", "werbung")), 0, self.aus)
        self.assertEqual(self.lauf("verschieben", "--ausfuehren"), 0, self.aus)
        uid = next(iter(self.s.ordner["Gefiltert"]["mails"]))
        self.assertEqual(self.lauf("zurueckholen", "--uid", uid), 0, self.aus)
        fid = self.freigabe_id()
        self.assertEqual(self.lauf("zurueckholen", "--uid", uid, "--ausfuehren", "--freigabe", fid), 0, self.aus)
        r = self._lern()["shop.test"]
        self.assertEqual((r["aussortieren"], r["behalten"]), (0, 1))
        self.assertEqual(r["korrekturen"][-1]["von_entscheidung"], "aussortieren")
        v = [x for x in self._verlauf().values() if x.get("status") == "zurueckgeholt"]
        self.assertEqual(len(v), 1)
        self.assertFalse({"ziel_ordner", "ziel_uid", "ziel_uidvalidity"} & set(v[0]))
        # Die alte Prüfliste entscheidet die Mail nicht neu.
        self.assertEqual(self.lauf("entscheiden", "--datei", self.z / "e.json"), 1, self.aus)
        self.assertIn("bereits abgeschlossen", self.aus)
        self.assertEqual(self._lern()["shop.test"], r)

    def test_m6_lernregel_zaehlt_nach_schreibfehler_genau_einmal(self):
        for datei in ("Verlauf.json", "Lernregeln.json"):
            with self.subTest(datei=datei):
                self.start()
                self.s.neu("INBOX", mail("Shop <news@shop.test>", "Rechnung"))
                self.lauf("pruefen")
                echt, fehler = m.schreibe, [datei]

                def kaputt(pfad, inhalt):
                    if fehler and Path(pfad).name == fehler[0]:
                        fehler.clear()
                        raise OSError("Platte voll")
                    return echt(pfad, inhalt)
                with mock.patch.object(m, "schreibe", side_effect=kaputt):
                    self.assertEqual(self.entscheide((self.liste()[0], "behalten", "rechnung")), 1, self.aus)
                self.assertEqual(self.entscheide((self.liste()[0], "behalten", "rechnung")), 0, self.aus)
                r = self._lern()["shop.test"]
                self.assertEqual((r["behalten"], r["arten"]), (1, {"rechnung": 1}))
                self.assertFalse((self.z / "LernAuftrag.json").exists())
                self.assertEqual(self.entscheide((self.liste()[0], "behalten", "rechnung")), 0, self.aus)
                self.assertEqual(self._lern()["shop.test"]["behalten"], 1)

    def test_m7_artkorrektur_laesst_fertige_anhaenge(self):
        _, p = self._arbeitskopie()
        self.assertEqual(self.lauf("anhang-fertig", "--datei", p), 0, self.aus)
        self.assertEqual(self.lauf("korrigieren", "--ordner", "INBOX", "--uid", 1, "--sha256", self.liste()[0]["sha256"],
                                   "--entscheidung", "behalten", "--art", "vertrag", "--grund", "Vertrag"), 0, self.aus)
        v = next(iter(self._verlauf().values()))
        self.assertEqual((v["art"], v["anhaenge_status"]), ("vertrag", "fertig"))
        self.assertEqual(self.lauf("anhaenge-offen"), 0)
        self.assertIn("0 Mails mit offenen Anhängen", self.aus)

    def test_m8_ungenutzte_freigabe_verwerfen(self):
        self.start()
        self.s.neu("Junk", mail("Amt <bescheid@amt.test>", "Rechnung"))
        self.assertEqual(self.lauf("retten", "--uid", 1), 0, self.aus)
        fid = self.freigabe_id()
        konto = json.loads((self.z / "Freigaben.json").read_text(encoding="utf-8"))[fid]["konto"]
        with mock.patch.object(m, "KONTO", "anderes@example.invalid"):
            self.assertEqual(self.lauf("freigabe-verwerfen", "--freigabe", fid), 1, self.aus)
        self.assertIn(fid, json.loads((self.z / "Freigaben.json").read_text(encoding="utf-8")))
        self.assertEqual(self.lauf("freigabe-verwerfen", "--freigabe", fid), 0, self.aus)
        self.assertEqual(json.loads((self.z / "Freigaben.json").read_text(encoding="utf-8")), {})
        self.assertEqual(self.lauf("retten", "--uid", 1, "--ausfuehren", "--freigabe", fid), 1, self.aus)
        self.assertFalse(self._moves())
        # Eine begonnene Aktion lässt sich nicht verwerfen.
        reg = {"x": {"konto": konto, "aktion": "retten", "status": "in_arbeit"}}
        m.schreibe(self.z / "Freigaben.json", reg)
        self.assertEqual(self.lauf("freigabe-verwerfen", "--freigabe", "x"), 1, self.aus)
        self.assertEqual(json.loads((self.z / "Freigaben.json").read_text(encoding="utf-8")), reg)

    def test_m8_abgeschlossene_rettung_sperrt_nicht(self):
        self.start()
        self.s.neu("Junk", mail("Amt <bescheid@amt.test>", "Rechnung"))
        self.s.neu("Junk", mail("Amt <bescheid@amt.test>", "Mahnung", tage=1))
        self.assertEqual(self.lauf("retten", "--uid", 1), 0, self.aus)
        fid = self.freigabe_id()
        with mock.patch.object(m, "_verbrauche_freigabe", side_effect=OSError("Platte voll")):
            self.assertEqual(self.lauf("retten", "--uid", 1, "--ausfuehren", "--freigabe", fid), 1, self.aus)
        self.assertEqual(len(self.s.ordner["INBOX"]["mails"]), 1)
        self.assertEqual(json.loads((self.z / "Freigaben.json").read_text(encoding="utf-8"))[fid]["status"], "in_arbeit")
        self.assertEqual(self.lauf("update-bereit"), 0, self.aus)
        self.assertEqual(self.lauf("retten", "--uid", 2), 0, self.aus)
        fid2 = self.freigabe_id()
        self.assertNotIn(fid, json.loads((self.z / "Freigaben.json").read_text(encoding="utf-8")))
        self.assertEqual(self.lauf("retten", "--uid", 2, "--ausfuehren", "--freigabe", fid2), 0, self.aus)
        self.assertEqual(len(self._moves()), 2)
        # Eine nicht abgeschlossene Rettung sperrt weiter.
        m.schreibe(self.z / "Freigaben.json", {"y": {**json.loads("{}"), "konto": "x@example.invalid",
                                                    "aktion": "retten", "status": "in_arbeit", "ziel": "INBOX"}})
        self.assertEqual(self.lauf("update-bereit"), 1, self.aus)

    def test_m11_junk_hinweise_verdraengen_neue_mails_nicht(self):
        self.start()
        self.s.neu("Junk", mail("Amt <bescheid@amt.test>", "Rechnung"))
        self.lauf("pruefen", "--max", 1)
        self.assertEqual(self.entscheide((self.liste()[0], "behalten", "rechnung")), 0, self.aus)
        self.s.neu("Junk", mail("Shop <news@shop.test>", "Neu", tage=1))
        self.assertEqual(self.lauf("pruefen", "--max", 1), 0, self.aus)
        self.assertEqual(sorted(e["uid"] for e in self.liste()), [1, 2])
        self.s.neu("INBOX", mail("Shop <news@shop.test>", "Noch eine", tage=2))
        self.assertEqual(self.lauf("pruefen", "--max", 1), 0, self.aus)
        self.assertEqual(len([e for e in self.liste() if not e.get("junk_offen")]), 1)
        self.assertIn("1 weitere im nächsten Lauf", self.aus)

    def test_m12_abmeldeklaerung_trifft_nur_den_absender(self):
        self.start()
        self.s.neu("Junk", mail("Amt <bescheid@amt.test>", "x"))
        self.assertEqual(self.lauf("retten", "--uid", 1), 0, self.aus)
        konto = json.loads((self.z / "Freigaben.json").read_text(encoding="utf-8"))[self.freigabe_id()]["konto"]
        abm = {"eintraege": [{"id": "example.invalid", "name": "Liste", "domains": ["example.invalid"],
                              "status": "ausgenommen", "datum": "2026-01-01", "weg": "x", "beleg": "x"}]}
        m.schreibe(self.z / "Abmeldungen.json", abm)
        basis_f = {"konto": konto, "aktion": "abmelden", "ordner": "INBOX", "uidvalidity": 1, "uid": 1,
                   "mail_sha256": "0" * 64, "ziel": "https://liste.example.invalid/u", "status": "in_arbeit"}
        m.schreibe(self.z / "Freigaben.json", {
            "alt": basis_f,
            "fremd": {**basis_f, "konto": "anderes@example.invalid", "domain": "example.test"},
            "neu": {**basis_f, "domain": "example.test", "name": "Info"},
        })
        self.assertEqual(self.lauf("abmelden", "--klaeren", "--freigabe", "fremd", "--als", "angenommen"), 1, self.aus)
        self.assertEqual(json.loads((self.z / "Abmeldungen.json").read_text(encoding="utf-8")), abm)
        # Antigravity zu Release 9, Befund 3: Eine alte Freigabe ohne Domain lässt sich als angenommen klären.
        # Abmeldungen.json bleibt unverändert, der Absender kommt getrennt über abmeldung-eintragen.
        self.assertEqual(self.lauf("abmelden", "--klaeren", "--freigabe", "alt", "--als", "angenommen"), 0, self.aus)
        self.assertIn("abmeldung-eintragen", self.aus)
        self.assertEqual(json.loads((self.z / "Abmeldungen.json").read_text(encoding="utf-8")), abm)
        self.assertEqual(json.loads((self.z / "Freigaben.json").read_text(encoding="utf-8"))["alt"]["status"], "geklaert_angenommen")
        self.assertEqual(self.lauf("abmelden", "--klaeren", "--freigabe", "neu", "--als", "angenommen"), 0, self.aus)
        eintraege = {e["id"]: e for e in json.loads((self.z / "Abmeldungen.json").read_text(encoding="utf-8"))["eintraege"]}
        self.assertEqual(eintraege["example.invalid"]["status"], "ausgenommen")
        self.assertEqual(eintraege["example.test"]["status"], "angenommen")

    def test_m13_domains_muss_eine_liste_sein(self):
        self.start()
        p = self.z / "abm.json"
        eintrag = {"name": "Shop", "domains": "example.test", "datum": "2026-12-01", "status": "ausgenommen",
                   "weg": "Browser", "beleg": "x"}
        p.write_text(json.dumps(eintrag), encoding="utf-8")
        self.assertEqual(self.lauf("abmeldung-eintragen", "--datei", p), 1, self.aus)
        self.assertFalse((self.z / "Abmeldungen.json").exists())
        p.write_text(json.dumps({**eintrag, "domains": ["Example.test"]}), encoding="utf-8")
        self.assertEqual(self.lauf("abmeldung-eintragen", "--datei", p), 0, self.aus)
        self.assertEqual(json.loads((self.z / "Abmeldungen.json").read_text(encoding="utf-8"))["eintraege"][0]["domains"], ["example.test"])

    def test_abmeldung_eintragen_nennt_den_fehler(self):
        self.start()
        p = self.z / "abm.json"
        gut = {"name": "Shop", "domains": ["example.test"], "datum": "2026-12-01", "status": "ausgenommen",
               "weg": "Browser", "beleg": "x"}
        for text, erwartet in (("{kaputt", "kein gültiges JSON"), ("[1]", "JSON-Objekt"),
                               (json.dumps({k: v for k, v in gut.items() if k != "datum"}), "Pflichtfelder"),
                               (json.dumps({**gut, "datum": "gestern"}), "JJJJ-MM-TT"),
                               (json.dumps([gut, {**gut, "datum": 5}]), "JJJJ-MM-TT")):
            with self.subTest(text[:30]):
                p.write_text(text, encoding="utf-8")
                self.assertEqual(self.lauf("abmeldung-eintragen", "--datei", p), 1)
                self.assertIn(erwartet, self.aus)
                self.assertFalse((self.z / "Abmeldungen.json").exists())

    def test_volle_platte_wird_benannt(self):
        self.start()
        self.s.neu("INBOX", mail("Shop <a@shop.test>", "Rechnung"))
        with mock.patch.object(m, "schreibe", side_effect=OSError(errno.ENOSPC, "voll")):
            self.assertEqual(self.lauf("pruefen"), 1)
        self.assertIn("Kein freier Speicherplatz", self.aus)

    def test_suchen_blendet_code_im_absender_aus(self):
        self.start()
        self.s.neu("INBOX", mail('"Dein Code 482913" <a@shop.test>', "Anmeldung"))
        self.assertEqual(self.lauf("suchen", "--betreff", "Anmeldung"), 0, self.aus)
        self.assertIn("a@shop.test", self.aus)
        self.assertNotIn("482913", self.aus)

    def test_m15_ausschluss_vergleicht_wie_der_bestand(self):
        nfd = unicodedata.normalize("NFD", "Büro")
        spec = m._dropbox_spec([["Straße"], [nfd], ["Archiv"]])
        with mock.patch.object(m, "_DROPBOX", spec):
            for pfad in ("/Straße/probe.pdf", "/STRASSE/probe.pdf", "/Büro/a.pdf", f"/{nfd}/a.pdf", "/archiv/a.pdf"):
                self.assertFalse(m._ablage_erlaubt(pfad), pfad)
            self.assertTrue(m._ablage_erlaubt("/Rechnungen/a.pdf"))

    def test_m16_uebersichten_zaehlen_nur_eigene_entscheidungen(self):
        self.start()
        self.s.neu("INBOX", mail("Shop <a@shop.test>", "Rechnung A"))
        self.lauf("pruefen")
        self.assertEqual(self.entscheide((self.liste()[0], "behalten", "rechnung")), 0, self.aus)
        self.s.neu("INBOX", mail("Shop <b@shop.test>", "Rechnung B", tage=1))
        with mock.patch.object(m, "KONTO", "anderes@example.invalid"):
            self.lauf("pruefen")
            b = [e for e in self.liste() if e["uid"] == 2][0]
            self.assertEqual(self.entscheide((b, "behalten", "rechnung")), 0, self.aus)
            self.assertIn("Noch ohne Entscheidung: 1", self.aus)
            p = self.z / "abm.json"
            p.write_text(json.dumps({"name": "Shop", "domains": ["shop.test"], "status": "abgemeldet", "weg": "Browser",
                                     "datum": (dt.date.today() - dt.timedelta(days=5)).isoformat(), "beleg": "x"}), encoding="utf-8")
            self.assertEqual(self.lauf("abmeldung-eintragen", "--datei", p), 0, self.aus)
            self.assertEqual(self.lauf("abmeldungen"), 0, self.aus)
        zeile = json.loads((self.z / "Abmeldebericht.json").read_text(encoding="utf-8"))["eintraege"][0]
        self.assertEqual(zeile["zu_pruefen"], 1)
        self.assertEqual([x["uid"] for x in zeile["mails"]], [1])



class TestThemenordner(MailTestBasis):
    """Behaltene Mails in Themenordner: Der Assistent nennt den Ordner, das Programm prüft nur die Liste."""

    def setUp(self):
        namen = ("KONTO", "NUTZER", "IMMER_BEHALTEN", "_DROPBOX", "ZIEL", "UEBERWACHT", "SORTIEREN", "AUSSORTIEREN",
                 "TESTORDNER", "FRUEHERE_ZIEL", "THEMENORDNER")
        p = mock.patch.multiple(m, **{k: getattr(m, k) for k in namen})
        p.start()
        self.addCleanup(p.stop)

    def bereit(self, *themen, sortieren="automatisch", **kw):
        self.start(**kw)
        self.stelle_ein(*(themen or ("Haus", "Reisen", "Konto & Sicherheit", "Persönliches")), sortieren=sortieren)

    def stelle_ein(self, *themen, sortieren="automatisch"):
        m.schreibe(self.z / "einstellungen.json", {"themenordner": list(themen), "sortieren": sortieren})

    def lege(self, n=1, ordner="INBOX", **kw):
        """Neue Mails mit verschiedenem Inhalt, danach pruefen. Liefert die Einträge der Prüfliste."""
        self.nr = getattr(self, "nr", 0)
        uids = []
        for _ in range(n):
            self.nr += 1
            uids.append(self.s.neu(ordner, mail("Amt <post@amt.test>", f"Vorgang {self.nr}", **kw)))
        self.assertEqual(self.lauf("pruefen"), 0, self.aus)
        return [e for e in self.liste() if e["uid"] in uids and e["ordner"] == ordner]

    def ziel(self, *paare, wie="behalten", art="vorgang"):
        """(Eintrag, Ordner) entscheiden. Ohne Ordner fehlt das Feld ganz."""
        (self.z / "e.json").write_text(json.dumps([
            {"instanz_id": e["instanz_id"], "sha256": e["sha256"], "entscheidung": wie, "art": art, "grund": "Test",
             **({"zielordner": t[0]} if t else {})} for e, *t in paare]), encoding="utf-8")
        return self.lauf("entscheiden", "--datei", self.z / "e.json")

    def vormerken(self, *paare):
        (self.z / "v.json").write_text(json.dumps([{"instanz_id": i, "zielordner": t} for i, t in paare]), encoding="utf-8")
        return self.lauf("vormerken", "--datei", self.z / "v.json")

    def verlauf(self, e=None):
        d = json.loads((self.z / "Verlauf.json").read_text(encoding="utf-8"))
        return d[e["instanz_id"]] if e else d

    def moves(self):
        return [b for b in self.s.befehle if b.startswith("UID MOVE")]

    def ausfuehren(self, code=0, *mehr):
        self.assertEqual(self.lauf("sortieren", "--ausfuehren", *mehr), code, self.aus)
        return self.aus

    # T1: Übernahme
    def test_zielordner_wird_uebernommen(self):
        self.bereit()
        a, b = self.lege(2)
        self.assertEqual(self.ziel((a, "Haus"), (b,)), 0, self.aus)
        self.assertEqual([self.verlauf(a)[k] for k in ("zielordner", "sortierung", "status")], ["Haus", "offen", "bleibt"])
        self.assertNotIn("zielordner", self.verlauf(b))
        self.ausfuehren()
        self.assertEqual(list(self.s.ordner["INBOX"]["mails"]), [b["uid"]])

    def test_ohne_einstellung_wie_bisher(self):
        self.start()
        e, = self.lege()
        self.assertEqual(self.ziel((e, "Haus")), 1)
        self.assertFalse((self.z / "Verlauf.json").exists() and self.verlauf())
        self.assertEqual(self.ziel((e,)), 0)
        self.assertIn("Nichts einzusortieren", self.ausfuehren())
        self.assertIn("Keine Themenordner eingestellt", self.lauf("themenordner") or self.aus)
        self.assertEqual(self.moves(), [])

    # T2: Ablehnung
    def test_unzulaessiger_zielordner(self):
        self.bereit()
        e, = self.lege()
        for name in ("Urlaub", "haus", "INBOX", "Deleted Messages", "Gefiltert", "", 7, ["Haus"], {}):
            self.assertEqual(self.ziel((e, name)), 1, name)
            self.assertIn("NICHT übernommen", self.aus)
        self.assertEqual(self.ziel((e, "Haus"), wie="aussortieren", art="newsletter"), 1)
        self.assertEqual(self.verlauf(), {})

    def test_einstellung_wird_geprueft(self):
        self.start()
        for liste in ("Haus", [3], [""], [" Haus"], ["a//b"], ["Haus", "haus"], ["Notes"], ["INBOX"], ["Gefiltert"],
                      ["x" * 65], ['a"b'], ["a\nb"], [f"o{i}" for i in range(51)]):
            (self.z / "a.json").write_text(json.dumps({"themenordner": liste}), encoding="utf-8")
            self.assertEqual(self.lauf("einrichten", "--speichern", self.z / "a.json"), 1, liste)
            self.assertFalse((self.z / "einstellungen.json").exists())
            m.THEMENORDNER = ()
        (self.z / "a.json").write_text(json.dumps({"themenordner": ["Konto & Sicherheit", "Persönliches"]}), encoding="utf-8")
        self.assertEqual(self.lauf("einrichten", "--speichern", self.z / "a.json"), 0, self.aus)
        self.assertEqual(self.lauf("einrichten", "--zeigen"), 0)
        self.assertEqual(json.loads(self.aus)["themenordner"], ["Konto & Sicherheit", "Persönliches"])

    def test_systemordner_per_merkmal_und_schreibweise(self):
        for name, attr in (("Haus", "\\Archive"), ("HAUS", "\\HasNoChildren")):
            with self.subTest(name):
                self.bereit()
                self.s.ordner[name] = {"val": 7, "next": 1, "modseq": 1, "attrs": [attr], "mails": {}}
                e, = self.lege()
                self.ziel((e, "Haus"))
                self.assertIn("GESTOPPT", self.ausfuehren(1))
                self.assertEqual(self.moves(), [])

    # T3: Probe
    def test_probe_bewegt_nichts(self):
        self.bereit()
        a, b = self.lege(2)
        self.ziel((a, "Haus"), (b, "Reisen"))
        vorher = self.verlauf()
        self.s.befehle.clear()
        self.assertEqual(self.lauf("sortieren"), 0)
        self.assertIn("-> Haus", self.aus)
        self.assertIn("2 Mail(s) würden", self.aus)
        self.assertEqual(self.s.befehle, [])
        self.assertEqual(self.verlauf(), vorher)

    # T4: Anlegen und bewegen
    def test_ordner_anlegen_und_bewegen(self):
        self.bereit()
        a, b, c = self.lege(3)
        self.ziel((a, "Haus"), (b, "Persönliches"), (c, "Konto & Sicherheit"))
        self.ausfuehren()
        self.assertEqual(self.s.ordner["INBOX"]["mails"], {})
        for name in ("Haus", "Pers&APY-nliches", "Konto &- Sicherheit"):
            self.assertEqual(len(self.s.ordner[name]["mails"]), 1, name)
        v = self.verlauf(a)
        self.assertEqual([v[k] for k in ("status", "sortierung", "ziel_ordner", "ziel_uidvalidity", "ziel_uid")],
                         ["einsortiert", "einsortiert", "Haus", 99, 1])
        self.assertFalse({"transfer", "ziel_stand_uid", "ziel_stand_val"} & set(v))
        self.ausfuehren()
        self.assertEqual(len(self.moves()), 3)
        self.assertEqual(self.lauf("pruefen"), 0)
        self.assertEqual(self.liste(), [])

    def test_zerlegte_umlaute_auf_dem_server(self):
        self.bereit()
        roh = m.utf7_schreiben(unicodedata.normalize("NFD", "Persönliches")).decode()
        self.s.ordner[roh] = {"val": 7, "next": 1, "modseq": 1, "attrs": [], "mails": {}}
        e, = self.lege()
        self.ziel((e, "Persönliches"))
        self.ausfuehren()
        self.assertEqual(len(self.s.ordner[roh]["mails"]), 1)
        self.assertNotIn("Pers&APY-nliches", self.s.ordner)

    # T5: Kennung der Zielordner
    def test_ersetzter_ordner_stoppt_vor_jeder_bewegung(self):
        self.bereit()
        a, = self.lege()
        self.ziel((a, "Haus"))
        self.ausfuehren()
        b, c = self.lege(2)
        self.ziel((b, "Reisen"), (c, "Haus"))
        self.s.ordner["Haus"]["val"] = 77
        self.assertIn("GESTOPPT", self.ausfuehren(1))
        self.assertEqual(len(self.moves()), 1)
        self.assertEqual(self.lauf("themenordner"), 0)
        self.assertIn("Haus: ERSETZT", self.aus)
        self.assertEqual(self.lauf("themenordner", "--bestaetigen", "Haus"), 0)
        self.ausfuehren()
        self.assertEqual(len(self.s.ordner["Haus"]["mails"]), 2)

    def test_ordner_waehrend_des_laufs_ersetzt(self):
        self.bereit()
        self.ziel(*((e, "Haus") for e in self.lege(3)))

        def ersetze(befehl, rest, s, name, aktuell):
            # Sobald die erste Mail als einsortiert gespeichert ist.
            if any(v["status"] == "einsortiert" for v in self.verlauf().values()):
                s.ordner["Haus"]["val"] = 77
        self.s.hook = ersetze
        self.assertIn("GESTOPPT", self.ausfuehren(1))
        self.assertEqual(len(self.moves()), 1)
        self.assertEqual(sum(v["sortierung"] == "offen" for v in self.verlauf().values()), 2)

    def test_verschwundener_ordner_wird_nicht_still_neu_angelegt(self):
        self.bereit()
        a, = self.lege()
        self.ziel((a, "Haus"))
        self.ausfuehren()
        self.s.ordner["Haus alt"] = self.s.ordner.pop("Haus")
        b, = self.lege()
        self.ziel((b, "Haus"))
        self.assertIn("fehlt", self.ausfuehren(1))
        self.assertNotIn("Haus", self.s.ordner)
        self.assertEqual(self.lauf("themenordner", "--bestaetigen", "Haus"), 0)
        self.ausfuehren()
        self.assertEqual(len(self.s.ordner["Haus"]["mails"]), 1)

    # T6: Abbruch
    def test_abbruch_nach_move(self):
        self.bereit()
        a, b = self.lege(2)
        self.ziel((a, "Haus"), (b, "Haus"))
        self.s.abbruch_bei = "move_nach"
        self.ausfuehren(1)
        self.assertEqual(sorted(v["status"] for v in self.verlauf().values()), ["bleibt", "in_arbeit"])
        self.assertEqual(self.lauf("verschieben", "--ausfuehren"), 0)       # nichts vorgemerkt
        self.assertEqual(self.lauf("update-bereit"), 1)
        self.assertEqual(self.lauf("sortieren"), 0)
        self.assertIn("zuerst geklärt", self.aus)
        self.assertIn("nach Abbruch im Ziel bestätigt", self.ausfuehren())
        self.assertEqual(len(self.moves()), 2)
        self.assertEqual(len(self.s.ordner["Haus"]["mails"]), 2)
        self.assertEqual({v["ziel_uid"] for v in self.verlauf().values()}, {1, 2})
        self.assertEqual(self.lauf("update-bereit"), 0)

    def test_abbruch_vor_move(self):
        self.bereit()
        e, = self.lege()
        self.ziel((e, "Haus"))
        self.s.abbruch_bei = "move_vor"
        self.ausfuehren(1)
        self.assertIn("hat nicht stattgefunden", self.ausfuehren())
        self.assertEqual(self.verlauf(e)["sortierung"], "offen")
        self.assertNotIn("transfer", self.verlauf(e))
        self.ausfuehren()
        self.assertEqual(self.verlauf(e)["status"], "einsortiert")

    def test_unklarer_verbleib_sperrt_und_wird_nicht_wiederholt(self):
        self.bereit()
        a, b = self.lege(2)
        w = self.s.neu("INBOX", mail("Shop <news@shop.test>", "Rabatt"))
        self.lauf("pruefen")
        werbung = next(x for x in self.liste() if x["uid"] == w)
        self.entscheide((werbung, "aussortieren", "newsletter"))
        self.ziel((a, "Haus"), (b, "Haus"))
        self.s.abbruch_bei = "move_nach"
        self.ausfuehren(1)
        self.s.ordner["Haus"]["mails"].clear()
        for _ in range(2):
            self.assertIn("Transfer unklar", self.ausfuehren(1))
        self.assertEqual(self.lauf("verschieben", "--ausfuehren"), 1)
        self.assertIn("Begonnene Einsortierung", self.aus)
        self.assertEqual(len(self.moves()), 1)

    def test_aeltere_kopie_im_ziel_ist_kein_beleg(self):
        self.bereit()
        self.s.ordner["Haus"] = {"val": 7, "next": 1, "modseq": 1, "attrs": [], "mails": {}}
        e, = self.lege()
        self.s.neu("Haus", self.s.ordner["INBOX"]["mails"][e["uid"]][0])
        self.ziel((e, "Haus"))
        self.s.abbruch_bei = "move_vor"
        self.ausfuehren(1)
        self.s.ordner["INBOX"]["mails"].clear()
        self.assertIn("Transfer unklar", self.ausfuehren(1))

    def test_offener_aussortier_transfer_sperrt_sortieren(self):
        self.bereit()
        a, = self.lege()
        self.ziel((a, "Haus"))
        w = self.s.neu("INBOX", mail("Shop <news@shop.test>", "Rabatt"))
        self.lauf("pruefen")
        self.entscheide((next(x for x in self.liste() if x["uid"] == w), "aussortieren", "newsletter"))
        self.s.abbruch_bei = "move_nach"
        self.assertEqual(self.lauf("verschieben", "--ausfuehren"), 1)
        self.assertIn("Erst klaeren", self.ausfuehren(1))
        self.assertEqual(len(self.moves()), 1)

    def test_verspaeteter_move_wird_im_themenordner_erkannt(self):
        self.bereit()
        a, = self.lege()
        self.ziel((a, "Haus"))
        self.s.abbruch_bei = "move_vor"
        self.ausfuehren(1)
        self.assertIn("nicht stattgefunden", self.ausfuehren())
        self.s.ordner["Haus"]["mails"][1] = self.s.ordner["INBOX"]["mails"].pop(a["uid"])
        self.assertIn("verspätet", self.ausfuehren())
        v = self.verlauf(a)
        self.assertEqual((v["sortierung"], v["ziel_ordner"], v["ziel_uid"]), ("einsortiert", "Haus", 1))
        self.assertNotIn("move_versucht", v)
        self.assertEqual(len(self.moves()), 1)

    def test_nach_abbruch_im_themenordner_markiert(self):
        # Eine behaltene Mail liegt im richtigen Ordner. Die Markierung wird genannt, bewegt wird nichts.
        for befehl in (("sortieren", "--ausfuehren"), ("klaeren",)):
            with self.subTest(befehl):
                self.bereit()
                a, = self.lege()
                self.ziel((a, "Haus"))
                self.s.abbruch_bei = "move_nach"
                self.ausfuehren(1)
                next(iter(self.s.ordner["Haus"]["mails"].values()))[1].add("\\Flagged")
                self.assertEqual(self.lauf(*befehl), 0, self.aus)
                self.assertEqual(self.verlauf(a)["sortierung"], "einsortiert")
                self.assertIn("inzwischen markiert", self.verlauf(a)["status_grund"])
                self.assertEqual(len(self.moves()), 1)

    def test_verschwundene_oder_fremde_mail(self):
        self.bereit()
        a, b = self.lege(2)
        self.ziel((a, "Haus"), (b, "Haus"))
        del self.s.ordner["INBOX"]["mails"][a["uid"]]
        self.s.ordner["INBOX"]["mails"][b["uid"]][0] = mail("X <x@x.test>", "andere Mail")
        self.ausfuehren(1)
        self.assertEqual(self.moves(), [])
        self.assertEqual({v["sortierung"] for v in self.verlauf().values()}, {"nicht_gefunden"})

    def test_markierte_bleiben_liegen(self):
        self.bereit()
        a, b = self.lege(2)
        self.ziel((a, "Haus"), (b, "Haus"))
        post = self.s.ordner["INBOX"]["mails"]
        post[a["uid"]][1].add("\\Flagged")
        self.ausfuehren()
        self.assertEqual(list(post), [a["uid"]])
        self.assertEqual((self.verlauf(a)["status"], self.verlauf(a)["sortierung"]), ("bleibt", "offen"))
        post[a["uid"]][1].clear()
        self.ausfuehren()
        self.assertEqual(post, {})

    def test_waehrend_move_markiert_wird_zurueckgelegt(self):
        self.bereit(kopiere_flags=True)
        e, = self.lege()
        self.ziel((e, "Haus"))

        def markiere(befehl, rest, s, name, aktuell):
            if rest.startswith("UID MOVE") and name == "INBOX":
                aktuell["mails"][e["uid"]][1].add("\\Flagged")
        self.s.hook = markiere
        self.ausfuehren()
        self.assertEqual(self.verlauf(e)["status"], "zurueckgelegt")
        self.assertEqual((len(self.s.ordner["INBOX"]["mails"]), self.s.ordner["Haus"]["mails"]), (1, {}))
        self.ausfuehren()
        self.assertEqual(len(self.moves()), 2)

    # T8: Auffällige Mails und Anhänge
    def test_auffaellige_mail_darf_sortiert_werden(self):
        self.bereit()
        e, = self.lege(auth=None, anhang="r.pdf")
        self.assertNotEqual(e["echtheit"]["urteil"], "ok")
        self.ziel((e, "Haus"))
        self.assertEqual(self.verlauf(e)["anhaenge_status"], "gesperrt")
        self.ausfuehren()
        self.assertEqual((self.verlauf(e)["status"], self.verlauf(e)["anhaenge_status"]), ("einsortiert", "gesperrt"))
        self.assertEqual(self.lauf("lesen", "--ordner", "Haus", "--uid", 1, "--anhaenge", self.z / "anh"), 1)

    def test_nicht_lesbare_mail_wird_nie_einsortiert(self):
        self.bereit()
        self.s.neu("INBOX", b"From: Fremd <a@fremd.test>\r\nSubject: Tief\r\nMIME-Version: 1.0\r\n"
                   + b"Content-Type: message/rfc822\r\n\r\n" * 40 + b"Subject: Ende\r\n\r\nx")
        self.assertEqual(self.lauf("pruefen"), 0, self.aus)
        e, = self.liste()
        self.assertTrue(e["nicht_lesbar"])
        self.assertEqual(self.ziel((e, "Haus")), 1)
        self.assertIn("nicht lesbar, wird nicht einsortiert", self.aus)
        self.assertEqual(self.ziel((e,)), 0, self.aus)
        self.assertTrue(self.verlauf(e)["nicht_lesbar"])
        self.assertEqual(self.vormerken((e["instanz_id"], "Haus")), 1)
        self.assertEqual(self.vormerken((e["instanz_id"], None)), 0, self.aus)
        # Auch eine schon vorhandene Vormerkung bewegt nichts.
        v = self.verlauf()
        v[e["instanz_id"]].update(zielordner="Haus", sortierung="offen")
        m.schreibe(self.z / "Verlauf.json", v)
        self.assertIn("nicht lesbar", self.ausfuehren())
        self.assertEqual(self.moves(), [])

    def test_alte_vormerkung_bewegt_keine_nicht_lesbare_mail(self):
        # Prüfbericht Runde 4, M1: Verlauf aus einer Version, die nicht lesbare Mails nicht kennzeichnete.
        self.bereit()
        self.s.neu("INBOX", b"From: Fremd <a@fremd.test>\r\nSubject: Tief\r\nMIME-Version: 1.0\r\n"
                   + b"Content-Type: message/rfc822\r\n\r\n" * 40 + b"Subject: Ende\r\n\r\nx")
        self.lauf("pruefen")
        e, = self.liste()
        self.ziel((e,))
        v = self.verlauf()
        v[e["instanz_id"]].pop("nicht_lesbar")
        v[e["instanz_id"]].update(zielordner="Haus", sortierung="offen")
        m.schreibe(self.z / "Verlauf.json", v)
        self.ausfuehren(1)
        self.assertIn("Mail nicht lesbar", self.aus)
        self.assertEqual(self.moves(), [])
        self.assertTrue(self.verlauf(e)["nicht_lesbar"])
        self.ausfuehren(0)  # danach nur noch ein Hinweis, kein Dauerfehler
        self.assertEqual(self.moves(), [])

    def test_lesestatus_wechselt_auch_bei_gleicher_entscheidung(self):
        # Prüfbericht Runde 4, M2. Junk-Mails erscheinen auch nach „behalten“ wieder in der Prüfliste.
        self.bereit()
        e, = self.lege(ordner="Junk")
        self.assertEqual(self.ziel((e, "Haus")), 0, self.aus)
        lern = (self.z / "Lernregeln.json").read_text(encoding="utf-8")
        with mock.patch.object(m, "zerlege", side_effect=ValueError("kaputt")):
            self.assertEqual(self.lauf("pruefen"), 0, self.aus)
        e, = self.liste()
        self.assertTrue(e["nicht_lesbar"])
        self.assertEqual(self.ziel((e,)), 0, self.aus)
        self.assertTrue(self.verlauf(e)["nicht_lesbar"])
        self.assertNotIn("zielordner", self.verlauf(e))
        self.assertEqual(self.lauf("pruefen"), 0, self.aus)
        e, = self.liste()
        self.assertEqual(self.ziel((e,)), 0, self.aus)
        self.assertNotIn("nicht_lesbar", self.verlauf(e))
        self.assertEqual((self.z / "Lernregeln.json").read_text(encoding="utf-8"), lern)
        self.assertEqual(self.vormerken((e["instanz_id"], "Haus")), 0, self.aus)

    def test_gerettete_nicht_lesbare_mail_bleibt_gesperrt(self):
        self.bereit()
        self.s.neu("Junk", b"From: Fremd <a@fremd.test>\r\nSubject: Tief\r\nMIME-Version: 1.0\r\n"
                   + b"Content-Type: message/rfc822\r\n\r\n" * 40 + b"Subject: Ende\r\n\r\nx")
        self.assertEqual(self.lauf("retten", "--uid", 1), 0, self.aus)
        fid = next(iter(json.loads((self.z / "Freigaben.json").read_text(encoding="utf-8"))))
        self.assertEqual(self.lauf("retten", "--uid", 1, "--ausfuehren", "--freigabe", fid), 0, self.aus)
        (iid, v), = self.verlauf().items()
        self.assertEqual((v["status"], v["nicht_lesbar"]), ("gerettet", True))
        self.assertEqual(self.vormerken((iid, "Haus")), 1)

    def test_offene_anhaenge_zuerst(self):
        self.bereit()
        e, = self.lege(anhang="r.pdf")
        self.ziel((e, "Haus"))
        self.assertIn("Anhänge noch offen", self.ausfuehren())
        self.assertEqual(self.moves(), [])
        d = self.verlauf()
        d[e["instanz_id"]]["anhaenge_status"] = "fertig"
        m.schreibe(self.z / "Verlauf.json", d)
        self.ausfuehren()
        self.assertEqual(len(self.moves()), 1)

    # T9: Höchstgrenze
    def test_gemeinsame_hoechstgrenze(self):
        self.bereit()
        werbung = [self.s.neu("INBOX", mail("Shop <news@shop.test>", f"Rabatt {i}")) for i in range(12)]
        rest = self.lege(16)
        self.entscheide(*((e, "aussortieren", "newsletter") for e in self.liste() if e["uid"] in werbung))
        self.ziel(*((e, "Haus") for e in rest))
        self.assertEqual(self.lauf("verschieben", "--ausfuehren"), 0, self.aus)
        self.assertIn("8 weitere folgen", self.ausfuehren())
        self.assertEqual((len(self.s.ordner["Gefiltert"]["mails"]), len(self.s.ordner["Haus"]["mails"])), (12, 8))
        self.assertIn("Höchstgrenze", self.ausfuehren())
        self.assertEqual(len(self.moves()), 20)
        self.lauf("pruefen")
        self.ausfuehren()
        self.assertEqual(len(self.s.ordner["Haus"]["mails"]), 16)

    def test_hoechstgrenze_auch_fuer_verschieben(self):
        self.bereit()
        self.ziel(*((e, "Haus") for e in self.lege(20)))
        w = self.s.neu("INBOX", mail("Shop <news@shop.test>", "Rabatt"))
        self.lauf("pruefen")
        self.entscheide((next(x for x in self.liste() if x["uid"] == w), "aussortieren", "newsletter"))
        self.ausfuehren()
        self.assertEqual(self.lauf("verschieben", "--ausfuehren"), 0)
        self.assertIn("Höchstgrenze", self.aus)
        self.assertEqual(len(self.moves()), 20)

    # Nachträglich vormerken, Einstellungen, Zusammenspiel
    def test_vormerken(self):
        self.bereit()
        a, b = self.lege(2)
        self.ziel((a,), (b,))
        vorher = self.verlauf()
        self.assertEqual(self.vormerken((a["instanz_id"], "Haus"), (b["instanz_id"], "Urlaub")), 1)
        self.assertEqual(self.vormerken((a["instanz_id"], "Haus"), ("fehlt", "Haus")), 1)
        self.assertEqual(self.verlauf(), vorher)
        self.assertEqual(self.vormerken((a["instanz_id"], "Haus"), (b["instanz_id"], "Haus")), 0)
        self.assertEqual(self.vormerken((b["instanz_id"], None)), 0)
        self.assertEqual(self.verlauf(b), vorher[b["instanz_id"]])
        self.ausfuehren()
        self.assertEqual(list(self.s.ordner["INBOX"]["mails"]), [b["uid"]])
        self.assertEqual(self.vormerken((a["instanz_id"], "Reisen")), 1)

    def test_erneut_entscheiden(self):
        self.bereit()
        e, = self.lege()
        lern = self.z / "Lernregeln.json"
        self.ziel((e,))
        stand = lern.read_text(encoding="utf-8")
        self.assertIn("amt.test", stand)
        self.ziel((e, "Haus"))
        self.assertEqual(self.verlauf(e)["zielordner"], "Haus")
        self.assertEqual(lern.read_text(encoding="utf-8"), stand)       # keine Zuordnung gelernt
        self.assertEqual(self.ziel((e,)), 0)            # Feld fehlt: bleibt
        self.assertIn("schon genauso", self.aus)
        self.assertEqual(self.verlauf(e)["zielordner"], "Haus")
        self.assertEqual(self.ziel((e, None)), 0)       # null: aufgehoben
        self.assertNotIn("zielordner", self.verlauf(e))
        self.ziel((e, "Haus"))
        self.ausfuehren()
        self.assertEqual(self.ziel((e, "Reisen")), 1)
        self.assertIn("abgeschlossen (einsortiert)", self.aus)

    def test_korrigieren_auf_aussortieren_hebt_vormerkung_auf(self):
        self.bereit()
        e, = self.lege()
        self.ziel((e, "Haus"))
        self.assertEqual(self.lauf("korrigieren", "--ordner", "INBOX", "--uid", e["uid"], "--sha256", e["sha256"],
                                   "--entscheidung", "aussortieren", "--art", "newsletter", "--grund", "x"), 0, self.aus)
        self.assertNotIn("zielordner", self.verlauf(e))
        self.assertIn("Nichts einzusortieren", self.ausfuehren())

    def test_sortiermodus_gilt_auch_hier(self):
        self.bereit(sortieren="vorschlagen")
        a, b = self.lege(2)
        self.ziel((a, "Haus"), (b, "Haus"))
        self.ausfuehren(1)
        self.assertEqual(self.moves(), [])
        self.ausfuehren(0, "--nur-instanz", a["instanz_id"])
        self.assertEqual(list(self.s.ordner["INBOX"]["mails"]), [b["uid"]])
        self.stelle_ein("Haus", sortieren="aus")
        self.ausfuehren(1)
        self.ausfuehren(1, "--nur-instanz", b["instanz_id"])
        self.assertEqual(self.vormerken((b["instanz_id"], "Haus")), 1)
        c, = self.lege()
        self.assertEqual(self.ziel((c, "Haus")), 1)
        self.assertEqual(len(self.moves()), 1)

    def test_ordner_nicht_mehr_erlaubt(self):
        self.bereit()
        e, = self.lege()
        self.ziel((e, "Haus"))
        self.stelle_ein("Reisen")
        self.assertIn("nicht mehr in der Einstellung", self.ausfuehren())
        self.assertEqual(self.moves(), [])

    def test_anderes_konto(self):
        self.bereit()
        e, = self.lege()
        self.ziel((e, "Haus"))
        with mock.patch.dict(os.environ, ICLOUD_KONTO="zweites@example.invalid"):
            self.assertIn("Nichts einzusortieren", self.ausfuehren())
            self.assertEqual(self.vormerken((e["instanz_id"], "Reisen")), 1)
        self.assertEqual(self.moves(), [])

    def test_ordnerwahl_haengt_nicht_am_inhalt(self):
        """Weder Absender noch Betreff, Art oder immer_behalten bestimmen den Ordner."""
        self.bereit("Haus", "Versicherung")
        uid = self.s.neu("INBOX", mail("V <post@versicherung.test>", "Versicherung Haus Rechnung"))
        self.lauf("pruefen")
        e = next(x for x in self.liste() if x["uid"] == uid)
        self.ziel((e,), art="vertrag")
        self.assertIn("Nichts einzusortieren", self.ausfuehren())
        self.assertEqual(self.vormerken((e["instanz_id"], "Haus")), 0)
        self.ausfuehren()
        self.assertEqual(len(self.s.ordner["Haus"]["mails"]), 1)

    def test_testmail_wird_nie_einsortiert(self):
        self.bereit()
        e, = self.lege()
        self.ziel((e, "Haus"))
        m.schreibe(self.z / "MoveNachweis.json", {"phase": "bestaetigt", "sha256": e["sha256"],
                                                  "standort": {"ordner_val": 5, "uid": 1}})
        with mock.patch.object(m, "hat_move", return_value=True):
            self.assertIn("Das ist die Testmail", self.ausfuehren(1))
        self.assertEqual(self.moves(), [])

    def test_gerettete_mail_verliert_alte_vormerkung(self):
        self.bereit()
        e, = self.lege(ordner="Junk")
        self.ziel((e, "Haus"))
        self.assertEqual(self.lauf("retten", "--uid", e["uid"]), 0)
        self.assertEqual(self.lauf("retten", "--uid", e["uid"], "--ausfuehren", "--freigabe", self.freigabe_id()), 0, self.aus)
        (iid, v), = self.verlauf().items()
        self.assertNotIn("zielordner", v)
        self.assertEqual(self.vormerken((iid, "Haus")), 0, self.aus)
        self.ausfuehren()
        self.assertEqual(len(self.s.ordner["Haus"]["mails"]), 1)


class TestUnterordner(MailTestBasis):
    """Themenordner als Pfad. In Einstellungen und Entscheidungen immer mit „/“, auf der Leitung wie LIST es nennt."""
    setUp, bereit, stelle_ein, lege = (TestThemenordner.setUp, TestThemenordner.bereit, TestThemenordner.stelle_ein,
                                       TestThemenordner.lege)
    ziel, vormerken, verlauf = TestThemenordner.ziel, TestThemenordner.vormerken, TestThemenordner.verlauf
    moves, ausfuehren = TestThemenordner.moves, TestThemenordner.ausfuehren

    def ordner(self, *namen, val=7, attrs=("\\HasNoChildren",), **mehr):
        for n in namen:
            self.s.ordner[n] = {"val": val, "next": 1, "modseq": 1, "attrs": list(attrs), "mails": {}, **mehr}

    def angelegt(self):
        return [re.search(r'"(.+)"', b)[1] for b in self.s.befehle if b.startswith("CREATE")]

    def anzahl(self, name):
        return len(self.s.ordner[name]["mails"])

    def kennungen(self):
        return m.lade(self.z / "ThemenKennungen.json", {}).get("ordner", {})

    def einsortieren(self, *namen, code=0):
        """Je Ordner eine neue Mail entscheiden und den Lauf ausführen."""
        paare = list(zip(self.lege(len(namen)), namen))
        self.assertEqual(self.ziel(*paare), 0, self.aus)
        return self.ausfuehren(code)

    # U1: vorhandene Unterordner
    def test_vorhandene_unterordner_zweistufig_und_tiefer(self):
        self.bereit("Haus", "Finanzen/Rechnungen", "Finanzen/Steuer/2025/Belege")
        self.ordner("Finanzen", "Finanzen/Rechnungen", "Finanzen/Steuer", "Finanzen/Steuer/2025",
                    "Finanzen/Steuer/2025/Belege")
        self.einsortieren("Finanzen/Rechnungen", "Finanzen/Steuer/2025/Belege", "Haus")
        self.assertEqual([self.anzahl(n) for n in ("Finanzen", "Finanzen/Rechnungen", "Finanzen/Steuer",
                                                   "Finanzen/Steuer/2025", "Finanzen/Steuer/2025/Belege", "Haus")],
                         [0, 1, 0, 0, 1, 1])
        self.assertEqual(self.angelegt(), ["Haus"])  # nur der einfache Ordner, wie bisher
        self.assertEqual(self.kennungen(), {"Finanzen/Rechnungen": 7, "Finanzen/Steuer/2025/Belege": 7, "Haus": 99})
        self.assertEqual({v["ziel_ordner"] for v in self.verlauf().values()},
                         {"Finanzen/Rechnungen", "Finanzen/Steuer/2025/Belege", "Haus"})

    def test_oberordner_und_unterordner_sind_getrennte_ziele(self):
        self.bereit("Finanzen", "Finanzen/Rechnungen")
        self.ordner("Finanzen", val=11)
        self.ordner("Finanzen/Rechnungen", val=12)
        self.einsortieren("Finanzen", "Finanzen/Rechnungen", "Finanzen/Rechnungen")
        self.assertEqual((self.anzahl("Finanzen"), self.anzahl("Finanzen/Rechnungen")), (1, 2))
        self.assertEqual(self.kennungen(), {"Finanzen": 11, "Finanzen/Rechnungen": 12})

    def test_umlaute_kaufmanns_und_und_list_literal(self):
        self.bereit("Persönliches/Ämter & Co")
        ober = m.utf7_schreiben(unicodedata.normalize("NFD", "Persönliches")).decode()
        name = ober + "/" + m.utf7_schreiben("Ämter & Co").decode()
        self.ordner(ober)
        self.assertEqual(self.lauf("themenordner", "--bestaetigen", "Persönliches/Ämter & Co"), 0, self.aus)
        self.assertEqual(self.angelegt(), [name])  # unter dem vorhandenen, zerlegt geschriebenen Oberordner
        self.s.list_literal = name
        self.einsortieren("Persönliches/Ämter & Co")
        self.assertEqual(self.anzahl(name), 1)

    # U2: fehlende Unterordner
    def test_fehlende_ordner_entstehen_vor_der_ersten_bewegung(self):
        self.bereit("Haus", "Finanzen/Steuer/2025")
        self.ziel(*zip(self.lege(2), ("Haus", "Finanzen/Steuer/2025")))
        self.s.befehle.clear()
        self.assertEqual(self.lauf("sortieren"), 0, self.aus)
        self.assertIn("Noch nicht benutzt: „Haus“, „Finanzen/Steuer/2025“.", self.aus)
        self.assertEqual(self.s.befehle, [])  # Vorschau ohne Anmeldung
        aus = self.ausfuehren()
        for stufe in ("Haus", "Finanzen", "Finanzen/Steuer", "Finanzen/Steuer/2025"):
            self.assertIn(f"Ordner „{stufe}“ angelegt.", aus)
        self.assertEqual(self.angelegt(), ["Haus", "Finanzen", "Finanzen/Steuer", "Finanzen/Steuer/2025"])
        folge = [b.split()[0] if b.startswith("CREATE") else "MOVE" for b in self.s.befehle
                 if b.startswith(("CREATE", "UID MOVE"))]
        self.assertEqual(folge, ["CREATE"] * 4 + ["MOVE"] * 2)
        self.assertEqual((self.anzahl("Finanzen/Steuer/2025"), self.anzahl("Finanzen"), self.anzahl("Haus")), (1, 0, 1))
        self.assertEqual(self.kennungen(), {"Haus": 99, "Finanzen/Steuer/2025": 99})
        self.einsortieren("Haus")
        self.assertEqual(self.lauf("sortieren"), 0)
        self.assertNotIn("Noch nicht benutzt", self.aus)

    def test_scheitert_das_anlegen_wird_nichts_bewegt(self):
        self.bereit("Haus", "Finanzen/Steuer/2025")
        self.s.create_nein = ("Finanzen/Steuer/2025",)
        self.assertIn("anlegen fehlgeschlagen", self.einsortieren("Haus", "Finanzen/Steuer/2025", code=1))
        self.assertEqual(self.moves(), [])
        self.assertEqual({v["sortierung"] for v in self.verlauf().values()}, {"offen"})
        self.s.create_nein = ()
        self.s.befehle.clear()
        self.ausfuehren()
        self.assertEqual(self.angelegt(), ["Finanzen/Steuer/2025"])
        self.assertEqual((self.anzahl("Haus"), self.anzahl("Finanzen/Steuer/2025")), (1, 1))

    def test_benutzter_oberordner_entsteht_nie_neu(self):
        # „Finanzen“ wurde nach „Geld“ umbenannt. Ein neuer Unterordner darf „Finanzen“ nicht wiederbeleben.
        for neu in ("Finanzen/Steuer", "Finanzen"):
            with self.subTest(neu):
                self.bereit("Haus", "Finanzen/Rechnungen", neu)
                (self.z / "ThemenKennungen.json").unlink(missing_ok=True)
                self.ordner("Finanzen", "Finanzen/Rechnungen")
                self.einsortieren("Finanzen/Rechnungen")
                for n in ("Finanzen", "Finanzen/Rechnungen"):
                    self.s.ordner[n.replace("Finanzen", "Geld")] = self.s.ordner.pop(n)
                self.s.befehle.clear()
                aus = self.einsortieren("Haus", neu, code=1)
                self.assertIn("„Finanzen/Rechnungen“ fehlt, war schon in Gebrauch", aus)
                self.assertEqual((self.moves(), self.angelegt()), ([], []))
                self.assertEqual(self.lauf("themenordner"), 0)
                self.assertIn(f"  {neu}: FEHLT, „Finanzen/Rechnungen“ war schon in Gebrauch\n", self.aus)
                self.assertEqual(self.lauf("themenordner", "--bestaetigen", neu), 0, self.aus)
                self.ausfuehren()
                self.assertEqual((self.anzahl(neu), self.anzahl("Geld/Rechnungen")), (1, 1))

    def test_verschobener_ordner_wird_durch_den_neuen_pfad_ersetzt(self):
        self.bereit("Haus", "Belege")
        self.einsortieren("Belege")
        self.s.ordner["Finanzen/Belege"] = self.s.ordner.pop("Belege")
        self.ordner("Finanzen")
        self.assertIn("„Belege“ fehlt, war schon in Gebrauch", self.einsortieren("Haus", "Belege", code=1))
        self.stelle_ein("Haus", "Finanzen/Belege")
        offen = [i for i, v in self.verlauf().items() if v.get("zielordner") == "Belege" and v["sortierung"] == "offen"]
        self.assertEqual(self.vormerken(*[(i, "Finanzen/Belege") for i in offen]), 0, self.aus)
        self.ausfuehren()
        self.assertEqual((self.anzahl("Finanzen/Belege"), self.anzahl("Haus")), (2, 1))
        self.assertNotIn("Belege", self.s.ordner)

    def test_nur_fehlende_stufen_werden_angelegt(self):
        self.bereit("Finanzen/Steuer/2025")
        self.ordner("Finanzen", val=11)
        self.assertEqual(self.lauf("themenordner", "--bestaetigen", "Finanzen/Steuer/2025"), 0, self.aus)
        self.assertEqual(self.angelegt(), ["Finanzen/Steuer", "Finanzen/Steuer/2025"])
        self.assertEqual(self.s.ordner["Finanzen"]["val"], 11)
        self.assertEqual(self.lauf("themenordner", "--bestaetigen", "Finanzen/Steuer/2025"), 0, self.aus)
        self.assertEqual(len(self.angelegt()), 2)

    def test_abbruch_beim_anlegen_ist_wiederholbar(self):
        self.bereit("Finanzen/Steuer/2025")
        self.s.create_nein = ("Finanzen/Steuer/2025",)
        self.assertEqual(self.lauf("themenordner", "--bestaetigen", "Finanzen/Steuer/2025"), 1)
        self.assertIn("Ordner „Finanzen/Steuer“ angelegt.", self.aus)
        self.assertIn("Finanzen/Steuer/2025 anlegen fehlgeschlagen", self.aus)
        self.assertEqual(self.kennungen(), {})
        self.s.create_nein = ()
        self.assertEqual(self.lauf("themenordner", "--bestaetigen", "Finanzen/Steuer/2025"), 0, self.aus)
        self.assertEqual(self.angelegt().count("Finanzen/Steuer"), 1)

    def test_verschwundener_ordner_blockiert_auch_hinter_der_hoechstgrenze(self):
        self.bereit("Haus", "Finanzen/Rechnungen")
        self.ordner("Finanzen", "Finanzen/Rechnungen")
        self.einsortieren("Finanzen/Rechnungen")
        del self.s.ordner["Finanzen/Rechnungen"]
        self.s.befehle.clear()
        with mock.patch.object(m, "MAX_VERSCHIEBEN", 2):
            self.einsortieren("Haus", "Haus", "Finanzen/Rechnungen", code=1)
        self.assertEqual((self.moves(), self.angelegt()), ([], []))

    def test_hinter_der_hoechstgrenze_entsteht_noch_kein_ordner(self):
        self.bereit("Haus", "Finanzen/Rechnungen")
        with mock.patch.object(m, "MAX_VERSCHIEBEN", 2):
            self.einsortieren("Haus", "Haus", "Finanzen/Rechnungen")
            self.assertEqual((len(self.moves()), self.angelegt()), (2, ["Haus"]))

    def test_unterordner_verschwindet_waehrend_des_laufs(self):
        self.bereit("Haus", "Finanzen/Rechnungen")
        self.ordner("Finanzen", "Finanzen/Rechnungen")
        # Beim Anlegen von „Haus“ liest der Lauf die Ordnerliste neu. Der Unterordner ist dann schon weg.
        self.s.hook = lambda b, rest, s, name, akt: b == "CREATE" and s.ordner.pop("Finanzen/Rechnungen", None)
        self.assertIn("während des Laufs verschwunden", self.einsortieren("Haus", "Finanzen/Rechnungen", code=1))
        self.assertEqual((self.moves(), self.angelegt()), ([], ["Haus"]))

    def test_benutzter_oberordner_verschwindet_waehrend_des_laufs(self):
        self.bereit("Haus", "Finanzen/Rechnungen", "Finanzen/Steuer")
        self.ordner("Finanzen", "Finanzen/Rechnungen")
        self.einsortieren("Finanzen/Rechnungen")
        self.s.befehle.clear()

        def weg(b, rest, s, name, akt):
            if b == "CREATE":
                for n in ("Finanzen", "Finanzen/Rechnungen"):
                    s.ordner.pop(n, None)
        self.s.hook = weg
        self.assertIn("war schon in Gebrauch", self.einsortieren("Haus", "Finanzen/Steuer", code=1))
        self.assertEqual((self.moves(), self.angelegt()), ([], ["Haus"]))

    def test_nicht_freigegebener_pfad_wird_nicht_angelegt(self):
        self.bereit("Finanzen/Rechnungen")
        for name in ("Finanzen", "Finanzen/Steuer", "Finanzen/Rechnungen/2025", "finanzen/rechnungen"):
            self.assertEqual(self.lauf("themenordner", "--bestaetigen", name), 1, name)
        self.assertEqual(self.angelegt(), [])

    # U3: Trennzeichen
    def test_trennzeichen_kommt_vom_server(self):
        for angabe, zeichen in (('"."', "."), ('"\\\\"', "\\\\")):
            with self.subTest(zeichen):
                self.bereit("Finanzen/Rechnungen", "Haus")
                self.s.trenner = angabe
                self.assertEqual(self.lauf("themenordner", "--bestaetigen", "Finanzen/Rechnungen"), 0, self.aus)
                self.assertEqual(self.angelegt(), ["Finanzen", f"Finanzen{zeichen}Rechnungen"])
                if zeichen == ".":  # Der Testserver liest Backslashs in Ordnernamen nicht zurück.
                    self.einsortieren("Finanzen/Rechnungen", "Haus")
                    self.assertEqual((self.anzahl("Finanzen.Rechnungen"), self.anzahl("Haus")), (1, 1))
                    self.assertEqual(self.kennungen(), {"Finanzen/Rechnungen": 99, "Haus": 99})
                    self.assertEqual(self.lauf("themenordner"), 0)
                    self.assertIn("Trennzeichen laut Server: „.“", self.aus)

    def test_name_mit_trennzeichen_wird_gemeldet(self):
        for name in ("Haus-Garten", "Finanzen/Rechnungen-Alt"):
            with self.subTest(name):
                self.bereit(name)
                self.s.trenner = '"-"'
                self.ordner(name.replace("/", "-"))  # auf diesem Server ein verschachtelter Ordner
                self.assertIn("Trennzeichen des Servers", self.einsortieren(name, code=1))
                self.assertEqual(self.lauf("themenordner", "--bestaetigen", name), 1)
                self.assertEqual((self.moves(), self.angelegt()), ([], []))

    def test_kodierter_schraegstrich_ist_kein_unterordner(self):
        # Der Server zeigt einen Ordner, dessen Name selbst „/“ enthält. Lesbar sieht er aus wie der Pfad.
        for trenner in ('"/"', '"."'):
            with self.subTest(trenner):
                self.bereit("Finanzen/Rechnungen")
                self.s.trenner = trenner
                self.ordner("Finanzen", "Finanzen&AC8-Rechnungen")
                self.assertIn("kein Unterordner", self.einsortieren("Finanzen/Rechnungen", code=1))
                self.assertEqual(self.lauf("themenordner", "--bestaetigen", "Finanzen/Rechnungen"), 1)
                self.assertEqual((self.moves(), self.angelegt()), ([], []))
                self.assertEqual(self.anzahl("Finanzen&AC8-Rechnungen"), 0)

    def test_kodierung_auf_der_leitung_ist_kein_trennzeichen(self):
        # Prüfbericht Runde 12: „ö“ und „&“ stehen auf der Leitung als „&APY-“ und „&-“. Der Name enthält kein „-“.
        self.bereit("Persönliches", "Konto & Co", "Haus/Persönliches")
        self.s.trenner = '"-"'
        self.ordner("Pers&APY-nliches", "Konto &- Co", "Haus")
        self.assertEqual(self.lauf("themenordner", "--bestaetigen", "Haus/Persönliches"), 0, self.aus)
        self.assertEqual(self.angelegt(), ["Haus-Pers&APY-nliches"])
        self.einsortieren("Persönliches", "Konto & Co", "Haus/Persönliches")
        self.assertEqual([self.anzahl(n) for n in ("Pers&APY-nliches", "Konto &- Co", "Haus-Pers&APY-nliches", "Haus")],
                         [1, 1, 1, 0])

    def test_fehlerhaft_kodierter_name_ist_nie_ziel(self):
        # Prüfbericht Runde 12: Lesbar heißt der Ordner wie das Ziel, auf der Leitung ist er ein anderer.
        for name, roh in (("Haus", "Haus&!!!!-"), ("Haus/Garten", "Haus/Garten&!!!!-"), ("Haus/Garten", "Haus&!!!!-/Garten"),
                          ("Persönliches", "Pers&APZ-nliches")):
            with self.subTest(roh):
                self.bereit(name)
                self.ordner(roh)
                self.assertIn("fehlerhaft kodiert", self.einsortieren(name, code=1))
                self.assertEqual((self.moves(), self.angelegt()), ([], []))
        self.bereit("Ä & Ö")  # Mehrere Zeichen in einem Abschnitt sind unüblich, aber eindeutig.
        self.ordner("&AMQAIAAmACAA1g-")
        self.einsortieren("Ä & Ö")
        self.assertEqual(self.anzahl("&AMQAIAAmACAA1g-"), 1)

    def test_server_ohne_oder_mit_mehreren_trennzeichen(self):
        self.bereit("Haus", "Finanzen/Rechnungen")
        self.s.trenner = "NIL"
        self.assertIn("kennt keine Unterordner", self.einsortieren("Finanzen/Rechnungen", code=1))
        self.s.trenner = '"/"'
        self.s.ordner["Junk"]["trenner"] = '"."'
        self.assertIn("mehrere Trennzeichen", self.ausfuehren(1))
        self.assertEqual((self.moves(), self.angelegt()), ([], []))
        self.s.ordner["Junk"]["trenner"] = "NIL"  # INBOX oder Junk ohne Hierarchie stört nicht
        self.assertEqual(self.lauf("themenordner", "--bestaetigen", "Finanzen/Rechnungen"), 0, self.aus)
        self.ausfuehren()

    def test_einfache_ordner_brauchen_kein_trennzeichen(self):
        for angabe in ("NIL", '""', '"ab"'):
            with self.subTest(angabe):
                self.bereit("Haus")
                self.s.trenner = angabe
                self.einsortieren("Haus")
                self.assertEqual(self.anzahl("Haus"), 1)

    # U4: Kennung je vollständigem Pfad
    def test_ersetzter_unterordner_stoppt_vor_jeder_bewegung(self):
        self.bereit("Finanzen/Belege", "Reisen/Belege")
        self.ordner("Finanzen", "Reisen", "Finanzen/Belege", "Reisen/Belege")
        self.einsortieren("Finanzen/Belege", "Reisen/Belege")
        self.s.ordner["Reisen/Belege"]["val"] = 77
        aus = self.einsortieren("Finanzen/Belege", "Reisen/Belege", code=1)
        self.assertIn("„Reisen/Belege“ wurde ersetzt", aus)
        self.assertEqual(len(self.moves()), 2)
        self.assertEqual(self.lauf("themenordner"), 0)
        self.assertIn("Finanzen/Belege: in Ordnung", self.aus)
        self.assertIn("Reisen/Belege: ERSETZT", self.aus)
        self.assertEqual(self.lauf("themenordner", "--bestaetigen", "Reisen/Belege"), 0)
        self.assertEqual(self.kennungen(), {"Finanzen/Belege": 7, "Reisen/Belege": 77})
        self.ausfuehren()
        self.assertEqual((self.anzahl("Finanzen/Belege"), self.anzahl("Reisen/Belege")), (2, 2))

    def test_verschwundener_unterordner(self):
        self.bereit("Finanzen/Belege")
        self.ordner("Finanzen", "Finanzen/Belege")
        self.einsortieren("Finanzen/Belege")
        self.s.ordner["Geld"], self.s.ordner["Geld/Belege"] = (self.s.ordner.pop("Finanzen"),
                                                               self.s.ordner.pop("Finanzen/Belege"))
        self.assertIn("war schon in Gebrauch", self.einsortieren("Finanzen/Belege", code=1))
        self.assertEqual(self.lauf("themenordner"), 0)
        self.assertIn("Finanzen/Belege: FEHLT, war schon in Gebrauch", self.aus)
        self.assertEqual((len(self.moves()), self.angelegt()), (1, []))
        self.assertEqual(self.lauf("themenordner", "--bestaetigen", "Finanzen/Belege"), 0, self.aus)
        self.ausfuehren()
        self.assertEqual((self.anzahl("Finanzen/Belege"), self.anzahl("Geld/Belege")), (1, 1))

    # U5: Schutzregeln
    def test_einstellung_prueft_pfade(self):
        self.start()
        for liste in (["/Haus"], ["Haus/"], ["Haus//Garten"], ["Haus/ Garten"], ["Haus /Garten"], ["Haus/../Garten"],
                      ["INBOX/Haus"], ["Junk/Haus"], ["Archive/2025"], ["Papierkorb/Alt"], ["Gefiltert/Haus"],
                      ["gefiltert/Haus"], ["Zugangsdaten"], ["Zugangsdaten/Bank"], ["Haus/zugangsdaten"],
                      ["Haus/ZUGANGSDATEN/Alt"], ["Haus/Garten", "Haus/garten"], ["Haus/Garten", "haus/Keller"],
                      ["haus", "Haus/Garten"], ["Haus/" + "x" * 65], ["/".join("abcdefghi")], ["Haus\\Garten"]):
            (self.z / "a.json").write_text(json.dumps({"themenordner": liste}), encoding="utf-8")
            self.assertEqual(self.lauf("einrichten", "--speichern", self.z / "a.json"), 1, liste)
            self.assertFalse((self.z / "einstellungen.json").exists())
            m.THEMENORDNER = ()
        gut = ["Haus", "Haus/Garten", "Haus/Archiv", "/".join("abcdefgh"), "Konto & Sicherheit/Persönliches"]
        (self.z / "a.json").write_text(json.dumps({"themenordner": gut}), encoding="utf-8")
        self.assertEqual(self.lauf("einrichten", "--speichern", self.z / "a.json"), 0, self.aus)
        self.assertEqual(json.loads((self.z / "einstellungen.json").read_text(encoding="utf-8"))["themenordner"], gut)

    def test_entscheiden_und_vormerken_nur_exakte_pfade(self):
        self.bereit("Finanzen/Rechnungen")
        e, = self.lege()
        for name in ("Finanzen", "Rechnungen", "finanzen/Rechnungen", "Finanzen/Rechnungen/2025", "Finanzen.Rechnungen",
                     "Finanzen/Rechnungen/", "Zugangsdaten"):
            self.assertEqual(self.ziel((e, name)), 1, name)
        self.assertEqual(self.ziel((e,)), 0)
        self.assertEqual(self.vormerken((e["instanz_id"], "Finanzen")), 1)
        self.assertEqual(self.vormerken((e["instanz_id"], "Finanzen/Rechnungen")), 0, self.aus)
        self.assertEqual(self.verlauf(e)["zielordner"], "Finanzen/Rechnungen")

    def test_systemordner_und_behaelter_im_pfad(self):
        for attr in ("\\Junk", "\\Trash", "\\Archive"):
            with self.subTest(attr):
                self.bereit("Alt/Haus")
                if attr == "\\Junk":
                    del self.s.ordner["Junk"]
                self.ordner("Alt", attrs=(attr,))
                self.ordner("Alt/Haus")
                self.assertIn("unter dem Systemordner", self.einsortieren("Alt/Haus", code=1))
                self.assertEqual(self.moves(), [])
        self.bereit("Alt/Haus")
        self.ordner("Alt", attrs=("\\Noselect",))   # Ein reiner Behälter ist als Oberordner in Ordnung,
        self.ordner("Alt/Haus")
        self.einsortieren("Alt/Haus")
        self.assertEqual(self.anzahl("Alt/Haus"), 1)
        self.s.ordner["Alt/Haus"]["attrs"] = ["\\Noselect"]  # als Ziel nicht.
        self.assertIn("keine Mails aufnehmen", self.einsortieren("Alt/Haus", code=1))

    def test_oberordner_ohne_unterordner(self):
        self.bereit("Finanzen/Rechnungen")
        self.ordner("Finanzen", attrs=("\\Noinferiors",))
        self.assertEqual(self.lauf("themenordner", "--bestaetigen", "Finanzen/Rechnungen"), 1)
        self.assertIn("erlaubt keine Unterordner", self.aus)
        self.assertEqual(self.angelegt(), [])

    def test_oberordner_in_anderer_schreibweise(self):
        self.bereit("Finanzen/Rechnungen")
        self.ordner("finanzen")
        self.assertEqual(self.lauf("themenordner", "--bestaetigen", "Finanzen/Rechnungen"), 1)
        self.assertIn("uneindeutige Schreibweise", self.aus)
        self.assertEqual(self.angelegt(), [])

    def test_unterordner_ist_nie_quelle(self):
        self.bereit("Finanzen/Rechnungen", "Finanzen/Steuer")
        self.ordner("Finanzen", "Finanzen/Rechnungen", "Finanzen/Steuer")
        roh = mail("Amt <post@amt.test>", "Vorgang")
        uid = self.s.neu("Finanzen/Rechnungen", roh)
        e, = self.lege()
        self.ziel((e,))
        v = self.verlauf()
        h = m.sha(roh)
        iid = m.instanz_id("Finanzen/Rechnungen", 7, uid, h)
        v[iid] = {**v[e["instanz_id"]], "sha256": h, "ordner": "Finanzen/Rechnungen", "uidvalidity": 7, "uid": uid,
                  "zielordner": "Finanzen/Steuer", "sortierung": "offen"}
        m.schreibe(self.z / "Verlauf.json", v)
        self.assertIn("aufgehoben", self.ausfuehren())
        self.assertNotIn("sortierung", self.verlauf()[iid])
        self.assertEqual(self.anzahl("Finanzen/Rechnungen"), 1)
        self.assertEqual(self.lauf("zurueckholen", "--ordner", "Finanzen/Rechnungen", "--uid", uid), 1)
        self.assertEqual((self.moves(), self.anzahl("Finanzen/Rechnungen")), ([], 1))

    def test_gemeinsame_grenze_gilt_auch_fuer_pfade(self):
        self.bereit("Haus", "Finanzen/Rechnungen")
        self.ordner("Finanzen", "Finanzen/Rechnungen")
        self.ziel(*zip(self.lege(22), ["Finanzen/Rechnungen", "Haus"] * 11))
        self.ausfuehren()
        self.assertEqual(len(self.moves()), 20)
        self.assertIn("Höchstgrenze", self.ausfuehren())
        self.assertEqual(len(self.moves()), 20)

    # U6: Übersicht
    def test_uebersicht_kennzeichnet_vorhandene_und_fehlende_pfade(self):
        self.bereit("Haus", "Finanzen/Rechnungen", "Finanzen/Steuer", "Reisen/2025/Tickets")
        self.ordner("Finanzen", "Finanzen/Rechnungen")
        self.s.befehle.clear()
        self.assertEqual(self.lauf("themenordner"), 0, self.aus)
        for zeile in ("Trennzeichen laut Server: „/“", "  Haus: fehlt, wird bei Bedarf angelegt\n",
                      "  Finanzen/Rechnungen: vorhanden, noch nicht benutzt\n",
                      "  Finanzen/Steuer: fehlt, wird bei Bedarf angelegt\n",
                      "  Reisen/2025/Tickets: fehlt, wird bei Bedarf angelegt "
                      "(samt „Reisen“, „Reisen/2025“)\n"):
            self.assertIn(zeile, self.aus)
        self.assertEqual((self.moves(), self.angelegt()), ([], []))

    def test_uebersicht_zeigt_auch_neben_nicht_nutzbaren_pfaden(self):
        self.bereit("Alt/Haus", "Finanzen/Rechnungen")
        self.ordner("Alt", attrs=("\\Archive",))
        self.ordner("Finanzen", "Finanzen/Rechnungen")
        self.assertEqual(self.lauf("themenordner"), 1)
        self.assertIn("Alt/Haus: NICHT NUTZBAR", self.aus)
        self.assertIn("Finanzen/Rechnungen: vorhanden", self.aus)

    # Mehr Zeichen in Namen
    def test_zusaetzliche_zeichen_vom_anlegen_bis_zum_einsortieren(self):
        for x in "?!()[],+'&-_":
            with self.subTest(x):
                namen = [f"{x}A", f"A{x}B", f"A{x}", f"Haus/{x}A", f"Haus/A {x}B", f"Haus {x}/A{x}"]
                self.bereit(*namen)
                self.einsortieren(*namen)
                self.assertEqual([self.anzahl(m.utf7_schreiben(n).decode()) for n in namen], [1] * 6)
                self.assertEqual(self.lauf("themenordner"), 0, self.aus)
                self.assertEqual(self.aus.count(": in Ordnung"), 6, self.aus)
        namen = ["A.B", "A.", "Haus/A.B", "Wer? (alt) [2025], Co. + 'X'!"]
        self.bereit(*namen)
        self.einsortieren(*namen)
        self.assertEqual([self.anzahl(n) for n in namen], [1] * 4)

    def test_weiter_gesperrte_zeichen(self):
        self.start()
        for x in ('"', "\\", "*", "%", "<", ">", "|", ":", ";", "#", "{", "}", "~", "`", "$", "é", "\t", "\n", "\x00", "\x7f",
                  "\u200b", "\u202e", "\u00a0", "\uff1f", "\u2215"):
            for name in (f"A{x}B", f"Haus/A{x}"):
                with self.subTest(name), self.assertRaises(m.Stopp):
                    m.themennamen_pruefen([name])
        for name in (".A", ".", "..", " A", "A ", "Haus/.A", "Haus/..", "Haus/A ", "", "(" * 65):
            with self.subTest(name), self.assertRaises(m.Stopp):
                m.themennamen_pruefen([name])

    def test_punkt_im_namen_bei_trennzeichen_punkt(self):
        self.bereit("Haus", "Firma Co.")
        self.s.trenner = '"."'
        self.assertIn("Trennzeichen des Servers", self.einsortieren("Haus", "Firma Co.", code=1))
        self.assertEqual((self.moves(), self.angelegt()), ([], []))

    # Liste erweitern
    def erweitern(self, *themen, darf="ja", **mehr):
        self.start()
        self.datei = {"name": "Alex", "themenordner": list(themen), "immer_behalten": ["meine-bank"], "unbekannt": [1], **mehr}
        if darf is not None:
            self.datei["themenordner_erweitern"] = darf
        m.schreibe(self.z / "einstellungen.json", self.datei)

    def gespeichert(self):
        return json.loads((self.z / "einstellungen.json").read_text(encoding="utf-8"))

    def test_aufnehmen_ergaenzt_genau_einen_eintrag(self):
        self.erweitern("Haus")
        for neu in ("Reisen", "Finanzen/Rechnungen (privat)", unicodedata.normalize("NFD", "Persönliches")):
            self.assertEqual(self.lauf("themenordner", "--aufnehmen", neu), 0, self.aus)
        self.assertEqual(self.gespeichert(), {**self.datei, "themenordner": ["Haus", "Reisen", "Finanzen/Rechnungen (privat)",
                                                                              "Persönliches"]})
        self.assertEqual(self.s.befehle, [])
        self.einsortieren("Finanzen/Rechnungen (privat)")
        self.assertEqual(self.anzahl("Finanzen/Rechnungen (privat)"), 1)

    def test_aufnehmen_ohne_liste(self):
        self.erweitern()
        del self.datei["themenordner"]
        m.schreibe(self.z / "einstellungen.json", self.datei)
        self.assertEqual(self.lauf("themenordner", "--aufnehmen", "Haus"), 0, self.aus)
        self.assertEqual(self.gespeichert()["themenordner"], ["Haus"])

    def test_aufnehmen_meldet_vorhandene(self):
        self.erweitern("Haus", "Persönliches")
        vorher = (self.z / "einstellungen.json").read_bytes()
        for name, alt in (("Haus", "Haus"), ("haus", "Haus"), (unicodedata.normalize("NFD", "persönliches"), "Persönliches")):
            self.assertEqual(self.lauf("themenordner", "--aufnehmen", name), 0)
            self.assertIn(f"„{alt}“ steht schon in themenordner", self.aus)
        self.assertEqual((self.z / "einstellungen.json").read_bytes(), vorher)

    def test_aufnehmen_nur_mit_erlaubnis(self):
        for darf in (None, "nein"):
            self.erweitern("Haus", darf=darf)
            self.assertEqual(self.lauf("themenordner", "--aufnehmen", "Reisen"), 1)
            self.assertIn("nicht erlaubt", self.aus)
            self.assertEqual(self.gespeichert(), self.datei)
        self.erweitern("Haus", darf=True)  # nur „ja“ zählt
        self.assertEqual(self.lauf("themenordner", "--aufnehmen", "Reisen"), 1)
        self.start()  # ohne Einstellungen
        self.assertEqual(self.lauf("themenordner", "--aufnehmen", "Reisen"), 1)
        self.assertFalse((self.z / "einstellungen.json").exists())

    def test_aufnehmen_lehnt_gesperrte_namen_und_volle_liste_ab(self):
        self.erweitern("Haus/Garten", zielordner="Gefiltert")
        for name in ("Zugangsdaten", "Haus/zugangsdaten", "INBOX", "Archive/2025", "Gefiltert", "Gefiltert/Haus", "haus/Keller",
                     "A*B", "", "Haus//Keller", "/".join("abcdefghi")):
            self.assertEqual(self.lauf("themenordner", "--aufnehmen", name), 1, name)
            self.assertEqual(self.gespeichert(), self.datei, name)
        self.erweitern(*(f"Ordner {i}" for i in range(m.MAX_THEMEN - 1)))
        self.assertEqual(self.lauf("themenordner", "--aufnehmen", "Letzter"), 0, self.aus)
        self.assertEqual(self.lauf("themenordner", "--aufnehmen", "Zu viel"), 1)
        self.assertIn("schon 50 Ordner", self.aus)
        self.assertEqual(self.lauf("themenordner", "--aufnehmen", "ordner 0"), 0)
        self.assertEqual(len(self.gespeichert()["themenordner"]), m.MAX_THEMEN)

    def test_aufnehmen_bei_voller_platte_laesst_die_liste_stehen(self):
        self.erweitern("Haus")
        with mock.patch.object(m, "schreibe", side_effect=OSError(errno.ENOSPC, "voll")):
            self.assertEqual(self.lauf("themenordner", "--aufnehmen", "Reisen"), 1)
        self.assertEqual(self.gespeichert(), self.datei)

    def test_einrichten_kennt_die_erlaubnis_und_nennt_entfallene(self):
        self.erweitern("Haus", "Reisen", darf=None)
        self.assertEqual(self.lauf("einrichten", "--fragen"), 0)
        frage, = [f for f in json.loads(self.aus)["fragen"] if f["schluessel"] == "themenordner_erweitern"]
        self.assertEqual((frage["aktuell"], frage["standard"], frage["optionen"]), ("nein", "nein", ["nein", "ja"]))
        for antwort, code in (({"themenordner_erweitern": True}, 1), ({"themenordner_erweitern": "vielleicht"}, 1),
                              ({"themenordner_erweitern": "ja"}, 0)):
            (self.z / "a.json").write_text(json.dumps(antwort), encoding="utf-8")
            self.assertEqual(self.lauf("einrichten", "--speichern", self.z / "a.json"), code, antwort)
        self.assertNotIn("Nicht mehr in themenordner", self.aus)
        self.assertEqual(self.gespeichert(), {**self.datei, "themenordner_erweitern": "ja"})
        (self.z / "a.json").write_text(json.dumps({"themenordner": ["Haus"]}), encoding="utf-8")
        self.assertEqual(self.lauf("einrichten", "--speichern", self.z / "a.json"), 0)
        self.assertIn("Nicht mehr in themenordner: „Reisen“.", self.aus)

    # U7: Abbruch
    def test_abbruch_und_volle_platte_an_jeder_stelle(self):
        """Verbindung reißt vor jedem einzelnen Befehl, jedes Speichern scheitert einmal. Danach stimmt immer alles."""
        for art in ("verbindung", "platte"):
            n = 0
            while True:
                n += 1
                self.bereit("Haus", "Finanzen/Rechnungen")
                self.ziel(*zip(self.lege(3), ("Finanzen/Rechnungen", "Haus", "Finanzen/Rechnungen")))
                zaehler, getroffen = [0], []

                def stoere(fehler):
                    zaehler[0] += 1
                    if zaehler[0] == n:
                        getroffen.append(n)
                        raise fehler

                schreibe = m.schreibe
                if art == "verbindung":
                    self.s.hook = lambda *a: stoere(ConnectionResetError("Probe"))
                    self.lauf("sortieren", "--ausfuehren")
                    self.s.hook = None
                else:
                    with mock.patch.object(m, "schreibe", lambda *a: (stoere(OSError(errno.ENOSPC, "voll")), schreibe(*a))):
                        self.lauf("sortieren", "--ausfuehren")
                if not getroffen:
                    break
                with self.subTest(art=art, stelle=n):
                    self.assertEqual(self.lauf("klaeren"), 0, self.aus)
                    for _ in range(4):
                        self.lauf("sortieren", "--ausfuehren")
                    self.assertEqual([self.anzahl(x) for x in ("INBOX", "Finanzen", "Finanzen/Rechnungen", "Haus")],
                                     [0, 0, 2, 1], self.aus)
                    self.assertEqual(self.lauf("update-bereit"), 0, self.aus)
            self.assertGreater(n, 10)

    def test_abbruch_nach_move_in_unterordner(self):
        for befehl in (("sortieren", "--ausfuehren"), ("klaeren",)):
            with self.subTest(befehl[0]):
                self.bereit("Finanzen/Rechnungen")
                self.s.trenner = '"."'
                self.ordner("Finanzen", "Finanzen.Rechnungen")
                (self.z / "Verlauf.json").unlink(missing_ok=True)
                (self.z / "ThemenKennungen.json").unlink(missing_ok=True)
                self.s.abbruch_bei = "move_nach"
                self.einsortieren("Finanzen/Rechnungen", code=1)
                self.assertEqual(self.lauf(*befehl), 0, self.aus)
                v, = self.verlauf().values()
                self.assertEqual((v["status"], v["ziel_ordner"], v["ziel_uidvalidity"]),
                                 ("einsortiert", "Finanzen/Rechnungen", 7))
                self.assertEqual(len(self.moves()), 1)


class TestUebergabe(MailTestBasis):
    """Ein anderer Assistent übernimmt zustand/ ohne zugang.json, das Passwort kommt aus der Variable."""
    setUp, stelle_ein, lege, ziel = (TestThemenordner.setUp, TestThemenordner.stelle_ein, TestThemenordner.lege,
                                     TestThemenordner.ziel)
    moves = TestThemenordner.moves

    def bisheriger(self):
        self.start(move_capability=False)
        self.s.ordner["Gefiltert"] = {"val": 99, "next": 30, "modseq": 1, "attrs": [], "mails": {}}
        m.schreibe(self.z / "einstellungen.json", {"konto": "name@example.invalid", "themenordner": ["Haus", "Reisen/2026"]})
        self.assertEqual(self.lauf("move-test", "--ausfuehren"), 0, self.aus)
        a = self.lege(4)
        self.assertEqual(self.ziel((a[0], "Haus"), (a[1],)), 0, self.aus)
        self.assertEqual(self.lauf("sortieren", "--ausfuehren"), 0, self.aus)
        self.assertEqual(self.ziel((a[2], "Reisen/2026")), 0, self.aus)
        m.schreibe(self.z / "zugang.json", {"nur": "Attrappe"})
        return a

    def uebernehmen(self, datei=0o600):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        neu = Path(t.name) / "zustand"
        shutil.copytree(self.z, neu, ignore=shutil.ignore_patterns("zugang.json", "*.sperre"))
        for p in neu.iterdir():
            p.chmod(datei)
        self.z = neu
        self.s.befehle.clear()

    def test_macht_an_derselben_stelle_weiter(self):
        a = self.bisheriger()
        self.assertEqual(self.lauf("update-bereit"), 0)
        self.uebernehmen()
        for befehl in ("update-bereit", "klaeren", "verbindung", "themenordner", "pruefen"):
            self.assertEqual(self.lauf(befehl), 0, self.aus)
        self.assertEqual([e["instanz_id"] for e in self.liste()], [a[3]["instanz_id"]])
        self.assertFalse(any(b.startswith(("APPEND", "CREATE", "UID MOVE")) for b in self.s.befehle))
        self.assertEqual(self.lauf("sortieren", "--ausfuehren"), 0, self.aus)
        self.assertEqual((len(self.s.ordner["Reisen/2026"]["mails"]), len(self.moves())), (1, 1))
        self.assertEqual(self.lauf("move-test", "--ausfuehren"), 0)
        self.assertIn("bereits bestätigt", self.aus)
        self.assertFalse((self.z / "zugang.json").exists())

    def test_abgebrochene_bewegung_schliesst_der_neue_ab(self):
        self.bisheriger()
        self.s.abbruch_bei = "move_nach"
        self.lauf("sortieren", "--ausfuehren")
        self.assertEqual(self.lauf("update-bereit"), 1)
        self.uebernehmen()
        self.assertEqual(self.lauf("klaeren"), 0, self.aus)
        self.assertEqual(self.lauf("update-bereit"), 0, self.aus)
        self.assertEqual((len(self.s.ordner["Reisen/2026"]["mails"]), self.moves()), (1, []))

    def test_offene_dateirechte_und_anderes_konto_sperren(self):
        self.bisheriger()
        alt = self.z
        self.uebernehmen(datei=0o644)
        self.assertEqual(self.lauf("sortieren", "--ausfuehren"), 1)
        self.z = alt
        self.uebernehmen()
        with mock.patch.dict(os.environ, ICLOUD_KONTO="alias@example.invalid"):
            self.assertEqual(self.lauf("verbindung"), 1)
            self.lauf("sortieren", "--ausfuehren")
        self.assertEqual(self.moves(), [])

    def test_ohne_arbeitsstand_kein_zweiter_move_test(self):
        self.bisheriger()
        for p in self.z.iterdir():
            if p.name != "einstellungen.json":
                p.unlink()
        self.assertEqual(self.lauf("move-test", "--ausfuehren"), 1)
        self.assertIn("Keine zweite Testmail", self.aus)


class TestZielordnerFrei(MailTestBasis):
    """Der Ordner für Aussortiertes ist frei wählbar, auch wenn der bisherige samt Testmail verschwunden ist."""
    setUp, lege, ziel, moves = (TestThemenordner.setUp, TestThemenordner.lege, TestThemenordner.ziel,
                                TestThemenordner.moves)
    NEU = "Zu prüfen (Löschen?)"
    ROH = "Zu pr&APw-fen (L&APY-schen?)"

    def lauf(self, *args):
        """Wie im Betrieb: Jeder Aufruf beginnt mit den Vorgaben und liest die Einstellungen neu."""
        m.ZIEL, m.TESTORDNER, m.FRUEHERE_ZIEL, m.THEMENORDNER = m.ZIEL_STANDARD, None, (), ()
        return super().lauf(*args)

    def bereit(self, **einstellungen):
        self.start(move_capability=False)
        self.box("Gefiltert", 99)
        m.schreibe(self.z / "einstellungen.json", {"konto": "name@example.invalid", "themenordner": ["Haus"],
                                                    **einstellungen})
        self.assertEqual(self.lauf("move-test", "--ausfuehren"), 0, self.aus)
        self.assertEqual(self.lauf("zielordner"), 0, self.aus)
        self.s.befehle.clear()

    def box(self, name, val, mails=None):
        self.s.ordner[name] = {"val": val, "next": 90, "modseq": 1, "attrs": [], "mails": mails or {}}

    def umbenannt(self, val=99, roh=None):
        """Ordner umbenannt (gleiche Kennung) oder gelöscht und Mails in einen neuen gelegt (andere Kennung und UIDs)."""
        mails = self.s.ordner.pop("Gefiltert")["mails"]
        self.box(roh or self.ROH, val, mails if val == 99 else {50 + i: x for i, x in enumerate(mails.values())})

    def setze(self, code=0, **werte):
        d = self.z.parent / "antwort.json"
        d.write_text(json.dumps(werte), encoding="utf-8")
        self.assertEqual(self.lauf("einrichten", "--speichern", d), code, self.aus)

    def werbung(self):
        n = self.lege(1)[0]
        self.assertEqual(self.entscheide((n, "aussortieren", "werbung")), 0, self.aus)

    def entscheide(self, *was):
        d = self.z.parent / "e.json"
        d.write_text(json.dumps([{"instanz_id": n["instanz_id"], "sha256": n["sha256"], "entscheidung": e, "art": a,
                                  "grund": "Test"} for n, e, a in was]), encoding="utf-8")
        return self.lauf("entscheiden", "--datei", d)

    def aendernd(self):
        return [b for b in self.s.befehle if b.startswith(("APPEND", "CREATE", "UID MOVE", "UID STORE", "RENAME"))]

    def test_gefiltert_bleibt_standard(self):
        self.assertEqual(m.ZIEL_STANDARD, "Gefiltert")
        self.bereit()
        self.werbung()
        self.assertEqual(self.lauf("verschieben", "--ausfuehren"), 0, self.aus)
        self.assertEqual(len(self.s.ordner["Gefiltert"]["mails"]), 2)

    def test_namen(self):
        for n in ("Gefiltert", self.NEU, "Weg?!", "[Alt] A, B + C", "Oma's Ablage", "A.B", "Kunst & Krempel",
                  unicodedata.normalize("NFD", self.NEU)):
            self.assertEqual(m.zielname_pruefen(n), unicodedata.normalize("NFC", n))
        for n in ("", " A", "A ", ".A", "A/B", "A*", "A%", 'A"B', "A\\B", "A\nB", "INBOX", "junk", "x" * 65, "A:B", 5):
            with self.assertRaises(m.Stopp, msg=repr(n)):
                m.zielname_pruefen(n)

    def test_umbenannt_oder_ersetzt_testmail_gilt_im_neuen_ordner(self):
        for val in (99, 777):
            with self.subTest(val=val):
                self.setUp()
                self.bereit()
                self.umbenannt(val)
                self.assertEqual(self.lauf("verbindung"), 1)
                self.assertIn(self.NEU + ": 1", self.aus)
                self.assertIn("mit der Testmail fehlt", self.aus)
                self.setze(zielordner=self.NEU)
                self.s.befehle.clear()
                self.assertEqual(self.lauf("zielordner", "--umziehen"), 0, self.aus)
                self.assertIn("wiedergefunden", self.aus)
                self.assertEqual(self.aendernd(), [])
                self.assertNotIn("testordner", m.lade(self.z / "einstellungen.json", {}))
                self.assertEqual(self.lauf("verbindung"), 0, self.aus)
                self.assertEqual(self.lauf("update-bereit"), 0, self.aus)
                self.werbung()
                self.assertEqual(self.lauf("verschieben", "--ausfuehren"), 0, self.aus)
                self.assertEqual(len(self.s.ordner[self.ROH]["mails"]), 2)
                self.assertNotIn("Gefiltert", self.s.ordner)

    def test_gleicher_name_neue_kennung(self):
        self.bereit()
        self.umbenannt(777, "Gefiltert")
        self.werbung()
        self.assertEqual(self.lauf("verschieben", "--ausfuehren"), 1)
        self.assertEqual(self.lauf("zielordner", "--umziehen"), 1)
        self.assertIn("Offene Vormerkungen", self.aus)
        n = m.lade(self.z / "Verlauf.json", {})
        for v in n.values():
            v["status"] = "bleibt" if v.get("status") == "offen" else v.get("status")
        m.schreibe(self.z / "Verlauf.json", n)
        self.assertEqual(self.lauf("zielordner", "--umziehen"), 0, self.aus)
        self.assertEqual(self.lauf("verbindung"), 0, self.aus)
        self.assertEqual(self.moves(), [])

    def test_testmail_woanders_mehrfach_oder_geloescht_markiert(self):
        self.bereit()
        self.umbenannt()
        self.setze(zielordner="Weg")
        self.box("Weg", 5)
        vorher = (self.z / "MoveNachweis.json").read_bytes()

        def stopp(text):
            self.s.befehle.clear()
            self.assertEqual(self.lauf("zielordner", "--umziehen"), 1)
            self.assertIn(text, self.aus)
            self.assertEqual(self.aendernd(), [])
            self.assertEqual((self.z / "MoveNachweis.json").read_bytes(), vorher)
        stopp(f"liegt jetzt in „{self.NEU}“")
        testmail = next(iter(self.s.ordner[self.ROH]["mails"].values()))
        self.s.ordner["Weg"]["mails"][3] = copy.deepcopy(testmail)
        stopp("mehrfach")
        self.s.ordner[self.ROH]["mails"].clear()
        self.assertEqual(self.lauf("zielordner", "--umziehen"), 0, self.aus)
        self.assertEqual(self.lauf("verbindung"), 0, self.aus)

    def test_abbruch_beim_wiederfinden_ist_wiederholbar(self):
        for val, name in ((99, None), (777, None), (777, "Gefiltert")):
            for stelle in range(1, 4):
                with self.subTest(val=val, name=name, stelle=stelle):
                    self.setUp()
                    self.bereit()
                    self.umbenannt(val, name)
                    if name is None:
                        self.setze(zielordner=self.NEU)
                    echt, zahl = m.schreibe, []

                    def voll(p, d):
                        zahl.append(p)
                        if len(zahl) == stelle:
                            raise OSError(errno.ENOSPC, "voll")
                        echt(p, d)
                    with mock.patch.object(m, "schreibe", voll):
                        self.lauf("zielordner", "--umziehen")
                    self.s.befehle.clear()
                    self.assertEqual(self.lauf("zielordner", "--umziehen"), 0, self.aus)
                    self.assertEqual(self.aendernd(), [])
                    self.assertEqual(self.lauf("verbindung"), 0, self.aus)

    def test_testmail_weg_neuer_test_nur_mit_ersetzen(self):
        self.bereit()
        self.assertEqual(self.lauf("move-test", "--ersetzen", "--ausfuehren"), 1)
        self.assertIn("Kein neuer Test", self.aus)
        self.umbenannt()
        self.setze(zielordner=self.NEU)
        self.s.befehle.clear()
        self.assertEqual(self.lauf("move-test", "--ersetzen", "--ausfuehren"), 1)
        self.assertIn("Keine zweite Testmail", self.aus)
        self.s.ordner[self.ROH]["mails"].clear()
        self.assertEqual(self.lauf("zielordner", "--umziehen"), 1)
        self.assertIn("move-test --ersetzen", self.aus)
        self.assertEqual(self.lauf("move-test", "--ausfuehren"), 1)
        self.assertEqual(self.lauf("move-test", "--ersetzen"), 0)
        self.assertIn("Vorschau", self.aus)
        self.assertEqual(self.lauf("move-test", "--ersetzen", "--fortsetzen"), 1)
        self.assertEqual(self.aendernd(), [])
        self.assertEqual(self.lauf("move-test", "--ersetzen", "--ausfuehren"), 0, self.aus)
        self.assertTrue((self.z / "MoveNachweis.alt.json").exists())
        self.assertNotIn("testordner", m.lade(self.z / "einstellungen.json", {}))
        self.assertEqual(self.lauf("verbindung"), 0, self.aus)
        self.werbung()
        self.assertEqual(self.lauf("verschieben", "--ausfuehren"), 0, self.aus)
        self.assertEqual(len(self.s.ordner[self.ROH]["mails"]), 2)

    def test_ersetzen_nach_abbruch_vor_der_testmail_wiederholbar(self):
        for stelle in (1, 2, 3):
            with self.subTest(stelle=stelle):
                self.setUp()
                self.bereit()
                self.umbenannt()
                self.setze(zielordner=self.NEU)
                self.s.ordner[self.ROH]["mails"].clear()
                echt, zahl = m.schreibe, []

                def voll(p, d):
                    zahl.append(p)
                    if len(zahl) == stelle:
                        raise OSError(errno.ENOSPC, "voll")
                    echt(p, d)
                with mock.patch.object(m, "schreibe", voll):
                    self.lauf("move-test", "--ersetzen", "--ausfuehren")
                self.assertFalse(any(b.startswith("APPEND") for b in self.s.befehle))
                self.assertEqual(self.lauf("move-test", "--ersetzen", "--ausfuehren"), 0, self.aus)
                self.assertEqual(self.lauf("verbindung"), 0, self.aus)

    def test_zerlegter_umlaut_auf_dem_server(self):
        self.bereit()
        roh = m.utf7_schreiben(unicodedata.normalize("NFD", self.NEU)).decode()
        self.umbenannt(roh=roh)
        self.setze(zielordner=self.NEU)
        self.assertEqual(self.lauf("zielordner", "--anlegen", "--umziehen"), 0, self.aus)
        self.werbung()
        self.assertEqual(self.lauf("verschieben", "--ausfuehren"), 0, self.aus)
        self.assertEqual(len(self.s.ordner[roh]["mails"]), 2)
        self.assertFalse(any(b.startswith("CREATE") for b in self.s.befehle))
        self.box(self.ROH, 5)
        self.assertEqual(self.lauf("zielordner"), 1)
        self.assertIn("uneindeutige Schreibweise", self.aus)

    def test_offene_vormerkung_erst_aufheben_dann_wechseln(self):
        self.bereit()
        n = self.lege(1)[0]
        self.assertEqual(self.entscheide((n, "aussortieren", "werbung")), 0, self.aus)
        self.umbenannt(777)
        self.setze(code=1, zielordner=self.NEU)
        self.assertIn("Offene Vormerkungen", self.aus)

        def korrigiere(wie, art):
            self.assertEqual(self.lauf("korrigieren", "--ordner", "INBOX", "--uid", n["uid"], "--entscheidung", wie,
                                       "--art", art, "--grund", "Test", "--sha256", n["sha256"]), 0, self.aus)
        korrigiere("behalten", "sonstiges")
        self.setze(zielordner=self.NEU)
        self.assertEqual(self.lauf("zielordner", "--umziehen"), 0, self.aus)
        korrigiere("aussortieren", "werbung")
        self.assertEqual(self.lauf("verschieben", "--ausfuehren"), 0, self.aus)
        self.assertEqual(len(self.s.ordner[self.ROH]["mails"]), 2)

    def test_punkt_im_namen_bei_trennzeichen_punkt(self):
        self.bereit()
        self.setze(zielordner="A.B")
        self.s.trenner = '"."'
        self.s.befehle.clear()
        self.assertEqual(self.lauf("zielordner", "--anlegen"), 1)
        self.assertIn("Trennzeichen", self.aus)
        self.assertEqual(self.aendernd(), [])


class TestAnker(MailTestBasis):
    """klaeren --anker nennt genau einen Zustand, anker-erneuern stellt den MOVE-Nachweis nach Freigabe wieder her."""
    setUp, lege, bereit, box, setze, werbung, entscheide, aendernd = (
        getattr(TestZielordnerFrei, n) for n in ("setUp", "lege", "bereit", "box", "setze", "werbung", "entscheide",
                                                 "aendernd"))
    NEU, ROH, KORB = TestZielordnerFrei.NEU, TestZielordnerFrei.ROH, "Deleted Messages"

    def lauf(self, *args):
        m.ZIEL, m.TESTORDNER, m.FRUEHERE_ZIEL, m.THEMENORDNER = m.ZIEL_STANDARD, None, (), ()
        return super().lauf(*args)

    def mails(self, name="Gefiltert"):
        return self.s.ordner[name]["mails"]

    def probemail(self):
        return next(iter(self.mails().values()))

    def in_ordner(self, name, uid=70, mail=None):
        self.mails(name)[uid] = copy.deepcopy(mail or self.probemail())

    def anker(self, zustand, handgriff=""):
        """Diagnose mit erwartetem Zustand. Sie darf nichts ändern."""
        vorher = {p.name: p.read_bytes() for p in self.z.iterdir() if p.suffix == ".json"}
        self.s.befehle.clear()
        self.assertEqual(self.lauf("klaeren", "--anker"), 0 if zustand in ("eindeutig", "nicht nötig") else 1, self.aus)
        self.assertIn(f"Anker: {zustand}\n", self.aus)
        self.assertIn(handgriff, self.aus)
        self.assertIn("Nächster Handgriff: ", self.aus)
        self.assertIn("nichts geändert", self.aus)
        self.assertEqual(self.aendernd(), [])
        self.assertEqual({p.name: p.read_bytes() for p in self.z.iterdir() if p.suffix == ".json"}, vorher)

    def plan(self, text):
        self.s.befehle.clear()
        self.assertEqual(self.lauf("anker-erneuern"), 0, self.aus)
        self.assertIn(text, self.aus)
        self.assertEqual(self.aendernd(), [])
        return self.freigabe_id()

    def erneuere(self, text, befehle):
        """Plan, Freigabe, Ausführung. befehle: erwartete ändernde IMAP-Befehle, ohne UID und Ordner."""
        fid = self.plan(text)
        self.s.befehle.clear()
        self.assertEqual(self.lauf("anker-erneuern", "--ausfuehren", "--freigabe", fid), 0, self.aus)
        self.assertEqual([b.split(" ")[0] if b.startswith("APPEND") else " ".join(b.split(" ")[:2]) for b in self.aendernd()],
                         befehle)
        self.assertEqual(m.lade(self.z / "Freigaben.json", {}), {})
        self.gesund()

    def gesund(self):
        self.anker("eindeutig")
        self.assertEqual(self.lauf("verbindung"), 0, self.aus)
        self.assertTrue(self.aus.startswith("MOVE-Anker: in Ordnung"), self.aus)
        self.assertEqual(self.lauf("update-bereit"), 0, self.aus)

    def sperrt_ohne_weg(self, zustand, handgriff):
        self.anker(zustand, handgriff)
        self.s.befehle.clear()
        self.assertEqual(self.lauf("anker-erneuern"), 1)
        self.assertNotIn("Freigabe-ID:", self.aus)
        self.assertEqual(self.aendernd(), [])

    def test_plan_gilt_nicht_fuer_einen_gleich_aussehenden_ordner(self):
        self.bereit()
        self.s.ordner.pop("Gefiltert")
        self.box(self.ROH, 777)
        self.setze(zielordner=self.NEU)
        fid = self.plan("Eine neue Testmail")
        zerlegt = m.utf7_schreiben(unicodedata.normalize("NFD", self.NEU)).decode()
        self.assertNotEqual(zerlegt, self.ROH)
        self.s.ordner["Umbenannt"] = self.s.ordner.pop(self.ROH)
        self.box(zerlegt, 777)
        self.s.befehle.clear()
        self.assertEqual(self.lauf("anker-erneuern", "--ausfuehren", "--freigabe", fid), 1)
        self.assertIn("stimmt nicht mit aktuellem Stand", self.aus)
        self.assertEqual(self.aendernd(), [])

    def fremd_bot(self):
        """30.12.2026: Zielordner gelöscht, Testmail im Papierkorb und als Kopie im neuen Zielordner."""
        alt = self.s.ordner.pop("Gefiltert")["mails"]
        kopie = next(iter(alt.values()))
        self.box(self.ROH, 777)
        self.in_ordner(self.ROH, 50, kopie)
        self.in_ordner(self.KORB, 7, kopie)
        self.setze(zielordner=self.NEU)

    MOVES = ["UID MOVE", "UID MOVE"]

    def test_eindeutig(self):
        self.bereit()
        self.gesund()
        self.assertEqual(self.lauf("anker-erneuern"), 0)
        self.assertNotIn("Freigabe-ID:", self.aus)
        self.assertFalse((self.z / "Freigaben.json").exists())

    def test_fehlendes_ziel_bei_gutem_frueherem_anker(self):
        self.bereit()
        self.setze(zielordner=self.NEU)
        self.sperrt_ohne_weg("Ziel fehlt", "zielordner --anlegen")
        self.assertIn("Verschieben: gesperrt.", self.aus)
        self.assertEqual(self.lauf("zielordner", "--anlegen"), 0, self.aus)
        self.anker("eindeutig", "zielordner --umziehen")
        self.assertIn("Verschieben: läuft weiter.", self.aus)

    def test_ordner_geloescht_testmail_im_papierkorb_und_im_neuen_ziel(self):
        self.bereit()
        self.fremd_bot()
        self.assertEqual(self.lauf("verbindung"), 1)
        self.assertTrue(self.aus.startswith("MOVE-Anker: GESPERRT"), self.aus)
        self.anker("Ordner fehlt", "anker-erneuern")
        self.assertIn("im Papierkorb, zählt nicht", self.aus)
        self.erneuere("Im Postfach ändert sich nichts", [])
        self.werbung()
        self.assertEqual(self.lauf("verschieben", "--ausfuehren"), 0, self.aus)
        self.assertEqual(len(self.mails(self.ROH)), 2)
        self.assertEqual(len(self.mails(self.KORB)), 1)

    def test_testmail_fehlt(self):
        for im_papierkorb in (False, True):
            with self.subTest(im_papierkorb=im_papierkorb):
                self.setUp()
                self.bereit()
                if im_papierkorb:
                    self.in_ordner(self.KORB)
                self.mails().clear()
                self.assertEqual(self.lauf("verbindung"), 0, self.aus)
                self.assertTrue(self.aus.startswith("MOVE-Anker: WARNUNG"), self.aus)
                self.assertEqual(self.lauf("zielordner", "--umziehen"), 1)
                self.assertIn("klaeren --anker", self.aus)
                self.anker("fehlt", "anker-erneuern")
                self.assertIn("Verschieben: läuft weiter.", self.aus)
                alt = (self.z / "MoveNachweis.json").read_bytes()
                self.erneuere("neue Testmail", ["APPEND", *self.MOVES])
                self.assertEqual((self.z / "MoveNachweis.alt.json").read_bytes(), alt)
                self.assertEqual(len(self.mails()), 1)
                self.assertEqual(len(self.mails(self.KORB)), int(im_papierkorb))

    def test_papierkorb_nur_bei_anker_erneuern_ausgenommen(self):
        self.bereit()
        self.in_ordner(self.KORB)
        self.s.ordner.pop("Gefiltert")
        self.box("Gefiltert", 500)
        self.s.befehle.clear()
        self.assertEqual(self.lauf("move-test", "--ersetzen", "--ausfuehren"), 1)
        self.assertIn("Keine zweite Testmail", self.aus)
        self.assertEqual(self.aendernd(), [])
        self.erneuere("neue Testmail", ["APPEND", *self.MOVES])

    def test_unterordner_des_papierkorbs_zaehlt_als_papierkorb(self):
        self.bereit()
        self.box(self.KORB + "/Alt", 41)
        self.box("Deleted Messages 2", 42)
        self.in_ordner(self.KORB + "/Alt")
        self.anker("eindeutig")
        self.in_ordner("Deleted Messages 2")
        self.sperrt_ohne_weg("mehrfach", "genau eine")

    def test_mehrfach_und_falscher_ordner(self):
        self.bereit()
        self.box("Haus", 60)
        self.in_ordner("Haus")
        self.sperrt_ohne_weg("mehrfach", "genau eine Testmail in „Gefiltert“")
        testmail = copy.deepcopy(self.probemail())
        self.mails().clear()
        self.sperrt_ohne_weg("falscher Ordner", "aus „Haus“ in „Gefiltert“")
        self.mails("Haus").clear()
        self.in_ordner("Gefiltert", 95, testmail)  # vom Nutzer zurückgelegt: neue UID, Nachweis zeigt ins Leere
        self.anker("neue Stelle", "anker-erneuern")
        self.erneuere("Im Postfach ändert sich nichts", [])

    def test_kennung_gewechselt(self):
        for ordner, plan, befehle in (("INBOX", "Keine neue Mail", self.MOVES),
                                      ("Gefiltert", "Im Postfach ändert sich nichts", [])):
            with self.subTest(ordner=ordner):
                self.setUp()
                self.bereit()
                self.s.ordner[ordner]["val"] = 4711
                self.assertEqual(self.lauf("verbindung"), 1)
                self.anker("Kennung gewechselt", "anker-erneuern")
                self.assertIn("Verschieben: gesperrt.", self.aus)
                self.erneuere(plan, befehle)
                self.werbung()
                self.assertEqual(self.lauf("verschieben", "--ausfuehren"), 0, self.aus)

    def test_markierte_testmail(self):
        for flag in (r"\Flagged", r"\Deleted"):
            with self.subTest(flag=flag):
                self.setUp()
                self.bereit()
                self.probemail()[1].add(flag)
                self.assertEqual(self.lauf("verbindung"), 0, self.aus)
                self.assertTrue(self.aus.startswith("MOVE-Anker: WARNUNG"), self.aus)
                self.sperrt_ohne_weg("markiert", "entfernt in „Gefiltert“")

    def test_fremde_mail_die_wie_eine_testmail_aussieht(self):
        self.bereit()
        self.mails().clear()
        self.box("Haus", 60)
        self.s.neu("Haus", mail("Freund <f@example.test>", "AW: Muse MOVE test von gestern"))
        self.sperrt_ohne_weg("fehlt", "in den Papierkorb")
        self.assertIn("ähnliche Mail, keine Testmail", self.aus)
        self.in_ordner(self.KORB, 5, self.mails("Haus").pop(90))
        self.erneuere("neue Testmail", ["APPEND", *self.MOVES])

    def test_fremde_geloescht_markierte_mail_sperrt(self):
        self.bereit()
        self.mails().clear()
        self.s.neu("INBOX", mail("A <a@example.test>", "x"), [r"\Deleted"])
        self.sperrt_ohne_weg("fehlt", "als gelöscht markiert")

    def test_zielordner_fehlt(self):
        self.bereit()
        self.s.ordner.pop("Gefiltert")
        self.sperrt_ohne_weg("fehlt", "zielordner --anlegen")

    def test_ohne_nachweis(self):
        self.start(move_capability=False)
        self.box("Gefiltert", 99)
        self.anker("kein Nachweis", "anker-erneuern")
        self.assertEqual(self.lauf("verbindung"), 0, self.aus)
        self.assertTrue(self.aus.startswith("MOVE-Anker: kein Nachweis"), self.aus)
        self.erneuere("neue Testmail", ["APPEND", *self.MOVES])
        self.start(move_capability=True)
        self.anker("nicht nötig")
        self.assertEqual(self.lauf("verbindung"), 0, self.aus)
        self.assertTrue(self.aus.startswith("MOVE-Anker: nicht nötig"), self.aus)

    def test_ohne_erkennbaren_papierkorb_zaehlt_jede_kopie(self):
        self.bereit()
        self.s.ordner["Weg"] = self.s.ordner.pop(self.KORB)
        self.s.ordner["Weg"]["attrs"] = []
        self.in_ordner("Weg")
        self.sperrt_ohne_weg("mehrfach", "genau eine")

    def test_freigabe_gilt_genau_fuer_den_gezeigten_stand(self):
        self.bereit()
        self.mails().clear()
        alt = self.plan("neue Testmail")
        fid = self.plan("neue Testmail")
        self.s.befehle.clear()
        for f in ([], ["--freigabe", alt], ["--freigabe", "0" * 32]):
            self.assertEqual(self.lauf("anker-erneuern", "--ausfuehren", *f), 1)
        self.s.ordner["INBOX"]["val"] = 4711
        self.assertEqual(self.lauf("anker-erneuern", "--ausfuehren", "--freigabe", fid), 1)
        self.assertIn("stimmt nicht mit aktuellem Stand überein", self.aus)
        self.assertEqual(self.aendernd(), [])
        self.assertEqual(self.lauf("freigabe-verwerfen", "--freigabe", fid), 0, self.aus)

    def test_offener_transfer_sperrt_offene_vormerkung_nicht(self):
        self.bereit()
        self.werbung()
        self.mails().clear()
        fid = self.plan("neue Testmail")
        verlauf = m.lade(self.z / "Verlauf.json", {})
        gesperrt = copy.deepcopy(verlauf)
        next(iter(gesperrt.values())).update(status="in_arbeit")
        m.schreibe(self.z / "Verlauf.json", gesperrt)
        self.s.befehle.clear()
        self.assertEqual(self.lauf("anker-erneuern", "--ausfuehren", "--freigabe", fid), 1)
        self.assertIn("Erst klaeren", self.aus)
        self.assertEqual(self.aendernd(), [])
        m.schreibe(self.z / "Verlauf.json", verlauf)
        for aktion in ("retten", "zurueckholen"):
            with m.sperre(self.z):
                offen = m._erstelle_freigabe(self.z, aktion, "INBOX", 1, 1, "5" * 64, "beispiel.test")
                m._setze_freigabe_status(self.z, offen, "in_arbeit")
            self.assertEqual(self.lauf("anker-erneuern"), 1)
            self.assertIn("Erst klaeren", self.aus)
            reg = m.lade(self.z / "Freigaben.json", {})
            del reg[offen]
            m.schreibe(self.z / "Freigaben.json", reg)
        with m.sperre(self.z):  # klaeren ist für Abmeldungen nicht zuständig, also sperren sie auch nicht.
            ab = m._erstelle_freigabe(self.z, "abmelden", "INBOX", 1, 1, "4" * 64, "beispiel.test")
            m._setze_freigabe_status(self.z, ab, "unklar")
        self.assertEqual(self.lauf("anker-erneuern", "--ausfuehren", "--freigabe", fid), 0, self.aus)
        self.assertEqual(self.lauf("verschieben", "--ausfuehren"), 0, self.aus)

    def test_nur_die_testmail_wird_bewegt(self):
        self.bereit()
        self.s.neu("INBOX", mail("A <a@example.test>", "bleibt"))
        self.s.neu(self.KORB, mail("B <b@example.test>", "bleibt auch"))
        self.s.neu("Gefiltert", mail("C <c@example.test>", "bleibt hier"))
        vorher = {n: {u: x[0] for u, x in o["mails"].items() if b"Muse MOVE test" not in x[0]} for n, o in self.s.ordner.items()}
        self.s.ordner["INBOX"]["val"] = 4711
        self.erneuere("Keine neue Mail", self.MOVES)
        self.assertEqual({n: {u: x[0] for u, x in o["mails"].items() if b"Muse MOVE test" not in x[0]}
                          for n, o in self.s.ordner.items()}, vorher)
        self.assertFalse(any(re.search(r"\b(EXPUNGE|COPY|STORE|CLOSE|DELETE|CREATE)\b", b) for b in self.s.befehle))

    def test_testmail_mit_zusaetzlichem_crlf_wie_bei_icloud(self):
        fid = self._lage("neu")
        self.assertEqual(self.lauf("anker-erneuern", "--ausfuehren", "--freigabe", fid), 0, self.aus)
        self.assertTrue(self.probemail()[0].endswith(b".\r\n\r\n"))
        self.gesund()
        self.s.ordner["INBOX"]["val"] = 99
        self.erneuere("Keine neue Mail", self.MOVES)

    def test_gesamtfrist_endet_ohne_befund(self):
        self.bereit()
        echt, zahl = m._pruefe_frist, []

        def frist(c):
            zahl.append(1)
            if len(zahl) > 2:
                raise m.LaufzeitAbgelaufen(m._FRIST_MELDUNG)
            echt(c)
        with mock.patch.object(m, "_pruefe_frist", frist):
            self.assertEqual(self.lauf("klaeren", "--anker"), 1)
        self.assertIn("Anker: nicht bestimmt. Gesamtfrist nach 2 Ordnern", self.aus)
        self.assertEqual(self.aendernd(), [])

    def test_anker_nur_allein(self):
        self.bereit()
        self.assertEqual(self.lauf("klaeren", "--anker", "--vorgang", "x", "--als", "erledigt"), 1)
        self.assertIn("steht allein", self.aus)

    def test_abgebrochener_umzug_ohne_testmail(self):
        self.bereit()
        self.box(self.ROH, 88)
        self.setze(zielordner=self.NEU)
        self.s.move = False  # Server lehnt den MOVE ab, der Umzug bleibt vermerkt.
        self.assertEqual(self.lauf("zielordner", "--umziehen"), 1)
        self.s.move = True
        self.assertIn("umzug", m.lade(self.z / "MoveNachweis.json", {}))
        self.anker("falscher Ordner", "zielordner --umziehen")
        self.mails().clear()
        self.assertEqual(self.lauf("zielordner", "--umziehen"), 1)
        self.erneuere("neue Testmail", ["APPEND", *self.MOVES])

    def ausfuehren(self, fid, code):
        rc = self.lauf("anker-erneuern", "--ausfuehren", "--freigabe", fid)
        self.s.hook = None
        self.assertEqual(rc, code, self.aus)

    def lege_um(self, von, nach):
        uid = next(u for u, x in self.mails(von).items() if b"Muse MOVE test" in x[0])
        self.s.neu(nach, *self.mails(von).pop(uid)[:3])

    def test_ordner_waehrend_der_erneuerung_ersetzt(self):
        fid = self._lage("verankern")
        self.s.befehle.clear()

        def inbox(b, rest, s, name, aktuell):
            if len(s.befehle) == 8:
                s.ordner["INBOX"]["val"] = 222
        self.s.hook = inbox
        self.ausfuehren(fid, 1)
        self.assertNotIn("Anker erneuert.", self.aus)
        self._heile()
        self.setUp()
        self.bereit()
        self.lege_um("Gefiltert", "Gefiltert")
        fid = self.plan("Im Postfach ändert sich nichts")
        self.s.befehle.clear()

        def ziel(b, rest, s, name, aktuell):
            if b == "LIST" and len(s.befehle) > 5:
                s.ordner["Vorher"] = s.ordner.pop("Gefiltert")
                self.box("Gefiltert", 778)
                s.neu("Gefiltert", mail("A <a@example.test>", "Andere Mail"))
        self.s.hook = ziel
        self.ausfuehren(fid, 1)
        self.assertIn("hat sich das Postfach geändert", self.aus)
        self.assertNotIn("Anker erneuert.", self.aus)
        self.sperrt_ohne_weg("falscher Ordner", "aus „Vorher“ in „Gefiltert“")
        self.lege_um("Vorher", "Gefiltert")
        self._heile()

    def test_posteingang_ersetzt_direkt_vor_dem_umschreiben(self):  # Stopp vor dem Schreiben, nicht erst danach
        fid = self._lage("verankern")
        vorher = m.lade(self.z / "MoveNachweis.json", {})
        echt = m._test_quelle

        def quelle(*k, **kw):
            try:
                return echt(*k, **kw)
            finally:
                self.s.ordner["INBOX"]["val"] = 222
        with mock.patch.object(m, "_test_quelle", quelle):
            self.ausfuehren(fid, 1)
        self.assertIn("gerade ersetzt. Nichts geändert.", self.aus)
        self.assertEqual(m.lade(self.z / "MoveNachweis.json", {}), vorher)
        self._heile()

    def test_nur_die_kopie_des_nachweises_ist_da(self):  # Stand einer früheren Fassung, abgebrochen zwischen beiden Schritten
        self.bereit()
        (self.z / "MoveNachweis.json").rename(self.z / "MoveNachweis.alt.json")
        self.anker("Test abgebrochen", "anker-erneuern")
        self.assertIn("der alte Nachweis ist aufgehoben", self.aus)
        self.erneuere("Keine neue Mail", self.MOVES)

    def test_angekommene_testmail_mit_zusaetzlichem_zeilenende_beendet_das_warten(self):
        fid = self._lage("neu")

        def abriss(roh):
            self.s.neu("Gefiltert", roh + b"\r\n")
            raise ConnectionResetError("Abriss")
        self.s.append_transform = abriss
        self.ausfuehren(fid, 1)
        self.s.append_transform = lambda roh: roh
        self.anker("Test abgebrochen", "anker-erneuern")
        self.assertNotIn("Frühestens um", self.aus)
        self.erneuere("Keine neue Mail", self.MOVES)

    def test_alte_testmail_kehrt_kurz_vor_append_zurueck(self):
        fid = self._lage("neu")

        def zurueck(b, rest, s, name, aktuell):
            if b == "APPEND":
                self.lege_um(self.KORB, "INBOX")
        self.s.hook = zurueck
        self.ausfuehren(fid, 1)
        self.assertIn("Anker: mehrfach", self.aus)
        self.assertNotIn("Anker erneuert.", self.aus)
        self.sperrt_ohne_weg("mehrfach", "gleich welche")
        self.assertIn("Testmail aus einem anderen Test", self.aus)
        # Der Nutzer behält ausgerechnet die alte. Auch damit geht es weiter.
        self.lege_um("Gefiltert", self.KORB)
        self.anker("falscher Ordner")
        self.lege_um("INBOX", "Gefiltert")
        self.anker("andere Testmail", "anker-erneuern")
        self.erneuere("Keine neue Mail", self.MOVES)

    def test_verspaetetes_append_nach_abbruch(self):
        for ankunft in ("in der Wartezeit", "danach"):
            with self.subTest(ankunft):
                fid = self._lage("neu")
                offen = []

                def haengt(roh):
                    offen.append(roh)
                    raise ConnectionResetError("Abriss")
                self.s.append_transform = haengt
                self.ausfuehren(fid, 1)
                self.s.append_transform = lambda roh: roh
                self.sperrt_ohne_weg("Test abgebrochen", "Frühestens um")
                if ankunft == "danach":
                    self.warten()
                    fid = self.plan("neue Testmail")

                    def spaet(b, rest, s, name, aktuell):
                        if b == "APPEND":
                            s.neu("Gefiltert", offen[0])
                    self.s.hook = spaet
                    self.ausfuehren(fid, 1)
                    self.sperrt_ohne_weg("mehrfach", "genau eine")
                    self.lege_um("Gefiltert", self.KORB)
                    self._heile()
                else:
                    self.s.neu("Gefiltert", offen[0])
                    self.anker("Test abgebrochen", "anker-erneuern")
                    self.erneuere("Keine neue Mail", self.MOVES)

    def test_abbruch_vor_dem_append_braucht_keine_wartezeit(self):
        self.bereit()
        self.fremd_bot()
        self.mails(self.ROH).clear()
        with mock.patch.object(m, "_testordner_vergessen", side_effect=OSError(errno.ENOSPC, "voll")):
            fid = self.plan("neue Testmail")
            self.ausfuehren(fid, 1)
        self.assertEqual(m.lade(self.z / "MoveNachweis.json", {})["phase"], "vor_append")
        self.assertIn("testordner", m.lade(self.z / "einstellungen.json", {}))
        self.assertFalse(any(b.startswith("APPEND") for b in self.s.befehle))
        self.assertEqual(self.lauf("update-bereit"), 1)
        self.assertEqual(self.lauf("move-test", "--ausfuehren"), 1)  # ohne --ersetzen bleibt es streng
        self.erneuere("neue Testmail", ["APPEND", *self.MOVES])

    def test_unbestaetigter_zielordner_gibt_keine_entwarnung(self):
        self.bereit()
        m.schreibe(self.z / "Zielordner.json", {"name": "Gefiltert", "uidvalidity": 44, "zeit_utc": m.jetzt()})
        self.sperrt_ohne_weg("Ziel nicht bestätigt", "Nach seinem Ja: zielordner.")
        self.assertIn("Verschieben: gesperrt.", self.aus)
        self.assertEqual(self.lauf("verbindung"), 0)
        self.assertIn("noch nicht bestätigt", self.aus)
        self.assertIn("Voraussetzungen fehlen", self.aus)
        self.assertEqual(self.lauf("zielordner"), 0, self.aus)
        self.gesund()

    def test_letzter_bestaetigter_nachweis_bleibt_gesichert(self):
        fid = self._lage("wiederholen")
        gut = m.lade(self.z / "MoveNachweis.json", {})
        self.s.abbruch_bei = "move_nach"
        self.ausfuehren(fid, 1)
        self.lege_um("INBOX", "Gefiltert")
        self.erneuere("Keine neue Mail", self.MOVES)
        self.assertEqual(m.lade(self.z / "MoveNachweis.alt.json", {}), gut)

    def test_nicht_lesbar_ist_nie_aehnlich_oder_fehlend(self):
        for kopie in (True, False):
            with self.subTest(kopie=kopie):
                self.setUp()
                self.bereit()
                if kopie:
                    self.box("Kopie", 456)
                    self.in_ordner("Kopie", 91)

                def gemischt(b, rest, s, name, aktuell):
                    s.gemischtes_fetch = (b"* 2 FETCH (UID 91 BODY[] {1}\r\nx)"
                                          if "BODY.PEEK[]" in rest and name == ("Kopie" if kopie else "Gefiltert") else None)
                self.s.hook = gemischt
                self.sperrt_ohne_weg("nicht bestimmt", "später wiederholen")
                self.assertIn("UID 91 in „" + ("Kopie" if kopie else "Gefiltert"), self.aus)
                self.s.hook = self.s.gemischtes_fetch = None
                self.anker("mehrfach" if kopie else "eindeutig")
        self.s.ohne_flags = True
        self.sperrt_ohne_weg("nicht bestimmt", "später wiederholen")

    def test_unvollstaendiger_bestand_gibt_keine_entwarnung(self):
        self.bereit()
        self.box("Haus", 60)
        self.in_ordner("Haus", 70)
        echt = m._uid_suche
        with mock.patch.object(m, "_uid_suche", lambda c, was, *k: [u for u in echt(c, was, *k) if u != 70]):
            self.sperrt_ohne_weg("nicht bestimmt", "später wiederholen")
            self.assertIn("Bestand von „Haus“", self.aus)
        self.anker("mehrfach")

    def test_neue_post_waehrend_der_diagnose_stoert_nicht(self):
        self.bereit()
        einmal = []

        def post(b, rest, s, name, aktuell):
            if name == "INBOX" and rest.startswith("UID SEARCH") and "ALL" in rest and not einmal:
                einmal.append(s.neu("INBOX", mail("A <a@example.test>", "neu")))
        self.s.hook = post
        self.anker("eindeutig")
        self.assertTrue(einmal)

    def test_aenderung_waehrend_der_diagnose(self):
        for was in ("INBOX", "Testmail"):
            with self.subTest(was):
                self.setUp()
                self.bereit()

                def aendern(b, rest, s, name, aktuell):
                    if rest == 'EXAMINE "Junk"':  # letzter Ordner der Suche
                        if was == "INBOX":
                            s.ordner["INBOX"]["val"] = 222
                        elif self.mails():
                            self.lege_um("Gefiltert", self.KORB)
                self.s.hook = aendern
                self.anker("nicht bestimmt", "während der Prüfung geändert")
                self.s.hook = None
                self.anker("Kennung gewechselt" if was == "INBOX" else "fehlt")

    def test_posteingang_als_systemordner(self):
        self.bereit()
        self.s.ordner["INBOX"]["attrs"] = [r"\Trash"]
        self.assertEqual(self.lauf("klaeren", "--anker"), 1)
        self.assertIn("Testordner nicht eindeutig. Der Server führt", self.aus)
        self.assertNotIn("INBOX", m._papierkorb(self._ordner()))

    def _ordner(self):
        with m.sitzung(self.z) as c:
            return m.ordnerliste(c)

    def test_frueherer_testordner_ist_jetzt_systemordner(self):
        self.bereit()
        self.box(self.ROH, 777)
        self.setze(zielordner=self.NEU)
        self.lege_um("Gefiltert", self.ROH)
        self.s.ordner["Gefiltert"]["attrs"] = [r"\Archive"]
        self.anker("Kennung gewechselt", "anker-erneuern")
        self.assertIn("ist jetzt ein Systemordner", self.aus)
        self.erneuere("Im Postfach ändert sich nichts", [])

    def test_umziehen_bestaetigt_das_ziel_auch_ohne_testmail(self):
        self.bereit()
        m.schreibe(self.z / "Zielordner.json", {"name": "Gefiltert", "uidvalidity": 44, "zeit_utc": m.jetzt()})
        self.mails().clear()
        self.assertEqual(self.lauf("zielordner", "--umziehen"), 1)
        self.assertIn("der Zielordner ist bestätigt", self.aus)
        self.assertEqual(m.lade(self.z / "Zielordner.json", {})["uidvalidity"], 99)

    def test_kein_nachweis_aber_testmail(self):
        self.bereit()
        (self.z / "MoveNachweis.json").unlink()
        self.assertEqual(self.lauf("move-test", "--ausfuehren"), 1)
        self.assertIn("klaeren --anker", self.aus)
        self.box("Haus", 60)
        self.lege_um("Gefiltert", "Haus")
        self.sperrt_ohne_weg("falscher Ordner", "aus „Haus“ in „Gefiltert“")
        self.lege_um("Haus", "Gefiltert")
        self.anker("kein Nachweis", "anker-erneuern")
        self.erneuere("Keine neue Mail", self.MOVES)

    def test_als_geloescht_markierte_post_schraenkt_die_zusage_ein(self):
        self.bereit()
        self.s.neu("INBOX", mail("A <a@example.test>", "x"), [r"\Deleted"])
        self.anker("eindeutig")
        self.assertIn("aber nicht aus „INBOX“", self.aus)


    def test_gleich_aussehender_ordner_ist_nicht_der_papierkorb(self):  # N2
        nfc, nfd = (m.utf7_schreiben(unicodedata.normalize(f, "Büropläne")).decode() for f in ("NFC", "NFD"))
        for sub, trenner in (("", '"/"'), ("/Kind", '"/"'), (".Kind", '"."')):
            with self.subTest(sub):
                self.setUp()
                self.bereit()
                self.s.trenner = trenner
                self.s.ordner[self.KORB]["attrs"] = []
                self.box(nfc, 501)
                self.s.ordner[nfc]["attrs"] = [r"\Trash"]
                self.box(nfd, 502)
                if sub:
                    self.box(nfd + sub, 503)
                    self.box(nfc + sub, 504)
                self.lege_um("Gefiltert", nfd + sub)
                self.sperrt_ohne_weg("falscher Ordner", "in „Gefiltert“")
                self.assertNotIn("zählt nicht", self.aus)
                self.lege_um(nfd + sub, nfc + sub)
                self.anker("fehlt", "anker-erneuern")
                self.assertIn("im Papierkorb, zählt nicht", self.aus)

    def test_frueherer_testordner_doppelt_vorhanden(self):  # N3
        nfc, nfd = (m.utf7_schreiben(unicodedata.normalize(f, "Büropläne")).decode() for f in ("NFC", "NFD"))
        self.bereit()
        self.box(nfc, 501)
        self.setze(zielordner="Büropläne")
        self.assertEqual(self.lauf("zielordner", "--umziehen"), 0, self.aus)
        self.box("Neu", 502)
        self.setze(zielordner="Neu")
        self.assertEqual(self.lauf("zielordner"), 0, self.aus)
        self.anker("eindeutig", "zielordner --umziehen")
        self.box(nfd, 503)
        self.assertEqual(self.lauf("zielordner", "--umziehen"), 1)
        self.assertIn("Der Nutzer benennt", self.aus)
        self.sperrt_ohne_weg("falscher Ordner", "aus „Büropläne“ in „Neu“")
        self.assertIn("Verschieben: gesperrt.", self.aus)
        self.assertIn("gibt es jetzt mehrfach", self.aus)
        self.lege_um(nfc, "Neu")
        self.anker("Kennung gewechselt", "anker-erneuern")
        self.erneuere("Im Postfach ändert sich nichts", [])

    def test_zurueckgestellte_uhr_hebt_die_wartezeit_nicht_auf(self):  # N4
        self._lage("neu")
        d = m.lade(self.z / "MoveNachweis.json", {})
        d.pop("server_sha256", None)
        jetzt = dt.datetime.now(dt.timezone.utc)
        for vor, wartet in ((-7200, False), (-3590, True), (2, True), (7200, True), (90000, False)):
            with self.subTest(vor):
                d.update(phase="vor_append", sha256="9" * 64, zeit_utc=(jetzt + dt.timedelta(seconds=vor)).isoformat(timespec="seconds"))
                m.schreibe(self.z / "MoveNachweis.json", d)
                self.anker("Test abgebrochen" if wartet else "fehlt", "Frühestens um" if wartet else "anker-erneuern")
                self.assertEqual("Uhr dieses Rechners" in self.aus, vor == 7200)
                if vor == 7200:
                    self.assertRegex(self.aus, r"in etwa 18[01] Minuten")

    def test_zielwechsel_nach_abgebrochener_erneuerung(self):  # N5
        for weg in ("neu", "wiederholen"):
            with self.subTest(weg):
                self.setUp()
                self.bereit()
                self.fremd_bot()
                self.box("Gefiltert", 98)
                if weg == "neu":
                    self.mails(self.ROH).clear()
                else:
                    self.s.ordner["INBOX"]["val"] = 4711
                self.assertEqual(self.lauf("anker-erneuern"), 0, self.aus)
                fid = self.freigabe_id()
                with mock.patch.object(m, "_testordner_vergessen", side_effect=OSError(errno.ENOSPC, "voll")):
                    self.ausfuehren(fid, 1)
                testmail = next(iter(self.mails(self.KORB).values()))
                self.s.ordner.pop(self.ROH)
                self.box("Ersatz", 600)
                self.setze(zielordner="Ersatz")
                self.assertIn("MOVE-Test ist nicht abgeschlossen. Weiter mit klaeren --anker", self.aus)
                self.assertNotIn("Die Testmail liegt noch", self.aus)
                self.assertEqual(m.lade(self.z / "einstellungen.json", {})["testordner"], self.NEU)
                self.assertEqual(self.lauf("zielordner", "--umziehen"), 1)
                self.assertIn("Weiter mit klaeren --anker", self.aus)
                self.assertEqual(self.lauf("klaeren", "--anker"), 1)
                self.assertNotIn("GESTOPPT", self.aus)
                if weg == "neu":
                    self.assertIn("Frühestens um", self.aus)
                    self.warten()
                    self.erneuere("neue Testmail", ["APPEND", *self.MOVES])
                else:
                    self.s.neu("Ersatz", *testmail[:3])
                    self.erneuere("Keine neue Mail", self.MOVES)

    def test_zweiter_zielwechsel_ohne_umzug_behaelt_den_testordner(self):  # N5
        self.bereit()
        for i, name in enumerate(("Zweiter", "Dritter")):
            self.box(name, 800 + i)
            self.setze(zielordner=name)
            self.assertEqual(m.lade(self.z / "einstellungen.json", {})["testordner"], "Gefiltert")
        self.assertEqual(self.lauf("zielordner", "--umziehen"), 0, self.aus)
        self.assertEqual((len(self.mails("Dritter")), len(self.mails())), (1, 0))
        self.gesund()

    def test_nachweis_eines_anderen_ordners_nennt_den_ausweg(self):  # N5, einstellungen.json von Hand geändert
        self.bereit()
        self.box("Ersatz", 600)
        d = m.lade(self.z / "einstellungen.json", {})
        m.schreibe(self.z / "einstellungen.json", {**d, "zielordner": "Ersatz"})
        for befehl in (("klaeren", "--anker"), ("anker-erneuern",)):
            self.assertEqual(self.lauf(*befehl), 1)
            self.assertIn("früheren Zielordner wieder ein", self.aus)
        m.schreibe(self.z / "einstellungen.json", d)
        self.gesund()

    def test_offener_umzug_verdraengt_die_sicherung_nicht(self):  # N6
        fid = self._lage("wiederholen")
        self.ausfuehren(fid, 0)
        gut = m.lade(self.z / "MoveNachweis.alt.json", {})
        self.box("Neu", 800)
        self.setze(zielordner="Neu")
        self.s.abbruch_bei = "move_nach"
        self.assertEqual(self.lauf("zielordner", "--umziehen"), 1)
        self.s.abbruch_bei = None
        self.lege_um("Neu", "Neu")
        self.s.ordner.pop("Gefiltert")
        self.s.ordner["Neu"]["val"] = 801
        self.s.ordner["INBOX"]["val"] = 4712
        self.assertEqual(self.lauf("zielordner", "--umziehen"), 1)
        self.erneuere("Keine neue Mail", self.MOVES)
        self.assertEqual(m.lade(self.z / "MoveNachweis.alt.json", {}), gut)

    def test_server_meldet_move_aber_das_ziel_sperrt(self):  # N7
        self.bereit()
        (self.z / "MoveNachweis.json").unlink()
        self.mails().clear()
        self.s.move_capability = True
        self.anker("nicht nötig", "Keiner.")
        self.assertIn("Verschieben: läuft weiter.", self.aus)
        self.s.neu("INBOX", mail("A <a@example.test>", "x"), [r"\Deleted"])
        self.anker("nicht nötig")
        self.assertIn("aber nicht aus „INBOX“", self.aus)
        self.s.ordner["Gefiltert"]["val"] = 777
        self.sperrt_ohne_weg("Ziel nicht bestätigt", "Nach seinem Ja: zielordner.")
        self.assertIn("Verschieben: gesperrt.", self.aus)
        self.s.ordner.pop("Gefiltert")
        self.sperrt_ohne_weg("Ziel fehlt", "zielordner --anlegen")
        self.assertEqual(self.lauf("zielordner", "--anlegen"), 0, self.aus)
        self.anker("nicht nötig")

    def test_vorlage_nur_mit_moeglichem_datum(self):  # N8
        for datum, gilt in (("Thu, 31 Dec 2026 08:00:00 +0000", True), ("Fri, 31 Dec 2026 08:00:00 +0000", False),
                            ("Xyz, 91 Zzz 2026 75:80:91 +0000", False), ("Thu, 31 Dec 2026 25:00:00 +0000", False)):
            roh = m._testmail("0" * 48, datum)
            for ende in (b"", b"\r\n"):
                self.assertEqual(m._testmail_vorlage(roh + ende) is not None, gilt, datum)
            self.assertIsNone(m._testmail_vorlage(roh + b"\r\n\r\n"))

    def test_bestaetigtes_ziel_wird_nicht_noch_einmal_gespeichert(self):  # N10
        self.bereit()
        with mock.patch.object(m, "schreibe", side_effect=OSError(errno.ENOSPC, "voll")):
            for _ in range(2):
                self.assertEqual(self.lauf("zielordner", "--umziehen"), 0, self.aus)

    def test_unlesbare_sicherung_stoppt_vor_dem_plan(self):  # N11
        self._lage("neu")
        alt = self.z / "MoveNachweis.alt.json"
        vorher = (self.z / "Freigaben.json").read_bytes()
        for inhalt in ("nicht lesbar", "[]", '{"sha256": 5}'):
            alt.write_text(inhalt, encoding="utf-8")
            self.s.befehle.clear()
            self.assertEqual(self.lauf("anker-erneuern"), 1)
            self.assertEqual(self.lauf("anker-erneuern", "--ausfuehren", "--freigabe", self.freigabe_von(vorher)), 1)
            self.assertIn("aus zustand/ an einen anderen Ort legen", self.aus)
            self.assertEqual((self.aendernd(), (self.z / "Freigaben.json").read_bytes()), ([], vorher))
        alt.rename(self.z.parent / "beiseite.json")
        self._heile()

    @staticmethod
    def freigabe_von(roh):
        return next(iter(json.loads(roh)))

    def test_unlesbarer_ordner_beendet_die_diagnose_nicht(self):  # Frage 9
        self.bereit()
        self.box("Haus", 60)
        self.s.neu("Haus", mail("A <a@example.test>", "x"))

        def kopf(b, rest, s, name, aktuell):
            s.gemischtes_fetch = b"* 2 FETCH (UID 5 BODY[] {1}\r\nx)" if name == "Haus" and "HEADER.FIELDS" in rest else None
        self.s.hook = kopf
        self.sperrt_ohne_weg("nicht bestimmt", "später wiederholen")
        self.assertIn("„Haus“ ließ sich nicht vollständig lesen", self.aus)
        self.s.hook = self.s.gemischtes_fetch = None
        self.anker("eindeutig")

    def test_altstand_vor_hinweg_hat_einen_ausweg(self):  # Frage 9
        self.bereit()
        d = m.lade(self.z / "MoveNachweis.json", {})
        uid = next(iter(self.mails()))
        m.schreibe(self.z / "MoveNachweis.json", {**{k: d[k] for k in ("format", "bindung", "zeit_utc", "sha256", "ziel_val",
                                                                       "inbox_val")}, "phase": "vor_hinweg", "append_uid": uid})
        self.assertEqual(self.lauf("move-test", "--fortsetzen"), 1)
        self.assertIn("Weiter mit klaeren --anker", self.aus)
        self.anker("Test abgebrochen", "anker-erneuern")
        self.erneuere("Keine neue Mail", self.MOVES)

    def test_ungeklaerte_bewegung_steht_in_der_diagnose(self):
        self.bereit()
        with m.sperre(self.z):
            fid = m._erstelle_freigabe(self.z, "retten", "Junk", 1, 1, "5" * 64, "INBOX")
            m._setze_freigabe_status(self.z, fid, "in_arbeit")
        self.anker("eindeutig", "Zuerst klaeren.")
        self.assertIn("Verschieben: gesperrt.", self.aus)

    def test_abgebrochene_abmeldung_nennt_ihren_befehl(self):  # N15
        self.bereit()
        uid = self.s.neu("INBOX", mail("Shop <news@shop.test>", "Aktuell", extra=Test.OC, dkim_sign=True))
        befehl = ("abmelden", "--ordner", "INBOX", "--uid", uid)
        with mock.patch.object(m, "abmelde_ziel_pruefen", return_value=(None, [])), \
                mock.patch.object(m, "abmelde_post", side_effect=OSError("unterbrochen")):
            self.assertEqual(self.lauf(*befehl), 0, self.aus)
            fid = self.freigabe_id()
            self.lauf(*befehl, "--ausfuehren", "--freigabe", fid)
            klaeren = f"abmelden --klaeren --freigabe {fid} --als nicht_gesendet|angenommen"
            self.assertEqual(self.lauf(*befehl), 1)
            self.assertIn(klaeren, self.aus)
            self.assertEqual(self.lauf("klaeren"), 0)
            self.assertIn(klaeren, self.aus)
            self.assertNotIn("Nichts zu klären", self.aus)
            self.assertEqual(self.lauf("update-bereit"), 1)
        self.assertEqual(self.lauf("abmelden", "--klaeren", "--freigabe", fid, "--als", "nicht_gesendet"), 0, self.aus)
        self.assertEqual(self.lauf("update-bereit"), 0, self.aus)
        self.assertEqual(self.lauf("klaeren"), 0)
        self.assertIn("Nichts zu klären.", self.aus)

    # Ausgangslagen, mindestens eine pro Weg von anker-erneuern.
    def _lage(self, weg):
        self.setUp()
        self.bereit()
        self.s.handle_error = lambda *a: None
        if weg == "verankern":
            self.fremd_bot()
        elif weg == "wiederholen":
            self.s.ordner["INBOX"]["val"] = 4711
        elif weg == "umgestellt":  # wie wiederholen, aber die Einstellung testordner nennt noch den alten Ordner
            self.s.ordner["INBOX"]["val"] = 4711
            self.fremd_bot()
        else:
            self.in_ordner(self.KORB)
            self.mails().clear()
            self.s.append_transform = lambda roh: roh + b"\r\n"  # wie iCloud
        self.assertEqual(self.lauf("anker-erneuern"), 0, self.aus)
        return self.freigabe_id()

    def _heile(self):
        """Nur mit den Anweisungen des Programms zurück zum gesunden Stand. Liegt die Testmail im falschen Ordner,
        legt der Nutzer sie um. Ist noch ein APPEND offen, wartet er."""
        ziel = self.ROH if self.ROH in self.s.ordner else "Gefiltert"
        nachweis = m.lade(self.z / "MoveNachweis.json", {})
        if nachweis.get("phase") != "bestaetigt" or "umzug" in nachweis:
            self.assertEqual(self.lauf("update-bereit"), 1, self.aus)
        for _ in range(5):
            if self.lauf("klaeren", "--anker") == 0:
                break
            if "Frühestens um" in self.aus:
                self.assertEqual(self.lauf("anker-erneuern"), 1)
                self.warten()
            elif "falscher Ordner" in self.aus:
                uid = next(u for u, x in self.mails("INBOX").items() if b"Muse MOVE test" in x[0])
                x = self.mails("INBOX").pop(uid)
                self.s.neu(ziel, x[0], x[1])
            elif "zielordner --umziehen" in self.aus or self.lauf("anker-erneuern") != 0:
                self.assertEqual(self.lauf("zielordner", "--umziehen"), 0, self.aus)
            else:
                self.lauf("anker-erneuern", "--ausfuehren", "--freigabe", self.freigabe_id())
        self.gesund()
        draussen = [n for n, o in self.s.ordner.items() for x in o["mails"].values()
                    if b"Muse MOVE test" in x[0] and n != self.KORB]
        self.assertEqual(draussen, [ziel])
        self.assertEqual(m.lade(self.z / "Zielordner.json", {})["uidvalidity"], self.s.ordner[ziel]["val"])

    def warten(self):
        d = m.lade(self.z / "MoveNachweis.json", {})
        d["zeit_utc"] = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=2)).isoformat(timespec="seconds")
        m.schreibe(self.z / "MoveNachweis.json", d)

    def test_volle_platte_bei_jedem_speichern(self):
        for weg in ("verankern", "wiederholen", "umgestellt", "neu"):
            for stelle in range(1, 14):
                with self.subTest(weg=weg, stelle=stelle):
                    fid = self._lage(weg)
                    echt, zahl = m.schreibe, []

                    def voll(p, d):
                        zahl.append(p)
                        if len(zahl) == stelle:
                            raise OSError(errno.ENOSPC, "voll")
                        echt(p, d)
                    with mock.patch.object(m, "schreibe", voll):
                        rc = self.lauf("anker-erneuern", "--ausfuehren", "--freigabe", fid)
                    self._heile()
                if rc == 0:
                    break
            self.assertGreater(stelle, 3)
            self.assertEqual(rc, 0, self.aus)

    def test_verbindungsabriss_vor_jedem_befehl_und_nach_jedem_move(self):
        for weg in ("verankern", "wiederholen", "umgestellt", "neu"):
            fid = self._lage(weg)
            self.s.befehle.clear()
            self.assertEqual(self.lauf("anker-erneuern", "--ausfuehren", "--freigabe", fid), 0, self.aus)
            schreibend = [i for i, b in enumerate(self.s.befehle) if b.startswith(("APPEND", "UID MOVE"))]
            # Vor dem ersten und nach dem letzten Schreiben wird nur gelesen, die Schlussprüfung danach genügt am Anfang.
            ab, bis = ((schreibend[0] - 2, schreibend[-1] + 10) if schreibend
                       else (len(self.s.befehle) // 2 - 6, len(self.s.befehle) // 2 + 6))
            faelle = [("vor", i) for i in range(ab, bis)] + [("nach", i) for i in schreibend]
            for wann, i in faelle:
                with self.subTest(weg=weg, wann=wann, befehl=i):
                    fid = self._lage(weg)
                    zahl = []

                    def reisst(b, rest, s, name, aktuell):
                        zahl.append(rest)
                        if len(zahl) == i + 1 + (wann == "nach"):
                            raise ConnectionResetError("Abriss")
                    self.s.hook = reisst
                    self.lauf("anker-erneuern", "--ausfuehren", "--freigabe", fid)
                    self.s.hook = None
                    self._heile()


class TestOrdnersuche(MailTestBasis):
    """Freie Ordnerangaben finden Umlaute in beiden Schreibweisen. Gleich heißende Ordner stoppen."""
    NFC, NFD = (unicodedata.normalize(f, "Verträge") for f in ("NFC", "NFD"))

    def ordner(self, *namen, **mehr):
        """Ordner mit je einer behaltenen Mail samt Anhang und One-Click-Abmeldung, UID 90."""
        for i, name in enumerate(namen):
            roh = m.utf7_schreiben(name).decode()
            self.s.ordner[roh] = {"val": 60 + i, "next": 90, "modseq": 1, "attrs": [], "mails": {}, **mehr}
            brief = mail("Shop <news@shop.test>", f"Post {i}", anhang="Test.pdf", extra=Test.OC, dkim_sign=True)
            self.s.neu(roh, brief)
            verlauf = m.lade(self.z / "Verlauf.json", {})
            verlauf[m.instanz_id(name, 60 + i, 90, m.sha(brief))] = {
                "konto_hash": m._konto_hash(), "sha256": m.sha(brief), "ordner": name, "uidvalidity": 60 + i, "uid": 90,
                "entscheidung": "behalten", "status": "bleibt", "art": "info", "anhaenge_status": "offen",
                "von": "Shop <news@shop.test>", "betreff": f"Post {i}"}
            m.schreibe(self.z / "Verlauf.json", verlauf)
        self.sha = m.sha(brief)

    def befehle(self, name):
        return {"lesen": ("lesen", "--ordner", name, "--uid", 90),
                "suchen": ("suchen", "--ordner", name),
                "anhaenge": ("anhaenge", "--ordner", name, "--uid", 90),
                "abmelden": ("abmelden", "--ordner", name, "--uid", 90),
                "korrigieren": ("korrigieren", "--ordner", name, "--uid", 90, "--entscheidung", "behalten",
                                "--art", "vertrag", "--grund", "Test", "--sha256", self.sha)}

    def ohne_netz(self):
        p = mock.patch.object(m, "abmelde_ziel_pruefen", return_value=(None, ["93.184.216.34"]))
        p.start()
        self.addCleanup(p.stop)

    def test_beide_schreibweisen_finden_denselben_ordner(self):
        self.ohne_netz()
        for auf_server in (self.NFC, self.NFD):
            for eingabe in (self.NFC, self.NFD):
                self.start()
                self.ordner(auf_server)
                for befehl, args in self.befehle(eingabe).items():
                    with self.subTest(befehl, server=ascii(auf_server), eingabe=ascii(eingabe)):
                        self.assertEqual(self.lauf(*args), 0, self.aus)
                # Verlauf und Freigabe tragen den Namen des Servers, sonst passen alte Einträge nicht mehr.
                v, = m.lade(self.z / "Verlauf.json", {}).values()
                self.assertEqual((v["ordner"], v["art"]), (auf_server, "vertrag"))
                f, = m.lade(self.z / "Freigaben.json", {}).values()
                self.assertEqual(f["ordner"], auf_server)

    def test_freigabe_gilt_in_beiden_schreibweisen(self):
        self.ohne_netz()
        self.start()
        self.ordner(self.NFD)
        self.assertEqual(self.lauf("abmelden", "--ordner", self.NFC, "--uid", 90), 0, self.aus)
        with mock.patch.object(m, "abmelde_post", return_value=(202, "")) as post:
            self.assertEqual(self.lauf("abmelden", "--ordner", self.NFD, "--uid", 90, "--ausfuehren",
                                       "--freigabe", self.freigabe_id()), 0, self.aus)
        post.assert_called_once()

    def test_zwillinge_stoppen_jeden_befehl_mit_diesem_ordner(self):
        self.ohne_netz()
        self.start()
        self.ordner(self.NFC, self.NFD)
        vorher = (self.z / "Verlauf.json").read_bytes()
        for eingabe in (self.NFC, self.NFD):
            for befehl, args in self.befehle(eingabe).items():
                with self.subTest(befehl, eingabe=ascii(eingabe)):
                    self.s.befehle.clear()
                    self.assertEqual(self.lauf(*args), 1)
                    self.assertIn("2 Ordner heißen „Verträge“", self.aus)
                    self.assertIn("Der Nutzer benennt", self.aus)
                    self.assertIn("Nichts geändert", self.aus)
                    self.assertFalse([b for b in self.s.befehle if b.startswith("UID")])
        self.assertEqual((self.z / "Verlauf.json").read_bytes(), vorher)
        self.assertFalse((self.z / "Freigaben.json").exists())

    def test_zwillinge_sperren_unbeteiligte_befehle_nicht(self):
        self.start()
        self.ordner(self.NFC, self.NFD)
        self.s.neu("INBOX", mail("A <a@x.test>", "x"))
        self.assertEqual(self.lauf("verbindung"), 0, self.aus)
        self.assertEqual(self.aus.count("WARNUNG: 2 Ordner heißen „Verträge“"), 1)
        self.assertEqual(self.lauf("pruefen"), 0, self.aus)
        self.assertEqual(self.lauf("lesen", "--ordner", "INBOX", "--uid", 1), 0, self.aus)
        self.assertEqual(self.lauf("suchen", "--ordner", "INBOX"), 0, self.aus)
        self.assertNotIn("Hinweis", self.aus)
        self.assertEqual(self.lauf("suchen"), 0, self.aus)
        self.assertIn("3 Treffer (vollständig durchsucht)", self.aus)
        self.assertIn("Hinweis: 2 Ordner heißen „Verträge“", self.aus)

    def test_ohne_zwillinge_keine_warnung(self):
        self.start()
        self.ordner(self.NFD, "Verträge 2", "verträge")
        for befehl in ("verbindung", "suchen"):
            self.assertEqual(self.lauf(befehl), 0, self.aus)
            self.assertNotIn("Ordner heißen", self.aus)

    def test_unbekannter_ordner_nennt_aehnlichen_namen(self):
        self.start()
        self.ordner(self.NFD, "Haus", "haus")
        for eingabe, hinweis in (("VERTRÄGE", f"vielleicht „{self.NFD}“"), (" Haus", "„Haus“ oder „haus“"),
                                 ("Garten", "verbindung zeigt alle Ordner"), ("inbox", "vielleicht „INBOX“")):
            with self.subTest(eingabe):
                self.assertEqual(self.lauf("lesen", "--ordner", eingabe, "--uid", 90), 1)
                self.assertIn(f"Ordner „{eingabe}“ gibt es nicht. Nichts geändert.", self.aus)
                self.assertIn(hinweis, self.aus)
        self.assertEqual(self.lauf("suchen", "--ordner", "haus"), 0)  # genau passende Schreibweise ist eindeutig
        self.assertIn("Post 2", self.aus)
        self.assertNotIn("Post 1", self.aus)

    def test_unterordner(self):
        for trenner, name in (('"/"', f"Haus/{self.NFD}"), ('"."', f"Haus.{self.NFD}")):
            with self.subTest(trenner):
                self.start()
                self.s.trenner = trenner
                self.ordner(name)
                for eingabe in (f"Haus/{self.NFC}", name):
                    self.assertEqual(self.lauf("lesen", "--ordner", eingabe, "--uid", 90), 0, self.aus)
                self.ordner(name, name.replace(self.NFD, self.NFC))
                self.assertEqual(self.lauf("lesen", "--ordner", f"Haus/{self.NFC}", "--uid", 90), 1)
                self.assertIn("2 Ordner heißen", self.aus)
                self.assertEqual(self.lauf("verbindung"), 0, self.aus)
                self.assertEqual(self.aus.count("WARNUNG: 2 Ordner heißen „Haus/Verträge“"), 1)
                self.assertEqual(self.aus.count("Ordner heißen"), 1)

    def test_ordner_mit_schraegstrich_im_namen(self):
        self.ohne_netz()
        for eingabe in (f"Haus/{self.NFC}", f"Haus/{self.NFD}"):
            for namen in ((f"Haus.{self.NFD}", f"Haus/{self.NFC}"), (f"Haus/{self.NFD}", f"Haus.{self.NFC}")):
                self.start()
                self.s.trenner = '"."'
                self.ordner(*namen)
                vorher = (self.z / "Verlauf.json").read_bytes()
                for befehl, args in self.befehle(eingabe).items():
                    with self.subTest(befehl, eingabe=ascii(eingabe), namen=ascii(namen)):
                        self.s.befehle.clear()
                        self.assertEqual(self.lauf(*args), 1)
                        self.assertIn("passt auf 2 Ordner: „Haus › Verträge“ und „Haus/Verträge“", self.aus)
                        self.assertFalse([b for b in self.s.befehle if b.startswith(("UID", "EXAMINE", "SELECT"))])
                self.assertEqual((self.z / "Verlauf.json").read_bytes(), vorher)
                self.assertFalse((self.z / "Freigaben.json").exists())
                self.assertEqual(self.lauf("verbindung"), 0, self.aus)
                self.assertEqual(self.aus.count("WARNUNG: „Haus/Verträge“ passt auf 2 Ordner"), 1)
                # Der Unterordner bleibt über den Namen erreichbar, den der Server nennt.
                self.assertEqual(self.lauf("lesen", "--ordner", f"Haus.{self.NFC}", "--uid", 90), 0, self.aus)
                self.assertIn(f"Post {[n[4] for n in namen].index('.')}", self.aus)

    def test_schraegstrich_in_einer_ebene_ist_kein_unterordner(self):
        self.start()
        self.s.trenner = '"."'
        self.ordner(f"Haus.{self.NFD}/Etage")
        self.assertEqual(self.lauf("suchen", "--ordner", f"Haus/{self.NFC}/Etage"), 1)
        self.assertIn(f"Gemeint ist vielleicht „Haus.{self.NFD}/Etage“", self.aus)
        self.assertEqual(self.lauf("suchen", "--ordner", f"Haus.{self.NFC}/Etage"), 0, self.aus)
        self.ordner(f"Haus.{self.NFC}.Etage")
        self.assertEqual(self.lauf("suchen", "--ordner", f"Haus/{self.NFC}/Etage"), 0, self.aus)

    def test_verlauf_passt_auch_nach_dem_wechsel_zum_zielordner(self):
        for eingabe in (self.NFC, self.NFD):
            self.start()
            self.ordner(self.NFD)
            d = self.z.parent / "antwort.json"
            d.write_text(json.dumps({"zielordner": self.NFC}), encoding="utf-8")
            self.assertEqual(self.lauf("einrichten", "--speichern", d), 0, self.aus)
            for befehl in ("anhaenge", "korrigieren", "anhaenge"):
                with self.subTest(befehl, eingabe=ascii(eingabe)):
                    self.assertEqual(self.lauf(*self.befehle(eingabe)[befehl]), 0, self.aus)
            (k, v), = m.lade(self.z / "Verlauf.json", {}).items()  # nicht verdoppelt, weiter unter dem Servernamen
            self.assertEqual((v["ordner"], v["art"]), (self.NFD, "vertrag"))
            self.assertEqual(k, m.instanz_id(self.NFD, v["uidvalidity"], v["uid"], v["sha256"]))

    def stelle_ziel(self, name):
        d = self.z.parent / "antwort.json"
        d.write_text(json.dumps({"zielordner": name}), encoding="utf-8")
        self.assertEqual(self.lauf("einrichten", "--speichern", d), 0, self.aus)

    def eintraege(self):
        return sorted((v["ordner"], v["art"], v["status"]) for v in m.lade(self.z / "Verlauf.json", {}).values())

    def zwilling(self, entschieden, kopie):
        """Entschiedener Ordner, daneben eine gleiche Kopie ohne Entscheidung. Dann heißt nur noch die Kopie so."""
        self.start()
        self.ordner(entschieden)
        original, neu = (m.utf7_schreiben(n).decode() for n in (entschieden, kopie))
        self.s.ordner[neu] = copy.deepcopy(self.s.ordner[original])
        self.s.ordner["Umbenannt"] = self.s.ordner.pop(original)

    def test_verlauf_nur_unter_dem_uebergebenen_namen(self):
        verlauf = {"1": {"ordner": self.NFD, "uidvalidity": 60, "uid": 90, "sha256": "a" * 64}}
        self.assertEqual(m.verlauf_nach_instanz_oder_hash(verlauf, self.NFC, 60, 90, "a" * 64), (None, None))
        self.assertEqual(m.verlauf_nach_instanz_oder_hash(verlauf, self.NFD, 60, 90, "a" * 64)[0], "1")

    def test_umbenannter_zwilling_vererbt_keine_entscheidung(self):
        for entschieden, kopie in ((self.NFD, self.NFC), (self.NFC, self.NFD)):
            for rolle in ("frei", "ziel", "frueher"):
                self.zwilling(entschieden, kopie)
                if rolle != "frei":
                    self.stelle_ziel(self.NFC)
                if rolle == "frueher":
                    self.stelle_ziel("Gefiltert")
                vorher = (self.z / "Verlauf.json").read_bytes()
                for eingabe in (self.NFC, self.NFD):
                    for befehl, text in (("korrigieren", "keine frühere Entscheidung"), ("anhaenge", "nur für entschiedene Mails")):
                        with self.subTest(befehl, kopie=ascii(kopie), eingabe=ascii(eingabe), rolle=rolle):
                            self.assertEqual(self.lauf(*self.befehle(eingabe)[befehl]), 1)
                            self.assertIn(text, self.aus)
                            self.assertEqual((self.z / "Verlauf.json").read_bytes(), vorher)

    def test_rueckholung_der_kopie_laesst_den_fremden_eintrag_stehen(self):
        for entschieden, kopie in ((self.NFD, self.NFC), (self.NFC, self.NFD)):
            with self.subTest(ascii(kopie)):
                self.zwilling(entschieden, kopie)
                self.stelle_ziel(self.NFC)
                self.assertEqual(self.lauf("zurueckholen", "--ordner", self.NFC, "--uid", 90), 0, self.aus)
                self.assertEqual(self.lauf("zurueckholen", "--ordner", self.NFC, "--uid", 90, "--ausfuehren",
                                           "--freigabe", self.freigabe_id()), 0, self.aus)
                self.assertEqual(self.eintraege(), sorted([(entschieden, "info", "bleibt"),
                                                           ("INBOX", "sonstiges", "zurueckgeholt")]))

    def test_sperre_gilt_fuer_den_ordner_nicht_fuer_den_namen(self):
        for gesperrt in (self.NFC, self.NFD):
            self.zwilling(self.NFC, self.NFD)
            verlauf = m.lade(self.z / "Verlauf.json", {})
            (k, v), = verlauf.items()
            verlauf[k.replace(self.NFC, self.NFD)] = {**v, "ordner": self.NFD}
            for v in verlauf.values():
                v["anhaenge_status"] = "gesperrt" if v["ordner"] == gesperrt else "offen"
            m.schreibe(self.z / "Verlauf.json", verlauf)
            self.stelle_ziel(self.NFC)  # Die Kopie im NFD-Ordner heißt jetzt wie der frühere NFC-Ordner.
            for i, args in enumerate((("anhaenge",), ("lesen", "--anhaenge", self.z.parent / "export"))):
                with self.subTest(args[0], gesperrt=ascii(gesperrt)):
                    self.assertEqual(self.lauf(args[0], "--ordner", self.NFC, "--uid", 90, *args[1:]),
                                     int(gesperrt == self.NFD), self.aus)

    def test_korrektur_im_zielordner_bleibt_nach_dem_wechsel_erreichbar(self):
        self.start()
        self.ordner(self.NFD)
        self.stelle_ziel(self.NFC)
        self.assertEqual(self.lauf(*self.befehle(self.NFC)["korrigieren"]), 0, self.aus)
        d = m.lade(self.z / "einstellungen.json", {})
        m.schreibe(self.z / "einstellungen.json", {**d, "zielordner": "Gefiltert", "fruehere_zielordner": []})
        for befehl in ("anhaenge", "korrigieren"):
            self.assertEqual(self.lauf(*self.befehle(self.NFD)[befehl]), 0, self.aus)
        self.assertEqual(self.eintraege(), [(self.NFD, "vertrag", "bleibt")])

    def spam(self):
        """Der Spamordner heißt zerlegt „Verträge“ und enthält eine behaltene Mail."""
        self.start()
        roh = m.utf7_schreiben(self.NFD).decode()
        self.s.ordner[roh] = self.s.ordner.pop("Junk")
        self.s.neu(roh, mail("Amt <post@amt.test>", "Vorgang"))
        self.entscheide("behalten", "vorgang", 0)
        return roh

    def entscheide(self, was, art, code):
        self.assertEqual(self.lauf("pruefen"), 0, self.aus)
        e, = self.liste()
        self.assertEqual(e["ordner"], self.NFD)
        d = self.z.parent / "e.json"
        d.write_text(json.dumps([{"instanz_id": e["instanz_id"], "sha256": e["sha256"], "entscheidung": was, "art": art,
                                  "grund": "Test"}]), encoding="utf-8")
        self.assertEqual(self.lauf("entscheiden", "--datei", d), code, self.aus)

    def test_spamordner_behaelt_seinen_namen_auch_mit_frueherer_rolle(self):
        roh = self.spam()
        d = m.lade(self.z / "einstellungen.json", {})
        m.schreibe(self.z / "einstellungen.json", {**d, "fruehere_zielordner": [self.NFC]})
        self.entscheide("aussortieren", "werbung", 1)
        self.assertIn("bereits mit 'behalten' entschieden", self.aus)
        self.assertEqual(self.lauf("verschieben", "--ausfuehren"), 0, self.aus)
        self.assertEqual((len(self.s.ordner[roh]["mails"]), len(self.eintraege())), (1, 1))
        self.assertEqual(self.lauf("zurueckholen", "--ordner", self.NFC, "--uid", 1), 1)
        self.assertIn("Systemordner", self.aus)

    def test_spamordner_wird_nie_zielordner(self):
        self.spam()
        self.stelle_ziel(self.NFC)
        for befehl in (("zielordner",), ("zielordner", "--anlegen"), ("verbindung",)):
            with self.subTest(befehl):
                self.s.befehle.clear()
                self.assertEqual(self.lauf(*befehl), 1, self.aus)
                self.assertFalse([b for b in self.s.befehle if b.startswith("CREATE")])
        self.assertIn("Systemordner", self.aus)

    def test_alte_pruefliste_nach_korrektur_im_zielordner(self):
        roh = self.spam()
        self.s.ordner[roh]["attrs"] = []
        self.s.ordner["Junk"] = {"val": 40, "next": 1, "modseq": 1, "attrs": [r"\Junk"], "mails": {}}
        self.stelle_ziel(self.NFC)
        h = self.liste()[0]["sha256"]
        self.assertEqual(self.lauf("korrigieren", "--ordner", self.NFC, "--uid", 1, "--entscheidung", "behalten", "--art",
                                   "vorgang", "--grund", "Test", "--sha256", h), 0, self.aus)
        d = self.z.parent / "e.json"
        self.assertEqual(self.lauf("entscheiden", "--datei", d), 0, self.aus)
        self.assertIn("schon genauso entschieden", self.aus)
        self.assertEqual(self.lauf("zurueckholen", "--ordner", self.NFC, "--uid", 1), 0, self.aus)
        self.assertEqual(self.lauf("zurueckholen", "--ordner", self.NFC, "--uid", 1, "--ausfuehren", "--freigabe",
                                   self.freigabe_id()), 0, self.aus)
        alt, = json.loads(d.read_text(encoding="utf-8"))
        d.write_text(json.dumps([{**alt, "entscheidung": "aussortieren", "art": "werbung"}]), encoding="utf-8")
        self.assertEqual(self.lauf("entscheiden", "--datei", d), 1)
        self.assertIn("bereits abgeschlossen", self.aus)
        self.assertEqual(self.eintraege(), [("INBOX", "vorgang", "zurueckgeholt")])

    def test_korrektur_auf_aussortieren_im_zielordner_blockiert_verschieben_nicht(self):
        self.start()
        self.ordner(self.NFD)
        self.stelle_ziel(self.NFC)
        args = [{"behalten": "aussortieren", "vertrag": "werbung"}.get(x, x) for x in self.befehle(self.NFC)["korrigieren"]]
        self.assertEqual(self.lauf(*args), 0, self.aus)
        self.assertEqual(self.lauf("verschieben", "--ausfuehren"), 0, self.aus)
        self.assertIn("Nichts zu verschieben", self.aus)

    def test_verschobene_mail_gehoert_zum_ordner_auf_dem_server(self):
        for abbruch in (None, "move_nach"):
            for tausch in (False, True, None):
                with self.subTest(abbruch, tausch=tausch):
                    self.start()
                    roh, neu = (m.utf7_schreiben(n).decode() for n in (self.NFD, self.NFC))
                    self.s.ordner[roh] = self.s.ordner.pop("Gefiltert")
                    self.stelle_ziel(self.NFC)
                    self.s.neu("INBOX", mail("Shop <a@shop.test>", "Angebot"))
                    self.assertEqual(self.lauf("zielordner"), 0, self.aus)
                    self.assertEqual(self.lauf("pruefen"), 0, self.aus)
                    e, = self.liste()
                    d = self.z.parent / "e.json"
                    d.write_text(json.dumps([{"instanz_id": e["instanz_id"], "sha256": e["sha256"],
                                              "entscheidung": "aussortieren", "art": "werbung", "grund": "x"}]), encoding="utf-8")
                    self.assertEqual(self.lauf("entscheiden", "--datei", d), 0, self.aus)
                    self.s.abbruch_bei = abbruch
                    self.lauf("verschieben", "--ausfuehren")
                    self.s.abbruch_bei = None
                    self.assertEqual(self.lauf("klaeren"), 0, self.aus)
                    v, = m.lade(self.z / "Verlauf.json", {}).values()
                    self.assertEqual((v["ziel_ordner"], v["ziel_ordner_server"]), (self.NFC, self.NFD))
                    if tausch is None:  # Von Release 15 verschoben: Der Servername fehlt im Eintrag.
                        verlauf = m.lade(self.z / "Verlauf.json", {})
                        for alt in verlauf.values():
                            del alt["ziel_ordner_server"]
                        m.schreibe(self.z / "Verlauf.json", verlauf)
                    if tausch:  # Anderer Ordner mit gleich aussehendem Namen, gleicher Kennung und gleicher Mail.
                        self.s.ordner[neu] = copy.deepcopy(self.s.ordner[roh])
                        self.s.ordner["Umbenannt"] = self.s.ordner.pop(roh)
                    uid = v["ziel_uid"]
                    self.assertEqual(self.lauf("zurueckholen", "--uid", uid), 0, self.aus)
                    self.assertEqual(self.lauf("zurueckholen", "--uid", uid, "--ausfuehren", "--freigabe",
                                               self.freigabe_id()), 0, self.aus)
                    self.assertEqual(self.eintraege(), [("INBOX", "sonstiges", "zurueckgeholt"), ("INBOX", "werbung", "verschoben")]
                                     if tausch else [("INBOX", "werbung", "zurueckgeholt")])
                    fertig, = (v for v in m.lade(self.z / "Verlauf.json", {}).values() if v["status"] == "zurueckgeholt")
                    self.assertNotIn("ziel_ordner_server", fertig)
                    self.assertIn(m.instanz_id(self.NFC if tausch else self.NFD, v["ziel_uidvalidity"], uid, v["sha256"]),
                                  fertig["fruehere_instanzen"])

    def test_gesperrte_anhaenge_bleiben_nach_dem_wechsel_zum_zielordner_gesperrt(self):
        self.start()
        self.ordner(self.NFD)
        verlauf = m.lade(self.z / "Verlauf.json", {})
        next(iter(verlauf.values()))["anhaenge_status"] = "gesperrt"
        m.schreibe(self.z / "Verlauf.json", verlauf)
        d = self.z.parent / "antwort.json"
        d.write_text(json.dumps({"zielordner": self.NFC}), encoding="utf-8")
        self.assertEqual(self.lauf("einrichten", "--speichern", d), 0, self.aus)
        for args in (("anhaenge",), ("lesen", "--anhaenge", self.z.parent / "export")):
            self.assertEqual(self.lauf(args[0], "--ordner", self.NFC, "--uid", 90, *args[1:]), 1, self.aus)
            self.assertIn("gesperrt", self.aus)

    def test_sperre_unter_dem_eingestellten_namen_gilt_im_zweifel_weiter(self):
        self.start()
        self.ordner(self.NFD)
        (k, v), = m.lade(self.z / "Verlauf.json", {}).items()
        self.stelle_ziel(self.NFC)
        for status, code in (("gesperrt", 1), ("offen", 0)):
            m.schreibe(self.z / "Verlauf.json", {k.replace(self.NFD, self.NFC): {**v, "ordner": self.NFC, "anhaenge_status": status}})
            self.assertEqual(self.lauf("lesen", "--ordner", self.NFC, "--uid", 90, "--anhaenge", self.z.parent / "export"), code)
            self.assertEqual(self.lauf("anhaenge", "--ordner", self.NFC, "--uid", 90), 1)  # Freigeben kann er nichts.

    # Ein bestätigtes Ziel gehört zum Ordner auf dem Server, nicht zum Namen.
    def ordner_leer(self, name, val=50, uid=90, attrs=()):
        self.s.ordner[m.utf7_schreiben(name).decode()] = {"val": val, "next": uid, "modseq": 1, "attrs": list(attrs), "mails": {}}

    def neue_mail(self, betreff, was, ordner="INBOX", thema=None):
        """Mail ablegen und entscheiden. Liefert die instanz_id."""
        art = "werbung" if was == "aussortieren" else "rechnung"
        roh = mail("Shop <a@shop.test>", betreff)
        self.s.neu(m.utf7_schreiben(ordner).decode(), roh)
        self.assertEqual(self.lauf("pruefen"), 0, self.aus)
        e, = (x for x in self.liste() if x["sha256"] == m.sha(roh))
        d = self.z.parent / "e.json"
        d.write_text(json.dumps([{"instanz_id": e["instanz_id"], "sha256": e["sha256"], "entscheidung": was, "art": art,
                                  "grund": "Test", **({"zielordner": thema} if thema else {})}]), encoding="utf-8")
        self.assertEqual(self.lauf("entscheiden", "--datei", d), 0, self.aus)
        return e["instanz_id"]

    def stelle(self, **werte):
        d = self.z.parent / "antwort.json"
        d.write_text(json.dumps(werte), encoding="utf-8")
        self.assertEqual(self.lauf("einrichten", "--speichern", d), 0, self.aus)

    def inhalt(self, name):
        return len(self.s.ordner[m.utf7_schreiben(name).decode()]["mails"])

    def test_gleich_aussehender_ordner_uebernimmt_kein_bestaetigtes_ziel(self):
        for befehl, was in (("verschieben", "aussortieren"), ("sortieren", "behalten")):
            for alt, neu in ((self.NFC, self.NFD), (self.NFD, self.NFC)):
                for r15 in (False, True):
                    with self.subTest(befehl, alt=ascii(alt), r15=r15):
                        self.start()
                        self.ordner_leer(alt)
                        thema = self.NFC if befehl == "sortieren" else None
                        self.stelle(**({"themenordner": [self.NFC]} if thema else {"zielordner": self.NFC}))
                        self.neue_mail("Eins", was, thema=thema)
                        self.assertEqual(self.lauf(befehl, "--ausfuehren"), 0, self.aus)
                        datei = self.z / ("ThemenKennungen.json" if thema else "Zielordner.json")
                        if r15:  # Stand von Release 15 ohne den Servernamen. Der nächste Lauf trägt ihn nach.
                            d = m.lade(datei, {})
                            del d["server"]
                            m.schreibe(datei, d)
                            self.neue_mail("Nachtrag", was, thema=thema)
                            self.assertEqual(self.lauf(befehl, "--ausfuehren"), 0, self.aus)
                        self.assertEqual(m.lade(datei, {})["server"], {self.NFC: alt} if thema else alt)
                        self.neue_mail("Zwei", was, thema=thema)
                        self.s.ordner["Umbenannt"] = self.s.ordner.pop(m.utf7_schreiben(alt).decode())
                        self.ordner_leer(neu)
                        vorher = datei.read_bytes()
                        self.assertEqual(self.lauf(befehl, "--ausfuehren"), 1, self.aus)
                        self.assertIn("sieht nur gleich aus", self.aus)
                        self.assertIn("nach seinem Ja mit", self.aus)
                        self.assertEqual((self.inhalt(neu), datei.read_bytes()), (0, vorher))
                        if thema:
                            self.assertEqual(self.lauf("themenordner"), 0)
                            self.assertIn("ERSETZT", self.aus)
                            self.assertEqual(self.lauf("themenordner", "--bestaetigen", self.NFC), 0, self.aus)
                        else:
                            self.lauf("verbindung")
                            self.assertIn("WARNUNG: „Verträge“ ist jetzt ein anderer Ordner", self.aus)
                            self.lauf("klaeren", "--anker")
                            self.assertIn("Ziel nicht bestätigt", self.aus)
                            self.assertEqual(self.lauf("zielordner"), 0, self.aus)
                        self.assertEqual(self.lauf(befehl, "--ausfuehren"), 0, self.aus)
                        self.assertEqual(self.inhalt(neu), 1)

    def test_themenordner_bestaetigen_vergisst_die_anderen_nicht(self):
        self.start()
        self.stelle(themenordner=[self.NFC, "Haus"])
        for name in (self.NFC, "Haus"):
            self.neue_mail(name, "behalten", thema=name)
        self.assertEqual(self.lauf("sortieren", "--ausfuehren"), 0, self.aus)
        self.assertEqual(self.lauf("themenordner", "--bestaetigen", "Haus"), 0, self.aus)
        self.assertEqual(m.lade(self.z / "ThemenKennungen.json", {})["server"], {self.NFC: self.NFC, "Haus": "Haus"})

    def test_themenziel_steht_mit_servernamen_im_verlauf(self):
        for abbruch in (None, "move_nach", "spaet"):
            with self.subTest(abbruch):
                self.start()
                self.s.trenner = '"."'
                self.ordner_leer("Haus")
                self.ordner_leer("Haus.Pläne")
                self.stelle(themenordner=["Haus/Pläne"])
                self.neue_mail("Eins", "behalten", thema="Haus/Pläne")
                self.s.abbruch_bei = "move_vor" if abbruch == "spaet" else abbruch
                self.lauf("sortieren", "--ausfuehren")
                self.s.abbruch_bei = None
                self.assertEqual(self.lauf("klaeren"), 0, self.aus)
                if abbruch == "spaet":  # Der Server führt den MOVE erst nach der Klärung aus.
                    self.s.neu(m.utf7_schreiben("Haus.Pläne").decode(), *self.s.ordner["INBOX"]["mails"].popitem()[1][:3])
                    self.assertEqual(self.lauf("sortieren", "--ausfuehren"), 0, self.aus)
                v, = m.lade(self.z / "Verlauf.json", {}).values()
                self.assertEqual((v["status"], v["ziel_ordner"], v["ziel_ordner_server"]),
                                 ("einsortiert", "Haus/Pläne", "Haus.Pläne"))

    # Ein früherer Spamordner hält weder den Lauf noch den Zielwechsel auf.
    def frueherer_spam(self, was, thema=None):
        self.start()
        self.s.ordner["Mappe"] = self.s.ordner.pop("Junk")
        self.stelle(themenordner=["Haus"])
        iid = self.neue_mail("Alt", was, "Mappe", thema)
        self.s.ordner["Mappe"]["attrs"] = []
        self.ordner_leer("Junk", 70, 1, [r"\Junk"])
        return iid

    def test_korrektur_ausserhalb_der_quellen_merkt_nichts_vor(self):
        iid = self.frueherer_spam("behalten")
        for ziel in ("Mappe", "Gefiltert"):
            with self.subTest(ziel):
                if ziel != m.ZIEL:
                    self.stelle(zielordner=ziel)
                h = iid.rsplit("|", 1)[1]
                k = ("korrigieren", "--ordner", "Mappe", "--uid", 1, "--grund", "Test", "--sha256", h)
                self.assertEqual(self.lauf(*k, "--entscheidung", "aussortieren", "--art", "werbung"), 0, self.aus)
                self.assertIn("Nicht vorgemerkt: Die Mail liegt weder im Posteingang noch im aktuellen Spamordner", self.aus)
                v = m.lade(self.z / "Verlauf.json", {})[iid]
                self.assertEqual((v["entscheidung"], v["status"]), ("aussortieren", "uebersprungen"))
                self.assertEqual(self.lauf(*k, "--entscheidung", "behalten", "--art", "vertrag"), 0, self.aus)
                self.assertNotIn("Nicht vorgemerkt", self.aus)
                self.assertNotIn("status_grund", m.lade(self.z / "Verlauf.json", {})[iid])
                self.assertEqual(self.lauf(*k, "--entscheidung", "aussortieren", "--art", "werbung"), 0, self.aus)
        self.stelle(zielordner="Weitere")  # Nichts ist offen, der Wechsel geht sofort.
        self.assertEqual(self.inhalt("Mappe"), 1)

    def test_offene_mail_aus_frueherem_spamordner_haelt_niemanden_auf(self):
        for befehl, was, thema in (("verschieben", "aussortieren", None), ("sortieren", "behalten", "Haus")):
            with self.subTest(befehl):
                iid = self.frueherer_spam(was, thema)
                self.neue_mail("Neu", was, thema=thema)
                self.s.befehle.clear()
                self.assertEqual(self.lauf(befehl, "--ausfuehren"), 0, self.aus)
                self.assertIn("bleibt dort", self.aus)
                self.assertEqual(len([b for b in self.s.befehle if b.startswith("UID MOVE")]), 1)
                self.assertEqual((self.inhalt("Mappe"), self.inhalt("INBOX"), self.inhalt(thema or "Gefiltert")), (1, 0, 1))
                v = m.lade(self.z / "Verlauf.json", {})[iid]
                self.assertEqual((v["status"], "sortierung" in v, "zielordner" in v),
                                 ("bleibt" if thema else "uebersprungen", False, False))
                self.assertEqual(self.lauf(befehl, "--ausfuehren"), 0)
                self.assertNotIn("bleibt dort", self.aus)  # gemeldet wird einmal
                self.stelle(zielordner="Weitere")

    def test_nur_offene_mail_aus_frueherem_spamordner_legt_keinen_themenordner_an(self):
        self.frueherer_spam("behalten", "Haus")
        self.s.befehle.clear()
        self.assertEqual(self.lauf("sortieren", "--ausfuehren"), 0, self.aus)
        self.assertFalse([b for b in self.s.befehle if b.startswith(("CREATE", "UID MOVE"))])

    def test_offene_mail_im_zielordner_sperrt_den_wechsel_nicht(self):
        iid = self.frueherer_spam("aussortieren")
        d = m.lade(self.z / "einstellungen.json", {})
        m.schreibe(self.z / "einstellungen.json", {**d, "zielordner": "Mappe"})
        self.stelle(zielordner="Weitere")
        self.assertEqual(m.lade(self.z / "Verlauf.json", {})[iid]["status"], "offen")
        self.ordner_leer("Weitere")
        self.neue_mail("Neu", "aussortieren")
        self.assertEqual(self.lauf("verschieben", "--ausfuehren"), 0, self.aus)
        self.assertEqual((self.inhalt("Mappe"), self.inhalt("Weitere")), (1, 1))
        self.neue_mail("Offen", "aussortieren")  # Eine echte Vormerkung sperrt weiter.
        d = self.z.parent / "antwort.json"
        d.write_text('{"zielordner": "Gefiltert"}', encoding="utf-8")
        self.assertEqual(self.lauf("einrichten", "--speichern", d), 1)
        self.assertIn("Offene Vormerkungen", self.aus)

    def test_offene_mail_im_zerlegt_gespeicherten_zielordner(self):
        self.start()
        self.ordner(self.NFD)
        verlauf = m.lade(self.z / "Verlauf.json", {})
        for v in verlauf.values():
            v.update(entscheidung="aussortieren", art="werbung", status="offen")
        m.schreibe(self.z / "Verlauf.json", verlauf)
        self.assertEqual(self.lauf("verschieben"), 0)
        self.assertIn("1 Mail würde", self.aus)
        d = m.lade(self.z / "einstellungen.json", {})
        m.schreibe(self.z / "einstellungen.json", {**d, "zielordner": self.NFC})
        for args in (("verschieben",), ("verschieben", "--ausfuehren")):
            self.assertEqual(self.lauf(*args), 0, self.aus)
            self.assertIn("Nichts zu verschieben", self.aus)
        self.stelle(zielordner="Weitere")

    def test_offene_freigabe_im_zielordner_sperrt_den_wechsel_weiter(self):
        self.start()
        self.s.neu("Gefiltert", mail("Shop <a@shop.test>", "Angebot"))
        self.assertEqual(self.lauf("zurueckholen", "--uid", 1), 0, self.aus)
        d = self.z.parent / "antwort.json"
        d.write_text('{"zielordner": "Weitere"}', encoding="utf-8")
        self.assertEqual(self.lauf("einrichten", "--speichern", d), 1)

    def test_abbruch_vor_dem_rollenwechsel_wird_noch_richtig_verbucht(self):
        for befehl, was, thema in (("verschieben", "aussortieren", None), ("sortieren", "behalten", "Haus")):
            for spaet in (False, True):
                with self.subTest(befehl, spaet=spaet):
                    self.start()
                    self.s.ordner["Mappe"] = self.s.ordner.pop("Junk")
                    self.ordner_leer("Haus")
                    self.stelle(themenordner=["Haus"])
                    self.neue_mail("Alt", was, "Mappe", thema)
                    self.s.abbruch_bei = "move_vor"
                    self.lauf(befehl, "--ausfuehren")
                    self.s.abbruch_bei = None
                    self.s.ordner["Mappe"]["attrs"] = []
                    self.ordner_leer("Junk", 70, 1, [r"\Junk"])
                    self.assertEqual(self.lauf(befehl, "--ausfuehren"), 1)
                    self.assertIn("Erst klaeren ausführen", self.aus)
                    self.assertEqual(self.lauf("klaeren"), 0, self.aus)
                    if spaet:
                        self.s.neu(thema or "Gefiltert", *self.s.ordner["Mappe"]["mails"].popitem()[1][:3])
                    self.s.befehle.clear()
                    self.assertEqual(self.lauf(befehl, "--ausfuehren"), 0, self.aus)
                    self.assertFalse([b for b in self.s.befehle if b.startswith("UID MOVE")])
                    v, = m.lade(self.z / "Verlauf.json", {}).values()
                    self.assertNotIn("move_versucht", v)
                    self.assertEqual((v["status"], v.get("ziel_ordner")),
                                     (("einsortiert" if thema else "verschoben"), thema or "Gefiltert") if spaet
                                     else ("bleibt" if thema else "uebersprungen", None))

    def test_ziel_im_verlauf_mit_altem_servernamen_von_release_15(self):
        for name, server, passt in (("Neu", "Gefiltert", True), ("Neu", "Neu", True), (self.NFC, self.NFD, False)):
            v = {"ziel_ordner": name, "ziel_ordner_server": server}
            self.assertEqual(m._ziel_passt(v, name), passt)
        self.assertTrue(m._ziel_passt({"ziel_ordner": "Neu"}, "Neu"))

    def test_abmeldungen_nutzt_die_entscheidung_des_ordners(self):
        self.start()
        self.ordner(self.NFD)
        (k, v), = m.lade(self.z / "Verlauf.json", {}).items()
        self.stelle_ziel(self.NFC)
        for art, stand in (("werbung", "TROTZ ABMELDUNG WERBUNG"), ("rechnung", "ruhig")):
            # Zweiter Eintrag zur selben Mail mit anderer Art: Allein über den Inhalt ist nichts entschieden.
            m.schreibe(self.z / "Verlauf.json", {k: {**v, "art": art}, "INBOX|1|5|" + v["sha256"]: {
                **v, "ordner": "INBOX", "uidvalidity": 1, "uid": 5, "art": "info"}})
            m.schreibe(self.z / "Abmeldungen.json", {"eintraege": [{
                "id": "a1", "name": "Shop", "status": "abgemeldet", "domains": ["shop.test"], "datum": "2020-01-01"}]})
            self.assertEqual(self.lauf("abmeldungen"), 0, self.aus)
            self.assertIn(f"| Shop | 2020-01-01 | {stand} |", self.aus)

    def test_rueckholung_uebernimmt_den_eintrag_unter_dem_servernamen(self):
        for abbruch in (None, "move_nach"):
            with self.subTest(abbruch):
                self.start()
                self.ordner(self.NFD)
                alt, = m.lade(self.z / "Verlauf.json", {})
                d = self.z.parent / "antwort.json"
                d.write_text(json.dumps({"zielordner": self.NFC}), encoding="utf-8")
                self.assertEqual(self.lauf("einrichten", "--speichern", d), 0, self.aus)
                self.assertEqual(self.lauf("zurueckholen", "--ordner", self.NFC, "--uid", 90), 0, self.aus)
                self.s.abbruch_bei = abbruch
                self.lauf("zurueckholen", "--ordner", self.NFC, "--uid", 90, "--ausfuehren", "--freigabe", self.freigabe_id())
                self.s.abbruch_bei = None
                if abbruch:
                    self.assertEqual(self.lauf("klaeren"), 0, self.aus)
                v, = m.lade(self.z / "Verlauf.json", {}).values()  # umgeschrieben, nicht verdoppelt
                self.assertEqual((v["ordner"], v["status"], v["art"]), ("INBOX", "zurueckgeholt", "info"))
                self.assertIn(alt, v["fruehere_instanzen"])

    def test_fehlerhaft_kodierte_namen(self):
        self.start()
        self.ordner(self.NFD, "Mappe")
        self.s.ordner["Vertr&AOR-ge"] = self.s.ordner.pop(m.utf7_schreiben(self.NFD).decode())
        self.assertEqual(self.lauf("lesen", "--ordner", self.NFD, "--uid", 90), 1)
        self.assertIn("fehlerhaft kodiert. Nichts geändert.", self.aus)
        self.assertEqual(self.lauf("lesen", "--ordner", self.NFC, "--uid", 90), 0, self.aus)  # genau wie angezeigt
        self.s.ordner[m.utf7_schreiben(self.NFC).decode()] = copy.deepcopy(self.s.ordner["Mappe"])
        self.assertEqual(self.lauf("lesen", "--ordner", "Mappe", "--uid", 90), 1)
        self.assertIn("beide als „Verträge“ angezeigt", self.aus)
        del self.s.ordner["Vertr&AOR-ge"]
        self.s.ordner["&AA-"] = copy.deepcopy(self.s.ordner["Mappe"])
        self.assertEqual(self.lauf("lesen", "--ordner", "Mappe", "--uid", 90), 1)
        self.assertIn("fehlerhaft kodiert (&AA-)", self.aus)
        self.assertNotIn("technischer Fehler", self.aus)

    def test_hinweise_auf_zwillinge_stimmen_auch_bei_abbruch(self):
        self.start()
        self.ordner(self.NFC, self.NFD, "Mappe")
        self.assertEqual(self.lauf("suchen", "--max", 1), 0, self.aus)
        self.assertIn("Hinweis: 2 Ordner heißen", self.aus)
        self.assertNotIn("Durchsucht sind alle", self.aus)
        self.assertEqual(self.lauf("suchen", "--max", 0), 0, self.aus)
        self.assertIn("Durchsucht sind alle", self.aus)
        self.s.handle_error = lambda *a: None

        def abriss(b, rest, s, name, aktuell):
            if b == "EXAMINE" and "Mappe" in rest:
                raise ConnectionResetError("Abriss")
        self.s.hook = abriss
        self.assertEqual(self.lauf("verbindung"), 1)
        self.assertIn("WARNUNG: 2 Ordner heißen „Verträge“", self.aus)

    def test_abmelden_aus_junk_bleibt_gesperrt(self):
        self.start()
        self.s.ordner["Spam-Verd&AOQ-chtig"] = self.s.ordner.pop("Junk")
        for name in ("junk", "Junk", *(unicodedata.normalize(f, "Spam-Verdächtig") for f in ("NFC", "NFD"))):
            self.assertEqual(self.lauf("abmelden", "--ordner", name, "--uid", 1), 1)
            self.assertIn("aus dem Spamordner (Junk) ist nicht erlaubt", self.aus)

    def _zielordner(self, *namen):
        self.start()
        m.schreibe(self.z / "einstellungen.json", {"konto": "name@example.invalid", "zielordner": self.NFC})
        self.ordner(*namen)

    def lauf(self, *args):
        m.ZIEL, m.TESTORDNER, m.FRUEHERE_ZIEL, m.THEMENORDNER = m.ZIEL_STANDARD, None, (), ()
        return super().lauf(*args)

    def test_zurueckholen_aus_dem_zielordner(self):
        for auf_server in (self.NFC, self.NFD):
            for eingabe in (self.NFC, self.NFD):
                with self.subTest(server=ascii(auf_server), eingabe=ascii(eingabe)):
                    self._zielordner(auf_server)
                    self.assertEqual(self.lauf("zurueckholen", "--ordner", eingabe, "--uid", 90), 0, self.aus)
                    self.assertEqual(self.lauf("zurueckholen", "--ordner", eingabe, "--uid", 90, "--ausfuehren",
                                               "--freigabe", self.freigabe_id()), 0, self.aus)
                    self.assertEqual(len(self.s.ordner["INBOX"]["mails"]), 1)
        self._zielordner(self.NFC, self.NFD)
        self.assertEqual(self.lauf("zurueckholen", "--ordner", self.NFD, "--uid", 90), 1)
        self.assertEqual(self.lauf("zurueckholen", "--ordner", "Haus", "--uid", 90), 1)
        self.assertIn("nur aus dem Zielordner", self.aus)

    def test_abmeldungen_mit_doppeltem_zielordner_ist_unvollstaendig(self):
        for namen, voll in (((self.NFD,), True), ((self.NFC, self.NFD), False)):
            with self.subTest(voll=voll):
                self._zielordner(*namen)
                m.schreibe(self.z / "Abmeldungen.json", {"eintraege": [
                    {"id": "x", "name": "X", "domains": ["x.test"], "status": "abgemeldet",
                     "datum": dt.date.today().isoformat()}]})
                self.lauf("abmeldungen")
                b = m.lade(self.z / "Abmeldebericht.json", {})
                self.assertEqual(b["vollstaendig"], voll, self.aus)
                self.assertEqual("mehrere Ordner mit diesem Namen" in str(b["fehlende_ordner"]), not voll)
                self.assertEqual(b["durchsucht"].get(self.NFC), 1)  # einer wird weiterhin geprüft


class Abbruch(BaseException):
    """Harter Prozessabbruch: Kein except des Programms darf ihn abfangen."""


class TestUmraeumen(MailTestBasis):
    """umraeumen bewegt schon einsortierte und ältere Mails nach Vorschau und Freigabe, zurueckholen bringt sie zurück."""
    setUp, ziel, moves, verlauf = (TestThemenordner.setUp, TestThemenordner.ziel, TestThemenordner.moves, TestThemenordner.verlauf)
    GESENDET = "Sent Messages"

    def lauf(self, *args):
        """Wie im Betrieb: Jeder Aufruf beginnt mit den Vorgaben und liest die Einstellungen neu."""
        m.ZIEL, m.TESTORDNER, m.FRUEHERE_ZIEL, m.THEMENORDNER = m.ZIEL_STANDARD, None, (), ()
        return super().lauf(*args)

    def bereit(self, sortieren="automatisch", *, sent=True, trenner=None, mehr=None, **kw):
        self.start(**kw)
        if trenner:
            self.s.trenner = f'"{trenner}"'
        self.stelle_ein(sortieren=sortieren, **(mehr or {}))
        for name, val in (("Haus", 60), ("Reisen", 61)):
            self.box(name, val)
        self.box(self.GESENDET, 62, attrs=[r"\Sent"] if sent else [])
        self.s.handle_error = lambda *a: None
        self.nr = 0

    def stelle_ein(self, **mehr):
        m.schreibe(self.z / "einstellungen.json", {
            "konto": TEST_EINSTELLUNGEN["konto"], "immer_behalten": ["versicherung"], "themenordner": ["Haus", "Reisen"],
            **mehr})

    def box(self, name, val, attrs=()):
        self.s.ordner[m.utf7_schreiben(name).decode()] = {"val": val, "next": 20, "modseq": 1, "attrs": list(attrs), "mails": {}}

    def mails(self, name):
        return self.s.ordner[m.utf7_schreiben(name).decode()]["mails"]

    def leg(self, name, von="Amt <post@amt.test>", flags=(), **kw):
        self.nr += 1
        return self.s.neu(m.utf7_schreiben(name).decode(), mail(von, f"Vorgang {self.nr}", **kw), flags)

    def einsortiert(self, thema="Haus", art="vorgang"):
        """Eine Mail auf dem gewöhnlichen Weg in den Themenordner. Liefert ihre UID dort."""
        uid = self.leg("INBOX")
        self.assertEqual(self.lauf("pruefen"), 0, self.aus)
        e, = [e for e in self.liste() if e["uid"] == uid]
        self.assertEqual(self.ziel((e, thema), art=art), 0, self.aus)
        self.assertEqual(self.lauf("sortieren", "--ausfuehren"), 0, self.aus)
        return max(self.mails(thema))

    def aussortiert(self):
        uid = self.leg("INBOX")
        self.assertEqual(self.lauf("pruefen"), 0, self.aus)
        e, = [e for e in self.liste() if e["uid"] == uid]
        self.assertEqual(self.ziel((e,), wie="aussortieren", art="werbung"), 0, self.aus)
        self.assertEqual(self.lauf("verschieben", "--ausfuehren"), 0, self.aus)
        return max(self.mails("Gefiltert"))

    def aendernd(self):
        return [b for b in self.s.befehle if b.startswith(("APPEND", "CREATE", "SELECT", "UID MOVE", "UID STORE", "UID COPY",
                                                           "RENAME", "DELETE", "EXPUNGE", "UID EXPUNGE", "CLOSE"))]

    def vorschau(self, ziel, *mails, code=0, gesendete=False, text=""):
        """mails: (Ordner, UID). Die Vorschau darf im Postfach nichts ändern. Liefert die Freigabe-ID."""
        d = self.z.parent / "u.json"
        d.write_text(json.dumps([{"ordner": o, "uid": u} for o, u in mails]), encoding="utf-8")
        self.s.befehle.clear()
        self.assertEqual(self.lauf("umraeumen", "--datei", d, "--ziel", ziel, *(["--gesendete"] if gesendete else [])), code, self.aus)
        self.assertEqual(self.aendernd(), [])
        self.assertIn(text, self.aus)
        return self.freigabe_id() if code == 0 else None

    def aus_fuehren(self, fid, code=0, text=""):
        self.s.befehle.clear()
        self.assertEqual(self.lauf("umraeumen", "--ausfuehren", "--freigabe", fid), code, self.aus)
        self.assertIn(text, self.aus)
        self.assertFalse([b for b in self.aendernd() if not b.startswith(("SELECT", "UID MOVE"))])

    def um(self, ziel, *mails, **kw):
        self.aus_fuehren(self.vorschau(ziel, *mails, **kw))
        return max(self.mails(ziel))

    def zurueck(self, ordner, uid, code=0, text=""):
        self.assertEqual(self.lauf("zurueckholen", "--ordner", ordner, "--uid", uid), 0, self.aus)
        self.assertIn(text, self.aus)
        fid = self.freigabe_id()
        self.assertEqual(self.lauf("zurueckholen", "--ordner", ordner, "--uid", uid, "--ausfuehren", "--freigabe", fid), code, self.aus)

    def eintraege(self):
        return m.lade(self.z / "Verlauf.json", {})

    def lern(self):
        p = self.z / "Lernregeln.json"
        return p.read_bytes() if p.exists() else b""

    def alle(self):
        return [(n, u, x[0]) for n, o in self.s.ordner.items() for u, x in o["mails"].items()]

    def stimmig(self):
        """Jeder Eintrag nennt genau die Stelle, an der seine Mail liegt, und nichts ist mehr offen."""
        for k, v in self.eintraege().items():
            self.assertNotIn("transfer", v)
            self.assertNotIn("umraeumen", v)
            ort = ((v["ziel_ordner"], v["ziel_uidvalidity"], v["ziel_uid"]) if v["status"] in ("einsortiert", "verschoben")
                   else (v["ordner"], v["uidvalidity"], v["uid"]))
            box = self.s.ordner[m.utf7_schreiben(ort[0]).decode()]
            self.assertEqual(box["val"], ort[1], v)
            self.assertEqual(m.sha(box["mails"][ort[2]][0]), m.verlauf_hash(k, v))
        self.assertEqual(self.lauf("update-bereit"), 0, self.aus)
        self.assertEqual(self.lauf("klaeren"), 0, self.aus)

    # 1: Hin und zurück
    def test_einsortierte_mail_hin_und_zurueck(self):
        self.bereit()
        uid = self.einsortiert()
        roh, vorher, lern = self.mails("Haus")[uid][0], self.eintraege(), self.lern()
        neu = self.um("Reisen", ("Haus", uid))
        self.assertEqual(self.moves(), [f'UID MOVE {uid} "Reisen"'])
        self.assertEqual(self.mails("Reisen")[neu][0], roh)
        self.assertEqual(self.mails("Haus"), {})
        v, = self.eintraege().values()
        self.assertEqual((v["status"], v["entscheidung"], v["art"], v["ordner"], v["uid"]), ("umgeraeumt", "behalten", "vorgang", "Reisen", neu))
        self.assertEqual(v["herkunft"], {"ordner": "Haus", "uidvalidity": 60, "uid": uid})
        self.stimmig()
        self.zurueck("Reisen", neu, text="zurück in den Herkunftsordner „Haus“")
        (u, x), = self.mails("Haus").items()
        self.assertEqual(x[0], roh)
        self.stimmig()
        # Der frühere Eintrag gilt wieder, nur mit der neuen UID.
        (k, v), = self.eintraege().items()
        self.assertEqual(list(vorher), [k])
        ohne = ("ziel_uid", "status_grund", "status_utc", "fruehere_instanzen")
        self.assertEqual({n: w for n, w in v.items() if n not in ohne}, {n: w for n, w in vorher[k].items() if n not in ohne})
        self.assertEqual(v["ziel_uid"], u)
        self.assertEqual(self.lern(), lern)

    def test_altbestand_ohne_eintrag(self):
        self.bereit()
        uid = self.leg("Haus")
        roh = self.mails("Haus")[uid][0]
        neu = self.um("Reisen", ("Haus", uid))
        v, = self.eintraege().values()
        self.assertNotIn("entscheidung", v)
        self.assertEqual(self.mails("Reisen")[neu][0], roh)
        self.stimmig()
        self.zurueck("Reisen", neu)
        self.assertEqual([x[0] for x in self.mails("Haus").values()], [roh])
        self.assertEqual(self.eintraege(), {})
        self.assertEqual(self.lern(), b"")

    def test_gesendete_mail_hin_und_zurueck(self):
        self.bereit()
        uid = self.leg(self.GESENDET, von="Ich <ich@absender.test>", auth=None)
        roh = self.mails(self.GESENDET)[uid][0]
        self.vorschau("Gefiltert", (self.GESENDET, uid), code=1, text="nur mit --gesendete")
        neu = self.um("Gefiltert", (self.GESENDET, uid), gesendete=True)
        self.assertEqual(self.mails("Gefiltert")[neu][0], roh)
        self.stimmig()
        self.zurueck("Gefiltert", neu, text="„Sent Messages“")
        self.assertEqual([x[0] for x in self.mails(self.GESENDET).values()], [roh])
        self.assertEqual(self.mails("INBOX"), {})

    def test_aussortierte_mail_und_danach_wie_bisher_in_die_inbox(self):
        self.bereit()
        uid = self.aussortiert()
        neu = self.um("Reisen", ("Gefiltert", uid))
        self.stimmig()
        self.zurueck("Reisen", neu)
        self.stimmig()
        # Jetzt ist es wieder eine gewöhnliche aussortierte Mail.
        uid, = self.mails("Gefiltert")
        self.zurueck("Gefiltert", uid, text="Ziel INBOX")
        self.assertEqual(len(self.mails("INBOX")), 1)
        v, = self.eintraege().values()
        self.assertEqual((v["status"], v["entscheidung"]), ("zurueckgeholt", "behalten"))

    def test_posteingang_als_quelle(self):
        self.bereit()
        entschieden, offen = self.leg("INBOX"), self.leg("INBOX")
        self.assertEqual(self.lauf("pruefen"), 0)
        alt = self.liste()
        self.assertEqual(self.ziel((next(e for e in alt if e["uid"] == entschieden),)), 0)
        self.um("Reisen", ("INBOX", entschieden), ("INBOX", offen))
        self.stimmig()
        # Eine alte Prüfliste entscheidet umgeräumte Mails nicht neu.
        vorher = self.eintraege()
        self.assertEqual(self.ziel(*((e,) for e in alt), wie="aussortieren", art="werbung"), 1)
        self.assertEqual(self.aus.count("umgeräumt"), 2, self.aus)
        self.assertEqual(self.eintraege(), vorher)
        for uid in list(self.mails("Reisen")):
            self.zurueck("Reisen", uid, text="„INBOX“")
        self.stimmig()
        # Die nie entschiedene Mail ist wieder neu, die entschiedene bleibt bekannt.
        self.assertEqual(self.lauf("pruefen"), 0)
        self.assertEqual([e["betreff"] for e in self.liste()], ["Vorgang 2"])

    def test_mehrmals_umgeraeumt_geht_schritt_fuer_schritt_zurueck(self):
        self.bereit()
        self.box("Dritter", 63)
        self.box("Vierter", 64)
        a = self.einsortiert()
        b = self.um("Reisen", ("Haus", a))
        c = self.um("Dritter", ("Reisen", b))
        v, = self.eintraege().values()
        self.assertEqual((v["herkunft"]["ordner"], [h["ordner"] for h in v["fruehere_herkunft"]], v["entscheidung"]),
                         ("Reisen", ["Haus"], "behalten"))
        self.stimmig()
        d = self.um("Vierter", ("Dritter", c))
        self.zurueck("Vierter", d, text="„Dritter“")
        c, = self.mails("Dritter")
        self.stimmig()
        self.zurueck("Dritter", c, text="„Reisen“")
        self.stimmig()
        self.zurueck("Reisen", max(self.mails("Reisen")), text="„Haus“")
        self.stimmig()
        self.assertEqual([v["status"] for v in self.eintraege().values()], ["einsortiert"])
        self.assertEqual(self.lauf("zurueckholen", "--ordner", "Haus", "--uid", max(self.mails("Haus"))), 1)
        self.assertIn("nur aus dem Zielordner", self.aus)

    # 2: geänderter Stand
    def test_kennung_gewechselt_oder_andere_mail(self):
        for was, text in (("quelle", "der Ordner wurde ersetzt (andere Kennung)"), ("ziel", "seit der Vorschau ersetzt (andere Kennung)"),
                          ("andere", "eine andere Mail als in der Vorschau"), ("weg", "liegt keine Mail"),
                          ("quellordner", "der Ordner fehlt oder heißt"), ("zielordner", "aus der Vorschau fehlt oder heißt")):
            with self.subTest(was):
                self.bereit()
                uid = self.leg("Haus")
                fid = self.vorschau("Reisen", ("Haus", uid))
                if was == "quelle":
                    self.s.ordner["Haus"]["val"] = 600
                elif was == "ziel":
                    self.s.ordner["Reisen"]["val"] = 610
                elif was == "andere":
                    self.mails("Haus")[uid][0] = mail("Bank <a@bank.test>", "Etwas anderes")
                elif was == "weg":
                    del self.mails("Haus")[uid]
                elif was == "quellordner":
                    self.s.ordner["Alt"] = self.s.ordner.pop("Haus")
                else:
                    self.s.ordner["Alt"] = self.s.ordner.pop("Reisen")
                alle = self.alle()
                self.aus_fuehren(fid, 1, text)
                self.assertEqual(self.moves(), [])
                self.assertEqual(self.alle(), alle)
                self.assertEqual(self.eintraege(), {})
                # Am Ziel stoppt der ganze Lauf vor der ersten Bewegung, die Freigabe bleibt.
                self.assertEqual(len(m.lade(self.z / "Freigaben.json", {})), int(was in ("ziel", "zielordner")))

    def test_ziel_waehrend_des_laufs_ersetzt(self):
        self.bereit()
        a, b = self.leg("Haus"), self.leg("Haus")
        fid = self.vorschau("Reisen", ("Haus", a), ("Haus", b))

        def ersetzt(b, rest, s, name, aktuell):
            if rest.startswith("UID MOVE"):
                s.nach_move = True
            elif getattr(s, "nach_move", False) and rest.startswith("UID FETCH") and name == "Haus" and s.ordner["Reisen"]["val"] == 61:
                s.ordner["Reisen"]["val"] = 611
        self.s.hook = ersetzt
        self.aus_fuehren(fid, 1, "ersetzt")
        self.assertEqual(len(self.moves()), 1)
        self.assertIn(b, self.mails("Haus"))

    # 3: Fahne und \Deleted
    def test_markiert_vor_oder_nach_der_vorschau(self):
        for flagge, wer in ((r"\Flagged", "Fahne"), (r"\Deleted", "als gelöscht markiert")):
            for wann in ("vor", "nach"):
                with self.subTest(flagge=flagge, wann=wann):
                    self.bereit()
                    uid = self.leg("Haus")
                    if wann == "vor":
                        self.mails("Haus")[uid][1].add(flagge)
                        self.vorschau("Reisen", ("Haus", uid), code=1, text=wer)
                    else:
                        fid = self.vorschau("Reisen", ("Haus", uid))
                        self.mails("Haus")[uid][1].add(flagge)
                        self.aus_fuehren(fid, 1, wer)
                    self.assertEqual(self.moves(), [])
                    self.assertIn(uid, self.mails("Haus"))

    def test_fremde_geloeschte_mail_sperrt_den_ordner(self):
        self.bereit()
        uid, fremd = self.leg("Haus"), self.leg("Haus", flags=[r"\Deleted"])
        self.vorschau("Reisen", ("Haus", uid), code=1, text="als gelöscht markiert")
        self.assertEqual(set(self.mails("Haus")), {uid, fremd})

    def test_fahne_waehrend_des_move_legt_zurueck(self):
        for eintrag in (True, False):
            with self.subTest(eintrag=eintrag):
                self.bereit(kopiere_flags=True)
                uid = self.einsortiert() if eintrag else self.leg("Haus")
                fid = self.vorschau("Reisen", ("Haus", uid))

                def fahne(b, rest, s, name, aktuell):
                    if rest == f'UID MOVE {uid} "Reisen"':
                        aktuell["mails"][uid][1].add(r"\Flagged")
                self.s.hook = fahne
                self.aus_fuehren(fid, 1, "zurückgelegt")
                self.s.hook = None
                self.assertEqual((len(self.mails("Haus")), len(self.mails("Reisen"))), (1, 0))
                self.assertEqual(len(self.eintraege()), int(eintrag))
                self.stimmig()

    def test_fahne_sperrt_das_zurueckholen_nicht(self):
        self.bereit(kopiere_flags=True)
        for quelle in ("Haus", "Gefiltert"):
            with self.subTest(quelle):
                neu = self.um("Reisen", (quelle, self.leg(quelle)))
                self.mails("Reisen")[neu][1].add(r"\Flagged")
                self.zurueck("Reisen", neu)
                self.assertEqual(len(self.mails(quelle)), 1)
                self.assertEqual(self.mails("Reisen"), {})
                self.stimmig()

    # 4: Testmail
    def test_testmail_bleibt_liegen(self):
        self.bereit(move_capability=False)
        self.assertEqual(self.lauf("move-test", "--ausfuehren"), 0, self.aus)
        self.assertEqual(self.lauf("zielordner"), 0, self.aus)
        uid, = self.mails("Gefiltert")
        roh = self.mails("Gefiltert")[uid][0]
        self.vorschau("Reisen", ("Gefiltert", uid), code=1, text="Testmail")
        frueher = m._testmail("ab" * 24, "Tue, 01 Dec 2026 10:00:00 +0000")
        veraendert = roh.replace(b"IMAP MOVE test.", b"IMAP MOVE test. ")
        for text in (roh, roh + b"\r\n", frueher, frueher + b"\r\n", veraendert):
            for ordner in ("Haus", "INBOX", self.GESENDET):
                with self.subTest(ordner=ordner, laenge=len(text)):
                    uid = self.s.neu(ordner, text)
                    self.vorschau("Reisen", (ordner, uid), code=1, gesendete=True, text="Testmail")
        # Eine Antwort auf die Testmail ist eine gewöhnliche Mail.
        self.um("Reisen", ("Haus", self.leg("Haus")))
        self.assertEqual(len(self.mails("Reisen")), 1)

    def test_testmail_nach_abgebrochener_anker_erneuerung(self):
        self.bereit(move_capability=False)
        self.assertEqual(self.lauf("move-test", "--ausfuehren"), 0, self.aus)
        self.s.ordner["INBOX"]["val"] = 4711
        self.assertEqual(self.lauf("anker-erneuern"), 0, self.aus)
        fid = self.freigabe_id()
        self.s.abbruch_bei = "move_nach"
        self.assertEqual(self.lauf("anker-erneuern", "--ausfuehren", "--freigabe", fid), 1)
        uid, = self.mails("INBOX")
        self.vorschau("Reisen", ("INBOX", uid), code=1, text="Testmail")

    def test_testmail_allein_am_gemerkten_ort_erkannt(self):
        self.bereit(move_capability=False)
        self.assertEqual(self.lauf("move-test", "--ausfuehren"), 0, self.aus)
        uid, = self.mails("Gefiltert")
        self.mails("Gefiltert")[uid][0] = mail("Amt <post@amt.test>", "Ganz anders")
        self.vorschau("Reisen", ("Gefiltert", uid), code=1, text="Testmail")

    def test_nachweis_ungueltig_sperrt_die_ausfuehrung(self):
        self.bereit(move_capability=False)
        self.assertEqual(self.lauf("move-test", "--ausfuehren"), 0, self.aus)
        uid = self.leg("Haus")
        fid = self.vorschau("Reisen", ("Haus", uid))
        self.s.ordner["INBOX"]["val"] = 4711
        self.aus_fuehren(fid, 1, "UIDVALIDITY des Posteingangs")
        self.assertIn(uid, self.mails("Haus"))
        self.assertIn(fid, m.lade(self.z / "Freigaben.json", {}))

    # 5: Schutzregel
    def test_schutzregel_vor_dem_zielordner(self):
        faelle = [("Haus", dict(auth="dmarc=fail"), "auffällig"), ("Haus", dict(von="V <a@versicherung.test>"), "immer behalten"),
                  ("Haus", dict(auth=None), "auffällig")]
        for frueher in (False, True):
            for schalter in (False, True):
                for ordner, kw, text in faelle:
                    with self.subTest(frueher=frueher, schalter=schalter, text=text):
                        self.bereit(mehr={"fruehere_zielordner": ["Alt"]} if frueher else None)
                        self.box("Alt", 64)
                        uid = self.leg(ordner, **kw)
                        self.vorschau("Alt" if frueher else "Gefiltert", (ordner, uid), code=1, gesendete=schalter, text=text)
                        self.um("Reisen", (ordner, uid))  # andere Ordner brauchen keine Echtheitsprüfung

    def test_ausnahme_braucht_merkmal_und_schalter(self):
        for sent in (True, False):
            with self.subTest(sent=sent):
                self.bereit(sent=sent)
                uid = self.leg(self.GESENDET, von="Ich <ich@absender.test>", auth=None)
                self.vorschau("Reisen", (self.GESENDET, uid), code=1, text="nur mit --gesendete")
                if sent:
                    self.um("Gefiltert", (self.GESENDET, uid), gesendete=True)
                else:
                    self.vorschau("Gefiltert", (self.GESENDET, uid), code=1, gesendete=True, text="auffällig")
                    self.um("Reisen", (self.GESENDET, uid), gesendete=True)

    def test_unterordner_von_gesendet_bekommt_keine_ausnahme(self):
        self.bereit()
        self.box(self.GESENDET + "/2025", 65)
        uid = self.leg(self.GESENDET + "/2025", auth=None)
        self.vorschau("Reisen", (self.GESENDET + "/2025", uid), code=1, text="nur mit --gesendete")
        self.vorschau("Gefiltert", (self.GESENDET + "/2025", uid), code=1, gesendete=True, text="auffällig")

    def test_merkmal_faellt_nach_der_vorschau_weg(self):
        self.bereit()
        uid = self.leg(self.GESENDET, auth=None)
        fid = self.vorschau("Gefiltert", (self.GESENDET, uid), gesendete=True)
        self.s.ordner[self.GESENDET]["attrs"] = []
        self.aus_fuehren(fid, 1, "auffällig")
        self.assertEqual(self.moves(), [])

    def test_verschiebe_ist_ohne_angabe_streng(self):
        """Die gemeinsame Routine prüft selbst, unabhängig von der Prüfung davor."""
        for kw, soll in (({}, "fehler"), ({"ohne_echtheit": True}, "verschoben"), ({"rueckweg": True}, "fehler")):
            for ziel in ("Gefiltert", "Alt"):
                with self.subTest(ziel=ziel, **kw):
                    self.bereit(mehr={"fruehere_zielordner": ["Alt"]})
                    self.box("Alt", 64)
                    uid = self.leg(self.GESENDET, auth=None)
                    self.lauf("verbindung")
                    with m.sitzung(self.z) as c:
                        o = m.ordnerliste(c)
                        erg = m.verschiebe(c, o, self.GESENDET, ziel, uid, 62, m.sha(self.mails(self.GESENDET)[uid][0]), **kw)
                    self.assertEqual(erg[0], soll, erg)

    def test_zurueck_in_den_zielordner_unter_der_schutzregel(self):
        self.bereit()
        uid = self.leg("Gefiltert", auth="dmarc=fail")  # vom Nutzer selbst dort abgelegt
        neu = self.um("Reisen", ("Gefiltert", uid))
        self.zurueck("Reisen", neu, code=1)
        self.assertIn("Schutzregel", self.aus)
        self.assertIn("liegt unverändert in „Reisen“", self.aus)
        self.stimmig()

    # 6: gesperrte Ziele und Quellen
    def test_gesperrte_ziele(self):
        self.bereit()
        for name, attr in (("Archive", r"\Archive"), ("Wolke", r"\Archive"), ("Alles", r"\All"), ("Zugangsdaten", ""), ("Haus/zugangsdaten", ""),
                           ("Deleted Messages/Alt", ""), ("Junk/Alt", ""), ("Wolke/2024", ""), ("Nur Ebene", r"\Noselect"), ("Verschwunden", r"\NonExistent"),
                           (self.GESENDET + "/2025", ""), ("Müll", r"\Trash"), ("Müll/Alt", ""), ("Notes", "")):
            self.box(name, 70, attrs=[attr] if attr else [])
        uid = self.leg("Haus")
        for name in [n for n in map(lambda n: m.utf7_lesen(n.encode()), self.s.ordner) if n not in ("Haus", "Reisen", "Gefiltert")]:
            for form in ("NFC", "NFD"):
                with self.subTest(ziel=name, form=form):
                    self.vorschau(unicodedata.normalize(form, name), ("Haus", uid), code=1, gesendete=True, text="GESTOPPT")
                    self.assertNotIn("technischer Fehler", self.aus)
        self.assertEqual(m.lade(self.z / "Freigaben.json", {}), {})
        for name in ("Nur Ebene", "Verschwunden"):
            self.vorschau(name, ("Haus", uid), code=1, text="nur Unterordner")

    def test_gesperrte_ziele_ohne_merkmale(self):
        self.bereit()
        for x in self.s.ordner.values():
            x["attrs"] = []
        uid = self.leg("Haus")
        for name in ("Deleted Messages", "Junk", "Entwürfe", self.GESENDET, "INBOX"):
            with self.subTest(name):
                self.vorschau(name, ("Haus", uid), code=1, gesendete=True, text="kein Ziel")

    def test_gesperrte_quellen(self):
        self.bereit()
        for name, attr in (("Zugangsdaten", ""), ("Haus/Zugangsdaten", ""), ("Alles", r"\All"), ("Müll", r"\Trash"), ("Müll/Alt", ""),
                           ("Deleted Messages/Alt", ""), ("Junk/Alt", "")):
            self.box(name, 70, attrs=[attr] if attr else [])
        for attrs in (True, False):
            for name in ("Deleted Messages", "Junk", "Entwürfe", "Zugangsdaten", "Haus/Zugangsdaten", "Junk/Alt", "Deleted Messages/Alt",
                         *(("Alles", "Müll", "Müll/Alt") if attrs else ())):
                with self.subTest(name, attrs=attrs):
                    uid = self.leg(name)
                    self.vorschau("Reisen", (unicodedata.normalize("NFD", name), uid), code=1, gesendete=True, text="keine Quelle")
            for x in self.s.ordner.values():
                x["attrs"] = []

    def test_quelle_wird_nach_der_vorschau_systemordner(self):
        self.bereit()
        uid = self.leg("Haus")
        fid = self.vorschau("Reisen", ("Haus", uid))
        self.s.ordner["Haus"]["attrs"] = [r"\Trash"]
        self.aus_fuehren(fid, 1, "Papierkorb")
        self.assertEqual(self.moves(), [])

    def test_umlaute_unterordner_und_trennzeichen(self):
        for form in ("NFC", "NFD"):
            for trenner in "/.":
                with self.subTest(form=form, trenner=trenner):
                    quelle, ziel = "Verträge/Büro", "Übergabe/Gerät"
                    self.bereit(trenner=trenner, mehr={"themenordner": [quelle]})
                    server = [unicodedata.normalize(form, n).replace("/", trenner) for n in (quelle, ziel)]
                    for i, n in enumerate(("Verträge", "Übergabe")):
                        self.box(unicodedata.normalize(form, n), 80 + i)
                    for i, n in enumerate(server):
                        self.box(n, 90 + i)
                    uid = self.leg("INBOX")
                    self.assertEqual(self.lauf("pruefen"), 0)
                    self.assertEqual(self.ziel((self.liste()[0], quelle)), 0, self.aus)
                    self.assertEqual(self.lauf("sortieren", "--ausfuehren"), 0, self.aus)
                    uid, = self.mails(server[0])
                    anders = unicodedata.normalize("NFD" if form == "NFC" else "NFC", quelle)
                    fid = self.vorschau(ziel, (anders, uid))
                    self.aus_fuehren(fid)
                    v, = self.eintraege().values()
                    self.assertEqual((v["ordner"], v["herkunft"]["ordner"], v["entscheidung"]), (server[1], server[0], "behalten"))
                    self.zurueck(ziel, max(self.mails(server[1])))
                    v, = self.eintraege().values()
                    self.assertEqual((v["status"], v["ziel_uid"]), ("einsortiert", max(self.mails(server[0]))))

    def test_zielordner_mit_zerlegtem_umlaut(self):
        nfd = unicodedata.normalize("NFD", "Prüfen")
        self.bereit(mehr={"zielordner": "Prüfen"})
        self.box(nfd, 88)
        self.assertEqual(self.lauf("zielordner"), 0, self.aus)
        uid = self.leg("Haus")
        self.aus_fuehren(self.vorschau("Prüfen", ("Haus", uid)))
        v, = self.eintraege().values()
        self.assertEqual(v["ordner"], nfd)
        self.stimmig()
        self.zurueck("Prüfen", max(self.mails(nfd)), text="„Haus“")
        self.aus_fuehren(self.vorschau("Reisen", ("Haus", max(self.mails("Haus")))))
        uid = self.leg(nfd)
        self.aus_fuehren(self.vorschau("Reisen", (nfd, uid)))
        self.zurueck("Reisen", max(self.mails("Reisen")), text="„Prüfen“")
        self.assertEqual(len(self.mails(nfd)), 1)

    def test_gleich_heissende_ordner_stoppen(self):
        self.bereit()
        for i, form in enumerate(("NFC", "NFD")):
            self.box(unicodedata.normalize(form, "Verträge"), 90 + i)
        a, b = self.leg("Haus"), self.leg("Verträge")
        self.vorschau("Verträge", ("Haus", a), code=1, text="2 Ordner heißen")
        self.vorschau("Reisen", ("Verträge", b), code=1, text="2 Ordner heißen")

    def test_zwilling_des_ziels_entsteht_nach_der_vorschau(self):
        self.bereit()
        nfc, nfd = (unicodedata.normalize(f, "Verträge") for f in ("NFC", "NFD"))
        self.stelle_ein(sortieren="automatisch", zielordner="Verträge")  # Dann heißen beide in der Liste gleich.
        for tausch in (False, True):
            with self.subTest(tausch=tausch):
                self.box(nfc, 90)
                self.s.ordner.pop(m.utf7_schreiben(nfd).decode(), None)
                uid = self.leg("Haus")
                fid = self.vorschau("Verträge", ("Haus", uid))
                self.box(nfd, 90)
                if tausch:
                    self.s.ordner.pop(m.utf7_schreiben(nfc).decode())
                self.aus_fuehren(fid, 1, "heißt auf dem Server jetzt anders" if tausch else "GESTOPPT")
                self.assertEqual(self.moves(), [])

    def test_fehlendes_ziel_wird_nicht_angelegt(self):
        self.bereit(mehr={"themenordner": ["Haus", "Neu"]})
        uid = self.leg("Haus")
        for name in ("Neu", "Haus/Neu", "haus"):
            self.vorschau(name, ("Haus", uid), code=1, text="umraeumen legt keinen Ordner an")

    def test_ersetzter_themen_oder_zielordner(self):
        for ordner, handgriff in (("Reisen", "themenordner --bestaetigen"), ("Gefiltert", "zielordner bestätigen")):
            for wann in ("vor", "nach"):
                with self.subTest(ordner, wann=wann):
                    self.bereit()
                    if ordner == "Reisen":
                        self.einsortiert("Reisen")
                    else:
                        self.assertEqual(self.lauf("zielordner"), 0)
                    uid = self.leg("Haus")
                    fid = self.vorschau(ordner, ("Haus", uid)) if wann == "nach" else None
                    self.s.ordner[ordner]["val"] = 777
                    if fid:
                        self.aus_fuehren(fid, 1, "ersetzt")
                    else:
                        self.vorschau(ordner, ("Haus", uid), code=1, text=handgriff)
                    self.assertEqual(self.moves(), [])

    # Eingabe und Freigabe
    def test_eingabe_alles_oder_nichts(self):
        self.bereit()
        uid = self.leg("Haus")
        d = self.z.parent / "u.json"
        for text in ("{}", "[]", '[{"ordner":"Haus"}]', '[{"ordner":"Haus","uid":"20"}]', '[{"ordner":"Haus","uid":true}]',
                     '[{"ordner":"Haus","uid":0}]', '[{"ordner":7,"uid":20}]', '[{"ordner":"Haus","uid":20,"ziel":"Reisen"}]', "[7]", "kaputt",
                     '[{"ordner":"Haus","uid":20,"uid":21}]', '[{"ordner":"Haus","uid":20},{"ordner":"Haus","uid":20}]',
                     '[{"ordner":"Haus","uid":20},{"ordner":"Fehlt","uid":20}]', '[{"ordner":"Haus","uid":20},{"ordner":"Junk","uid":1}]'):
            with self.subTest(text):
                d.write_text(text, encoding="utf-8")
                self.assertEqual(self.lauf("umraeumen", "--datei", d, "--ziel", "Reisen"), 1, self.aus)
                self.assertNotIn("technischer Fehler", self.aus)
                self.assertEqual(m.lade(self.z / "Freigaben.json", {}), {})
        d.write_bytes(b"\xff\xfe")
        self.assertEqual(self.lauf("umraeumen", "--datei", d, "--ziel", "Reisen"), 1)
        self.assertIn("kein gültiges JSON", self.aus)
        self.assertEqual(self.lauf("umraeumen", "--datei", d.with_name("fehlt.json"), "--ziel", "Reisen"), 1)
        self.assertIn("nicht lesbar", self.aus)
        d.write_text(json.dumps([{"ordner": "Haus", "uid": uid}]), encoding="utf-8")
        for args in (["--ziel", "Reisen"], ["--ordner", "Haus", "--ziel", "Reisen"], ["--uid", uid, "--ziel", "Reisen"],
                     ["--ordner", "Haus", "--uid", uid], ["--datei", d, "--ordner", "Haus", "--uid", uid, "--ziel", "Reisen"],
                     ["--datei", d, "--ziel", "Reisen", "--freigabe", "ab"], ["--ausfuehren"], ["--ordner", "Haus", "--uid", -1, "--ziel", "Reisen"]):
            with self.subTest(args):
                self.assertEqual(self.lauf("umraeumen", *args), 1, self.aus)
                self.assertNotIn("technischer Fehler", self.aus)
        self.assertEqual(self.lauf("umraeumen", "--ordner", "Haus", "--uid", uid, "--ziel", "Reisen"), 0, self.aus)
        fid = self.freigabe_id()
        for args in (["--ziel", "Reisen"], ["--gesendete"], ["--datei", d], ["--ordner", "Haus"], ["--uid", uid]):
            self.assertEqual(self.lauf("umraeumen", "--ausfuehren", "--freigabe", fid, *args), 1)
            self.assertIn("nimmt nur --freigabe", self.aus)
        self.aus_fuehren(fid)

    def test_freigabe_gilt_einmal_und_nur_fuer_ihr_konto(self):
        self.bereit()
        a, b = self.leg("Haus"), self.leg("Haus")
        self.aus_fuehren("ab" * 16, 1, "gibt es für umraeumen nicht")
        fid = self.vorschau("Reisen", ("Haus", a))
        reg = m.lade(self.z / "Freigaben.json", {})
        for aendern in ({"konto": "x@example.invalid"}, {"mails": []}, {"mails": [{}]}, {"status": "in_arbeit"}, {"gesendete": "ja"},
                        {"ziel_uidvalidity": 0}, {"aktion": "retten"}):
            m.schreibe(self.z / "Freigaben.json", {fid: {**reg[fid], **aendern}})
            self.assertEqual(self.lauf("umraeumen", "--ausfuehren", "--freigabe", fid), 1, aendern)
            self.assertNotIn("technischer Fehler", self.aus)
        m.schreibe(self.z / "Freigaben.json", reg)
        # Eine zweite Vorschau derselben Mail ersetzt die erste, eine für andere Mails nicht.
        andere, zweite = self.vorschau("Reisen", ("Haus", b)), self.vorschau("Reisen", ("Haus", a))
        self.assertEqual(set(m.lade(self.z / "Freigaben.json", {})), {andere, zweite})
        self.aus_fuehren(fid, 1)
        self.aus_fuehren(zweite)
        self.aus_fuehren(zweite, 1, "schon verwendet")
        self.assertEqual(self.lauf("freigabe-verwerfen", "--freigabe", andere), 0, self.aus)
        self.aus_fuehren(andere, 1)
        self.assertEqual(self.lauf("zurueckholen", "--ordner", "Reisen", "--uid", max(self.mails("Reisen"))), 0)
        self.aus_fuehren(self.freigabe_id(), 1, "gibt es für umraeumen nicht")

    def test_offene_vorschau_sperrt_den_zielwechsel_aber_kein_update(self):
        self.bereit()
        self.vorschau("Reisen", ("Haus", self.leg("Haus")))
        self.assertEqual(self.lauf("update-bereit"), 0, self.aus)
        d = self.z.parent / "a.json"
        d.write_text(json.dumps({"zielordner": "Anders"}), encoding="utf-8")
        self.assertEqual(self.lauf("einrichten", "--speichern", d), 1, self.aus)

    # Übersprungen
    def test_vorgemerkt_anhang_offen_und_schon_da(self):
        self.bereit()
        a, b, c = self.leg("INBOX"), self.leg("INBOX"), self.leg("INBOX", anhang="Test.pdf")
        self.assertEqual(self.lauf("pruefen"), 0)
        e = {x["uid"]: x for x in self.liste()}
        self.assertEqual(self.ziel((e[a], "Haus"), (e[c],)), 0, self.aus)
        self.assertEqual(self.ziel((e[b],), wie="aussortieren", art="werbung"), 0, self.aus)
        self.vorschau("Reisen", ("INBOX", a), ("INBOX", b), ("INBOX", c), ("INBOX", 99), code=1, text="keine Freigabe")
        self.assertEqual([self.aus.count(x) for x in ("noch vorgemerkt", "Anhänge noch offen", "liegt keine Mail")], [2, 1, 1])
        uid = self.leg("Reisen")
        self.vorschau("Reisen", ("Reisen", uid), code=1, text="liegt schon dort")

    def test_gleicher_inhalt(self):
        self.bereit()
        a, b = self.leg("Haus"), self.leg("Haus")
        self.s.neu("Reisen", self.mails("Haus")[a][0])
        self.vorschau("Reisen", ("Haus", a), ("Haus", b), text="der gleiche Inhalt liegt schon im Ziel")
        self.aus_fuehren(self.freigabe_id())
        self.assertEqual(list(self.mails("Haus")), [a])
        # Zwei gleiche in einer Auswahl, und eine Kopie, die erst nach der Vorschau ins Ziel kommt.
        c, d = self.s.neu("Haus", mail("Amt <a@amt.test>", "Zwei")), self.leg("Haus")
        e = self.s.neu("INBOX", self.mails("Haus")[c][0])
        fid = self.vorschau("Reisen", ("Haus", c), ("INBOX", e), ("Haus", d), text="schon weiter oben")
        self.s.neu("Reisen", self.mails("Haus")[d][0])
        self.aus_fuehren(fid, 1, "liegt schon im Ziel")
        self.assertEqual(set(self.mails("Haus")), {a, d})
        # Nennt der Server eine Größe nicht, ist nichts sicher.
        f, g = self.leg("Haus"), self.leg("Reisen")
        self.s.ohne_groesse = (g,)
        self.vorschau("Reisen", ("Haus", f), code=1, text="nicht sicher feststellen")

    def test_nicht_lesbare_mail(self):
        self.bereit()
        uid = self.s.neu("Haus", b"From: A <a@amt.test>\r\nSubject: Tief\r\n" + b"Content-Type: multipart/mixed; boundary=B\r\n\r\n"
                         + b"--B\r\nContent-Type: text/plain\r\n\r\nx\r\n" * (m.MAX_TEILE + 5) + b"--B--\r\n")
        self.vorschau("Reisen", ("Haus", uid), code=1, text="nicht lesbar")

    def test_anmeldecode_bleibt_maskiert(self):
        self.bereit()
        uid = self.s.neu("Haus", mail("Bank <a@bank.test>", "Ihr Code lautet 482913"))
        self.vorschau("Reisen", ("Haus", uid))
        self.assertNotIn("482913", self.aus)
        self.aus_fuehren(self.freigabe_id())
        self.assertNotIn("482913", self.aus + (self.z / "Verlauf.json").read_text(encoding="utf-8"))
        uid = self.einsortiert(art="code")
        self.vorschau("Reisen", ("Haus", uid), text="Betreff ausgeblendet")

    # 7: Höchstgrenze und Einstellungen
    def test_hoechstgrenze(self):
        for vorher, geht in ((5, 15), (6, 14), (20, 0)):
            with self.subTest(vorher=vorher):
                self.bereit()
                m.schreibe(self.z / "Lauf.json", {"bewegt": vorher})
                posten = [("Haus", self.leg("Haus")) for _ in range(15)]
                fid = self.vorschau("Reisen", *posten)
                self.assertEqual("Bewegungen frei" in self.aus, geht < 15)
                self.aus_fuehren(fid)
                self.assertEqual(len(self.mails("Reisen")), geht)
                self.assertEqual("1 Mail(s) nicht mehr bearbeitet" in self.aus, geht == 14, self.aus)
                self.assertEqual(m.lade(self.z / "Lauf.json", {})["bewegt"], vorher + geht)
                # Ohne eine einzige Bewegung bleibt die Freigabe gültig.
                self.assertEqual(fid in m.lade(self.z / "Freigaben.json", {}), geht == 0)
                if not geht:
                    self.assertEqual(self.lauf("pruefen"), 0)
                    self.aus_fuehren(fid)
                    self.assertEqual(len(self.mails("Reisen")), 15)

    def test_hoechstgrenze_gemeinsam_mit_verschieben_und_sortieren(self):
        self.bereit()
        with mock.patch.object(m, "MAX_VERSCHIEBEN", 3):
            a, b, c = (self.leg("INBOX") for _ in range(3))
            self.assertEqual(self.lauf("pruefen"), 0)
            e = {x["uid"]: x for x in self.liste()}
            self.ziel((e[a], "Haus"), (e[c], "Haus"))
            self.ziel((e[b],), wie="aussortieren", art="werbung")
            self.assertEqual(self.lauf("verschieben", "--ausfuehren"), 0, self.aus)
            x, y = self.leg("Haus"), self.leg("Haus")
            self.aus_fuehren(self.vorschau("Reisen", ("Haus", x)))
            self.assertEqual(self.lauf("sortieren", "--ausfuehren"), 0, self.aus)
            self.assertIn("1 weitere folgen", self.aus)
            self.aus_fuehren(self.vorschau("Reisen", ("Haus", y)), text="Höchstgrenze")
            self.assertIn(y, self.mails("Haus"))

    def test_einstellung_sortieren(self):
        for modus, code in (("aus", 1), ("vorschlagen", 0), ("automatisch", 0)):
            with self.subTest(modus):
                self.bereit(modus)
                fid = self.vorschau("Reisen", ("Haus", self.leg("Haus")))
                self.assertEqual("gesperrt" in self.aus, modus == "aus")
                self.aus_fuehren(fid, code)
                self.assertEqual(len(self.moves()), 1 - code)
                self.assertEqual(fid in m.lade(self.z / "Freigaben.json", {}), modus == "aus")

    def test_andere_befehle_an_umgeraeumten_mails(self):
        self.bereit()
        neu = self.um("Reisen", ("Haus", self.einsortiert()))
        (k, v), = self.eintraege().items()
        vorher = self.eintraege()
        self.assertEqual(self.lauf("korrigieren", "--ordner", "Reisen", "--uid", neu, "--entscheidung", "aussortieren", "--art", "werbung",
                                   "--grund", "x", "--sha256", v["sha256"]), 1)
        self.assertIn("wurde umgeräumt", self.aus)
        (self.z / "v.json").write_text(json.dumps([{"instanz_id": k, "zielordner": "Haus"}]), encoding="utf-8")
        self.assertEqual(self.lauf("vormerken", "--datei", self.z / "v.json"), 1)
        for befehl in ("sortieren", "verschieben"):
            self.assertEqual(self.lauf(befehl, "--ausfuehren"), 0, self.aus)
        self.assertEqual(self.eintraege(), vorher)

    # 8 und 9: Störungen. Danach führen nur Anweisungen des Programms weiter.
    def heile(self, roh, quelle, ziel):
        """klaeren, bis nichts mehr offen ist. Danach liegt die Mail genau einmal da, und der Verlauf stimmt."""
        v = [v for v in self.eintraege().values() if "transfer" in v]
        if v:
            for befehl in (("verschieben", "--ausfuehren"), ("sortieren", "--ausfuehren"), ("retten", "--uid", 1), ("anker-erneuern",),
                           ("zurueckholen", "--ordner", "Reisen", "--uid", 1), ("umraeumen", "--ordner", "Haus", "--uid", 1, "--ziel", "Reisen"),
                           ("update-bereit",)):
                rc = self.lauf(*befehl)
                self.assertTrue(rc == 1 or "Nichts" in self.aus, (befehl, self.aus))
        if self.lauf("klaeren") != 0:
            vorgang = re.search(r"Vorgang: (.+)", self.aus)[1]
            als = re.search(r"--als (\S+?)[|.]", self.aus)[1]
            self.assertEqual(self.lauf("klaeren", "--vorgang", vorgang, "--als", als), 0, self.aus)
        orte = [n for n, _, x in self.alle() if x == roh]
        self.assertEqual(len(orte), 1, orte)
        self.assertIn(orte[0], (quelle, ziel))
        self.stimmig()
        return orte[0]

    def lage(self, aktion, eintrag):
        """(Mail, Quelle, Ziel, Befehl zum Ausführen) kurz vor der Ausführung."""
        self.bereit()
        uid = self.einsortiert() if eintrag else self.leg("Haus")
        roh = self.mails("Haus")[uid][0]
        if aktion == "umraeumen":
            fid = self.vorschau("Reisen", ("Haus", uid))
            return roh, "Haus", "Reisen", ("umraeumen", "--ausfuehren", "--freigabe", fid)
        neu = self.um("Reisen", ("Haus", uid))
        self.assertEqual(self.lauf("zurueckholen", "--ordner", "Reisen", "--uid", neu), 0, self.aus)
        return roh, "Reisen", "Haus", ("zurueckholen", "--ordner", "Reisen", "--uid", neu, "--ausfuehren", "--freigabe", self.freigabe_id())

    def morgen(self, stunden=25):
        """Die Pause nach einem verlorenen Versuch ist um."""
        reg = m.lade(self.z / "Umraeumen.json", {})
        for v in reg.values():
            v["zeit_utc"] = (dt.datetime.fromisoformat(v["zeit_utc"]) - dt.timedelta(hours=stunden)).isoformat(timespec="seconds")
        m.schreibe(self.z / "Umraeumen.json", reg)

    def abschliessen(self, roh, ort, aktion, eintrag):
        """Nach der Störung klappt beides noch: hin nach Reisen und zurück."""
        self.morgen()
        if ort == "Haus":
            self.um("Reisen", ("Haus", max(self.mails("Haus"))))
        self.stimmig()
        self.zurueck("Reisen", max(self.mails("Reisen")))
        self.stimmig()
        self.assertEqual([(n, x) for n, _, x in self.alle()], [("Haus", roh)])
        self.assertEqual([v["status"] for v in self.eintraege().values()], ["einsortiert"] * eintrag)

    def test_volle_platte_und_harter_abbruch_bei_jedem_speichern(self):
        for aktion in ("umraeumen", "zurueckholen"):
            for eintrag in (True, False):
                for art in ("voll", "vor", "nach"):
                    for stelle in range(1, 20):
                        roh, quelle, ziel, befehl = self.lage(aktion, eintrag)
                        echt, zahl = m.schreibe, []

                        def stoere(p, d):
                            zahl.append(p.name)
                            if len(zahl) == stelle and art != "nach":
                                raise OSError(errno.ENOSPC, "voll") if art == "voll" else Abbruch()
                            echt(p, d)
                            if len(zahl) == stelle:
                                raise Abbruch
                        with self.subTest(aktion=aktion, eintrag=eintrag, art=art, stelle=stelle):
                            with mock.patch.object(m, "schreibe", stoere):
                                try:
                                    self.lauf(*befehl)
                                except Abbruch:
                                    pass
                            self.abschliessen(roh, self.heile(roh, quelle, ziel), aktion, eintrag)
                        if len(zahl) < stelle:
                            break
                    self.assertGreater(stelle, 4)

    def test_verbindungsabriss_vor_jedem_befehl_und_nach_dem_move(self):
        for aktion in ("umraeumen", "zurueckholen"):
            *_, befehl = self.lage(aktion, True)
            self.s.befehle.clear()
            self.assertEqual(self.lauf(*befehl), 0, self.aus)
            n = len(self.s.befehle)
            for i in [*range(n), "move_nach"]:
                with self.subTest(aktion=aktion, befehl=i):
                    roh, quelle, ziel, befehl = self.lage(aktion, True)
                    zahl = []

                    def reisst(b, rest, s, name, aktuell):
                        zahl.append(rest)
                        if len(zahl) == i + 1:
                            raise ConnectionResetError("Abriss")
                    if i == "move_nach":
                        self.s.abbruch_bei = i
                    else:
                        self.s.hook = reisst
                    self.lauf(*befehl)
                    self.s.hook = None
                    self.abschliessen(roh, self.heile(roh, quelle, ziel), aktion, True)

    def test_stoerung_beim_zuruecklegen(self):
        """Eine Fahne während des MOVE führt zu einer zweiten Bewegung. Auch dort darf jede Störung kommen."""
        def lage():
            roh, *_, befehl = self.lage("umraeumen", True)
            self.s.kopiere_flags = True
            return roh, befehl

        def fahne(rest, aktuell):
            if rest.endswith('"Reisen"') and rest.startswith("UID MOVE"):
                for x in aktuell["mails"].values():
                    x[1].add(r"\Flagged")
        roh, befehl = lage()
        self.s.befehle.clear()
        self.s.hook = lambda b, rest, s, name, aktuell: fahne(rest, aktuell)
        echt, zahl = m.schreibe, []
        with mock.patch.object(m, "schreibe", lambda p, d: (zahl.append(1), echt(p, d))):
            self.assertEqual(self.lauf(*befehl), 1)
        self.assertEqual(len(self.moves()), 2)
        faelle = ([("platte", art, i) for art in ("voll", "vor", "nach") for i in range(1, len(zahl) + 1)]
                  + [("netz", "", i) for i in range(len(self.s.befehle))] + [("netz", "move_nach", 0)])
        for wo, art, stelle in faelle:
            with self.subTest(wo=wo, art=art, stelle=stelle):
                roh, befehl = lage()
                zahl, befehle = [], []

                def stoere(p, d):
                    zahl.append(p.name)
                    if wo == "platte" and len(zahl) == stelle and art != "nach":
                        raise OSError(errno.ENOSPC, "voll") if art == "voll" else Abbruch()
                    echt(p, d)
                    if wo == "platte" and len(zahl) == stelle:
                        raise Abbruch

                def hook(b, rest, s, name, aktuell):
                    befehle.append(rest)
                    fahne(rest, aktuell)
                    if wo == "netz" and not art and len(befehle) == stelle + 1:
                        raise ConnectionResetError("Abriss")
                    if art == "move_nach" and rest.endswith('"Haus"') and rest.startswith("UID MOVE"):
                        s.abbruch_bei = art
                self.s.hook = hook
                with mock.patch.object(m, "schreibe", stoere):
                    try:
                        self.lauf(*befehl)
                    except Abbruch:
                        pass
                self.s.hook = None
                ort = self.heile(roh, "Haus", "Reisen")
                for x in self.mails(ort).values():
                    x[1].clear()
                self.abschliessen(roh, ort, "umraeumen", True)

    def test_zurueckgelegt_ohne_antwort(self):
        """klaeren findet die Mail in der Quelle wieder. Mehrdeutiges bleibt offen."""
        for fall in ("", "zwei", "geloescht", "quelle_ersetzt", "noch_im_ziel", "noch_im_ziel und kopie"):
            with self.subTest(fall):
                roh, *_, befehl = self.lage("umraeumen", True)

                def hook(b, rest, s, name, aktuell):
                    if rest.startswith("UID MOVE") and rest.endswith('"Reisen"'):
                        next(iter(aktuell["mails"].values()))[1].add(r"\Flagged")
                    elif rest.startswith("UID MOVE"):
                        s.abbruch_bei = "move_vor" if fall.startswith("noch_im_ziel") else "move_nach"
                self.s.hook, self.s.kopiere_flags = hook, True
                self.assertEqual(self.lauf(*befehl), 1)
                self.s.hook = None
                if fall in ("zwei", "noch_im_ziel und kopie"):
                    self.s.neu("Haus", roh)
                elif fall == "geloescht":
                    next(iter(self.mails("Haus").values()))[1].add(r"\Deleted")
                elif fall == "quelle_ersetzt":
                    self.s.ordner["Haus"]["val"] = 999
                self.s.befehle.clear()
                self.assertEqual(self.lauf("klaeren"), int(bool(fall)), self.aus)
                self.assertEqual(self.aendernd(), [])
                self.assertEqual("--als" in self.aus, bool(fall))
                if not fall:
                    self.stimmig()

    def test_nicht_lieferbare_mail(self):
        """Liefert der Server eine Mail nicht vollständig, bleibt alles liegen."""
        self.bereit()
        uid = self.leg("Haus")
        fremd = self.s.neu("Reisen", self.mails("Haus")[uid][0].replace(b"Vorgang 1", b"Vorgang 9"))
        echt = m.hole_detail

        def fehlt(name, nummer, fehler=m.MailUnlesbar):
            def lesen(c, u, *a, **k):
                if u == nummer and self.s.offen == name:
                    raise fehler("unvollständig")
                return echt(c, u, *a, **k)
            return mock.patch.object(m, "hole_detail", lesen)

        def merke(b, rest, s, name, aktuell):
            if b in ("EXAMINE", "SELECT"):
                s.offen = re.search(r'"(.+)"', rest)[1]
        self.s.hook = merke
        with fehlt("Haus", uid):
            self.vorschau("Reisen", ("Haus", uid), code=1, text="nicht lesbar")
        with fehlt("Reisen", fremd):
            self.vorschau("Reisen", ("Haus", uid), code=1, text="nicht sicher feststellen")
        with mock.patch.object(m, "_rettung_angaben", side_effect=m.Lesezeitgrenze("zu langsam")):
            self.vorschau("Reisen", ("Haus", uid), code=1, text="nicht lesbar")
        fid = self.vorschau("Reisen", ("Haus", uid))
        self.s.abbruch_bei = "move_vor"
        self.aus_fuehren(fid, 1)
        self.assertEqual(self.lauf("klaeren"), 0, self.aus)
        neu = self.s.neu("Reisen", self.mails("Haus").pop(uid)[0])
        with fehlt("Reisen", neu):
            self.lauf("klaeren")
            self.assertNotIn("verspätet", self.aus)
        self.lauf("klaeren")
        self.assertIn("verspätet ausgeführt", self.aus)
        self.stimmig()

    def test_rest_aus_release_16_wird_aufgeraeumt(self):
        """Release 16 kann eine begonnene Umräumung nur als erledigt abschließen. Der Journaleintrag bleibt dann ohne Transfer stehen."""
        for aktion in ("umraeumen", "zurueckholen"):
            for wo in ("move_vor", "move_nach"):
                for befehl in (("klaeren",), ("pruefen",), ("zurueckholen", "--ordner", "Reisen", "--uid", 99)):
                    with self.subTest(aktion=aktion, wo=wo, befehl=befehl[0]):
                        roh, quelle, ziel, los = self.lage(aktion, True)
                        self.s.abbruch_bei = wo
                        self.assertEqual(self.lauf(*los), 1)
                        reg = self.eintraege()
                        for v in reg.values():
                            if "transfer" in v:
                                v["status"] = "uebersprungen"
                                for n in ("transfer", "ziel_stand_val", "ziel_stand_uid"):
                                    v.pop(n, None)
                        m.schreibe(self.z / "Verlauf.json", reg)
                        self.lauf(*befehl)
                        self.stimmig()
                        self.abschliessen(roh, quelle if wo == "move_vor" else ziel, aktion, True)

    def test_server_lehnt_move_ab(self):
        for aktion in ("umraeumen", "zurueckholen"):
            with self.subTest(aktion):
                roh, quelle, ziel, befehl = self.lage(aktion, True)
                self.s.move = False
                self.assertEqual(self.lauf(*befehl), 1)
                self.s.move = True
                self.assertEqual(self.heile(roh, quelle, ziel), quelle)

    def test_offene_umraeumung_sperrt_die_anderen_befehle(self):
        self.bereit()
        a, b, c = (self.leg("INBOX") for _ in range(3))
        self.assertEqual(self.lauf("pruefen"), 0)
        e = {x["uid"]: x for x in self.liste()}
        self.assertEqual(self.ziel((e[a], "Haus")), 0)
        self.assertEqual(self.ziel((e[b],), wie="aussortieren", art="werbung"), 0)
        fid, zweite = self.vorschau("Reisen", ("INBOX", c)), self.vorschau("Reisen", ("Haus", self.leg("Haus")))
        self.s.abbruch_bei = "move_vor"
        self.aus_fuehren(fid, 1, "klaeren")
        vorher = self.alle()
        for befehl in (("verschieben", "--ausfuehren"), ("sortieren", "--ausfuehren"), ("themenordner", "--bestaetigen", "Haus"),
                       ("umraeumen", "--ausfuehren", "--freigabe", zweite), ("umraeumen", "--ordner", "Haus", "--uid", 20, "--ziel", "Reisen"),
                       ("zurueckholen", "--ordner", "Reisen", "--uid", 1), ("anker-erneuern",), ("update-bereit",)):
            with self.subTest(befehl):
                self.s.befehle.clear()
                self.assertEqual(self.lauf(*befehl), 1, self.aus)
                self.assertRegex(self.aus, "(?i)ungeklärt|klaeren")
                self.assertEqual((self.moves(), self.alle()), ([], vorher))
        self.lauf("klaeren", "--anker")
        self.assertIn("Zuerst klaeren", self.aus)
        self.assertEqual(self.lauf("klaeren"), 0, self.aus)
        self.aus_fuehren(zweite)

    def test_anhaenge_werden_nach_dem_umraeumen_fertig(self):
        self.bereit()
        uid = self.leg("INBOX", anhang="Test.pdf")
        self.assertEqual(self.lauf("pruefen"), 0)
        self.assertEqual(self.ziel((self.liste()[0],)), 0)
        reg = self.eintraege()
        for v in reg.values():
            v.update(anhaenge_status="uebergeben", anhaenge={"1": "x"})
        m.schreibe(self.z / "Verlauf.json", reg)
        neu = self.um("Reisen", ("INBOX", uid))
        reg = self.eintraege()
        for v in reg.values():
            self.assertEqual(v["anhaenge_status"], "uebergeben")
            v["anhaenge"] = {"1": "y"}
        m.schreibe(self.z / "Verlauf.json", reg)
        self.zurueck("Reisen", neu)
        self.assertEqual([v["anhaenge"] for v in self.eintraege().values()], [{"1": "y"}])
        self.stimmig()

    def test_seltene_antworten_des_servers(self):
        self.bereit()
        uid = self.leg("Haus")
        self.s.ohne_flags = True
        self.vorschau("Reisen", ("Haus", uid), code=1, text="keine eindeutigen Markierungen")
        self.s.ohne_flags = False
        fid = self.vorschau("Reisen", ("Haus", uid))
        self.s.move_capability = False
        self.aus_fuehren(fid, 1, "fehlt ein gültiger Nachweis")
        self.assertIn(fid, m.lade(self.z / "Freigaben.json", {}))
        self.s.move_capability = True
        self.aus_fuehren(fid)
        neu, = self.mails("Reisen")
        self.assertEqual(self.lauf("zurueckholen", "--ordner", "Reisen", "--uid", neu), 0)
        self.s.move_capability = False
        self.assertEqual(self.lauf("zurueckholen", "--ordner", "Reisen", "--uid", neu, "--ausfuehren", "--freigabe", self.freigabe_id()), 1)
        self.assertIn("fehlt ein gültiger Nachweis", self.aus)
        self.s.ordner["Haus"]["attrs"] = [r"\Noselect"]
        self.vorschau("Reisen", ("Haus", 1), code=1, text="nur Unterordner")

    def test_nur_die_genannte_mail_geht_in_die_herkunft(self):
        """Neben umgeräumten Mails gilt für alle anderen die bisherige Regel von zurueckholen."""
        self.bereit()
        self.um("Reisen", ("Haus", self.leg("Haus")))
        fremd = self.leg("Reisen")
        self.assertEqual(self.lauf("zurueckholen", "--ordner", "Reisen", "--uid", fremd), 1)
        self.assertIn("nur aus dem Zielordner", self.aus)
        neu = min(self.mails("Reisen"))
        self.zurueck("Gefiltert", self.leg("Gefiltert"), text="Ziel INBOX")
        # Eine Freigabe für die eine Mail gilt nicht für eine andere und nicht für einen anderen Weg.
        zweite = self.um("Reisen", ("Haus", self.leg("Haus")))
        self.assertEqual(self.lauf("zurueckholen", "--ordner", "Reisen", "--uid", neu), 0)
        fid = self.freigabe_id()
        self.assertEqual(self.lauf("zurueckholen", "--ordner", "Reisen", "--uid", zweite, "--ausfuehren", "--freigabe", fid), 1)
        self.assertEqual(self.lauf("zurueckholen", "--ordner", "Reisen", "--uid", zweite, "--ausfuehren"), 1)
        reg = m.lade(self.z / "Freigaben.json", {})
        for aendern in ({"aktion": "zurueckholen"}, {"ziel": "Haus|61"}, {"konto": "x@example.invalid"}):
            m.schreibe(self.z / "Freigaben.json", {fid: {**reg[fid], **aendern}})
            self.assertEqual(self.lauf("zurueckholen", "--ordner", "Reisen", "--uid", neu, "--ausfuehren", "--freigabe", fid), 1, aendern)
        self.assertEqual(set(self.mails("Reisen")), {neu, zweite, fremd})

    def test_anderes_konto(self):
        """Einträge eines anderen Kontos werden weder bewegt noch überschrieben."""
        self.bereit()
        uid = self.einsortiert()
        neu = self.um("Reisen", ("Haus", uid))
        reg = self.eintraege()
        for v in reg.values():
            v["konto_hash"] = "f" * 64
        m.schreibe(self.z / "Verlauf.json", reg)
        self.vorschau("Haus", ("Reisen", neu), code=1, text="anderen Konto")
        self.assertEqual(self.lauf("zurueckholen", "--ordner", "Reisen", "--uid", neu), 1)
        self.assertEqual(self.eintraege(), reg)

    def test_verspaeteter_move_bei_unklarem_ziel_wird_nicht_verbucht(self):
        for fall in ("zwei", "geloescht", "quelle_ersetzt", "ziel_ersetzt", "quelle_fehlt"):
            with self.subTest(fall):
                roh, ziel = self.spaet("umraeumen")
                if fall == "zwei":
                    self.s.neu("Reisen", roh)
                elif fall == "geloescht":
                    next(iter(self.mails("Reisen").values()))[1].add(r"\Deleted")
                elif fall == "quelle_fehlt":
                    self.s.ordner["Weg"] = self.s.ordner.pop("Haus")
                else:
                    self.s.ordner["Haus" if fall == "quelle_ersetzt" else "Reisen"]["val"] = 999
                vorher = self.eintraege()
                self.lauf("klaeren")
                self.assertNotIn("verspätet ausgeführt", self.aus)
                self.assertEqual(self.eintraege(), vorher)

    def test_copyuid_fehlt_oder_widerspricht(self):
        for aktion in ("umraeumen", "zurueckholen"):
            for fall in ("fehlt", "falsch"):
                with self.subTest(aktion=aktion, fall=fall):
                    roh, quelle, ziel, befehl = self.lage(aktion, True)
                    self.s.copyuid_senden, self.s.falsche_copyuid_src = fall != "fehlt", fall == "falsch"
                    self.assertEqual(self.lauf(*befehl), 1)
                    self.assertIn("klaeren", self.aus)
                    self.s.copyuid_senden, self.s.falsche_copyuid_src = True, False
                    if fall == "falsch":  # nur mit Angabe des Nutzers
                        self.assertEqual(self.lauf("klaeren"), 1)
                    self.assertEqual(self.heile(roh, quelle, ziel), ziel)

    def spaet(self, aktion, eintrag=True):
        """MOVE geht verloren, klaeren trägt „nicht bewegt“ ein, danach führt der Server ihn doch noch aus."""
        roh, quelle, ziel, befehl = self.lage(aktion, eintrag)
        self.s.abbruch_bei = "move_vor"
        self.assertEqual(self.lauf(*befehl), 1, self.aus)
        self.assertEqual(self.lauf("klaeren"), 0, self.aus)
        self.assertIn("wurde nicht bewegt", self.aus)
        self.stimmig()
        uid, = self.mails(quelle)
        self.s.neu(ziel, self.mails(quelle).pop(uid)[0])
        return roh, ziel

    def test_verspaetet_ausgefuehrter_move(self):
        for aktion in ("umraeumen", "zurueckholen"):
            for eintrag in (True, False):
                for befehl in (("pruefen",), ("klaeren",), ("umraeumen", "--ordner", "Haus", "--uid", 99, "--ziel", "Reisen"),
                               ("zurueckholen", "--ordner", "Reisen", "--uid", 99)):
                    with self.subTest(aktion=aktion, eintrag=eintrag, befehl=befehl[0]):
                        roh, ziel = self.spaet(aktion, eintrag)
                        self.leg(ziel)  # fremde Mail danach
                        self.lauf(*befehl)
                        self.assertIn("verspätet ausgeführt", self.aus)
                        self.stimmig()
                        self.assertEqual(m.lade(self.z / "Umraeumen.json", {}), {})
                        self.assertEqual([v["status"] for v in self.eintraege().values()],
                                         ["umgeraeumt"] if aktion == "umraeumen" else ["einsortiert"] * eintrag)

    def test_nach_sieben_tagen_wird_nicht_mehr_nachgesehen(self):
        self.spaet("umraeumen")
        reg = m.lade(self.z / "Umraeumen.json", {})
        for v in reg.values():
            v["zeit_utc"] = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=8)).isoformat()
        m.schreibe(self.z / "Umraeumen.json", reg)
        self.assertEqual(self.lauf("klaeren"), 0)
        self.assertIn("Nichts zu klären", self.aus)

    def test_verspaetete_rueckholung_in_den_posteingang_gilt_nicht_als_neu(self):
        for mitten in (False, True):
            with self.subTest(mitten=mitten):
                self.bereit()
                uid = self.leg("INBOX")
                self.assertEqual(self.lauf("pruefen"), 0)
                self.assertEqual(self.ziel((self.liste()[0],)), 0)
                neu = self.um("Reisen", ("INBOX", uid))
                self.assertEqual(self.lauf("zurueckholen", "--ordner", "Reisen", "--uid", neu), 0)
                self.s.abbruch_bei = "move_vor"
                self.assertEqual(self.lauf("zurueckholen", "--ordner", "Reisen", "--uid", neu, "--ausfuehren", "--freigabe", self.freigabe_id()), 1)
                self.assertEqual(self.lauf("klaeren"), 0, self.aus)

                def ankommen(*_):
                    if self.mails("Reisen"):
                        self.s.neu("INBOX", self.mails("Reisen").pop(neu)[0])
                if mitten:
                    self.s.hook = lambda b, rest, s, name, aktuell: ankommen() if rest == "UID SEARCH ALL" and name == "INBOX" else None
                else:
                    ankommen()
                self.assertEqual(self.lauf("pruefen"), 0, self.aus)
                self.s.hook = None
                self.assertEqual(self.liste(), [])
                self.stimmig()

    def verloren(self, ziel, ordner, uid):
        """Umräumen, der MOVE geht verloren, klaeren trägt „nicht bewegt“ ein."""
        fid = self.vorschau(ziel, (ordner, uid))
        self.s.abbruch_bei = "move_vor"
        self.aus_fuehren(fid, 1)
        self.assertEqual(self.lauf("klaeren"), 0, self.aus)
        self.assertIn("wurde nicht bewegt", self.aus)

    def nachholen(self, quelle, uid, ziel):
        """Der Server führt einen verloren geglaubten MOVE doch noch aus. Liefert die neue UID."""
        return self.s.neu(m.utf7_schreiben(ziel).decode(), self.mails(quelle).pop(uid)[0])

    def test_frueherer_versuch_haelt_andere_post_nicht_auf(self):
        """Lässt sich ein Ordner des alten Versuchs nicht öffnen, laufen alle Befehle weiter. Der Vermerk bleibt für später."""
        for gesperrt in ("Haus", "Reisen"):
            for antwort in ("NO", "BAD"):
                with self.subTest(gesperrt=gesperrt, antwort=antwort):
                    self.bereit()
                    self.box("Buch", 63)
                    uid = self.leg("Haus")
                    self.verloren("Reisen", "Haus", uid)
                    neu = self.nachholen("Haus", uid, "Reisen")
                    self.leg("INBOX")
                    fremd = self.leg("Buch")
                    self.box("Regal", 64)
                    self.s.ordner[gesperrt]["attrs"] = [r"\Noselect"]
                    echt = m.imaplib.IMAP4.select

                    def select(c, name="INBOX", readonly=False):
                        if str(name).strip('"') == gesperrt:
                            if antwort == "BAD":
                                raise m.imaplib.IMAP4.error("EXAMINE command error: BAD")
                            return "NO", [b"nicht verfuegbar"]
                        return echt(c, name, readonly)
                    with mock.patch.object(m.imaplib.IMAP4, "select", select):
                        self.assertEqual(self.lauf("pruefen"), 0, self.aus)
                        self.assertEqual(len(self.liste()), 1)
                        self.assertEqual(self.lauf("klaeren"), 0, self.aus)
                        self.zurueck("Regal", self.um("Regal", ("Buch", fremd)))
                        self.assertEqual(len(m.lade(self.z / "Umraeumen.json", {})), 1)
                    self.s.ordner[gesperrt]["attrs"] = []
                    self.assertEqual(self.lauf("klaeren"), 0, self.aus)
                    self.assertIn("verspätet ausgeführt", self.aus)
                    self.zurueck("Reisen", neu, text="„Haus“")
                    self.stimmig()

    def test_verbindungsende_beim_nachsehen_bleibt_ein_fehler(self):
        self.spaet("umraeumen")
        vorher = m.lade(self.z / "Umraeumen.json", {})
        for fehler in (m.imaplib.IMAP4.abort("weg"), m.LaufzeitAbgelaufen("Frist"), ConnectionResetError("weg")):
            with self.subTest(type(fehler).__name__), mock.patch.object(m, "_nachgeholt", side_effect=fehler):
                self.assertEqual(self.lauf("pruefen"), 1, self.aus)
        self.assertEqual(m.lade(self.z / "Umraeumen.json", {}), vorher)

    def test_hoechstgrenze_zaehlt_abgebrochene_bewegungen(self):
        """Jede gesendete Bewegung zählt genau einmal, auch nach Abriss, Prozessabbruch und klaeren."""
        for art in ("move_nach", "move_vor", "prozess"):
            with self.subTest(art):
                self.bereit()
                self.assertEqual(self.lauf("pruefen"), 0)
                fid = self.vorschau("Reisen", ("Haus", self.leg("Haus")))
                if art == "prozess":
                    def weg(*_):
                        raise Abbruch
                    with mock.patch.object(m, "_parse_copyuid", weg), self.assertRaises(Abbruch):
                        self.lauf("umraeumen", "--ausfuehren", "--freigabe", fid)
                else:
                    self.s.abbruch_bei = art
                    self.aus_fuehren(fid, 1)
                for _ in range(2):
                    self.assertEqual(self.lauf("klaeren"), 0, self.aus)
                self.assertEqual(m.lade(self.z / "Lauf.json", {})["bewegt"], 1)
                schon = len(self.mails("Reisen"))
                self.aus_fuehren(self.vorschau("Reisen", *(("Haus", self.leg("Haus")) for _ in range(20))), text="Höchstgrenze")
                self.assertEqual(len(self.mails("Reisen")), schon + 19)

    def test_liegen_gebliebene_mail_zaehlt_nicht(self):
        self.bereit()
        uid = self.leg("Haus")
        fid = self.vorschau("Reisen", ("Haus", uid))
        self.mails("Haus")[uid][1].add(r"\Flagged")
        self.aus_fuehren(fid, 1)
        self.assertEqual(m.lade(self.z / "Lauf.json", {}).get("bewegt", 0), 0)

    def test_gesperrter_unterordner_ohne_zeile_des_oberen_ordners(self):
        for trenner in "/.":
            for ober in ("Trash", "Papierkorb", "Spam", "Drafts", "Entwürfe", "Sent", "Gesendet"):
                with self.subTest(ober=ober, trenner=trenner):
                    self.bereit(sent=False, trenner=trenner)
                    name = f"{ober}{trenner}2026"
                    self.box(name, 90)
                    uid = self.leg(name)
                    gesendet = ober in ("Sent", "Gesendet")
                    self.vorschau("Haus", (f"{ober}/2026", uid), code=1, text="nur mit --gesendete" if gesendet else "keine Quelle")
                    if gesendet:
                        self.um("Haus", (f"{ober}/2026", uid), gesendete=True)
        self.bereit()
        self.box("Haus/Sent", 90)  # weiter unten ist es ein gewöhnlicher Name
        self.um("Reisen", ("Haus/Sent", self.leg("Haus/Sent")))

    def test_lange_kette_vergisst_die_erste_stelle_nicht(self):
        """Hin und zurück bis zur Höchstgrenze: Die alte Prüfliste entscheidet die Mail trotzdem nicht neu."""
        self.bereit()
        uid = self.leg("INBOX")
        self.assertEqual(self.lauf("pruefen"), 0)
        e, = self.liste()
        self.assertEqual(self.ziel((e,)), 0)
        self.um("Haus", ("INBOX", uid))
        for _ in range(19):
            self.zurueck("Reisen", self.um("Reisen", ("Haus", max(self.mails("Haus")))))
        self.assertEqual(m.lade(self.z / "Lauf.json", {})["bewegt"], 20)
        vorher = self.eintraege()
        self.assertEqual(self.ziel((e,), wie="aussortieren", art="werbung"), 1)
        self.assertEqual(self.eintraege(), vorher)
        self.stimmig()
        stellen = [f"O|1|{i}|x" for i in range(200)]
        kurz = m._instanzen({"fruehere_instanzen": stellen[:100]}, *stellen[100:])
        self.assertEqual((len(kurz), kurz[0], kurz[1:]), (60, stellen[0], stellen[-59:]))

    def test_in_release_16_abgeschlossen_nachdem_schon_zurueckgelegt_war(self):
        """Fahne, Mail zurückgelegt, Antwort fehlt. Release 16 kennt nur „erledigt“. Danach stimmt die Stelle wieder."""
        for eintrag in (True, False):
            for fall in ("", "zwei"):
                with self.subTest(eintrag=eintrag, fall=fall):
                    self.bereit()
                    uid = self.leg("INBOX")
                    self.assertEqual(self.lauf("pruefen"), 0)
                    if eintrag:
                        self.assertEqual(self.ziel((self.liste()[0],)), 0)
                    alt = self.um("Haus", ("INBOX", uid))
                    self.s.kopiere_flags = True

                    def hook(b, rest, s, name, aktuell):
                        if rest.startswith("UID MOVE") and rest.endswith('"Reisen"'):
                            for x in aktuell["mails"].values():
                                x[1].add(r"\Flagged")
                        elif rest.startswith("UID MOVE"):
                            s.abbruch_bei = "move_nach"
                    fid = self.vorschau("Reisen", ("Haus", alt))
                    self.s.hook = hook
                    self.aus_fuehren(fid, 1)
                    self.s.hook = None
                    neu, = self.mails("Haus")
                    self.assertNotEqual(neu, alt)
                    reg = self.eintraege()
                    for v in reg.values():
                        if "transfer" in v:
                            v["status"] = "uebersprungen"
                            for n in ("transfer", "ziel_stand_val", "ziel_stand_uid"):
                                v.pop(n, None)
                    m.schreibe(self.z / "Verlauf.json", reg)
                    if fall:
                        zweite = self.s.neu("Haus", self.mails("Haus")[neu][0])
                    self.assertEqual(self.lauf("klaeren"), 0, self.aus)
                    if fall:  # zwei gleiche Mails: nicht raten, später erneut nachsehen
                        self.assertNotIn("zurückgelegt", self.aus)
                        del self.mails("Haus")[zweite]
                        self.assertEqual(self.lauf("klaeren"), 0, self.aus)
                    self.assertIn("wurde zurückgelegt", self.aus)
                    self.assertEqual(m.lade(self.z / "Umraeumen.json", {}), {})
                    self.stimmig()
                    self.zurueck("Haus", neu, text="„INBOX“")
                    self.stimmig()
                    self.assertEqual([v["status"] for v in self.eintraege().values()], ["bleibt"] * eintrag)

    def vermerke(self):
        return m.lade(self.z / "Umraeumen.json", {})

    def zurueck_versuch(self, ordner, uid, stoerung):
        """zurueckholen mit Vorschau und Freigabe, die Ausführung bricht ab."""
        self.assertEqual(self.lauf("zurueckholen", "--ordner", ordner, "--uid", uid), 0, self.aus)
        fid = self.freigabe_id()
        self.s.abbruch_bei = stoerung
        self.assertEqual(self.lauf("zurueckholen", "--ordner", ordner, "--uid", uid, "--ausfuehren", "--freigabe", fid), 1)

    def test_nach_verlorenem_versuch_pausiert_nur_diese_mail(self):
        """24 Stunden bewegt kein Befehl die Mail oder eine mit gleichem Inhalt. Alle anderen laufen weiter."""
        for aktion in ("umraeumen", "zurueckholen"):
            with self.subTest(aktion):
                self.bereit()
                self.box("Buch", 63)
                uid, ordner = self.leg("Haus"), "Haus"
                if aktion == "zurueckholen":
                    uid, ordner = self.um("Reisen", ("Haus", uid)), "Reisen"
                    self.zurueck_versuch(ordner, uid, "move_vor")
                    self.assertEqual(self.lauf("klaeren"), 0, self.aus)
                else:
                    self.verloren("Reisen", "Haus", uid)
                zwilling = self.s.neu(ordner, self.mails(ordner)[uid][0])
                fremd = self.leg(ordner)
                for stunden in (0, 23):
                    self.morgen(stunden)
                    self.vorschau("Buch", (ordner, uid), code=1, text="Wieder möglich ab")
                    self.vorschau("Buch", (ordner, zwilling), code=1, text="Wieder möglich ab")
                    if aktion == "zurueckholen":
                        self.assertEqual(self.lauf("zurueckholen", "--ordner", ordner, "--uid", uid), 1)
                        self.assertIn("Wieder möglich ab", self.aus)
                del self.mails(ordner)[zwilling]
                self.um("Buch", (ordner, fremd))
                self.assertEqual(len(self.vermerke()), 1)
                self.morgen(2)
                if aktion == "zurueckholen":
                    self.zurueck(ordner, uid, text="„Haus“")
                else:
                    self.um("Buch", (ordner, uid))
                self.assertEqual(self.vermerke(), {})
                self.stimmig()

    def test_pause_nennt_den_zeitpunkt_nach_24_stunden(self):
        self.bereit()
        uid = self.leg("Haus")
        self.verloren("Reisen", "Haus", uid)
        v, = self.vermerke().values()
        ab = (dt.datetime.fromisoformat(v["zeit_utc"]) + dt.timedelta(hours=24, minutes=1)).astimezone(m.BERLIN)
        self.vorschau("Reisen", ("Haus", uid), code=1, text=f"Wieder möglich ab {ab:%d.%m.%Y %H:%M}, in Mail von Hand jederzeit")

    def test_vermerke_eines_anderen_kontos(self):
        """Sie sperren hier nichts und werden nicht gesucht, bleiben aber für ihr Konto stehen."""
        self.bereit()
        uid = self.leg("Haus")
        self.verloren("Reisen", "Haus", uid)
        fremd = {k: {**v, "konto_hash": "anderes"} for k, v in self.vermerke().items()}
        m.schreibe(self.z / "Umraeumen.json", fremd)
        self.vorschau("Reisen", ("Haus", uid))
        zweite = self.leg("Haus")
        self.verloren("Reisen", "Haus", zweite)
        self.assertEqual(len(self.vermerke()), 2)
        self.nachholen("Haus", uid, "Reisen")
        self.assertEqual(self.lauf("klaeren"), 0, self.aus)
        self.assertNotIn("verspätet ausgeführt", self.aus)
        self.assertEqual({k: v for k, v in self.vermerke().items() if v["konto_hash"] == "anderes"}, fremd)

    def test_offener_transfer_derselben_stelle_geht_vor(self):
        """Release 16 kennt die Pause nicht und kann dieselbe Mail bewegen. Bricht das ab, schließt es zuerst klaeren ab."""
        self.bereit()
        uid = self.leg("INBOX")
        self.verloren("Reisen", "INBOX", uid)
        self.assertEqual(self.lauf("pruefen"), 0)
        self.assertEqual(self.ziel((self.liste()[0], "Haus")), 0)
        self.s.abbruch_bei = "move_vor"
        with mock.patch.object(m, "_ohne_pausierte", lambda z, offen: offen):
            self.assertEqual(self.lauf("sortieren", "--ausfuehren"), 1)
        offen = self.eintraege()
        self.assertIn("transfer", next(iter(offen.values())))
        self.nachholen("INBOX", uid, "Reisen")
        self.assertEqual(self.lauf("pruefen"), 0, self.aus)
        self.assertNotIn("verspätet ausgeführt", self.aus)
        self.assertEqual(self.eintraege(), offen)

    def test_spaete_rueckholung_ohne_eintrag_im_verlauf(self):
        """Fehlt der Eintrag inzwischen, gilt der Stand vom Versuch."""
        roh, _ = self.spaet("zurueckholen")
        m.schreibe(self.z / "Verlauf.json", {})
        self.assertEqual(self.lauf("klaeren"), 0, self.aus)
        self.assertIn("verspätet ausgeführt", self.aus)
        self.assertEqual([v["status"] for v in self.eintraege().values()], ["einsortiert"])
        self.stimmig()

    def test_pause_gilt_auch_fuer_eine_aeltere_freigabe(self):
        self.bereit()
        uid = self.leg("Haus")
        roh = self.mails("Haus")[uid][0]
        self.box("Buch", 63)
        fid = self.vorschau("Reisen", ("Haus", self.s.neu("Haus", roh)))
        self.verloren("Buch", "Haus", uid)
        self.aus_fuehren(fid, 1, "Wieder möglich ab")
        self.assertEqual(self.moves(), [])

    def test_pause_gilt_fuer_verschieben_sortieren_und_zurueckholen_in_die_inbox(self):
        """Die Entscheidung bleibt vorgemerkt. Kam der frühere Versuch doch an, gilt der, sonst läuft sie nach der Pause."""
        for wie, befehl, ziel in (("aussortieren", "verschieben", "Gefiltert"), ("behalten", "sortieren", "Haus")):
            for erst in (ziel, "Reisen"):
                for spaet in (True, False):
                    with self.subTest(befehl=befehl, erst=erst, spaet=spaet):
                        self.bereit()
                        uid = self.leg("INBOX")
                        self.verloren(erst, "INBOX", uid)
                        andere = self.leg("INBOX")
                        self.assertEqual(self.lauf("pruefen"), 0)
                        self.assertEqual([e["uid"] for e in self.liste()], [uid, andere])
                        eintraege = [(e, ziel) if wie == "behalten" else (e,) for e in self.liste()]
                        self.assertEqual(self.ziel(*eintraege, wie=wie, art="vorgang" if wie == "behalten" else "werbung"), 0, self.aus)
                        self.assertEqual(self.lauf(befehl), 0)
                        self.assertIn("Wieder möglich ab", self.aus)
                        self.assertEqual(self.lauf(befehl, "--ausfuehren"), 0, self.aus)
                        self.assertIn("Wieder möglich ab", self.aus)
                        self.assertEqual(list(self.mails("INBOX")), [uid])
                        if spaet:
                            neu = self.nachholen("INBOX", uid, erst)
                            self.assertEqual(self.lauf("klaeren"), 0, self.aus)
                            v, = [v for v in self.eintraege().values() if v["status"] == "umgeraeumt"]
                            self.assertEqual((v["ordner"], v["uid"], v["entscheidung"]), (erst, neu, wie))
                        else:
                            self.morgen()
                            self.assertEqual(self.lauf(befehl, "--ausfuehren"), 0, self.aus)
                            self.assertEqual(len(self.mails(ziel)), 2)
                        self.assertEqual(self.mails("INBOX"), {})
                        self.stimmig()
        self.bereit()
        uid = self.aussortiert()
        self.verloren("Reisen", "Gefiltert", uid)
        self.assertEqual(self.lauf("zurueckholen", "--uid", uid), 1)
        self.assertIn("Wieder möglich ab", self.aus)
        self.morgen()
        self.zurueck("Gefiltert", uid, text="Ziel INBOX")

    def test_zwei_abbrueche_dann_zurueck_behaelt_die_entscheidung(self):
        """Erster MOVE verloren, nach der Pause ein zweiter ohne Antwort ausgeführt."""
        for entschieden in (True, False):
            for aktion in ("umraeumen", "zurueckholen"):
                with self.subTest(entschieden=entschieden, aktion=aktion):
                    self.bereit()
                    uid = self.leg("INBOX")
                    self.assertEqual(self.lauf("pruefen"), 0)
                    if entschieden:
                        self.assertEqual(self.ziel((self.liste()[0],)), 0)
                    neu = self.um("Haus", ("INBOX", uid)) if aktion == "zurueckholen" else None
                    for wo in ("move_vor", "move_nach"):
                        if aktion == "umraeumen":
                            fid = self.vorschau("Haus", ("INBOX", uid))
                            self.s.abbruch_bei = wo
                            self.aus_fuehren(fid, 1)
                        else:
                            self.zurueck_versuch("Haus", neu, wo)
                        self.assertEqual(self.lauf("klaeren"), 0, self.aus)
                        self.assertEqual(len(self.vermerke()), int(wo == "move_vor"))
                        self.stimmig()
                        self.morgen()
                    if aktion == "umraeumen":
                        self.zurueck("Haus", max(self.mails("Haus")), text="„INBOX“")
                    self.stimmig()
                    self.assertEqual([(v["status"], v["entscheidung"]) for v in self.eintraege().values()], [("bleibt", "behalten")] * entschieden)
                    self.assertEqual(self.lauf("pruefen"), 0)
                    self.assertEqual(len(self.liste()), 1 - entschieden)

    def behalten_und_umgeraeumt(self, entschieden=True):
        """Eine Mail aus dem Posteingang, auf Wunsch „behalten“, jetzt in Haus. Liefert ihre UID dort."""
        self.bereit()
        uid = self.leg("INBOX")
        self.assertEqual(self.lauf("pruefen"), 0)
        if entschieden:
            self.assertEqual(self.ziel((self.liste()[0],)), 0)
        return self.um("Haus", ("INBOX", uid))

    def zurueckgestellt(self, anzahl=1):
        """pruefen bietet nur die fremde Mail an und nennt die zurückgestellte."""
        self.assertEqual(self.lauf("pruefen"), 0, self.aus)
        self.assertEqual(self.aus.count("ZURÜCKGESTELLT"), anzahl, self.aus)
        self.assertEqual(len(m.lade(self.z / "Pruefliste.json", {})["zurueckgestellt"]), anzahl)
        return [e["uid"] for e in self.liste()]

    def test_ungeklaerte_rueckkehr_gilt_nicht_als_neue_post(self):
        """Eine schon entschiedene Mail wird nicht neu angeboten, solange ihre Rückkehr in den Posteingang offen ist."""
        for entschieden in (True, False):
            for fall in ("NO", "fehlt", "offen"):
                with self.subTest(entschieden=entschieden, fall=fall):
                    uid = self.behalten_und_umgeraeumt(entschieden)
                    self.zurueck_versuch("Haus", uid, "move_nach" if fall == "offen" else "move_vor")
                    fremd = self.leg("INBOX")
                    echt, haus = m.imaplib.IMAP4.select, None
                    if fall != "offen":
                        self.assertEqual(self.lauf("klaeren"), 0, self.aus)
                        self.nachholen("Haus", uid, "INBOX")
                    if fall == "fehlt":
                        haus = self.s.ordner.pop("Haus")

                    def select(c, name="INBOX", readonly=False):
                        return ("NO", [b"zu"]) if fall == "NO" and str(name).strip('"') == "Haus" else echt(c, name, readonly)
                    with mock.patch.object(m.imaplib.IMAP4, "select", select):
                        for _ in range(2):
                            self.assertEqual(self.zurueckgestellt(), [fremd])
                    if haus:
                        self.s.ordner["Haus"] = haus
                    self.assertEqual(self.lauf("klaeren"), 0, self.aus)
                    self.stimmig()
                    self.assertEqual([(v["status"], v["entscheidung"]) for v in self.eintraege().values()], [("bleibt", "behalten")] * entschieden)
                    self.assertEqual(len(self.zurueckgestellt(0) and self.liste()), 2 - entschieden)

    def test_zurueckstellen_endet_nach_der_pause_und_trifft_nur_neuere_mails(self):
        uid = self.behalten_und_umgeraeumt()
        frueher = self.s.neu("INBOX", self.mails("Haus")[uid][0])  # lag schon vor dem Versuch dort
        self.zurueck_versuch("Haus", uid, "move_vor")
        self.assertEqual(self.zurueckgestellt(), [])  # noch offen: jede gleiche Mail könnte es sein
        self.assertEqual(self.lauf("klaeren"), 0, self.aus)
        self.assertEqual(self.zurueckgestellt(0), [frueher])
        self.s.ordner["Weg"] = self.s.ordner.pop("Haus")
        neu = self.s.neu("INBOX", self.s.ordner["Weg"]["mails"].pop(uid)[0])
        self.assertEqual(self.zurueckgestellt(), [frueher])
        self.morgen()
        self.assertEqual(self.zurueckgestellt(0), [frueher, neu])

    def fahne_und_rueckweg_ohne_antwort(self, uid, quelle="Haus", ziel="Reisen"):
        """Während des MOVE markiert, der Server legt zurück, die Antwort darauf fehlt."""
        self.s.kopiere_flags = True

        def hook(b, rest, s, name, aktuell):
            if rest.startswith("UID MOVE") and rest.endswith(f'"{ziel}"'):
                aktuell["mails"][uid][1].add(r"\Flagged")
            elif rest.startswith("UID MOVE"):
                s.abbruch_bei = "move_nach"
        fid = self.vorschau(ziel, (quelle, uid))
        self.s.hook = hook
        self.aus_fuehren(fid, 1)
        self.s.hook = None

    def wie_release_16_erledigt(self):
        reg = self.eintraege()
        for v in reg.values():
            if "transfer" in v:
                v["status"] = "uebersprungen"
                for n in ("transfer", "ziel_stand_val", "ziel_stand_uid"):
                    v.pop(n, None)
        m.schreibe(self.z / "Verlauf.json", reg)

    def test_zurueckgelegt_im_posteingang_gilt_nicht_als_neu(self):
        for weg in ("offen", "Release 16"):
            with self.subTest(weg):
                self.bereit()
                uid = self.leg("INBOX")
                self.assertEqual(self.lauf("pruefen"), 0)
                self.assertEqual(self.ziel((self.liste()[0],)), 0)
                self.fahne_und_rueckweg_ohne_antwort(uid, "INBOX")
                haus = None
                if weg != "offen":
                    self.wie_release_16_erledigt()
                    haus = self.s.ordner.pop("Reisen")
                self.assertEqual(self.zurueckgestellt(), [])
                if haus:
                    self.s.ordner["Reisen"] = haus
                self.assertEqual(self.lauf("klaeren"), 0, self.aus)
                self.assertEqual(self.zurueckgestellt(0), [])
                self.stimmig()

    def test_schon_vorhandene_gleiche_mail_ist_nie_die_zurueckgelegte(self):
        for r16 in (True, False):
            for kommt in ("Reisen", "zurueck", "nie"):
                with self.subTest(r16=r16, kommt=kommt):
                    uid = self.behalten_und_umgeraeumt()
                    zwilling = self.s.neu("Haus", self.mails("Haus")[uid][0])
                    if kommt == "zurueck":
                        self.fahne_und_rueckweg_ohne_antwort(uid)
                        ort, = set(self.mails("Haus")) - {zwilling}
                    else:
                        fid, ort = self.vorschau("Reisen", ("Haus", uid)), uid
                        self.s.abbruch_bei = "move_vor"
                        self.aus_fuehren(fid, 1)
                    if r16:
                        self.wie_release_16_erledigt()
                    self.assertEqual(self.lauf("klaeren"), 0, self.aus)
                    if kommt == "Reisen":
                        ort = self.nachholen("Haus", uid, "Reisen")
                        self.assertEqual(self.lauf("klaeren"), 0, self.aus)
                    v, = self.eintraege().values()
                    self.assertEqual((v["ordner"], v["uid"]), ("Reisen" if kommt == "Reisen" else "Haus", ort))
                    del self.mails("Haus")[zwilling]
                    self.stimmig()

    def test_neuere_entscheidung_an_der_stelle_gilt(self):
        """Release 16 bietet die zurückgekehrte Mail als neu an. Wird sie dort entschieden, überschreibt klaeren das nicht."""
        uid = self.behalten_und_umgeraeumt()
        self.zurueck_versuch("Haus", uid, "move_nach")
        with mock.patch.object(m, "_rueckkehr_ungeklaert", lambda *_: []):
            self.assertEqual(self.lauf("pruefen"), 0)
        self.assertEqual(self.ziel((self.liste()[0],), wie="aussortieren", art="werbung"), 0, self.aus)
        self.assertEqual(self.lauf("klaeren"), 0, self.aus)
        v, = self.eintraege().values()
        self.assertEqual((v["entscheidung"], v["status"]), ("aussortieren", "offen"))
        self.assertTrue(any(k.startswith("Haus|") for k in v["fruehere_instanzen"]))
        self.stimmig()

    def test_vermerk_gilt_nicht_mehr_wenn_die_mail_anders_wegkam(self):
        """Mit Release 16 einsortiert und von Hand verlegt, schon verbucht oder von Hand hin und her: Nichts wird umgebucht."""
        for fall in ("sortieren", "verbucht", "von Hand"):
            with self.subTest(fall):
                self.bereit()
                uid = self.leg("INBOX")
                self.verloren("Reisen", "INBOX", uid)
                vermerk = self.vermerke()
                if fall != "von Hand":
                    self.morgen()
                if fall == "sortieren":
                    self.assertEqual(self.lauf("pruefen"), 0)
                    self.assertEqual(self.ziel((self.liste()[0], "Haus")), 0)
                    self.assertEqual(self.lauf("sortieren", "--ausfuehren"), 0, self.aus)
                    self.nachholen("Haus", max(self.mails("Haus")), "Reisen")
                elif fall == "verbucht":  # Abbruch, bevor der Vermerk gelöscht war
                    self.um("Reisen", ("INBOX", uid))
                else:
                    self.nachholen("INBOX", uid, "INBOX")
                m.schreibe(self.z / "Umraeumen.json", vermerk)
                vorher = self.eintraege()
                self.assertEqual(self.lauf("klaeren"), 0, self.aus)
                self.assertIn("Nichts zu klären", self.aus)
                self.assertEqual(self.eintraege(), vorher)
                self.assertEqual(self.vermerke(), vermerk if fall == "von Hand" else {})

    def test_umraeumen_beendet_eine_verlorene_rueckholung_derselben_stelle(self):
        """Die Mail hat den Zielordner verlassen. Legt sie jemand später in die INBOX, war das nicht die alte Rückholung."""
        self.bereit()
        uid = self.aussortiert()
        self.zurueck_versuch("Gefiltert", uid, "move_vor")
        self.assertEqual(self.lauf("klaeren"), 0, self.aus)
        neu = self.um("Reisen", ("Gefiltert", uid))
        self.assertEqual(m.lade(self.z / "Freigaben.json", {}), {})
        self.nachholen("Reisen", neu, "INBOX")
        self.assertEqual(self.lauf("klaeren"), 0, self.aus)
        self.assertIn("Nichts zu klären", self.aus)

    def test_nutzer_klaert_als_erledigt(self):
        for eintrag in (True, False):
            with self.subTest(eintrag=eintrag):
                roh, *_, befehl = self.lage("umraeumen", eintrag)
                vorher = self.eintraege()
                self.s.abbruch_bei = "move_vor"
                self.lauf(*befehl)
                self.mails("Haus").clear()  # auf einem anderen Gerät endgültig gelöscht
                self.assertEqual(self.lauf("klaeren"), 1)
                k, = [k for k, v in self.eintraege().items() if "transfer" in v]
                self.assertEqual(self.lauf("klaeren", "--vorgang", k, "--als", "angekommen"), 1)
                self.assertEqual(self.lauf("klaeren", "--vorgang", k, "--als", "erledigt"), 0, self.aus)
                self.assertEqual(self.eintraege(), vorher)
                self.assertEqual(self.lauf("update-bereit"), 0)

    def test_klaeren_nach_umbenanntem_ordner_glaubt_keinem_zwilling(self):
        self.bereit()
        nfc, nfd = (unicodedata.normalize(f, "Verträge") for f in ("NFC", "NFD"))
        self.box(nfc, 90)
        uid = self.leg("Haus")
        fid = self.vorschau("Verträge", ("Haus", uid))
        self.s.abbruch_bei = "move_nach"
        self.aus_fuehren(fid, 1, "klaeren")
        self.s.ordner["Weg"] = self.s.ordner.pop(m.utf7_schreiben(nfc).decode())
        self.box(nfd, 90)
        self.mails(nfd)[20] = copy.deepcopy(self.mails("Weg")[20])
        self.assertEqual(self.lauf("klaeren"), 1)
        self.assertIn("--als erledigt", self.aus)

    def test_klaeren_glaubt_keinem_gleich_aussehenden_zielordner(self):
        """Der Zielordner steht unter seinem eingestellten Namen in der Liste, auch wenn er auf dem Server jetzt anders heißt."""
        nfc, nfd = (unicodedata.normalize(f, "Prüfen") for f in ("NFC", "NFD"))
        self.bereit(mehr={"zielordner": "Prüfen"})
        self.box(nfc, 90)
        self.assertEqual(self.lauf("zielordner"), 0, self.aus)
        fid = self.vorschau("Prüfen", ("Haus", self.leg("Haus")))
        self.s.abbruch_bei = "move_nach"
        self.aus_fuehren(fid, 1, "klaeren")
        self.s.ordner["Weg"] = self.s.ordner.pop(m.utf7_schreiben(nfc).decode())
        self.box(nfd, 90)
        self.mails(nfd)[20] = copy.deepcopy(self.mails("Weg")[20])
        self.assertEqual(self.lauf("klaeren"), 1, self.aus)
        self.assertIn("--als erledigt", self.aus)

    def test_freigabe_ist_vor_dem_ersten_move_verbraucht(self):
        self.bereit()
        fid, gesehen = self.vorschau("Reisen", ("Haus", self.einsortiert())), []

        def hook(b, rest, s, *_):
            if rest.startswith("UID MOVE"):
                gesehen.append((m.lade(self.z / "Freigaben.json", {}), [v for v in self.eintraege().values() if "transfer" in v]))
        self.s.hook = hook
        self.aus_fuehren(fid)
        (freigaben, (journal,)), = gesehen
        self.assertEqual(freigaben, {})
        # Ohne eigene Entscheidung rührt auch Release 16 den Journaleintrag nicht an. Die frühere steckt darin.
        self.assertNotIn("entscheidung", journal)
        self.assertEqual(journal["umraeumen"]["alt"]["entscheidung"], "behalten")

    def test_quellalarm_stoppt_den_lauf(self):
        for aktion in ("umraeumen", "zurueckholen"):
            with self.subTest(aktion):
                self.bereit()
                quelle, ziel = ("Haus", "Reisen") if aktion == "umraeumen" else ("Reisen", "Haus")
                a = self.leg("Haus")
                if aktion == "zurueckholen":
                    a = self.um("Reisen", ("Haus", a))
                b, fremd = self.leg(quelle), self.leg(quelle)
                self.s.hook = lambda bef, rest, s, name, akt: akt["mails"].pop(fremd, None) if rest.startswith("UID MOVE") else None
                if aktion == "umraeumen":
                    self.aus_fuehren(self.vorschau(ziel, (quelle, a), (quelle, b)), 1, "ALARM")
                    self.assertIn("1 Mail(s) nicht mehr bearbeitet", self.aus)
                else:
                    self.zurueck(quelle, a, code=1)
                    self.assertIn("ALARM", self.aus)
                self.s.hook = None
                self.assertEqual((set(self.mails(quelle)), len(self.mails(ziel))), ({b}, 1))
                self.stimmig()

    # 10: Herkunft nicht mehr da
    def test_herkunft_fehlt_ersetzt_oder_sieht_nur_gleich_aus(self):
        nfc, nfd = (unicodedata.normalize(f, "Verträge") for f in ("NFC", "NFD"))
        for fall in ("fehlt", "ersetzt", "zwilling"):
            for wann in ("vor", "nach"):
                with self.subTest(fall, wann=wann):
                    self.bereit()
                    self.box(nfc, 90)
                    neu = self.um("Reisen", ("Verträge", self.leg(nfc)))
                    if wann == "nach":
                        self.assertEqual(self.lauf("zurueckholen", "--ordner", "Reisen", "--uid", neu), 0)
                        mehr = ("--ausfuehren", "--freigabe", self.freigabe_id())
                    else:
                        mehr = ()
                    if fall == "ersetzt":
                        self.s.ordner[m.utf7_schreiben(nfc).decode()]["val"] = 91
                    else:
                        self.s.ordner.pop(m.utf7_schreiben(nfc).decode())
                        if fall == "zwilling":
                            self.box(nfd, 90)
                    vorher = self.eintraege()
                    self.s.befehle.clear()
                    self.assertEqual(self.lauf("zurueckholen", "--ordner", "Reisen", "--uid", neu, *mehr), 1)
                    self.assertIn("Mit umraeumen lässt sie sich", self.aus)
                    self.assertEqual((self.moves(), self.eintraege()), ([], vorher))
                    self.um("Haus", ("Reisen", neu))  # der genannte Ausweg

    # 13: Frist
    def test_frist_in_der_vorschau_und_beim_ausfuehren(self):
        self.bereit()
        posten = [("Haus", self.leg("Haus")) for _ in range(3)]
        d = self.z.parent / "u.json"
        d.write_text(json.dumps([{"ordner": o, "uid": u} for o, u in posten]), encoding="utf-8")
        echt, uhr = m.monotonic, [0.0]
        with mock.patch.object(m, "monotonic", lambda: echt() + uhr[0]):
            self.s.hook = lambda b, rest, s, *_: uhr.__setitem__(0, uhr[0] + 5000) if rest.startswith(f"UID FETCH {posten[1][1]} ") else None
            self.assertEqual(self.lauf("umraeumen", "--datei", d, "--ziel", "Reisen"), 1)
            self.assertIn("keine Freigabe", self.aus)
            self.assertEqual(m.lade(self.z / "Freigaben.json", {}), {})
            self.s.hook = None
            zeile = m._umraeum_zeile
            with mock.patch.object(m, "_umraeum_zeile", lambda *a: (zeile(*a), uhr.__setitem__(0, uhr[0] + 500))):  # nach der letzten Mail
                self.assertEqual(self.lauf("umraeumen", "--datei", d, "--ziel", "Reisen"), 1)
                self.assertIn("keine Freigabe", self.aus)
            fid = self.vorschau("Reisen", *posten)
            self.s.hook = lambda b, rest, s, *_: uhr.__setitem__(0, uhr[0] + 1500) if rest.startswith("UID MOVE") else None
            self.aus_fuehren(fid, 0, "Gesamtfrist erreicht.")
            self.assertIn("2 Mail(s) nicht mehr bearbeitet", self.aus)
        self.assertEqual((len(self.mails("Haus")), len(self.mails("Reisen"))), (2, 1))
        self.stimmig()
        rest = [("Haus", u) for u in self.mails("Haus")]
        fid = self.vorschau("Reisen", *rest)
        with mock.patch.object(m, "monotonic", lambda: echt() + uhr[0]):  # mitten im Lesen der ersten Mail
            self.s.hook = lambda b, rest, s, *_: uhr.__setitem__(0, uhr[0] + 1500) if rest.startswith("UID FETCH") else None
            self.aus_fuehren(fid, 0, "2 Mail(s) nicht mehr bearbeitet")
        self.assertEqual(self.moves(), [])

    def test_abgeschlossene_rettung_bleibt_abgeschlossen(self):
        """Die Freigabe einer erfolgten Rückholung blieb stehen. Umräumen darf sie nicht wieder als ungeklärt erscheinen lassen."""
        self.bereit()
        uid = self.aussortiert()
        with mock.patch.object(m, "_verbrauche_freigabe", side_effect=OSError(errno.ENOSPC, "voll")):
            self.zurueck("Gefiltert", uid, code=1)
        uid, = self.mails("INBOX")
        fid = self.vorschau("Reisen", ("INBOX", uid))
        self.assertEqual(list(m.lade(self.z / "Freigaben.json", {})), [fid])
        self.aus_fuehren(fid)
        self.stimmig()


class TestHaertung18(MailTestBasis):
    """Alte Testmails, nicht lesbare frühere Ordner, Höchstgrenze nach einem Absturz und die Vorschau von verschieben."""
    setUp = TestThemenordner.setUp
    neue_mail, stelle, inhalt, ordner_leer, frueherer_spam = (
        getattr(TestOrdnersuche, n) for n in ("neue_mail", "stelle", "inhalt", "ordner_leer", "frueherer_spam"))

    def moves(self):
        return [b for b in self.s.befehle if b.startswith("UID MOVE")]

    def zustand(self, name):
        return m.lade(self.z / f"{name}.json", {})

    # retten und zurueckholen bewegen keine Testmail, gleich aus welchem Test
    def test_keine_testmail_wird_gerettet_oder_zurueckgeholt(self):
        vorlage = m._testmail("ab" * 24, "Tue, 01 Dec 2026 10:00:00 +0000")
        formen = {"vorlage": vorlage, "mit Zeilenende": vorlage + b"\r\n", "verändert": vorlage + b"Zusatz\r\n",
                  "Betreff umgebrochen": vorlage.replace(b"MOVE test ab", b"MOVE\r\n\ttest ab"),
                  "Betreff ergänzt": vorlage.replace(b"Subject: ", b"Subject: [Spam] "),
                  "ohne Message-ID": re.sub(rb"Message-ID: [^\r]+\r\n", b"", vorlage)}
        self.assertEqual(len(set(formen.values())), 6)
        for aktion, quelle in (("retten", "Junk"), ("zurueckholen", "Gefiltert")):
            for form, roh in formen.items():
                for nachweis in (False, True):
                    with self.subTest(aktion=aktion, form=form, nachweis=nachweis):
                        self.start()
                        if nachweis:  # gehört zu einer anderen Testmail
                            m.schreibe(self.z / "MoveNachweis.json", {"sha256": "0" * 64, "phase": "abgebrochen"})
                        self.s.neu(quelle, roh)
                        self.assertEqual(self.lauf(aktion, "--uid", 1), 1, self.aus)
                        self.assertIn("Testmail", self.aus)
                        self.assertIn("klaeren --anker", self.aus)
                        self.assertEqual(self.zustand("Freigaben"), {})
                        # Auch eine Freigabe aus der früheren Fassung führt nicht mehr zu einer Bewegung.
                        with mock.patch.object(m, "_testmail_vorlage", lambda _: None), mock.patch.object(m, "_von_testadresse", lambda _: False):
                            self.assertEqual(self.lauf(aktion, "--uid", 1), 0, self.aus)
                        frei = self.zustand("Freigaben")
                        self.assertEqual(self.lauf(aktion, "--uid", 1, "--ausfuehren", "--freigabe", self.freigabe_id()), 1)
                        self.assertIn("Testmail", self.aus)
                        self.assertEqual((self.moves(), self.zustand("Freigaben"), self.inhalt(quelle)), ([], frei, 1))

    def test_gewoehnliche_mail_mit_aehnlichem_betreff_geht_weiter(self):
        for aktion, quelle in (("retten", "Junk"), ("zurueckholen", "Gefiltert")):
            for von, betreff in (("Amt <a@amt.test>", "Muse MOVE test"), ("Check <check@example.invalid>", "Bericht"),
                                 ("Amt <a@amt.test>", "Muse MOVE test " + "ab" * 24),
                                 ('"check@example.invalid" <team@beispiel.test>', "Muse MOVE Testergebnisse"),
                                 ('"check@example.invalid" <team@beispiel.test>', "Muse MOVE test " + "ab" * 24),
                                 ("Projekt <check@example.invalid.de>", "Muse MOVE Testbericht"),
                                 ("Projekt <check@example.invalid.de>", "Muse MOVE test " + "ab" * 24),
                                 ("Team <team@beispiel.test> (Kontakt (alt) check@example.invalid)", "Muse MOVE Testergebnisse"),
                                 ("Info <info!check@example.invalid>", "AW: Muse MOVE Testergebnisse")):
                with self.subTest(aktion=aktion, betreff=betreff):
                    self.start()
                    self.s.neu(quelle, mail(von, betreff))
                    self.assertEqual(self.lauf(aktion, "--uid", 1), 0, self.aus)
                    self.assertEqual(self.lauf(aktion, "--uid", 1, "--ausfuehren", "--freigabe", self.freigabe_id()), 0, self.aus)
                    self.assertEqual(self.inhalt("INBOX"), 1)

    def test_veraenderte_testmail_bleibt_bei_allen_drei_befehlen_liegen(self):
        k = "ab" * 24
        vorlage = m._testmail(k, "Tue, 01 Dec 2026 10:00:00 +0000").decode("ascii")
        ohne = re.sub(r"Message-ID: [^\r]+\r\n", "", vorlage)
        betreff, von = f"Muse MOVE test {k}", "Mail check <check@example.invalid>"
        formen = {"ohne Message-ID, Zusatz dahinter": ohne.replace(betreff, betreff + " (Archiv)"),
                  "ohne Message-ID, Zusatz davor": ohne.replace(betreff, "WG: " + betreff),
                  "ohne Message-ID, Kennung gekürzt": ohne.replace(betreff, betreff[:30]),
                  "ohne Message-ID, Zusatz davor, ohne Kennung": ohne.replace(betreff, "WG: Muse MOVE test"),
                  "nur Kennung in der Message-ID": vorlage.replace(betreff, "Archiv").replace(f"<{k}@", f"<archiv_{k}@"),
                  "nur Kennung im Betreff": ohne.replace(betreff, f"Archiv_{k}_"),
                  "zweiter Absender": vorlage.replace(von, von + ", Archiv <archiv@beispiel.test>"),
                  "Testadresse als zweiter Absender": ohne.replace(von, '"Archiv, neu" <archiv@beispiel.test>, ' + von),
                  "Anzeigename mit Komma": ohne.replace(von, "Mail, check <check@example.invalid>"),
                  "Anzeigename mit Anführungszeichen": ohne.replace(von, '"Mail \\"check" <check@example.invalid>'),
                  "nur die Adresse, groß": ohne.replace(von, "CHECK@EXAMPLE.INVALID"),
                  "Adresse in Anführungszeichen": ohne.replace(von, 'Mail check <"check"@example.invalid>'),
                  "Leerzeichen am @": ohne.replace(von, "Mail check <check @ example.invalid>"),
                  "Kommentar am @": ohne.replace(von, "Mail check <check(neu)@example.invalid>"),
                  "Umbruch am @": ohne.replace(von, "Mail check <check\r\n @example.invalid>"),
                  "zweite Absenderzeile": ohne.replace("From: ", "From: Archiv <archiv@beispiel.test>\r\nFrom: "),
                  "Zeichen direkt an der Kennung": vorlage.replace(betreff, "Archiv").replace(f"<{k}@", f"<a{k}@")}
        self.assertEqual(len({vorlage, ohne, *formen.values()}), 19)
        for befehl, quelle in (("retten", "Junk"), ("zurueckholen", "Gefiltert"), ("umraeumen", "Haus")):
            for form, roh in formen.items():
                with self.subTest(befehl=befehl, form=form):
                    self.start()
                    for name in ("Haus", "Reisen"):
                        self.ordner_leer(name, uid=1)
                    self.s.neu(quelle, roh.encode("ascii"))
                    mehr = ("--ordner", "Haus", "--ziel", "Reisen") if befehl == "umraeumen" else ()
                    self.assertEqual(self.lauf(befehl, "--uid", 1, *mehr), 1, self.aus)
                    self.assertIn("Testmail", self.aus)
                    self.assertEqual((self.moves(), self.zustand("Freigaben"), self.inhalt(quelle)), ([], {}, 1))

    def test_testadresse_zaehlt_nur_als_wirklicher_absender(self):
        vorlage = m._testmail("ab" * 24, "Tue, 01 Dec 2026 10:00:00 +0000")
        for von in ('"check@example.invalid" <team@beispiel.test>', '"Team, check@example.invalid" <team@beispiel.test>',
                    '"Team \\" check@example.invalid" <team@beispiel.test>', "=?utf-8?q?check=40example=2Einvalid?= <team@beispiel.test>", "=?utf-8?q?check@example.invalid?= <team@beispiel.test>",
                    "Team <team@beispiel.test> (check@example.invalid)", "Team <check@example.invalid.de>",
                    "Team <mein.check@example.invalid>", "Team <info!check@example.invalid>",
                    "Team <team@beispiel.test> (Kontakt (alt) check@example.invalid)", "Team <team@beispiel.test>"):
            with self.subTest(von=von):
                self.assertFalse(m._von_testadresse(vorlage.replace(b"Mail check <check@example.invalid>", von.encode("ascii"))))
        self.assertTrue(m._von_testadresse(vorlage))

    def test_umraeumen_behaelt_zusaetzlich_die_regel_aus_release_17(self):
        for von, haelt in (("Mail check <check@example.invalid>", True), ('Mail " check <check@example.invalid>', True),
                           ('"check@example.invalid" <team@beispiel.test>', True), ("Team <check@example.invalid.de>", True),
                           ("Team <team@beispiel.test> (check@example.invalid)", False), ("Team <team@beispiel.test>", False)):
            for betreff, passt in (("Muse MOVE test", True), ("Muse MOVE Testbericht", True), ("Bericht", False)):
                with self.subTest(von=von, betreff=betreff):
                    self.start()
                    for name in ("Haus", "Reisen"):
                        self.ordner_leer(name, uid=1)
                    self.s.neu("Haus", mail(von, betreff))
                    self.assertEqual(self.lauf("umraeumen", "--uid", 1, "--ordner", "Haus", "--ziel", "Reisen"), int(haelt and passt), self.aus)
                    self.assertEqual("das ist eine Testmail" in self.aus, haelt and passt, self.aus)
                    self.assertEqual((self.moves(), self.inhalt("Haus")), ([], 1))

    # Ein nicht lesbarer früherer Ordner hält pruefen nicht auf
    def verloren(self, aktion, vorher=None):
        """Rettung oder Rückholung, der MOVE geht verloren, klaeren trägt „nicht bewegt“ ein. Liefert den früheren Ordner."""
        self.start()
        self.s.neu("INBOX", vorher or mail("Fremd <f@x.test>", "Bleibt da"))
        quelle = "Gefiltert"
        if aktion == "retten":
            quelle = "Mappe"
            self.s.ordner[quelle] = self.s.ordner.pop("Junk")
        self.s.neu(quelle, mail("Amt <a@amt.test>", "Wichtig"))
        self.assertEqual(self.lauf(aktion, "--uid", 1), 0, self.aus)
        self.s.abbruch_bei = "move_vor"
        self.assertEqual(self.lauf(aktion, "--uid", 1, "--ausfuehren", "--freigabe", self.freigabe_id()), 1)
        self.assertEqual(self.lauf("klaeren"), 0, self.aus)
        self.assertIn("wurde nicht bewegt", self.aus)
        if aktion == "retten":  # Der Spamordner hat seither gewechselt.
            self.s.ordner[quelle]["attrs"] = []
            self.ordner_leer("Junk", 70, 1, [r"\Junk"])
        return quelle

    def gesperrt(self, name, antwort="NO"):
        echt = m.imaplib.IMAP4.select

        def select(c, ordner="INBOX", readonly=False):
            if str(ordner).strip('"') != name:
                return echt(c, ordner, readonly)
            if isinstance(antwort, Exception):
                raise antwort
            if antwort == "BAD":
                raise m.imaplib.IMAP4.error("EXAMINE command error: BAD")
            return "NO", [b"nicht verfuegbar"]
        return mock.patch.object(m.imaplib.IMAP4, "select", select)

    def betreffe(self):
        return [e["betreff"] for e in self.liste()]

    def test_nicht_lesbarer_frueherer_ordner_haelt_pruefen_nicht_auf(self):
        for aktion, status in (("retten", "gerettet"), ("zurueckholen", "zurueckgeholt")):
            for antwort in ("NO", "BAD"):
                for mitten in (False, True):
                    with self.subTest(aktion=aktion, antwort=antwort, mitten=mitten):
                        quelle = self.verloren(aktion)

                        def ankommen():
                            if self.s.ordner[quelle]["mails"]:
                                self.s.neu("INBOX", self.s.ordner[quelle]["mails"].pop(1)[0])
                        with self.gesperrt(quelle, antwort):
                            self.assertEqual(self.lauf("pruefen"), 0, self.aus)
                            self.assertEqual(self.betreffe(), ["Bleibt da"])
                            self.assertNotIn("ZURÜCKGESTELLT", self.aus)
                            # Der Server holt den MOVE nach, vor dem Lauf oder erst währenddessen.
                            if mitten:
                                self.s.hook = lambda b, rest, s, name, akt: ankommen() if name == "INBOX" and rest == "UID SEARCH ALL" else None
                            else:
                                ankommen()
                            for _ in range(2):
                                self.assertEqual(self.lauf("pruefen"), 0, self.aus)
                                self.assertEqual(self.betreffe(), ["Bleibt da"])
                                self.assertIn("ZURÜCKGESTELLT", self.aus)
                                self.assertIn("höchstens sieben Tage", self.aus)
                                self.assertEqual([e["betreff"] for e in self.zustand("Pruefliste")["zurueckgestellt"]], ["Wichtig"])
                            self.s.hook = None
                            self.assertEqual(self.lauf("klaeren"), 0, self.aus)
                            self.assertIn("1 frühere Rettung(en) oder Rückholung(en) gerade nicht prüfbar", self.aus)
                            self.assertIn("Sonst nichts zu klären.", self.aus)
                            self.assertFalse([v for v in self.zustand("Verlauf").values() if v.get("betreff") == "Wichtig"])
                            # Eine andere Mail lässt sich weiter retten.
                            self.s.neu("Junk", mail("Bank <b@bank.test>", "Andere"))
                            self.assertEqual(self.lauf("retten", "--uid", max(self.s.ordner["Junk"]["mails"])), 0, self.aus)
                        self.assertEqual(self.lauf("pruefen"), 0, self.aus)
                        self.assertIn("verspätet", self.aus)
                        self.assertNotIn("Wichtig", self.betreffe())
                        v, = (v for v in self.zustand("Verlauf").values() if v.get("betreff") == "Wichtig")
                        self.assertEqual((v["status"], v["ordner"], v["uid"]), (status, "INBOX", 2))
                        self.assertEqual(self.lauf("klaeren"), 0, self.aus)
                        self.assertNotIn("nicht prüfbar", self.aus)
                        self.assertEqual(len(self.moves()), 1)

    def test_zurueckgestellt_wird_nur_was_zurueckgekehrt_sein_kann(self):
        gleich = mail("Amt <a@amt.test>", "Wichtig")
        quelle = self.verloren("zurueckholen", vorher=gleich)
        with self.gesperrt(quelle):
            self.assertEqual(self.lauf("pruefen"), 0, self.aus)
            self.assertEqual((self.betreffe(), self.zustand("Pruefliste")["zurueckgestellt"]), (["Wichtig"], []))  # lag schon vorher da
            self.s.neu("INBOX", gleich)
            self.assertEqual(self.lauf("pruefen"), 0, self.aus)
            self.assertEqual(([e["uid"] for e in self.liste()], [e["uid"] for e in self.zustand("Pruefliste")["zurueckgestellt"]]), ([1], [2]))
            # Andere Kennung der INBOX: Der gemerkte Stand sagt nichts mehr.
            self.s.ordner["INBOX"]["val"] = 77
            self.assertEqual(self.lauf("pruefen"), 0, self.aus)
            self.assertEqual(len(self.liste()), 2)
            self.s.ordner["INBOX"]["val"] = 1
            # Nach sieben Tagen wird nicht mehr nachgesehen.
            reg = self.zustand("Freigaben")
            for f in reg.values():
                f["move_versucht"]["zeit_utc"] = "2020-01-01T00:00:00+00:00"
            m.schreibe(self.z / "Freigaben.json", reg)
            self.assertEqual(self.lauf("pruefen"), 0, self.aus)
            self.assertEqual(len(self.liste()), 2)

    def test_lesbarer_ordner_stellt_eine_kopie_nicht_zurueck(self):
        self.verloren("zurueckholen")
        self.s.neu("INBOX", mail("Amt <a@amt.test>", "Wichtig"))  # Das Original liegt nachweislich noch im alten Ordner.
        self.assertEqual(self.lauf("pruefen"), 0, self.aus)
        self.assertEqual(sorted(self.betreffe()), ["Bleibt da", "Wichtig"])

    def test_verbindungsende_beim_nachsehen_der_rettung_bleibt_ein_fehler(self):
        quelle = self.verloren("zurueckholen")
        vorher = self.zustand("Freigaben")
        for fehler in (m.imaplib.IMAP4.abort("weg"), m.LaufzeitAbgelaufen("Frist"), ConnectionResetError("weg")):
            with self.subTest(type(fehler).__name__), self.gesperrt(quelle, fehler):
                self.assertEqual(self.lauf("pruefen"), 1, self.aus)
        self.assertEqual(self.zustand("Freigaben"), vorher)

    # Höchstgrenze
    WEGE = (("verschieben", "aussortieren", None, "Gefiltert"), ("sortieren", "behalten", "Haus", "Haus"))

    def viele(self, was, thema, n):
        """Ein pruefen, dann n Mails entscheiden. Danach ist die Höchstgrenze frisch."""
        self.start()
        self.stelle(themenordner=["Haus"])
        for i in range(n):
            self.s.neu("INBOX", mail("Shop <a@shop.test>", f"Nr {i:02}"))
        self.assertEqual(self.lauf("pruefen"), 0, self.aus)
        d = self.z.parent / "e.json"
        d.write_text(json.dumps([{"instanz_id": e["instanz_id"], "sha256": e["sha256"], "entscheidung": was, "grund": "Test",
                                  "art": "rechnung" if thema else "werbung", **({"zielordner": thema} if thema else {})}
                                 for e in self.liste()]), encoding="utf-8")
        self.assertEqual(self.lauf("entscheiden", "--datei", d), 0, self.aus)

    def test_hoechstgrenze_haelt_auch_nach_einem_absturz(self):
        for befehl, was, thema, ziel in self.WEGE:
            for art in ("move_vor", "move_nach", "prozess"):
                with self.subTest(befehl, art=art):
                    self.viele(was, thema, 23)
                    if art == "prozess":
                        def weg(*_):
                            raise Abbruch
                        with mock.patch.object(m, "_parse_copyuid", weg), self.assertRaises(Abbruch):
                            self.lauf(befehl, "--ausfuehren")
                    else:
                        self.s.abbruch_bei = art
                        self.assertEqual(self.lauf(befehl, "--ausfuehren"), 1, self.aus)
                    self.assertEqual(self.zustand("Lauf")["bewegt"], 1)
                    self.assertEqual(self.lauf("klaeren"), 0, self.aus)
                    for _ in range(2):
                        self.assertEqual(self.lauf(befehl, "--ausfuehren"), 0, self.aus)
                    self.assertEqual((len(self.moves()), self.zustand("Lauf")["bewegt"]), (20, 20))
                    self.assertEqual(self.inhalt(ziel), 19 if art == "move_vor" else 20)
                    self.assertEqual(self.lauf("pruefen"), 0, self.aus)
                    self.assertEqual(self.lauf(befehl, "--ausfuehren"), 0, self.aus)
                    self.assertEqual((self.inhalt("INBOX"), self.inhalt(ziel)), (0, 23))

    def test_gezaehlt_wird_vor_dem_senden_und_nur_was_gesendet_wird(self):
        for befehl, was, thema, ziel in self.WEGE:
            with self.subTest(befehl):
                self.viele(was, thema, 3)
                self.s.ordner["INBOX"]["mails"][1][1].add(r"\Flagged")
                stand = []
                self.s.hook = lambda b, rest, s, name, akt: stand.append(self.zustand("Lauf")["bewegt"]) if rest.startswith("UID MOVE") else None
                self.lauf(befehl, "--ausfuehren")
                self.assertEqual((stand, self.zustand("Lauf")["bewegt"], self.inhalt(ziel)), ([1, 2], 2, 2))

    def test_ohne_gespeicherten_zaehler_wird_nichts_gesendet(self):
        for befehl, was, thema, ziel in self.WEGE:
            for ab in (1, 2):  # Der Zähler scheitert bei der ersten oder erst bei der zweiten Mail.
                with self.subTest(befehl, ab=ab):
                    self.viele(was, thema, 2)
                    echt, zahl = m.schreibe, []

                    def voll(pfad, inhalt):
                        if pfad.name == "Lauf.json":
                            zahl.append(1)
                            if len(zahl) >= ab:
                                raise OSError(28, "kein Platz")
                        return echt(pfad, inhalt)
                    with mock.patch.object(m, "schreibe", voll):
                        self.assertEqual(self.lauf(befehl, "--ausfuehren"), 1, self.aus)
                    self.assertIn("Kein freier Speicherplatz", self.aus)
                    self.assertNotIn("Verbindungsabbruch", self.aus)
                    self.assertEqual((len(self.moves()), self.inhalt("INBOX"), self.inhalt(ziel)), (ab - 1, 3 - ab, ab - 1))
                    self.assertFalse([v for v in self.zustand("Verlauf").values() if v.get("transfer")])
                    self.assertEqual(self.lauf("update-bereit"), 0, self.aus)
                    # Die Vormerkung gilt weiter, ohne neue Entscheidung.
                    self.assertEqual(self.lauf(befehl, "--ausfuehren"), 0, self.aus)
                    self.assertEqual((len(self.moves()), self.inhalt(ziel), self.zustand("Lauf")["bewegt"]), (2, 2, 2))

    def test_volle_platte_beim_journal_heisst_nicht_verbindungsabbruch(self):
        for befehl, was, thema, ziel in self.WEGE:
            with self.subTest(befehl):
                self.viele(was, thema, 1)
                echt, schon = m.schreibe, []

                def voll(pfad, inhalt):
                    if pfad.name == "Verlauf.json" and not schon:
                        schon.append(1)
                        raise OSError(28, "kein Platz")
                    return echt(pfad, inhalt)
                with mock.patch.object(m, "schreibe", voll):
                    self.assertEqual(self.lauf(befehl, "--ausfuehren"), 1, self.aus)
                self.assertIn("kein freier Speicherplatz", self.aus)
                self.assertNotIn("Verbindungsabbruch", self.aus)
                self.assertEqual(self.lauf("klaeren"), 0, self.aus)
                self.assertEqual(self.lauf(befehl, "--ausfuehren"), 0, self.aus)
                self.assertEqual((len(self.moves()), self.inhalt(ziel)), (1, 1))

    def test_defekter_index_wird_beim_namen_genannt(self):
        quelle = self.verloren("zurueckholen")
        self.s.neu("INBOX", self.s.ordner[quelle]["mails"].pop(1)[0])
        index = self.z / "UidIndex.json"
        index.unlink(missing_ok=True)
        index.mkdir()
        for befehl in ("klaeren", "pruefen"):
            self.assertEqual(self.lauf(befehl), 1, self.aus)
            self.assertIn("UidIndex.json ist kein regulärer Zwischenspeicher", self.aus)
            self.assertNotIn("nicht prüfbar", self.aus)
        index.rmdir()
        self.assertEqual(self.lauf("klaeren"), 0, self.aus)
        self.assertIn("verspätet", self.aus)
        for befehl, was, thema, ziel in self.WEGE:
            with self.subTest(befehl):
                self.viele(was, thema, 1)
                index = self.z / "UidIndex.json"
                index.unlink()
                index.mkdir()
                self.assertEqual(self.lauf(befehl), 0, self.aus)
                self.assertIn("1 Mail", self.aus)

    # Vorschau von verschieben
    def test_vorschau_ohne_mails_aus_frueherem_spamordner(self):
        alt = self.frueherer_spam("aussortieren")
        zusatz = "1 vorgemerkte Mail(s) liegen weder im Posteingang noch im aktuellen Spamordner"
        self.s.befehle.clear()
        self.neue_mail("Neu", "aussortieren")
        self.neue_mail("Spam", "aussortieren", "Junk")
        vorher = (self.z / "Verlauf.json").read_bytes()
        self.s.befehle.clear()
        self.assertEqual(self.lauf("verschieben"), 0, self.aus)
        self.assertIn("2 Mails würden", self.aus)
        self.assertIn(zusatz, self.aus)
        self.assertEqual([x in self.aus for x in ("| Alt", "| Neu", "| Spam")], [False, True, True])
        self.assertEqual(self.lauf("verschieben", "--nur-instanz", alt), 0, self.aus)
        self.assertIn("Nichts zu verschieben.", self.aus)
        self.assertIn(zusatz, self.aus)
        self.assertEqual((self.s.befehle, (self.z / "Verlauf.json").read_bytes()), ([], vorher))  # ohne Anmeldung, ohne Änderung
        self.assertEqual(self.lauf("verschieben", "--ausfuehren"), 0, self.aus)
        self.assertEqual((len(self.moves()), self.inhalt("Mappe")), (2, 1))
        self.assertEqual(self.lauf("verschieben"), 0, self.aus)
        self.assertNotIn("vorgemerkte Mail(s)", self.aus)

    def test_vorschau_von_sortieren_ohne_mails_aus_frueherem_spamordner(self):
        alt = self.frueherer_spam("behalten", "Haus")
        zusatz = "1 vorgemerkte Mail(s) liegen weder im Posteingang noch im aktuellen Spamordner"
        self.neue_mail("Neu", "behalten", thema="Haus")
        vorher = (self.z / "Verlauf.json").read_bytes()
        self.s.befehle.clear()
        self.assertEqual(self.lauf("sortieren"), 0, self.aus)
        self.assertIn("1 Mail(s) würden einsortiert.", self.aus)
        self.assertIn(zusatz, self.aus)
        self.assertEqual([x in self.aus for x in ("| Alt", "| Neu")], [False, True])
        self.assertEqual(self.lauf("sortieren", "--nur-instanz", alt), 0, self.aus)
        self.assertIn("Nichts einzusortieren.", self.aus)
        self.assertIn(zusatz, self.aus)
        self.assertNotIn("Noch nicht benutzt", self.aus)
        self.assertEqual((self.s.befehle, (self.z / "Verlauf.json").read_bytes()), ([], vorher))
        self.assertEqual(self.lauf("sortieren", "--ausfuehren"), 0, self.aus)
        self.assertEqual((len(self.moves()), self.inhalt("Mappe"), self.inhalt("Haus")), (1, 1, 1))

    def test_vorschau_zeigt_alles_wenn_der_spamordner_nicht_bekannt_ist(self):
        self.frueherer_spam("aussortieren")
        self.neue_mail("Neu", "aussortieren")
        index = self.zustand("UidIndex")
        ohne = {k: v for k, v in index.items() if k != "_spamordner"}  # so schreibt ihn Release 17
        for name, inhalt in (("Release 17", ohne), ("anderes Konto", {**index, "_konto": "0" * 64}), ("defekt", "{")):
            with self.subTest(name):
                m.schreibe(self.z / "UidIndex.json", inhalt)
                self.assertEqual(self.lauf("verschieben"), 0, self.aus)
                self.assertIn("2 Mails würden", self.aus)
                self.assertNotIn("vorgemerkte Mail(s)", self.aus)

    def test_vorschau_ohne_spamordner_und_mit_begonnener_bewegung(self):
        self.frueherer_spam("aussortieren")
        del self.s.ordner["Junk"]
        self.neue_mail("Neu", "aussortieren")
        self.assertEqual(self.zustand("UidIndex")["_spamordner"], "")
        self.assertEqual(self.lauf("verschieben"), 0, self.aus)
        self.assertIn("1 Mail würde", self.aus)
        # Eine begonnene Bewegung bleibt sichtbar, gleich aus welchem Ordner.
        verlauf = self.zustand("Verlauf")
        for v in verlauf.values():
            if v["ordner"] == "Mappe":
                v.update(status="in_arbeit", transfer={"phase": "vor_move"})
        m.schreibe(self.z / "Verlauf.json", verlauf)
        self.assertEqual(self.lauf("verschieben"), 0, self.aus)
        self.assertIn("2 Mails würden", self.aus)

    def test_anleitung_nennt_klaeren_ohne_gesamtfrist(self):
        text = (Path(m.__file__).parent / "BETRIEB.md").read_text(encoding="utf-8")
        self.assertIn("Ohne Gesamtfrist laufen `klaeren`,", text)
        self.verloren("zurueckholen")
        with mock.patch.object(m, "MAX_LAUFZEIT", 0.0):
            self.assertEqual(self.lauf("klaeren"), 0, self.aus)
            self.assertEqual(self.lauf("pruefen"), 1, self.aus)


class TestICloudAblage(MailTestBasis):
    """ablageziel icloud: Der Assistent legt ab und liest zurück, das Programm vergleicht nur."""
    PDF = b"%PDF-1.4"
    GANZ = b"%PDF-1.4\n1 0 obj\n%%EOF\n"

    def post(self, betreff, name):
        """Mail mit einem PDF, das alle geprüften Merkmale hat."""
        alt, neu = (m.base64.b64encode(x) for x in (self.PDF, self.GANZ))
        roh = mail("Shop <r@shop.test>", betreff, anhang=name)
        self.assertEqual(roh.count(alt), 1)
        return roh.replace(alt, neu)

    def setUp(self):
        TestThemenordner.setUp(self)
        p = mock.patch.multiple(m, ABLAGEZIEL="dropbox", _ICLOUD=m.inventar.Spec("icloud", "/"))
        p.start()
        self.addCleanup(p.stop)

    def stelle(self, ziel="icloud", **mehr):
        m.schreibe(self.z / "einstellungen.json", {"sortieren": "automatisch", "themenordner": ["Haus"], "ablageziel": ziel,
                                                   "icloud_ausschluss": [["Privat", "Zugangsdaten"]], **mehr})

    def bereit(self, name="Rechnung.pdf", ziel="icloud", roh=None):
        self.start()
        self.stelle(ziel)
        self.s.neu("INBOX", roh or mail("Shop <r@shop.test>", "Rechnung", anhang=name))
        self.assertEqual(self.lauf("pruefen"), 0, self.aus)
        TestThemenordner.ziel(self, (self.liste()[0], "Haus"), art="rechnung")
        return self.anhang()

    def anhang(self, *args, rc=0, uid=1):
        self.assertEqual(self.lauf("anhaenge", "--ordner", "INBOX", "--uid", uid, *args), rc, self.aus)
        return json.loads(self.aus.split("\nHinweis")[0])[0] if not rc else None

    def journal(self):
        return m.lade(self.z / "AnhangJournal.json", {})

    def kopie(self, daten=PDF, name="kopie.pdf"):
        p = self.z.parent / (self.z.name + "-" + name)
        p.unlink(missing_ok=True)
        p.write_bytes(daten)
        self.addCleanup(p.unlink, missing_ok=True)
        return p

    def melde(self, e, kopie=None, **felder):
        b = {"sha256": e["sha256"], "status": "abgelegt", "icloud_pfad": "/Finanzen/2027/Rechnung.pdf", "size": 8, **felder}
        (self.z / "beleg.json").write_text(json.dumps([{k: v for k, v in b.items() if v is not ...}]), encoding="utf-8")
        return self.lauf("anhang-fertig", "--datei", self.z / "beleg.json", *(("--rueckdownload", kopie) if kopie else ()))

    def test_ablage_gilt_erst_mit_zurueckgelesener_datei(self):
        e = self.bereit()
        self.assertEqual(e["status"], "offen")
        self.assertIn("Ablageziel ist iCloud Drive", self.aus)
        self.assertNotIn("Dropbox", self.aus)
        self.assertEqual(self.lauf("sortieren", "--ausfuehren"), 0, self.aus)
        self.assertIn(1, self.s.ordner["INBOX"]["mails"])
        kopie = self.kopie()
        self.assertEqual(self.melde(e, kopie), 0, self.aus)
        self.assertIn("abgelegt: Rechnung.pdf -> /Finanzen/2027/Rechnung.pdf", self.aus)
        j = self.journal()[e["sha256"]]
        self.assertEqual((j["status"], j["ziel"], j["icloud_pfad"]), ("abgelegt", "icloud", "/Finanzen/2027/Rechnung.pdf"))
        self.assertFalse({"dropbox_pfad", "dropbox_id", "id", "rev"} & set(j))
        self.assertFalse(Path(e["datei"]).exists())
        self.assertEqual(kopie.read_bytes(), self.PDF)
        self.assertEqual(self.lauf("anhaenge-offen"), 0)
        self.assertIn("0 Mails", self.aus)
        self.assertEqual(self.melde(e, kopie), 0, self.aus)  # derselbe Beleg noch einmal ändert nichts
        self.assertEqual({k: v for k, v in self.journal()[e["sha256"]].items() if k != "am_utc"},
                         {k: v for k, v in j.items() if k != "am_utc"})
        e = self.anhang()
        self.assertEqual(e["hinweis"], "iCloud Drive: /Finanzen/2027/Rechnung.pdf")
        self.assertNotIn("datei", e)
        self.assertEqual(self.lauf("sortieren", "--ausfuehren"), 0, self.aus)
        self.assertNotIn(1, self.s.ordner["INBOX"]["mails"])
        self.assertEqual(len(self.s.ordner["Haus"]["mails"]), 1)

    def test_ungueltige_belege_aendern_nichts(self):
        e = self.bereit()
        datei, gut = Path(e["datei"]), self.kopie()
        falsch, kurz = self.kopie(b"%PDF-1.3", "falsch.pdf"), self.kopie(b"%PDF", "kurz.pdf")
        verweis, hart, doppelt = (self.z / f"{n}.pdf" for n in ("verweis", "hart", "doppelt"))
        verweis.symlink_to(gut)
        os.link(datei, hart)
        os.link(self.kopie(name="zweite.pdf"), doppelt)
        vorher = self.journal()
        for name, kopie, felder in (
                ("ohne zurückgelesene Datei", None, {}), ("auch mit Prüfsumme", None, {"content_hash": e["content_hash"]}),
                ("anderer Inhalt", falsch, {}), ("zu kurz", kurz, {}), ("zu kurz, passende Angabe", kurz, {"size": 4}),
                ("falsche Größe", gut, {"size": 9}), ("Größe fehlt", gut, {"size": ...}), ("Größe als Text", gut, {"size": "8"}), ("Größe mit Komma", gut, {"size": 8.0}),
                ("Arbeitskopie", datei, {}), ("Verweis", verweis, {}), ("harter Verweis", hart, {}), ("doppelt verknüpft", doppelt, {}),
                ("Datei fehlt", self.z / "fehlt.pdf", {}), ("falsche Prüfsumme", gut, {"content_hash": "0" * 64}),
                ("Pfad fehlt", gut, {"icloud_pfad": ...}), ("Pfad ist keine Zeichenkette", gut, {"icloud_pfad": ["/a.pdf"]}),
                ("relativ", gut, {"icloud_pfad": "Finanzen/a.pdf"}), ("oberste Ebene", gut, {"icloud_pfad": "/"}),
                ("nach oben", gut, {"icloud_pfad": "/Finanzen/../Privat/a.pdf"}), ("Steuerzeichen", gut, {"icloud_pfad": "/a\u202efdp.exe"}),
                ("gesperrt", gut, {"icloud_pfad": "/Privat/Zugangsdaten/a.pdf"}),
                ("gesperrt, andere Schreibweise", gut, {"icloud_pfad": "/PRIVAT/zugangsdaten/tief/a.pdf"}),
                ("Beleg für Dropbox", gut, {"icloud_pfad": ..., "dropbox_pfad": "/R.pdf", "rev": "1"}),
                ("beide Ziele", gut, {"dropbox_pfad": "/R.pdf", "rev": "1"}),
                ("schon in Dropbox", gut, {"status": "schon_in_dropbox"}), ("unbekannter Status", gut, {"status": "fertig"})):
            with self.subTest(name):
                if name == "Arbeitskopie":
                    hart.unlink()  # sonst stoppt schon die Zahl der Verweise
                if name == "harter Verweis":
                    os.link(datei, hart)
                self.assertEqual(self.melde(e, kopie, **felder), 1, self.aus)
                self.assertEqual("passt nicht zum eingestellten Ablageziel icloud" in self.aus,
                                 name in ("Beleg für Dropbox", "beide Ziele", "schon in Dropbox"), self.aus)
                self.assertEqual(self.journal(), vorher)
                self.assertTrue(datei.exists())
        hart.unlink()
        self.assertEqual(self.melde(e, gut), 0, self.aus)

    def test_mehrere_ablagen_brauchen_je_einen_aufruf(self):
        e = self.bereit()
        b = {"status": "abgelegt", "icloud_pfad": "/a.pdf", "size": 8}
        (self.z / "b.json").write_text(json.dumps([{**b, "sha256": e["sha256"]}, {**b, "sha256": "0" * 64}]), encoding="utf-8")
        self.assertEqual(self.lauf("anhang-fertig", "--datei", self.z / "b.json", "--rueckdownload", self.kopie()), 1)
        self.assertEqual(self.lauf("anhang-fertig", "--datei", self.z / "b.json"), 1)
        self.assertIn("je Aufruf ein Beleg", self.aus)
        self.assertEqual(self.journal()[e["sha256"]]["status"], "offen")

    def test_nur_pdf_und_bilder_ohne_rueckfrage(self):
        pdf, ton = self.GANZ, b"\0\0\0\x1cftypM4A \0\0\0\0mdat"
        png = b"\x89PNG\r\n\x1a\n\0\0\0\rIHDR....\0\0\0\0IEND\xaeB`\x82"
        bilder = {"jpg": b"\xff\xd8\xff\xe0..\xff\xd9", "jpeg": b"\xff\xd8\xff\xe1..\xff\xd9\0\0", "png": png,
                  "heic": b"\0\0\0\x18ftypheic....mdat..", "HEIC": b"\0\0\0\nftypmif1....mdat.."}
        for name, daten, fragt in (("a.pdf", pdf, False), ("A.PDF", pdf, False), ("a.pdf", b"%PDF-2.0 \r\n..%%EOF", False),
                                   ("a.pdf", self.PDF, True), ("a.pdf", b"%PDF-1.4 ist eine Versionskennung.\n%%EOF", True),
                                   ("a.pdf", pdf.replace(b"%%EOF", b""), True), ("a.png", png[:-8], True),
                                   ("a.jpg", bilder["jpg"][:-2], True), ("a.heic", bilder["heic"][:-6], True),
                                   *((f"bild.{k}", v, False) for k, v in bilder.items()),
                                   *((f"bild.{k}", pdf, True) for k in bilder), ("a.pdf", b"MZ\x90", True),
                                   ("a.pdf", b" " + pdf, True), ("a.pdf.app", pdf, True), ("a.zip", b"PK", True), ("a", pdf, True),
                                   ("pdf", pdf, True), ("a.html", b"<html>", True), ("a\u202efdp.pdf", pdf, True),
                                   ("Ton.heic", ton, True), ("Film.heic", ton.replace(b"M4A ", b"isom"), True),
                                   ("a.pdf", b"%PDF-Notiz: bitte ablegen\n%%EOF", True),
                                   ("a.png", png[:8] + png[-8:], True)):
            with self.subTest(name=name, daten=daten):
                typ = "application/octet-stream"
                self.assertEqual(m._rueckfrage_noetig(name, daten, typ), fragt)
        for name, daten, typ, fragt in (("a.pdf", pdf, "application/pdf", False), ("a.pdf", pdf, "application/x-pdf", False),
                                        ("a.pdf", pdf, "text/plain", True), ("a.pdf", pdf, "image/png", True),
                                        ("a.png", png, "image/jpeg", True), ("a.png", png, "image/svg+xml", True),
                                        ("a.jpg", bilder["jpg"], "image/png", True), ("a.heic", bilder["heic"], "image/jpeg", True),
                                        ("a.png", png, "image/png", False), ("a.jpg", bilder["jpg"], "image/pjpeg", False),
                                        ("a.heic", bilder["heic"], "image/heif", False), ("a.heic", bilder["heic"], "audio/mp4", True),
                                        ("a.png", png, "application/pdf", True), ("a.png", png, "", True)):
            with self.subTest(name=name, typ=typ):
                self.assertEqual(m._rueckfrage_noetig(name, daten, typ), fragt)
        for name, ziel, gilt in (("Tabelle.xlsx", "icloud", True), ("Tabelle.xlsx", "dropbox", None)):
            with self.subTest(name=name, ziel=ziel):
                self.assertEqual(self.bereit(name, ziel).get("nachfragen"), gilt)

    def test_rueckfrage_auch_wenn_typ_oder_arbeitskopie_abweichen(self):
        self.assertNotIn("nachfragen", self.bereit(roh=self.post("Brief", "R.pdf")))
        text = self.post("Brief", "R.pdf").replace(b"application/pdf", b"text/plain")
        self.assertIs(self.bereit(roh=text).get("nachfragen"), True)
        # Derselbe Inhalt kommt noch einmal als .pdf, die vorhandene Arbeitskopie heißt aber .txt.
        erste = self.bereit(roh=self.post("Brief", "Erste.txt"))
        self.s.neu("INBOX", self.post("Noch einmal", "Zweite.pdf"))
        self.lauf("pruefen")
        TestThemenordner.ziel(self, (next(x for x in self.liste() if x["uid"] == 2), "Haus"), art="rechnung")
        zweite = self.anhang(uid=2)
        self.assertEqual((zweite["name"], zweite["datei"], zweite["nachfragen"]), ("Zweite.pdf", erste["datei"], True))

    def test_rueckfrage_nach_dem_namen_in_dieser_mail(self):
        erste = self.bereit(roh=self.post("Brief", "Erste.pdf"))
        self.assertNotIn("nachfragen", erste)
        self.s.neu("INBOX", self.post("Noch einmal", "Zweite.txt"))
        self.lauf("pruefen")
        TestThemenordner.ziel(self, (next(x for x in self.liste() if x["uid"] == 2), "Haus"), art="rechnung")
        zweite = self.anhang(uid=2)
        self.assertEqual((zweite["datei"], zweite["nachfragen"]), (erste["datei"], True))

    def test_ziel_vor_dem_kopieren_pruefen(self):
        self.start()
        for ziel, listen, frei, gesperrt in (
                ("icloud", {}, ("/Finanzen/a.pdf", "/a.pdf", "/Archiv/a.pdf"), ("/Privat/Zugangsdaten/a.pdf", "/PRIVAT/zugangsdaten/tief/a.pdf",
                 "/Privat/Zugangsdaten", "a.pdf", "/", "", "/Finanzen/../Privat/Zugangsdaten/a.pdf", "//Privat/a.pdf", "/Finanzen/")),
                ("dropbox", {"dropbox_ausschluss": [["Archiv"]]}, ("/Privat/Zugangsdaten/a.pdf",), ("/archiv/a.pdf",))):
            self.stelle(ziel, **listen)
            vorher, befehle = {p: p.read_bytes() for p in self.z.rglob("*") if p.is_file()}, len(self.s.befehle)
            for pfad in frei + gesperrt:
                with self.subTest(ziel=ziel, pfad=pfad):
                    self.assertEqual(self.lauf("ablage-pruefen", "--pfad", pfad), int(pfad in gesperrt), self.aus)
                    self.assertIn("iCloud Drive" if ziel == "icloud" else "Dropbox", self.aus)
                    self.assertEqual("gesperrt" in self.aus, pfad in gesperrt)
            self.assertEqual({p: p.read_bytes() for p in self.z.rglob("*") if p.is_file()}, vorher)
            self.assertEqual(len(self.s.befehle), befehle)
        weg = self.z.parent / (self.z.name + "-neu") / "zustand"
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(m.main(["--zustand", str(weg), "ablage-pruefen", "--pfad", "/a.pdf"]), 0)
        self.assertFalse(weg.parent.exists())
        self.bereit()
        self.assertIn("ablage-pruefen", self.aus)
        self.assertEqual(self.melde(self.anhang(), self.kopie()), 0, self.aus)
        self.anhang()
        self.assertNotIn("Ziel zuerst", self.aus)  # nichts mehr abzulegen

    def test_dropbox_bestand_und_icloud_kommen_sich_nicht_in_die_quere(self):
        e = self.bereit()
        leer, treffer = self.z / "leer.json", self.z / "treffer.json"
        leer.write_text(json.dumps({"has_more": False, "entries": []}), encoding="utf-8")
        treffer.write_text(json.dumps({"has_more": False, "entries": [
            {"path_display": "/Alt/R.pdf", "size": 8, "content_hash": e["content_hash"]}]}), encoding="utf-8")
        befehle = len(self.s.befehle)
        self.anhang("--bestand", leer, rc=1)
        self.assertIn("gilt nur für Dropbox", self.aus)
        self.assertEqual(len(self.s.befehle), befehle)
        self.assertEqual(self.melde(e, self.kopie()), 0, self.aus)
        fertig = self.journal()
        self.stelle("dropbox")
        for liste in (leer, treffer):
            self.assertEqual(self.anhang("--bestand", liste)["hinweis"], "iCloud Drive: /Finanzen/2027/Rechnung.pdf")
            self.assertEqual(self.journal(), fertig)
        # Release 18 kennt iCloud nicht und vergleicht die Ablage mit einer gleich großen Datei in Dropbox. Das endet hier.
        offen = {k: {**v, "status": "unklar", "grund": "Gleiche Größe", "dropbox_pruefung": {"status": "abgelegt", "grund": None}}
                 for k, v in fertig.items()}
        for ziel, args in (("icloud", ()), ("dropbox", ()), ("dropbox", ("--bestand", leer)), ("dropbox", ("--bestand", treffer))):
            with self.subTest(ziel=ziel, args=args):
                m.schreibe(self.z / "AnhangJournal.json", offen)
                self.stelle(ziel)
                self.assertEqual(self.anhang(*args)["hinweis"], "iCloud Drive: /Finanzen/2027/Rechnung.pdf")
                self.assertEqual(self.journal(), fertig)
        # Release 18 trägt danach eine Ablage in Dropbox ein und lässt die neuen Felder stehen: Die neuere gilt.
        fertig[e["sha256"]].update(dropbox_pfad="/Neu/R.pdf", rev="2")
        m.schreibe(self.z / "AnhangJournal.json", fertig)
        self.assertEqual(self.anhang()["hinweis"], "/Neu/R.pdf")
        self.assertEqual(self.anhang("--bestand", leer)["status"], "offen")

    def test_fruehere_dropbox_ablage_bleibt_erledigt(self):
        e = self.bereit(ziel="dropbox")
        self.assertIn("ohne --bestand", self.aus)
        db = {"icloud_pfad": ..., "dropbox_pfad": "/Alt/R.pdf", "rev": "1", "content_hash": e["content_hash"]}
        self.assertEqual(self.melde(e, **{**db, "icloud_pfad": "/Alt/R.pdf"}), 1)
        self.assertEqual(self.melde(e, self.kopie(), icloud_pfad="/Alt/R.pdf"), 1)
        self.assertEqual(self.melde(e, **db), 0, self.aus)
        fertig = self.journal()
        self.stelle()
        self.assertEqual(self.anhang()["hinweis"], "/Alt/R.pdf")
        self.assertEqual(self.journal(), fertig)
        self.lauf("anhaenge-offen")
        self.assertIn("0 Mails", self.aus)
        # Auf Wunsch doch noch nach iCloud: Danach steht nur der neue Ort im Journal.
        self.assertEqual(self.melde(e, status="unklar", grund="auch in iCloud"), 0, self.aus)
        self.assertEqual(self.melde(self.anhang(), self.kopie()), 0, self.aus)
        self.assertFalse({"dropbox_pfad", "rev", "grund"} & set(self.journal()[e["sha256"]]))

    def test_offener_dropbox_vergleich_haelt_icloud_nicht_auf(self):
        for vorher in ("offen", "unklar", "abgelegt", "schon_in_dropbox", "alte Fassung"):
            with self.subTest(vorher):
                e = self.bereit(ziel="dropbox")
                db = {"icloud_pfad": ..., "dropbox_pfad": "/Alt/R.pdf", "rev": "1", "content_hash": e["content_hash"]}
                if vorher == "unklar":
                    self.assertEqual(self.melde(e, status="unklar", grund="Zuordnung offen"), 0, self.aus)
                if vorher in ("abgelegt", "schon_in_dropbox"):
                    self.assertEqual(self.melde(e, **db, status=vorher), 0, self.aus)
                liste = self.z / "liste.json"
                liste.write_text(json.dumps({"has_more": False, "entries": [{"path_display": "/Alt/R.pdf", "size": 8}]}), encoding="utf-8")
                self.assertEqual(self.anhang("--bestand", liste)["status"], "unklar")
                if vorher == "alte Fassung":
                    j = self.journal()
                    del j[e["sha256"]]["dropbox_pruefung"]
                    j[e["sha256"]]["grund"] = "Mögliches Duplikat in Dropbox: /Alt/R.pdf"
                    m.schreibe(self.z / "AnhangJournal.json", j)
                self.anhang(rc=1)  # mit Ziel dropbox bleibt der Vergleich Pflicht
                self.stelle()
                self.lauf("anhaenge-offen")
                self.assertIn("erst anhaenge wiederholen", self.aus)
                self.assertEqual(self.melde(e, self.kopie()), 1)
                self.assertIn("Erst anhaenge wiederholen", self.aus)
                e = self.anhang()
                j = self.journal()[e["sha256"]]
                self.assertNotIn("dropbox_pruefung", j)
                self.assertEqual((j["status"], j.get("grund")), ("unklar", "Zuordnung offen") if vorher == "unklar" else ("offen", None))
                # Ob die frühere Ablage noch da ist, war ungeklärt: Sie gibt die Mail nicht frei.
                self.assertFalse({"dropbox_pfad", "dropbox_id", "id", "rev"} & set(j))
                self.assertEqual("Frühere Ablage in Dropbox ungeklärt" in e.get("hinweis", ""), vorher in ("abgelegt", "schon_in_dropbox"))
                self.assertEqual(self.lauf("sortieren", "--ausfuehren"), 0, self.aus)
                self.assertIn(1, self.s.ordner["INBOX"]["mails"])
                self.assertEqual(self.melde(e, self.kopie()), 0, self.aus)
                self.assertEqual(self.lauf("sortieren", "--ausfuehren"), 0, self.aus)
                self.assertNotIn(1, self.s.ordner["INBOX"]["mails"])

    def test_nicht_noetig_laesst_sich_wieder_oeffnen_und_ablegen(self):
        e = self.bereit()
        for status in ("nicht_noetig", "unklar"):
            self.assertEqual(self.melde(e, status=status), 1)
            self.assertIn("grund fehlt", self.aus)
        self.assertEqual(self.melde(e, status="nicht_noetig", grund="Werbung"), 0, self.aus)
        j = self.journal()[e["sha256"]]
        self.assertEqual((j["status"], j["grund"], "ziel" in j, "icloud_pfad" in j), ("nicht_noetig", "Werbung", False, False))
        self.assertNotIn("datei", self.anhang())
        self.assertEqual(self.melde(e, status="unklar", grund="doch ablegen"), 0, self.aus)
        self.lauf("anhaenge-offen")
        self.assertIn("1 Mails", self.aus)
        e = self.anhang()
        self.assertEqual(Path(e["datei"]).read_bytes(), self.PDF)
        self.assertEqual(self.melde(e, self.kopie()), 0, self.aus)
        self.assertEqual(self.melde(e, status="unklar", grund="Datei fehlt"), 0, self.aus)
        j = self.journal()[e["sha256"]]
        self.assertEqual((j["status"], "ziel" in j, "icloud_pfad" in j), ("unklar", False, False))

    def test_abbruch_beim_speichern_laesst_sich_wiederholen(self):
        for stelle in (1, 2):
            with self.subTest(stelle=stelle):
                e = self.bereit()
                echt, zahl = m.schreibe, [0]

                def voll(pfad, daten):
                    zahl[0] += 1
                    if zahl[0] == stelle:
                        raise OSError(errno.ENOSPC, "voll")
                    return echt(pfad, daten)
                with mock.patch.object(m, "schreibe", voll):
                    self.assertEqual(self.melde(e, self.kopie()), 1)
                self.assertTrue(Path(e["datei"]).exists())
                self.lauf("anhaenge-offen")
                self.assertIn("1 Mails", self.aus)
                self.assertEqual(self.melde(e, self.kopie()), 0, self.aus)
                self.assertFalse(Path(e["datei"]).exists())
                self.lauf("anhaenge-offen")
                self.assertIn("0 Mails", self.aus)

    def test_wieder_geoeffneter_anhang_gibt_die_mail_bei_keinem_abbruch_frei(self):
        for ziel in ("icloud", "dropbox"):
            for stelle in (1, 2, 3, 4):
                with self.subTest(ziel=ziel, stelle=stelle):
                    e = self.bereit(ziel=ziel)
                    self.assertEqual(self.melde(e, status="nicht_noetig", grund="Werbung", icloud_pfad=...), 0, self.aus)
                    echt, zahl = m.schreibe, [0]

                    def voll(pfad, daten):
                        zahl[0] += 1
                        if zahl[0] == stelle:
                            raise OSError(errno.ENOSPC, "voll")
                        return echt(pfad, daten)
                    with mock.patch.object(m, "schreibe", voll):
                        rc = self.melde(e, status="unklar", grund="doch ablegen", icloud_pfad=...)
                    self.assertEqual(rc, int(stelle < 4), self.aus)
                    stand, = [v["anhaenge_status"] for v in m.lade(self.z / "Verlauf.json", {}).values()]
                    offen = self.journal()[e["sha256"]]["status"] == "unklar"
                    self.assertEqual((stand, offen), {1: ("fertig", False), 2: ("offen", False)}.get(stelle, ("offen", True)))
                    self.assertEqual(self.lauf("sortieren", "--ausfuehren"), 0, self.aus)
                    self.assertEqual(1 in self.s.ordner["INBOX"]["mails"], stand == "offen")
                    if stelle == 2:  # noch nichts geändert, aber zurückgehalten: anhaenge oder derselbe Befehl löst es
                        self.anhang()
                        self.assertEqual(self.lauf("sortieren", "--ausfuehren"), 0, self.aus)
                        self.assertNotIn(1, self.s.ordner["INBOX"]["mails"])

    def test_fehlendes_oder_beschaedigtes_journal_haelt_nur_anhaenge_auf(self):
        e = self.bereit()
        self.assertEqual(self.melde(e, self.kopie()), 0, self.aus)
        self.assertEqual(self.lauf("sortieren", "--ausfuehren"), 0, self.aus)
        datei = self.z / "AnhangJournal.json"
        gut = datei.read_bytes()
        for uid, kaputt in ((2, None), (3, b"{kaputt")):
            with self.subTest(kaputt=kaputt):
                datei.unlink()
                if kaputt:
                    datei.write_bytes(kaputt)
                self.s.neu("INBOX", mail("Amt <post@amt.test>", f"Ohne Anhang {uid}"))
                self.assertEqual(self.lauf("pruefen"), 0, self.aus)
                TestThemenordner.ziel(self, (next(x for x in self.liste() if x["uid"] == uid), "Haus"))
                self.assertEqual(self.lauf("sortieren", "--ausfuehren"), 0, self.aus)
                self.assertNotIn(uid, self.s.ordner["INBOX"]["mails"])
                datei.write_bytes(gut)
                self.assertEqual({v.get("anhaenge_status") for v in m.lade(self.z / "Verlauf.json", {}).values() if v.get("anhaenge")},
                                 {"fertig"})
                self.assertEqual(self.lauf("anhaenge-offen"), 0, self.aus)
                self.assertNotIn("Rechnung", self.aus)

    def test_liegengebliebene_arbeitskopie_ist_kein_nachweis(self):
        self.start()
        self.stelle()
        self.s.neu("INBOX", mail("Shop <r@shop.test>", "Rechnung", anhang="R.pdf"))
        self.lauf("pruefen")
        TestThemenordner.ziel(self, (self.liste()[0], "Haus"), art="rechnung")
        echt = m.schreibe

        def voll(pfad, daten):
            if pfad.name == "AnhangJournal.json":
                raise OSError(errno.ENOSPC, "voll")
            return echt(pfad, daten)
        with mock.patch.object(m, "schreibe", voll):
            self.anhang(rc=1)
        alte, = (self.z / "anhaenge").glob("*/*")
        e = self.anhang()
        self.assertFalse(alte.samefile(e["datei"]))
        umweg = self.z.parent / (self.z.name + "-umweg")
        umweg.symlink_to(self.z / "anhaenge")
        self.addCleanup(umweg.unlink)
        tief = self.z.parent / (self.z.name + "-tief")
        tief.symlink_to(alte.parent)
        self.addCleanup(tief.unlink)
        for weg in (alte, umweg / alte.parent.name / alte.name, tief / alte.name):
            self.assertEqual(self.melde(e, weg), 1, self.aus)
            self.assertIn("kein Rückdownload", self.aus)
        self.assertEqual(self.journal()[e["sha256"]]["status"], "offen")
        self.assertEqual(self.melde(e, self.kopie()), 0, self.aus)

    def test_gleicher_anhang_in_zwei_mails_und_fremdes_konto(self):
        e = self.bereit()
        self.s.neu("INBOX", mail("Shop <r@shop.test>", "Kopie", anhang="Nochmal.pdf"))
        self.lauf("pruefen")
        TestThemenordner.ziel(self, (next(x for x in self.liste() if x["uid"] == 2), "Haus"), art="rechnung")
        self.assertEqual(self.anhang(uid=2)["sha256"], e["sha256"])
        with mock.patch.object(m, "KONTO", "anderes@example.invalid"):
            self.assertEqual(self.melde(e, self.kopie()), 1)
            self.assertIn("anderen Kontos", self.aus)
        self.assertEqual(self.melde(e, self.kopie()), 0, self.aus)
        self.lauf("anhaenge-offen")
        self.assertIn("0 Mails", self.aus)

    def test_einstellungen(self):
        self.start()
        datei = self.z / "antwort.json"

        def speichere(**werte):
            datei.write_text(json.dumps(werte), encoding="utf-8")
            return self.lauf("einrichten", "--speichern", datei)
        self.assertEqual(self.lauf("einrichten", "--fragen"), 0, self.aus)
        fragen = {f["schluessel"]: f for f in json.loads(self.aus)["fragen"]}
        self.assertEqual((fragen["ablageziel"]["standard"], fragen["ablageziel"]["aktuell"]), ("dropbox", "dropbox"))
        self.assertEqual(fragen["icloud_ausschluss"]["nur_wenn"], {"ablageziel": ["icloud"]})
        for werte in ({"ablageziel": "drive"}, {"ablageziel": ["icloud"]}, {"ablageziel": None}, {"ablageziel": ""},
                      {"icloud_ausschluss": "Privat"}, {"icloud_ausschluss": ["Privat"]},
                      *({k: [["Archiv"], x]} for k in ("icloud_ausschluss", "dropbox_ausschluss")
                        for x in ([], [""], [" "], ["/"], ["Privat", ""], ["Privat", "\t"], ["Privat", None], [7], [".."], ["a/../b"], ["."], ["a\\b"],
                                  ["a\u200b"], ["\ud800"]))):
            with self.subTest(werte=werte):
                self.assertEqual(speichere(**werte), 1)
                self.assertFalse((self.z / "einstellungen.json").exists())
        self.assertEqual(speichere(name="Alex"), 0, self.aus)
        self.assertNotIn("icloud_ausschluss ist leer", self.aus)
        self.assertEqual(speichere(ablageziel="icloud"), 0, self.aus)
        self.assertIn("icloud_ausschluss ist leer", self.aus)
        self.assertEqual(speichere(icloud_ausschluss=[["Privat", "Straße"]]), 0, self.aus)
        self.assertNotIn("icloud_ausschluss ist leer", self.aus)
        self.assertEqual(self.lauf("einrichten", "--zeigen"), 0)
        d = json.loads(self.aus)
        self.assertEqual((d["ablageziel"], d["icloud_ausschluss"]), ("icloud", [["privat", "strasse"]]))
        for pfad, frei in (("/Privat/STRASSE/a.pdf", False), ("/Privat/a.pdf", True), ("/Archiv/Sicherungen/a.pdf", True)):
            self.assertEqual(m._ablage_erlaubt(pfad, m._ICLOUD), frei)
        # Die naheliegende Schreibweise in einem Stück sperrt genauso, in beiden Listen und auch aus einer alten Datei.
        for eintrag in (["Privat/Zugangsdaten"], ["/Privat/Zugangsdaten/"], ["Privat", "Zugangsdaten/"], [" Privat / Zugangsdaten "]):
            for k, spec in (("icloud_ausschluss", "_ICLOUD"), ("dropbox_ausschluss", "_DROPBOX")):
                with self.subTest(eintrag=eintrag, k=k):
                    self.assertEqual(speichere(**{k: [eintrag]}), 0, self.aus)
                    self.assertEqual(getattr(m, spec).exclude, (("privat", "zugangsdaten"),))
                    self.assertFalse(m._ablage_erlaubt("/Privat/Zugangsdaten/a.pdf", getattr(m, spec)))
                    self.assertTrue(m._ablage_erlaubt("/Privat/Zugangsdaten2/a.pdf", getattr(m, spec)))
        # Eine früher angenommene Dropbox-Liste mit leeren Teilen hält den Betrieb nicht an.
        m.schreibe(self.z / "einstellungen.json", {"dropbox_ausschluss": [[], ["Archiv", ""]]})
        self.assertEqual(self.lauf("einrichten", "--zeigen"), 0, self.aus)
        self.assertEqual(json.loads(self.aus)["dropbox_ausschluss"], [["archiv"]])
        # Ein gespeicherter Schrägstrich sperrte bisher nichts, ein Leerzeichen alles. Beides bleibt so.
        for liste, frei in (([["/"]], True), ([["/", "//"], ["Archiv"]], True), ([[" "]], False)):
            with self.subTest(liste=liste):
                m.schreibe(self.z / "einstellungen.json", {"ablageziel": "dropbox", "dropbox_ausschluss": liste})
                self.assertEqual(self.lauf("ablage-pruefen", "--pfad", "/Belege/a.pdf"), int(not frei), self.aus)

    def test_anleitung_nennt_diese_fassung(self):
        text = (Path(m.__file__).parent / "BETRIEB.md").read_text(encoding="utf-8")
        self.assertEqual(text.splitlines()[0], f"# Mailbetrieb · {m.VERSION}")


class TestFehlerfall(MailTestBasis):
    """Eine einzelne ungewöhnliche Mail darf weder den Lauf aufhalten noch andere Mails verdecken."""

    def setUp(self):
        # Statt endlos zu hängen, scheitert der Test.
        def zu_lange(*_):
            raise AssertionError("Laufzeit wächst zu stark")
        vorher = signal.signal(signal.SIGALRM, zu_lange)
        self.addCleanup(signal.signal, signal.SIGALRM, vorher)
        self.addCleanup(signal.alarm, 0)
        signal.alarm(20)

    @staticmethod
    def roh(text="x", betreff="Test", typ="text/plain; charset=utf-8"):
        return (f"From: Fremd <a@fremd.test>\r\nTo: u@example.test\r\nSubject: {betreff}\r\nMessage-ID: <gift@fremd.test>\r\n"
                f"MIME-Version: 1.0\r\nContent-Type: {typ}\r\n\r\n{text}\r\n").encode()

    def verschachtelt(self, tiefe=2000):
        teile = [f'--b{i}\r\nContent-Type: multipart/mixed; boundary="b{i + 1}"\r\n\r\n' for i in range(tiefe)]
        return self.roh("".join(teile) + f"--b{tiefe}\r\n\r\nx", typ='multipart/mixed; boundary="b0"')

    @contextlib.contextmanager
    def server_stoert(self, art, betroffen):
        """Der Server beantwortet FETCH für die genannten UIDs mit NO oder nennt eine falsche Größe."""
        setup = Sitzung.setup

        def gestoert(sitzung):
            setup(sitzung)
            schreiben, stand = sitzung.wfile.write, {"nein": False}

            def write(d):
                uid = re.search(rb"FETCH \(UID (\d+) ", d)
                if uid and int(uid[1]) in betroffen:
                    if art == "nein":
                        stand["nein"] = True
                        return len(d)
                    d = re.sub(rb"RFC822\.SIZE (\d+)", lambda x: b"RFC822.SIZE %d" % (int(x[1]) + 2), d)
                if stand["nein"] and d.rstrip().endswith(b"OK fertig"):
                    stand["nein"], d = False, d.replace(b"OK fertig", b"NO [SERVERBUG] nicht lesbar")
                return schreiben(d)
            sitzung.wfile = mock.Mock(write=write, closed=False)
        with mock.patch.object(Sitzung, "setup", gestoert):
            yield

    def pruefliste(self):
        return json.loads((self.z / "Pruefliste.json").read_text(encoding="utf-8"))

    def test_maskierung_blendet_dasselbe_aus_wie_bisher(self):
        # Die Fassung bis .27 als Vergleich. Nur für kurze Texte geeignet.
        kontext = re.compile(
            r"(?i)(\b[a-zäöüß-]*?(?:code|passcode|otp|2fa|tan|pin|token)\b"
            r"(?:\s+(?:ist|lautet|wäre|waere|is))?\s*[:=\-]?\s*)"
            r"(?!20\d\d[-.]\d\d[-.]\d\d\b)"
            r"((?:\d{2,4}(?:[\s-]\d{2,4})+)|(?:(?=[A-Za-z0-9-]*\d)[A-Za-z0-9]{4,12}(?:-[A-Za-z0-9]{2,6})*))\b")
        betreff_code = re.compile(r"(?i)\b(?:[a-zäöüß-]*code|otp|tan|pin|anmeld|bestätig|verifizier|sicherheit|login)\b")
        teile = ["code", "Code", "passcode", "otp", "2fa", "tan", "PIN", "token", "ist", "is", "lautet", "wäre", " ", "  ",
                 "\n", "\u00a0", ":", "=", "-", "_", ".", "a", "x", "ß", "é", "ſ", "İ", "1", "12", "123", "1234", "123456",
                 "ab12", "AB3-9K", "2026-12-30", "\u0663", "anmelde", "login", "ist12", "t123", "G-"]
        zufall, ausgeblendet = random.Random(28), 0
        for _ in range(20000):
            stuecke = [zufall.choice(teile) for _ in range(zufall.randint(1, 12))]
            stuecke.insert(zufall.randint(0, len(stuecke)), zufall.choice(teile[:8]) + zufall.choice((" ", ": ", " ist ", "-")))
            text = "".join(stuecke)
            erwartet = kontext.sub(r"\1[CODE AUSGEBLENDET]", text)
            ausgeblendet += erwartet != text
            self.assertEqual(m._maskiere_kontext(text), erwartet, repr(text))
            self.assertEqual(m._nennt_code(text), bool(betreff_code.search(text)), repr(text))
        self.assertGreater(ausgeblendet, 1000)

    def test_maskierung_bleibt_bei_langen_texten_schnell(self):
        for stueck in ("code-", "a-", "code", "code ", "code:", "pin 2", "code ist ", "otp-x", "code" + " " * 5000):
            with self.subTest(stueck=stueck[:10]):
                text = (stueck * (200_000 // len(stueck) + 1)) + " Ihr Code lautet: 4711-0815"
                self.assertNotIn("0815", m.maskiere_codes(text, text))

    def test_pruefen_ueberspringt_keine_mail_wegen_langem_text(self):
        self.start()
        self.s.neu("INBOX", self.roh("code-" * 4000))
        self.s.neu("INBOX", self.roh(betreff="code-" * 1000))
        self.s.neu("INBOX", mail("Shop <a@shop.test>", "Gute Mail"))
        self.assertEqual(self.lauf("pruefen"), 0, self.aus)
        self.assertEqual([e["uid"] for e in self.liste()], [1, 2, 3])
        self.assertFalse(any(e.get("nicht_lesbar") for e in self.liste()))

    def test_nicht_lesbare_mail_bleibt_sichtbar_und_gesperrt(self):
        self.start()
        self.s.neu("INBOX", self.verschachtelt())
        self.s.neu("INBOX", mail("Shop <a@shop.test>", "Gute Mail"))
        self.assertEqual(self.lauf("pruefen"), 0, self.aus)
        self.assertIn("NICHT LESBAR | AUFFÄLLIG", self.aus)
        gift, gut = self.liste()
        self.assertTrue(gift["nicht_lesbar"])
        self.assertIn("a@fremd.test", gift["von"])
        self.assertEqual((gift["betreff"], gift["echtheit"]["urteil"]), ("Test", "auffaellig"))
        self.assertEqual(gut["betreff"], "Gute Mail")
        # Alle Felder einer gewöhnlichen Mail sind vorhanden.
        self.assertLessEqual(set(gut), set(gift))
        self.assertEqual(self.entscheide((gift, "aussortieren", "werbung")), 1)
        self.assertIn("Echtheit auffällig", self.aus)
        self.assertEqual(self.entscheide((gift, "behalten", "sonstiges")), 0, self.aus)
        verlauf = json.loads((self.z / "Verlauf.json").read_text(encoding="utf-8"))
        self.assertEqual(verlauf[gift["instanz_id"]]["anhaenge_status"], "gesperrt")
        self.assertEqual(self.lauf("pruefen"), 0, self.aus)
        self.assertEqual([e["uid"] for e in self.liste()], [2])

    def test_codes_bleiben_auch_im_betreff_nicht_lesbarer_mails_ausgeblendet(self):
        self.start()
        roh = self.verschachtelt().replace(b"Subject: Test", b"Subject: Ihr Code lautet: 471108")
        self.s.neu("INBOX", roh)
        self.assertEqual(self.lauf("pruefen"), 0, self.aus)
        self.assertNotIn("471108", self.aus + (self.z / "Pruefliste.json").read_text(encoding="utf-8"))

    def test_vom_server_nicht_gelieferte_mail_verdeckt_die_anderen_nicht(self):
        for art in ("nein", "groesse"):
            with self.subTest(art=art):
                self.start()
                for i in range(3):
                    self.s.neu("INBOX", mail("Shop <a@shop.test>", f"Mail {i + 1}", mid=str(i)))
                with self.server_stoert(art, {2}):
                    self.assertEqual(self.lauf("pruefen"), 0, self.aus)
                self.assertEqual([e["uid"] for e in self.liste()], [1, 3])
                self.assertEqual([n["uid"] for n in self.pruefliste()["nicht_geliefert"]], [2])
                self.assertIn("NICHT GELIEFERT", self.aus)
                # Der nächste Lauf liest sie ohne weiteres Zutun.
                self.assertEqual(self.lauf("pruefen"), 0, self.aus)
                self.assertEqual([e["uid"] for e in self.liste()], [1, 2, 3])
                self.assertEqual(self.pruefliste()["nicht_geliefert"], [])

    def test_fetch_ok_ohne_daten_bleibt_sichtbar(self):
        self.start()
        for i in range(3):
            self.s.neu("INBOX", mail("a@example.test", str(i)))
        uid = m.imaplib.IMAP4.uid

        def ohne_daten(c, befehl, *args):
            if befehl == "FETCH" and args[0] == "2":
                return "OK", [None]
            return uid(c, befehl, *args)

        with mock.patch.object(m.imaplib.IMAP4, "uid", ohne_daten):
            self.assertEqual(self.lauf("pruefen"), 0, self.aus)
        self.assertEqual([e["uid"] for e in self.liste()], [1, 3])
        self.assertEqual([e["uid"] for e in self.pruefliste()["nicht_geliefert"]], [2])
        self.assertEqual(self.lauf("pruefen"), 0, self.aus)
        self.assertEqual([e["uid"] for e in self.liste()], [1, 2, 3])

    def test_allgemeine_serverstoerung_flutet_die_pruefliste_nicht(self):
        self.start()
        for i in range(25):
            self.s.neu("INBOX", mail("Shop <a@shop.test>", f"Mail {i + 1}", mid=str(i)))
        with self.server_stoert("nein", set(range(1, 26))):
            self.assertEqual(self.lauf("pruefen"), 0, self.aus)
        stand = self.pruefliste()
        self.assertEqual((len(stand["nicht_geliefert"]), stand["noch_offen"], stand["eintraege"]), (20, 5, []))

    def test_dauerhaft_defekte_alte_mails_sperren_neue_nicht_aus(self):
        self.start()
        for i in range(25):
            self.s.neu("INBOX", mail("Shop <a@shop.test>", f"Mail {i + 1}", mid=str(i)))
        with self.server_stoert("nein", set(range(1, 21))):
            self.assertEqual(self.lauf("pruefen"), 0, self.aus)
        self.assertEqual([e["uid"] for e in self.liste()], [21, 22, 23, 24, 25])

    def test_schluessel_weitergeleiteter_mails_bleibt_ueber_updates_gleich(self):
        # Der Wert stammt aus Release 12. Ändert er sich, gelten schon abgelegte .eml-Anhänge als neu.
        innen = (b"Received: from mail-lange-adresse.provider.example ([192.0.2.10]) by empfang.provider.example with ESMTPS id abc123\r\n"
                 b"DKIM-Signature: v=1; a=rsa-sha256; d=firma.test; s=s1; b=" + b"A" * 200 + b"\r\n"
                 b"From: Firma <a@firma.test>\r\nTo: u@example.test\r\nSubject: Vertrag\r\n\r\nInhalt\r\n")
        roh = (b"From: a@firma.test\r\nMIME-Version: 1.0\r\nContent-Type: multipart/mixed; boundary=B\r\n\r\n"
               b"--B\r\nContent-Type: message/rfc822\r\n\r\n" + innen + b"--B--\r\n")
        (_, _, _, daten, defekt), = m._durchlaufe_mime(m._parse_mail(roh))
        self.assertFalse(defekt)
        self.assertEqual(hashlib.sha256(daten).hexdigest(), "2f173d5f6819e0e0a28e053a7cc5d87884d6fe8f8c34e71272ce6cc9b09a8215")

    def test_verbindungsfehler_stoppt_weiterhin(self):
        self.start()
        self.s.neu("INBOX", mail("Shop <a@shop.test>", "Mail"))
        with mock.patch.object(m, "hole_detail", side_effect=m.imaplib.IMAP4.abort("weg")):
            self.assertEqual(self.lauf("pruefen"), 1)
        self.assertFalse((self.z / "Pruefliste.json").exists())

    def test_retten_liest_vor_dem_verschieben(self):
        for roh, status in ((self.roh("code-" * 4000), None), (self.verschachtelt(), "gesperrt")):
            with self.subTest(status=status):
                self.start()
                self.s.neu("Junk", roh)
                self.assertEqual(self.lauf("retten", "--uid", 1), 0, self.aus)
                self.assertEqual("Mail nicht lesbar" in self.aus, status == "gesperrt")
                fid = self.freigabe_id()
                verschiebe, ablauf = m.verschiebe, []

                def beobachtet(*a, **k):
                    ablauf.append("move")
                    return verschiebe(*a, **k)

                def verboten(roh, echt=m.zerlege):
                    self.assertNotIn("move", ablauf, "Inhalt erst nach dem MOVE gelesen")
                    return echt(roh)
                with mock.patch.object(m, "verschiebe", beobachtet), mock.patch.object(m, "zerlege", verboten):
                    self.assertEqual(self.lauf("retten", "--uid", 1, "--ausfuehren", "--freigabe", fid), 0, self.aus)
                self.assertEqual((len(self.s.ordner["INBOX"]["mails"]), len(self.s.ordner["Junk"]["mails"])), (1, 0))
                self.assertEqual(json.loads((self.z / "Freigaben.json").read_text(encoding="utf-8")), {})
                eintrag, = json.loads((self.z / "Verlauf.json").read_text(encoding="utf-8")).values()
                self.assertEqual((eintrag["status"], eintrag.get("anhaenge_status")), ("gerettet", status))


class TestEingabegrenzen(MailTestBasis):
    def pruefe(self, roh):
        self.start()
        self.s.neu("INBOX", roh)
        self.assertEqual(self.lauf("pruefen"), 0, self.aus)
        e, = self.liste()
        self.assertEqual(e["sha256"], hashlib.sha256(roh).hexdigest())
        self.assertEqual(e["instanz_id"], "INBOX|1|1|" + e["sha256"])
        return e

    def hinweis(self, e, feld, zahl):
        self.assertIn(f"{feld} gekürzt, insgesamt {zahl}", "\n".join(e["lesehinweise"]))

    def test_teile_bei_status_und_digest(self):
        for typ, teil, ende, zahl in (
            ("message/delivery-status", "Reporting-MTA: dns; mail.example\r\n\r\n", "", 140),
            ("multipart/digest; boundary=A", "--A\r\n\r\nFrom: a@example.test\r\n\r\nx\r\n", "--A--", 280),
        ):
            with self.subTest(typ=typ):
                e = self.pruefe(TestFehlerfall.roh(teil * 140 + ende, typ=typ))
                self.hinweis(e, "MIME-Teile", zahl)

    def test_lokales_zeitlimit_beim_lesen(self):
        import time
        self.assertEqual(m.MAX_LESEZEIT, 15.0)
        vorher = signal.getsignal(signal.SIGALRM)
        self.start()
        self.s.neu("INBOX", mail("a@shop.test", "HTML", html="Test"))
        start = time.monotonic()
        with mock.patch.object(m, "MAX_LESEZEIT", 0.2), \
                mock.patch.object(m._Text, "feed", side_effect=lambda *_: time.sleep(0.6)):
            self.assertEqual(self.lauf("pruefen"), 0, self.aus)
        if ZEITMESSUNG:
            self.assertLess(time.monotonic() - start, 1.0)
        self.assertIs(signal.getsignal(signal.SIGALRM), vorher)
        self.assertEqual(self.liste(), [])
        ng, = json.loads((self.z / "Pruefliste.json").read_text(encoding="utf-8"))["nicht_geliefert"]
        self.assertIn("Zeitlimit", ng["grund"])
        self.assertEqual(self.lauf("pruefen"), 0, self.aus)
        e, = self.liste()
        self.assertFalse(e.get("nicht_lesbar"))

    def test_teile_und_tiefe(self):
        for roh, feld, zahl in (
            (TestFehlerfall.roh("--B\r\nContent-Type: a/b\r\n\r\nx\r\n" * 5000 + "--B--",
                                typ="multipart/mixed; boundary=B"), "MIME-Teile", 5000),
            (TestFehlerfall().verschachtelt(40), "MIME-Tiefe", 41),
            (b"Content-Type: message/rfc822\r\n\r\n" * 50 + b"Subject: Ende\r\n\r\nx", "MIME-Tiefe", 50),
        ):
            with self.subTest(feld=feld, zahl=zahl):
                e = self.pruefe(roh)
                self.hinweis(e, feld, zahl)
                self.assertTrue(e["nicht_lesbar"])
                self.assertLess((self.z / "Pruefliste.json").stat().st_size, 100_000)

    def test_anhaenge_bleiben_gesperrt(self):
        roh = mail("a@shop.test", "Dokumente", anhang="a.pdf")
        teil = roh[roh.index(b"--B\r\nContent-Type: application"):roh.index(b"--B--")]
        e = self.pruefe(roh.replace(teil, teil * 105))
        self.hinweis(e, "Anhänge", 105)
        self.assertLess(len(e["anhaenge"]), 105)
        self.assertEqual(self.entscheide((e, "behalten", "sonstiges")), 0)
        self.assertEqual(m.lade(self.z / "Verlauf.json", {})[e["instanz_id"]]["anhaenge_status"], "gesperrt")
        self.assertEqual(self.lauf("anhaenge", "--ordner", "INBOX", "--uid", 1), 1)
        self.assertEqual(self.lauf("lesen", "--ordner", "INBOX", "--uid", 1, "--anhaenge", self.z / "aus"), 1)
        self.assertFalse((self.z / "aus").exists())

    def test_direkter_export_ohne_verlauf(self):
        roh = mail("a@shop.test", "Dokumente", anhang="a.pdf")
        teil = roh[roh.index(b"--B\r\nContent-Type: application"):roh.index(b"--B--")]
        self.start()
        self.s.neu("INBOX", roh.replace(teil, teil * 105))
        self.assertEqual(self.lauf("lesen", "--ordner", "INBOX", "--uid", 1, "--anhaenge", self.z / "aus"), 1)
        self.assertFalse((self.z / "aus").exists())

    def test_kopf_und_fallback(self):
        adresse = "a" * 700 + " <a@shop.test>"
        betreff = "b" * 504 + " Code: 471108"
        roh = mail(adresse, betreff).replace(b"user@example.test", adresse.encode())
        for tiefe in (False, True):
            with self.subTest(tiefe=tiefe):
                daten = roh if not tiefe else roh.split(b"Content-Type:")[0] + b"Content-Type:" + TestFehlerfall().verschachtelt().split(b"Content-Type:", 1)[1]
                e = self.pruefe(daten)
                for feld, n in (("Von", len(adresse)), ("An", len(adresse)), ("Betreff", len(betreff))):
                    self.hinweis(e, feld, n)
                    self.assertLessEqual(len(e[feld.lower()]), 512)
                self.assertNotIn("471", e["betreff"])
                self.assertEqual(e["echtheit"]["urteil"], "auffaellig" if tiefe else "ok")

    def test_rohkopf_vor_dem_dekodieren_begrenzen(self):
        for feld, wert in ((b"To", b"a@b.test, " * 1200), (b"Subject", b"=?utf-8?q?abc?= " * 750),
                           (b"Cc", b"x" + b"\r\n x" * 3000)):
            with self.subTest(feld=feld):
                wert = wert.rstrip()
                roh = mail("a@shop.test", "Kopf").replace(b"MIME-Version:", feld + b": " + wert + b"\r\nMIME-Version:")
                e = self.pruefe(roh)
                self.assertTrue(e.get("nicht_lesbar"))
                self.hinweis(e, "Kopffeld", len(wert))
                self.assertEqual(e["echtheit"]["urteil"], "auffaellig")

    def test_kopfblock_und_anhangname(self):
        block = b"X-Test: " + b"a" * 1000 + b"\r\n"
        roh = block * 80 + b"\r\nText"
        e = self.pruefe(roh)
        self.hinweis(e, "Kopfzeilen", 80 * len(block))
        name = "b" * 300 + ".pdf"
        e = self.pruefe(mail("a@shop.test", "Anhang", anhang=name))
        self.hinweis(e, "Anhangname", len(name))
        self.assertLess(len(e["anhaenge"][0]["name"]), len(name))

    def test_teilkopf_und_html_vor_dem_parser_begrenzen(self):
        teil = TestFehlerfall.roh("--B\r\nContent-Description: " + "x" * 3000 + "\r\n\r\nx\r\n--B--", typ="multipart/mixed; boundary=B")
        for roh, feld, zahl in ((teil, "Kopffeld", 3000), (mail("a@shop.test", "HTML", html="x" * 1100000), "HTML", 1100002)):
            with self.subTest(feld=feld), mock.patch.object(m._Text, "feed") as feed:
                e = self.pruefe(roh)
                self.assertFalse(feed.called)
                self.hinweis(e, feld, zahl)
                self.assertTrue(e["nicht_lesbar"])

    def test_maskierung_an_der_schnittkante_bleibt_verstaendlich(self):
        e = self.pruefe(mail("a@shop.test", "b" * 500 + " Code: 471108"))
        self.assertNotIn("471", e["betreff"])
        self.assertNotIn("[CO", e["betreff"])
        self.assertIn("Code:", e["betreff"])

    def test_links_und_text_erst_nach_maskierung_kuerzen(self):
        ziel = "https://x.test/" + "a" * 490 + "?code=471108"
        text = "Abmelden " + "x" * 102 + " Code: 471108"
        e = self.pruefe(mail("a@shop.test", "Links", html=f'<a href="{ziel}">{text}</a>' * 35))
        for feld, zahl in (("Links", 35), ("Abmeldelinks", 35), ("Linktext", len(text)), ("Linkziel", len(ziel))):
            self.hinweis(e, feld, zahl)
        for link in e["alle_links"] + e["abmeldelinks"]:
            self.assertLessEqual(len(link["ziel"]), 512)
            self.assertNotIn("47", link["text"] + link["ziel"])
        e = self.pruefe(mail("a@shop.test", "Text", text="x" * 5990 + " Code: 471108"))
        self.hinweis(e, "Text", 6003)
        self.assertNotIn("471", e["text"])


class TestAlltagUndGrenzen(MailTestBasis):
    def _anhaenge_mail(self, anzahl, groesse=100, typ="image/jpeg"):
        import base64
        roh = mail("Oma <oma@familie.test>", "Unterlagen", anhang="a.pdf")
        a, b = roh.index(b"--B\r\nContent-Type: application"), roh.index(b"--B--")
        teile = [
            f'--B\r\nContent-Type: {typ}\r\nContent-Disposition: attachment; filename="Datei_{i}"\r\n'
            f"Content-Transfer-Encoding: base64\r\n\r\n".encode()
            + base64.encodebytes(b"x" * groesse) + b"\r\n"
            for i in range(anzahl)
        ]
        return roh[:a] + b"".join(teile) + roh[b:]

    def test_a1_newsletter_180kb_erlaubt_und_ueber_1mb_gesperrt(self):
        self.start()
        html = "<html><body>" + '<p><a href="https://shop.test/p/1">Angebot</a></p>' * 4000 + "</body></html>"
        self.assertGreater(len(html), 180_000)
        self.s.neu("INBOX", mail("Shop <news@shop.test>", "Angebote", html=html))
        self.assertEqual(self.lauf("pruefen"), 0, self.aus)
        e, = self.liste()
        self.assertFalse(e.get("nicht_lesbar"))
        self.assertEqual(e["echtheit"]["urteil"], "ok")
        # Über 1.048.576 Zeichen weiterhin vor _Text.feed sperren
        self.assertEqual(self.entscheide((e, "behalten", "rechnung")), 0, self.aus)
        self.s.neu("INBOX", mail("Shop <news@shop.test>", "Riesig", html="x" * 1_100_000, mid="riesig"))
        with mock.patch.object(m._Text, "feed") as feed:
            self.assertEqual(self.lauf("pruefen"), 0, self.aus)
            self.assertFalse(feed.called)
        e2 = next(x for x in self.liste() if x["uid"] == 2)
        self.assertTrue(e2.get("nicht_lesbar"))
        self.assertIn("HTML gekürzt, insgesamt 110000", "\n".join(e2["lesehinweise"]))

    def test_a2_lange_anzeigekopfzeilen_kein_verdacht(self):
        self.start()
        an = ", ".join(f"Vorname{i} Nachname{i} <person{i}@verein.test>" for i in range(20))
        betreff = "Einladung " + "x" * 520 + " Code: 471108"
        roh = mail("Verein <info@verein.test>", betreff, anhang="Einladung.pdf").replace(
            b"user@example.test", an.encode())
        self.s.neu("INBOX", roh)
        self.assertEqual(self.lauf("pruefen"), 0, self.aus)
        e, = self.liste()
        self.assertFalse(e.get("nicht_lesbar"))
        self.assertEqual(e["echtheit"]["urteil"], "ok")
        self.assertLessEqual(len(e["an"]), 512)
        self.assertLessEqual(len(e["betreff"]), 512)
        self.assertNotIn("471", e["betreff"])
        self.assertIn("An gekürzt", "\n".join(e["lesehinweise"]))
        self.assertIn("Betreff gekürzt", "\n".join(e["lesehinweise"]))
        self.assertEqual(self.entscheide((e, "behalten", "rechnung")), 0, self.aus)
        v = m.lade(self.z / "Verlauf.json", {})[e["instanz_id"]]
        self.assertEqual(v["anhaenge_status"], "offen")

    def test_a3_dreissig_fotos_frei_und_ueber_hundert_gesperrt(self):
        self.start()
        self.s.neu("INBOX", self._anhaenge_mail(30, 100))
        self.s.neu("INBOX", self._anhaenge_mail(105, 10))
        self.assertEqual(self.lauf("pruefen"), 0, self.aus)
        e30, e105 = sorted(self.liste(), key=lambda x: x["uid"])
        self.assertFalse(e30.get("nicht_lesbar"))
        self.assertEqual(e30["echtheit"]["urteil"], "ok")
        self.assertEqual(len(e30["anhaenge"]), 30)
        self.assertTrue(e105.get("anhaenge_gekuerzt"))
        self.assertIn("Anhänge gekürzt, insgesamt 105", "\n".join(e105["lesehinweise"]))
        self.assertEqual(self.entscheide((e30, "behalten", "rechnung"), (e105, "behalten", "rechnung")), 0, self.aus)
        verlauf = m.lade(self.z / "Verlauf.json", {})
        self.assertEqual(verlauf[e30["instanz_id"]]["anhaenge_status"], "offen")
        self.assertEqual(verlauf[e105["instanz_id"]]["anhaenge_status"], "gesperrt")

    def test_a4_langes_technisches_kopffeld_und_rfc822_rohpolicy(self):
        self.start()
        feld = b"X-Provider-Diagnose: " + b"\r\n ".join([b"A" * 70] * 145) + b"\r\n"
        roh = mail("Firma <a@firma.test>", "Vertrag", anhang="v.pdf").replace(
            b"MIME-Version:", feld + b"MIME-Version:", 1)
        self.s.neu("INBOX", roh)
        # message/rfc822 mit großem Reply-To darf beim Serialisieren keinen HeaderRegistry-Decode auslösen
        rfc = (
            b"Authentication-Results: bimi.icloud.com; dmarc=pass header.from=firma.test\r\n"
            b"From: Firma <a@firma.test>\r\nTo: user@example.test\r\nSubject: Weitergeleitet\r\n"
            b"Content-Type: message/rfc822\r\n\r\n"
            b"From: i@x.test\r\nReply-To: " + b"a@b.test, " * 5000 + b"\r\n\r\nInhalt\r\n"
        )
        self.s.neu("INBOX", rfc)
        orig_fetch = email.policy.EmailPolicy.header_fetch_parse
        dekodiert = []

        def spy(pol, name, value):
            dekodiert.append(name.lower())
            return orig_fetch(pol, name, value)

        with mock.patch.object(email.policy.EmailPolicy, "header_fetch_parse", spy):
            self.assertEqual(self.lauf("pruefen"), 0, self.aus)
        e1, e2 = sorted(self.liste(), key=lambda x: x["uid"])
        self.assertFalse(e1.get("nicht_lesbar"))
        self.assertEqual(e1["echtheit"]["urteil"], "ok")
        self.assertFalse(e2.get("nicht_lesbar"))
        self.assertNotIn("reply-to", dekodiert)
        self.assertNotIn("x-provider-diagnose", dekodiert)
        self.assertEqual(self.entscheide((e1, "behalten", "vertrag")), 0, self.aus)
        self.assertEqual(m.lade(self.z / "Verlauf.json", {})[e1["instanz_id"]]["anhaenge_status"], "offen")

    def test_a5_zeitlimit_15s_und_wiederholung_bei_ablauf(self):
        import time
        self.assertEqual(m.MAX_LESEZEIT, 15.0)
        self.start()
        self.s.neu("INBOX", mail("Firma <a@firma.test>", "Groß", anhang="a.pdf"))
        echt = m._durchlaufe_mime

        def langsam(parsed):
            time.sleep(2.2)
            return echt(parsed)

        with mock.patch.object(m, "_durchlaufe_mime", langsam):
            self.assertEqual(self.lauf("pruefen"), 0, self.aus)
        e, = self.liste()
        self.assertFalse(e.get("nicht_lesbar"))
        self.assertEqual(e["echtheit"]["urteil"], "ok")

        # Läuft das Limit tatsächlich ab, landet die Mail in nicht_geliefert (nie dauerhaft gesperrt).
        html_mit_anhang = (
            b"Authentication-Results: bimi.icloud.com; dmarc=pass header.from=firma.test\r\n"
            b"Received: from sender.test by mx.icloud.com\r\n"
            b"From: Firma <a@firma.test>\r\nTo: user@example.test\r\nSubject: HTML\r\n"
            b"Message-ID: <html3@mail.test>\r\nMIME-Version: 1.0\r\n"
            b'Content-Type: multipart/mixed; boundary="B"\r\n\r\n'
            b"--B\r\nContent-Type: text/html; charset=utf-8\r\n\r\n<p>x</p>\r\n"
            b'--B\r\nContent-Type: application/pdf\r\nContent-Disposition: attachment; filename="c.pdf"\r\n'
            b"Content-Transfer-Encoding: base64\r\n\r\nJVBERi0xLjQ=\r\n--B--\r\n"
        )
        self.s.neu("INBOX", html_mit_anhang)
        with mock.patch.object(m, "MAX_LESEZEIT", 0.15), \
                mock.patch.object(m._Text, "feed", side_effect=lambda *_: time.sleep(0.5)):
            self.assertEqual(self.lauf("pruefen"), 0, self.aus)
        pl = json.loads((self.z / "Pruefliste.json").read_text(encoding="utf-8"))
        self.assertFalse(any(x["uid"] == 2 for x in pl["eintraege"]))
        ng = [x for x in pl["nicht_geliefert"] if x["uid"] == 2]
        self.assertEqual(len(ng), 1)
        self.assertIn("Zeitlimit", ng[0]["grund"])
        # Nächster Lauf ohne Verzögerung liest sie sauber und gibt Anhänge nach „behalten“ frei.
        self.assertEqual(self.lauf("pruefen"), 0, self.aus)
        e2 = next(x for x in self.liste() if x["uid"] == 2)
        self.assertFalse(e2.get("nicht_lesbar"))
        self.assertEqual(e2["echtheit"]["urteil"], "ok")
        self.assertEqual(self.entscheide((e2, "behalten", "rechnung")), 0, self.aus)
        self.assertEqual(m.lade(self.z / "Verlauf.json", {})[e2["instanz_id"]]["anhaenge_status"], "offen")

    def test_a6_suchen_und_abmeldungen_ueberspringen_grenzmail(self):
        self.start()
        self.s.neu("INBOX", mail("Shop <news@shop.test>", "Eins", text="Stichwort", mid="s1"))
        self.s.neu("INBOX", mail("Shop <news@shop.test>", "Riesig", html="<p>x</p>" * 400_000, mid="s2"))
        self.s.neu("INBOX", mail("Shop <news@shop.test>", "Drei", text="Stichwort", mid="s3"))
        self.assertEqual(self.lauf("suchen", "--text", "Stichwort"), 0, self.aus)
        self.assertIn("UID 1 ", self.aus)
        self.assertIn("UID 3 ", self.aus)
        self.assertIn("UID 2", self.aus)
        self.assertIn("INBOX", self.aus)
        self.assertIn("UNVOLLSTÄNDIG", self.aus)
        self.assertNotIn("vollständig durchsucht", self.aus)

        # suchen ohne --text überspringt zu großen Kopfblock
        riesenkopf = b"X-Test: " + b"a" * 70_000 + b"\r\n\r\nText"
        self.s.neu("INBOX", riesenkopf)
        self.assertEqual(self.lauf("suchen", "--von", "shop.test"), 0, self.aus)
        self.assertIn("UID 4", self.aus)
        self.assertIn("UNVOLLSTÄNDIG", self.aus)

        # abmeldungen überspringt die Mail mit zu großem Kopfblock und meldet Unvollständigkeit
        ab = (HEUTE - dt.timedelta(days=20)).isoformat()
        (self.z / "abm.json").write_text(json.dumps([
            {"name": "Shop", "domains": ["shop.test"], "datum": ab, "status": "abgemeldet", "weg": "t", "beleg": "t"},
        ]), encoding="utf-8")
        self.assertEqual(self.lauf("abmeldung-eintragen", "--datei", self.z / "abm.json"), 0, self.aus)
        self.assertEqual(self.lauf("abmeldungen"), 0, self.aus)
        self.assertIn("UNVOLLSTÄNDIG", self.aus)
        self.assertIn("INBOX UID 4", self.aus)
        rep = json.loads((self.z / "Abmeldebericht.json").read_text(encoding="utf-8"))
        self.assertFalse(rep["vollstaendig"])
        self.assertEqual([u["uid"] for u in rep["uebersprungen"]], [4])
        self.assertEqual(rep["eintraege"][0]["zu_pruefen"], 3)

    def test_lesezeit_signal_im_finally_schlaegt_nicht_durch(self):
        import time
        vorher = signal.getsignal(signal.SIGALRM)

        def eigener_handler(*_):
            pass

        signal.signal(signal.SIGALRM, eigener_handler)
        try:
            # Deterministisch: Handler genau während __exit__/finally auslösen
            for sollte_werfen in (False, True):
                with self.subTest(sollte_werfen=sollte_werfen):
                    abgefangener_handler = []
                    orig_setitimer = signal.setitimer

                    def stoer_setitimer(which, seconds, interval=0.0):
                        if seconds == 0:
                            h = signal.getsignal(signal.SIGALRM)
                            abgefangener_handler.append(h)
                            if callable(h):
                                h(signal.SIGALRM, None)
                        return orig_setitimer(which, seconds, interval)

                    def werfen():
                        raise ValueError("innen")

                    with mock.patch("signal.setitimer", side_effect=stoer_setitimer):
                        if sollte_werfen:
                            with self.assertRaises(ValueError):
                                m._mit_lesezeit(werfen)
                        else:
                            self.assertEqual(m._mit_lesezeit(lambda: 42), 42)
                    self.assertIs(signal.getsignal(signal.SIGALRM), eigener_handler)
                    self.assertEqual(signal.getitimer(signal.ITIMER_REAL), (0.0, 0.0))

            # Kurzer Echtzeit-Stresstest gegen das Rennen zwischen Ende des Aufrufs und finally
            orig_setitimer = signal.setitimer

            def kurz_timer(which, seconds, interval=0.0):
                return orig_setitimer(which, 0.0001 if seconds == m.MAX_LESEZEIT else seconds, interval)

            def arbeit(dauer):
                ende = time.monotonic() + dauer
                while time.monotonic() < ende:
                    pass
                return True

            with mock.patch("signal.setitimer", side_effect=kurz_timer):
                for i in range(1000):
                    warte = 0.00005 + (i % 80) * 0.000001
                    try:
                        m._mit_lesezeit(arbeit, warte)
                    except m.Lesezeitgrenze:
                        pass
            self.assertIs(signal.getsignal(signal.SIGALRM), eigener_handler)
            self.assertEqual(signal.getitimer(signal.ITIMER_REAL), (0.0, 0.0))
        finally:
            signal.setitimer(signal.ITIMER_REAL, 0)
            signal.signal(signal.SIGALRM, vorher)

    def test_mailparser_interne_schnittstellen(self):
        import email.feedparser, inspect
        for name, anzahl in (("_new_message", 1), ("_parse_headers", 2), ("_set_headersonly", 1)):
            fn = getattr(email.feedparser.BytesFeedParser, name, None)
            self.assertTrue(callable(fn), f"BytesFeedParser.{name} fehlt")
            self.assertEqual(len(inspect.signature(fn).parameters), anzahl, name)

        # Alle relevanten Nachrichtentypen müssen beide Hooks tatsächlich aufrufen
        faelle = [
            (mail("a@b.test", "Einfach"), False),
            (mail("a@b.test", "Einfach"), True),
            (mail("a@b.test", "Multi", anhang="a.pdf"), False),
            (TestFehlerfall.roh("--A\r\n\r\nFrom: a@b.test\r\n\r\nx\r\n--A--", typ="multipart/digest; boundary=A"), False),
            (TestFehlerfall.roh("Reporting-MTA: dns; mail.example\r\n\r\n", typ="message/delivery-status"), False),
            (b"Content-Type: message/rfc822\r\n\r\nSubject: Inner\r\n\r\nx", False),
        ]
        for roh, nur_kopf in faelle:
            with self.subTest(nur_kopf=nur_kopf, prefix=roh[:40]):
                with mock.patch.object(m._MailParser, "_new_message", autospec=True,
                                       wraps=m._MailParser._new_message) as nm, \
                        mock.patch.object(m._MailParser, "_parse_headers", autospec=True,
                                          wraps=m._MailParser._parse_headers) as ph:
                    m._parse_mail(roh, nur_kopf=nur_kopf)
                    self.assertGreaterEqual(nm.call_count, 1)
                    self.assertGreaterEqual(ph.call_count, 1)

        # Fällt ein Hook still weg (z. B. nach Python-Update), muss _parse_mail abbrechen statt still zu ignorieren.
        with mock.patch.object(m._MailParser, "_parse_headers", lambda self, lines: None):
            with self.assertRaises(RuntimeError):
                m._parse_mail(mail("a@b.test", "Test"))
        with mock.patch.object(m._MailParser, "_new_message", email.feedparser.BytesFeedParser._new_message):
            with self.assertRaises(RuntimeError):
                m._parse_mail(mail("a@b.test", "Test"))


class TestRunde2B5(MailTestBasis):
    def test_b5_haelftig_aelteste_und_neueste(self):
        self.start()
        for i in range(5):
            self.s.neu("INBOX", mail("Shop <a@shop.test>", f"Mail {i + 1}", mid=f"b5-{i}"))
        self.assertEqual(self.lauf("pruefen", "--max", 2), 0, self.aus)
        self.assertEqual([e["uid"] for e in self.liste()], [1, 5])
        self.assertIn("3 weitere", self.aus)

    def test_b5_ungerade_zahl_geht_an_neueste(self):
        self.start()
        for i in range(6):
            self.s.neu("INBOX", mail("Shop <a@shop.test>", f"Mail {i + 1}", mid=f"b5u-{i}"))
        self.assertEqual(self.lauf("pruefen", "--max", 3), 0, self.aus)
        self.assertEqual([e["uid"] for e in self.liste()], [1, 5, 6])
        self.assertIn("3 weitere", self.aus)

    def test_b5_inbox_und_junk_verdraengen_sich_nicht(self):
        self.start()
        for i in range(10):
            self.s.neu("INBOX", mail("Shop <a@shop.test>", f"I{i + 1}", mid=f"b5i-{i}"))
            self.s.neu("Junk", mail("Spam <s@spam.test>", f"J{i + 1}", mid=f"b5j-{i}"))
        self.assertEqual(self.lauf("pruefen", "--max", 4), 0, self.aus)
        nach_ordner = {}
        for e in self.liste():
            nach_ordner.setdefault(e["ordner"], []).append(e["uid"])
        self.assertEqual(nach_ordner, {"INBOX": [1, 10], "Junk": [1, 10]})
        self.assertIn("16 weitere", self.aus)

    def test_b5_freie_plaetze_nutzt_andere_haelfte(self):
        # Viel in INBOX, wenig in Junk
        self.start()
        for i in range(10):
            self.s.neu("INBOX", mail("Shop <a@shop.test>", f"I{i + 1}", mid=f"b5f1i-{i}"))
        self.s.neu("Junk", mail("Spam <s@spam.test>", "J1", mid="b5f1j-0"))
        self.assertEqual(self.lauf("pruefen", "--max", 6), 0, self.aus)
        self.assertEqual([e["uid"] for e in self.liste() if e["ordner"] == "Junk"], [1])
        self.assertEqual([e["uid"] for e in self.liste() if e["ordner"] == "INBOX"], [1, 2, 8, 9, 10])
        self.assertIn("5 weitere", self.aus)

        # Wenig in INBOX, viel in Junk
        self.start()
        self.s.neu("INBOX", mail("Shop <a@shop.test>", "I1", mid="b5f2i-0"))
        for i in range(10):
            self.s.neu("Junk", mail("Spam <s@spam.test>", f"J{i + 1}", mid=f"b5f2j-{i}"))
        self.assertEqual(self.lauf("pruefen", "--max", 6), 0, self.aus)
        self.assertEqual([e["uid"] for e in self.liste() if e["ordner"] == "INBOX"], [1])
        self.assertEqual([e["uid"] for e in self.liste() if e["ordner"] == "Junk"], [1, 2, 8, 9, 10])
        self.assertIn("5 weitere", self.aus)

    def test_b5_junk_hinweise_zaehlen_nicht_gegen_max(self):
        self.start()
        self.s.neu("Junk", mail("Amt <bescheid@amt.test>", "Behalten", mid="b5jh-0"))
        self.assertEqual(self.lauf("pruefen", "--max", 1), 0, self.aus)
        self.assertEqual(self.entscheide((self.liste()[0], "behalten", "rechnung")), 0, self.aus)
        for i in range(5):
            self.s.neu("INBOX", mail("Shop <a@shop.test>", f"I{i + 1}", mid=f"b5jh-i-{i}"))
        self.assertEqual(self.lauf("pruefen", "--max", 2), 0, self.aus)
        self.assertEqual([e["uid"] for e in self.liste() if e["ordner"] == "Junk"], [1])
        self.assertEqual([e["uid"] for e in self.liste() if e["ordner"] == "INBOX"], [1, 5])
        self.assertIn("3 weitere", self.aus)


class TestRunde2B7(MailTestBasis):
    def test_b7_defekte_verlauf_nennt_datei_ohne_inhalt(self):
        self.start()
        for kaputt in ('{"a": "GEHEIMER_INHALT"', '[]', '{"k": "GEHEIMER_INHALT"}'):
            with self.subTest(kaputt=kaputt):
                p = self.z / "Verlauf.json"
                p.write_text(kaputt, encoding="utf-8")
                self.assertEqual(self.lauf("pruefen"), 1)
                self.assertIn("Verlauf.json", self.aus)
                self.assertIn("nicht löschen", self.aus)
                self.assertNotIn("GEHEIMER_INHALT", self.aus)
                self.assertEqual(p.read_text(encoding="utf-8"), kaputt)

    def test_b7_weitere_defekte_zustandsdateien(self):
        self.start()
        faelle = [
            ("Pruefliste.json", '{"eintraege": "GEHEIMER_INHALT"}', ("update-bereit",), "pruefen"),
            ("AnhangJournal.json", '{"a": "GEHEIMER_INHALT"', ("anhaenge-offen",), "nicht löschen"),
            ("Freigaben.json", '{"a": "GEHEIMER_INHALT"', ("update-bereit",), "nicht löschen"),
            ("Abmeldungen.json", '{"eintraege": "GEHEIMER_INHALT"}', ("abmeldungen",), "nicht löschen"),
        ]
        for datei, inhalt, befehl, schritt in faelle:
            with self.subTest(datei=datei):
                if datei == "Pruefliste.json":
                    self.s.neu("INBOX", mail("Shop <a@shop.test>", "Test", mid="b7p"))
                    self.assertEqual(self.lauf("pruefen"), 0, self.aus)
                    p = self.z / datei
                    p.write_text(inhalt, encoding="utf-8")
                    (self.z / "e.json").write_text("[]", encoding="utf-8")
                    self.assertEqual(self.lauf("entscheiden", "--datei", self.z / "e.json"), 1)
                else:
                    p = self.z / datei
                    p.write_text(inhalt, encoding="utf-8")
                    self.assertEqual(self.lauf(*befehl), 1)
                self.assertIn(datei, self.aus)
                self.assertIn(schritt, self.aus)
                self.assertNotIn("GEHEIMER_INHALT", self.aus)
                self.assertEqual(p.read_text(encoding="utf-8"), inhalt)
                p.unlink()

    def test_b7_uidindex_wird_neu_aufgebaut_symlink_gesperrt(self):
        self.start()
        self.s.neu("INBOX", mail("Shop <a@shop.test>", "Schon da", mid="b7u1"))
        self.assertEqual(self.lauf("pruefen"), 0, self.aus)
        self.assertEqual(self.entscheide((self.liste()[0], "behalten", "rechnung")), 0, self.aus)
        p = self.z / "UidIndex.json"
        for kaputt in ('{"a":', '[]', '{"INBOX|1|1": 123}'):
            with self.subTest(kaputt=kaputt):
                p.write_text(kaputt, encoding="utf-8")
                self.assertEqual(self.lauf("pruefen"), 0, self.aus)
                self.assertEqual(self.liste(), [])
                neu = json.loads(p.read_text(encoding="utf-8"))
                self.assertIsInstance(neu, dict)
                self.assertIn("INBOX|1|1", neu)
        # Symlink bleibt unzulässig
        ziel = self.z / "fremd.json"
        ziel.write_text("{}", encoding="utf-8")
        p.unlink()
        p.symlink_to(ziel)
        self.assertEqual(self.lauf("pruefen"), 1)
        self.assertIn("UidIndex.json", self.aus)
        self.assertIn("Symlink", self.aus)

    def test_b7_main_faengt_indexerror_und_memoryerror(self):
        self.start()
        for err in (IndexError("geheim"), MemoryError("geheim")):
            with self.subTest(err=type(err).__name__), mock.patch.object(m, "cmd_verbindung", side_effect=err):
                self.assertEqual(self.lauf("verbindung"), 1)
                self.assertIn(f"technischer Fehler ({type(err).__name__})", self.aus)
                self.assertNotIn("geheim", self.aus)


class TestRunde2B8(MailTestBasis):
    def test_b8_raeumt_nur_eigene_regulaere_tmp_dateien_auf(self):
        self.start()
        m.schreibe(self.z / "Verlauf.json", {})
        rest = self.z / ".tmp-alt"
        rest.write_text("privat", encoding="utf-8")
        behalten = self.z / "behalten.txt"
        behalten.write_text("ok", encoding="utf-8")
        ziel = self.z / "extern.txt"
        ziel.write_text("UNVERAENDERT", encoding="utf-8")
        link = self.z / ".tmp-link"
        link.symlink_to(ziel)
        ordner = self.z / ".tmp-dir"
        ordner.mkdir()

        self.assertEqual(self.lauf("pruefen"), 0, self.aus)
        self.assertFalse(rest.exists())
        self.assertTrue(behalten.exists())
        self.assertEqual(m.lade(self.z / "Verlauf.json", None), {})
        self.assertTrue(link.is_symlink())
        self.assertEqual(ziel.read_text(encoding="utf-8"), "UNVERAENDERT")
        self.assertTrue(ordner.is_dir())

    def test_b8_laesst_fremde_tmp_datei_und_aktive_zugangssperre_in_ruhe(self):
        import fcntl
        self.start()
        fremd = self.z / ".tmp-fremd"
        fremd.write_text("fremd", encoding="utf-8")
        echt_lstat = os.lstat

        def fake_lstat(pfad, *a, **kw):
            st = echt_lstat(pfad, *a, **kw)
            if os.path.basename(os.fspath(pfad)) == ".tmp-fremd":
                return mock.Mock(st_mode=st.st_mode, st_uid=os.getuid() + 1)
            return st

        with mock.patch("os.lstat", side_effect=fake_lstat):
            with m.sperre(self.z):
                pass
        self.assertTrue(fremd.exists())

        # Aktive .zugang.sperre: laufende Umstellung nicht stören.
        with open(self.z / ".zugang.sperre", "a", encoding="utf-8") as f:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            with m.sperre(self.z):
                pass
        self.assertTrue(fremd.exists())

        # Ohne fremden Besitzer und ohne Zugangssperre wird sie entfernt.
        with m.sperre(self.z):
            pass
        self.assertFalse(fremd.exists())


class TestRunde2Entscheiden(MailTestBasis):
    def test_entscheiden_lehnt_falsche_typen_einzeln_ab(self):
        self.start()
        for i in range(18):
            self.s.neu("INBOX", mail("Shop <a@shop.test>", f"Mail {i + 1}", mid=f"ent-{i}"))
        self.assertEqual(self.lauf("pruefen"), 0, self.aus)
        eintraege = self.liste()
        basis = lambda e: {"instanz_id": e["instanz_id"], "sha256": e["sha256"],
                           "entscheidung": "behalten", "art": "rechnung", "grund": "Test"}
        stapel = [
            basis(eintraege[0]),
            123,
            "text",
            None,
            [],
            {**basis(eintraege[1]), "instanz_id": 123},
            {**basis(eintraege[2]), "instanz_id": ["id"]},
            {**basis(eintraege[3]), "sha256": 123},
            {**basis(eintraege[4]), "sha256": None},
            {**basis(eintraege[5]), "ordner": 123},
            {**basis(eintraege[6]), "ordner": ""},
            {**basis(eintraege[7]), "ordner": None},
            {**basis(eintraege[8]), "uid": True},
            {**basis(eintraege[9]), "uid": "1"},
            {**basis(eintraege[10]), "uid": 0},
            {**basis(eintraege[11]), "uidvalidity": True},
            {**basis(eintraege[12]), "entscheidung": ["behalten"]},
            {**basis(eintraege[13]), "art": ["rechnung"]},
            {**basis(eintraege[14]), "art": {"a": 1}},
            {**basis(eintraege[15]), "grund": True},
            {**basis(eintraege[16]), "grund": "   "},
            basis(eintraege[17]),
        ]
        # zielordner mit falschem Typ bei einem zusätzlichen Eintrag
        self.s.neu("INBOX", mail("Shop <a@shop.test>", "Mail 19", mid="ent-18"))
        self.s.neu("INBOX", mail("Shop <a@shop.test>", "Mail 20", mid="ent-19"))
        self.assertEqual(self.lauf("pruefen"), 0, self.aus)
        e19 = next(x for x in self.liste() if x["uid"] == 19)
        e20 = next(x for x in self.liste() if x["uid"] == 20)
        # Frische Prüfliste enthält 19 und 20; für die volle Stapelprüfung setzen wir die komplette Prüfliste zurück
        m.schreibe(self.z / "Pruefliste.json", {
            "konto_hash": m._konto_hash(),
            "erstellt_utc": m.jetzt(),
            "in_inbox_und_junk": 20,
            "neu": 20,
            "noch_offen": 0,
            "junk_offen": 0,
            "nicht_geliefert": [],
            "eintraege": [*eintraege, e19, e20],
        })
        stapel += [
            {**basis(e19), "zielordner": 123},
            {**basis(e20), "zielordner": ["Haus"]},
        ]
        p = self.z / "e_typen.json"
        p.write_text(json.dumps(stapel), encoding="utf-8")
        self.assertEqual(self.lauf("entscheiden", "--datei", p), 1, self.aus)
        self.assertIn("2 Entscheidungen übernommen", self.aus)
        self.assertNotIn("technischer Fehler", self.aus)
        for erwartung in (
            "muss ein JSON-Objekt sein",
            "instanz_id muss ein Text sein",
            "sha256 muss ein Text sein",
            "ordner muss ein Text sein",
            "uid muss eine ganze Zahl sein",
            "uidvalidity muss eine ganze Zahl sein",
            "entscheidung muss ein Text sein",
            "art muss ein Text sein",
            "grund muss ein Text sein",
            "zielordner muss ein Text oder null sein",
        ):
            self.assertIn(erwartung, self.aus)
        verlauf = m.lade(self.z / "Verlauf.json", {})
        self.assertEqual(set(verlauf), {eintraege[0]["instanz_id"], eintraege[17]["instanz_id"]})
        lern = m.lade(self.z / "Lernregeln.json", {})
        self.assertEqual(lern["shop.test"]["behalten"], 2)

    def test_entscheiden_top_level_keine_liste(self):
        self.start()
        for kaputt in ('{"instanz_id": "x"}', '123'):
            with self.subTest(kaputt=kaputt):
                p = self.z / "e_kaputt.json"
                p.write_text(kaputt, encoding="utf-8")
                self.assertEqual(self.lauf("entscheiden", "--datei", p), 1)
                self.assertIn("JSON-Liste", self.aus)
                self.assertNotIn("technischer Fehler", self.aus)


class TestGesamtfrist(MailTestBasis):
    @contextlib.contextmanager
    def ablauf_im_abruf(self, name, nummer):
        """Die Frist läuft während des Abrufs mit dieser Nummer ab, wie bei einem gleichmäßig langsamen Server."""
        uhr, gelesen, echt = {"t": 100.0}, {"n": 0}, getattr(m, name)

        def abruf(c, *args, **kwargs):
            gelesen["n"] += 1
            if gelesen["n"] == nummer:
                uhr["t"] += m.MAX_LAUFZEIT + 1.0
            return echt(c, *args, **kwargs)
        with mock.patch.object(m, "monotonic", side_effect=lambda: uhr["t"]), \
                mock.patch.object(m, name, side_effect=abruf):
            yield

    def test_ablauf_mitten_im_abruf_behaelt_gelesene_mails(self):
        self.start()
        for i in range(6):
            self.s.neu("INBOX", mail("Shop <a@shop.test>", f"Mail {i}", mid=f"gf-m-{i}"))
        gesehen = []
        for nummer, neu, offen in ((3, 2, 4), (4, 3, 1), (9, 1, 0)):
            with self.ablauf_im_abruf("hole_detail", nummer):
                self.assertEqual(self.lauf("pruefen"), 0, self.aus)
            pl = json.loads((self.z / "Pruefliste.json").read_text(encoding="utf-8"))
            self.assertEqual((len(pl["eintraege"]), pl["noch_offen"], pl["nicht_geliefert"]), (neu, offen, []))
            gesehen += [e["uid"] for e in pl["eintraege"]]
            self.assertEqual(self.entscheide(*[(e, "behalten", "rechnung") for e in pl["eintraege"]]), 0, self.aus)
        self.assertEqual(sorted(gesehen), [1, 2, 3, 4, 5, 6])

    def test_ablauf_beim_neuaufbau_des_index_kommt_trotzdem_voran(self):
        self.start()
        for i in range(4):
            self.s.neu("INBOX", mail("Shop <a@shop.test>", f"Bekannt {i}", mid=f"gf-i-{i}"))
        self.assertEqual(self.lauf("pruefen"), 0, self.aus)
        self.assertEqual(self.entscheide(*[(e, "behalten", "rechnung") for e in self.liste()]), 0, self.aus)
        self.s.neu("INBOX", mail("Shop <a@shop.test>", "Neu", mid="gf-i-neu"))
        (self.z / "UidIndex.json").unlink()
        alt = (self.z / "Pruefliste.json").read_bytes()
        with self.ablauf_im_abruf("hole_detail", 4):  # nur bekannte Mails gelesen
            self.assertEqual(self.lauf("pruefen"), 1, self.aus)
        self.assertEqual((self.z / "Pruefliste.json").read_bytes(), alt)
        with self.ablauf_im_abruf("hole_detail", 3):  # die ersten drei sind jetzt bekannt
            self.assertEqual(self.lauf("pruefen"), 0, self.aus)
        self.assertEqual([e["betreff"] for e in self.liste()], ["Neu"])

    def test_offene_junk_mails_nehmen_neuen_mails_nicht_die_zeit(self):
        self.start()
        for i in range(3):
            self.s.neu("Junk", mail("Shop <a@shop.test>", f"Junk {i}", mid=f"gf-j-{i}"))
        self.assertEqual(self.lauf("pruefen"), 0, self.aus)
        self.assertEqual(self.entscheide(*[(e, "behalten", "rechnung") for e in self.liste()]), 0, self.aus)
        self.s.neu("INBOX", mail("Shop <a@shop.test>", "Neu", mid="gf-j-neu"))
        with self.ablauf_im_abruf("hole_detail", 2):
            self.assertEqual(self.lauf("pruefen"), 0, self.aus)
        pl = json.loads((self.z / "Pruefliste.json").read_text(encoding="utf-8"))
        self.assertEqual([e["ordner"] for e in pl["eintraege"]], ["INBOX"])
        self.assertEqual(pl["noch_offen"], 3)

    def test_neue_und_offene_junk_mails_kommen_auch_bei_knapper_frist_alle_dran(self):
        # In jeden Lauf passt höchstens ein vollständiger Abruf, und jedes Mal kommt eine neue Mail dazu.
        self.start()
        for i in range(3):
            self.s.neu("Junk", mail("Shop <a@shop.test>", f"Junk {i}", mid=f"gf-w-j{i}"))
        self.assertEqual(self.lauf("pruefen"), 0, self.aus)
        self.assertEqual(self.entscheide(*[(e, "behalten", "rechnung") for e in self.liste()]), 0, self.aus)
        junk, neu = set(), set()
        for i in range(8):
            self.s.neu("INBOX", mail("Shop <a@shop.test>", f"Neu {i}", mid=f"gf-w-n{i}"))
            with self.ablauf_im_abruf("hole_detail", 2):
                self.assertEqual(self.lauf("pruefen"), 0, self.aus)
            for e in self.liste():
                (junk if e["ordner"] == "Junk" else neu).add(e["uid"])
            eigene = [(e, "behalten", "rechnung") for e in self.liste() if e["ordner"] == "INBOX"]
            if eigene:
                self.assertEqual(self.entscheide(*eigene), 0, self.aus)
        self.assertEqual(junk, {1, 2, 3})
        self.assertEqual(len(neu), 4)
        self.assertEqual(self.lauf("pruefen"), 0, self.aus)  # ohne Zeitnot ist alles wieder da
        self.assertEqual(len(self.liste()), 7)
        self.assertFalse(any(k.startswith("_junk") for k in m._lade_uid_index(self.z)))

    def test_verbindung_ist_nach_zeitablauf_tot(self):
        # Sonst gälte der Rest einer halb gelesenen Mail als Antwort auf den nächsten Befehl.
        for grund in ("Wartezeit", "Gesamtfrist"):
            with self.subTest(grund):
                uhr = {"t": 0.0}

                def recv_into(buf):
                    uhr["t"] += 10.0
                    raise TimeoutError
                sock = mock.Mock()
                sock.recv_into.side_effect = recv_into
                with mock.patch.object(m, "monotonic", side_effect=lambda: uhr["t"]):
                    s = m._FristSocket(sock, m._LaufFrist(5.0 if grund == "Gesamtfrist" else 100.0, 10.0))
                    with self.assertRaises(m.LaufzeitAbgelaufen if grund == "Gesamtfrist" else TimeoutError):
                        s.recv_into(bytearray(9))
                    sock.recv_into.side_effect = lambda buf: 9
                    for zugriff in (lambda: s.recv_into(bytearray(9)), lambda: s.sendall(b"x"), lambda: s.recv(1)):
                        with self.assertRaisesRegex(OSError, "nicht mehr verwendbar"):
                            zugriff()
                    sock.sendall.assert_not_called()

    def test_nachfrist_bricht_haengenden_move_ab_und_naechster_lauf_klaert(self):
        uhr = {"t": 100.0}

        def hook(bef, rest, srv, name, box):
            if bef == "UID" and rest.startswith("UID MOVE "):
                uhr["t"] += m.MAX_NACHFRIST + 1.0

        self.start(hook=hook)
        self.s.neu("INBOX", mail("Shop <a@shop.test>", "Werbung", mid="gf-nf"))
        self.assertEqual(self.lauf("pruefen"), 0, self.aus)
        self.assertEqual(self.entscheide(*[(e, "aussortieren", "werbung") for e in self.liste()]), 0, self.aus)
        with mock.patch.object(m, "monotonic", side_effect=lambda: uhr["t"]):
            self.assertEqual(self.lauf("verschieben", "--ausfuehren"), 1, self.aus)
        v, = m.lade(self.z / "Verlauf.json", {}).values()
        self.assertIn(v["transfer"]["phase"], ("vor_move", "move_bestaetigt"))  # je nach Zeitpunkt des Abbruchs
        with m.sperre(self.z):
            pass
        self.assertEqual(self.lauf("verschieben", "--ausfuehren"), 0, self.aus)
        self.assertEqual((len(self.s.ordner["INBOX"]["mails"]), len(self.s.ordner["Gefiltert"]["mails"])), (0, 1))
        self.assertEqual(len([b for b in self.s.befehle if b.startswith("UID MOVE")]), 1)
        self.assertNotIn("transfer", next(iter(m.lade(self.z / "Verlauf.json", {}).values())))

    def test_ablauf_mitten_im_abruf_meldet_suche_und_abmeldungen_unvollstaendig(self):
        self.start()
        for i in range(3):
            self.s.neu("INBOX", mail("Shop <a@shop.test>", f"Treffer {i}", mid=f"gf-n-{i}"))
        with self.ablauf_im_abruf("hole", 2):
            self.assertEqual(self.lauf("suchen", "--von", "shop.test"), 0, self.aus)
        self.assertIn("1 Treffer. WARNUNG UNVOLLSTÄNDIG: Gesamtfrist erreicht", self.aus)
        (self.z / "abm.json").write_text(json.dumps([
            {"name": "Shop", "domains": ["shop.test"], "datum": (HEUTE - dt.timedelta(days=10)).isoformat(),
             "status": "abgemeldet", "weg": "t", "beleg": "t"}]), encoding="utf-8")
        self.assertEqual(self.lauf("abmeldung-eintragen", "--datei", self.z / "abm.json"), 0, self.aus)
        with self.ablauf_im_abruf("hole", 3):  # zwei Abrufe je Mail, Ablauf bei der zweiten
            self.assertEqual(self.lauf("abmeldungen"), 0, self.aus)
        rep = json.loads((self.z / "Abmeldebericht.json").read_text(encoding="utf-8"))
        self.assertFalse(rep["vollstaendig"])
        self.assertEqual(sum(len(e["mails"]) for e in rep["eintraege"]), 1)
        self.assertLess(rep["durchsucht"]["INBOX"], 3)

    def test_senden_wird_nach_zeitablauf_nie_wiederholt(self):
        uhr = {"t": 0.0}
        sock = mock.Mock()
        sock.sendall.side_effect = [TimeoutError, None]  # ein Teil kann schon beim Server sein
        with mock.patch.object(m, "monotonic", side_effect=lambda: uhr["t"]):
            frist = m._LaufFrist(5.0, 180)
            with self.assertRaises(m.LaufzeitAbgelaufen):
                m._FristSocket(sock, frist).sendall(b"A1 UID MOVE 1 X\r\n")
        self.assertEqual(sock.sendall.call_count, 1)

    def test_pruefen_frist_nach_drei_von_sechs_mails(self):
        self.start()
        for i in range(6):
            self.s.neu("INBOX", mail("Shop <a@shop.test>", f"Mail {i + 1}", mid=f"gf-p-{i}"))
        uhr = {"t": 100.0}
        gelesen = {"n": 0}
        echt_hole = m.hole_detail

        def zaehl_hole(*args, **kwargs):
            erg = echt_hole(*args, **kwargs)
            gelesen["n"] += 1
            if gelesen["n"] == 3:
                uhr["t"] += m.MAX_LAUFZEIT + 1.0
            return erg

        with mock.patch.object(m, "monotonic", side_effect=lambda: uhr["t"]), \
                mock.patch.object(m, "hole_detail", side_effect=zaehl_hole):
            self.assertEqual(self.lauf("pruefen"), 0, self.aus)
        pl = json.loads((self.z / "Pruefliste.json").read_text(encoding="utf-8"))
        self.assertEqual(len(pl["eintraege"]), 3)
        self.assertEqual(pl["noch_offen"], 3)
        self.assertIn("Gesamtfrist", self.aus)
        self.assertEqual(self.entscheide(*[(e, "behalten", "rechnung") for e in pl["eintraege"]]), 0, self.aus)
        self.assertEqual(self.lauf("pruefen"), 0, self.aus)
        pl2 = json.loads((self.z / "Pruefliste.json").read_text(encoding="utf-8"))
        self.assertEqual(len(pl2["eintraege"]), 3)
        self.assertEqual(pl2["noch_offen"], 0)

    def test_troepfelndes_fetch_stoppt_sperre_frei_alte_pruefliste_unveraendert(self):
        import time
        self.start()
        self.s.neu("INBOX", mail("Shop <a@shop.test>", "Erste", mid="gf-t-1"))
        self.assertEqual(self.lauf("pruefen"), 0, self.aus)
        self.assertEqual(self.entscheide(*[(e, "behalten", "rechnung") for e in self.liste()]), 0, self.aus)
        alt_bytes = (self.z / "Pruefliste.json").read_bytes()
        self.s.neu("INBOX", mail("Shop <a@shop.test>", "Zweite", mid="gf-t-2"))

        setup = Sitzung.setup

        def troepfelnd(sitzung):
            setup(sitzung)
            schreiben = sitzung.wfile.write

            def write(d):
                if b"FETCH (UID 2 " in d:
                    try:
                        for i in range(len(d)):
                            schreiben(d[i:i + 1])
                            sitzung.wfile.flush()
                            time.sleep(0.03)
                    except OSError:
                        return 0
                    return len(d)
                try:
                    return schreiben(d)
                except OSError:
                    return 0

            sitzung.wfile = mock.Mock(write=write, flush=lambda: None, closed=False)

        start = time.monotonic()
        with mock.patch.object(m, "MAX_LAUFZEIT", 0.25), mock.patch.object(Sitzung, "setup", troepfelnd):
            rc = self.lauf("pruefen")
        dauer = time.monotonic() - start
        self.assertEqual(rc, 1, self.aus)
        self.assertIn("Gesamtfrist", self.aus)
        if ZEITMESSUNG:
            self.assertLess(dauer, 2.0)
        with m.sperre(self.z):
            pass
        self.assertEqual((self.z / "Pruefliste.json").read_bytes(), alt_bytes)

    def test_verschieben_frist_nach_move_beendet_bewegung_und_laesst_rest_vorgemerkt(self):
        uhr = {"t": 100.0}

        def hook(bef, rest, srv, name, box):
            if bef == "UID" and rest.startswith("UID MOVE "):
                uhr["t"] += m.MAX_LAUFZEIT + 1.0

        self.start(hook=hook)
        self.s.neu("INBOX", mail("Shop <a@shop.test>", "Werbung 1", mid="gf-v-1"))
        self.s.neu("INBOX", mail("Shop <a@shop.test>", "Werbung 2", mid="gf-v-2"))
        self.assertEqual(self.lauf("pruefen"), 0, self.aus)
        self.assertEqual(self.entscheide(*[(e, "aussortieren", "werbung") for e in self.liste()]), 0, self.aus)
        with mock.patch.object(m, "monotonic", side_effect=lambda: uhr["t"]):
            self.assertEqual(self.lauf("verschieben", "--ausfuehren"), 0, self.aus)
        self.assertEqual(len(self.s.ordner["Gefiltert"]["mails"]), 1)
        self.assertEqual(len(self.s.ordner["INBOX"]["mails"]), 1)
        verlauf = list(m.lade(self.z / "Verlauf.json", {}).values())
        stati = sorted(v["status"] for v in verlauf)
        self.assertEqual(stati, ["offen", "verschoben"])
        self.assertTrue(all("transfer" not in v for v in verlauf))
        self.assertIn("Gesamtfrist", self.aus)

    def test_sortieren_zwei_mails_erste_einsortiert_zweite_vorgemerkt(self):
        uhr = {"t": 100.0}

        def hook(bef, rest, srv, name, box):
            if bef == "UID" and rest.startswith("UID MOVE "):
                uhr["t"] += m.MAX_LAUFZEIT + 1.0

        self.start(hook=hook)
        self.s.ordner["Haus"] = {"val": 42, "next": 1, "modseq": 1, "attrs": ["\\HasNoChildren"], "mails": {}}
        vorher_themen = m.THEMENORDNER
        self.addCleanup(lambda: setattr(m, "THEMENORDNER", vorher_themen))
        m.einstellungen_anwenden({"themenordner": ["Haus"]})
        self.s.neu("INBOX", mail("Shop <a@shop.test>", "Haus 1", mid="gf-s-1"))
        self.s.neu("INBOX", mail("Shop <a@shop.test>", "Haus 2", mid="gf-s-2"))
        self.assertEqual(self.lauf("pruefen"), 0, self.aus)
        e1, e2 = self.liste()
        (self.z / "e.json").write_text(json.dumps([
            {"instanz_id": e["instanz_id"], "sha256": e["sha256"],
             "entscheidung": "behalten", "art": "rechnung", "grund": "Test", "zielordner": "Haus"}
            for e in (e1, e2)
        ]), encoding="utf-8")
        self.assertEqual(self.lauf("entscheiden", "--datei", self.z / "e.json"), 0, self.aus)
        with mock.patch.object(m, "monotonic", side_effect=lambda: uhr["t"]):
            self.assertEqual(self.lauf("sortieren", "--ausfuehren"), 0, self.aus)
        self.assertEqual(len(self.s.ordner["Haus"]["mails"]), 1)
        self.assertEqual(len(self.s.ordner["INBOX"]["mails"]), 1)
        verlauf = list(m.lade(self.z / "Verlauf.json", {}).values())
        self.assertEqual(sorted((v["status"], v.get("sortierung")) for v in verlauf),
                         [("bleibt", "offen"), ("einsortiert", "einsortiert")])
        self.assertTrue(all("transfer" not in v for v in verlauf))
        self.assertIn("Gesamtfrist", self.aus)

    def test_suchen_und_abmeldungen_melden_unvollstaendig_bei_frist(self):
        self.start()
        for i in range(3):
            self.s.neu("INBOX", mail("Shop <a@shop.test>", f"Treffer {i + 1}", mid=f"gf-sa-{i}"))
        uhr = {"t": 100.0}
        gelesen = {"n": 0}
        echt_hole = m.hole

        def zaehl_hole(*args, **kwargs):
            erg = echt_hole(*args, **kwargs)
            gelesen["n"] += 1
            if gelesen["n"] == 1:
                uhr["t"] += m.MAX_LAUFZEIT + 1.0
            return erg

        with mock.patch.object(m, "monotonic", side_effect=lambda: uhr["t"]), \
                mock.patch.object(m, "hole", side_effect=zaehl_hole):
            self.assertEqual(self.lauf("suchen", "--von", "shop.test"), 0, self.aus)
        self.assertIn("UNVOLLSTÄNDIG", self.aus)
        self.assertIn("Gesamtfrist", self.aus)

        ab = (HEUTE - dt.timedelta(days=10)).isoformat()
        (self.z / "abm.json").write_text(json.dumps([
            {"name": "Shop", "domains": ["shop.test"], "datum": ab, "status": "abgemeldet", "weg": "t", "beleg": "t"},
        ]), encoding="utf-8")
        self.assertEqual(self.lauf("abmeldung-eintragen", "--datei", self.z / "abm.json"), 0, self.aus)
        uhr["t"], gelesen["n"] = 200.0, 0
        with mock.patch.object(m, "monotonic", side_effect=lambda: uhr["t"]), \
                mock.patch.object(m, "hole", side_effect=zaehl_hole):
            self.assertEqual(self.lauf("abmeldungen"), 0, self.aus)
        self.assertIn("UNVOLLSTÄNDIG", self.aus)
        self.assertIn("Gesamtfrist", self.aus)
        rep = json.loads((self.z / "Abmeldebericht.json").read_text(encoding="utf-8"))
        self.assertFalse(rep["vollstaendig"])


if __name__ == "__main__":
    unittest.main(verbosity=1)
