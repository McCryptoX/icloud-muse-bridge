# Kalenderbetrieb · icloud_kalender.py

Lesen, Anlegen, Ändern/Verschieben und Löschen von iCloud-Terminen per CalDAV. Nur Python-Standardbibliothek, Python ≥ 3.9 mit Zeitzonendaten (`tzdata`).

## Einrichtung

Neben dem Script einen privaten Ordner `zustand/` anlegen (Rechte 700):

| Datei | Inhalt | Pflicht |
| --- | --- | --- |
| `zustand/zugang.json` | Apple-Account und **app-spezifisches** Passwort, Rechte **600**. Legt `zugang --einlesen DATEI` aus der hochgeladenen Zugangsdatei an (JSON oder ZIP mit genau einer JSON-Datei, Schlüssel `apple_id` und `app_kennwort`, optional `app_kennwort_kalender`). Ignoriert werden nur Mac-Beidateien (`__MACOSX/._*`, `.DS_Store`). Upload, `zustand/` und `zugang.json` dürfen keine Symlinks sein; `zugang.json` muss eine eigene Datei ohne weitere Links sein (höchstens 4 KiB). Das Passwort muss ein app-spezifisches sein (16 bis 19 Zeichen). Eine `apple_id`, die eines der Passwörter der Datei enthält, wird abgelehnt. Das App-Passwort liegt dort verschlüsselt. Der Schlüssel liegt getrennt in `~/.config/icloud-muse-bridge/schluessel` (Rechte 600, anderer Ort über `ICLOUD_MUSE_SCHLUESSEL`). Das schützt davor, dass das Passwort beim Anzeigen von `zugang.json` oder in einer Kopie von `zustand/` sichtbar wird. Es schützt nicht vor jemandem, der beide Dateien lesen kann. Echten Schutz bietet nur ein Geheimnisspeicher. Eine bestehende Klartext-Datei stellt das Programm beim ersten Lauf selbst um, ebenso eine ältere verschlüsselte Datei (Verfahren /1) und eine Adresse, die ein Passwort enthält (sie wird dabei geleert). Umgestellt wird nur unter derselben Sperre wie beim Import und nur, wenn die Datei seit dem Lesen unverändert ist. Sonst gilt die Datei genau so, wie das Programm sie schreibt: Eine veränderte, gemischte oder unbekannte Fassung stoppt. Der Schlüsselordner muss ein eigener Ordner ohne Symlink sein (offene Rechte werden auf 700 gesetzt). Der Schlüssel darf nicht im Ordner der Zugangsdaten liegen. Geht der Schlüssel verloren, die Zugangsdatei neu hochladen und einlesen. Ältere Versionen können die verschlüsselte Datei nicht lesen, auch die Vorversion nicht, sobald diese Version sie neu geschrieben hat. `verbindung` meldet `zugang_verschluesselt`. Vorlage: [`zugang.example.json`](zugang.example.json) | ja |
| `zustand/einstellungen.json` | `lesen` und `schreiben` (Listen von Kalendernamen, `schreiben` ⊆ `lesen`), optional `vorschau_tage` (z. B. `{"Abfallkalender": 2}`). Legt `einrichten --speichern` an. Vorlage: [`einstellungen.example.json`](einstellungen.example.json). Ohne Datei sind nur `verbindung` und `einrichten` möglich. | ja |
| `zustand/cache.json`, `zustand/ids.json` | legt das Script selbst an (Kalenderadressen, Adressen gelesener Termine). Löschen ist jederzeit gefahrlos. | – |

```sh
python3 -B -m unittest -q          # Offline-Tests, ohne Konto
python3 -B icloud_kalender.py --version
python3 -B icloud_kalender.py zugang --einlesen ZUGANG.zip  # Zugangsdatei übernehmen, Passwort wird nie ausgegeben
python3 -B icloud_kalender.py verbindung                    # alle Kalender auflisten
python3 -B icloud_kalender.py einrichten --fragen           # Auswahlfragen mit den echten Namen
python3 -B icloud_kalender.py einrichten --speichern A.json # Auswahl prüfen und speichern
python3 -B icloud_kalender.py einrichten --zeigen
```

`einrichten` arbeitet ohne Netzzugriff mit der Kalenderliste aus dem letzten `verbindung`. Gespeichert werden nur Namen, die es dort genau einmal gibt. Bei einem Fehler bleibt die alte Datei unverändert.

## Befehle

```text
S = python3 icloud_kalender.py
S zugang --einlesen DATEI
S verbindung
S einrichten --fragen | --zeigen | --speichern DATEI
S termine --datum <heute|morgen|uebermorgen|gestern|YYYY-MM-DD> [--tage 1-7] [--kalender A,B]
S anlegen --kalender K --titel T --datum D [--von HH:MM] [--bis HH:MM | --dauer MIN] [--tage N]
          [--ort O] [--notiz N] [--erinnerung MIN] [--probe] [--trotzdem]
S aendern|verschieben --kalender K --id ID [--datum D] [--von HH:MM] [--bis HH:MM | --dauer MIN]
          [--titel T] [--ort O] [--notiz N] [--ganztaegig --tage N] [--in-kalender K2] [--probe]
S loeschen --kalender K --id ID [--probe]
```

- Ohne `--von` ist ein Termin ganztägig, ohne `--bis`/`--dauer` dauert er 60 Minuten.
- Beim Verschieben bleiben Uhrzeit und Dauer erhalten, wenn sie nicht angegeben werden. Erinnerungen, Notizen und unbekannte Felder bleiben unverändert.
- Die `id` stammt aus der Ausgabe von `termine` (oder `anlegen`).
- `--in-kalender` legt den Termin im Zielkalender neu an (neue `id`) und löscht danach das Original.

## Ausgabe

Immer genau eine JSON-Zeile auf stdout. Exit 0 = ok, 1 = Fehler, 2 = Aufruf falsch.

Felder je Termin: `kalender`, `titel`, `ort`, `ganztaegig`, `start`, `ende` (bei ganztägigen Terminen exklusiv), `ende_inklusiv`, `uhrzeit`, `wochentag`, `id`, optional `erinnerungen_min`, `abgesagt`, `auch_in`, `serie`, `serie_nicht_expandiert`.

| `fehlerart` | Bedeutung | Reaktion |
| --- | --- | --- |
| `anmeldung` | Zugang abgelehnt (401) | nicht wiederholen, Nutzer informieren |
| `netzwerk`, `server` | Verbindung oder iCloud gestört | höchstens einmal später wiederholen |
| `konflikt` | Termin wurde inzwischen anderweitig geändert | neu lesen, neu fragen |
| `nicht_gefunden` | `id` existiert in diesem Kalender nicht | mit `termine` neu suchen |
| `nicht_erlaubt` | Serientermin oder Einladung mit Teilnehmern | nur in der Kalender-App ändern |
| `konfiguration` | Einrichtung (zugang.json, Kalender, Zeitzone) | Text an den Nutzer |
| `aufruf` | Parameter falsch | Aufruf korrigieren |
| `intern` | unerwarteter Fehler | Text an den Nutzer |

## Schutzregeln

- Nur HTTPS zu `caldav.icloud.com` und `pNN-caldav.icloud.com`, auch bei Weiterleitungen.
- Erlaubte Methoden: PROPFIND, REPORT, PUT, DELETE. PUT nur mit `If-None-Match: *` (neu) oder `If-Match: <ETag>` (genau die gelesene Fassung), DELETE nur mit `If-Match`. Diese Sperre sitzt in der untersten HTTP-Funktion.
- Serientermine und Einladungen (ORGANIZER/ATTENDEE) werden nie geändert oder gelöscht, damit iCloud keine Nachrichten an Teilnehmer verschickt.
- `anlegen` legt keinen zweiten Termin mit gleichem Titel und Beginn an (`bereits_vorhanden`), außer mit `--trotzdem`. Keine Termine in der Vergangenheit.
- Das Passwort wird nie ausgegeben. Fehlermeldungen enthalten keine Tracebacks.

## iCloud-Besonderheiten

- **UID-Suche per `text-match` lehnt iCloud mit HTTP 412 ab.** Termine werden deshalb über `calendar-multiget` (gemerkte Adresse aus `ids.json`, sonst `<id>.ics`) und zuletzt über eine Zeitraumabfrage (−365 bis +730 Tage) gefunden.
- Die Discovery liefert die Kalenderadressen auf einem Partitionsserver (`pNN-caldav.icloud.com:443`).
- Ob iCloud Serien per `expand` auflöst, ist nicht garantiert. Nicht aufgelöste Serien tragen `serie_nicht_expandiert: true`.
