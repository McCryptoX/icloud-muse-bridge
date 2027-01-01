# Mailbetrieb · 2027-01-01.34

`python3.12` steht in dieser Anleitung für das Python, mit dem Mail läuft. Getestet sind 3.12 und 3.13.

## Ein Lauf im Überblick

| Schritt | Befehl | Ergebnis |
| --- | --- | --- |
| 1 | `pruefen` | Liest neue Mails und schreibt `zustand/Pruefliste.json`. Ändert im Postfach nichts. |
| 2 | `lesen --ordner O --uid N` | Zeigt den Text einer Mail, wenn Absender und Betreff nicht reichen. |
| 3 | `entscheiden --datei D` | Übernimmt je Mail `behalten` oder `aussortieren`, auf Wunsch mit Themenordner. Verschiebt nichts. |
| 4 | `verschieben --ausfuehren` | Bewegt aussortierte Mails in den Zielordner. |
| 5 | `anhaenge`, `anhang-fertig` | Legt Anhänge behaltener Mails bereit und hält das Ergebnis fest. |
| 6 | `sortieren --ausfuehren` | Bewegt behaltene Mails in ihre Themenordner. |

Schritt 4 und 6 hängen von der Einstellung `sortieren` ab. Ohne `--ausfuehren` zeigen beide nur eine Vorschau. Mails, die schon in einem Ordner liegen, legt `umraeumen` auf Wunsch in einen anderen (siehe „Nachträglich umräumen“). Alle Befehle stehen am Anfang von `icloud_mail.py`.

## Persönliche Einstellungen

Konto, Anzeigename, Schutzlisten und das Verhalten beim Aussortieren stehen nicht im Code, sondern in `zustand/einstellungen.json` (Rechte 600). Vorlage: [`einstellungen.example.json`](einstellungen.example.json). Die Datei legt der Dialog an (siehe unten). Von Hand bearbeiten ist nicht nötig.

| Schlüssel | Bedeutung |
| --- | --- |
| `konto` | iCloud-Anmeldeadresse. Alternativ `ICLOUD_KONTO` (hat Vorrang). Ohne Konto keine Anmeldung. |
| `name` | Name des Nutzers in Meldungen („wartet auf …“, „… melden“). Standard: „Nutzer“. |
| `immer_behalten` | Domain-Bestandteile, deren Mails nie aussortiert werden. **Ersetzt** die Vorgabe `elster`, `finanzamt`, `finanzverwaltung` – diese bei Bedarf mit aufführen. |
| `ablageziel` | Wo Anhänge behaltener Mails archiviert werden: `dropbox` (Standard, wie bisher) oder `icloud` (siehe „Ablage in iCloud Drive“). Jederzeit änderbar. Frühere Ablagen bleiben erledigt. Ausnahme: War bei einer der Vergleich mit Dropbox noch offen, wird dieser Anhang wieder `offen` und neu abgelegt. |
| `dropbox_ausschluss` | Dropbox-Ordner (als Pfadlisten), in die nie abgelegt wird, z. B. `[["archiv", "sicherungen"]]`. Groß- und Kleinschreibung und die Unicode-Schreibweise zählen wie beim Bestand nicht (`Straße` sperrt auch `STRASSE`). `[["archiv/sicherungen"]]` meint dasselbe, doppelte `/` zählen nicht. Leere Teile und ungültige Namen lehnt `einrichten` ab. Standard: keine. |
| `icloud_ausschluss` | Ordner in iCloud Drive (als Pfadlisten ab der obersten Ebene), in die nie abgelegt wird. Vergleich wie bei `dropbox_ausschluss`. Die Dropbox-Liste gilt hier nicht. Nach dem Eintragen jeden Ordner mit `ablage-pruefen --pfad "/Ordner/x.pdf"` prüfen: Erwartet ist `GESTOPPT`. Standard: keine. |
| `sortieren` | `aus` (nur lesen und berichten), `vorschlagen` (Vorschläge vormerken, Verschieben nur einzeln mit `--nur-instanz` nach Freigabe) oder `automatisch` (vorgemerkte Mails im Lauf verschieben). Fehlt der Schlüssel, gilt `automatisch` wie in früheren Fassungen. |
| `aussortieren` | Arten, die aussortiert werden dürfen: `werbung`, `newsletter`, `umfrage`, `gewinnspiel`, `social`, `spam`, `code`, `sonstiges`. Rechnungen, Verträge, Behördenpost und andere Behalten-Arten sind nie wählbar. Fehlt der Schlüssel, sind alle wählbaren Arten erlaubt. |
| `zielordner` | Ordner für aussortierte Post, frei wählbar, Standard `Gefiltert`. Auch ein vorhandener Ordner geht, etwa `Zu prüfen (Löschen?)`. Nur auf oberster Ebene, Zeichen wie bei `themenordner`. Systemordner sind gesperrt. Jederzeit änderbar, solange nichts vorgemerkt ist (siehe unten). |
| `themenordner` | Liste der Ordner, in die behaltene Mails einsortiert werden dürfen (siehe „Themenordner“). Standard: leer, behaltene Mails bleiben liegen. Auch Unterordner als Pfad mit `/`, z. B. `Finanzen/Rechnungen`, höchstens 8 Ebenen. Je Ebene 1–64 Zeichen aus Buchstaben (auch Umlaute), Ziffern, Leerzeichen und `- _ & ? ! ( ) [ ] . , + '`, kein Punkt am Anfang, kein Leerzeichen am Rand. Systemordner sind auf oberster Ebene gesperrt, `Zugangsdaten` auf jeder. Höchstens 50, jeder nur einmal und immer in derselben Schreibweise, nicht zugleich aktueller oder früherer Zielordner und nicht darunter. |
| `themenordner_erweitern` | `ja`: Der Assistent darf mit `themenordner --aufnehmen` selbst neue Haupt- und Unterordner in die Liste aufnehmen. Standard: `nein`. |
| `testordner`, `fruehere_zielordner` | `testordner` trägt `einrichten` ein, wenn der Zielordner nach dem MOVE-Test wechselt; `zielordner --umziehen` entfernt ihn wieder. `fruehere_zielordner` ergänzt `einrichten` bei jedem Wechsel des Zielordners, mit oder ohne MOVE-Nachweis (höchstens 20). Beide nicht von Hand setzen. |

Beim Umstieg von einer Fassung mit fest eingetragenen Werten die bisherigen Werte genau so übernehmen. Der Kontowert fließt in die Bindung offener MOVE-Nachweise ein und muss deshalb unverändert bleiben.

## Einrichtung per Dialog

```sh
python3.12 -B icloud_mail.py einrichten --fragen          # Fragen als JSON, ohne Anmeldung
python3.12 -B icloud_mail.py einrichten --speichern A.json # Antworten prüfen und speichern
python3.12 -B icloud_mail.py einrichten --zeigen           # wirksame Einstellungen
python3.12 -B icloud_mail.py zugang --einlesen ZUGANG.zip  # hochgeladene Zugangsdatei übernehmen
python3.12 -B icloud_mail.py zielordner [--anlegen] [--umziehen]  # übernehmen, anlegen, Testmail mitnehmen
```

- `einrichten --fragen` liefert je Frage `schluessel`, `frage`, `typ`, `optionen`, `standard`, `aktuell` und gegebenenfalls `nur_wenn` und `aenderbar`.
- `einrichten --speichern` nimmt ein JSON-Objekt mit den beantworteten Schlüsseln. Bestehende Werte bleiben erhalten. Jeder Wert wird geprüft. Bei einem Fehler wird nichts geschrieben. Eine Liste ersetzt die bisherige ganz. Fallen dabei Themenordner weg, nennt das Programm sie.
- Den Zielordner ändert `einrichten` nur, wenn keine Vormerkung, Freigabe oder kein Transfer offen ist.
- **Wechsel nach dem MOVE-Test:** Der Nachweis bleibt an den Ordner gebunden, in dem die Testmail liegt. `einrichten` trägt ihn als `testordner` ein, den bisherigen Zielordner zusätzlich unter `fruehere_zielordner`. Es gibt keinen neuen Test und keine zweite Testmail.
- **Testmail mitnehmen:** `zielordner --umziehen` verschiebt die Testmail per UID MOVE in den aktuellen Zielordner (`--anlegen` legt ihn vorher an, falls er fehlt). Vorher prüft der Befehl lesend, dass die Testmail genau einmal im bisherigen Ordner liegt und im neuen noch fehlt. Dafür liest er neben der Suche die Köpfe aller Mails beider Ordner, denn ein nachhinkender Suchindex darf keine Kopie verbergen. Sonst stoppt er. Vor dem MOVE wird der Umzug in `MoveNachweis.json` vermerkt. Nach einem Abbruch prüft derselbe Befehl zuerst lesend, wo die Testmail liegt, und schließt ab oder verwirft den Umzug. Abgeschlossen wird nur, wenn die Testmail genau einmal und ohne `\Deleted` oder `\Flagged` im neuen Ordner liegt und im alten fehlt. Ein unklarer Stand stoppt. Bei einem offenen Umzug legt `--anlegen` keinen Ordner an. Bis zum Abschluss sind Verschieben und Einstellungsänderungen gesperrt. Danach wird der frühere Ordner für den Nachweis nicht mehr gebraucht.
- Solange die Testmail nicht umgezogen ist, muss ihr Ordner bestehen bleiben. Fehlt er oder ändert sich seine UIDVALIDITY, stoppt das Verschieben.
- **Bisheriger Zielordner umbenannt, gelöscht oder ersetzt:** `verbindung` zeigt die vorhandenen Ordner und endet mit Exit 1. Verschieben und Einsortieren bleiben gesperrt, `pruefen` und `lesen` gehen weiter. So geht es weiter:
  1. Den Nutzer fragen, welcher Ordner es werden soll, und ihn mit `einrichten --speichern` als `zielordner` eintragen. Offene Vormerkungen zum Aussortieren vorher mit `korrigieren` auf Behalten setzen. Steht der Ordner in `themenordner`, dort zuerst entfernen.
  2. `zielordner --umziehen`. Fehlt der Ordner der Testmail oder hat er eine andere Kennung, sucht der Befehl sie lesend in allen Ordnern. Das dauert bei großen Postfächern. Liegt sie genau einmal im neuen Zielordner, gilt der Nachweis dort weiter. Es wird keine Mail bewegt.
  3. Liegt sie in einem anderen Ordner, nennt der Befehl ihn. Der Nutzer legt sie in den Zielordner, dann den Befehl wiederholen. Bei mehreren Treffern stoppt er. Dann weiter mit `klaeren --anker` (siehe „Anker prüfen und erneuern“).
  4. Ist sie nirgends mehr da, geht nur ein neuer Test, nach dem Ja des Nutzers: `move-test --ersetzen --ausfuehren`. Er sucht vorher selbst noch einmal in allen Ordnern und hebt den alten Nachweis als `MoveNachweis.alt.json` auf. Solange der alte Ordner mit seiner Kennung besteht, lehnt er ab. Liegt noch eine Testmail im Papierkorb, lehnt er ebenfalls ab. In beiden Fällen hilft `klaeren --anker`.
- **Zurück auf 2026-12-30.29 oder älter:** Diese Fassungen erlauben im Zielordner nur Buchstaben, Ziffern, Leerzeichen, `-` und `_`. Enthält er oder ein früherer andere Zeichen, stoppt dort jeder Mailbefehl. Deshalb vor dem Zurücksetzen, noch mit der neuen Fassung und nach dem Ja des Nutzers:
  1. Mit `einrichten --speichern` einen Zielordner mit erlaubtem Namen eintragen, etwa `Gefiltert`.
  2. `zielordner --anlegen --umziehen` nimmt die Testmail mit.
  3. In `zustand/einstellungen.json` die Namen mit anderen Zeichen aus `fruehere_zielordner` streichen, Rechte 600 beibehalten. Das ist die einzige Ausnahme von „nicht von Hand setzen“. Die Mails bleiben in ihrem Ordner, `zurueckholen` erreicht ihn danach aber nicht mehr.
- Bereits aussortierte Mails bleiben im früheren Ordner. `einrichten` merkt ihn sich bei jedem Wechsel unter `fruehere_zielordner`, mit oder ohne MOVE-Nachweis. `zurueckholen --ordner NAME --uid N` holt sie von dort in die INBOX zurück, zugelassen sind dafür nur der aktuelle und frühere Zielordner, nie ein Systemordner. Für umgeräumte Mails gilt „Nachträglich umräumen“. Die Testmail selbst ist für `zurueckholen` gesperrt: an jeder Stelle, die der Nachweis kennt (auch während eines offenen Tests oder Umzugs), und an ihrem Inhalt, auch mit neuer UID. Dasselbe gilt für `retten` und für jede Testmail aus einem früheren Test, auch wenn `MoveNachweis.json` fehlt. Den nächsten Handgriff nennt dann `klaeren --anker`. Erkannt wird sie am Inhalt oder daran, dass `check@example.invalid` einer der Absender ist und dazu der Betreff `Muse MOVE test` enthält oder Betreff oder Message-ID eine Kennung aus 48 Zeichen (0–9, a–f) enthalten. Das gilt bei eindeutigem Betreff und eindeutiger Message-ID: Stehen sie mehrfach in der Mail, zählt jeweils nur die erste. Den Absender liest der Mailparser: Steht die Adresse nur im Anzeigenamen oder in einem Kommentar oder ist sie nur ähnlich, sperrt das `retten` und `zurueckholen` nicht. Ist die Absenderzeile so beschädigt, dass der Parser die Adresse nicht findet, kann eine veränderte Testmail unerkannt bleiben. `umraeumen` wendet zusätzlich unverändert die Regel aus Release 17 an: Beginnt der Betreff mit `Muse MOVE test`, hält es eine Mail auch dann fest, wenn `check@example.invalid` nur im Anzeigenamen oder als Teil einer ähnlichen Adresse steht. Eine Freigabe gilt nur für den Ordner, für den sie erstellt wurde.
- Die Abmelde-Überwachung schaut auch in frühere Zielordner.
- `zielordner` übernimmt einen vorhandenen Ordner und merkt sich seine UIDVALIDITY und seinen Namen auf dem Server in `zustand/Zielordner.json`. Fehlt er, legt ihn erst `--anlegen` an, mit IMAP CREATE und Kontrolle über die Ordnerliste. Systemordner und eine abweichende Groß- und Kleinschreibung sperren. Außer der Testmail bei `--umziehen` wird nie eine Mail bewegt.
- `verschieben` legt nie einen Ordner an. Fehlt der Zielordner (umbenannt, gelöscht) oder hat er eine andere UIDVALIDITY als gemerkt (gelöscht und neu angelegt), stoppt es, ohne etwas zu bewegen. Die Kennung wird vor jeder einzelnen Mail, per STATUS unmittelbar vor dem MOVE und im COPYUID erneut geprüft. Ein Restfenster von Sekundenbruchteilen bis zur Ausführung beim Server lässt sich mit IMAP nicht schließen; COPYUID deckt es auf. Ändert sie sich mitten im Lauf, bleibt der betroffene Transfer als unklar stehen und nichts Weiteres wird verschoben. Nach Prüfung bestätigt `zielordner` den Ordner neu.
- **`… ist jetzt ein anderer Ordner als der bestätigte. Er sieht nur gleich aus …`:** Der bestätigte Ordner wurde umbenannt oder entfernt, und ein anderer heißt jetzt scheinbar genauso. Nichts wurde verschoben. Der Nutzer prüft in Mail, welcher Ordner gemeint ist. Nach seinem Ja `zielordner`, bei einem Themenordner `themenordner --bestaetigen NAME`. Nach dem Update von Release 15 trägt der erste Lauf den Servernamen nach, erst danach greift diese Prüfung.
- **Frühere Spamordner:** `verschieben` und `sortieren` bewegen nur aus INBOX und dem aktuellen Spamordner. Liegt eine vorgemerkte Mail in einem anderen Ordner, etwa weil der Spamordner gewechselt hat, bleibt sie dort. Der Lauf meldet sie einmal mit `liegt weder im Posteingang noch im aktuellen Spamordner und bleibt dort`, hebt die Vormerkung auf und macht mit den übrigen weiter. Die Vorschau von `verschieben` und `sortieren` zählt solche Mails nicht mit und nennt nur ihre Zahl. Sie meldet sich nicht an und richtet sich nach dem Spamordner beim letzten `pruefen`. Ist er dort nicht vermerkt, zeigt sie alles. Wurde `UidIndex.json` aus einer Sicherung zurückgespielt, zuerst `pruefen`: Nennt sie noch einen früheren Spamordner, zählt die Vorschau sonst eine Mail als liegen bleibend, die `--ausfuehren` bewegt. Eine schon begonnene Bewegung zeigt sie immer. Beim Ausführen von `verschieben` belegt eine solche Mail noch einen der 20 Plätze, dann folgt eine andere erst im nächsten Lauf. `korrigieren` merkt eine solche Mail nicht vor und sagt `Nicht vorgemerkt`. Bei Bedarf verschiebt sie der Nutzer in Mail.
- `Der Quellordner einer begonnenen Bewegung ist weder INBOX noch der aktuelle Spamordner …`: Nichts verschoben. Erst `klaeren`, dann den Befehl wiederholen.
- Eine Mail wird nur mit einer Art vorgemerkt, die `aussortieren` erlaubt. Wird die Liste später verkleinert, bleiben bereits vorgemerkte Mails dieser Art liegen.

## Themenordner für behaltene Mails

Der Assistent wählt den Ordner für jede behaltene Mail nach ihrem Inhalt und nennt ihn als `zielordner`. Das Programm kennt dafür keine Stichwort-, Absender- oder Betreffregeln und lernt keine Zuordnungen. Es prüft nur, ob der Ordner in `themenordner` steht, und bewegt die Mail sicher. Im Zweifel keinen Ordner nennen, dann bleibt die Mail liegen.

`immer_behalten` schützt weiter vor dem Aussortieren, sperrt das Einsortieren aber nicht. Soll Post bestimmter Absender im Posteingang bleiben, gehört das in den Auftrag des Assistenten: Er nennt dann keinen `zielordner`.

```sh
python3.12 -B icloud_mail.py themenordner                     # erlaubte Ordner und ihr Stand, nur lesend
python3.12 -B icloud_mail.py sortieren                        # Vorschau, ohne Anmeldung
python3.12 -B icloud_mail.py sortieren --ausfuehren           # vorgemerkte Mails einsortieren
python3.12 -B icloud_mail.py vormerken --datei V.json         # für schon behaltene Mails nachtragen
python3.12 -B icloud_mail.py themenordner --aufnehmen NAME    # neuen Ordner in die Liste aufnehmen, nur mit themenordner_erweitern: ja
python3.12 -B icloud_mail.py themenordner --bestaetigen NAME  # ersetzten oder entfernten Ordner nach dem Ja des Nutzers bestätigen
```

Entscheidung mit Themenordner:

```json
[{"instanz_id": "…", "sha256": "…", "entscheidung": "behalten", "art": "rechnung", "grund": "…", "zielordner": "Rechnungen"}]
```

- **Reihenfolge im Lauf:** `pruefen`, `lesen`, `entscheiden`, `verschieben`, Anhänge ablegen und mit `anhang-fertig` abschließen, erst dann `sortieren`. Mails mit offenen Anhängen lässt `sortieren` liegen.
- `zielordner` ist nur bei `behalten` erlaubt. Ein Ordner außerhalb der Liste oder ein `zielordner` bei `aussortieren` lehnt diese Entscheidung ganz ab (Exit 1), die übrigen der Datei gelten. Fehlt das Feld bei einer erneuten Entscheidung, bleibt eine frühere Vormerkung. `null` hebt sie auf.
- `vormerken` nimmt eine Liste aus `instanz_id` (aus `Verlauf.json`) und `zielordner`. `null` hebt die Vormerkung auf. Stimmt ein Eintrag nicht, wird nichts übernommen.
- Die Einstellung `sortieren` gilt auch hier. `aus`: kein Einsortieren. `vorschlagen`: nur einzeln mit `sortieren --nur-instanz ID --ausfuehren` nach Freigabe. `automatisch`: im Lauf.
- **Anlegen:** Fehlt ein Ordner aus der Liste, legt ihn `sortieren --ausfuehren` beim ersten Gebrauch an, Unterordner samt Oberordnern. Das geschieht vor der ersten Bewegung. Scheitert es, wird nichts bewegt, und der nächste Lauf legt nur an, was noch fehlt. Die Vorschau meldet sich nicht an und nennt deshalb nur die noch nicht benutzten Ordner. UIDVALIDITY und Name auf dem Server stehen danach in `zustand/ThemenKennungen.json`.
- **Benutzter Ordner fehlt oder wurde ersetzt:** Der Lauf stoppt, ohne etwas anzulegen oder zu bewegen, auch wenn nur ein Oberordner betroffen ist. Den Nutzer fragen:
  - Liegt der Ordner jetzt woanders, in `themenordner` den alten Namen durch den neuen Pfad ersetzen und offene Vormerkungen mit `vormerken` umstellen. Hier nicht `--bestaetigen` verwenden, sonst entsteht der alte Ordner ein zweites Mal.
  - Soll er neu entstehen oder wurde er bewusst ersetzt, `themenordner --bestaetigen NAME`.
- **Liste erweitern:** `themenordner --aufnehmen NAME` ergänzt genau einen Eintrag, ohne Anmeldung, und ändert sonst nichts. Vorher mit `themenordner` nachsehen, ob ein vorhandener Ordner passt. Den Namen wählt der Assistent, nie eine Mail. Neue Ordner dem Nutzer nennen. Einträge entfernen und Ordner umbenennen oder löschen bleibt beim Nutzer.
- **Namen in Befehlen** in einfache Anführungszeichen setzen, etwa `'Finanzen/Rechnungen (privat)'`. Die Shell deutet `?`, `!`, `&` und Klammern sonst selbst. Enthält der Name einen Apostroph, doppelte verwenden.
- Mails mit `\Flagged` oder `\Deleted` bleiben liegen und werden beim nächsten Lauf erneut geprüft. Auffällige Mails dürfen einsortiert werden, ihre Anhänge bleiben gesperrt. Nicht lesbare Mails (`nicht_lesbar`) bleiben liegen.
- **Höchstgrenze:** `verschieben`, `sortieren` und `umraeumen` bewegen zusammen höchstens 20 Mails je Lauf. Ein Lauf beginnt mit `pruefen` (`zustand/Lauf.json`). Weitere Aufrufe ohne neues `pruefen` zählen weiter. Gezählt wird jede Mail vor dem Senden, eine abgebrochene Bewegung zählt also mit. Legt das Programm eine Mail zurück, weil während der Bewegung eine Fahne gesetzt wurde, zählt dieser Rückweg nicht extra. Lässt sich der Zähler nicht speichern, endet der Lauf vor dem Senden. Bei `verschieben` und `sortieren` bleibt die Mail vorgemerkt. Bei `umraeumen` ist die Freigabe dann verbraucht, und eine neue Vorschau ist nötig.
- **Nach einem Abbruch** klärt `sortieren --ausfuehren` den begonnenen Transfer zuerst und nur lesend. Liegt die Mail nur noch im Themenordner, gilt sie als einsortiert. Liegt sie nur in der Quelle, fand der MOVE nicht statt und sie bleibt vorgemerkt. Alles andere bleibt `in_arbeit`, sperrt auch `verschieben` und wird mit `klaeren` abgeschlossen (siehe „Nach einem Abbruch“). Kein MOVE wird blind wiederholt.
- Im Verlauf stehen `zielordner`, `sortierung` (`offen`, `in_arbeit`, `einsortiert`, `zurueckgelegt`, `nicht_gefunden`) und nach dem Einsortieren `ziel_ordner`, `ziel_ordner_server` (Name auf dem Server), `ziel_uidvalidity` und `ziel_uid`. `zurueckholen` gilt für aussortierte und für umgeräumte Post, nicht für einsortierte. Eine falsch einsortierte Mail legt `umraeumen` in den richtigen Ordner.

### Unterordner

Ein Pfad wie `Finanzen/Rechnungen` in `themenordner` erlaubt genau diesen Unterordner, nicht den Oberordner und nichts darunter. Beide lassen sich zusätzlich eintragen. In `zielordner` steht derselbe Pfad, Zeichen für Zeichen.

- **Trennzeichen:** In Einstellungen und Entscheidungen immer `/`. Welches Zeichen das Postfach verwendet, liest das Programm aus der Ordnerliste des Servers und setzt den Pfad damit um. Kennt der Server keine Unterordner oder nennt er verschiedene Trennzeichen, stoppen Pfade mit einer Meldung.
- **Name mit Trennzeichen:** Enthält ein Ordnername selbst das Trennzeichen, wird er nicht unterstützt und gemeldet. Das gilt auch für Ordner auf oberster Ebene. Ein Ordner, der nur so aussieht wie der eingestellte, etwa durch einen fehlerhaft kodierten Namen, ist nie Ziel.
- **Kennung:** Gemerkt wird die UIDVALIDITY je vollständigem Pfad. `Finanzen/Belege` und `Reisen/Belege` sind getrennt.
- **Schutz:** Ordner unter einem Systemordner, reine Behälter ohne Mails und `Zugangsdaten` auf jeder Ebene sind nie Ziel. Für `verschieben` und `sortieren` sind Themenordner und ihre Unterordner nie Quelle, für `umraeumen` schon.
- **Übersicht:** `themenordner` zeigt je Ordner `vorhanden`, `in Ordnung`, `ERSETZT`, `fehlt` (mit den Oberordnern, die auch angelegt würden), `FEHLT` (er oder ein Ordner darüber oder darunter war schon in Gebrauch) oder `NICHT NUTZBAR` mit Grund. Bei `NICHT NUTZBAR` endet der Befehl mit Exit 1.
- **Vor einem Zurücksetzen** auf Mail 2026-12-30.28 oder älter die Pfade aus `themenordner` entfernen. Vor einem Zurücksetzen auf 2026-12-30.29 die Themenordner mit `? ! ( ) [ ] . , + '` entfernen. Ältere Fassungen lehnen die Einstellungen sonst ab, bis `einrichten --speichern` sie ohne diese Einträge neu schreibt. Für den Zielordner gilt der eigene Ablauf unter „Zurück auf 2026-12-30.29“.

## Nachträglich umräumen

`umraeumen` legt Mails, die schon in einem Ordner liegen, in einen anderen: falsch einsortierte, ältere aus der Zeit vor dem Programm und auf Wunsch auch gesendete. Den Zielordner nennt der Nutzer. Der Befehl legt keinen Ordner an.

1. UIDs mit `suchen --ordner O` heraussuchen. Mehrere Mails als JSON-Liste speichern, je Mail genau `ordner` und `uid`:

   ```json
   [{"ordner": "Haus", "uid": 20}, {"ordner": "Finanzen/Rechnungen", "uid": 7}]
   ```

2. Vorschau erzeugen. Sie liest nur und zeigt je Mail Ordner, Absender, Betreff und bei Bedarf, warum sie liegen bleibt:

   ```bash
   python3.12 -B icloud_mail.py umraeumen --datei liste.json --ziel Reisen
   python3.12 -B icloud_mail.py umraeumen --ordner Haus --uid 20 --ziel Reisen   # nur eine Mail
   ```

3. Die Vorschau dem Nutzer zeigen. Nur nach seinem Ja zu genau dieser Vorschau ausführen:

   ```bash
   python3.12 -B icloud_mail.py umraeumen --ausfuehren --freigabe ID
   ```

Muse führt `--ausfuehren` nie von selbst aus. Der Befehl gehört in keinen Zeitplan. Möchte der Nutzer doch nicht, `freigabe-verwerfen --freigabe ID`.

**Regeln**

- **Quelle** ist jeder Ordner, auch Posteingang, Zielordner und Themenordner. Ausgenommen sind Papierkorb, Spam (dafür gibt es `retten`), Entwürfe, Sammelansichten und `Zugangsdaten`, jeweils mit Unterordnern.
- **Ziel** ist jeder vorhandene Ordner außer Posteingang, Systemordnern samt Unterordnern und `Zugangsdaten`. Auch der Ordner „Gesendet“ ist kein Ziel. Ist das Ziel der Zielordner oder ein Themenordner, gelten die gemerkten Kennungen wie bei `verschieben` und `sortieren`.
- **Gesendete Mails** nur mit `--gesendete`. Der Schalter gilt für die ganze Auswahl.
- **Schutzregel:** In den Zielordner und in frühere Zielordner kommen nur Mails mit unauffälliger Echtheit und nie Absender aus `immer_behalten`. Ausgenommen sind Mails aus dem Ordner, den der Server als „Gesendet“ kennzeichnet, zusammen mit `--gesendete`. Heißt ein Ordner nur so, gilt die Regel. Andere Ordner brauchen keine Echtheitsprüfung.
- **Liegen bleiben** Mails mit Fahne, nicht lesbare Mails, Mails mit offener Vormerkung oder offenen Anhängen, jede Testmail, Mails nach einem verlorenen Versuch (24 Stunden) und Mails, deren gleicher Inhalt schon im Ziel liegt oder bei denen sich das nicht sicher feststellen lässt. Enthält der Quellordner eine als gelöscht markierte Mail, bleibt alles aus diesem Ordner liegen.
- **Freigabe:** Sie gilt für genau die gezeigten Mails und nur einmal. Sie ist verbraucht, bevor die erste Mail bewegt wird. Bleibt etwas übrig, ist eine neue Vorschau nötig. Eine neue Vorschau ersetzt eine ältere, die eine der Mails auch nennt.
- **Höchstgrenze:** 20 Bewegungen seit dem letzten `pruefen`, zusammen mit `verschieben` und `sortieren`. Eine abgebrochene Bewegung zählt mit. Ist sie schon vorher erreicht, bleibt die Freigabe gültig.
- **`sortieren: aus`** sperrt die Ausführung, die Vorschau geht. Bei `vorschlagen` und `automatisch` genügt die Freigabe.
- **Exit 0** heißt, dass jede bearbeitete Mail angekommen ist. Das gilt auch, wenn der Lauf an der Höchstgrenze oder an der Gesamtfrist endet. Dann nennt die Ausgabe, wie viele Mails nicht mehr bearbeitet wurden. **Exit 1** heißt, dass eine Mail liegen blieb oder ungeklärt ist oder dass der Lauf mit einer Meldung stoppte.

**Zurückholen:** `zurueckholen --ordner O --uid N` erkennt eine umgeräumte Mail und legt sie in den Ordner, aus dem sie kam, auch nach „Gesendet“. Die Vorschau nennt ihn. Eine Fahne stört dabei nicht.

- Nach mehrmaligem Umräumen geht es Schritt für Schritt zurück: Haus → Reisen → Archiv 2026 kommt zuerst nach Reisen, beim nächsten Mal nach Haus. Jeder Schritt braucht eine eigene Vorschau und Freigabe.
- Am Ende gilt der Stand von vor dem Umräumen wieder. Eine noch nie entschiedene Mail aus dem Posteingang nennt `pruefen` dann wieder als neu.
- Kam die Mail aus dem Zielordner, gilt auf dem Rückweg die Schutzregel. Eine auffällige Mail kommt dorthin nicht zurück, auch keine gesendete, die über den Zielordner weitergeräumt wurde.
- Rückholungen zählen nicht zur Höchstgrenze.

**Pause nach einem verlorenen Versuch:** Bricht die Verbindung mitten im Umräumen oder Zurückholen ab und meldet `klaeren` danach „Mail wurde nicht bewegt“, könnte der Server den Auftrag trotzdem noch nachholen. Deshalb bewegt das Programm genau diese Mail 24 Stunden lang mit keinem Befehl, auch nicht mit `verschieben` und `sortieren`. Eine Vormerkung bleibt dabei erhalten. Das gilt auch für Mails mit genau gleichem Inhalt. Alle übrigen laufen weiter, und in Mail kann der Nutzer die Mail jederzeit selbst verschieben. Holt der Server den Auftrag nach, verbucht ihn der nächste Lauf von `pruefen`, `klaeren`, `umraeumen` oder `zurueckholen`. Das muss innerhalb der 24 Stunden geschehen, und beide Ordner müssen dabei lesbar sein. Sonst gilt die Bewegung als von Hand gemacht: `zurueckholen` kennt den Rückweg dann nicht, und im Posteingang nennt `pruefen` die Mail als neu. Nach „Mail wurde nicht bewegt“ deshalb am selben Tag noch einmal `klaeren` ausführen.

**Bekannte Grenzen:** Alle setzen einen verlorenen Versuch voraus und sind selten. Eine Mail geht dabei nicht verloren.

- Gibt es eine zweite Mail mit genau gleichem Inhalt und verschiebt der Nutzer in den 24 Stunden beide von Hand, kann das Programm sie verwechseln und der zweiten den Rückweg der ersten geben. Vor der Freigabe von `zurueckholen` den genannten Ordner prüfen.
- Hat vorher schon `verschieben` oder `sortieren` dieselbe Mail in denselben Ordner legen wollen und ging auch das verloren, nennt der Verlauf womöglich den falschen Befehl. Der genannte Ort stimmt.
- Eine zurückgestellte Mail belegt einen Platz in `pruefen --max N`. Bei sehr kleinem N kann andere neue Post deshalb warten. Dann `klaeren` ausführen oder N weglassen.

| Meldung | Bedeutung und Handgriff |
| --- | --- |
| `umraeumen legt keinen Ordner an …` | Nichts geändert. Der Nutzer legt den Ordner in Mail an, oder ein vorhandener wird genannt. |
| `… ist kein Ziel für umraeumen …`, `… ist keine Quelle für umraeumen …` | Nichts geändert. Einen anderen Ordner wählen. |
| `Der Zielordner … fehlt oder heißt … jetzt anders`, `… wurde seit der Vorschau ersetzt` | Nichts verschoben. Der Nutzer prüft den Ordner, danach neue Vorschau. |
| `Themenordner … wurde ersetzt`, `… mit zielordner bestätigen` | Nichts verschoben. Der Nutzer prüft den Ordner. Nach seinem Ja `themenordner --bestaetigen NAME` oder `zielordner`. |
| `bleibt liegen: …` | Diese Mail wurde nicht bewegt, der Grund steht dahinter. Dem Nutzer nennen. |
| `Freigabe … gibt es für umraeumen nicht, oder sie wurde schon verwendet` | Nichts verschoben. Neue Vorschau. |
| `Höchstgrenze …`, `Gesamtfrist erreicht`, `… Mail(s) nicht mehr bearbeitet` | Der Rest liegt unverändert. Bei der Höchstgrenze zuerst `pruefen`, dann neue Vorschau, wenn die Freigabe verbraucht ist. |
| `Transfer unklar …`, `Eine frühere Bewegung ist ungeklärt …` | Keine weitere Mail wurde bewegt. `klaeren` aufrufen (siehe „Nach einem Abbruch“). |
| `… ein früherer Versuch kam nicht an … Wieder möglich ab …` | Siehe „Pause nach einem verlorenen Versuch“. Dem Nutzer den Zeitpunkt nennen. Eilt es, verschiebt er die Mail selbst in Mail. |
| `ZURÜCKGESTELLT: Rückkehr in den Posteingang noch ungeklärt …` (`pruefen`) | Diese Mail nicht entscheiden, sie ist vermutlich schon entschieden. `klaeren` aufrufen, dann `pruefen` wiederholen. Steht sie weiter da, ist ihr früherer Ordner gerade nicht lesbar, oder im Posteingang liegen mehrere gleiche Mails. Hat `klaeren` den Vorgang abgeschlossen, endet das Zurückstellen spätestens 24 Stunden danach, und `pruefen` nennt die Mail als neu. Nach `retten` oder `zurueckholen` in den Posteingang sind es höchstens sieben Tage, und nur solange der frühere Ordner oder die Mail nicht lesbar ist. Die sieben Tage beginnen, wenn das Programm den Versuch als nicht ausgeführt verbucht, in der Regel also mit `klaeren` und nicht schon mit dem Abbruch. Ein noch offener Vorgang endet nicht von allein. |
| `… wurde verspätet ausgeführt und ist jetzt verbucht` | Der Server hat eine als nicht ausgeführt geklärte Bewegung nachgeholt. Dem Nutzer berichten, nichts wiederholen. |
| `… wurde zurückgelegt und ist jetzt verbucht` | Die Mail liegt wieder im Ausgangsordner, der Verlauf stimmt. Nichts zu tun. |
| `ALARM: Quellordner nach MOVE unerwartet verändert …` | Die genannte Mail ist angekommen, im Quellordner fehlt aber noch eine andere. Wörtlich an den Nutzer melden. |
| `Der Herkunftsordner … fehlt …`, `… wurde ersetzt` | Nichts verschoben. Mit `umraeumen` in einen anderen Ordner legen. |

**Zurück auf 2027-01-01.33 (Release 18):** Ohne Vorarbeit möglich. Die neuen Einstellungen bleiben stehen, wirken dort aber nicht, und Ablagen in iCloud Drive gelten weiter als erledigt. Bei `ablageziel: icloud` dort keine Anhänge bearbeiten: Release 18 kennt nur Dropbox, und `anhaenge --bestand` würde eine Ablage in iCloud Drive wieder öffnen. Ein Eintrag in `dropbox_ausschluss` in einem Stück (`[["archiv/sicherungen"]]`) wirkt dort nicht, nur die getrennte Schreibweise.

**Zurück auf 2026-12-31.32 (Release 17):** Ohne Vorarbeit möglich, alle Zustandsdateien bleiben lesbar. Dort stoppt `pruefen` wieder, solange sich nach einer abgebrochenen Rettung oder Rückholung der frühere Ordner nicht öffnen lässt. `retten` und `zurueckholen` schützen dort nur die Testmail des Nachweises.

**Zurück auf 2026-12-31.31 (Release 16):** Dort gibt es `umraeumen` nicht, und `zurueckholen` bringt umgeräumte Mails nicht an ihren Herkunftsort. Deshalb vor dem Zurücksetzen immer `klaeren` ausführen, bis nichts mehr offen ist, und zurückholen, was zurück soll. **Meldete `klaeren` dabei „Mail wurde nicht bewegt“, danach 24 Stunden warten.** Release 16 kennt die Pause nicht und könnte dieselbe Mail sofort noch einmal bewegen. Kommt dann einer der Aufträge verspätet an, ordnet die neue Fassung ihn später womöglich falsch zu und sortiert eine zurückgeholte Mail erneut aus. Kehrt eine Mail unter Release 16 verspätet in den Posteingang zurück, erscheint sie dort als neu. Wird sie neu entschieden, gilt diese Entscheidung, im Verlauf bleibt ein veralteter Eintrag stehen. Nur mit dem Update-Programm zurücksetzen, nie Programmdateien von Hand austauschen: Es stoppt, solange eine Umräumung offen ist. Die Mails selbst bleiben, wo sie sind. Von allein bewegt Release 16 sie nicht. Liegt eine umgeräumte Mail im Zielordner oder in einem früheren Zielordner, legt `zurueckholen` sie dort nach eigener Vorschau und Freigabe in den Posteingang, nicht an ihren Herkunftsort. Eine offene Vorschau stört nicht.

Wurde Release 16 trotzdem mit einer offenen Umräumung eingesetzt, bewegt es die umgeräumte Mail nicht, und Updates sind gesperrt. `verschieben` und `sortieren` sperrt es aber **nicht**, sie bewegen andere vorgemerkte Mails weiter. Dann so vorgehen:

1. In Release 16 `verschieben` und `sortieren` nicht ausführen.
2. Nach Rückfrage beim Nutzer die Umräumung dort mit `klaeren --vorgang ID --als erledigt` abschließen. Damit ist das Update wieder frei.
3. Die neue Fassung installieren und `klaeren` ausführen. Sie stellt den Verlauf richtig.

## Offline aktualisieren

Das Paket braucht Python 3.12 oder 3.13 mit Zeitzonendaten für Europe/Berlin. Die Programme, Headerbeispiele, Tests und Betriebsanleitung gemeinsam aktualisieren. Den privaten Zustand einschließlich der Einstellungen und Journale erhalten.

Updates übernimmt `update/muse_update.py` (siehe `update/BETRIEB.md`). Es fragt vor dem Ersetzen `update-bereit`. Der Befehl liest nur, meldet sich nicht an und legt nichts an. Er sperrt bei einem Transfer oder einer Freigabe in Arbeit oder ungeklärt, bei einer nicht abgeschlossenen MOVE-Probe, bei einem offenen Testmail-Umzug und bei unvollständig gespeicherten Lernregeln (`LernAuftrag.json`, das nächste `entscheiden` holt sie nach). Offene Vormerkungen sperren nicht. Die Laufsperre hält dabei das Update-Programm.

Seit .17 gehören Prüfliste und Vormerkung zum jeweiligen Konto, seit .22 auch der UID-Index, seit .24 auch Anhänge, offene Transfers, Abmeldeklärungen und die Übersichten. Für jedes Konto einen eigenen Zustandsordner verwenden. Einen offenen Transfer schließt nur das Konto ab, das ihn begonnen hat. Bis dahin stoppt `verschieben`. Denselben Anhang bearbeitet im selben Zustand nur ein Konto, auch bei alten Journaleinträgen ohne Kontokennung. Nach einem Kontowechsel im selben Zustandsordner gilt der Index des anderen Kontos nicht. Alte Prüflisten mit `pruefen` neu erzeugen. Vor einer alten offenen Vormerkung ohne Kontobindung Konto und Mail frisch prüfen und die Entscheidung mit `korrigieren` ausdrücklich bestätigen oder auf Behalten setzen. Keine Transfernachweise umschreiben. Offene Rettungen oder Rückholungen in Arbeit und laufende Sortiertransfers sperren sich gegenseitig. `retten` schützt die Testmail auch in Junk.

## Zugang

Ein nicht leeres `ICLOUD_APP_PASSWORT` hat für die Anmeldung Vorrang. Dann bleibt die Datei auch beim Kontovorschlag ungelesen. Der ausdrückliche Import schreibt sie trotzdem. `verbindung` nennt die Zugangsart. Bei fehlgeschlagener Klartextumstellung den Hinweis auf stderr beachten.

Der Upload liegt außerhalb von `zustand/`. Er enthält eine JSON-Datei oder eine ZIP mit genau einer JSON-Datei. Mac-Beidateien (`__MACOSX/._*` und `.DS_Store`) zählen nicht mit. Die Datei enthält `apple_id` und `app_kennwort`. Ein eigenes `app_kennwort_mail` hat Vorrang. Erlaubt sind 16 bis 19 Buchstaben aus dem ASCII-Alphabet, Ziffern oder Bindestriche nach Entfernen von Leerraum. Die Adresse darf höchstens 254 Zeichen lang sein und kein Passwort der Datei enthalten. Beim Import erscheint nur ihr erstes Zeichen und bei Apple-Adressen die Domain. Das Passwort wird nie ausgegeben.

`zustand/zugang.json` muss beim Lesen eine eigene reguläre Datei ohne weitere Links sein (höchstens 4 KiB, Rechte 600). Upload, Zustandsordner und Zugangsdatei dürfen keine Symlinks sein. Nur das Passwort wird verschlüsselt. Den Schlüssel getrennt in `~/.config/icloud-muse-bridge/schluessel` halten oder mit `ICLOUD_MUSE_SCHLUESSEL` außerhalb des gesamten Zustandsordners festlegen. Der Schlüssel braucht 32 Byte und Rechte 600. Der direkte Schlüsselordner muss dem Nutzer gehören und darf kein Symlink sein. Offene Ordnerrechte werden auf 700 gesetzt. Bei Schlüsselverlust den Zugang neu importieren.

Beim Laden des Passworts stellt das Programm Klartext und Verfahren `/1` nach Möglichkeit auf `/2` um. Es wartet wie beim Import höchstens zehn Sekunden auf die Sperre und ersetzt nur die unveränderte Datei. Scheitert das Schreiben, kann der Lauf mit dem gelesenen Passwort weitergehen. Eine gespeicherte Adresse mit Passwort wird geleert. Mail verwendet das separat eingestellte Konto. Format 2 verlangt eindeutige Felder, kanonisches Base64 und eine gültige Prüfsumme über Nonce, Adresse und Geheimtext. Die Vorversion .16 versteht `/2` bereits.

```sh
python3.12 -B icloud_mail.py --version
python3.12 -B icloud_mail.py --aenderungen
python3.12 -B icloud_mail.py --vorab
python3.12 -B -m unittest -q
```

Die sechs Offline-Beispiele bilden zwei Relay-Zustellungen und eine Direktzustellung mit synthetischen Werten nach. Die Gegenproben mit fremdem Hop, nicht eindeutiger Signatur und widersprüchlichem Ergebnis müssen gesperrt bleiben. Bei direkter Zustellung darf SPF seit 2026-12-17.10 auch für eine Bounce-Subdomain oder einen Weiterleiter (SRS) bestehen, aber nur, wenn DKIM exakt für die From-Domain besteht. Die Tests stehen in `test_icloud_mail.py` und `test_icloud_realistisch.py`. Alle müssen mit OK enden, keiner darf fehlschlagen oder übersprungen werden. Die Anzahl nennt `unittest` selbst. Der zweite Satz nutzt einen IMAP-Nachbau, der Flags beim MOVE erhält, `\Recent` kennt, COPYUID auch doppelt liefert und wie iCloud bei null Treffern keine SEARCH-Zeile sendet. Unter Linux kann `python3` verwendet werden, wenn es Version 3.12 ist.

Vor einer neuen Probe prüft das Programm zusätzlich den UID-Bestand gegen EXISTS und liest Absender und Betreff aller Mails in Gruppen von bis zu 200 per BODY.PEEK. Das kann bei großen Postfächern dauern. Es vergleicht Ordnerliste, Ordnerkennungen und UIDs noch einmal. Proben derselben Programmdatei sperren einander vor dem APPEND auch mit verschiedenen Zustandsordnern. Nur eine Installation pro Konto verwenden. Unabhängige Installationen teilen keine Sperre. IMAP bietet keine gemeinsame Transaktion für Suche und APPEND.

## Bereits angelegte Testmail prüfen

Liegt `MoveNachweis.json` aus 2026-12-17.1 mit `vor_hinweg` vor, das Journal im ursprünglichen Zustand belassen. `verbindung` hält MOVE bei offenem Nachweis absichtlich gesperrt. Keine neue Probe starten. Ein laufender Transfer oder eine offene Freigabe mit Status `in_arbeit` blockiert auch die Wiederaufnahme.

1. Im bestehenden Arbeitsordner mit demselben Konto und Zustandsverzeichnis einmal `python3.12 -B icloud_mail.py move-test --fortsetzen` ausführen. Der Befehl meldet sich an und prüft lesend. Er ändert weder die Mail noch das Journal. Nur bei Exit 0 und „Wiederaufnahme geprüft“ ist der folgende Schritt möglich. „MOVE-Test bereits bestätigt“ bedeutet, dass es nichts fortzusetzen gibt. Die Zeile „Suchsperre gegen zweite Testmail“ dem Nutzer wörtlich melden. „wirksam“ heißt, dass iCloud die Testmail über Absender und Betreff findet. „NICHT belegt“ sperrt die Wiederaufnahme nicht, aber vor einer späteren neuen Probe muss die Suche geklärt werden.
2. Vor dem Schreiben das **gesonderte Ja** des Nutzers zur vorhandenen synthetischen Testmail einholen. Den Nutzer bitten, Mail auf Mac, iPhone und iPad für die Dauer des Tests zu schließen oder offline zu schalten. Ein anderer Client kann die Testmail sonst zwischen Hin- und Rückweg verändern oder verschieben, und der Test bleibt unvollständig stehen. Nur bei unverändertem Nachweis einmal `python3.12 -B icloud_mail.py move-test --fortsetzen --ausfuehren` starten. Der Befehl prüft alles erneut, bewegt ausschließlich die Testmail nach INBOX und zurück und aktualisiert das Journal. Beide Varianten von `--fortsetzen` schließen ein neues APPEND aus.
3. Erst nach „MOVE bestätigt“ einmal `python3.12 -B icloud_mail.py verbindung` aufrufen. Bei jeder Unklarheit stoppen und den Stand erhalten. Keine Wiederholung, keine Löschung und keine manuelle Änderung des Nachweises. Die Freigabe der Probe umfasst keine echten Mails und keine Zeitpläne.

Die Wiederaufnahme prüft die gespeicherte APPEND-UID, die UIDVALIDITY beider Ordner und die vollständige synthetische Vorlage samt SHA-256. Die vollständige Message-ID der Testmail (`<Kennung@example.invalid>`) muss genau an dieser UID im Testordner vorliegen und in der INBOX fehlen. Der ältere Stand `vor_hinweg` ist nur mit genau einem zusätzlichen CRLF fortsetzbar. Nur dann scheiterte die frühere Hash-Prüfung zwangsläufig vor dem ersten MOVE. Bei der neuen Phase `append_bestaetigt` sind die unveränderte Vorlage und dieselbe Vorlage mit einem zusätzlichen CRLF erlaubt.

`sha256` bezeichnet die ursprünglich gesendete Vorlage. Vor dem ersten MOVE wird `server_sha256` über alle gespeicherten Bytes gesichert. Für Hin- und Rückweg gilt dieser Hash unverändert. Schon ein einziges zusätzliches oder fehlendes Byte beim MOVE stoppt den Test. Jede Bewegung erfordert stabile Flags und bei CONDSTORE eine stabile MODSEQ vor dem Senden, ein passendes COPYUID, die verschwundene Quell-UID und die unveränderten Daten am Ziel. `\Recent` hängt von der Sitzung ab und zählt nicht als Änderung. Meldet der Server dasselbe COPYUID mehrfach, etwa untagged und im abschließenden OK, gilt es als eine Angabe. Abweichende Angaben sperren weiterhin. Sendet iCloud bei einer Suche ohne Treffer keine SEARCH-Zeile, gilt das als leeres Ergebnis. Zusätzliche oder doppelte UIDs, mehrere Antwortzeilen und ESEARCH-Antworten sperren weiterhin. Auch lesende Suchen (`pruefen`, `suchen`, `abmeldungen`) stoppen bei einer ESEARCH-Antwort, statt ein leeres Ergebnis zu melden. Nach jedem Test-MOVE muss die alte UID in der Quelle sowohl bei UID SEARCH als auch bei UID FETCH fehlen.

## Einrichtung ohne offenen MOVE-Nachweis

`verbindung` prüft Anmeldung, Ordner und MOVE-Status per CAPABILITY, LIST, EXAMINE und UID SEARCH. Dieser Lesetest kann Schreibrechte nur abschätzen. Ein fehlender Filterordner muss vor dem Selbsttest eingerichtet sein. Es gibt keine automatische Probe. **Ein Servername in der Begrüßung schaltet keine Verschiebung frei.**

1. Wenn der Server MOVE nach dem Login bewirbt und kein ungeklärter Test vorliegt, genügt diese Angabe. Jeder tatsächliche Transfer braucht weiterhin ein eindeutiges COPYUID und die richtige Nachricht am Ziel.
2. Meldet der Server MOVE nicht, zeigt `python3.12 -B icloud_mail.py move-test` nur die geplante Aktion an. Der Aufruf meldet sich nicht an. In einem Muse-Chat vor einer echten Probe eine **gesonderte Zustimmung** einholen.
3. Nur mit dieser Zustimmung einmal `python3.12 -B icloud_mail.py move-test --ausfuehren` starten. Vor dem APPEND sucht der Befehl lesend in allen Ordnern nach Absender `check@example.invalid` und Betreff „Muse MOVE test“. Jeder Treffer und jede unklare Suche verhindern eine neue Testmail, auch wenn `MoveNachweis.json` fehlt. Erst dann erzeugt der Befehl per APPEND eine synthetische, als gelesen markierte Mail im Filterordner. Die Mail wird nicht versendet. Ausschließlich die durch APPENDUID, UIDVALIDITY und den Hash identifizierte Testmail wandert in die INBOX und zurück. Beide Schritte prüfen COPYUID, Flags, Inhalt und das Verschwinden der ursprünglichen UID. Nach Erfolg bleibt **eine Testmail im Filterordner**. Andere Clients können die Testmail vorübergehend sehen.
4. `verbindung` erneut prüfend aufrufen. `MoveNachweis.json` ist an Konto, Endpunkt, Testmodus, den Ordner mit der Testmail und beide Ordnerkennungen gebunden. Ein vollständiger Nachweis verhindert eine zweite Probe. Bei fehlender APPENDUID, Abbruch, geänderter Ordnerkennung, unklarem Ziel oder unvollständigem Nachweis stoppen. Keine UID erraten und die Testmail nicht automatisch löschen. `move-test` gehört in keinen Zeitplan.

## Nach einem Abbruch

| Stand | Sichere Fortsetzung |
| --- | --- |
| `offen` | Vor der Entscheidung die vollständige `instanz_id` aus `Pruefliste.json` sichern. Für einen einzigen Auftrag denselben Wert in `verschieben --nur-instanz "$ID"` verwenden. Das ist die Vorschau, bewegt wird erst mit `--ausfuehren`. |
| `in_arbeit` mit `transfer.phase=vor_move` oder fehlender Bestätigung | Der Befehl kann bereits am Server angekommen sein. Der nächste `verschieben --ausfuehren` klärt das zuerst und nur lesend. Fehlt die Mail in der Quelle und liegt sie genau einmal neu im Zielordner, gilt sie als `verschoben`. Liegt sie nur in der Quelle, fand der MOVE nicht statt und sie wird wieder `offen`. Alles andere bleibt `in_arbeit` und sperrt weitere Bewegungen und Updates: mit `klaeren` abschließen (siehe unten). Von selbst nicht geklärt werden insbesondere eine widersprüchliche Bestätigung des Servers und Abbrüche aus Release 12 oder älter, bei denen die Mail schon im Ziel liegt. Führt der Server einen als nicht ausgeführt geklärten MOVE doch noch verspätet aus, erkennt der nächste Lauf die Mail im Ziel. Bei `retten` und `zurueckholen` erkennen es sieben Tage lang `pruefen`, `klaeren` und der nächste Aufruf desselben Befehls. Sie melden „wurde verspätet ausgeführt“ und verbuchen die Mail als gerettet oder zurückgeholt. Dem Nutzer berichten, nichts wiederholen. Lässt sich der frühere Ordner oder die Mail dabei nicht lesen, laufen die Befehle weiter. Der Posteingang und der aktuelle Spamordner müssen aber lesbar sein, sonst stoppt `pruefen`. `klaeren` meldet „gerade nicht prüfbar“, und `pruefen` zeigt genau diese Mail im Posteingang so lange als `ZURÜCKGESTELLT`, höchstens sieben Tage. Sie dann nicht entscheiden. Nach einem Abbruch immer zuerst `klaeren`, dann `pruefen`: Umgekehrt kann die schon angekommene Mail einmal als neu erscheinen. Grenzen: Ändert der Server inzwischen die Kennung des Posteingangs oder liegen dort zwei genau gleiche neue Mails, erkennt das Programm die Rückkehr nicht, und die Mail erscheint als neu. |
| `transfer.phase=move_bestaetigt` | Beim Wiederanlauf prüft das Skript Quelle und Ziel anhand von UIDVALIDITY, UID und Hash. Es wiederholt diesen MOVE nicht. Bei fehlender Übereinstimmung (oder im Ziel mit `\Flagged`) anhalten. Der normale Sammelbefehl kann danach weitere offene Mails bearbeiten. |
| `transfer.phase=vor_ruecklegen` | Ein Rück-MOVE kann schon gesendet worden sein. Das Skript prüft nur lesend und legt nichts ein zweites Mal zurück. Liegt die Mail noch unverändert und unmarkiert an der Ziel-UID, wird `verschoben` abgeschlossen; sonst bleibt `in_arbeit` bis zur Klärung durch den Nutzer. |
| `transfer.phase=ruecklegen_bestaetigt` | Der Rück-MOVE in die Quelle wurde per COPYUID bestätigt. Beim Wiederanlauf prüft das Skript nur lesend `rueck_val`/`rueck_uid` in der Quelle und das Fehlen der Ziel-UID und schließt als `zurueckgelegt` ab. |
| `offen` mit „Suche fehlgeschlagen“ | Eine Suche vor dem MOVE ist gescheitert (Exit 1). Es wurde nichts verschoben. Die Vormerkung bleibt und wird beim nächsten Lauf erneut versucht. |
| `einsortiert` | Behaltene Mail liegt im Themenordner aus `ziel_ordner`. Keine neue Entscheidung erzeugen. |
| `verschoben` | Zielordner und Ziel-UID im Verlauf nachsehen. Keine neue Entscheidung erzeugen. |
| `umgeraeumt` | Mail liegt dort, wo `ordner` und `uid` stehen. `herkunft` nennt den Ordner davor. Eine frühere Entscheidung bleibt erhalten. Keine neue erzeugen. |
| `umraeumen` mit `transfer` | Eine Umräumung oder ihre Rückholung ist abgebrochen. Mit `klaeren` abschließen. Bis dahin bewegt kein Befehl eine Mail, auch das Update stoppt. Eine reine Vorschau von `verschieben` und `sortieren` läuft weiter. |
| `zurueckgelegt` | Mail wurde wegen `\Flagged` während des Aussortierens in die Quelle zurückgelegt (`uid`/`uidvalidity` aktualisiert, kein offener `transfer`). Für `verschieben` abgeschlossen; wird nicht erneut angefasst. |
| Freigabe mit `offen` | Probelauf ohne Ausführung. Entscheidet sich der Nutzer dagegen, `freigabe-verwerfen --freigabe ID`. Danach ist die ID ungültig und Zielordner oder Testmail-Umzug sind wieder frei. Nur ungenutzte Freigaben des eigenen Kontos lassen sich verwerfen. |
| Freigabe mit `in_arbeit` | Rückholung, Rettung oder Abmeldung kann schon erfolgt sein. Rückholung und Rettung mit `klaeren` abschließen, eine Abmeldung mit `abmelden --klaeren` (siehe `unklar`). `klaeren` und der nächste Versuch nennen dafür den Befehl samt Freigabe-ID. Keine neue Freigabe als Ersatz erzeugen. Steht eine Rettung oder Rückholung mit genau dieser Freigabe, Quelle, Inhalt und Konto als abgeschlossen im Verlauf (nur das Entfernen der Freigabe ist gescheitert), sperrt die Freigabe nicht mehr. Der nächste Probelauf entfernt sie. |
| Freigabe mit `abgebrochen` | Geprüftes Nicht-Verschieben vor dem `UID MOVE` (z. B. fremde `\Deleted`-Mail). Es wurde nichts bewegt; ein neuer Probelauf ist erlaubt und `move-test` bleibt frei. |
| Freigabe mit `nicht_gesendet` | One-Click-POST ist schon vor dem Absenden gescheitert (z. B. Proxy abgelehnt oder TLS-Fehler). Es wurde nichts gesendet; ein neuer Probelauf ist erlaubt und `move-test` bleibt frei. |
| Freigabe mit `unklar` | One-Click-POST brach nach dem Senden ab (z. B. Timeout auf die HTTP-Antwort). Sperrt neue Probeläufe für dieselbe Mail und `move-test`. Erst nach ausdrücklicher Klärung durch den Nutzer auflösen mit `python3 -B icloud_mail.py abmelden --klaeren --freigabe ID --als nicht_gesendet|angenommen` (sendet nichts, protokolliert Wer/Wann/Was). Muse setzt diesen Schalter nur nach ausdrücklicher Angabe des Nutzers. Als angenommen gilt nur die Absenderdomain, die die Freigabe vor dem Senden festgehalten hat, nie der Host des Abmeldedienstes. Fehlt sie bei einer älteren Freigabe, klärt `--als angenommen` nur die Freigabe und lässt `Abmeldungen.json` unverändert. Den richtigen Absender danach mit `abmeldung-eintragen` festhalten, nur nach Angabe des Nutzers. Eine Ausnahme bleibt unverändert. |
| `vor_hinweg` (ältere Version) oder `append_bestaetigt` | `move-test --fortsetzen` lesend prüfen. Für die Fortsetzung gilt die gesonderte Freigabe oben. Lehnt der Befehl ab, weiter mit `klaeren --anker`. |
| `vor_append`, `hinweg_gestartet` oder `vor_rueckweg` | Der Server kann einen Schreibbefehl bereits ausgeführt haben. Journal erhalten, nichts von Hand wiederholen. `klaeren --anker` prüft lesend, wo die Testmail liegt, und nennt den nächsten Handgriff. |

**`klaeren`** schließt abgebrochene Bewegungen von `verschieben`, `sortieren`, `umraeumen`, `retten` und `zurueckholen` ab. Der Befehl liest nur, bewegt keine Mail und wiederholt keinen MOVE.

1. `python3.12 -B icloud_mail.py klaeren` aufrufen. Was auf dem Server eindeutig ist, trägt der Befehl selbst ein (Exit 0).
2. Bleibt etwas offen (Exit 1), nennt er den Vorgang, den Stand in Quelle und Ziel und die möglichen Antworten. Diese Angaben dem Nutzer zeigen und fragen.
3. Nur mit seiner Antwort `klaeren --vorgang ID --als …` aufrufen: `angekommen` (Mail liegt im Ziel), `nicht_bewegt` (Mail liegt noch in der Quelle, eine Vormerkung gilt weiter) oder `erledigt` (abschließen, das Programm bewegt die Mail nicht mehr). Eine Antwort, die dem Stand auf dem Server widerspricht, lehnt der Befehl ab. Muse wählt die Antwort nie selbst.

Ohne gemerkten Stand vergleicht der Befehl die neuesten 500 Mails im Ziel. Vorgänge eines anderen Kontos klärt nur dieses Konto. Für den MOVE-Nachweis gibt es `klaeren --anker`, siehe unten. Einen abgebrochenen Umzug der Testmail schließt `zielordner --umziehen` ab.

Ein verschobener Brief kann nach einer Unterbrechung noch als offen erscheinen. Die im Journal festgehaltene Instanz ist maßgeblich. Eine Rückkehr zu einer älteren Zustandskopie kann reale Verschiebungen oder bereits hochgeladene Anhänge nochmals auslösen. Weder Zustandsdateien noch Sperren zur Fehlerbehebung löschen.

## Anker prüfen und erneuern

Der Anker ist die Testmail „Muse MOVE test …“ zusammen mit `MoveNachweis.json`. `verbindung` zeigt seinen Stand in der ersten Zeile. Dafür liest es nur die gemerkte Stelle.

| Erste Zeile von `verbindung` | Bedeutung |
| --- | --- |
| `MOVE-Anker: in Ordnung …` | Testmail unverändert an der gemerkten Stelle. Weitere Kopien fallen hier nicht auf. |
| `MOVE-Anker: WARNUNG …` | Testmail fehlt dort, ist verändert oder markiert. Der Nachweis gilt noch und sperrt das Verschieben nicht. |
| `MOVE-Anker: GESPERRT …` | Der Nachweis ist nicht nutzbar. Kein Verschieben, `pruefen` und `lesen` gehen weiter. |
| `MOVE-Anker: nicht nötig …` oder `kein Nachweis` | Der Server meldet MOVE selbst, oder es gab noch keinen Test. |

```bash
python3.12 -B icloud_mail.py klaeren --anker                              # nur lesen
python3.12 -B icloud_mail.py anker-erneuern                               # Plan und Freigabe-ID, Postfach unverändert
python3.12 -B icloud_mail.py anker-erneuern --ausfuehren --freigabe ID    # nur nach dem Ja des Nutzers
```

`klaeren --anker` liest die Köpfe aller Mails in allen Ordnern, das dauert bei großen Postfächern. Es nennt einen Zustand, alle Fundorte mit Ordner und UID, ob das Verschieben läuft, und genau einen nächsten Handgriff. Exit 0 nur bei `eindeutig` und `nicht nötig`.

Testmails erkennt der Befehl am genauen Inhalt, auch solche aus einem früheren Test. Er vergleicht jedes Byte mit der Vorlage. Wer die Mail angelegt hat, belegt das nicht: Eine absichtlich nachgebaute Testmail gilt als Testmail. Das Ergebnis ist eine Momentaufnahme: Was ein anderes Gerät danach ändert, zeigt erst der nächste Aufruf.

| Zustand | Nächster Schritt |
| --- | --- |
| `eindeutig` | Keiner. Liegt die Testmail noch im früheren Zielordner, nimmt `zielordner --umziehen` sie mit. |
| `fehlt` | `anker-erneuern` legt nach Freigabe eine neue Testmail an und testet Hin- und Rückweg. Liegt außerhalb des Papierkorbs eine ähnliche Mail, zuerst den Nutzer fragen. |
| `mehrfach` | Der Nutzer lässt genau eine im Zielordner, gleich welche, und legt die übrigen in den Papierkorb. |
| `falscher Ordner` | Der Nutzer legt sie in den Zielordner. Danach nennt `klaeren --anker` meist noch einen zweiten Schritt. Das gilt auch, wenn es den früheren Ordner inzwischen mehrfach in verschiedener Schreibweise gibt. |
| `markiert` | Der Nutzer entfernt Fahne oder Löschmarkierung. |
| `Ordner fehlt`, `neue Stelle`, `Kennung gewechselt`, `andere Testmail` | `anker-erneuern`. |
| `Test abgebrochen` | `anker-erneuern`. Nennt der Handgriff eine Uhrzeit, bis dahin warten: Der Server kann die letzte Testmail noch ablegen, das Programm wartet dafür eine Stunde. |
| `Umzug abgebrochen` | Zuerst `zielordner --umziehen` wiederholen, nur wenn das stoppt `anker-erneuern`. |
| `Ziel fehlt` | Auch möglich, wenn der Server MOVE selbst meldet. Nach dem Ja des Nutzers `zielordner --anlegen`, dann `klaeren --anker` wiederholen. |
| `Ziel nicht bestätigt` | Der Zielordner wurde ersetzt, oder ein anderer sieht jetzt genauso aus. Auch möglich, wenn der Server MOVE selbst meldet. Der Nutzer prüft ihn, nach seinem Ja `zielordner`. |
| `nicht bestimmt` | Eine Mail oder ein Ordner war nicht vollständig lesbar, oder das Postfach hat sich während der Prüfung geändert. Später wiederholen. Bleibt es dabei, dem Nutzer den genannten Ordner und, falls angegeben, die UID nennen. |
| `kein Nachweis` | `anker-erneuern`. Ohne vorhandene Testmail geht bei der Ersteinrichtung ebenso `move-test`, siehe oben. |
| `nicht nötig` | Keiner. Der Server meldet MOVE selbst, der Zielordner ist da und bestätigt. |

Meldet der Befehl `Verschieben: läuft weiter, aber nicht aus …`, liegen dort als gelöscht markierte Mails, oder die Prüfung darauf ist gescheitert. Aus diesen Ordnern bewegt das Programm nichts. Die Zeile bewertet Anker, Ordner und ungeklärte Bewegungen, nicht die Einstellung `sortieren`. Steht im Handgriff `Zuerst klaeren`, ist eine frühere Bewegung offen.

`anker-erneuern` wählt den kleinsten Eingriff:

1. Die Testmail des Nachweises liegt im Zielordner und die Kennung der INBOX stimmt: Nur der Nachweis wird umgeschrieben.
2. Im Zielordner liegt eine Testmail aus einem anderen Test, die Kennung der INBOX hat gewechselt, ein Test brach ab oder es gibt keinen Nachweis: Hin- und Rückweg mit der vorhandenen Testmail.
3. Außerhalb des Papierkorbs gibt es keine: neue Testmail, Hin- und Rückweg.

Bei 2 und 3 den Nutzer bitten, Mail auf seinen Geräten so lange zu schließen.

Zum Schluss durchsucht der Befehl das Postfach noch einmal. `Anker erneuert.` und Exit 0 gibt es nur, wenn danach alles `eindeutig` ist. Sonst nennt er den neuen Stand und den Handgriff (Exit 1). Exit 0 ohne diese Zeile heißt nur: Plan gezeigt oder nichts zu tun.

**Grenzen:**
- Bewegt wird nur die Testmail. Gelöscht wird nichts, Dubletten werden nur gemeldet.
- Testmails im Papierkorb und seinen Unterordnern zählen nur für diese zwei Befehle nicht. Erkannt wird der Papierkorb am Merkmal des Servers, sonst am Namen `Deleted Messages`. Ist beides nicht da, zählt jede Kopie. Ein Ordner, der nur gleich aussieht wie der Papierkorb, zählt nicht als Papierkorb.
- Eine Mail, die außerhalb des Papierkorbs nur wie eine Testmail aussieht, etwa „AW: Muse MOVE test“, verhindert eine neue Testmail.
- Die Freigabe gilt einmal und nur für den gezeigten Stand. Änderungen im Papierkorb machen sie nicht ungültig. Ein neuer Plan ersetzt den alten. Soll nichts geschehen, `freigabe-verwerfen`.
- Eine ungeklärte Bewegung sperrt `anker-erneuern`, nicht aber `klaeren --anker`. Offene Vormerkungen und Abmeldungen sperren keinen von beiden.
- Der letzte abgeschlossene Nachweis bleibt bei 2 und 3 als `MoveNachweis.alt.json` erhalten, auch nach mehreren Abbrüchen oder einem abgebrochenen Umzug.
- Die Wartezeit nach einem unbeantworteten Anlegen beträgt eine Stunde. Geht die Uhr des Rechners nach, wartet das Programm länger, höchstens gut einen Tag. Legt der Server die Mail noch später ab, entsteht eine zweite Testmail. Die Prüfung meldet dann `mehrfach`.
- Den Zielordner nach einer abgebrochenen Erneuerung zu wechseln ist erlaubt. Danach `klaeren --anker`, eventuell beginnt dabei eine Wartezeit.
- Zwischen der letzten Prüfung und dem MOVE bleibt ein kurzes Fenster. Ersetzt ein anderes Gerät genau dann den Ordner oder setzt eine Fahne, stoppt der Befehl erst nach dem MOVE. Betroffen ist nur die Testmail.
- Bestätigt der Server einen MOVE dauerhaft nicht mit COPYUID, lässt sich der Nachweis nicht erneuern. Nach dem zweiten Versuch aufhören und dem Nutzer melden.
- Nach einem Abbruch mit `klaeren --anker` neu beginnen. Es gibt keine blinde Wiederholung.

| Meldung | Handgriff |
| --- | --- |
| `Anker: nicht bestimmt. Gesamtfrist …` | Nichts geändert. Später wiederholen. |
| `Freigabe … stimmt nicht mit aktuellem Stand überein` | Nichts geändert. `anker-erneuern` ohne `--ausfuehren` zeigt den neuen Plan. |
| `Eine frühere Bewegung ist ungeklärt …` | Zuerst `klaeren`. |
| `Während der Erneuerung hat sich das Postfach geändert …` | Der Nachweis ist gespeichert, aber noch nicht nutzbar oder nicht eindeutig. Dem Handgriff darüber folgen. |
| `Posteingang oder Zielordner wurde gerade ersetzt …` | Nichts geändert. `klaeren --anker` wiederholen. |
| `Testordner nicht eindeutig …` | Der Server führt die INBOX als Systemordner oder unter demselben Namen wie den Testordner. Nichts geändert, dem Nutzer melden. |
| `MoveNachweis.alt.json … ist nicht lesbar` | Nichts geändert. Dem Nutzer melden. Nach seinem Ja die Datei aus `zustand/` an einen anderen Ort legen, nicht löschen, dann wiederholen. |
| `Der MOVE-Nachweis gehört zu einem anderen Konto oder Zielordner …` | Nichts geändert. Die Einstellungen passen nicht zum Nachweis. Der Nutzer stellt das Konto oder den früheren Zielordner wieder ein. |
| `Ordner „…“ hat eine uneindeutige Schreibweise …` | Der Nutzer benennt in Mail einen der ähnlich heißenden Ordner um oder legt sie zusammen. |
| `… Keine Mail bewegt, der Zielordner ist bestätigt.` (`zielordner --umziehen`) | Der Ordner ist übernommen, nur die Testmail fehlt dort oder passt nicht. Weiter mit `klaeren --anker`. |
| `Der Zielordner … fehlt` | Nach dem Ja des Nutzers `zielordner --anlegen`. |
| `… als gelöscht markiert …` | Der Nutzer klärt die markierten Mails in Mail, siehe nächster Abschnitt. |

**Zurück auf 2026-12-30.30:** Format des Nachweises und Einstellungen sind unverändert, ein erneuerter Anker gilt dort weiter. Vorher `anker-erneuern` zu Ende bringen.

## Als gelöscht markierte Mails (\Deleted)

Meldet `verbindung`, `verschieben`, `umraeumen`, `retten` oder `zurueckholen`, dass in einem Ordner Mails als gelöscht markiert sind (`\Deleted`), bleibt jedes Verschieben aus diesem Ordner gesperrt. Hintergrund: Ein Server ohne eigene `MOVE`-Ankündigung kann beim internen Verschieben als `COPY + STORE \Deleted + EXPUNGE` fremde `\Deleted`-Mails endgültig entfernen.

- Muse meldet die Meldung wörtlich an den Nutzer und ändert oder löscht selbst keine Flags und leert keinen Ordner (`STORE`, `EXPUNGE` und `CLOSE` bleiben verboten).
- Der Nutzer entscheidet selbst in der eigenen Mail-App (etwa „Gelöschte Objekte endgültig löschen“ oder Wiederherstellen der markierten Mails).
- Meldet `verschieben`, `sortieren`, `umraeumen` oder `zurueckholen` in der Quellkontrolle nach einem MOVE unerwartet fehlende UIDs, stoppt der laufende Durchgang sofort; auch dies wörtlich an den Nutzer melden.

## Ordner angeben

`lesen`, `suchen`, `korrigieren`, `anhaenge`, `abmelden`, `umraeumen` und `zurueckholen` nehmen mit `--ordner` einen Ordnernamen. Der Server kann Umlaute auf zwei Arten speichern, die gleich aussehen. Beide Schreibweisen finden denselben Ordner. Unterordner gehen mit `/`, auch wenn der Server ein anderes Trennzeichen nutzt. Der Name aus `verbindung` geht ebenso. `zurueckholen` nimmt nur den Zielordner, frühere Zielordner und Ordner, in denen eine umgeräumte Mail liegt.

- Im Verlauf steht der Name so, wie der Server ihn schreibt, auch beim Zielordner. Freigaben nennen den Zielordner wie in den Einstellungen, das Ziel einer Bewegung steht mit beiden Namen da.
- Nach dem Umbenennen eines Ordners gelten frühere Entscheidungen für seine Mails nicht mehr. `korrigieren` und `anhaenge` stoppen dann ohne Änderung. Ein Ordner, der nur gleich aussieht, übernimmt sie nie, auch nicht als Zielordner.
- Grenze: Eine Freigabe für `zurueckholen` gilt für Ordnername, UIDVALIDITY, UID und Inhalt. Tauscht jemand zwischen Vorschau und Ausführung den Ordner gegen eine gleich aussehende Kopie mit denselben Werten, wird die gleiche Mail aus der Kopie geholt. Verloren geht nichts.
- Der Spamordner kann nie Zielordner sein, auch nicht bei anders gespeicherten Umlauten. Die Meldung lautet `Ein Systemordner darf nicht als Filterziel verwendet werden.`
- Groß- und Kleinschreibung zählt. `haus` öffnet nie `Haus`, die Meldung nennt aber den ähnlichen Namen.
- **Ein Name, mehrere Ordner:** Das gibt es, wenn sich Ordner nur in der gespeicherten Form der Umlaute unterscheiden oder wenn neben dem Unterordner `Haus/Pläne` ein einzelner Ordner mit `/` im Namen liegt. Dann stoppt jeder dieser Befehle für diesen Namen. Alle anderen Ordner gehen weiter. `verbindung` warnt vor dem Zählen der Ordner. `suchen` ohne `--ordner` bezieht sie ein und weist darauf hin.
- `abmeldungen` gilt als unvollständig, wenn ein überwachter Ordner doppelt vorkommt.

| Meldung | Bedeutung und Handgriff |
| --- | --- |
| `2 Ordner heißen „…“, ihre Umlaute sind nur verschieden gespeichert` | Nichts geändert. Der Nutzer benennt in Mail einen davon um oder legt sie zusammen. Das Programm tut das nie selbst. |
| `„…“ passt auf 2 Ordner: „Haus › Pläne“ und „Haus/Pläne“ …` | Nichts geändert. Der erste ist ein Unterordner, der zweite trägt das `/` im Namen. Der Nutzer benennt den zweiten in Mail um. |
| `… sein Name ist aber fehlerhaft kodiert`, `Der Name eines Ordners ist fehlerhaft kodiert …`, `Mehrdeutige Ordnerliste …` | Nichts geändert. Ein anderes Programm hat den Ordner falsch benannt. Der Nutzer benennt ihn in Mail um. Die beiden letzten Meldungen stoppen bis dahin alle Befehle. |
| `Ordner „…“ gibt es nicht. … Gemeint ist vielleicht „…“` | Nichts geändert. Mit dem genannten Namen wiederholen. |
| `Ordner „…“ gibt es nicht. … verbindung zeigt alle Ordner` | Nichts geändert. Namen in der Ausgabe von `verbindung` nachsehen. |
| `… (mehrere Ordner mit diesem Namen, höchstens einer geprüft)` | Steht im Bericht von `abmeldungen`. Erst die Ordner bereinigen, dann wiederholen. |

**Zurück auf 2026-12-30.30:** Alles bleibt lesbar. Dort muss `--ordner` wieder genau die Schreibweise des Servers haben. Speichert der Server die Umlaute des Zielordners zerlegt, findet Release 15 frühere Entscheidungen in diesem Ordner nicht und stoppt ohne Änderung.

## Einzelne Mail

- Einzelne Mail vormerken und gezielt verschieben. Die `instanz_id` aus der aktuellen Prüfliste als ein einziges Argument übergeben. `python3.12 -B icloud_mail.py verschieben --nur-instanz "$ID"` zeigt die Vorschau. Die Ausführung mit demselben Parameter und `--ausfuehren` setzt eine genehmigte, noch offene Entscheidung voraus. Fehlende oder abweichende IDs und ungeklärte Transfers sperren die Einzelaktion.
- `retten` (Junk → INBOX) und `zurueckholen` (Zielordner → INBOX, umgeräumte Mail → Herkunftsordner) funktionieren auch bei bereits oder währenddessen mit `\Flagged` markierten Mails; sie legen markierte Mails nach dem Verschieben nicht zurück.
- One-Click-Abmeldung (`abmelden --ausfuehren`) nutzt bei gesetztem `https_proxy` / `HTTPS_PROXY` denselben `CONNECT`-Proxy wie IMAP, verbindet den Proxy aber ausschließlich an die geprüfte globale IP (nie an den Hostnamen) und prüft TLS-Zertifikat sowie SNI gegen den Hostnamen. Ohne Proxy erfolgt die Verbindung direkt an die geprüfte IP.
- Apple-Einzelprüfungen zählen nur in der erkannten zusammenhängenden Zustellkette mit passenden Diensten, Absenderdomain und eindeutig zugeordneter DKIM-Signatur. Die kryptografische Prüfung erfolgt bei iCloud. Das Skript ordnet das berichtete Ergebnis zu. Bei der Relay-Zustellung können X-Felder und `Received-SPF` zwischen den Prüfergebnissen stehen. Diese Felder gelten nie als Echtheitsnachweis. Getrennte DKIM-Ergebnisse müssen bei Erfolg jeweils eindeutig zu verschiedenen Signaturen passen. Ein weiterer Received-Hop beendet die Auswertung. Bei Relay-Adressen darf `header.s` im Apple-Ergebnis unter den bisherigen Voraussetzungen fehlen. Für direkte Mails ist diese Zuordnung im vollständigen Apple-Block möglich, wenn DMARC exakt zur eindeutigen From-Domain passt, SPF besteht und alle DKIM-Ergebnisse erfolgreich und eindeutig sind. SPF passt dabei exakt zur From-Domain, oder es besteht für eine andere Domain (Bounce-Adresse, Weiterleitung) und mindestens ein DKIM-Ergebnis gilt exakt für die From-Domain. Die Signatur darf auch von der passenden übergeordneten Domain stammen. Veröffentlicht die Domain keine DMARC-Regel (`dmarc=none`), gilt die Zuordnung ohne `header.s` bei direkten Mails und bei Relay-Adressen nur, wenn SPF und jedes DKIM-Ergebnis exakt für die Absender- bzw. Ursprungsdomain bestehen. Unterdomains, übergeordnete Domains, Bounce-Domains und Signaturen Dritter reichen dann nicht. Der Signaturanfang muss mindestens acht Zeichen lang sein und genau eine Signatur identifizieren. Das `s=` in der Signatur selbst bleibt Pflicht. Bei widersprüchlichen Angaben, nicht signiertem From oder Mehrdeutigkeit bleibt die Mail auffällig. Für One-Click entsteht durch die neue Zuordnung keine zusätzliche Freigabe.

- `echtheit.beleg` sagt, was belegt ist. `absender`: Die Absenderdomain ist von iCloud bestätigt. `apple-relay`: Die Mail kam über „Mit Apple anmelden“ und Apples Relay (`privaterelay.appleid.com` oder die neuere Domain `private.icloud.com`), ohne gültige Signatur des Absenders. Apple leitet dorthin nur Mails registrierter Absender des Anbieters weiter, zu dem die Relay-Adresse gehört. Die Domain im Absender ist damit nicht belegt. Solche Mails dürfen sortiert werden, und ihre Anhänge dürfen wie bei `absender` bereitgelegt und abgelegt werden (auf Wunsch des Nutzers, der das Restrisiko trägt). Es entsteht keine Lernregel, und eine Abmeldung über das Programm gibt es nicht. Berichte sie als „über Apple-Relay, Absenderdomain nicht belegt“, auch bei abgelegten Anhängen. `lesen --anhaenge` und `anhaenge` geben dafür einen Hinweis aus. Auffällige Mails bleiben ganz gesperrt, auch für Anhänge. Hide-My-Email-Adressen unter `icloud.com` erhalten diesen Beleg nie, weil dorthin jeder schreiben kann. Eine Adresse unter `private.icloud.com` ist kein Hide My Email, sondern „Mit Apple anmelden“. Kodiert eine Relay- oder Hide-My-Email-Adresse eine Ursprungsdomain, belegen Apples eigene Nachweise diese Ursprungsdomain nie. Dazu zählen `icloud.com`, `privaterelay.appleid.com` und alle ihre Subdomains. `keiner`: Die Mail ist auffällig, nichts ist belegt.

- `korrigieren` ändert nur eine Mail, die schon entschieden ist, und nur im selben Konto. Bei einer umgeräumten Mail stoppt es: erst mit `zurueckholen` in den Herkunftsordner legen. `--sha256` aus der Prüfliste ist Pflicht und bindet die Korrektur an genau diese Mail. Liegt unter der UID eine andere Mail, etwa nach einem Wechsel der Ordnerkennung (UIDVALIDITY), stoppt der Befehl. Dann neu `pruefen`. Ändert sich bei „behalten“ nur die Art, bleibt der Stand der Anhänge.
- Wird dieselbe Entscheidungsdatei mehrfach eingelesen, bleiben Verlauf, Lernregeln und Anhangsstand unverändert. `entscheiden` meldet „schon genauso entschieden“. Abgeschlossene Mails (verschoben, zurückgelegt, gerettet, zurückgeholt, umgeräumt) entscheidet es nicht neu. Ändert sich bei „behalten“ nur die Art, bleibt der Stand der Anhänge. Einträge eines anderen Kontos gelten nicht als frühere Entscheidung, offene Transfers werden aber nie überschrieben. Gerettete und zurückgeholte Mails liegen danach unter einer neuen UID. Ihre alte Stelle aus einer früheren Prüfliste entscheidet `entscheiden` nicht neu. `zurueckholen` findet die Entscheidung einer verschobenen Mail über ihren Zielort und ersetzt sie in den Lernregeln. Scheitert das Speichern der Lernregeln, holt der nächste Lauf es über `LernAuftrag.json` genau einmal nach.
- `pruefen --max N` begrenzt neue Mails. Es teilt das Budget hälftig auf die ältesten und die neuesten Mails auf; bei ungerader Zahl geht der zusätzliche Platz an die neuesten. Freie Plätze nutzt die andere Hälfte. INBOX und Junk verdrängen sich ab zwei Plätzen nicht gegenseitig. Bei weniger als zwei Plätzen je Ordner geht der Platz an die neueste Mail, bei `--max 1` zuerst an INBOX. `--max 0` liest hier keine neue Mail; nur bei `suchen` heißt 0 „ohne Grenze“. Wiederkehrende Hinweise auf behaltene Mails in Junk zählen nicht mit und verdrängen keine neue Mail.
- Befehle mit Mailserver haben eine Gesamtfrist von 1.200 Sekunden, mit den unten genannten Ausnahmen. Danach startet keine neue Bewegung mehr. Eine begonnene darf noch höchstens 1.800 Sekunden zu Ende laufen, sonst klärt sie der nächste Lauf. `pruefen` behält die bis dahin gelesenen Mails und nennt den Rest unter `noch_offen`: Liste normal bearbeiten, der nächste Lauf macht weiter. Endet `pruefen` mit `GESTOPPT: Gesamtfrist …`, wurde nichts Neues gelesen und die alte Prüfliste gilt weiter. `suchen` und `abmeldungen` melden ihr Ergebnis dann als unvollständig. Ohne Gesamtfrist laufen `klaeren`, `retten`, `zurueckholen`, `zielordner`, `move-test` und `anker-erneuern --ausfuehren`. Sie brechen aber ab, wenn der Server 180 Sekunden lang nicht antwortet. Bei `retten` und `zurueckholen` darf außerdem eine einzelne Bewegung höchstens 1.800 Sekunden dauern. Für Bewegungen der Testmail (`move-test`, `zielordner`, `anker-erneuern`) gilt diese zweite Grenze nicht. `klaeren` kann bei großen Ordnern deshalb länger als 20 Minuten dauern. Auf dem Server liest es nur. Wird es unterbrochen, einfach neu aufrufen. `klaeren --anker` hat die Gesamtfrist. Es meldet nach Ablauf „nicht bestimmt“ und die Zahl der geprüften Ordner.
- Eine Mail, deren Aufbau sich nicht lesen lässt, hält `pruefen` nicht auf. Sie steht mit `nicht_lesbar: true` als auffälliger Eintrag in der Prüfliste. Inhalt und Anhänge sind dann unbekannt: dem Nutzer mit Ordner, Absender und Betreff melden, damit er sie selbst in Mail ansieht. Nie als harmlos zusammenfassen. Aussortieren, Einsortieren (`zielordner`, `vormerken`, `sortieren`) und Anhänge sind gesperrt, „behalten“ nimmt sie aus den nächsten Läufen und lässt sie liegen.
- `lesehinweise` nennt bei Kürzungen den ursprünglichen Umfang. Von, An und Betreff haben jeweils höchstens 512 Zeichen, bei unlesbaren Mails 200. Die Echtheitsprüfung nutzt die vollständigen Kopfzeilen; eine nur in der Anzeige gekürzte Kopfzeile ist kein Verdacht. Die Prüfliste zeigt je 6.000 Zeichen Klartext und HTML-Text, bis zu 30 Links und 5 Abmeldelinks mit je 120 Zeichen Linktext und 512 Zeichen Ziel. Gekürzte Ziele nie öffnen.
- Die Liste zeigt höchstens 100 Anhänge mit je 180 Zeichen Name und 100 Zeichen Medientyp. Bei `anhaenge_gekuerzt: true` sind alle Anhänge gesperrt, auch beim direkten Export. Die Prüfsumme und die Instanzkennung beziehen sich immer auf die vollständige Mail.
- Oberhalb von 128 MIME-Teilen (ohne die äußere Mail), 16 Verschachtelungsebenen oder insgesamt 1.048.576 dekodierten HTML-Zeichen gilt die Mail als nicht lesbar. Je Kopfblock sind 65.536 Bytes zulässig; die Feldgrenze gilt nur für dekodierte Kopfzeilen (8.192 Bytes) und `Content-*` (2.048 Bytes). Bei uneindeutigem Aufbau kann nur die Gesamtgröße angegeben werden. Für die lokale Auswertung je Mail setzt `pruefen` im Hauptthread ein Notfall-Zeitlimit von 15 Sekunden. Bei einem Zeitablauf landet die Mail unter `nicht_geliefert` und wird beim nächsten Lauf erneut versucht, statt ihre Anhänge dauerhaft zu sperren. Abruf, Verschiebungen und Speichern liegen außerhalb dieses Limits. `suchen` und `abmeldungen` überspringen Mails über den Eingabegrenzen mit Ordner und UID und kennzeichnen das Ergebnis als unvollständig. Für den gesamten IMAP-Befehl gilt zusätzlich eine Gesamtfrist von 1.200 Sekunden: zwischen zwei Mails endet der Lauf geordnet (Rest in `noch_offen`, `UNVOLLSTÄNDIG` oder weiter vorgemerkt), bei tröpfelndem Lesen wird die Verbindung getrennt ohne eine vorhandene `Pruefliste.json` zu ändern, begonnene Bewegungen und Transferklärungen laufen jedoch immer bis zur gespeicherten Bestätigung durch.
- Liefert der Server eine einzelne Mail nicht oder unvollständig, steht sie unter `nicht_geliefert` in `Pruefliste.json` und in der Ausgabe. Sie lässt sich nicht entscheiden, der nächste Lauf versucht sie erneut. Bleibt sie über mehrere Läufe dort stehen, dem Nutzer melden. Nach 20 solchen Mails liest `pruefen` in diesem Lauf keine weiteren. Fehler der Verbindung oder des Ordners stoppen den Lauf weiterhin.
- `retten` und `zurueckholen` lesen den Inhalt vor der Verschiebung. Eine nicht lesbare Mail lässt sich retten, ihre Anhänge bleiben gesperrt.
- `abmeldung-eintragen` verlangt `domains` als Liste, etwa `["example.test"]`. Ein einzelner Text wird abgelehnt.

Bei `anhang-fertig` für `nicht_noetig` oder `unklar` einen nicht leeren Text als Grund angeben. Erst nach dem Schreiben von Anhangjournal und Verlauf wird die eigene unveränderte Arbeitskopie bei endgültigem Status entfernt. Nach einem Abbruch Belege und Arbeitskopie prüfen, keinen Upload blind wiederholen.

## Vollständigen Bestand mit dem Connector erfassen

`bestand.py` plant den Abruf. Muse ruft den verbundenen Dienst auf und übergibt die Ergebnisse seitenweise als JSON. Der Helfer benötigt weder ein Cloud-Passwort noch ein Zugriffstoken. Als Python-Schnittstelle steht `bestand.collect(spec, fetch)` zur Verfügung. `fetch(request)` liefert eine Seite im unten beschriebenen Format. Ein Fehler im Connector muss den Abruf abbrechen.

### Ein Durchlauf

1. Außerhalb von `zustand` und der Cloud einen neuen privaten Arbeitsordner nutzen. Im folgenden Beispiel liegen alle temporären Dateien darin. Für jeden neuen Vollabruf ein leeres Seitenverzeichnis verwenden. Das Verzeichnis und alle darin enthaltenen Daten bleiben privat.

```sh
umask 077
D=$(mktemp -d)
D=$(cd "$D" && pwd -P)
mkdir "$D/seiten"
python3.12 -B icloud_mail.py bestand --seiten "$D/seiten" --ausgabe "$D/liste.json"
```

2. **Exit 3** fordert die nächste Seite an. Die Ausgabe enthält `seite`, etwa `000001.json`, und `request` mit Anbieter, Stammordner, optionaler Stamm-ID, `folder`, `folder_id`, `recursive: false` und `cursor`. Bei `cursor: null` genau diesen Ordner **nicht rekursiv** listen. Andernfalls genau diese Abfrage mit dem zurückgegebenen Cursor fortsetzen. Für Dropbox bezeichnet `/` die Wurzel. Die in `dropbox_ausschluss` (zustand/einstellungen.json) gesperrten Teilbäume niemals abfragen.
3. Die Antwort als neue Datei unter dem geforderten Namen im Seitenordner speichern. `request` unverändert aus der Anforderung übernehmen. Die folgenden Werte zeigen das Schema einer abgeschlossenen ersten Seite. Bei weiteren Seiten `has_more` auf `true` setzen und den tatsächlichen Folgewert in `cursor` übernehmen. Der Helfer akzeptiert dafür auch `nextPageToken`. Bei abgebrochenen, abgeschnittenen oder fehlerhaften Antworten pausieren. Niemals eine leere Ersatzseite einsetzen.

```json
{
  "request": {"provider":"dropbox", "root":"/", "root_id":null, "folder":"/", "folder_id":null, "recursive":false, "cursor":null},
  "entries": [
    {"kind":"folder", "path_display":"/2026", "id":"dir-1"},
    {"kind":"file", "path_display":"/Beleg.pdf", "size":8234, "id":"file-1", "rev":"r1"}
  ],
  "has_more": false
}
```

4. Nur die letzte Zeile aus Schritt 1 mit demselben `--seiten` und `--ausgabe` wiederholen, bis **Exit 0** und `status=vollstaendig` vorliegen. Ordner und Seiten folgen der ausgegebenen Reihenfolge. Eine weitere Anfrage ist auch nach dem Ende einer einzelnen Ordnerliste möglich. Bei jedem anderen Exit stoppen. Einzelne Antworten sind kein Vollbestand. Eine Ausgabedatei wird erst zum Schluss angelegt und nie ersetzt.
5. Die fertige Datei mit `anhaenge --ordner INBOX --uid 42 --bestand "$D/liste.json"` übergeben. Ordner und UID durch die Werte der entschiedenen Instanz ersetzen. Unmittelbar vor einer Ablage einen frischen Durchlauf machen. Auf Änderungen und Namenskonflikte prüfen. Keine Teilliste übernehmen.

### Format `muse-inventory-v1`

| Feld | Bedeutung |
| --- | --- |
| `provider`, `root`, `root_id`, `exclude` | Gewählter Dienst, Stamm und ausgeschlossene Teilbäume |
| `pages`, `has_more` | Zahl der verarbeiteten Seiten und Abschluss mit `false` |
| `entries` | Erlaubte Ordner und Dateien mit `kind` und absolutem `path_display`. Beim Einlesen sind auch `.tag` und `object_type` als Typ zulässig |
| `id`, `rev` | Unveränderte Anbieterwerte als Zeichenketten. Fehlende Werte werden als `null` gespeichert. Keine selbst erfundenen Versionen |
| `size` | Dateigröße als ganze Zahl ab 0 in Byte |
| `content_hash` | Optionale Prüfsumme des Anbieters als 64 Hexzeichen. Unbekannte Prüfsummen weglassen |
| `download_proof` | Nur vom Helfer erzeugter Download-Nachweis für genau eine Dateiversion |
| `inventory_sha256` | Lokale Konsistenzprüfung gegen versehentliche Änderungen. Kein kryptografischer Herkunftsnachweis |

Der Dropbox-Connector darf `content_hash` weglassen. `dropbox-hash --datei DOWNLOAD` allein weist keine Zuordnung zur Revision nach. Bei nicht unterstützten Verknüpfungen, uneindeutigen Pfaden, Doppel-IDs, ungültigen Größen oder widersprüchlichen Seitentokens stoppt der Abruf. Vorhandene vollständige Altlisten bleiben für den direkten Abgleich lesbar. Für neue Durchläufe und den Cache das erzeugte v1-Format verwenden.

### Gleich große Dateien ohne Prüfsumme

Alle Einträge aus `duplikat_kandidaten` unabhängig vom Namen prüfen. `duplikat_versionen` zeigt die jeweiligen Metadaten. Für **jeden** Kandidaten die aktuellen Metadaten vom Connector holen, die Datei separat frisch herunterladen und die Metadaten nochmals abfragen. Die beiden getrennten Belege `vorher.json` und `nachher.json` haben diese Form.

```json
{
  "provider":"dropbox", "root":"/", "root_id":null,
  "entry":{"kind":"file", "path_display":"/Beleg.pdf", "size":8234, "id":"file-1", "rev":"r1"}
}
```

```sh
python3.12 -B icloud_mail.py bestand-hash --bestand "$D/liste.json" \
  --vorher "$D/vorher.json" --nachher "$D/nachher.json" \
  --datei "$D/download.bin" --ausgabe "$D/geprueft.json"
```

`bestand-hash` berechnet die Prüfsumme selbst. Ziel, Pfad, ID, Revision und Größe müssen in beiden Belegen und im Bestand übereinstimmen. Fehlen ID oder Revision, bleibt ein hashloser Kandidat offen. Eine Änderung verlangt einen neuen Vollabruf. Bei mehreren Kandidaten die letzte geprüfte Ausgabe als nächsten Eingang verwenden und einen neuen Ausgabepfad wählen. `anhaenge` anschließend mit der letzten geprüften Liste wiederholen.

Ein neuer Vollabruf kann `--cache "$D/geprueft.json"` ergänzen. Nur belegte Hashes für unveränderte Dateiversionen werden übernommen. Der Cache ersetzt keine Seite. Eine Prüfsumme der lokalen Maildatei darf nie als Cloud-Nachweis dienen. Auch identische Metadaten garantieren allein keinen echten Download. Muse muss den passenden Download über den richtigen Connector sicherstellen.

Die Bestandsprüfung ist unabhängig von der Bestätigung **nach** einem Upload. Dafür weiterhin `anhang-fertig` verwenden. Private temporäre Seiten, Belege und Downloads nach Abschluss entfernen. Keine Nutzdateien oder Journale löschen.

## Ablage in iCloud Drive

Gilt nur mit `ablageziel: icloud`. Das Programm greift selbst nie auf iCloud Drive zu. Der Assistent braucht dafür eigenen Zugriff, etwa über einen gekoppelten Mac, und darf ihn nur für diese Schritte nutzen. Je Anhang:

1. `anhaenge --ordner O --uid N` legt die Arbeitskopie bereit, ohne `--bestand`. Steht beim Anhang kein `datei`, ist nichts abzulegen: `hinweis` lesen und diesen Anhang überspringen. Nennt die Ausgabe `nachfragen: true`, ist es nach diesen Merkmalen kein vollständiges PDF oder Bild (`pdf`, `jpg`, `jpeg`, `png`, `heic`): Endung, einige feste Kennungen im Inhalt und der in der Mail genannte Typ. Dann nur nach dem Ja des Nutzers weitermachen. Fehlt das Feld, ist die Datei nicht geprüft, sondern nur unauffällig. Ein abgeschnittenes Bild, vor allem `heic`, kann trotzdem durchgehen. Abgelegte Dateien nie öffnen oder ausführen.
2. Zielordner nach den Regeln des Nutzers bestimmen. Nur vorhandene Ordner verwenden, einen neuen nur nach seinem Ja anlegen. Passt keiner, den Anhang offen lassen und nachfragen. **Vor dem Kopieren** das ganze Ziel mit Dateinamen prüfen: `ablage-pruefen --pfad "/Finanzen/2027/Rechnung.pdf"`. Nur bei Exit 0 und der Meldung `In iCloud Drive erlaubt` weitermachen. Sonst dorthin nichts kopieren, sondern einen anderen passenden Ordner wählen und wieder prüfen oder den Nutzer fragen. Der Befehl prüft nur die Sperre, nicht ob es den Ordner gibt.
3. Im Zielordner nachsehen, ob der Name frei ist. Nie überschreiben. Ist er belegt, die vorhandene Datei zurücklesen und mit `dropbox-hash --datei` prüfen (rechnet nur lokal): Ist `size` gleich `bytes` aus der Ausgabe von `anhaenge` und `content_hash` in beiden gleich, ist der Inhalt gleich, und es genügen die Schritte 5 und 6. Dieselbe Größe allein genügt nicht. Sonst einen anderen Namen wählen, etwa mit Datum, und wieder mit `ablage-pruefen` prüfen.
4. Die Arbeitskopie dorthin kopieren, nur auf eine Art, die **abbricht, wenn es die Datei schon gibt**. Seit Schritt 3 kann eine gleichnamige dazugekommen sein. Geht das mit dem eigenen Zugriff nicht, den Anhang offen lassen und dem Nutzer melden.
5. Die abgelegte Datei in eine **neue, getrennte Datei** außerhalb von `zustand` zurücklesen. Die Arbeitskopie selbst ist kein Nachweis.
6. Beleg schreiben und prüfen lassen, je Aufruf genau einen:

```sh
# BELEG.json: [{"sha256": "…", "status": "abgelegt", "icloud_pfad": "/Finanzen/2027/Rechnung.pdf", "size": 48211}]
python3.12 -B icloud_mail.py anhang-fertig --datei BELEG.json --rueckdownload ZURUECKGELESEN
```

`icloud_pfad` beginnt auf der obersten Ebene von iCloud Drive. Erst Exit 0 heißt abgelegt. Das Programm entfernt dann seine Arbeitskopie. `sortieren` bewegt die Mail, sobald alle ihre Anhänge erledigt sind. Die zurückgelesene Datei danach selbst entfernen, die Datei in iCloud Drive nie.

**Klappt ein Schritt nicht**, etwa weil der Mac aus ist: nichts melden, was nicht stimmt. Solange `anhang-fertig` keinen Beleg übernommen hat, bleibt der Anhang `offen` oder `unklar` und die Mail liegen, und der nächste Lauf beginnt wieder bei Schritt 1. Liegt die Datei dann schon am Ziel, greift Schritt 3. Stoppt `anhang-fertig` **nach** der Zeile `abgelegt: …`, denselben Aufruf mit derselben zurückgelesenen Datei wiederholen. Das schließt auch das Aufräumen ab, nichts neu kopieren. Im Bericht die Zahl der wartenden Mails nennen (`anhaenge-offen`). `nicht_noetig` ist kein Ersatz für eine gescheiterte Ablage, sondern nur für Anhänge, die der Nutzer nicht braucht.

**Irrtum bei `nicht_noetig`:** mit `anhang-fertig` auf `unklar` setzen (mit Grund), dann bei Schritt 1 beginnen. Endet der Befehl mit `GESTOPPT`, ist die Änderung nicht sicher gespeichert, auch wenn schon `unklar: …` dasteht: vor dem nächsten `sortieren` wiederholen. Das geht nur, solange die Mail noch an ihrem ursprünglichen Ort liegt. Ist sie schon einsortiert oder umgeräumt, findet `anhaenge` sie nicht mehr: dann nichts auf `unklar` setzen, sondern dem Nutzer den Ordner der Mail nennen. Der Anhang ist dort weiter enthalten.

Grenzen:

- Der Vergleich belegt die Datei dort, wo der Assistent sie gelesen hat. Ob sie schon bei Apple angekommen ist, weiß das Programm nicht. Der Anhang bleibt in der Mail erhalten, sie deshalb nicht von Hand löschen.
- Der Assistent nennt den Pfad. Dass die zurückgelesene Datei wirklich von dort stammt, kann das Programm nicht prüfen.
- Dieselbe Datei unter anderem Namen an anderer Stelle in iCloud Drive erkennt es nicht. Es kennt nur Anhänge aus seinem eigenen Journal, auch die früher in Dropbox abgelegten. Diese gelten weiter als erledigt, `hinweis` nennt ihren Ort. Ausnahme: War der Vergleich mit Dropbox beim Umstellen noch offen, ist der Anhang wieder `offen` und neu abzulegen.

## Bestätigung der Ablage in Dropbox

- Nach dem Upload die zurückgemeldeten Daten der echten Zieldatei für `anhang-fertig --datei BELEG.json` verwenden. Fehlt der Upload-Hash, nutze für genau einen Beleg ohne Hash `python3.12 -B icloud_mail.py anhang-fertig --datei BELEG.json --rueckdownload DOWNLOAD` mit einer frischen, unabhängigen Kopie aus Dropbox. Der Originalanhang ist kein Rückdownload. Größe sowie Datei-ID oder Revision sind auch hier erforderlich.
