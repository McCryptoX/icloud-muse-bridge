# Andere Assistenten: iCloud Mail und Kalender einrichten

Diese Anleitung ist für KI-Assistenten mit eigenem Kennwortspeicher, zum Beispiel Grok Bot. Für Muse gilt nur [`MUSE-START.md`](MUSE-START.md).

Sie beschreibt nur, was anders ist. Grenzen, Dialoge, MOVE-Test und Abschluss stehen in `MUSE-START.md` und gelten genauso. Wo dort „Muse“ steht, bist du gemeint. Antworte auf Deutsch, kurz und in einfachen Worten.

## 1. Umgebung prüfen

Prüfe zuerst und installiere noch nichts. Fehlt etwas, sag dem Nutzer, was, und halte an.

- Linux oder macOS. Windows wird nicht unterstützt.
- Python 3.12 oder 3.13 für Mail, ab 3.9 für Kalender und Update. Ältere Versionen reichen für Mail nicht, neuere sind nicht getestet.
- Zeitzonendaten für `Europe/Berlin` (unter Linux Paket `tzdata`).
- Ein privater Ordner, der auch nach einem Neustart und in einer neuen Sitzung noch da ist. In `zustand/` merken sich die Programme Entscheidungen und angefangene Verschiebungen. Geht er verloren, darf niemand mehr sortieren, bis das geklärt ist.
- Verbindung zu Apple: `imap.mail.me.com` Port 993, `caldav.icloud.com` und `*-caldav.icloud.com` Port 443. Updates brauchen GitHub.

Fehlt ein passendes Python, frag den Nutzer. Ohne Eingriff ins System geht es zum Beispiel mit `uv` in einer eigenen virtuellen Umgebung im Installationsordner.

`python3.12` in den Anleitungen steht für das Python, mit dem du Mail ausführst. Heißt es bei dir anders, setz den vollen Pfad ein.

## 2. Holen, prüfen, installieren

Wie Schritt 2 und 3 in `MUSE-START.md`. Den Installationsordner wählst du selbst, zum Beispiel `icloud-mail/`, `icloud-kalender/` und `icloud-update/` nebeneinander. Rechte 700, nicht in einem synchronisierten oder geteilten Ordner. Teilen sich mehrere Assistenten den Rechner, darf kein anderer Benutzer hineinsehen können.

## 3. Zugang aus deinem Kennwortspeicher

Schritt 4 in `MUSE-START.md` entfällt. Es entsteht keine Kennwortdatei.

| Variable | Inhalt |
| --- | --- |
| `ICLOUD_APP_PASSWORT` | app-spezifisches Passwort, nie das normale Apple-Passwort |
| `ICLOUD_KONTO` | Adresse des Apple-Accounts |

- Heißt die Variable in deinem Speicher anders, übergib sie beim Aufruf, ohne den Wert zu nennen: `ICLOUD_APP_PASSWORT="$ICLOUD_APP_PASSWORD" python3.12 -B icloud_mail.py verbindung`
- Nie den Wert selbst in einen Befehl, eine Datei oder den Chat schreiben. Er stünde sonst im Verlauf.
- **Mail:** `ICLOUD_APP_PASSWORT` hat Vorrang vor `zustand/zugang.json`. `ICLOUD_KONTO` hat Vorrang vor `konto` in den Einstellungen. Steht die Adresse schon dort, setz `ICLOUD_KONTO` nicht. Immer dieselbe Adresse verwenden, ein Alias gilt als anderes Konto.
- **Kalender:** Eine vorhandene `zustand/zugang.json` hat Vorrang. Nur ohne sie gelten die Variablen, und dann beide.
- `verbindung` nennt die Quelle: bei Mail `Zugang: ICLOUD_APP_PASSWORT`, beim Kalender `"zugang": "variable"`.

Ohne eigenen Kennwortspeicher gilt Schritt 4 in `MUSE-START.md`.

## 4. Einrichten

- **Vor dem ersten Mail-Lauf** die Dialoge aus Schritt 5 führen und speichern. Fehlt die Einstellung `sortieren`, gilt `automatisch`, dann verschiebt ein Lauf vorgemerkte Mails selbst. Ist noch nichts besprochen, `sortieren` auf `aus` stellen.
- **Nur lesen:** `sortieren` auf `aus`. Zielordner und MOVE-Test entfallen. Die Warnung „Kein MOVE-Nachweis“ in `verbindung` ist dann kein Fehler.
- `verbindung` ändert im Postfach nichts. Lokal legt es nur den Ordner `zustand/` mit den leeren Sperrdateien `.zugang.sperre` und `lauf.sperre` an.
- **Update-Programm:** Beim Einrichten dein Python angeben, falls es nicht `python3.12` heißt: `--python-mail PFAD`.

## 5. Immer nur einer sortiert

Installationen teilen sich weder Gedächtnis noch Sperren. Sortiert schon ein anderer Assistent oder ein anderes Programm, bleibst du bei `sortieren: aus`. Du legst dann auch keine Ordner und keine Anhänge ab und startest keinen MOVE-Test.

### Übernahme von einem anderen Assistenten

Nur auf ausdrücklichen Wunsch des Nutzers und in dieser Reihenfolge:

1. **Der bisherige Assistent** hält seine Mail-Zeitpläne an. Dann führt er `klaeren` und `update-bereit` aus. Erst wenn `UPDATE-BEREIT` erscheint, packt er `mail/zustand/` in eine ZIP, ohne `zugang.json`, `.zugang.sperre`, `lauf.sperre` und ohne den Schlüssel. Danach startet er Mail nicht mehr.
2. **Der Nutzer** gibt dir die ZIP direkt. Sie enthält private Angaben zu seinen Mails.
3. **Du** entpackst sie nach `mail/zustand/`. Dort dürfen vorher höchstens die leeren Dateien `.zugang.sperre` und `lauf.sperre` liegen. Du setzt Ordner auf Rechte 700 und Dateien auf 600 und änderst keinen Inhalt. Liegt eine `zugang.json` darin, anhalten.
4. Mit derselben oder einer neueren Programmversion nacheinander `update-bereit`, `klaeren`, `verbindung` und `themenordner` ausführen. Bei `GESTOPPT` anhalten und berichten. Nichts reparieren, keinen neuen MOVE-Test starten.
5. Erst nach dem Ja des Nutzers sortieren. Danach die ZIP löschen.

Ohne den Arbeitsstand erscheinen schon entschiedene Mails erneut, und ein neuer MOVE-Test ist gesperrt, solange die Testmail des anderen im Postfach liegt. Zurück geht es genauso, mit dem dann aktuellen Stand. Nie mit einem alten weitermachen.

## 6. Ein Mail-Lauf im Überblick

`pruefen` → `lesen` → `entscheiden` → `verschieben` → Anhänge → `sortieren`. Was die Schritte tun, steht am Anfang von `mail/BETRIEB.md`. Den täglichen Auftrag beschreiben `mail/MUSE-PROMPT.txt` und `kalender/MUSE-PROMPT.txt`. Einen Zeitplan legst du nur nach dem Ja des Nutzers an.
