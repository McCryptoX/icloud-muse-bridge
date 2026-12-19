# Live-Test der IMAP/CalDAV-Fassung

Prüft genau die Pakete `imap-mail-*.zip` und `caldav-kalender-*.zip`, die Muse installieren würde, einmal gegen ein eigenes Testkonto, etwa bei IONOS. Du startest ihn selbst.

## Sicherheit

- **Pakete:** Der Test prüft sie gegen `SHA256SUMS` und entpackt sie in einen temporären Ordner. Dort ruft er die Programme als eigene Prozesse auf, wie Muse es tut. Danach wird der Ordner gelöscht.
- **Dein Profil** wird nicht berührt. Die Programme laufen mit einem leeren Ersatz-Profil, am Ende prüft der Test, dass dort nichts liegt.
- **Mail nur lesend:** Es wird nichts verschoben, angelegt, markiert oder gelöscht. Am Ende prüft der Test, dass der Gelesen-Status der letzten 50 Mails in INBOX unverändert ist.
- **Kalender nur im Testkalender**, den du nennst:
  - Er legt die Schreibprobe am 1.1.2000 und einen Termin „Muse Livetest …“ an und löscht beide wieder.
  - Am Ende prüft er, dass nichts übrig ist. Sonst sagt er dir, was du von Hand löschen sollst.
- **Kennwort:** Es wird verdeckt abgefragt oder mit `--zugang` aus einer Datei gelesen und nie ausgegeben. Jede Ausgabe wird darauf geprüft.
- **Bericht:** Die Kontoadresse erscheint als `<konto>`, jede andere Mailadresse als `<adresse>`. Kalendernamen außer dem Testkalender erscheinen als `<kalender>`. IP-Adressen zeigt die Kopfkette nie.

## Vorbereitung

Im IONOS-Webmail einen leeren Kalender anlegen, z. B. „Muse-Test“.

## Start

```
cd <Ordner mit den Paketen>
python3.12 -B live-test/live_test_variante.py --zugang ~/Desktop/zugang.json.zip
```

- `--nur mail` oder `--nur kalender` prüft nur einen Teil.
- Ohne `--zugang` fragt der Test Kontoadresse und Kennwort ab.
- Abgefragt werden:
  - der IMAP-Server (Vorgabe `imap.ionos.de`);
  - die Bestätigung `TEST`;
  - die CalDAV-Adresse (Vorgabe `https://dav.mailbusiness.ionos.de/`);
  - der Name des Testkalenders.
- Findet der Test bei IONOS über den Kopfzeilen der Mails eine einheitliche Prüfkennung, fragt er, ob er sie für diesen Lauf übernehmen soll. Mit `ja` prüft er die Mails danach noch einmal.

## Was geprüft wird

**Mail:**
- Steckbrief des Servers;
- `--vorab`;
- ohne Anbieter startet nichts;
- `anbieter`, `zugang`, `verbindung`, `pruefen`;
- ohne Prüfkennung gilt keine Mail als echt;
- `kopfkette` für bis zu fünf Mails in INBOX;
- Vorschlag der Prüfkennung (authserv-id), auf Wunsch `pruefen` mit Kennung;
- Gelesen-Status unverändert.

**Kalender:**
- `anbieter`, `zugang`, `verbindung`, `einrichten`;
- ohne Schreibprobe ist Schreiben gesperrt;
- `schreibprobe`;
- `anlegen` mit `--probe`;
- Doppel-Erkennung;
- `aendern` mit `--probe`;
- `loeschen` mit `--probe`;
- nichts übrig.

## Ergebnis

Jede Zeile beginnt mit `OK`, `ABWEICHUNG`, `HINWEIS` oder `FEHLER`. Der Bericht liegt danach in `live-test/ergebnis-variante-<datum>.txt`.

## Selbsttest ohne Netz

Im Repository: `python3.12 -B variante/selbsttest_live.py`. Er spielt den ganzen Ablauf gegen die Nachbauten durch.
