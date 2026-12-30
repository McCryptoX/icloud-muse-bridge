#!/usr/bin/env python3
"""Baut die Muse-Pakete nur aus bekannten Projektdateien.

    python3 build_release.py
    python3 build_release.py --testsignatur ORDNER         (Probe für Schlüssel und Sicherung, ändert nichts)
    python3 build_release.py --manifest AENDERUNGEN.txt    (nach dem Commit: Manifest vorbereiten)
    python3 build_release.py --signieren-alt SCHLUESSEL.pub  (nur Release 13: alte Adresse, alter Schlüssel)
    python3 build_release.py --signieren ORDNER            (beide Signaturen: release/v2/STAND.json)
    python3 build_release.py --release-pruefen             (Signaturen und Prüfsummen gegen den Commit)

Ergebnis in dist/:
  icloud-mail-<version>.zip, icloud-kalender-<version>.zip, icloud-update-<version>.zip
  SHA256SUMS   (Prüfsummen der ZIPs, Format von sha256sum)
  INHALT.txt   (Prüfsummen jeder Datei je Paket)

Release: release/v2/STAND.json enthält das Manifest (Releasenummer, Commit, Versionen, SHA-512 jeder
Datei) und zwei Signaturen darüber: ECDSA P-521 (ssh-keygen) und ML-DSA-87 (OpenSSL ab 3.5), beide mit
der Zweckangabe icloud-muse-bridge-release-v2. Das Update-Programm installiert nur, was zu beiden
passt. Die Dateien werden aus dem Commit gelesen, nicht aus dem Arbeitsordner.

ORDNER enthält release-klassisch, release-klassisch.pub, release-mldsa87.pem, release-mldsa87.pub.pem.

Unter release/STAND.json bleibt für immer Release 13 liegen, mit dem früheren Schlüssel signiert.
Ältere Updater kommen nur darüber weiter.

Gleichlauf: Der Zugangs- und Verschlüsselungsteil steht in Mail und Kalender je einmal.
Weicht er außer an den in GLEICHLAUF_ERLAUBT genannten Zeilen ab, bricht der Build ab.

Private Sperrwörter: Liegt ~/.config/icloud-muse-bridge/sperrwoerter.txt vor
(ein Wort pro Zeile, z. B. eigener Name, Domain, Ort), bricht der Build ab,
sobald eines davon in einer Projektdatei vorkommt. Die Liste selbst gehört
nicht ins Repository.
"""
from __future__ import annotations

import argparse
import base64
import difflib
import hashlib
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DIST = ROOT / "dist"
SPERRLISTE = Path(os.environ.get("ICLOUD_BRIDGE_SPERRWOERTER",
                                 Path.home() / ".config" / "icloud-muse-bridge" / "sperrwoerter.txt"))
ZEIT = (2026, 1, 1, 0, 0, 0)  # feste Zeitstempel -> reproduzierbare ZIPs

PAKETE = {
    "icloud-mail": ("mail", (
        "icloud_mail.py", "bestand.py", "header_fixtures.json", "test_icloud_mail.py",
        "test_icloud_realistisch.py", "BETRIEB.md", "MUSE-PROMPT.txt", "einstellungen.example.json",
    ), r'^VERSION = "([^"]+)"'),
    "icloud-kalender": ("kalender", (
        "icloud_kalender.py", "test_icloud_kalender.py", "BETRIEB.md", "MUSE-PROMPT.txt",
        "einstellungen.example.json", "zugang.example.json",
    ), r'^VERSION = "([^"]+)"'),
    "icloud-update": ("update", (
        "muse_update.py", "mldsa87.py", "mldsa87_vektoren.json", "test_muse_update.py", "test_mldsa87.py",
        "BETRIEB.md",
    ), r'^VERSION = "([^"]+)"'),
}
RELEASE = ROOT / "release"
STAND = RELEASE / "v2" / "STAND.json"
ENTWURF = DIST / "MANIFEST-unsigniert.json"
NAME_P521, NAME_MLDSA, NAME_MLDSA_PUB = "release-klassisch", "release-mldsa87.pem", "release-mldsa87.pub.pem"
# SubjectPublicKeyInfo für ML-DSA-87 (OID 2.16.840.1.101.3.4.3.19), danach folgen die 2592 Byte.
SPKI_MLDSA87 = bytes.fromhex("30820a32300b060960864801650304031303820a2100")
# Alte Adresse und früherer Release-Schlüssel, nur noch bis zum Übergangsrelease.
ALT = RELEASE / "STAND.json"
ALT_SIG = RELEASE / "STAND.json.sig"
ALT_ZWECK = b"icloud-muse-bridge-release"
GRENZE_MANIFEST = 64 * 1024  # Mehr lädt der Updater bis 1.3.x nicht.
ALT_SCHLUESSEL = (
    "ecdsa-sha2-nistp521 "
    "AAAAE2VjZHNhLXNoYTItbmlzdHA1MjEAAAAIbmlzdHA1MjEAAACFBAHfMDzvwsFxUS4txQYdACgYEs+moR4yIEM3S5ArWZuq"
    "T5qn4sLnMYmet83FNd/HQz5R2cXrHKhXwdMTTum3BihPYwAZMgO12lFnuXqhw9eFmRJKXZlYEdQZsKup0Z2OcHhTyWdmM35E"
    "rqqF5FgpCI01KMMJ/pmRGidItjB6WvbU/56Zgg=="
)
WEITERE = ("README.md", "MUSE-START.md", "ASSISTENT-START.md", "SECURITY.md", "LICENSE", ".gitignore", "build_release.py",
           ".github/workflows/test.yml")


# Den Zugangs- und Verschlüsselungsteil gibt es in Mail und Kalender je einmal, weil beide Pakete
# getrennt installiert werden. Er muss bis auf diese Zeilen gleich bleiben, sonst bricht der Bau ab.
GLEICHLAUF = ("# ---------- App-Passwort verschlüsselt ablegen", "def _maskiert(")
GLEICHLAUF_ERLAUBT = {
    ("mail", '    if os.environ.get("ICLOUD_MAIL_TESTMODUS") == "1":'),
    ("kalender", "    if False:"),
    ("mail", '                or set(daten) != {"format", "apple_id", "app_kennwort_verschluesselt"}'),
    ("kalender", '                or set(daten) != {"format", "benutzername", "app_kennwort_verschluesselt"}'),
    ("mail", '                or not _nutzer_gueltig(daten["apple_id"])):'),
    ("kalender", '                or not _nutzer_gueltig(daten["benutzername"])):'),
    ("mail", '        nutzer = daten["apple_id"]'),
    ("kalender", '        nutzer = daten["benutzername"]'),
}


def gleichlauf_pruefen() -> None:
    teile = {}
    for name, datei in (("mail", "mail/icloud_mail.py"), ("kalender", "kalender/icloud_kalender.py")):
        text = lesen(ROOT / datei).decode("utf-8")
        anfang, ende = text.find(GLEICHLAUF[0]), text.find(GLEICHLAUF[1])
        if anfang < 0 or ende < anfang or text.count(GLEICHLAUF[0]) != 1:
            sys.exit(f"ABBRUCH: Zugangsteil in {datei} nicht eindeutig gefunden.")
        teile[name] = text[anfang:ende].splitlines()
    abweichungen = {("mail" if z[0] == "-" else "kalender", z[1:])
                    for z in difflib.unified_diff(teile["mail"], teile["kalender"], n=0, lineterm="")
                    if z[:1] in "+-" and not z.startswith(("+++", "---"))}
    if abweichungen != GLEICHLAUF_ERLAUBT:
        neu = sorted(abweichungen - GLEICHLAUF_ERLAUBT)
        fehlt = sorted(GLEICHLAUF_ERLAUBT - abweichungen)
        sys.exit("ABBRUCH: Zugangsteil von Mail und Kalender läuft auseinander.\n"
                 + "".join(f"  nur in {o}: {z.strip()}\n" for o, z in neu)
                 + "".join(f"  erwartete Abweichung fehlt ({o}): {z.strip()}\n" for o, z in fehlt)
                 + "Beide Dateien gleich ändern oder GLEICHLAUF_ERLAUBT bewusst anpassen.")


def sha(daten: bytes) -> str:
    return hashlib.sha256(daten).hexdigest()


def lesen(pfad: Path) -> bytes:
    if pfad.is_symlink() or not pfad.is_file() or pfad.stat().st_nlink != 1:
        sys.exit(f"Unzulässige oder fehlende Projektdatei: {pfad.relative_to(ROOT)}")
    return pfad.read_bytes()


def sperrwoerter() -> list[str]:
    if not SPERRLISTE.is_file():
        return []
    return [w.strip().casefold() for w in SPERRLISTE.read_text(encoding="utf-8").splitlines()
            if w.strip() and not w.lstrip().startswith("#")]


def pruefen(name: str, daten: bytes, woerter: list[str]) -> None:
    text = daten.decode("utf-8", errors="replace").casefold()
    for w in woerter:
        if w in text:
            sys.exit(f"ABBRUCH: Sperrwort Nr. {woerter.index(w) + 1} in {name} gefunden.")


def git(*args: str) -> bytes:
    return subprocess.run(["git", "-C", str(ROOT), *args], check=True, capture_output=True).stdout


def updater():
    spec = importlib.util.spec_from_file_location("muse_update_bau", ROOT / "update" / "muse_update.py")
    modul = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modul)
    return modul


def schreiben(pfad: Path, daten: bytes) -> None:
    pfad.parent.mkdir(parents=True, exist_ok=True)
    tmp = pfad.with_name(pfad.name + ".neu")
    tmp.write_bytes(daten)
    os.replace(tmp, pfad)


def schluessel_vorhanden(u) -> None:
    if not u.RELEASE_SCHLUESSEL_P521 or not u.RELEASE_SCHLUESSEL_MLDSA87:
        sys.exit("ABBRUCH: In update/muse_update.py sind noch keine Release-Schlüssel eingetragen.")
    try:
        u.schluessel_lesen(u.RELEASE_SCHLUESSEL_P521)
        u._base64_genau(u.RELEASE_SCHLUESSEL_MLDSA87, u.mldsa87.PK_LAENGE, "ML-DSA-87-Schlüssel")
    except u.UpdateFehler as ex:
        sys.exit(f"ABBRUCH: Eingetragener Release-Schlüssel ungültig: {ex}")


def bisheriges_release() -> int:
    """Aus dem Commit, nicht aus dem Arbeitsordner: Ein zweiter Anlauf behält so dieselbe Nummer."""
    vorhanden = git("ls-tree", "-r", "--name-only", "HEAD", "release").decode().split()
    nummern = [0]
    if "release/STAND.json" in vorhanden:
        nummern.append(json.loads(git("show", "HEAD:release/STAND.json"))["release"])
    if "release/v2/STAND.json" in vorhanden:
        nummern.append(json.loads(json.loads(git("show", "HEAD:release/v2/STAND.json"))["manifest"])["release"])
    return max(nummern)


# Der Updater prüft den Änderungstext mit str.isprintable(). Das hängt von der Python-Version ab: Neuere
# Zeichen lehnt ein älteres Python ab, das Release wäre dort nie installierbar. Deshalb nur diese Zeichen.
AENDERUNG_ZEICHEN = re.compile("[ -~\u00a1-\u00ac\u00ae-\u017f\u2013\u2014\u2018-\u201a\u201c-\u201e\u2026\u2192\u20ac]+")


def fuer_alle_installierbar(u, m: dict) -> None:
    """Lehnt ab, was zwar gültig signiert wäre, aber bestehende Installationen dauerhaft aussperrt."""
    for zeile in m["aenderungen"]:
        if not AENDERUNG_ZEICHEN.fullmatch(zeile):
            fremd = sorted({f"U+{ord(z):04X}" for z in zeile if not AENDERUNG_ZEICHEN.fullmatch(z)})
            sys.exit(f"ABBRUCH: Änderungstext enthält Zeichen, die nicht jedes Python annimmt: {', '.join(fremd)}")
    if set(m["pakete"]) != set(u.PAKETE):
        sys.exit("ABBRUCH: Im Manifest fehlt ein Paket.")
    # Jeder früher veröffentlichte Stand zählt, auch einer, der inzwischen überschrieben ist.
    for frueher in fruehere_manifeste():
        if frueher["release"] >= m["release"]:
            continue
        for paket, p in frueher["pakete"].items():
            alt = u._versions_schluessel(p["version"])
            neu = u._versions_schluessel(m["pakete"][paket]["version"])
            if neu is None or (alt is not None and neu < alt):
                sys.exit(f"ABBRUCH: {paket} {m['pakete'][paket]['version']} ist älter als {p['version']} aus Release "
                         f"{frueher['release']}. Jeder Updater lehnt das dauerhaft ab.")


def fruehere_manifeste() -> list[dict]:
    if git("rev-parse", "--is-shallow-repository").strip() != b"false":
        sys.exit("ABBRUCH: Unvollständiger Klon, frühere Releases fehlen (git fetch --unshallow).")
    ergebnis = []
    for pfad in ("release/STAND.json", "release/v2/STAND.json"):
        for commit in git("log", "--format=%H", "--diff-filter=AM", "HEAD", "--", pfad).decode().split():
            d = json.loads(git("show", f"{commit}:{pfad}"))
            ergebnis.append(json.loads(d["manifest"]) if "manifest" in d else d)
    return ergebnis


def manifest_schreiben(aenderungen_datei: str) -> int:
    if git("status", "--porcelain", "--untracked-files=no", "--", ".", ":!release").strip():
        sys.exit("ABBRUCH: Arbeitsordner hat uncommittete Änderungen. Erst committen.")
    u = updater()
    schluessel_vorhanden(u)
    commit = git("rev-parse", "HEAD").decode().strip()
    release = bisheriges_release() + 1
    aenderungen = [z.strip() for z in Path(aenderungen_datei).read_text(encoding="utf-8").splitlines() if z.strip()]

    def bauen(format: int, summe) -> bytes:
        pakete = {}
        for paket, (ordner, dateien, muster) in PAKETE.items():
            inhalt = {d: datei_im_commit(u, commit, f"{ordner}/{d}") for d in dateien}
            version = re.search(muster, inhalt[dateien[0]].decode("utf-8"), re.M).group(1)
            # Der Updater ersetzt in dieser Reihenfolge. Das Hauptprogramm kommt zuletzt, damit nach einem
            # Stromausfall nie ein neues Programm ohne die Module dasteht, die es braucht.
            folge = dateien[1:] + dateien[:1]
            pakete[paket.removeprefix("icloud-")] = {"version": version,
                                                     "dateien": {d: summe(inhalt[d]) for d in folge}}
        m = {"format": format, "release": release, "datum": date.today().isoformat(), "commit": commit,
             "pakete": pakete, "aenderungen": aenderungen}
        roh = (json.dumps(m, ensure_ascii=False, indent=1) + "\n").encode("utf-8")
        fuer_alle_installierbar(u, u.manifest_pruefen(roh, format=format))
        if len(roh) > GRENZE_MANIFEST:
            sys.exit(f"ABBRUCH: Manifest hat {len(roh)} Byte, erlaubt sind {GRENZE_MANIFEST}.")
        pruefen("Manifest", roh, sperrwoerter())
        return roh

    ENTWURF.unlink(missing_ok=True)
    roh = bauen(2, lambda b: hashlib.sha512(b).hexdigest())
    if release == u.UEBERGANG_RELEASE:
        # Letztmals auch unter der alten Adresse, für Updater bis 1.3.x mit dem bisherigen Schlüssel.
        alt = bauen(1, sha)
        ALT_SIG.unlink(missing_ok=True)
        schreiben(ALT, alt)
    schreiben(ENTWURF, roh)
    print(f"Release {release} für Commit {commit[:12]} vorbereitet: {ENTWURF.relative_to(ROOT)}")
    for name, p in json.loads(roh)["pakete"].items():
        print(f"  {name} {p['version']}")
    if release == u.UEBERGANG_RELEASE:
        print("Übergang: zusätzlich release/STAND.json. Als Nächstes: --signieren-alt SCHLUESSEL.pub")
    print("Als Nächstes: --signieren ORDNER")
    return 0


def openssl() -> str:
    """Pfad zu einem OpenSSL, das ML-DSA-87 kann. Das LibreSSL von macOS kann es nicht."""
    for programm in (os.environ.get("ICLOUD_BRIDGE_OPENSSL"), "/opt/homebrew/opt/openssl@3/bin/openssl",
                     "/usr/local/opt/openssl@3/bin/openssl", "openssl"):
        if programm and shutil.which(programm):
            r = subprocess.run([programm, "list", "-signature-algorithms"], capture_output=True, text=True)
            if r.returncode == 0 and "ML-DSA-87" in r.stdout.upper():
                return programm
    sys.exit("ABBRUCH: Kein OpenSSL mit ML-DSA-87 gefunden (ab 3.5, Homebrew-Paket openssl@3).")


def oeffentliche_schluessel(u, ordner: Path) -> tuple[str, str]:
    """Liest beide öffentlichen Schlüssel aus dem Schlüsselordner. Rückgabe wie in muse_update.py."""
    p521 = " ".join((ordner / (NAME_P521 + ".pub")).read_text(encoding="ascii").split()[:2])
    u.schluessel_lesen(p521)
    zeilen = (ordner / NAME_MLDSA_PUB).read_text(encoding="ascii").strip().splitlines()
    if zeilen[0] != "-----BEGIN PUBLIC KEY-----" or zeilen[-1] != "-----END PUBLIC KEY-----":
        raise ValueError(f"{NAME_MLDSA_PUB} hat ein unerwartetes Format")
    der = base64.b64decode("".join(zeilen[1:-1]), validate=True)
    if len(der) != len(SPKI_MLDSA87) + u.mldsa87.PK_LAENGE or not der.startswith(SPKI_MLDSA87):
        raise ValueError(f"{NAME_MLDSA_PUB} ist kein ML-DSA-87-Schlüssel")
    return p521, base64.b64encode(der[len(SPKI_MLDSA87):]).decode("ascii")


def ausfuehren(was: str, befehl: list[str]) -> None:
    print(was, flush=True)
    if subprocess.run(befehl).returncode != 0:
        raise ValueError(f"{was} gescheitert. Passphrase und Schlüsseldatei prüfen.")


def doppelt_signieren(u, ordner: Path, manifest: bytes) -> bytes:
    """Signiert mit beiden privaten Schlüsseln und liefert den Inhalt von release/v2/STAND.json.
    Die Passphrasen fragen ssh-keygen und OpenSSL selbst im Terminal ab. Dieses Programm sieht sie nie."""
    programm = openssl()
    zweck = u.NAMENSRAUM.decode("ascii")
    with tempfile.TemporaryDirectory(prefix="icloud-release-") as t:
        datei, sig = Path(t) / "manifest", Path(t) / "mldsa87.sig"
        datei.write_bytes(manifest)
        ausfuehren("Signatur 1 von 2: ECDSA P-521",
                   ["ssh-keygen", "-q", "-Y", "sign", "-n", zweck, "-f", str(ordner / NAME_P521), str(datei)])
        ausfuehren("Signatur 2 von 2: ML-DSA-87",
                   [programm, "pkeyutl", "-sign", "-inkey", str(ordner / NAME_MLDSA), "-in", str(datei),
                    "-out", str(sig), "-pkeyopt", f"context-string:{zweck}"])
        h = {"manifest": manifest.decode("utf-8"),
             "signatur_p521": datei.with_name("manifest.sig").read_text(encoding="ascii"),
             "signatur_mldsa87": base64.b64encode(sig.read_bytes()).decode("ascii")}
    return (json.dumps(h, ensure_ascii=False, indent=1) + "\n").encode("utf-8")


def signieren(ordner_text: str) -> int:
    u, ordner = updater(), Path(ordner_text).expanduser()
    schluessel_vorhanden(u)
    if not ENTWURF.exists():
        sys.exit("ABBRUCH: Kein vorbereitetes Manifest. Erst --manifest ausführen.")
    try:
        if oeffentliche_schluessel(u, ordner) != (u.RELEASE_SCHLUESSEL_P521, u.RELEASE_SCHLUESSEL_MLDSA87):
            sys.exit("ABBRUCH: Die Schlüssel im Ordner sind nicht die in muse_update.py eingetragenen.")
        manifest = ENTWURF.read_bytes()
        fuer_alle_installierbar(u, u.manifest_pruefen(manifest))
        daten = doppelt_signieren(u, ordner, manifest)
        # Erst prüfen, dann ablegen: Eine ungültige Datei ersetzt nie die bisherige.
        if u.stand_pruefen(daten) != manifest:
            sys.exit("ABBRUCH: Signiertes Manifest weicht ab.")
    except (u.UpdateFehler, OSError, ValueError) as ex:
        sys.exit(f"ABBRUCH: Nicht signiert: {ex}")
    schreiben(STAND, daten)
    ENTWURF.unlink()
    print(f"{STAND.relative_to(ROOT)}: beide Signaturen gültig. Als Nächstes: --release-pruefen")
    return 0


def signieren_alt(schluessel: str) -> int:
    """Nur für das Übergangsrelease: release/STAND.json mit dem bisherigen Schlüssel signieren."""
    u = updater()
    if not ALT.exists() or json.loads(ALT.read_text(encoding="utf-8")).get("release") != u.UEBERGANG_RELEASE:
        sys.exit(f"ABBRUCH: Der alte Schlüssel signiert nur noch Release {u.UEBERGANG_RELEASE}.")
    roh = ALT.read_bytes()
    try:
        fuer_alle_installierbar(u, u.manifest_pruefen(roh, format=1))
        # In einer Kopie signieren und prüfen. Ein Fehlversuch lässt die bisherige Signatur stehen.
        with tempfile.TemporaryDirectory(prefix="icloud-release-") as t:
            datei = Path(t) / "manifest"
            datei.write_bytes(roh)
            ausfuehren("Signatur mit dem früheren Schlüssel",
                       ["ssh-keygen", "-q", "-Y", "sign", "-n", ALT_ZWECK.decode("ascii"),
                        "-f", str(Path(schluessel).expanduser()), str(datei)])
            sig = datei.with_name("manifest.sig").read_bytes()
        u.signatur_pruefen(roh, sig, ALT_SCHLUESSEL, ALT_ZWECK)
    except (u.UpdateFehler, OSError, ValueError) as ex:
        sys.exit(f"ABBRUCH: Nicht signiert: {ex}")
    schreiben(ALT_SIG, sig)
    alt_pruefen(u)
    print("release/STAND.json: alte Signatur gültig.")
    return 0


def testsignatur(ordner_text: str) -> int:
    """Probe für Schlüssel und Sicherung: signiert einen Zufallstext und prüft ihn wie der Updater.
    Schreibt nichts ins Projekt und veröffentlicht nichts."""
    u, ordner = updater(), Path(ordner_text).expanduser()
    text = f"Testsignatur {os.urandom(16).hex()}\n".encode("ascii")
    try:
        p521, mldsa = oeffentliche_schluessel(u, ordner)
        daten = doppelt_signieren(u, ordner, text)
        if u.stand_pruefen(daten, p521, mldsa) != text:
            sys.exit("FEHLER: Signierter Text weicht ab.")
    except (u.UpdateFehler, OSError, ValueError) as ex:
        sys.exit(f"FEHLER: Testsignatur gescheitert: {ex}")
    print("OK: Beide privaten Schlüssel passen zu ihren öffentlichen, beide Signaturen sind gültig.")
    if not u.RELEASE_SCHLUESSEL_P521 and not u.RELEASE_SCHLUESSEL_MLDSA87:
        print("Hinweis: In muse_update.py sind noch keine Schlüssel eingetragen.")
    elif (p521, mldsa) == (u.RELEASE_SCHLUESSEL_P521, u.RELEASE_SCHLUESSEL_MLDSA87):
        print("OK: Es sind die in muse_update.py eingetragenen Release-Schlüssel.")
    else:
        sys.exit("FEHLER: In muse_update.py sind andere Schlüssel eingetragen.")
    return 0


def alt_pruefen(u) -> dict:
    roh = ALT.read_bytes()
    try:
        u.signatur_pruefen(roh, ALT_SIG.read_bytes(), ALT_SCHLUESSEL, ALT_ZWECK)
        m = u.manifest_pruefen(roh, format=1)
    except (u.UpdateFehler, OSError) as ex:
        sys.exit(f"ABBRUCH: release/STAND.json ungültig: {ex}")
    if m["release"] > u.UEBERGANG_RELEASE:
        sys.exit(f"ABBRUCH: release/STAND.json muss auf Release {u.UEBERGANG_RELEASE} stehen bleiben.")
    return m


def datei_im_commit(u, commit: str, pfad: str) -> bytes:
    daten = git("show", f"{commit}:{pfad}")
    if not 0 < len(daten) <= u.GRENZE_DATEI:
        sys.exit(f"ABBRUCH: {pfad} hat {len(daten)} Byte. Der Updater lädt höchstens {u.GRENZE_DATEI} Byte je Datei.")
    return daten


def dateien_pruefen(u, m: dict, summe) -> None:
    for name, p in m["pakete"].items():
        ordner = PAKETE["icloud-" + name][0]
        for datei, soll in p["dateien"].items():
            if summe(datei_im_commit(u, m["commit"], f"{ordner}/{datei}")) != soll:
                sys.exit(f"ABBRUCH: {ordner}/{datei} passt nicht zum Manifest.")
    print(f"Alle Dateien von Release {m['release']} passen zu Commit {m['commit'][:12]}.")


def release_pruefen() -> int:
    u = updater()
    if ENTWURF.exists():
        nummer = json.loads(ENTWURF.read_text(encoding="utf-8"))["release"]
        sys.exit(f"ABBRUCH: Release {nummer} ist vorbereitet, aber nicht signiert ({ENTWURF.relative_to(ROOT)}). "
                 "Erst --signieren ausführen oder den Entwurf löschen.")
    alt = neu = None
    if ALT.exists():
        alt = alt_pruefen(u)
        print(f"release/STAND.json: Release {alt['release']}, Signatur gültig.")
        dateien_pruefen(u, alt, sha)
        if alt["release"] == u.UEBERGANG_RELEASE:
            fuer_alle_installierbar(u, alt)
    if STAND.exists():
        try:
            neu = u.manifest_pruefen(u.stand_pruefen(STAND.read_bytes()))
        except (u.UpdateFehler, OSError) as ex:
            sys.exit(f"ABBRUCH: release/v2/STAND.json ungültig: {ex}")
        print(f"release/v2/STAND.json: Release {neu['release']}, beide Signaturen gültig.")
        dateien_pruefen(u, neu, lambda b: hashlib.sha512(b).hexdigest())
        fuer_alle_installierbar(u, neu)
    if alt is None and neu is None:
        print("Kein Release vorhanden. Nichts zu prüfen.")
        return 0
    # Ältere Updater kommen nur über das Übergangsrelease weiter. Es muss an beiden Orten dasselbe sein.
    if neu is None:
        if alt["release"] >= u.UEBERGANG_RELEASE:
            sys.exit(f"ABBRUCH: Release {alt['release']} liegt nur unter der alten Adresse.")
    elif neu["release"] < u.UEBERGANG_RELEASE or alt is None or alt["release"] != u.UEBERGANG_RELEASE:
        sys.exit(f"ABBRUCH: release/STAND.json muss auf Release {u.UEBERGANG_RELEASE} stehen.")
    elif neu["release"] == u.UEBERGANG_RELEASE:
        def kern(m):
            return (m["commit"], m["datum"], m["aenderungen"],
                    {n: (p["version"], list(p["dateien"])) for n, p in m["pakete"].items()})
        if kern(alt) != kern(neu):
            sys.exit(f"ABBRUCH: Release {neu['release']} unterscheidet sich zwischen alter und neuer Adresse.")
    return 0


def main() -> int:
    a = argparse.ArgumentParser(allow_abbrev=False)
    g = a.add_mutually_exclusive_group()
    g.add_argument("--manifest", metavar="AENDERUNGEN.txt")
    g.add_argument("--signieren", metavar="ORDNER")
    g.add_argument("--signieren-alt", metavar="SCHLUESSEL.pub")
    g.add_argument("--testsignatur", metavar="ORDNER")
    g.add_argument("--release-pruefen", action="store_true")
    args = a.parse_args()
    if args.manifest:
        return manifest_schreiben(args.manifest)
    if args.signieren:
        return signieren(args.signieren)
    if args.signieren_alt:
        return signieren_alt(args.signieren_alt)
    if args.testsignatur:
        return testsignatur(args.testsignatur)
    if args.release_pruefen:
        return release_pruefen()
    gleichlauf_pruefen()
    woerter = sperrwoerter()
    for name in WEITERE:
        pruefen(name, lesen(ROOT / name), woerter)
    DIST.mkdir(exist_ok=True)
    summen, inhalt = [], []
    for paket, (ordner, dateien, muster) in PAKETE.items():
        quelle = lesen(ROOT / ordner / dateien[0]).decode("utf-8")
        treffer = re.search(muster, quelle, re.M)
        if not treffer:
            sys.exit(f"Keine Version in {ordner}/{dateien[0]}.")
        version = treffer.group(1)
        ziel = DIST / f"{paket}-{version}.zip"
        inhalt.append(f"# {ziel.name}")
        with zipfile.ZipFile(ziel, "w", zipfile.ZIP_DEFLATED) as z:
            for datei in dateien:
                daten = lesen(ROOT / ordner / datei)
                pruefen(f"{ordner}/{datei}", daten, woerter)
                info = zipfile.ZipInfo(datei, ZEIT)
                info.external_attr = 0o644 << 16
                info.compress_type = zipfile.ZIP_DEFLATED
                z.writestr(info, daten)
                inhalt.append(f"{sha(daten)}  {datei}")
        summen.append(f"{sha(ziel.read_bytes())}  {ziel.name}")
        print(f"{ziel.name}: {len(dateien)} Dateien, Version {version}")
    (DIST / "SHA256SUMS").write_text("\n".join(summen) + "\n", encoding="utf-8")
    (DIST / "INHALT.txt").write_text("\n".join(inhalt) + "\n", encoding="utf-8")
    print("Gleichlauf des Zugangsteils: Mail und Kalender gleich bis auf die erlaubten Zeilen.")
    print("Sperrwortprüfung:", f"{len(woerter)} Wörter, keine Treffer" if woerter
          else f"keine Liste unter {SPERRLISTE}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
