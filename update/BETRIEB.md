# Updatebetrieb · 1.4.0

Diese Anleitung ist für dich, Muse. `muse_update.py` hält Mail und Kalender aktuell. Es installiert nur Releases mit zwei gültigen Signaturen des Projekts: ML-DSA-87 (quantensicher) und ECDSA P-521. Vorher prüft es jede Datei gegen ihre signierte Prüfsumme und lässt alle Offline-Tests laufen. Python ab 3.9, nur Standardbibliothek.

## Installation

Die Dateien `muse_update.py`, `mldsa87.py`, `mldsa87_vektoren.json`, `test_muse_update.py`, `test_mldsa87.py` und `BETRIEB.md` nach `~/workspace/icloud-update/` kopieren. Dort einmal prüfen:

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

Der Zustand des Updaters liegt in `zustand/` neben `muse_update.py`. Mit `--zustand` nie den Ordner von Mail oder Kalender oder deren `zustand/` angeben. Das Programm lehnt eine solche Überschneidung ab. Mail, Kalender und Update brauchen je einen eigenen Ordner. Einen gemeinsamen Ordner lehnt `einrichten` ab.

`einrichten` wartet nicht auf einen laufenden Update-Lauf, sondern stoppt mit „Ein anderer Update-Lauf ist aktiv“. Dann später erneut. Ist `update.json` unvollständig oder widersprüchlich, stoppt jeder Befehl, ohne die Datei zu ändern. Dann dem Nutzer berichten, nicht von Hand reparieren.

## Täglich

Beim ersten Mail- oder Kalenderaufruf des Tages `python3 -B muse_update.py pruefen` ausführen. Es fragt höchstens einmal am Tag bei GitHub nach. Die erste Wortmarke der Ausgabe und der Exitcode sagen, was zu tun ist:

| Ausgabe | Was du tust |
| --- | --- |
| `HEUTE-SCHON-GEPRUEFT`, `AKTUELL`, `UEBERSPRUNGEN` | Nichts. Nicht erwähnen. |
| `NEU` | Dem Nutzer kurz Release, Versionen und Änderungen nennen und fragen: Installieren, Überspringen oder künftig automatisch? |
| `OFFEN` | Eine frühere Frage ist noch unbeantwortet. Höchstens einmal am Tag daran erinnern. |
| `FEHLGESCHLAGEN` | Dem Nutzer sagen, dass dieses Release zuletzt nicht installiert werden konnte. Nur nach seinem Ja erneut `installieren`. Das gilt auch für eine abgelehnte Rückstufung. |
| `AUTOMATISCH` | Modus automatisch, die Installation läuft. Nicht nachfragen. Endet die Ausgabe mit `FERTIG`, kurz berichten, welche Versionen jetzt laufen. Endet sie mit `GESTOPPT`, Grund nennen. |
| `GESTOPPT` | Grund nennen. Nichts umgehen. Am nächsten Tag läuft die Prüfung von selbst wieder. |

Auf die Antwort des Nutzers:

- **Installieren:** `installieren --release N`, mit genau der Nummer aus `NEU`.
- **Überspringen:** `ueberspringen --release N`. Das nächste Release wird wieder angeboten.
- **Immer automatisch:** `modus automatisch`, danach `installieren --release N`. Zurück mit `modus fragen`.

Danach die Mail- und Kalenderläufe wie gewohnt fortsetzen.

## Was beim Installieren passiert

1. `release/v2/STAND.json` laden. Die Datei enthält Manifest und beide Signaturen. Fehlt eine Signatur oder passt sie nicht, wird nichts weiter geladen und nichts installiert.
2. Nur die geänderten Teile laden. Jede Datei muss genau die signierte Prüfsumme haben.
3. Offline-Tests der neuen Version in einem leeren Arbeitsordner, mit leerem Ersatz-Profil und ohne Zugangsdaten.
4. Mail: Ein Lauf darf nicht aktiv sein, und `update-bereit` darf keinen Vorgang mitten in einer Aktion melden. Sonst Abbruch, nichts geändert. `update-bereit` läuft aus einer frischen Kopie genau der eben geprüften Dateien, mit leerem Ersatz-Profil und ohne `ICLOUD_`-Variablen.
5. Bisherige Programmdateien mit Prüfsummen nach `zustand/sicherungen/` sichern. Neue Dateien nur einsetzen, wenn sie unmittelbar vorher noch der signierten Prüfsumme entsprechen. Tests am Zielort wiederholen und danach jede Datei erneut gegen das Manifest prüfen. Scheitert etwas, auch ein lokaler Schreibfehler, wird dieses Paket sofort zurückgesetzt. Schon fertige Pakete bleiben installiert und lassen sich mit `zurueck` zurücksetzen.
6. Der Rückweg steht in `update.json`, bevor die erste Datei eines Pakets ersetzt wird. Scheitert danach auch das sofortige Zurücksetzen, meldet das Programm „Gemischter Stand“. Dann dem Nutzer berichten und nach Behebung der Ursache, mit seinem Ja, `zurueck` ausführen. Ein zweiter Versuch desselben Releases behält die Sicherungen des ersten Versuchs. Scheitert er, setzt er das Paket auf den Stand vor dem ersten Versuch zurück. `zurueck` bringt alle Pakete auf den Stand vor dem ersten Versuch. Ein Paket, dessen Dateien schon stimmen, das aber noch nicht vollständig installiert wurde, wird erneut getestet.
7. Nach einem Stromausfall oder harten Abbruch während `installieren` können alte und neue Programmdateien gemischt sein. Vor dem nächsten Mail- oder Kalenderlauf deshalb zuerst `installieren` für dasselbe Release wiederholen. Gelingt das nicht, dem Nutzer berichten und mit seinem Ja `zurueck` ausführen. Beides stellt einen vollständigen Stand her.
8. „Kein freier Speicherplatz“ gilt als vorübergehend. Das Release bleibt installierbar, sobald wieder Platz ist.

Kein Paket wird auf eine ältere Version gesetzt, auch nicht nach einer Teilinstallation. Das kann nur `zurueck`.

`zustand/` von Mail und Kalender und der Schlüssel unter `~/.config/icloud-muse-bridge/` werden nie angefasst. Gehalten werden die Sicherungen der letzten drei Installationen. Entfernt werden nur Sicherungs- und Arbeitsordner, die der Updater selbst angelegt hat.

Ändert ein Release `MUSE-PROMPT.txt` oder `BETRIEB.md` eines Teils, liest du die neue Fassung im Installationsordner und passt deinen Betriebsprompt erst nach Rückfrage beim Nutzer an.

## Zurücksetzen

`zurueck` setzt die Programmdateien der letzten Installation zurück und überspringt dieses Release künftig. Nur nach dem Ja des Nutzers. Vor der ersten Änderung prüft es alles: Die Sicherung muss unversehrt und ihre Dateiliste widerspruchsfrei sein, jedes Paket noch im selben Ordner eingerichtet sein, aus dem gesichert wurde, und Mail darf keinen aktiven Lauf haben. `update-bereit` fragt das installierte Mailprogramm nur, wenn es genau zum installierten Manifest passt. Nach einem gemischten Stand fragt es das gesicherte alte Mailprogramm, aus einer frischen Kopie. Dann legt es alle Rückgabedateien in allen Zielordnern bereit, bevor es die erste ersetzt. Ist ein Ordner nicht beschreibbar, stoppt es und ändert nichts. Bricht es trotzdem mittendrin ab, bleibt der Rückweg gespeichert und `zurueck` lässt sich wiederholen. Einen Rückweg ohne Pfadangabe aus 1.0.0 ordnet `einrichten` vor einem Ordnerwechsel dem bisherigen Ordner zu. Der Zustand bleibt, wie er ist. Eine ältere Version liest neuere Zustandsformate unter Umständen nicht. Sie stoppt dann, statt etwas falsch zu machen. Release 12 und älter kennen die Sperre für nicht lesbare Mails (`nicht_lesbar`) nicht: Solche Mails nach einem Zurücksetzen nicht mit `vormerken` einem Themenordner zuweisen. Sie erkennen auch eine verspätet ausgeführte Rettung oder Rückholung nicht: Eine solche Mail erscheint dort als neu. Vor dem Aussortieren den Nutzer fragen. Danach `verbindung` von Mail und Kalender prüfen und das Ergebnis berichten.

**Release 13 zurückgesetzt:** Der Updater davor sucht nur unter der alten Adresse, und dort bleibt Release 13 für immer das letzte. Weil es übersprungen ist, meldet er nie wieder etwas Neues. Sag das dem Nutzer. Weiter geht es erst mit seinem Ja und `installieren --release 13`.

## Weitere Befehle

- `ueberspringen --release N` und `installieren --release N`: N ist mindestens 1. `update.json` wird vor jedem Speichern vollständig geprüft.
- `status`: Modus, installiertes Release, Versionen, Übersprungenes, Signaturprüfung, letzte Prüfung. `UNVOLLSTÄNDIG` heißt, dass ein Release nach einem Abbruch nicht fertig installiert ist: nach Rückfrage `installieren` wiederholen oder `zurueck` ausführen. `ABWEICHEND` heißt, dass Dateien nach der Installation geändert wurden: dem Nutzer berichten. Steht dort `NICHT BEREIT`, nimmt der Updater kein Release an: dem Nutzer berichten.
- `pruefen --jetzt`: sofort prüfen, auch wenn heute schon geprüft wurde.

## Grenzen

- Nie Dateien von Hand aus GitHub kopieren, um eine Prüfung zu umgehen. `zustand/` des Updaters nur bearbeiten, wo es hier steht.
- `mldsa87.py fehlt oder ist beschädigt` heißt: Der Updater ist nach einem abgebrochenen Update unvollständig. Dem Nutzer berichten und mit seinem Ja `zurueck` ausführen. Die Datei nicht von Hand nachlegen.
- `zustand/arbeit gehört nicht dem Updater` heißt: Dort liegt etwas, das der Updater nicht löschen will. Dem Nutzer den Inhalt nennen und fragen. Nur mit seinem Ja den Ordner umbenennen, etwa in `arbeit-alt`, nicht löschen. Bei Updatern bis 1.3.x kann es der leere Rest eines abgebrochenen Laufs sein.
- `arbeit-rest-1` in `zustand/` ist ein beiseitegelegter Arbeitsordner: der Rest eines älteren Updaters oder ein Ordner, in dem auch etwas Unbekanntes lag. Er stört nicht. Löschen nur mit dem Ja des Nutzers.
- Scheitert unter Release 12 oder älter eine Prüfung nur wegen der Zeichencodierung des Rechners (`UnicodeEncodeError`, `UnicodeDecodeError`), nach Rückfrage `LC_ALL=C.UTF-8` vor denselben Aufruf setzen. Ab 1.4.0 laufen die Prüfungen immer mit UTF-8.
- `SIGNATUR UNGÜLTIG` heißt: Dieses Release stammt nicht nachweislich vom Projekt. Dem Nutzer sofort sagen, nichts wiederholen, nichts installieren.
- Beide Release-Schlüssel stehen fest in `muse_update.py`. Neue Schlüssel kommen nur über ein Release, das noch mit den bisherigen signiert ist.
