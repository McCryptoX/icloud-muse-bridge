#!/usr/bin/env python3
"""Baut die Muse-Pakete nur aus bekannten Projektdateien.

    python3 build_release.py

Ergebnis in dist/:
  icloud-mail-<version>.zip, icloud-kalender-<version>.zip
  SHA256SUMS   (Prüfsummen der ZIPs, Format von sha256sum)
  INHALT.txt   (Prüfsummen jeder Datei je Paket)

Gleichlauf: Der Zugangs- und Verschlüsselungsteil steht in Mail und Kalender je einmal.
Weicht er außer an den in GLEICHLAUF_ERLAUBT genannten Zeilen ab, bricht der Build ab.

Private Sperrwörter: Liegt ~/.config/icloud-muse-bridge/sperrwoerter.txt vor
(ein Wort pro Zeile, z. B. eigener Name, Domain, Ort), bricht der Build ab,
sobald eines davon in einer Projektdatei vorkommt. Die Liste selbst gehört
nicht ins Repository.
"""
from __future__ import annotations

import difflib
import hashlib
import os
import re
import sys
import zipfile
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
}
WEITERE = ("README.md", "MUSE-START.md", "SECURITY.md", "LICENSE", ".gitignore", "build_release.py",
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


def main() -> int:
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
