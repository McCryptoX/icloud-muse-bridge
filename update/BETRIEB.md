# Updatebetrieb · 1.0.0

Diese Anleitung ist für dich, Muse. `muse_update.py` hält Mail und Kalender aktuell. Es installiert nur Releases, die mit dem Release-Schlüssel des Projekts signiert sind. Vorher prüft es jede Datei gegen ihre signierte Prüfsumme und lässt alle Offline-Tests laufen. Python ab 3.9, nur Standardbibliothek.

## Installation

Die Dateien `muse_update.py`, `test_muse_update.py` und `BETRIEB.md` nach `~/workspace/icloud-update/` kopieren. Dort einmal prüfen:

```
python3 -B muse_update.py --version
python3 -B -m unittest -q                   → OK
```

Dann einrichten, nur mit den Teilen, die installiert sind:

```
python3 -B muse_update.py einrichten --mail ~/workspace/icloud-mail --kalender ~/workspace/icloud-kalender
python3 -B muse_update.py pruefen --jetzt
```

Standard ist `python3.12` für Mail und `python3` für Kalender und Update. Andere Programme mit `--python-mail`, `--python-kalender` oder `--python-update`.

## Täglich

Beim ersten Mail- oder Kalenderaufruf des Tages `python3 -B muse_update.py pruefen` ausführen. Es fragt höchstens einmal am Tag bei GitHub nach. Die erste Wortmarke der Ausgabe sagt, was zu tun ist:

| Ausgabe | Was du tust |
| --- | --- |
| `HEUTE-SCHON-GEPRUEFT`, `AKTUELL`, `UEBERSPRUNGEN` | Nichts. Nicht erwähnen. |
| `NEU` | Dem Nutzer kurz Release, Versionen und Änderungen nennen und fragen: Installieren, Überspringen oder künftig automatisch? |
| `OFFEN` | Eine frühere Frage ist noch unbeantwortet. Höchstens einmal am Tag daran erinnern. |
| `FEHLGESCHLAGEN` | Dem Nutzer sagen, dass dieses Release zuletzt nicht installiert werden konnte. Nur nach seinem Ja erneut `installieren`. |
| `INSTALLIERT` und `FERTIG` | Im Modus automatisch: kurz berichten, welche Versionen jetzt laufen. |
| `GESTOPPT` | Grund nennen. Nichts umgehen. Am nächsten Tag läuft die Prüfung von selbst wieder. |

Auf die Antwort des Nutzers:

- **Installieren:** `installieren --release N`, mit genau der Nummer aus `NEU`.
- **Überspringen:** `ueberspringen --release N`. Das nächste Release wird wieder angeboten.
- **Immer automatisch:** `modus automatisch`, danach `installieren --release N`. Zurück mit `modus fragen`.

Danach die Mail- und Kalenderläufe wie gewohnt fortsetzen.

## Was beim Installieren passiert

1. Manifest und Signatur laden und prüfen. Passt die Signatur nicht, wird nichts geladen und nichts installiert.
2. Nur die geänderten Teile laden. Jede Datei muss genau die signierte Prüfsumme haben.
3. Offline-Tests der neuen Version in einem leeren Arbeitsordner, mit leerem Ersatz-Profil und ohne Zugangsdaten.
4. Mail: Ein Lauf darf nicht aktiv sein, und `update-bereit` darf keinen Vorgang mitten in einer Aktion melden. Sonst Abbruch, nichts geändert.
5. Bisherige Programmdateien nach `zustand/sicherungen/` sichern, neue Dateien einsetzen, Tests am Zielort wiederholen. Scheitern sie, wird sofort zurückgesetzt.

`zustand/` von Mail und Kalender und der Schlüssel unter `~/.config/icloud-muse-bridge/` werden nie angefasst. Gehalten werden die Sicherungen der letzten drei Installationen.

Ändert ein Release `MUSE-PROMPT.txt` oder `BETRIEB.md` eines Teils, liest du die neue Fassung im Installationsordner und passt deinen Betriebsprompt erst nach Rückfrage beim Nutzer an.

## Zurücksetzen

`zurueck` setzt die Programmdateien der letzten Installation zurück und überspringt dieses Release künftig. Nur nach dem Ja des Nutzers. Der Zustand bleibt, wie er ist. Eine ältere Version liest neuere Zustandsformate unter Umständen nicht. Sie stoppt dann, statt etwas falsch zu machen. Danach `verbindung` von Mail und Kalender prüfen und das Ergebnis berichten.

## Weitere Befehle

- `status`: Modus, installiertes Release, Versionen, Übersprungenes, letzte Prüfung.
- `pruefen --jetzt`: sofort prüfen, auch wenn heute schon geprüft wurde.

## Grenzen

- Nie Dateien von Hand aus GitHub kopieren, um eine Prüfung zu umgehen. Nie `zustand/` des Updaters bearbeiten.
- `SIGNATUR UNGÜLTIG` heißt: Dieses Release stammt nicht nachweislich vom Projekt. Dem Nutzer sofort sagen, nichts wiederholen, nichts installieren.
- Der Release-Schlüssel steht fest in `muse_update.py`. Ein neuer Schlüssel kommt nur über ein Release, das noch mit dem bisherigen signiert ist.
