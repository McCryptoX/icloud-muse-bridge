#!/usr/bin/env python3
"""Live-Test der IMAP/CalDAV-Fassung gegen ein eigenes Testkonto, etwa bei IONOS.

Prüft genau die Pakete, die Muse installieren würde: imap-mail-*.zip und caldav-kalender-*.zip aus dem
Ordner darüber, gegen deren SHA256SUMS. Sie werden in einen temporären Ordner entpackt und dort wie
bei Muse aufgerufen, als eigene Prozesse. Dein Profil und die iCloud-Fassung bleiben unberührt.

Mail, nur lesend: Steckbrief des Servers, --vorab, anbieter, zugang, verbindung, pruefen, kopfkette
für bis zu fünf Mails, Vorschlag der Echtheitskennung (authserv-id) und die Kontrolle, dass der
Gelesen-Status unverändert bleibt. Es wird nichts verschoben, angelegt oder gelöscht.
Kalender, nur im Testkalender, den du nennst: Schreibsperre ohne Probe, schreibprobe, anlegen,
Doppel-Erkennung, aendern, loeschen und die Kontrolle, dass nichts übrig bleibt.

Das Kennwort wird verdeckt abgefragt oder mit --zugang aus einer Datei gelesen (JSON oder ZIP mit genau
einer JSON-Datei). Es wird nie ausgegeben, jede Ausgabe wird geprüft. Die Kontoadresse erscheint als
<konto>, jede andere Mailadresse als <adresse>.

Aufruf:  python3.12 -B live_test_variante.py [--zugang DATEI] [--nur mail|kalender]
"""
import argparse
import datetime as dt
import getpass
import hashlib
import imaplib
import io
import json
import os
import re
import secrets
import shutil
import ssl
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path
from urllib.parse import urlparse

HIER = Path(__file__).resolve().parent
GESPERRT = re.compile(r"(^|\.)(icloud\.com|me\.com|mac\.com|apple\.com)\.?$", re.I)
TITEL = "Muse Livetest"

# Diese Haken ersetzt nur der Selbsttest.
EINGABE = input
KENNWORT_EINGABE = getpass.getpass
BERICHT_ORDNER = HIER


def imap_oeffnen(host):
    return imaplib.IMAP4_SSL(host, 993, ssl_context=ssl.create_default_context(), timeout=60)


def programm(ordner, skript, argv, umgebung):
    """Ein Programm der Fassung als eigener Prozess, wie Muse es aufruft. (Code, stdout, stderr)"""
    r = subprocess.run([sys.executable, "-I", "-B", skript, *map(str, argv)], cwd=ordner, env=umgebung,
                       stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=300)
    return r.returncode, r.stdout, r.stderr


class Abbruch(Exception):
    pass


class Bericht:
    def __init__(self):
        self.zeilen, self.geheim, self.konto, self.masken = [], [], [], []
        self.zaehler = {}

    def schwaerzen(self, text):
        text = str(text)
        for g in self.geheim:
            if g and g in text:
                self.zeilen.append("FEHLER: Ein Kennwort stand in einer Ausgabe. Sie wurde geschwärzt.")
                self.zaehler["FEHLER"] = self.zaehler.get("FEHLER", 0) + 1
                text = text.replace(g, "<KENNWORT>")
        for k in self.konto:
            if k:
                text = re.sub(re.escape(k), "<konto>", text, flags=re.I)
        for wert, ersatz in self.masken:
            if wert:
                text = text.replace(wert, ersatz)
        return re.sub(r"[A-Za-z0-9._%+-]+@(?![A-Za-z0-9.-]*example\.invalid\b)[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+",
                      "<adresse>", text)

    def __call__(self, status, text):
        zeile = self.schwaerzen(f"{status}: {text}")
        self.zaehler[status] = self.zaehler.get(status, 0) + 1
        self.zeilen.append(zeile)
        print(zeile, flush=True)

    def block(self, titel, text, max_zeilen=60):
        zeilen = self.schwaerzen(text).strip().splitlines()
        if len(zeilen) > max_zeilen:
            zeilen = zeilen[:max_zeilen] + [f"… ({len(zeilen) - max_zeilen} weitere Zeilen)"]
        aus = [f"  ┌ {titel}"] + [f"  │ {z}" for z in zeilen] + ["  └"]
        self.zeilen.extend(aus)
        print("\n".join(aus), flush=True)

    def abschnitt(self, titel):
        self.zeilen.append(f"\n== {titel} ==")
        print(f"\n== {titel} ==", flush=True)


B = Bericht()


def frage(text, vorgabe=""):
    antwort = EINGABE(f"{text}{f' [{vorgabe}]' if vorgabe else ''}: ").strip()
    return antwort or vorgabe


def zugang_lesen(pfad):
    """Konto und Kennwort aus JSON oder ZIP. Gibt nie einen Wert aus."""
    p = Path(pfad).expanduser()
    if not p.is_file() or p.stat().st_size > 65536:
        raise Abbruch("Zugangsdatei fehlt oder ist zu groß.")
    roh = p.read_bytes()
    if roh[:4] == b"PK\x03\x04":
        with zipfile.ZipFile(io.BytesIO(roh)) as zf:
            teile = [i for i in zf.infolist() if not i.is_dir() and not i.filename.startswith("__MACOSX/")
                     and Path(i.filename).name != ".DS_Store"]
            if len(teile) != 1 or not teile[0].filename.lower().endswith(".json"):
                raise Abbruch("Die ZIP muss genau eine JSON-Datei enthalten.")
            roh = zf.read(teile[0])
    try:
        d = json.loads(roh.decode("utf-8-sig"))
    except (UnicodeDecodeError, ValueError):
        raise Abbruch("Zugangsdatei ist kein gültiges JSON.") from None
    konto = next((d[x] for x in ("imap_id", "benutzername", "konto", "apple_id") if isinstance(d.get(x), str)), "")
    kennwort = next((d[x] for x in ("kennwort", "app_kennwort", "passwort") if isinstance(d.get(x), str)), "")
    if not konto.strip() or not kennwort:
        raise Abbruch("Zugangsdatei braucht Konto (imap_id oder benutzername) und kennwort.")
    return konto.strip(), kennwort


def pakete_finden():
    for ort in (HIER.parent, HIER.parent / "dist-variante", HIER):
        if (ort / "SHA256SUMS").is_file():
            return ort
    raise Abbruch("SHA256SUMS mit den Paketen nicht gefunden (im Ordner über diesem Skript).")


def pakete_entpacken(ziel):
    ort = pakete_finden()
    summen = {}
    for zeile in (ort / "SHA256SUMS").read_text(encoding="utf-8").splitlines():
        teile = zeile.split()
        if len(teile) == 2:
            summen[teile[1]] = teile[0]
    ordner = {}
    for paket in ("imap-mail", "caldav-kalender"):
        namen = [n for n in summen if n.startswith(paket + "-") and n.endswith(".zip")]
        if len(namen) != 1:
            raise Abbruch(f"Paket {paket} fehlt in SHA256SUMS.")
        daten = (ort / namen[0]).read_bytes()
        if hashlib.sha256(daten).hexdigest() != summen[namen[0]]:
            raise Abbruch(f"{namen[0]} passt nicht zu SHA256SUMS.")
        with zipfile.ZipFile(io.BytesIO(daten)) as zf:
            for info in zf.infolist():
                teile = Path(info.filename).parts
                if len(teile) != 2 or teile[0] != paket or ".." in teile or info.is_dir():
                    raise Abbruch(f"{namen[0]} enthält einen unerwarteten Eintrag.")
                (ziel / paket).mkdir(mode=0o700, exist_ok=True)
                (ziel / paket / teile[1]).write_bytes(zf.read(info))
        ordner[paket] = ziel / paket
        B("OK", f"{namen[0]} passt zu SHA256SUMS und ist entpackt.")
    return ordner


def upload(tmp, konto, kennwort):
    p = tmp / f"upload-{secrets.token_hex(4)}.json"
    fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump({"benutzername": konto, "kennwort": kennwort}, f)
    return p


def pruefe(bedingung, ok_text, fehler_text, status="ABWEICHUNG"):
    B("OK" if bedingung else status, ok_text if bedingung else fehler_text)
    return bedingung


# ---------------------------------------------------------------- Mail --

def steckbrief(host, konto, kennwort):
    c = imap_oeffnen(host)
    try:
        c.login(konto, kennwort)
        caps = c.capabilities
        B("HINWEIS", "Erweiterungen: " + " ".join(sorted(x for x in caps if x in (
            "MOVE", "UIDPLUS", "CONDSTORE", "SPECIAL-USE", "NAMESPACE", "ESEARCH", "UTF8=ACCEPT"))))
        _, liste = c.list()
        merkmale = {}
        for roh in liste or []:
            zeile = roh.decode("utf-8", "replace") if isinstance(roh, bytes) else str(roh)
            m = re.match(r'\(([^)]*)\)\s+(?:"[^"]*"|NIL)\s+(.*)$', zeile)
            if m:
                merkmale[m[2].strip('"')] = m[1]
        B("HINWEIS", f"{len(merkmale)} Ordner. Spam am Merkmal \\Junk: "
          + (", ".join(n for n, a in merkmale.items() if "\\Junk" in a) or "keiner")
          + ". Papierkorb am Merkmal \\Trash: " + (", ".join(n for n, a in merkmale.items() if "\\Trash" in a) or "keiner"))
        typ, daten = c.select('"INBOX"', readonly=True)
        anzahl = int(daten[0]) if typ == "OK" else -1
        flags = gelesen_status(c)
        return anzahl, flags
    finally:
        try:
            c.logout()
        except Exception:
            pass


def gelesen_status(c):
    typ, daten = c.uid("SEARCH", None, "ALL")
    uids = [int(x) for x in (daten[0] or b"").split()][-50:] if typ == "OK" else []
    stand = {}
    for uid in uids:
        typ, antwort = c.uid("FETCH", str(uid), "(FLAGS)")
        text = b" ".join(x if isinstance(x, bytes) else b" ".join(x) for x in antwort if x)
        stand[uid] = b"\\Seen" in text
    return stand


def gelesen_nachher(host, konto, kennwort):
    c = imap_oeffnen(host)
    try:
        c.login(konto, kennwort)
        c.select('"INBOX"', readonly=True)
        return gelesen_status(c)
    finally:
        try:
            c.logout()
        except Exception:
            pass


def urteile(z):
    try:
        liste = json.loads((z / "Pruefliste.json").read_text(encoding="utf-8"))["eintraege"]
    except (OSError, ValueError, KeyError):
        return {}
    return {(e["ordner"], e["uid"]): (e["echtheit"]["urteil"], e["echtheit"]["beleg"]) for e in liste}


def oberste_kennung(kette):
    """dienst der Authentication-Results-Zeilen über der obersten Received-Zeile."""
    oben = []
    for eintrag in kette:
        if eintrag["kopf"].lower() == "received":
            break
        if eintrag["kopf"].lower() == "authentication-results":
            oben.append(eintrag.get("dienst"))
    return oben


def mail_test(ordner, host, konto, kennwort, tmp, umgebung):
    B.abschnitt("Mail (nur lesend)")
    z = ordner / "zustand"
    def lauf(*argv):
        code, aus, fehler = programm(ordner, "imap_mail.py", argv, umgebung)
        return code, (aus + fehler).strip()
    code, text = lauf("--vorab")
    pruefe(code == 0 and "Anbieterkette 5/5 OK" in text, "--vorab: beide Headervergleiche OK.", f"--vorab: {text}")
    anzahl, vorher = steckbrief(host, konto, kennwort)
    B("HINWEIS", f"INBOX enthält {anzahl} Mails.")
    if frage(f"Ist {host} ein reines Testkonto? Zum Fortfahren TEST eingeben") != "TEST":
        raise Abbruch("Mailtest nicht bestätigt.")
    code, text = lauf("pruefen")
    pruefe(code == 1 and "Kein Anbieter festgelegt" in text, "Ohne Anbieter startet nichts.", f"Ohne Anbieter: {text}")
    code, text = lauf("anbieter", "--festlegen", "--name", "Livetest", "--host", host, "--bestaetigt", "Livetest")
    if not pruefe(code == 0, "anbieter --festlegen.", f"anbieter: {text}", "FEHLER"):
        return
    datei = upload(tmp, konto, kennwort)
    code, text = lauf("zugang", "--einlesen", datei)
    datei.unlink()
    if not pruefe(code == 0 and kennwort not in (z / "zugang.json").read_text(), "zugang --einlesen, verschlüsselt.",
                  f"zugang: {text}", "FEHLER"):
        return
    (z / "einstellungen.json").write_text(json.dumps({"konto": konto, "name": "Livetest", "sortieren": "aus"}))
    os.chmod(z / "einstellungen.json", 0o600)
    code, text = lauf("verbindung")
    B.block("verbindung", text)
    if not pruefe(code == 0, "verbindung.", "verbindung gescheitert.", "FEHLER"):
        return
    code, text = lauf("pruefen")
    if not pruefe(code == 0, "pruefen.", f"pruefen: {text[-300:]}", "FEHLER"):
        return
    stand = urteile(z)
    B("HINWEIS", f"Ohne Echtheitskennung: {sum(u == 'ok' for u, _ in stand.values())} ok, "
      f"{sum(u != 'ok' for u, _ in stand.values())} auffällig (erwartet: alle auffällig).")
    pruefe(all(u != "ok" for u, _ in stand.values()), "Ohne Kennung ist keine Mail belegt.",
           "Ohne Kennung gilt eine Mail als echt.")
    inbox = sorted(uid for o, uid in stand if o == "INBOX")[-5:]
    kennungen, ketten = [], {}
    for uid in inbox:
        code, text, fehler = programm(ordner, "imap_mail.py", ("kopfkette", "--ordner", "INBOX", "--uid", uid), umgebung)
        if code != 0:
            B("ABWEICHUNG", f"kopfkette UID {uid}: {(text + fehler)[-200:]}")
            continue
        d = json.loads(text)
        ketten[uid] = d
        B.block(f"kopfkette INBOX UID {uid}", json.dumps(d["kette"], ensure_ascii=False, indent=0))
        kennungen.append(tuple(oberste_kennung(d["kette"])))
    gefunden = {k for k in kennungen if k}
    if len(gefunden) == 1 and len(next(iter(gefunden))) == 1 and all(len(k) == 1 for k in kennungen if k):
        dienst = next(iter(gefunden))[0]
        B("HINWEIS", f"Über der obersten Received-Zeile steht bei {sum(bool(k) for k in kennungen)} von "
          f"{len(kennungen)} Mails genau eine Authentication-Results-Zeile von {dienst}.")
        if frage(f"Kennung {dienst} für diesen Test übernehmen? (ja/nein)", "nein") == "ja":
            code, text = lauf("anbieter", "--festlegen", "--name", "Livetest", "--host", host,
                              "--authserv-id", dienst, "--bestaetigt", "Livetest")
            pruefe(code == 0, f"authserv-id {dienst} festgelegt.", f"anbieter: {text}", "FEHLER")
            code, text = lauf("pruefen")
            stand = urteile(z)
            B("HINWEIS", f"Mit Kennung: {sum(u == 'ok' for u, _ in stand.values())} ok, "
              f"{sum(u != 'ok' for u, _ in stand.values())} auffällig.")
            for (o, uid), (u, beleg) in sorted(stand.items()):
                B("HINWEIS", f"{o} UID {uid}: {u} ({beleg})")
    elif not gefunden:
        B("HINWEIS", "Keine Authentication-Results-Zeile über der obersten Received-Zeile. Die Fassung bleibt "
          "bei diesem Anbieter beim Lesen und Melden, bis die Kette geklärt ist.")
    else:
        B("HINWEIS", "Uneinheitliche Kennungen über der obersten Received-Zeile: "
          + ", ".join(sorted({x or '?' for k in gefunden for x in k})))
    nachher = gelesen_nachher(host, konto, kennwort)
    pruefe(all(nachher.get(u) == s for u, s in vorher.items()), "Gelesen-Status aller Mails unverändert.",
           "Der Gelesen-Status hat sich verändert.")


# ------------------------------------------------------------- Kalender --

def kalender_test(ordner, url, testkalender, konto, kennwort, tmp, umgebung):
    B.abschnitt("Kalender (nur im Testkalender)")
    teil = urlparse(url)
    def json_lauf(*argv):
        code, text, fehler = programm(ordner, "caldav_kalender.py", argv, umgebung)
        try:
            return code, json.loads(text.strip().splitlines()[-1])
        except (ValueError, IndexError):
            return code, {"ok": False, "fehler": (text + fehler)[-300:]}
    code, d = json_lauf("anbieter", "--festlegen", "--name", "Livetest", "--host", teil.hostname,
                        "--start", teil.path or "/", "--bestaetigt", "Livetest")
    if not pruefe(code == 0, "anbieter --festlegen.", f"anbieter: {d}", "FEHLER"):
        return
    datei = upload(tmp, konto, kennwort)
    code, d = json_lauf("zugang", "--einlesen", datei)
    datei.unlink()
    if not pruefe(code == 0 and d.get("verschluesselt") is True, "zugang --einlesen, verschlüsselt.", f"zugang: {d}", "FEHLER"):
        return
    code, d = json_lauf("verbindung")
    if not pruefe(code == 0, "verbindung.", f"verbindung: {d}", "FEHLER"):
        return
    namen = d.get("kalender_gesamt", [])
    B.masken.extend((n, "<kalender>") for n in sorted(namen, key=len, reverse=True) if n != testkalender)
    B("HINWEIS", f"{len(namen)} Kalender gefunden.")
    if not pruefe(testkalender in namen, f"Testkalender „{testkalender}“ gefunden.",
                  f"Testkalender „{testkalender}“ fehlt.", "FEHLER"):
        return
    antwort = tmp / "einrichten.json"
    antwort.write_text(json.dumps({"lesen": [testkalender], "schreiben": [testkalender]}))
    code, d = json_lauf("einrichten", "--speichern", antwort)
    if not pruefe(code == 0, "einrichten --speichern.", f"einrichten: {d}", "FEHLER"):
        return
    tag = (dt.date.today() + dt.timedelta(days=60)).isoformat()
    titel = f"{TITEL} {secrets.token_hex(4)}"
    code, d = json_lauf("anlegen", "--kalender", testkalender, "--titel", titel, "--datum", tag, "--von", "10:00")
    pruefe(code == 1 and "schreibprobe" in d.get("fehler", ""), "Ohne Schreibprobe ist Schreiben gesperrt.",
           f"Schreiben ohne Probe: {d}")
    code, d = json_lauf("schreibprobe", "--kalender", testkalender)
    B.block("schreibprobe", json.dumps(d, ensure_ascii=False, indent=0))
    if not d.get("aufgeraeumt", False):
        B("HINWEIS", "Bitte „Muse Schreibprobe“ am 1.1.2000 im Testkalender von Hand löschen.")
    if not pruefe(code == 0 and d.get("schreiben") == "frei", "schreibprobe: Server prüft If-Match, Schreiben frei.",
                  f"schreibprobe: {d.get('grund') or d.get('fehler')}"):
        return
    code, d = json_lauf("anlegen", "--kalender", testkalender, "--titel", titel, "--datum", tag, "--von", "10:00", "--probe")
    pruefe(code == 0, "anlegen --probe.", f"anlegen --probe: {d}")
    code, d = json_lauf("anlegen", "--kalender", testkalender, "--titel", titel, "--datum", tag, "--von", "10:00")
    if not pruefe(code == 0, "anlegen.", f"anlegen: {d}", "FEHLER"):
        return
    try:
        code, d = json_lauf("anlegen", "--kalender", testkalender, "--titel", titel, "--datum", tag, "--von", "10:00")
        pruefe(code == 0 and d.get("angelegt") is False and d.get("bereits_vorhanden") is True,
               "Doppelter Termin wird erkannt, nichts angelegt.", f"Doppel: {d}")
        code, d = json_lauf("termine", "--datum", tag, "--kalender", testkalender)
        treffer = [t for t in d.get("termine", []) if t.get("titel") == titel]
        if not pruefe(len(treffer) == 1 and "id" in treffer[0], "Termin gelesen, mit id.", f"termine: {d}", "FEHLER"):
            return
        tid = treffer[0]["id"]
        code, d = json_lauf("aendern", "--kalender", testkalender, "--id", tid, "--von", "11:00", "--probe")
        pruefe(code == 0, "aendern --probe.", f"aendern --probe: {d}")
        code, d = json_lauf("aendern", "--kalender", testkalender, "--id", tid, "--von", "11:00")
        pruefe(code == 0, "aendern (Versionskennung im Format nach RFC 7232).", f"aendern: {d}")
        code, d = json_lauf("termine", "--datum", tag, "--kalender", testkalender)
        neu = [t for t in d.get("termine", []) if t.get("titel") == titel]
        pruefe(len(neu) == 1 and "T11:00" in str(neu[0].get("start")), "Änderung ist auf dem Server.", f"termine: {neu}")
        code, d = json_lauf("loeschen", "--kalender", testkalender, "--id", tid, "--probe")
        pruefe(code == 0, "loeschen --probe.", f"loeschen --probe: {d}")
        code, d = json_lauf("loeschen", "--kalender", testkalender, "--id", tid)
        pruefe(code == 0, "loeschen.", f"loeschen: {d}")
    finally:
        rest = []
        for datum in (tag, "2000-01-01"):
            code, d = json_lauf("termine", "--datum", datum, "--kalender", testkalender)
            rest += [t.get("titel") for t in d.get("termine", []) if str(t.get("titel", "")).startswith(("Muse Livetest", "Muse Schreibprobe"))]
        pruefe(not rest, "Keine Testtermine übrig.", f"Übrig, bitte von Hand löschen: {', '.join(rest)} ({tag})")


def main(argv=None):
    p = argparse.ArgumentParser(description="Live-Test der IMAP/CalDAV-Fassung")
    p.add_argument("--zugang")
    p.add_argument("--nur", choices=("mail", "kalender"))
    a = p.parse_args(argv)
    if sys.version_info < (3, 12):
        print("Bitte mit Python 3.12 starten (das Mailprogramm braucht 3.12).", file=sys.stderr)
        return 1
    tmp = Path(tempfile.mkdtemp(prefix="imap-caldav-livetest-"))
    os.chmod(tmp, 0o700)
    try:
        B.abschnitt("Vorbereitung")
        konto, kennwort = zugang_lesen(a.zugang) if a.zugang else (
            frage("Kontoadresse des Testkontos"), KENNWORT_EINGABE("Kennwort (wird nicht angezeigt): "))
        B.geheim.append(kennwort)
        B.konto.append(konto)
        B("OK", "Zugang gelesen. Er wird nicht gespeichert.")
        ordner = pakete_entpacken(tmp)
        heim = tmp / "heim"
        heim.mkdir(mode=0o700)
        umgebung = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": str(heim), "LANG": "C.UTF-8",
                    "ICLOUD_MUSE_SCHLUESSEL": str(tmp / "schluessel" / "schluessel")}
        if os.environ.get("TZ"):
            umgebung["TZ"] = os.environ["TZ"]
        if a.nur != "kalender":
            host = frage("IMAP-Server", "imap.ionos.de").lower()
            if GESPERRT.search(host):
                raise Abbruch("iCloud ist für diesen Test gesperrt.")
            mail_test(ordner["imap-mail"], host, konto, kennwort, tmp, umgebung)
        if a.nur != "mail":
            url = frage("CalDAV-Adresse", "https://dav.mailbusiness.ionos.de/")
            if urlparse(url).scheme != "https" or GESPERRT.search(urlparse(url).hostname or ""):
                raise Abbruch("Nur https und nicht iCloud.")
            testkalender = frage("Name des leeren Testkalenders", "Muse-Test")
            kalender_test(ordner["caldav-kalender"], url, testkalender, konto, kennwort, tmp, umgebung)
        nichts_im_heim = not any(heim.iterdir())
        pruefe(nichts_im_heim, "Ersatz-Profil leer: kein Schlüssel und keine Datei im Profil.",
               "Im Ersatz-Profil liegt etwas: " + ", ".join(x.name for x in heim.iterdir()))
    except Abbruch as ex:
        B("FEHLER", str(ex))
    except Exception as ex:  # Bericht trotzdem schreiben, ohne Inhalte
        B("FEHLER", f"Unerwarteter Fehler ({type(ex).__name__}).")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    B.abschnitt("Ergebnis")
    zusammen = ", ".join(f"{n} {s}" for s, n in sorted(B.zaehler.items()))
    B("HINWEIS", zusammen)
    pfad = BERICHT_ORDNER / f"ergebnis-variante-{dt.datetime.now().strftime('%Y-%m-%d-%H%M')}.txt"
    pfad.write_text("\n".join(B.zeilen) + "\n", encoding="utf-8")
    os.chmod(pfad, 0o600)
    print(f"\nBericht ohne Kennwort und mit <konto> statt Adresse: {pfad}")
    return 1 if B.zaehler.get("FEHLER") else 0


if __name__ == "__main__":
    sys.exit(main())
