#!/usr/bin/env python3
"""IMAP-Fassung des Mailprogramms für andere Anbieter, etwa IONOS.

Liegt neben einer unveränderten icloud_mail.py und ersetzt nur, was dort fest auf iCloud steht:
Server, Kennwortformat, die Kette der vertrauenswürdigen Echtheitsergebnisse, den Papierkorb über
\\Trash und die Meldungstexte. Alle Befehle und Sicherungen sind dieselben.

Zusätzlich:
  anbieter --zeigen
  anbieter --festlegen --name N --host H [--authserv-id A] --bestaetigt WER
  kopfkette --ordner INBOX --uid N     Aufbau der Kopfzeilen einer Mail, ohne Adressen (nur lesend)
  --vorab                              Headerbeispiele beider Fassungen offline prüfen
"""
import argparse
import contextlib
import email
import email.policy
import io
import json
import os
import re
import sys
from pathlib import Path

HIER = Path(__file__).resolve().parent
sys.dont_write_bytecode = True
for _ort in (HIER, HIER.parent / "mail"):
    if (_ort / "icloud_mail.py").is_file():
        sys.path.insert(0, str(_ort))
        break
sys.path.insert(0, str(HIER))
import anbieter as A  # noqa: E402
import icloud_mail as m  # noqa: E402

VARIANTE = "0.1.0"
VERSION = f"{VARIANTE} (Basis {m.VERSION})"
ART = "imap"
ANBIETER = None

# Bis ein Anbieter bestätigt ist, zeigt alles auf einen nie erreichbaren Namen.
m.HOST, m.PORT = A.PLATZHALTER, 993
m._KRYPTO_KONTEXT = A.kontext(ART, A.PLATZHALTER)
m._APP_KENNWORT = A.KENNWORT
m._ZUGANG_KENNWORT = ("kennwort_mail", "kennwort", "app_kennwort")
m._ZUGANG_ALLE_KENNWOERTER = ("kennwort", "kennwort_mail", "kennwort_kalender", "app_kennwort",
                              "app_kennwort_mail", "app_kennwort_kalender", "icloud_app_passwort")
_str_original = m.Stopp.__str__
m.Stopp.__str__ = lambda self: A.umschreiben(_str_original(self), (ANBIETER or {}).get("name"))


def _schluessel_pfad():
    p = os.environ.get("ICLOUD_MUSE_SCHLUESSEL")
    if p:
        return Path(p)
    if os.environ.get("ICLOUD_MAIL_TESTMODUS") == "1":
        return None
    return Path.home() / ".config" / "imap-caldav-muse" / "schluessel"


_passwort_original = m.passwort


def passwort(zustand):
    if os.environ.get("ICLOUD_APP_PASSWORT"):
        raise m.Stopp("In der IMAP-Fassung kommt das Kennwort nur aus zugang --einlesen. "
                      "ICLOUD_APP_PASSWORT nicht setzen.")
    return _passwort_original(zustand)


_auswerten_original = m._zugang_auswerten


def _zugang_auswerten(daten, schluessel):
    # Nur die verschlüsselte, an den Server gebundene Form. Klartext ginge an jeden Server.
    if not isinstance(daten, dict) or "format" not in daten:
        raise m._zf("zugang.json ist nicht verschlüsselt. Zugangsdatei mit zugang --einlesen neu übernehmen.")
    return _auswerten_original(daten, schluessel)


_finde_original = m.finde_ordner


def finde_ordner(ordner, name, attr=None):
    """Den Papierkorb wie Junk am Merkmal erkennen (bei IONOS etwa „Papierkorb“)."""
    if name == "Deleted Messages" and attr is None:
        attr = b"\\trash"
    return _finde_original(ordner, name, attr)


def _ar_teil(wert):
    """(authserv-id, geprüfte Ergebnisse oder None). Dieselben Klauselprüfungen wie bei iCloud."""
    authserv, trenn, rest = wert.partition(";")
    teile = authserv.split()
    dienst = teile[0].lower() if teile else ""
    if not trenn or not re.fullmatch(r"[a-z0-9.-]+(?:\s+\d+)?", authserv.strip(), re.I):
        return dienst, None
    rest = m._ohne_kommentar(rest)
    for klausel in rest.lower().split(";"):
        methoden = re.findall(r"(?:^|\s)(dmarc|dkim|spf|arc|bimi)\s*=", klausel)
        felder = re.findall(r"(?:^|\s)(header\.[dsib]|header\.from|smtp\.mailfrom)\s*=", klausel)
        if len(methoden) > 1 or len(felder) != len(set(felder)):
            return dienst, None
    return dienst, (rest if rest.strip() else None)


def vertrauenswuerdige_auth_header(mail):
    """Nur Ergebnisse, die sicher vom Anbieter stammen.

    Jeder Server setzt beim Empfang eine Received-Zeile oben an. Was über der obersten Received-Zeile
    steht, hat also der Anbieter selbst geschrieben. Verlangt wird genau eine Authentication-Results-
    Zeile mit der bestätigten authserv-id, und sie muss dort oben stehen. Steht eine weitere mit
    derselben Kennung irgendwo darunter, gilt nichts. Ohne bestätigte authserv-id gilt nichts.
    """
    soll = (ANBIETER or {}).get("authserv_id")
    if not soll:
        return []
    oben, gefunden = True, []
    for pos, (name, wert) in enumerate(mail.raw_items()):
        name, wert = name.lower(), str(wert)
        if name == "received":
            oben = False
            continue
        if oben and (name in m._BRIEFKOPF or name == "dkim-signature"):
            return []  # Die Mail kam ohne Empfangszeile an: nichts belegt.
        if name != "authentication-results":
            continue
        dienst, ergebnisse = _ar_teil(wert)
        if dienst != soll:
            continue
        if not oben or pos >= 64 or ergebnisse is None:
            return []
        gefunden.append(ergebnisse)
    return [f"{soll}; {gefunden[0]}"] if len(gefunden) == 1 else []


_zugang_befehl = m.cmd_zugang


def cmd_zugang(a, z):
    """Wie in der iCloud-Fassung, nur die Meldung für den Anbieter umformuliert (sie nennt nie das Kennwort)."""
    puffer = io.StringIO()
    with contextlib.redirect_stdout(puffer):
        code = _zugang_befehl(a, z)
    print(A.umschreiben(puffer.getvalue(), (ANBIETER or {}).get("name")), end="")
    return code


m._schluessel_pfad = _schluessel_pfad
m.cmd_zugang = cmd_zugang
m.passwort = passwort
m._zugang_auswerten = _zugang_auswerten
m.finde_ordner = finde_ordner
_kette_icloud = m._vertrauenswuerdige_auth_header
m._vertrauenswuerdige_auth_header = vertrauenswuerdige_auth_header


def anwenden(daten):
    global ANBIETER
    ANBIETER = daten
    m.HOST, m.PORT = daten["host"], 993
    m._KRYPTO_KONTEXT = A.kontext(ART, daten["host"])


# ---------- Befehle der Variante ----------

def cmd_anbieter(argv, z):
    p = argparse.ArgumentParser(prog="imap_mail.py anbieter", allow_abbrev=False)
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument("--zeigen", action="store_true")
    g.add_argument("--festlegen", action="store_true")
    p.add_argument("--name")
    p.add_argument("--host")
    p.add_argument("--authserv-id", dest="authserv_id")
    p.add_argument("--bestaetigt", metavar="WER")
    a = p.parse_args(argv)
    try:
        vorher = A.lesen(z, ART)
    except A.AnbieterFehler:
        if a.zeigen:
            raise
        vorher = {"host": None}  # Beschädigt: neu festlegen repariert, der alte Zugang gilt dann nicht.
    if a.zeigen:
        print(json.dumps(vorher or {"festgelegt": False}, ensure_ascii=False, indent=1))
        return 0
    daten = A.neu(ART, a.name, a.host, a.bestaetigt, authserv_id=a.authserv_id)
    A.schreiben(z, daten)
    print(f"ANBIETER: {daten['name']} · {daten['host']}:993 · "
          f"Echtheit {'über ' + daten['authserv_id'] if daten['authserv_id'] else 'nicht belegt (nur lesen und melden)'}"
          f" · bestätigt von {daten['bestaetigt_von']}")
    if vorher and vorher["host"] != daten["host"] and (z / "zugang.json").exists():
        print("Hinweis: Der Server ist neu. Der gespeicherte Zugang gilt nur für den alten Server. "
              "Zugangsdatei mit zugang --einlesen neu übernehmen.")
    return 0


def _host_oder_frage(h):
    try:
        return A.host_pruefen(h)
    except A.AnbieterFehler:
        return "?"


def kopfkette(mail):
    """Aufbau der Kopfzeilen bis zum ersten Briefkopf: Namen, Server und Prüfergebnisse, keine Adressen."""
    kette = []
    for name, wert in list(mail.raw_items())[:64]:
        n, wert = name.lower(), str(wert)
        if n == "received":
            von, durch = m._transport(wert)
            kette.append({"kopf": "Received", "von": _host_oder_frage(von), "durch": _host_oder_frage(durch)})
        elif n in ("authentication-results", "arc-authentication-results"):
            text = wert.split(";", 1)[1] if n.startswith("arc") and ";" in wert else wert
            dienst = (text.partition(";")[0].split() or [""])[0]
            ergebnisse = re.findall(r"(?:^|;)\s*(dkim|spf|dmarc|arc)\s*=\s*([a-z]+)", m._ohne_kommentar(text).lower())
            kette.append({"kopf": name, "dienst": _host_oder_frage(dienst),
                          "ergebnisse": [f"{x}={y}" for x, y in ergebnisse]})
        else:
            kette.append({"kopf": name})
            if n in m._BRIEFKOPF:
                break
    return kette


def cmd_kopfkette(argv, z):
    p = argparse.ArgumentParser(prog="imap_mail.py kopfkette", allow_abbrev=False)
    p.add_argument("--ordner", default="INBOX")
    p.add_argument("--uid", type=int, required=True)
    a = p.parse_args(argv)
    m.einstellungen_laden(z)
    with m.sitzung(z) as c:
        o = m.ordnerliste(c)
        name = m.finde_ordner(o, a.ordner, b"\\junk" if a.ordner == "Junk" else None) or a.ordner
        m.oeffne(c, o, name)
        roh, _, _ = m.hole(c, a.uid, "BODY.PEEK[HEADER]")
    if roh is None:
        raise m.Stopp(f"Keine Mail mit UID {a.uid} in {a.ordner}.")
    mail = email.message_from_bytes(roh, policy=email.policy.default)
    echt = m.header_pruefung(mail)
    print(json.dumps({"kette": kopfkette(mail), "authserv_id": (ANBIETER or {}).get("authserv_id"),
                      "urteil": echt["urteil"], "beleg": echt["beleg"]}, ensure_ascii=False, indent=1))
    return 0


_VORAB_ID = "mx.example.com"


def _vorab_faelle():
    gut = (f"Authentication-Results: {_VORAB_ID}; dkim=pass header.d=brief.example.org header.s=s1 "
           "header.b=abcd1234; spf=pass smtp.mailfrom=brief.example.org; dmarc=pass header.from=brief.example.org")
    empfang = "Received: from out.example.org by mx.example.com with ESMTPS; Mon, 1 Jan 2029 10:00:00 +0000"
    brief = ["From: Brief <post@brief.example.org>", "To: konto@example.com", "Subject: Test",
             "Date: Mon, 1 Jan 2029 10:00:00 +0000", "Message-ID: <a@brief.example.org>"]
    return {
        "oben": ([gut, empfang, *brief], "ok"),
        "unter-received": ([empfang, gut, *brief], "auffaellig"),
        "doppelt": ([gut, empfang, gut, *brief], "auffaellig"),
        "andere-kennung": ([gut.replace(_VORAB_ID, "mx.fremd.example"), empfang, *brief], "auffaellig"),
        "dmarc-fail": ([gut.replace("dmarc=pass", "dmarc=fail"), empfang, *brief], "auffaellig"),
    }


def vorab():
    """Erst die Beispiele der iCloud-Fassung mit deren Kette, dann die Anbieterkette."""
    global ANBIETER
    m._vertrauenswuerdige_auth_header = _kette_icloud
    try:
        code = m.vorab()
    finally:
        m._vertrauenswuerdige_auth_header = vertrauenswuerdige_auth_header
    if code:
        return code
    vorher, ANBIETER = ANBIETER, {"authserv_id": _VORAB_ID, "name": "Beispiel"}
    try:
        faelle = _vorab_faelle()
        for name, (zeilen, soll) in faelle.items():
            mail = email.message_from_bytes("\r\n".join(zeilen + ["", "x"]).encode("ascii"),
                                            policy=email.policy.default)
            if m.header_pruefung(mail)["urteil"] != soll:
                print(f"GESTOPPT: Anbieterkette fehlgeschlagen ({name}).", file=sys.stderr)
                return 1
    finally:
        ANBIETER = vorher
    print(f"{VERSION} · Anbieterkette {len(faelle)}/{len(faelle)} OK (offline)")
    return 0


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv == ["--version"]:
        print(VERSION)
        return 0
    if argv == ["--vorab"]:
        return vorab()
    vor = argparse.ArgumentParser(add_help=False, allow_abbrev=False)
    vor.add_argument("--zustand")
    bekannt, rest = vor.parse_known_args(argv)
    z = Path(os.path.abspath(bekannt.zustand)) if bekannt.zustand else HIER / "zustand"
    befehl = next((x for x in rest if not x.startswith("-")), "")
    try:
        if befehl == "anbieter":
            return cmd_anbieter(rest[rest.index("anbieter") + 1:], z)
        daten = A.lesen(z, ART)
        if daten is None and rest not in (["--aenderungen"], ["-h"], ["--help"]):
            raise A.AnbieterFehler("Kein Anbieter festgelegt. Zuerst anbieter --festlegen mit dem "
                                   "bestätigten Server.")
        if daten is not None:
            anwenden(daten)
        if befehl == "kopfkette":
            return cmd_kopfkette(rest[rest.index("kopfkette") + 1:], z)
    except (A.AnbieterFehler, m.Stopp) as ex:
        print("GESTOPPT:", ex, file=sys.stderr)
        return 1
    except (OSError, ValueError) as ex:
        print(f"GESTOPPT: technischer Fehler ({type(ex).__name__})", file=sys.stderr)
        return 1
    return m.main(["--zustand", str(z), *rest])


if __name__ == "__main__":
    sys.exit(main())
