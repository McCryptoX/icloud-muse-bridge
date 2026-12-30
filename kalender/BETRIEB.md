# Kalenderbetrieb · 1.9.0

Lesen, Anlegen, Ändern/Verschieben und Löschen von iCloud-Terminen per CalDAV. Nur Python-Standardbibliothek, Python ≥ 3.9 mit Zeitzonendaten (`tzdata`).

## Einrichtung

Neben dem Script einen privaten Ordner `zustand/` anlegen (Rechte 700):

| Datei | Inhalt | Pflicht |
| --- | --- | --- |
| `zustand/zugang.json` | Apple-Account und verschlüsseltes App-Passwort. `zugang --einlesen DATEI` übernimmt den Upload. [Vorlage](zugang.example.json) | ja, oder die Variablen unten |
| `zustand/einstellungen.json` | `lesen` und `schreiben` (Listen von Kalendernamen, `schreiben` ⊆ `lesen`), optional `vorschau_tage` (z. B. `{"Abfallkalender": 2}`). Legt `einrichten --speichern` an. Vorlage: [`einstellungen.example.json`](einstellungen.example.json). Ohne Datei sind `zugang`, `verbindung` und `einrichten` möglich. | ja |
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

Alle Offline-Tests müssen mit OK enden. Die Anzahl nennt `unittest` selbst.

**Zugang ohne Datei:** Fehlt `zustand/zugang.json`, liest das Programm `ICLOUD_KONTO` und `ICLOUD_APP_PASSWORT` aus der Umgebung. Das ist für Assistenten mit eigenem Kennwortspeicher gedacht. Beide müssen gesetzt sein, ein leerer Wert zählt als nicht gesetzt. Es entsteht weder `zugang.json` noch ein Schlüssel. Ist die Datei vorhanden, gilt immer sie, auch wenn sie beschädigt ist: Dann stoppt das Programm und weicht nicht auf die Variablen aus. Bei Mail ist es umgekehrt, dort hat `ICLOUD_APP_PASSWORT` Vorrang. `verbindung` nennt die Quelle als `zugang`: `variable`, `verschluesselt` oder `klartext`. `zugang_verschluesselt` ist bei `variable` `null`.

Der Upload liegt außerhalb von `zustand/`. Er enthält eine JSON-Datei oder eine ZIP mit genau einer JSON-Datei. Mac-Beidateien (`__MACOSX/._*` und `.DS_Store`) zählen nicht mit. Die Datei enthält `apple_id` und `app_kennwort`. Ein eigenes `app_kennwort_kalender` hat Vorrang. Erlaubt sind 16 bis 19 Buchstaben aus dem ASCII-Alphabet, Ziffern oder Bindestriche nach Entfernen von Leerraum. Die Adresse darf höchstens 254 Zeichen lang sein und kein Passwort der Datei enthalten. Beim Import erscheint nur ihr erstes Zeichen und bei Apple-Adressen die Domain. Das Passwort wird nie ausgegeben.

`zustand/zugang.json` muss beim Lesen eine eigene reguläre Datei ohne weitere Links sein (höchstens 4 KiB, Rechte 600). Upload, Zustandsordner und Zugangsdatei dürfen keine Symlinks sein. Nur das Passwort wird verschlüsselt. Den Schlüssel getrennt in `~/.config/icloud-muse-bridge/schluessel` halten oder mit `ICLOUD_MUSE_SCHLUESSEL` außerhalb des gesamten Zustandsordners festlegen. Der Schlüssel braucht 32 Byte und Rechte 600. Der direkte Schlüsselordner muss dem Nutzer gehören und darf kein Symlink sein. Offene Ordnerrechte werden auf 700 gesetzt. Bei Schlüsselverlust den Zugang neu importieren.

Beim Laden des Passworts stellt das Programm Klartext und Verfahren `/1` nach Möglichkeit auf `/2` um. Es wartet wie beim Import höchstens zehn Sekunden auf die Sperre und ersetzt nur die unveränderte Datei. Scheitert das Schreiben, kann der Lauf mit dem gelesenen Passwort weitergehen. Eine gespeicherte Adresse mit Passwort wird geleert. Der Kalender stoppt dann und fordert einen neuen Upload an. `verbindung` meldet `zugang_verschluesselt`. Format 2 verlangt eindeutige Felder, kanonisches Base64 und eine gültige Prüfsumme über Nonce, Adresse und Geheimtext. Die Vorversion 1.7.1 versteht `/2` bereits.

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

- Beim Anlegen ohne `--von` entsteht ein ganztägiger Termin. `--tage` gilt dabei für die Dauer in Tagen. Ein Termin mit Uhrzeit dauert standardmäßig 60 Minuten. `--ganztaegig` und `--von` schließen sich aus. Nicht existierende oder doppelte Berliner Ortszeiten werden bei der Zeiteingabe abgelehnt. Minuten zählen als verstrichene Zeit.
- Bei `termine` ohne `--tage` gilt `vorschau_tage` nur für genau einen angefragten Kalender. Sonst gilt ein Tag.
- `termine_nicht_lesbar` nennt die Zahl der Termine, die das Programm nicht auswerten konnte (kaputte oder unsinnige Zeitangaben, abgeschnittener Text). Die übrigen Termine stimmen. Dem Nutzer sagen, dass etwas fehlt und er in der Kalender-App nachsehen soll. Den Tag dann nie als frei melden.
- Beim Verschieben bleiben Uhrzeit und Dauer erhalten, wenn sie nicht angegeben werden. Erinnerungen, Notizen und unbekannte Felder bleiben unverändert.
- Die `id` stammt aus der Ausgabe von `termine` (oder `anlegen`). Eine Kennung mit Leerzeichen am Rand gibt das Programm nicht als `id` aus, sondern setzt `hinweis_id`. Sonst sähen zwei verschiedene Termine gleich aus. Solche Termine nur in der Kalender-App ändern.
- Bei `aendern --notiz` zeigt die Ausgabe (auch mit `--probe`) unter `notiz` die alte und die neue Notiz. `null` heißt keine Notiz.
- `--in-kalender` erstellt die Kopie unter einer aus Konto, Kalendernamen und Quell-ID abgeleiteten neuen ID. Eine bestehende Kopie wird nicht überschrieben. Vor dem Löschen des Originals muss die Kopie unter der erwarteten Adresse mit ETag und demselben entfalteten Kalendertext lesbar sein. Auch eine Umformatierung durch den Server kann zum Stopp führen. Kopieren und Löschen sind getrennte Schritte. Bei Abbruch beide Kalender prüfen.
- Vor Schreibzugriffen werden die Kalendernamen frisch und eindeutig aufgelöst. Die Terminadresse muss zum Kalender gehören. `--probe` ist eine Vorschau. Die ETag-Prüfung gilt für den jeweiligen Ausführungsaufruf und bindet ihn nicht an eine frühere Vorschau.

## Ausgabe

Fachbefehle liefern eine JSON-Zeile auf stdout. Hilfe und Version sind Text. Exit 0 = ok, 1 = Fehler, 2 = Aufruf falsch.

Felder je Termin: `kalender`, `titel`, `ort`, `ganztaegig`, `start`, `ende` (bei ganztägigen Terminen exklusiv), `ende_inklusiv`, `uhrzeit`, `wochentag`, `id`, optional `erinnerungen_min`, `abgesagt`, `auch_in`, `serie`, `serie_nicht_expandiert`, `zeitzone_unbekannt` mit `hinweis_zeitzone`, `hinweis_id` (statt `id`).

Ein Termin ohne Ende hat `ende: null` und bleibt beim Verschieben ohne Ende, solange weder `--bis` noch `--dauer` angegeben ist. Ein ganztägiger Termin ohne Ende bleibt ohne Ende, solange `--tage` fehlt. `DURATION` mit ganzen Tagen zählt in der Zeitzone von DTSTART, bei UTC also genau 24 Stunden je Tag. Das gilt auch beim Verschieben: Ein Tag bleibt ein Kalendertag, auch über die Zeitumstellung. Ist eine Zeitzone unbekannt (etwa ein Windows-Name), zeigt das Programm die Uhrzeit als Berliner Zeit und setzt `zeitzone_unbekannt`. Dann dem Nutzer sagen, dass die Uhrzeit abweichen kann. Ändern geht für solche Termine nur in der Kalender-App.

| `fehlerart` | Bedeutung | Reaktion |
| --- | --- | --- |
| `anmeldung` | Zugang abgelehnt (401) | nicht wiederholen, Nutzer informieren |
| `netzwerk`, `server` | Verbindung oder iCloud gestört, auch ein Teilfehler einzelner Termine oder Kalender in einer Sammelantwort | Lesezugriffe höchstens einmal später wiederholen. Nach Schreibfehlern zuerst den Stand prüfen. Bei einem Teilfehler legt `anlegen` nichts an |
| `konflikt` | Konflikt oder unklarer Schreibstatus | neu lesen, neu fragen |
| `nicht_gefunden` | `id` existiert in diesem Kalender nicht | mit `termine` neu suchen |
| `nicht_erlaubt` | Serie, Einladung, unklare Struktur oder unbekannte Zeitzone | nur in der Kalender-App ändern |
| `konfiguration` | Einrichtung (zugang.json, Kalender, Zeitzone) | Text an den Nutzer |
| `aufruf` | Parameter falsch | Aufruf korrigieren |
| `intern` | unerwarteter Fehler | Text an den Nutzer |

## Schutzregeln

- Nur HTTPS zu `caldav.icloud.com` und `pNN-caldav.icloud.com`, auch bei Leseweiterleitungen. PUT und DELETE folgen keiner Weiterleitung.
- Erlaubte Methoden: PROPFIND, REPORT, PUT, DELETE. PUT nur mit `If-None-Match: *` (neu) oder `If-Match: <ETag>` (genau die gelesene Fassung), DELETE nur mit `If-Match`. Für bestehende Termine ist ein einzelner starker ETag nötig. Diese Sperre sitzt in der untersten HTTP-Funktion.
- Regeln in VTIMEZONE gehören zur Zeitzone. Serientermine und Einladungen (ORGANIZER/ATTENDEE) werden nie geändert oder gelöscht, damit iCloud keine Nachrichten an Teilnehmer verschickt.
- `anlegen` prüft vor dem Schreiben auf gleichen Titel und Beginn (`bereits_vorhanden`), außer mit `--trotzdem`. Ist im Zeitraum ein Termin nicht lesbar oder gibt es eine gleichnamige Serie, die der Server nicht aufgelöst hat, stoppt es mit `konflikt`. Dann in der Kalender-App prüfen. Gleichzeitige Aufrufe können beide eine leere Suche sehen. Anlegen in der Vergangenheit ist gesperrt.
- Das Passwort wird nie ausgegeben. Fehlermeldungen enthalten keine Tracebacks.

## iCloud-Besonderheiten

- **UID-Suche per `text-match` lehnt iCloud mit HTTP 412 ab.** Termine werden deshalb über `calendar-multiget` (gemerkte Adresse aus `ids.json`, sonst `<id>.ics`) und zuletzt über eine Zeitraumabfrage (−365 bis +730 Tage) gefunden.
- Die Discovery liefert die Kalenderadressen auf einem Partitionsserver (`pNN-caldav.icloud.com:443`).
- Ob iCloud Serien per `expand` auflöst, ist nicht garantiert. Nicht aufgelöste Serien tragen `serie_nicht_expandiert: true`.
