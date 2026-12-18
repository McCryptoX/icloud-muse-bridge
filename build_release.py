#!/usr/bin/env python3
"""Baut die Muse-Pakete nur aus bekannten Projektdateien.

    python3 build_release.py

Ergebnis in dist/:
  icloud-mail-<version>.zip, icloud-kalender-<version>.zip
  SHA256SUMS   (Prüfsummen der ZIPs, Format von sha256sum)
  INHALT.txt   (Prüfsummen jeder Datei je Paket)

Private Sperrwörter: Liegt ~/.config/icloud-muse-bridge/sperrwoerter.txt vor
(ein Wort pro Zeile, z. B. eigener Name, Domain, Ort), bricht der Build ab,
sobald eines davon in einer Projektdatei vorkommt. Die Liste selbst gehört
nicht ins Repository.
"""
from __future__ import annotations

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
    print("Sperrwortprüfung:", f"{len(woerter)} Wörter, keine Treffer" if woerter
          else f"keine Liste unter {SPERRLISTE}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
