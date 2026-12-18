# iCloud Muse Bridge

**iCloud Mail und iCloud Kalender für einen persönlichen KI-Assistenten** wie Muse. Zwei eigenständige Kommandozeilen-Programme, nur Python-Standardbibliothek, keine Drittanbieter-Dienste. Der Assistent ruft sie auf und liest die Ergebnisse. Alle Schreibaktionen sind abgesichert und standardmäßig auf Probe oder ausdrückliche Freigabe ausgelegt.

| Teil | Protokoll | Kann | Python |
| --- | --- | --- | --- |
| [`mail/`](mail/) | IMAP | Mails lesen, einordnen, nach Freigabe aussortieren (UID MOVE), Newsletter-Abmeldungen überwachen, Anhänge mit Duplikatprüfung ablegen | 3.12 |
| [`kalender/`](kalender/) | CalDAV | Termine lesen, anlegen, ändern/verschieben, löschen | ≥ 3.9 |

Beide Teile sind unabhängig: eigener Ordner, eigenes privates `zustand/`, eigene Tests.

## Voraussetzungen

- Ein Apple-Account mit **app-spezifischem Passwort** (appleid.apple.com → Anmeldung und Sicherheit → App-spezifische Passwörter). Niemals das Apple-Account-Passwort verwenden.
- Python mit Zeitzonendaten für `Europe/Berlin` (unter Linux ggf. Paket `tzdata`).
- Für Muse: eine Umgebung, die Python ausführen, private Dateien dauerhaft halten und iCloud erreichen kann.

## Schnellstart

```sh
# Offline prüfen – ohne Konto, ohne Netz
cd mail && python3.12 -B icloud_mail.py --vorab && python3.12 -B -m unittest -q && cd ..
cd kalender && python3 -B -m unittest -q && cd ..
```

**Zugang:** eine Datei `zugang.json` mit `{"apple_id": "…", "app_kennwort": "…"}` anlegen, zippen und mit `zugang --einlesen DATEI` in beide Teile übernehmen. Das ist der einzige Handgriff von Hand. Das Passwort wird verschlüsselt abgelegt, der Schlüssel getrennt in `~/.config/icloud-muse-bridge/`.

**Mail:** Einstellungen mit `python3.12 icloud_mail.py einrichten --fragen` / `--speichern` anlegen (Konto, Name, Sortieren, Zielordner, Schutzlisten), dann `python3.12 icloud_mail.py verbindung`. Alles Weitere: [`mail/BETRIEB.md`](mail/BETRIEB.md).

**Kalender:** `python3 icloud_kalender.py verbindung`, dann die Kalenderauswahl mit `einrichten` treffen. Alles Weitere: [`kalender/BETRIEB.md`](kalender/BETRIEB.md).

## Mit Muse

Den Link zu diesem Repository an Muse geben. Muse folgt [`MUSE-START.md`](MUSE-START.md): Holen, Offline-Tests, Installation, dann ein kurzer Dialog. Darin geht es darum, ob und was aussortiert wird, wohin aussortierte Post kommt und welche Kalender gelesen oder beschrieben werden. Von Hand ist nur die Zugangsdatei nötig, gezippt als Datei an Muse hochgeladen. Zugangsdaten nie in den Chat geben.

Alternativ als Paket:

```sh
python3 build_release.py
```

Erzeugt in `dist/` je ein Paket `icloud-mail-<version>.zip` und `icloud-kalender-<version>.zip` sowie `SHA256SUMS`. Den Text aus `mail/MUSE-PROMPT.txt` bzw. `kalender/MUSE-PROMPT.txt` in einen neuen Muse-Chat einfügen und nur die passende ZIP anhängen. Zugangsdaten nie in den Chat geben.

## Sicherheit in Kürze

- Nur feste Apple-Server (`imap.mail.me.com`, `caldav.icloud.com`/`pNN-caldav.icloud.com`), nur TLS.
- Mail: Lesen ohne Gelesen-Markierung, Verschieben nur per UID MOVE zwischen festen Ordnern, nie Papierkorb leeren, nie `\Flagged`- oder auffällige Mails.
- Kalender: Schreiben nur bedingt (`If-None-Match`/`If-Match`), nie Serien oder Einladungen mit Teilnehmern, Konflikte brechen ab statt zu überschreiben.
- Persönliche Werte und Zustand liegen ausschließlich in `zustand/` und gehören nie ins Repository.

Details: [SECURITY.md](SECURITY.md).

## Lizenz

[MIT](LICENSE). Nicht mit Apple verbunden. iCloud ist eine Marke von Apple Inc.
