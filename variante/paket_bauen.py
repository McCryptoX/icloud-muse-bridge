#!/usr/bin/env python3
"""Baut die beiden Pakete der IMAP/CalDAV-Fassung nach dist-variante/. Aufruf: python3 -B variante/paket_bauen.py

Die iCloud-Programme kommen unverändert aus mail/ und kalender/ hinein. Gleiche Eingaben ergeben
bytegleiche ZIP-Dateien.
"""
import hashlib
import re
import sys
import zipfile
from pathlib import Path

HIER = Path(__file__).resolve().parent
WURZEL = HIER.parent
ZIEL = WURZEL / "dist-variante"


def version(datei):
    return re.search(r'^VARIANTE = "([0-9.]+)"', (HIER / datei).read_text(encoding="utf-8"), re.M)[1]


PAKETE = {
    "imap-mail": ("imap_mail.py", [
        ("imap_mail.py", HIER), ("anbieter.py", HIER), ("BETRIEB.md", HIER), ("zugang.example.json", HIER),
        ("icloud_mail.py", WURZEL / "mail"), ("bestand.py", WURZEL / "mail"),
        ("header_fixtures.json", WURZEL / "mail"), ("einstellungen.example.json", WURZEL / "mail"),
        ("BASIS-BETRIEB.md", WURZEL / "mail" / "BETRIEB.md"), ("BASIS-MUSE-PROMPT.txt", WURZEL / "mail" / "MUSE-PROMPT.txt"),
    ]),
    "caldav-kalender": ("caldav_kalender.py", [
        ("caldav_kalender.py", HIER), ("anbieter.py", HIER), ("BETRIEB.md", HIER), ("zugang.example.json", HIER),
        ("icloud_kalender.py", WURZEL / "kalender"), ("einstellungen.example.json", WURZEL / "kalender"),
        ("BASIS-BETRIEB.md", WURZEL / "kalender" / "BETRIEB.md"),
        ("BASIS-MUSE-PROMPT.txt", WURZEL / "kalender" / "MUSE-PROMPT.txt"),
    ]),
}


def main():
    ZIEL.mkdir(exist_ok=True)
    summen = []
    for paket, (haupt, dateien) in PAKETE.items():
        name = f"{paket}-{version(haupt)}.zip"
        with zipfile.ZipFile(ZIEL / name, "w", zipfile.ZIP_DEFLATED) as zf:
            for ziel, quelle in dateien:
                pfad = quelle / ziel if quelle.is_dir() else quelle
                info = zipfile.ZipInfo(f"{paket}/{ziel}", date_time=(2026, 1, 1, 0, 0, 0))
                info.external_attr = (0o755 if ziel.endswith(".py") and ziel == haupt else 0o644) << 16
                info.compress_type = zipfile.ZIP_DEFLATED
                zf.writestr(info, pfad.read_bytes())
        summen.append(f"{hashlib.sha256((ZIEL / name).read_bytes()).hexdigest()}  {name}")
        print(f"{name}: {len(dateien)} Dateien")
    (ZIEL / "SHA256SUMS").write_text("\n".join(summen) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
