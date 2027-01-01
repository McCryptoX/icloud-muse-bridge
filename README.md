# iCloud Muse Bridge

**iCloud Mail und iCloud Kalender für einen persönlichen KI-Assistenten** wie Muse oder Grok Bot. Zwei eigenständige Kommandozeilen-Programme, nur Python-Standardbibliothek, ohne zusätzlichen Brückendienst. Der Assistent ruft sie auf und liest die Ergebnisse. Bei Kalenderänderungen und Löschungen zuerst `--probe` verwenden und die Freigabe einholen. Ohne `--probe` schreibt der Kalender direkt.

| Teil | Protokoll | Kann | Python |
| --- | --- | --- | --- |
| [`mail/`](mail/) | IMAP | Mails lesen, einordnen, nach Freigabe aussortieren (UID MOVE), behaltene Mails in Themenordner und Unterordner einsortieren, vorhandene Mails nachträglich umräumen, Newsletter-Abmeldungen überwachen, Anhänge in Dropbox (mit Duplikatprüfung) oder iCloud Drive ablegen | 3.12 oder 3.13 |
| [`kalender/`](kalender/) | CalDAV | Termine lesen, anlegen, ändern/verschieben, löschen | ≥ 3.9 |
| [`update/`](update/) | HTTPS | Signierte Releases prüfen, testen, installieren, zurücksetzen | ≥ 3.9 |

Beide Teile haben eigene Ordner, private Zustandsdateien und Tests. Standardmäßig teilen sie den Schlüssel für die Zugangsdaten.

## Voraussetzungen

- Ein Apple-Account mit **app-spezifischem Passwort** (appleid.apple.com → Anmeldung und Sicherheit → App-spezifische Passwörter). Niemals das Apple-Account-Passwort verwenden.
- Python mit Zeitzonendaten für `Europe/Berlin` (unter Linux ggf. Paket `tzdata`). Mail braucht 3.12 oder 3.13, ältere Versionen reichen nicht. Fehlt es, lässt es sich ohne Eingriff ins System installieren, etwa mit `uv python install 3.12`.
- Für den Assistenten: eine Umgebung, die Python ausführen, private Dateien dauerhaft halten und iCloud erreichen kann.

## Schnellstart

```sh
# Offline prüfen – ohne Konto, ohne Netz
cd mail && python3.12 -B icloud_mail.py --vorab && python3.12 -B -m unittest -q && cd ..
cd kalender && python3 -B -m unittest -q && cd ..
cd update && python3 -B -m unittest -q && cd ..
```

`python3.12` steht hier für das Python, mit dem Mail läuft. 3.13 geht auch.

**Zugang mit Datei:** eine Datei `zugang.json` mit `{"apple_id": "…", "app_kennwort": "…"}` anlegen, zippen und mit `zugang --einlesen DATEI` in beide Teile übernehmen. Das ist der einzige Handgriff von Hand. Das Passwort wird verschlüsselt abgelegt, der Schlüssel getrennt in `~/.config/icloud-muse-bridge/`.

**Zugang mit eigenem Kennwortspeicher:** `ICLOUD_KONTO` und `ICLOUD_APP_PASSWORT` als Umgebungsvariablen setzen. Dann entsteht keine Kennwortdatei. Beim Kalender gilt das nur, wenn keine `zugang.json` vorhanden ist.

**Mail:** Einstellungen mit `python3.12 icloud_mail.py einrichten --fragen` / `--speichern` anlegen (Konto, Name, Sortieren, Zielordner, Schutzlisten), dann `python3.12 icloud_mail.py verbindung`. Alles Weitere: [`mail/BETRIEB.md`](mail/BETRIEB.md).

**Kalender:** `python3 icloud_kalender.py verbindung`, dann die Kalenderauswahl mit `einrichten` treffen. Alles Weitere: [`kalender/BETRIEB.md`](kalender/BETRIEB.md).

## Mit Muse

Den Link zu diesem Repository an Muse geben. Muse folgt [`MUSE-START.md`](MUSE-START.md): Holen, Offline-Tests, Installation, dann ein kurzer Dialog. Darin geht es darum, ob und was aussortiert wird, wohin aussortierte Post kommt und welche Kalender gelesen oder beschrieben werden. Von Hand ist nur die Zugangsdatei nötig, gezippt als Datei an Muse hochgeladen. Zugangsdaten nie in den Chat geben.

## Mit anderen Assistenten

Für Assistenten mit eigenem Kennwortspeicher, etwa Grok Bot, gilt [`ASSISTENT-START.md`](ASSISTENT-START.md). Dort steht auch, wie ein Assistent das Postfach von einem anderen übernimmt. Immer nur einer darf sortieren.

## Als Paket

```sh
python3 build_release.py
```

Erzeugt in `dist/` je ein Paket `icloud-mail-<version>.zip`, `icloud-kalender-<version>.zip` und `icloud-update-<version>.zip` sowie `SHA256SUMS`. Den Text aus `mail/MUSE-PROMPT.txt` bzw. `kalender/MUSE-PROMPT.txt` in einen neuen Muse-Chat einfügen und die passende ZIP samt SHA256SUMS anhängen. Zugangsdaten nie in den Chat geben.

## Updates

[`update/muse_update.py`](update/) prüft höchstens einmal am Tag `release/v2/STAND.json`. Installiert wird nur ein Release mit zwei gültigen Signaturen, ML-DSA-87 (quantensicher, FIPS 204) und ECDSA P-521, passenden Prüfsummen und bestandenen Offline-Tests, nach Rückfrage oder auf Wunsch automatisch. Vorher wird gesichert, bei Fehlern sofort zurückgesetzt. Details: [`update/BETRIEB.md`](update/BETRIEB.md).

## Sicherheit in Kürze

- IMAP und CalDAV verwenden TLS zu den vorgesehenen Apple-Servern. Eine separat freigegebene One-Click-Abmeldung sendet einen HTTPS-POST an den jeweiligen Anbieter.
- Mail liest ohne Gelesen-Markierung und verschiebt per UID MOVE. Beim Aussortieren bleiben markierte und auffällige Mails liegen. Rettung und Rückholung sind separate Freigaben.
- Bricht eine Bewegung ab, sieht das Programm auf dem Server nach, statt sie zu wiederholen. Bleibt der Stand unklar, hilft `klaeren`. Nicht lesbare Mails erscheinen als auffälliger Eintrag und verschwinden nicht.
- Kalender: Schreiben nur bedingt (`If-None-Match`/`If-Match`), nie Serien oder Einladungen mit Teilnehmern, Konflikte brechen ab statt zu überschreiben.
- `zustand/`, Schlüssel, Uploads und Arbeitsdateien privat halten. [Hinweise zu Zugang, Sperren und Grenzen](SECURITY.md) beachten.

Details: [SECURITY.md](SECURITY.md).

## Lizenz

[MIT](LICENSE). Nicht mit Apple verbunden. iCloud ist eine Marke von Apple Inc.
