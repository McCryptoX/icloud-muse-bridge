#!/usr/bin/env python3
"""iCloud Mail per IMAP für einen persönlichen KI-Assistenten (z. B. Muse): lesen, aussortieren, Newsletter-Abmeldungen überwachen.

Nur iCloud. Kein Gmail, kein Versand. Nur Python-Standardbibliothek (Python 3.12 oder 3.13).

Befehle (Standard-Datenordner: ./zustand neben diesem Script, änderbar mit --zustand):
  --vorab                        Headerbeispiele lokal prüfen, ohne Konto oder Zustand
  move-test [--ausfuehren]       neue synthetische Probe nur nach ausdrücklicher Freigabe
  move-test --fortsetzen [--ausfuehren]   vorhandene Testmail prüfen, optional Hin- und Rückweg ausführen
  move-test --ersetzen --ausfuehren       neuer Test, wenn der alte Ordner und die Testmail weg sind
  bestand / bestand-hash         Connector-Seiten prüfen und Download-Hashes an eine Version binden
  verbindung                     Anmeldung testen, Ordner, Anzahl und MOVE/UIDPLUS-Fähigkeit anzeigen (nur lesend)
  pruefen [--max 60]             neue Mails aus INBOX und Junk vollständig lesen -> zustand/Pruefliste.json
  lesen --ordner O --uid N [--anhaenge ORDNER]      eine Mail vollständig ausgeben (Text, HTML, Anhänge)
  suchen [--ordner O] [--von X] [--betreff X] [--text X] [--seit JJJJ-MM-TT] [--max 50]  (--max 0 = alle)
  entscheiden --datei D          Entscheidungen zur Prüfliste übernehmen
  korrigieren --ordner O --uid N --entscheidung E --art A --grund G --sha256 H   Entscheidung nachträglich korrigieren
  anhaenge-offen                 behaltene Mails, deren Anhänge noch nicht bearbeitet sind
  anhaenge --ordner O --uid N [--bestand LISTE.json]   Anhänge einer Mail bereitlegen und auf Duplikate prüfen
  ablage-pruefen --pfad P        darf ein Anhang dorthin? Vor dem Kopieren aufrufen, Exit 0 = ja, 1 = gesperrt oder ungültig
  dropbox-hash --datei DATEI     Größe und Dropbox-Hash eines frischen Downloads berechnen
  anhang-fertig --datei D [--rueckdownload DATEI]   Ergebnis je Anhang festhalten; "abgelegt" nur bei passender Dropbox-Prüfsumme,
                                 mit ablageziel: icloud nur mit der zurückgelesenen Datei
  verschieben [--nur-instanz ID] [--ausfuehren]  aussortierte Mails in den Zielordner verschieben
  sortieren [--nur-instanz ID] [--ausfuehren]  behaltene Mails in den je Mail genannten Themenordner bewegen
  vormerken --datei D            Themenordner für schon behaltene Mails nachtragen oder aufheben
  themenordner [--bestaetigen O] erlaubte Themenordner mit ihrem Stand auf dem Server zeigen, ersetzten Ordner bestätigen,
                                 fehlenden Unterordner (Pfad wie Finanzen/Rechnungen) anlegen
  themenordner --aufnehmen O     einen neuen Ordner in die Liste aufnehmen, nur mit themenordner_erweitern: ja
  umraeumen --datei D --ziel O [--gesendete]   Mails aus beliebigen Ordnern nachträglich in einen anderen legen, Vorschau
  umraeumen --ordner O --uid N --ziel O [--gesendete]   dasselbe für eine Mail
  umraeumen --ausfuehren --freigabe ID   die gezeigte Vorschau ausführen, nur nach dem Ja des Nutzers
  zurueckholen [--ordner O] --uid N [--ausfuehren --freigabe ID]  aus dem aktuellen oder früheren Ziel in die INBOX,
                                 eine umgeräumte Mail in den Ordner, aus dem sie kam
  retten --uid N [--ausfuehren --freigabe ID]        eine Mail aus "Junk" in die INBOX retten
  abmelden --ordner O --uid N [--ausfuehren --freigabe ID]  One-Click-Abmeldung (RFC 8058); nur auf ausdrücklichen Zuruf
  abmeldung-eintragen --datei D  Abmeldung eintragen, die im Browser oder durch den Nutzer erfolgt ist
  klaeren --anker                Testmail und MOVE-Nachweis lesend in allen Ordnern prüfen, nennt den nächsten Handgriff
  anker-erneuern [--ausfuehren --freigabe ID]   MOVE-Nachweis wiederherstellen, bewegt höchstens die Testmail
  klaeren [--vorgang ID --als E] abgebrochene Bewegungen nur lesend prüfen und abschließen, bewegt nichts
  freigabe-verwerfen --freigabe ID   ungenutzte Freigabe aus einem Probelauf verwerfen
  abmeldungen [--frist 14]       prüfen, ob trotz Abmeldung Werbung kommt -> zustand/Abmeldebericht.md/.json

Sicherheit:
- Gelesen wird ausschließlich mit BODY.PEEK; der Gelesen-Status bleibt unverändert.
- Aussortieren per UID MOVE aus INBOX/Junk in den Zielordner, Rückholung in die INBOX.
  Kein COPY, STORE, CLOSE oder EXPUNGE zum Verschieben.
- umraeumen bewegt nur Mails, die der Nutzer in der Vorschau gesehen hat, höchstens einmal je Freigabe. Papierkorb, Spam,
  Entwürfe, Sammelansichten und „Zugangsdaten“ sind nie Quelle, Posteingang und Systemordner nie Ziel. Es legt keinen
  Ordner an. In den Zielordner kommen auch hier nur unauffällige Mails. Einzige Ausnahme: Mails aus dem Ordner, den der
  Server als „Gesendet“ kennzeichnet, und nur mit --gesendete.
- Themenordner wählt der Assistent je Mail nach dem Inhalt (zielordner in entscheiden). Dieses Programm kennt dafür
  keine Stichwort-, Absender- oder Betreffregeln und lernt nichts. Es prüft nur die Liste "themenordner".
  Fehlende Ordner legt sortieren beim ersten Gebrauch an, schon benutzte nie von selbst neu. „Zugangsdaten“ ist nie Ziel.
- Der Papierkorb wird nie geleert. Beim Aussortieren bleiben markierte (\\Flagged), gelöschte (\\Deleted) und auffällige Mails liegen.
- Das App-Passwort kommt aus ICLOUD_APP_PASSWORT oder (nach ausdrücklichem Ja) aus zustand/zugang.json (Rechte 600).
  Es wird nie ausgegeben oder protokolliert.
Exit-Codes: 0 = in Ordnung, 1 = gestoppt/Fehler, 2 = Bedienfehler, 3 = weitere Connector-Seite nötig."""
import argparse, base64, binascii, contextlib, datetime as dt, email, email.feedparser, email.policy, email.utils, errno, fcntl, hashlib, hmac, html, http.client
import imaplib, io, ipaddress, json, mimetypes, os, re, secrets, socket, ssl, stat, sys, tempfile, unicodedata, urllib.parse, zipfile, zlib
from collections import deque
from html.parser import HTMLParser
import signal, threading
from time import monotonic, sleep as _schlafen
from pathlib import Path
from zoneinfo import ZoneInfo

import bestand as inventar

VERSION = "2027-01-01.34"
AENDERUNGEN = """2027-01-01.34
  Neue Einstellung ablageziel: dropbox (wie bisher, Standard) oder icloud. Das Programm greift selbst nie auf iCloud Drive
  zu. Der Assistent legt die Datei ab und liest sie zurück, anhang-fertig vergleicht Größe und Inhalt mit dem Anhang.
  Ohne passende zurückgelesene Datei gilt kein Anhang als abgelegt, und sortieren lässt die Mail liegen.
  Neue Einstellung icloud_ausschluss: Ordner in iCloud Drive, in die nie abgelegt wird. Neuer Befehl ablage-pruefen: sagt
  vor dem Kopieren, ob das Ziel gesperrt ist.
  anhaenge kennzeichnet bei icloud mit nachfragen: true, was nach einigen Merkmalen kein vollständiges PDF oder Bild ist.
  Das nur nach dem Ja des Nutzers ablegen.
  Frühere Ablagen in Dropbox bleiben erledigt, außer ihr Vergleich war beim Umstellen noch offen: Dann neu ablegen. Ein
  Dropbox-Bestand setzt keine Ablage in iCloud zurück.
  dropbox_ausschluss versteht auch "Privat/Zugangsdaten" in einem Stück. Bisher war so ein Eintrag wirkungslos.
  Ein wieder geöffneter Anhang hält die Mail auch dann zurück, wenn das Speichern dazwischen abbrach.
  Eine liegengebliebene Arbeitskopie gilt nicht mehr als zurückgelesene Datei.
2027-01-01.33
  retten und zurueckholen bewegen keine Testmail mehr, auch keine aus einem früheren Test und auch ohne MOVE-Nachweis.
  Erkannt wird sie an ihrer Absenderadresse zusammen mit ihrem Betreff oder ihrer Kennung. umraeumen prüft das zusätzlich
  zu seiner bisherigen Regel.
  pruefen stoppt nicht mehr, wenn sich nach einer abgebrochenen Rettung oder Rückholung der frühere Ordner nicht öffnen
  lässt. Liegt genau diese Mail inzwischen im Posteingang, steht sie so lange als ZURÜCKGESTELLT da, höchstens sieben Tage.
  Der Posteingang und der aktuelle Spamordner müssen weiter lesbar sein.
  verschieben und sortieren zählen jede Mail, bevor sie ihre Bewegung senden. Die Höchstgrenze von 20 Mails hält damit auch
  nach einem Absturz.
  Die Vorschau von verschieben und sortieren zeigt Mails aus einem früheren Spamordner nicht mehr als Bewegung, sondern
  nennt nur ihre Zahl.
2026-12-31.32
  Achtung beim Zurücksetzen: Release 16 (2026-12-31.31) holt umgeräumte Mails nicht an ihren Herkunftsort zurück.
  Vorher immer offene Bewegungen mit klaeren abschließen und mit zurueckholen zurücklegen, was zurück soll. Nur mit dem
  Update-Programm zurücksetzen: Eine offene Umräumung hält Release 16 nicht davon ab, andere vorgemerkte Mails zu bewegen.
  Meldete klaeren „Mail wurde nicht bewegt“, vor dem Zurücksetzen 24 Stunden warten. Release 16 kennt diese Pause nicht.
  Neuer Befehl umraeumen: legt schon einsortierte oder ältere Mails nach Vorschau und Freigabe in einen anderen Ordner.
  Quelle ist jeder Ordner außer Papierkorb, Spam, Entwürfen, Sammelansichten und Zugangsdaten. Gesendete Mails nur mit
  --gesendete. Der Posteingang und Systemordner sind kein Ziel, neue Ordner legt der Befehl nicht an.
  zurueckholen bringt eine umgeräumte Mail in den Ordner zurück, aus dem sie kam, nach mehrmaligem Umräumen Schritt für
  Schritt. klaeren schließt auch abgebrochene Umräumungen ab. Kam eine nicht an, bewegt das Programm genau diese Mail
  24 Stunden lang nicht: So lange könnte der Server den Auftrag noch nachholen, und der nächste Lauf erkennt das. Ist die
  Rückkehr einer Mail in den Posteingang ungeklärt, stellt pruefen sie zurück, statt sie als neu anzubieten.
  Die Höchstgrenze von 20 Bewegungen gilt für verschieben, sortieren und umraeumen zusammen, abgebrochene Umräumungen
  zählen mit. Seltene bekannte Grenzen nach verlorenen Versuchen stehen in BETRIEB.md.
  Die Echtheitsprüfung vor dem Zielordner gilt jetzt auch für frühere Zielordner.
2026-12-31.31
  Neuer Befehl klaeren --anker: sucht die Testmail des MOVE-Nachweises lesend in allen Ordnern, nennt genau einen
  Zustand, alle Fundorte und den nächsten Handgriff. Neuer Befehl anker-erneuern: stellt den Nachweis nach Vorschau und
  Freigabe wieder her, mit dem kleinsten nötigen Eingriff. Er bewegt höchstens die Testmail und löscht nichts.
  Nur dieser Befehl zählt Testmails im Papierkorb nicht mit. move-test bleibt so streng wie bisher.
  verbindung zeigt den Stand des Ankers als erste Zeile. Fehlt nur die Testmail, läuft das Verschieben mit Warnung weiter.
  Ordner werden bei lesen, suchen, korrigieren, anhaenge, abmelden und zurueckholen auch dann gefunden, wenn der Server
  Umlaute anders speichert. Passt ein Name auf mehrere Ordner, stoppt jeder dieser Befehle, verbindung nennt sie vorab.
  Dazu zählt auch ein Ordner mit / im Namen neben einem gleich lautenden Unterordner. Im Verlauf steht immer der Name,
  den der Server benutzt. Entscheidungen gelten so auch nach einem Wechsel des Zielordners nur für denselben Ordner.
  Bestätigte Ziel- und Themenordner gehören jetzt auch zum Namen auf dem Server. Nimmt ein gleich aussehender Ordner
  ihren Platz ein, stoppen verschieben und sortieren bis zur neuen Bestätigung.
  Eine vorgemerkte Mail in einem früheren Spamordner hält weder den Lauf noch den Wechsel des Zielordners auf.
  zielordner --umziehen meldet die Testmail nur noch als vorhanden, wenn sie wirklich an ihrer Stelle liegt. Fehlt sie,
  endet der Befehl jetzt mit Exit 1. Den Zielordner bestätigt er trotzdem.
  verbindung warnt, wenn der Zielordner ersetzt und noch nicht bestätigt wurde.
  Nach einer abgebrochenen Abmeldung nennen abmelden und klaeren den passenden Befehl samt Freigabe-ID.
2026-12-30.30
  sortieren legt fehlende Unterordner aus themenordner beim ersten Gebrauch selbst an, samt Oberordnern und vor der
  ersten Bewegung. Fehlt ein schon benutzter Ordner, auch als Oberordner, stoppt der Lauf weiter, ohne etwas
  anzulegen. Neuer Befehl themenordner --aufnehmen: ergänzt genau einen Ordner in der Liste, wenn der Nutzer es mit
  der neuen Einstellung themenordner_erweitern erlaubt hat. einrichten nennt Einträge, die aus der Liste entfallen.
  Der Zielordner für Aussortiertes ist frei wählbar, auch mit den Zeichen für Themenordner. Standard bleibt Gefiltert.
  Ist der bisherige Ordner umbenannt oder gelöscht, sucht zielordner --umziehen die Testmail lesend in allen Ordnern.
  Liegt sie im neuen Zielordner, gilt der MOVE-Nachweis dort weiter. Ist sie nirgends mehr da, ersetzt
  move-test --ersetzen --ausfuehren den Nachweis durch einen neuen Test. verbindung zeigt die Ordner auch dann.
  Namen von Themenordnern dürfen zusätzlich ? ! ( ) [ ] . , + und ' enthalten. Auch mit Python 3.13 getestet.
2026-12-30.29
  Unterordner als Themenordner. Einträge in themenordner dürfen Pfade sein, zum Beispiel Finanzen/Rechnungen,
  in den Einstellungen immer mit „/“. Das Trennzeichen des Postfachs kommt aus der Ordnerliste des Servers.
  Ein Name, der es selbst enthält oder fehlerhaft kodiert ist, wird gemeldet und nie zugeordnet. Fehlende Unterordner legt nur
  themenordner --bestaetigen an, mit allen fehlenden Oberordnern. sortieren stoppt vorher, ohne etwas zu
  bewegen. Die Kennung gilt je vollständigem Pfad. themenordner nennt das Trennzeichen und je Pfad, was fehlt.
  „Zugangsdaten“ ist als Themenordner gesperrt, auch als Teil eines Pfads. Einfache Ordner wie bisher.
2026-12-30.28
  Robuster im Fehlerfall. Das Ausblenden von Anmeldecodes braucht auch bei ungewöhnlichem Text nur noch
  Zeit im Verhältnis zur Länge, vorher konnte eine kleine Mail den Lauf aufhalten. pruefen sichert jede
  Mail einzeln ab: Eine nicht lesbare Mail steht als auffälliger Eintrag mit nicht_lesbar in der
  Prüfliste, ihre Anhänge sind gesperrt. Liefert der Server eine Mail nicht sauber, steht sie unter
  nicht_geliefert und wird beim nächsten Lauf erneut gelesen. retten und zurueckholen lesen den Inhalt
  vor der Verschiebung, danach wird nur noch gespeichert.
  Grenzen für Teile, Tiefe, HTML, Kopfzeilen und Anhangsliste, dazu 15 Sekunden Lesezeit je Mail. Jede
  Kürzung steht in lesehinweise. pruefen teilt --max auf älteste und neueste Mails sowie auf INBOX und
  Junk auf. Meldungen zu defekten Zustandsdateien nennen Datei und nächsten Schritt, UidIndex.json wird
  neu aufgebaut. Verwaiste .tmp-Dateien werden entfernt. entscheiden lehnt falsche Datentypen einzeln ab.
  suchen und abmeldungen überspringen Mails über den Grenzen und melden das Ergebnis als unvollständig.
  Jeder IMAP-Befehl hat eine Gesamtfrist von 1.200 Sekunden, die laufende Bewegungen und Transferklärungen
  nicht unterbricht. Für diese gilt eine eigene Grenze von 1.800 Sekunden. Gelesene Mails bleiben erhalten,
  der nächste Lauf macht weiter. Bei Zeitnot wechseln sich neue und bereits bekannte offene Junk-Mails ab.
  Nach einem Zeitablauf wird die Verbindung nicht weiterverwendet. Bricht die Verbindung beim Verschieben
  ab, klärt der nächste verschieben-Lauf den Verbleib nur lesend, statt dauerhaft gesperrt zu bleiben.
  Führt der Server den MOVE erst danach aus, wird auch das erkannt, bei retten und zurueckholen schon in
  pruefen, bevor die Mail als neu gilt. Neuer Befehl klaeren: schließt jede
  abgebrochene Bewegung ab, auch bei retten und zurueckholen, liest dabei nur und fragt bei unklarem Stand.
  Eine nicht lesbare Mail bleibt auch nach „behalten“ liegen: kein zielordner, kein Einsortieren, auch
  nicht über eine Vormerkung aus einer früheren Version.
  suchen blendet Anmeldecodes auch im Absender aus. Eine volle Platte wird als solche gemeldet.
2026-12-23.27
  Behaltene Mails in Themenordner einsortieren. Neue Einstellung themenordner (erlaubte Ordner, Standard
  leer), zielordner in entscheiden, neue Befehle sortieren, vormerken und themenordner. Den Ordner wählt
  der Assistent je Mail, das Programm prüft nur die Liste. Mails mit offenen Anhängen, \\Flagged oder
  \\Deleted bleiben liegen. Höchstens 20 Bewegungen seit dem letzten pruefen, verschieben und sortieren
  zusammen. Ohne die neue Einstellung bleibt alles wie bisher.
2026-12-19.26
  Absender ohne DMARC-Regel (dmarc=none): Nennt Apple keinen Selektor, gilt die Mail als echt, wenn SPF
  und jedes DKIM-Ergebnis exakt für die Absender- oder Ursprungsdomain bestehen. Unterdomains, übergeordnete
  Domains und Signaturen Dritter reichen dafür nicht. Kein neuer One-Click-Weg.
2026-12-18.25
  Nach dem Antigravity-Bericht zu Release 9: Ein Anhangsjournal aus .23 ohne Kontokennung gilt als fremd,
  wenn nur Mails eines anderen Kontos den Anhang nennen. Eine alte Abmelde-Freigabe ohne Domain lässt
  sich als angenommen klären, ohne Abmeldungen.json zu ändern.
2026-12-18.24
  korrigieren verlangt --sha256. Kontobindung auch für offene Transfers, Anhänge, Abmeldeklärung und
  Übersichten. Gerettete und zurückgeholte Mails werden aus alten Prüflisten nicht neu entschieden,
  zurueckholen findet die Entscheidung über den Zielort. Lernregeln zählen nach einem Schreibfehler
  genau einmal (LernAuftrag.json). freigabe-verwerfen für ungenutzte Freigaben. Abgeschlossene
  Rettungen sperren nicht mehr. Testmail-Umzug prüft den ganzen Ordnerbestand. Lesende Suchen
  erkennen ESEARCH. Junk-Hinweise zählen nicht gegen --max. domains muss eine Liste sein.
  dropbox_ausschluss vergleicht wie der Bestand (NFC, casefold).
2026-12-18.23
  icloud.com und Subdomains der Relay-Domains belegen als Apples Transport keine kodierte
  Ursprungsdomain. Verlaufseinträge eines anderen Kontos zählen auch in entscheiden, lesen,
  anhaenge, retten und zurueckholen nicht als eigene. entscheiden lässt abgeschlossene Mails
  (verschoben, zurückgelegt, gerettet, zurückgeholt) und den Anhangsstand bei gleicher Entscheidung.
2026-12-18.22
  Relay-Adresse mit kodierter Ursprungsdomain: Apples eigene Relay-Nachweise belegen diese Domain
  nicht. korrigieren nur für eine schon entschiedene Mail desselben Kontos, optional --sha256.
  UID-Index und bekannte Einträge an das Konto gebunden. Wiederholtes entscheiden ändert nichts und
  zählt nicht doppelt. Suchfehler vor dem MOVE ist ein Fehler (Exit 1), die Vormerkung bleibt.
  Testmail-Umzug nur bei genau einer Testmail und leerem neuen Ziel. Auffällige Mails: beleg "keiner".
2026-12-18.21
  Anhänge von Mails mit Beleg "apple-relay" dürfen wie bei "absender" bereitgelegt werden
  (Wunsch des Nutzers). Lernregeln und Abmeldung über das Programm bleiben bei "apple-relay"
  gesperrt. Auffällige Mails, auch Hide My Email unter icloud.com, bleiben ganz gesperrt.
2026-12-18.20
  „Mit Apple anmelden“ auch unter der neuen Relay-Domain private.icloud.com (Nachfolger von
  privaterelay.appleid.com). Gleiche Bedingungen für den Beleg "apple-relay". Hide My Email bleibt
  unter icloud.com und erhält diesen Beleg weiterhin nie.
2026-12-18.19
  Relay-Absender: Ursprungsdomain auch mit Endungen außerhalb der festen Liste (z. B. .app).
  „Mit Apple anmelden“ (privaterelay.appleid.com) über Apples Relay ohne Signatur des Absenders:
  urteil ok mit beleg "apple-relay", wenn Apples Signatur From und To deckt, SPF und DMARC für
  privaterelay.appleid.com bestehen und die Relay-Kennung zu To passt. Dann Sortieren erlaubt,
  Anhänge gesperrt, keine Lernregel und keine Abmeldung über das Programm.
2026-12-18.18
  Neuer Befehl update-bereit (nur lesend, ohne Anmeldung) für das Update-Programm: meldet, ob ein
  Transfer, eine Freigabe oder der MOVE-Nachweis mitten in einer Aktion steht.
2026-12-18.17
  MOVE-Probe: Kopf- und Bestandsprüfung vor APPEND, parallele Proben derselben Installation
  sperren. Löschmarkierungen und Zielkennung auch bei Test und Rückbewegungen prüfen.
  Prüfliste und Vormerkungen ans Konto binden. Instanz und erlaubte Art im Sammellauf prüfen.
  Alte offene Vormerkungen erst nach Prüfung mit korrigieren neu bestätigen.
  Offene Transfers und Rückholungen gegenseitig sperren. Testmail auch in Junk schützen.
  Anhangbelege eindeutig lesen und vor dem Aufräumen dauerhaft speichern.
  Zugang: eindeutige JSON-Felder und Base64, Passwortprüfung auch bei vielen Trennzeichen.
  Upload und Ablage getrennt halten, auch Schlüssel in Unterordnern von zustand sperren.
2026-12-18.16
  Korrekturen nach zwei externen Prüfungen von .15: Prüfsumme mit Längenangaben (Verfahren /2, /1 wird
  umgestellt). zugang.json wird streng gelesen (kein Misch- oder Fremdformat). Adresse mit einem
  Passwort wird verworfen und nie vorgeschlagen. Schlüsselordner ohne Symlink, eigener Besitzer, 700.
  Schlüssel nie neben zugang.json. Import und Umstellung unter gemeinsamer Sperre. Testmail auch am
  Inhalt erkannt. Umzug-Abschluss prüft Löschmarkierung und Kopie im alten Ordner, --anlegen erst
  nach der Wiederaufnahme. Zielordner-Kennung per STATUS direkt vor jedem MOVE. LZMA-ZIP ohne Traceback.
2026-12-18.15
  App-Passwort in zustand/zugang.json verschlüsselt (HMAC-SHA256-Strom, Prüfsumme, an die Apple-ID
  gebunden). Schlüssel getrennt in ~/.config/icloud-muse-bridge/schluessel. Klartext-Dateien werden
  beim ersten Lauf umgestellt. verbindung zeigt die Art des Zugangs.
2026-12-18.14
  Korrekturen nach externer Prüfung: Zielordner-Kennung vor jedem MOVE und im COPYUID geprüft.
  zurueckholen sperrt Systemordner und die Testmail. Frühere Zielordner auch ohne lokalen Nachweis.
  Umzug-Abschluss prüft die Testmail lesend. Zugangsimport: ohne Symlinks über einen Deskriptor
  gelesen, nur echte Mac-Beidateien ignoriert, Passwort in der Adresse abgelehnt, Adresse höchstens
  254 Zeichen, kaputte ZIP ohne Traceback, angezeigt nur Anfangsbuchstabe und Apple-Domain.
2026-12-18.13
  zielordner --umziehen nimmt die Testmail in den neuen Zielordner mit (Journal, wiederaufnehmbar).
  Danach braucht der alte Ordner nicht mehr zu bestehen. verschieben legt keinen Ordner mehr an und
  stoppt, wenn der Zielordner fehlt oder ersetzt wurde (Kennung in Zielordner.json).
  zugang --einlesen übernimmt die hochgeladene Zugangsdatei (ZIP oder JSON) nach zustand/zugang.json (600).
2026-12-18.12
  Zielordner auch nach dem MOVE-Test änderbar. Der Nachweis bleibt am Ordner mit der Testmail
  (testordner), kein neuer Test, keine zweite Testmail. Frühere Zielordner werden weiter überwacht,
  zurueckholen --ordner holt auch aus ihnen zurück. Wechsel nur ohne offene Vormerkungen.
2026-12-18.11
  Einrichtung per Dialog: einrichten --fragen/--zeigen/--speichern. Neue Einstellungen sortieren
  (aus/vorschlagen/automatisch), aussortieren (Arten) und zielordner (eigener Name, auch mit Umlauten).
  zielordner [--anlegen] übernimmt einen vorhandenen Ordner oder legt ihn an. Nach dem MOVE-Test bleibt
  der Zielordner fest. Ohne die neuen Schlüssel gilt das bisherige Verhalten.
2026-12-17.10
  Echtheit bei direkter Zustellung: SPF darf für eine Bounce-Subdomain oder einen Weiterleiter (SRS)
  bestehen, wenn DKIM exakt für die From-Domain besteht. Vorher Fehlalarm, z. B. Bank-Newsletter, Apple über Weiterleitung.
  bestand/bestand-hash übernehmen dropbox_ausschluss aus einstellungen.json (in .9 fehlte das; anhaenge lehnte die Liste dann ab).
2026-12-17.9
  Persönliche Werte nicht mehr im Code: Konto, Name, immer_behalten und dropbox_ausschluss
  kommen aus zustand/einstellungen.json (Vorlage einstellungen.example.json) oder ICLOUD_KONTO.
  Ohne eingerichtetes Konto keine Anmeldung. Verhalten sonst unverändert.
2026-12-17.8
  M1: Automatisches Zurücklegen beim Aussortieren journalisiert vor_ruecklegen/ruecklegen_bestaetigt und endet als zurueckgelegt ohne Transferrest.
  M2/N2: retten und zurueckholen erlauben \\Flagged vorab und legen bei Markierung nicht zurück.
  M4: One-Click-POST nutzt bei gesetztem https_proxy den CONNECT-Tunnel an die geprüfte IP und unterscheidet nicht_gesendet/unklar inkl. abmelden --klaeren.
  R1–R3: \\Deleted-Übersprünge bleiben offen; geprüfte Nicht-Verschiebungen setzen Freigaben auf abgebrochen; Quellalarm behält wahren Zielstatus und verbraucht Freigabe.
2026-12-17.7
  N1: Vor jedem regulären MOVE und Zurücklegen Prüfung auf fremde \\Deleted-Mails im Quellordner.
  Quellbestands-Nachkontrolle nach MOVE stoppt den laufenden Durchgang bei unerwartet fehlender UID.
  verbindung zeigt \\Deleted-Anzahlen je überwachtem Ordner; verschieben meldet Übersprünge je Ordner.
2026-12-17.6
  abmeldungen lädt zuerst nur Kopfzeilen und die ganze Mail nur bei passendem Absender oder List-ID.
2026-12-17.5
  Leere UID SEARCH ohne SEARCH-Zeile (iCloud, imaplib [None]) gilt als „kein Treffer“.
  Betrifft Wiederaufnahme, Quellprüfung nach jedem Test-MOVE, Sperre vor APPEND und Selbstprüfung.
  Quellprüfung nach dem Test-MOVE zusätzlich per UID FETCH.
2026-12-17.4
  Gleiche COPYUID-, APPENDUID- und UIDVALIDITY-Angaben zählen als eine. Abweichende sperren weiterhin.
  \\Recent gilt nicht mehr als Änderung einer Mail. Alle anderen Flags und MODSEQ bleiben Pflicht.
  move-test --ausfuehren sucht vor jedem APPEND lesend in allen Ordnern nach einer früheren Testmail.
  move-test --fortsetzen meldet lesend, ob diese Suche die vorhandene Testmail findet.
  test_icloud_realistisch.py mitinstallieren.
2026-12-17.3
  move-test --fortsetzen sucht die Testmail über die vollständige Message-ID (<Kennung@example.invalid>).
2026-12-17.2
  Nur bei APPEND der Testmail ist ein zusätzliches CRLF am Ende zulässig.
  move-test --fortsetzen prüft die vorhandene Testmail lesend. Nie ein zweites APPEND.
  Nur mit zusätzlichem --ausfuehren werden beide Test-MOVEs versucht.
2026-12-17.1
  --vorab prüft sechs Headerfälle offline. header_fixtures.json und bestand.py mitinstallieren.
  UID MOVE braucht CAPABILITY oder einen eigenen erfolgreichen move-test.
  Keine Übernahme früherer Server-Ausnahmen. Bestehende Journale aufbewahren.
  Bestandsformat v1 prüft ID und Revision für nachgeladene Hashes.
  Bei einer Einzelaktion die instanz_id vor der Entscheidung aus der Prüfliste sichern.
2026-12-16.7
  Direkte iCloud-Zustellung mit eindeutiger DKIM-Zuordnung ohne header.s.
"""
# Persönliche Einstellungen kommen aus zustand/einstellungen.json (siehe
# einstellungen.example.json) bzw. ICLOUD_KONTO. Die Werte hier sind neutrale Vorgaben.
KONTO = "name@example.invalid"
NUTZER = "Nutzer"  # Name in Meldungen, z. B. "wartet auf <Name>"
HOST, PORT = "imap.mail.me.com", 993
ZIEL_STANDARD = "Gefiltert"
ZIEL = ZIEL_STANDARD
QUELLEN = ("INBOX", "Junk")
UEBERWACHT = ("INBOX", "Junk", ZIEL, "Deleted Messages")
MAX_VERSCHIEBEN = 20
MAX_NICHT_GELIEFERT = 20  # danach liest pruefen in diesem Lauf keine weiteren Mails
TEXT_LIMIT = 6000
KOPF_LIMIT = 512
MAX_TEILE = 128
MAX_TIEFE = 16
MAX_ANHAENGE = 100
MAX_HTML = 1048576
MAX_LESEZEIT = 15.0
MAX_LAUFZEIT = 1200.0
MAX_NACHFRIST = 1800.0  # für eine begonnene Bewegung oder Klärung, solange die Gesamtfrist ruht
_DEKODIERTE_KOEPFE = frozenset({
    "from", "to", "cc", "subject", "date", "message-id",
    "list-id", "list-unsubscribe", "list-unsubscribe-post",
})
BERLIN = ZoneInfo("Europe/Berlin")
WERBUNG = {"werbung", "newsletter", "umfrage", "gewinnspiel", "social"}
BEHALTEN_ARTEN = {"persoenlich", "rechnung", "beleg", "bestellung", "vertrag", "frist",
                  "behoerde", "sicherheit", "konto", "vorgang"}
ARTEN = WERBUNG | BEHALTEN_ARTEN | {"code", "spam", "sonstiges"}
PUBLIC_SUFFIX_2 = {
    "co.uk", "org.uk", "ac.uk", "gov.uk", "me.uk", "net.uk", "ltd.uk", "plc.uk",
    "com.au", "net.au", "org.au", "edu.au", "gov.au",
    "co.jp", "ne.jp", "or.jp", "ac.jp", "go.jp", "ed.jp",
    "com.br", "net.br", "org.br", "co.nz", "net.nz", "org.nz", "co.za", "org.za",
    "co.at", "or.at", "gv.at", "ac.at", "com.tr", "net.tr", "org.tr", "com.mx",
    "co.in", "net.in", "org.in", "com.cn", "net.cn", "org.cn", "co.kr", "or.kr",
    "com.sg", "com.hk", "co.il", "org.il", "com.es", "nom.es", "org.es",
    "com.pl", "net.pl", "org.pl", "com.ar", "com.tw", "org.tw", "net.tw", "idv.tw",
    "com.ua", "co.th", "co.id", "web.id", "com.my", "com.ph", "com.vn", "com.eg", "com.sa",
}
_GENERIC_2LD = {
    "co", "com", "org", "net", "gov", "edu", "ac", "mil", "sch", "gob", "gv",
    "or", "ne", "go", "ed", "gr", "ad", "lg", "id", "nom", "ltd", "plc", "ind", "gen", "biz", "info", "web",
}
# Absender-Domains (Bestandteile), die nie aussortiert werden. Einstellbar über "immer_behalten".
IMMER_BEHALTEN_STANDARD = ("elster", "finanzamt", "finanzverwaltung")


def _behalten_muster(namen):
    teile = "|".join(re.escape(str(n).strip().lower()) for n in namen if str(n).strip())
    return re.compile(rf"(^|[.\-])({teile})([.\-]|$)") if teile else re.compile(r"(?!)")


IMMER_BEHALTEN = _behalten_muster(IMMER_BEHALTEN_STANDARD)

# Aussortieren steuern. Einstellbar über "sortieren", "aussortieren" und "zielordner".
#   aus          nur lesen und berichten, nichts wird zum Verschieben vorgemerkt
#   vorschlagen  Vorschläge werden vorgemerkt, verschoben wird nur einzeln mit --nur-instanz
#   automatisch  vorgemerkte Mails werden im Lauf verschoben (bisheriges Verhalten)
SORTIER_MODI = ("aus", "vorschlagen", "automatisch")
SORTIEREN = "automatisch"
AUSSORTIERBAR = frozenset(ARTEN - BEHALTEN_ARTEN)
AUSSORTIEREN = AUSSORTIERBAR
TESTORDNER = None        # Ordner mit der Testmail; ohne Eintrag der Zielordner
THEMENORDNER = ()        # erlaubte Ordner für behaltene Mails, einstellbar über "themenordner"
FRUEHERE_ZIEL = ()       # frühere Zielordner: Zurückholen und Abmelde-Überwachung
_RESERVIERTE_ORDNER = {"inbox", "junk", "spam", "deleted messages", "trash", "papierkorb",
                       "sent messages", "sent", "gesendet", "drafts", "entwürfe", "archive",
                       "archiv", "notes", "notizen", "outbox"}


PFAD = "/"               # Trennzeichen in Einstellungen und Entscheidungen. Das des Servers kommt aus LIST.
MAX_EBENEN = 8
MAX_THEMEN = 50
_THEMENZEICHEN = r"0-9A-Za-zÄÖÜäöüß_&?!()\[\],+'\-"  # „-“ maskiert: Sonst wäre es mit dem nächsten Zeichen ein Bereich.
_THEMENNAME = re.compile(rf"[{_THEMENZEICHEN}](?:[{_THEMENZEICHEN}. ]{{0,62}}[{_THEMENZEICHEN}.])?")  # je Ebene
_NIE_THEMA = {"zugangsdaten"}  # nie Themenordner, auf keiner Ebene eines Pfads


def testordner():
    """Der MOVE-Nachweis bleibt an den Ordner gebunden, in dem die Testmail liegt."""
    return TESTORDNER or ZIEL


def zielname_pruefen(name):
    """Frei wählbarer Ordner auf oberster Ebene, Zeichen wie bei Themenordnern."""
    if not isinstance(name, str):
        raise Stopp("zielordner muss ein Text sein.")
    name = unicodedata.normalize("NFC", name)
    if not _THEMENNAME.fullmatch(name):
        raise Stopp("zielordner: 1 bis 64 Zeichen, nur Buchstaben, Ziffern, Leerzeichen und - _ & ? ! ( ) [ ] . , + ', "
                    "ohne Unterordner, ohne Punkt am Anfang und ohne Leerzeichen am Anfang oder Ende.")
    if name.casefold() in _RESERVIERTE_ORDNER:
        raise Stopp(f"„{name}“ ist ein Systemordner und kann nicht Zielordner sein.")
    return name


def themennamen_pruefen(liste):
    """Ordnernamen oder Pfade mit „/“, je Ebene nach _THEMENNAME. Höchstens 50."""
    if not isinstance(liste, list) or len(liste) > MAX_THEMEN or not all(isinstance(n, str) for n in liste):
        raise Stopp(f"themenordner muss eine Liste mit höchstens {MAX_THEMEN} Ordnernamen sein.")
    namen = tuple(unicodedata.normalize("NFC", n) for n in liste)
    schreibweise = {}
    for n in namen:
        teile = n.split(PFAD)
        # Systemordner gibt es nur auf oberster Ebene. Darunter schützen die Merkmale des Servers.
        if (len(teile) > MAX_EBENEN or not all(_THEMENNAME.fullmatch(t) for t in teile)
                or teile[0].casefold() in _RESERVIERTE_ORDNER):
            raise Stopp(f"themenordner: „{n}“ ist kein zulässiger Name (1 bis 64 Zeichen, nur Buchstaben, Ziffern, "
                        "Leerzeichen und - _ & ? ! ( ) [ ] . , + ', kein Punkt am Anfang, kein Systemordner). Unterordner als Pfad mit „/“, "
                        f"höchstens {MAX_EBENEN} Ebenen.")
        if any(t.casefold() in _NIE_THEMA for t in teile):
            raise Stopp(f"themenordner: „{n}“ ist gesperrt. „Zugangsdaten“ ist nie Ziel, auch nicht als Teil eines Pfads.")
    if len({n.casefold() for n in namen}) != len(namen):
        raise Stopp("themenordner nennt einen Ordner doppelt.")
    for n in namen:
        teile = n.split(PFAD)
        for i in range(1, len(teile) + 1):
            stufe = PFAD.join(teile[:i])
            if schreibweise.setdefault(stufe.casefold(), stufe) != stufe:
                raise Stopp(f"themenordner nennt „{stufe}“ in zwei Schreibweisen.")
    return namen


APPLE_AUTH_HOSTS = ("icloud.com", "me.com", "apple.com")
_TEST_TRANSPORT = None  # Nur die lokale Testsuite setzt eine Testverbindung ein.
imaplib._MAXLINE = max(imaplib._MAXLINE, 10_000_000)


class Stopp(Exception):
    pass


class MailUnlesbar(Stopp):
    """Der Server liefert genau diese eine Mail nicht sauber. Die Verbindung selbst ist in Ordnung."""


class ZielErsetzt(Stopp):
    """Zielordner zwischen Prüfung und MOVE ersetzt. Beendet den ganzen Lauf."""


class LaufzeitAbgelaufen(Stopp):
    """Gesamtfrist eines IMAP-Laufs ist abgelaufen."""


_FRIST_MELDUNG = "Gesamtfrist für diesen Lauf abgelaufen. Verbindung getrennt, später erneut versuchen."


# ---------- Dateien ----------
class Zustandsfehler(Stopp):
    """Eine lokale Zustandsdatei ist nicht nutzbar. Mit dem Postfach hat das nichts zu tun."""


def _zustandsfehler(pfad, grund="ist beschädigt oder nicht lesbar"):
    """Fehlermeldung mit Dateiname und nächstem Schritt, ohne Dateiinhalte auszugeben."""
    name = pfad.name
    if name == "Pruefliste.json":
        schritt = "Mit pruefen neu erstellen."
    elif name == "einstellungen.json":
        schritt = "Datei prüfen oder mit einrichten --speichern neu schreiben."
    elif name == "zugang.json":
        schritt = "Zugangsdatei prüfen oder mit zugang --einlesen neu übernehmen."
    else:
        schritt = f"Datei manuell prüfen oder aus Sicherung wiederherstellen, {name} nicht löschen."
    return Zustandsfehler(f"{name} {grund}. {schritt}")


def lade(pfad, ersatz):
    if pfad.is_symlink():
        raise _zustandsfehler(pfad, "darf kein Symlink sein")
    if not pfad.exists():
        return ersatz
    try:
        daten = inventar.read(pfad)
    except (OSError, ValueError, inventar.Fehler):
        raise _zustandsfehler(pfad) from None
    if isinstance(ersatz, dict):
        if not isinstance(daten, dict):
            raise _zustandsfehler(pfad, "hat kein gültiges JSON-Objekt")
        if pfad.name in ("Verlauf.json", "Freigaben.json", "AnhangJournal.json", "Lernregeln.json"):
            if not all(isinstance(v, dict) for v in daten.values()):
                raise _zustandsfehler(pfad, "hat ein ungültiges Format")
        elif pfad.name in ("Pruefliste.json", "Abmeldungen.json"):
            if (not isinstance(daten.get("eintraege", []), list)
                    or not all(isinstance(x, dict) for x in daten.get("eintraege", []))):
                raise _zustandsfehler(pfad, "hat ein ungültiges Format")
        elif pfad.name == "Altbestand.json":
            if not isinstance(daten.get("sha256", []), list):
                raise _zustandsfehler(pfad, "hat ein ungültiges Format")
    return daten


def schreibe(pfad, inhalt):
    """Atomar schreiben, damit ein Abbruch nie eine halbe Zustandsdatei hinterlässt."""
    daten = inhalt if isinstance(inhalt, str) else json.dumps(inhalt, ensure_ascii=False, indent=1)
    fd, tmp = tempfile.mkstemp(dir=pfad.parent, prefix=".tmp-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", errors="replace") as f:
            f.write(daten)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, 0o600)
        os.replace(tmp, pfad)
        # Auch den neuen Verzeichniseintrag vor dem nächsten IMAP-Schritt sichern.
        parent = os.open(pfad.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(parent)
        finally:
            os.close(parent)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def _raeume_tmp_auf(zustand):
    """Entfernt verwaiste eigene reguläre .tmp-*-Dateien unter der Laufsperre (keine Symlinks)."""
    try:
        zfd = os.open(zustand / ".zugang.sperre", os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    except OSError:
        return
    try:
        try:
            fcntl.flock(zfd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return
        uid = os.getuid()
        with os.scandir(zustand) as eintraege:
            for eintrag in eintraege:
                if not eintrag.name.startswith(".tmp-"):
                    continue
                try:
                    info = os.lstat(eintrag.path)
                    if not stat.S_ISLNK(info.st_mode) and stat.S_ISREG(info.st_mode) and info.st_uid == uid:
                        os.unlink(eintrag.path)
                except OSError:
                    continue
    finally:
        os.close(zfd)


@contextlib.contextmanager
def sperre(zustand):
    with os.fdopen(os.open(zustand / "lauf.sperre", os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW, 0o600), "a", encoding="utf-8") as f:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise Stopp("Ein anderer Lauf ist bereits aktiv. Nichts geändert.")
        _raeume_tmp_auf(zustand)
        yield


def einstellungen_anwenden(daten):
    """Übernimmt persönliche Einstellungen (Konto, Name, Schutzlisten, Aussortieren)."""
    global KONTO, NUTZER, IMMER_BEHALTEN, _DROPBOX, ZIEL, UEBERWACHT, SORTIEREN, AUSSORTIEREN
    global TESTORDNER, FRUEHERE_ZIEL, THEMENORDNER, ABLAGEZIEL, _ICLOUD
    if not isinstance(daten, dict):
        raise Stopp("einstellungen.json muss ein JSON-Objekt sein.")
    if daten.get("konto"):
        KONTO = str(daten["konto"]).strip()
    if daten.get("name"):
        NUTZER = str(daten["name"]).strip()
    if "immer_behalten" in daten:
        if not isinstance(daten["immer_behalten"], list):
            raise Stopp("immer_behalten muss eine Liste sein.")
        IMMER_BEHALTEN = _behalten_muster(daten["immer_behalten"])
    if "dropbox_ausschluss" in daten:
        liste = daten["dropbox_ausschluss"]
        if not isinstance(liste, list) or not all(isinstance(x, list) for x in liste):
            raise Stopp("dropbox_ausschluss muss eine Liste von Pfadlisten sein.")
        _DROPBOX = _dropbox_spec(liste)
    if "icloud_ausschluss" in daten:
        liste = daten["icloud_ausschluss"]
        _ausschluss_pruefen("icloud_ausschluss", liste)
        _ICLOUD = inventar.Spec("icloud", "/", exclude=_dropbox_spec(liste).exclude)
    if "ablageziel" in daten:
        if daten["ablageziel"] not in ABLAGEZIELE:
            raise Stopp("ablageziel muss " + " oder ".join(ABLAGEZIELE) + " sein.")
        ABLAGEZIEL = daten["ablageziel"]
    if "zielordner" in daten:
        ZIEL = zielname_pruefen(daten["zielordner"])
    if "testordner" in daten:
        TESTORDNER = zielname_pruefen(daten["testordner"])
    if "fruehere_zielordner" in daten:
        liste = daten["fruehere_zielordner"]
        if not isinstance(liste, list) or len(liste) > 20:
            raise Stopp("fruehere_zielordner muss eine Liste mit höchstens 20 Ordnern sein.")
        FRUEHERE_ZIEL = tuple(zielname_pruefen(x) for x in liste)
    if {"zielordner", "testordner", "fruehere_zielordner"} & set(daten):
        UEBERWACHT = tuple(dict.fromkeys(("INBOX", "Junk", ZIEL, "Deleted Messages", testordner(), *FRUEHERE_ZIEL)))
    if "themenordner" in daten:
        THEMENORDNER = themennamen_pruefen(daten["themenordner"])
    if {n.split(PFAD)[0].casefold() for n in THEMENORDNER} & {n.casefold() for n in (ZIEL, testordner(), *FRUEHERE_ZIEL)}:
        raise Stopp("Ein Themenordner darf nicht zugleich aktueller oder früherer Zielordner für Aussortiertes sein "
                    "und nicht darunter liegen.")
    if daten.get("themenordner_erweitern", "nein") not in ("ja", "nein"):
        raise Stopp("themenordner_erweitern muss ja oder nein sein.")
    if "sortieren" in daten:
        if daten["sortieren"] not in SORTIER_MODI:
            raise Stopp("sortieren muss " + ", ".join(SORTIER_MODI) + " sein.")
        SORTIEREN = daten["sortieren"]
    if "aussortieren" in daten:
        liste = daten["aussortieren"]
        if (not isinstance(liste, list) or not all(isinstance(x, str) for x in liste)
                or not set(liste) <= AUSSORTIERBAR):
            raise Stopp("aussortieren erlaubt nur: " + ", ".join(sorted(AUSSORTIERBAR)) + ".")
        AUSSORTIEREN = frozenset(liste)


def einstellungen_laden(zustand):
    """zustand/einstellungen.json (optional) und ICLOUD_KONTO übernehmen."""
    pfad = zustand / "einstellungen.json"
    if pfad.is_symlink():
        raise Stopp("einstellungen.json darf kein Symlink sein.")
    if pfad.is_file():
        try:
            einstellungen_anwenden(json.loads(pfad.read_text(encoding="utf-8")))
        except ValueError:
            raise Stopp("einstellungen.json ist kein gültiges JSON. Datei prüfen oder mit einrichten --speichern neu schreiben.") from None
    if os.environ.get("ICLOUD_KONTO"):
        einstellungen_anwenden({"konto": os.environ["ICLOUD_KONTO"]})


ZUGANG_ART = "unbekannt"


def _zf(text):
    return Stopp(text)


def _zugang_roh(pfad):
    """zugang.json ohne Symlink über einen Deskriptor lesen: eigene reguläre Datei, 600, ein Link, höchstens 4 KiB."""
    if pfad.parent.is_symlink() or pfad.is_symlink() or not pfad.is_file():
        raise Stopp("Kein App-Passwort. Zugangsdatei hochladen und mit zugang --einlesen übernehmen "
                    "(oder ICLOUD_APP_PASSWORT setzen).")
    with os.fdopen(os.open(pfad, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as f:
        info = os.fstat(f.fileno())
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                or info.st_nlink != 1 or info.st_mode & 0o077 or info.st_size > 4096):
            raise Stopp("Nur eine eigene reguläre zugang.json ohne weitere Links und mit Rechten 600 ist zulässig.")
        return f.read(4097)


def passwort(zustand):
    global ZUGANG_ART
    wert = os.environ.get("ICLOUD_APP_PASSWORT", "")
    if wert:
        # Hat Vorrang; eine vorhandene zugang.json wird dann weder gelesen noch umgestellt.
        ZUGANG_ART = "ICLOUD_APP_PASSWORT"
        wert = re.sub(r"\s", "", wert)
        if not _APP_KENNWORT.fullmatch(wert):
            raise Stopp("Erwartet wird ein app-spezifisches Passwort (16 bis 19 Zeichen), nicht das Apple-ID-Kennwort.")
        return wert
    ZUGANG_ART = "unbekannt"
    pfad = zustand / "zugang.json"
    _schluessel_getrennt(pfad)
    roh = _zugang_roh(pfad)
    try:
        daten = _zugang_json(roh)
    except (UnicodeDecodeError, ValueError):
        raise Stopp("zugang.json ist kein gültiges JSON. Zugangsdatei prüfen oder mit zugang --einlesen neu übernehmen.") from None
    nutzer, wert, neu = _zugang_auswerten(daten, lambda: _schluessel(False))
    klartext = "app_kennwort_verschluesselt" not in daten
    ZUGANG_ART = "Klartext" if klartext else "verschlüsselt"
    if neu:
        _zugang_umstellen(pfad, roh, nutzer, wert, klartext)
    return wert


def _zugang_umstellen(pfad, roh, nutzer, kennwort, klartext):
    """Klartext, Verfahren /1 oder eine Adresse mit Passwort einmalig neu verschlüsselt schreiben.

    Nur unter der Zugangssperre und nur, wenn die Datei seit dem Lesen unverändert ist (sonst gilt der
    neuere Import). Scheitert das, läuft alles weiter wie bisher.
    """
    global ZUGANG_ART
    try:
        with _zugang_sperre(pfad.parent):
            if _zugang_roh(pfad) != roh:
                ZUGANG_ART = "verschlüsselt (inzwischen neu eingelesen)"
                return
            neu = json.dumps(_zugang_verschluesselt(nutzer, kennwort, pfad), ensure_ascii=False, indent=1)
            if len(neu.encode("utf-8")) > 4096:
                raise Stopp("verschlüsselte Fassung wäre größer als 4 KiB")
            schreibe(pfad, neu)
        ZUGANG_ART = "verschlüsselt (eben umgestellt)"
    except (Stopp, OSError) as ex:
        try:
            ersetzt = _zugang_roh(pfad) != roh
        except (Stopp, OSError):
            ersetzt = False
        if ersetzt:
            # Datei ist schon ersetzt, nur ein späterer Schritt (z. B. Verzeichnis-Sync) scheiterte.
            ZUGANG_ART = "verschlüsselt (eben umgestellt)"
        elif klartext:
            ZUGANG_ART = "Klartext"
            print(f"Hinweis: zugang.json bleibt im Klartext ({type(ex).__name__}).", file=sys.stderr)
        else:
            print(f"Hinweis: zugang.json nicht neu verschlüsselt ({type(ex).__name__}).", file=sys.stderr)


def _zugang_verschluesselt(nutzer, kennwort, ziel=None):
    if ziel is not None:
        _schluessel_getrennt(ziel)
    return {"format": 2, "apple_id": nutzer,
            "app_kennwort_verschluesselt": kennwort_verschluesseln(kennwort, nutzer, _schluessel(True))}


# ---------- App-Passwort verschlüsselt ablegen ----------
# Schützt vor versehentlichem Anzeigen von zugang.json und vor Kopien von zustand/. Der Schlüssel
# liegt getrennt davon im Benutzerprofil. Wer beide Dateien lesen kann, kann entschlüsseln.
_KRYPTO_VERFAHREN = "hmac-sha256-ctr/2"
_KRYPTO_VERFAHREN_ALT = "hmac-sha256-ctr/1"  # nur noch lesen; wird beim nächsten Lauf auf /2 umgestellt
_KRYPTO_KONTEXT = b"icloud-muse-bridge/zugang/1\0"
_APP_KENNWORT = re.compile(r"[A-Za-z0-9-]{16,19}")
_ADRESSE = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")


def _schluessel_pfad():
    p = os.environ.get("ICLOUD_MUSE_SCHLUESSEL")
    if p:
        return Path(p)
    if os.environ.get("ICLOUD_MAIL_TESTMODUS") == "1":
        return None
    return Path.home() / ".config" / "icloud-muse-bridge" / "schluessel"


def _schluesselordner(pfad, anlegen):
    """Ordner der Schlüsseldatei ohne Symlink öffnen. Nur ein eigener Ordner; offene Rechte werden auf 700 gesetzt."""
    if anlegen:
        try:
            pfad.parent.mkdir(mode=0o700, parents=True)
        except FileExistsError:
            pass
    try:
        dfd = os.open(pfad.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    except FileNotFoundError:
        raise
    except OSError:
        raise _zf("Schlüsselordner ist ein Symlink oder nicht lesbar.") from None
    try:
        info = os.fstat(dfd)
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid():
            raise _zf("Schlüsselordner gehört nicht diesem Benutzer.")
        if info.st_mode & 0o077:
            os.fchmod(dfd, 0o700)
    except BaseException:
        os.close(dfd)
        raise
    return dfd


def _schluessel_lesen(dfd, name):
    fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=dfd)
    with os.fdopen(fd, "rb") as f:
        info = os.fstat(f.fileno())
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                or info.st_mode & 0o077 or info.st_size != 32):
            raise _zf("Schlüsseldatei ungültig (eigene Datei, Rechte 600, genau 32 Byte).")
        k = f.read(33)
    if len(k) != 32:
        raise _zf("Schlüsseldatei ungültig.")
    return k


def _schluessel(erzeugen):
    """Schlüssel lesen. Mit erzeugen=True einmalig anlegen; os.link verhindert ein halbes oder doppeltes Anlegen."""
    pfad = _schluessel_pfad()
    if pfad is None:
        raise _zf("Im Testmodus ist ICLOUD_MUSE_SCHLUESSEL erforderlich.")
    fehlt = ("Schlüssel für die Zugangsdaten fehlt. Zugangsdatei neu hochladen und "
             "mit zugang --einlesen übernehmen.")
    try:
        dfd = _schluesselordner(pfad, erzeugen)
    except FileNotFoundError:
        raise _zf(fehlt) from None
    except OSError:
        raise _zf("Schlüsselordner konnte nicht angelegt werden.") from None
    try:
        try:
            return _schluessel_lesen(dfd, pfad.name)
        except FileNotFoundError:
            if not erzeugen:
                raise _zf(fehlt) from None
        except OSError:
            raise _zf("Schlüsseldatei nicht lesbar oder ein Symlink.") from None
        try:
            tmp = ".tmp-" + secrets.token_hex(8)
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=dfd)
            try:
                with os.fdopen(fd, "wb") as f:
                    f.write(secrets.token_bytes(32))
                    f.flush()
                    os.fsync(f.fileno())
                try:
                    os.link(tmp, pfad.name, src_dir_fd=dfd, dst_dir_fd=dfd)
                except FileExistsError:
                    pass  # ein anderer Lauf war schneller, dessen Schlüssel gilt
            finally:
                os.unlink(tmp, dir_fd=dfd)
            os.fsync(dfd)
            return _schluessel_lesen(dfd, pfad.name)
        except OSError:
            raise _zf("Schlüsseldatei konnte nicht angelegt werden.") from None
    finally:
        os.close(dfd)


def _schluessel_getrennt(ziel):
    """Der Schlüssel darf nie die Zugangsdatei sein oder neben ihr liegen (sonst überschreibt ein Import ihn)."""
    p = _schluessel_pfad()
    if p is None:
        return
    k, z = os.path.realpath(p), os.path.realpath(ziel)
    if os.path.commonpath((k, os.path.dirname(z))) == os.path.dirname(z):
        raise _zf("Der Schlüssel darf nicht im Ordner der Zugangsdaten liegen. ICLOUD_MUSE_SCHLUESSEL prüfen. "
                  "Nichts geändert.")


def _teilschluessel(k, zweck):
    return hmac.new(k, _KRYPTO_KONTEXT + zweck, hashlib.sha256).digest()


def _schluesselstrom(k, nonce, laenge):
    strom = bytearray()
    zaehler = 0
    while len(strom) < laenge:
        strom += hmac.new(k, nonce + zaehler.to_bytes(8, "big"), hashlib.sha256).digest()
        zaehler += 1
    return bytes(strom[:laenge])


def _kennwort_mac(k, nonce, nutzer, geheim, verfahren=_KRYPTO_VERFAHREN):
    n = nutzer.encode("utf-8")
    if verfahren == _KRYPTO_VERFAHREN_ALT:
        return hmac.new(_teilschluessel(k, b"mac"), nonce + n + b"\0" + geheim, hashlib.sha256).digest()
    # /2: Felder mit Längenangabe, damit sich Apple-ID und Geheimtext nicht gegeneinander verschieben lassen.
    inhalt = nonce + len(n).to_bytes(4, "big") + n + len(geheim).to_bytes(4, "big") + geheim
    return hmac.new(_teilschluessel(k, b"mac/2"), inhalt, hashlib.sha256).digest()


def kennwort_verschluesseln(kennwort, nutzer, k):
    nonce = secrets.token_bytes(16)
    klar = kennwort.encode("utf-8")
    geheim = bytes(a ^ b for a, b in zip(klar, _schluesselstrom(_teilschluessel(k, b"enc"), nonce, len(klar))))
    zeichen = lambda b: base64.b64encode(b).decode("ascii")
    return {"verfahren": _KRYPTO_VERFAHREN, "nonce": zeichen(nonce), "daten": zeichen(geheim),
            "mac": zeichen(_kennwort_mac(k, nonce, nutzer, geheim))}


def kennwort_entschluesseln(v, nutzer, k):
    try:
        if (not isinstance(v, dict) or set(v) != {"verfahren", "nonce", "daten", "mac"}
                or v["verfahren"] not in (_KRYPTO_VERFAHREN, _KRYPTO_VERFAHREN_ALT)):
            raise ValueError
        nonce, geheim, mac = (base64.b64decode(v[x], validate=True) for x in ("nonce", "daten", "mac"))
        for feld, wert in (("nonce", nonce), ("daten", geheim), ("mac", mac)):
            if v[feld] != base64.b64encode(wert).decode("ascii"):
                raise ValueError
        if len(nonce) != 16 or len(mac) != 32 or not 0 < len(geheim) <= 64:
            raise ValueError
    except (KeyError, TypeError, ValueError, binascii.Error):
        raise _zf("Verschlüsselte Zugangsdaten beschädigt. Zugangsdatei neu hochladen.") from None
    if not hmac.compare_digest(mac, _kennwort_mac(k, nonce, nutzer, geheim, v["verfahren"])):
        raise _zf("Zugangsdaten passen nicht zum Schlüssel oder wurden verändert. "
                  "Zugangsdatei neu hochladen.")
    klar = bytes(a ^ b for a, b in zip(geheim, _schluesselstrom(_teilschluessel(k, b"enc"), nonce, len(geheim))))
    try:
        return klar.decode("utf-8")
    except UnicodeDecodeError:
        raise _zf("Verschlüsselte Zugangsdaten beschädigt.") from None


# ---------- Zugangsdaten aus einer hochgeladenen Datei (ZIP oder JSON) ----------
_ZUGANG_NUTZER = ("apple_id", "benutzername", "konto")
_ZUGANG_KENNWORT = ("app_kennwort", "icloud_app_passwort")
_ZUGANG_ALLE_KENNWOERTER = (*_ZUGANG_KENNWORT, "app_kennwort_mail", "app_kennwort_kalender")
try:
    import lzma as _lzma
    _ZIP_FEHLER = (_lzma.LZMAError,)
except ImportError:
    _ZIP_FEHLER = ()


def _ohne_trenner(text):
    return re.sub(r"[\s-]", "", text).casefold()


def _adresse_mit_kennwort(nutzer, daten, kennwort):
    """True, wenn die Adresse das gewählte oder irgendein anderes Passwort aus der Datei enthält."""
    n = _ohne_trenner(nutzer)
    for w in (kennwort, *(daten.get(feld) for feld in _ZUGANG_ALLE_KENNWOERTER)):
        if isinstance(w, str):
            kompakt = re.sub(r"\s", "", w)
            normal = _ohne_trenner(kompakt)
            if _APP_KENNWORT.fullmatch(kompakt) and kompakt.casefold() in nutzer.casefold():
                return True
            if normal and (len(normal) >= 12 or _APP_KENNWORT.fullmatch(kompakt)) and normal in n:
                return True
    return False


def _nutzer_gueltig(nutzer):
    return (isinstance(nutzer, str) and len(nutzer) <= 254 and nutzer.isprintable()
            and (nutzer == "" or _ADRESSE.fullmatch(nutzer) is not None))


def _zugang_json(roh):
    def eindeutig(paare):
        daten = dict(paare)
        if len(daten) != len(paare):
            raise _zf("Doppelte Felder in den Zugangsdaten. Datei prüfen.")
        return daten

    return json.loads(roh.decode("utf-8"), object_pairs_hook=eindeutig)


def _zugang_auswerten(daten, schluessel):
    """Gespeicherte zugang.json prüfen. Liefert (Apple-ID, Passwort, neu_schreiben).

    Format 2 nur genau so, wie das Programm es schreibt. Klartext (Altformat) nur ohne Formatfeld.
    Enthält die Adresse ein Passwort, wird sie verworfen (leer) und die Datei neu geschrieben.
    """
    if not isinstance(daten, dict):
        raise _zf("zugang.json muss ein JSON-Objekt sein.")
    if "format" in daten or "app_kennwort_verschluesselt" in daten:
        if (type(daten.get("format")) is not int or daten["format"] != 2
                or set(daten) != {"format", "apple_id", "app_kennwort_verschluesselt"}
                or not _nutzer_gueltig(daten["apple_id"])):
            raise _zf("zugang.json hat ein unbekanntes oder gemischtes Format. Zugangsdatei neu hochladen.")
        nutzer = daten["apple_id"]
        v = daten["app_kennwort_verschluesselt"]
        kennwort = kennwort_entschluesseln(v, nutzer, schluessel())
        neu = v["verfahren"] != _KRYPTO_VERFAHREN
        pruefen = {}
    else:
        nutzer = next((daten[x].strip() for x in _ZUGANG_NUTZER if isinstance(daten.get(x), str) and daten[x].strip()), "")
        kennwort = next((daten[x] for x in _ZUGANG_KENNWORT if daten.get(x)), None)
        if not isinstance(kennwort, str):
            raise _zf("zugang.json enthält kein App-Passwort. Zugangsdatei neu hochladen.")
        neu, pruefen = True, daten
    kennwort = re.sub(r"\s", "", kennwort)
    if not _APP_KENNWORT.fullmatch(kennwort):
        raise _zf("Erwartet wird ein app-spezifisches Passwort (16 bis 19 Zeichen), nicht das Apple-ID-Kennwort.")
    if _adresse_mit_kennwort(nutzer, pruefen, kennwort):
        nutzer, neu = "", True
    elif not _nutzer_gueltig(nutzer):
        nutzer, neu = "", True
    return nutzer, kennwort, neu


@contextlib.contextmanager
def _zugang_sperre(ordner):
    """Import und Umstellung von zugang.json nie gleichzeitig (wartet bis zu 10 s)."""
    fd = os.open(ordner / ".zugang.sperre", os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    try:
        for _ in range(200):
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                _schlafen(0.05)
        else:
            raise _zf("Zugangsdaten werden gerade von einem anderen Lauf geändert. Später erneut. Nichts geändert.")
        yield
    finally:
        os.close(fd)


def _zugang_upload_lesen(pfad, eigenes_kennwort):
    """Liest Apple-Account und app-spezifisches Passwort, ohne etwas zu entpacken oder auszugeben.

    Erlaubt: eine JSON-Datei oder eine ZIP mit genau einer JSON-Datei. Ignoriert werden nur
    Mac-Beidateien (__MACOSX/._*, .DS_Store). Geöffnet wird ohne Symlinks, gelesen über denselben Deskriptor.
    """
    try:
        fd = os.open(pfad, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError:
        raise _zf("Upload fehlt, ist ein Symlink oder nicht lesbar.") from None
    with os.fdopen(fd, "rb") as f:
        info = os.fstat(f.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_size > 65536:
            raise _zf("Upload ist keine reguläre Datei oder zu groß.")
        roh = f.read(65537)
    if len(roh) > 65536:
        raise _zf("Upload ist zu groß.")
    if roh[:4] == b"PK\x03\x04":
        try:
            with zipfile.ZipFile(io.BytesIO(roh)) as zf:
                teile = [i for i in zf.infolist() if not i.is_dir()
                         and not (i.filename.startswith("__MACOSX/") and Path(i.filename).name.startswith("._"))
                         and Path(i.filename).name != ".DS_Store"]
                if len(teile) != 1 or not teile[0].filename.lower().endswith(".json"):
                    raise _zf("Die ZIP muss genau eine JSON-Datei enthalten.")
                eintrag = teile[0]
                if eintrag.flag_bits & 0x1:
                    raise _zf("Verschlüsselte ZIP wird nicht unterstützt.")
                if eintrag.file_size > 4096 or ".." in Path(eintrag.filename).parts:
                    raise _zf("Die JSON-Datei in der ZIP ist ungültig.")
                roh = zf.read(eintrag)
        except (zipfile.BadZipFile, zlib.error, EOFError, RuntimeError, NotImplementedError, ValueError, OSError,
                *_ZIP_FEHLER):
            raise _zf("ZIP nicht lesbar.") from None
    try:
        daten = _zugang_json(roh.removeprefix(b"\xef\xbb\xbf"))
    except (UnicodeDecodeError, ValueError):
        raise _zf("Zugangsdatei ist kein gültiges JSON.") from None
    if not isinstance(daten, dict):
        raise _zf("Zugangsdatei muss ein JSON-Objekt sein.")
    nutzer = next((daten[x] for x in _ZUGANG_NUTZER if daten.get(x)), "")
    kennwort = next((daten[x] for x in (eigenes_kennwort, *_ZUGANG_KENNWORT) if daten.get(x)), "")
    nutzer = nutzer.strip() if isinstance(nutzer, str) else ""
    if not nutzer or not _nutzer_gueltig(nutzer):
        raise _zf("apple_id fehlt oder ist keine Mailadresse.")
    kennwort = re.sub(r"\s", "", kennwort) if isinstance(kennwort, str) else ""
    if not _APP_KENNWORT.fullmatch(kennwort):
        raise _zf("app_kennwort fehlt oder ist kein app-spezifisches Passwort "
                  "(16 Zeichen, oft xxxx-xxxx-xxxx-xxxx). Nie das Apple-Passwort verwenden.")
    if _adresse_mit_kennwort(nutzer, daten, kennwort):
        raise _zf("apple_id enthält ein Passwort. Datei prüfen und neu hochladen.")
    return nutzer, kennwort


def _maskiert(adresse):
    """Nur erster Buchstabe und, bei Apple-Domains, die Domain. Nichts sonst aus dem Upload."""
    name, _, domain = adresse.partition("@")
    domain = domain.casefold()
    return f"{name[:1]}…@" + (domain if domain in ("icloud.com", "me.com", "mac.com") else "…")


def _zugang_konto(z):
    """Nur den Apple-Account aus zustand/zugang.json, als Vorschlag für die Kontofrage.

    Dieselben Prüfungen wie beim Anmelden (bei Format 2 samt Prüfsumme), ohne die Datei zu ändern.
    Bei jedem Zweifel kein Vorschlag.
    """
    if os.environ.get("ICLOUD_APP_PASSWORT"):
        return ""
    try:
        _schluessel_getrennt(z / "zugang.json")
        roh = _zugang_roh(z / "zugang.json")
        nutzer, _, _ = _zugang_auswerten(_zugang_json(roh), lambda: _schluessel(False))
    except (Stopp, OSError, ValueError):
        return ""
    return nutzer if _ADRESSE.fullmatch(nutzer) else ""


def cmd_zugang(a, z):
    """Zugangsdaten aus der hochgeladenen Datei nach zustand/zugang.json (600). Gibt nie das Passwort aus."""
    nutzer, kennwort = _zugang_upload_lesen(a.einlesen, "app_kennwort_mail")
    if Path(a.einlesen).resolve() == (z / "zugang.json").resolve():
        raise Stopp("Upload und zugang.json müssen getrennte Dateien sein. Nichts löschen.")
    with sperre(z), _zugang_sperre(z):
        ziel = z / "zugang.json"
        if ziel.is_symlink():
            raise Stopp("zustand/zugang.json darf kein Symlink sein.")
        vorher = ziel.exists()
        schreibe(ziel, _zugang_verschluesselt(nutzer, kennwort, ziel))
    print(f"Zugang verschlüsselt {'ersetzt' if vorher else 'gespeichert'} für {_maskiert(nutzer)}. "
          "Die hochgeladene Datei jetzt löschen.")
    if KONTO in ("", "name@example.invalid"):
        print("Die Mailadresse fragt der Einrichtungsdialog ab, Vorschlag ist dieser Apple-Account.")
    return 0


# ---------- Verlauf-Helfer (kompatibel zu Alt-Keys sha256 und neuen instanz_id-Keys) ----------
def _konto_hash():
    return sha(KONTO.casefold().encode("utf-8"))


def _lade_uid_index(z):
    """UID-Index des aktuellen Kontos. Ein Index eines anderen Kontos gilt als leer.

    Als reiner Zwischenspeicher wird eine defekte UidIndex.json verworfen und beim nächsten
    pruefen neu aufgebaut. Symlinks bleiben unzulässig.
    Ein alter Index ohne Kontoangabe wird einmal übernommen (früher gab es keine Kontobindung)."""
    pfad = z / "UidIndex.json"
    if pfad.is_symlink():
        raise _zustandsfehler(pfad, "darf kein Symlink sein")
    if not pfad.exists():
        return {}
    if pfad.is_dir():
        raise _zustandsfehler(pfad, "ist kein regulärer Zwischenspeicher")
    try:
        index = inventar.read(pfad)
    except (OSError, ValueError, inventar.Fehler):
        return {}
    if not isinstance(index, dict) or any(not isinstance(k, str) or not isinstance(v, str) for k, v in index.items()):
        return {}
    konto = index.pop("_konto", None)
    if konto is not None and konto != _konto_hash():
        return {}
    return index


def _eigener_eintrag(ve):
    """Verlaufseinträge eines anderen Kontos zählen nicht als bekannt."""
    return None if ve and ve.get("konto_hash") and ve["konto_hash"] != _konto_hash() else ve


def _fruehere_instanzen(verlauf):
    """Instanzen eigener Mails, die gerettet oder zurückgeholt wurden. Sie liegen jetzt unter einer neuen UID."""
    return {k for v in verlauf.values() if isinstance(v, dict) and _eigener_eintrag(v)
            for k in (v.get("fruehere_instanzen") or []) if isinstance(k, str)}


def _lern_laden(z, verlauf):
    """Lernregeln. Holt eine unterbrochene Speicherung nach: Verlauf geschrieben, Lernregeln nicht."""
    lern = lade(z / "Lernregeln.json", {})
    p = z / "LernAuftrag.json"
    if not p.exists() and not p.is_symlink():
        return lern
    auftrag = lade(p, None)
    if (not isinstance(auftrag, dict) or not isinstance(auftrag.get("token"), str)
            or not isinstance(auftrag.get("lern"), dict)):
        raise Stopp("LernAuftrag.json nicht lesbar. Nichts geändert.")
    if any(isinstance(v, dict) and v.get("lern_token") == auftrag["token"] for v in verlauf.values()):
        lern = auftrag["lern"]
        schreibe(z / "Lernregeln.json", lern)
    p.unlink()
    return lern


def _verlauf_und_lern_speichern(z, verlauf, lern, lern_vorher, schluessel):
    """Erst Auftrag, dann Verlauf, dann Lernregeln. Ein Wiederholen nach einem Abbruch zählt genau einmal."""
    if lern == lern_vorher:
        schreibe(z / "Verlauf.json", verlauf)
        return
    token = secrets.token_hex(12)
    for k in schluessel:
        verlauf[k]["lern_token"] = token
    schreibe(z / "LernAuftrag.json", {"token": token, "lern": lern})
    schreibe(z / "Verlauf.json", verlauf)
    schreibe(z / "Lernregeln.json", lern)
    (z / "LernAuftrag.json").unlink()


def instanz_id(ordner, val, uid, h):
    return f"{ordner}|{val}|{uid}|{h}"


def verlauf_hash(key, eintrag=None):
    if eintrag and isinstance(eintrag, dict) and eintrag.get("sha256"):
        return eintrag["sha256"]
    if "|" in key:
        return key.rsplit("|", 1)[-1]
    return key


def verlauf_altbestand_hashes(verlauf):
    """Nur echte Altbestand-/Legacy-Einträge (Schlüssel ohne '|'), keine neuen Instanz-Schlüssel."""
    return {verlauf_hash(k, v) for k, v in verlauf.items() if "|" not in k}


def verlauf_nach_instanz_oder_hash(verlauf, ordner, val, uid, h, allow_legacy_hash=True):
    """Eintrag genau dieser Mail. ordner ist immer der Name auf dem Server (_servername), nie der aus den Einstellungen:
    Zwei Ordner können gleich aussehen, der Servername gehört nur einem."""
    iid = instanz_id(ordner, val, uid, h)
    if iid in verlauf:
        return iid, verlauf[iid]
    for k, v in verlauf.items():
        if v.get("ordner") == ordner and v.get("uidvalidity") == val and v.get("uid") == uid and verlauf_hash(k, v) == h:
            return k, v
    if allow_legacy_hash and h in verlauf and not any(k in verlauf[h] for k in ("ordner", "uidvalidity", "uid")):
        return h, verlauf[h]
    return None, None


# ---------- Verbindung ----------
def _connect_ziel(host, port):
    if ":" in host and not host.startswith("["):
        return f"[{host}]:{port}"
    return f"{host}:{port}"


def _tunnel(host, port, timeout, frist=None):
    """In Muse ist IMAP nur über den HTTP-CONNECT-Tunnel des Egress-Proxys erreichbar, sonst direkt."""
    eff = frist.rest() if frist is not None else timeout
    proxy_raw = os.environ.get("https_proxy") or os.environ.get("HTTPS_PROXY") or ""
    if not proxy_raw:
        return socket.create_connection((host, port), timeout=eff)
    proxy = urllib.parse.urlparse(proxy_raw)
    if not proxy.hostname:
        raise Stopp("Proxy-Adresse ist ungültig.")
    scheme = (proxy.scheme or "http").lower()
    if scheme not in ("http", "https"):
        raise Stopp(f"Nicht unterstütztes Proxy-Schema: {scheme}")
    default_port = 443 if scheme == "https" else 3128
    s = socket.create_connection((proxy.hostname, proxy.port or default_port), timeout=eff)
    if scheme == "https":
        s = ssl.create_default_context().wrap_socket(s, server_hostname=proxy.hostname)
    if frist is not None:
        s = _FristSocket(s, frist)
    auth = ""
    if proxy.username:
        roh = f"{urllib.parse.unquote(proxy.username)}:{urllib.parse.unquote(proxy.password or '')}"
        auth = f"Proxy-Authorization: Basic {base64.b64encode(roh.encode()).decode()}\r\n"
    ziel = _connect_ziel(host, port)
    try:
        s.sendall(f"CONNECT {ziel} HTTP/1.1\r\nHost: {ziel}\r\n{auth}\r\n".encode())
        antwort = bytearray()
        while not antwort.endswith(b"\r\n\r\n"):
            teil = s.recv(1)
            if not teil or len(antwort) >= 65536:
                raise Stopp("Proxy-Antwort unvollständig oder zu lang.")
            antwort.extend(teil)
        status = antwort.split(b"\r\n", 1)[0].split()
        if len(status) < 2 or status[0] not in (b"HTTP/1.0", b"HTTP/1.1") or status[1] != b"200":
            raise Stopp("Proxy-Tunnel abgelehnt. Freigabe für direkte Verbindungen in der Umgebung des Assistenten prüfen (in Muse „Direkte Netzwerkprotokolle“).")
        return s
    except BaseException:
        s.close()
        raise


class _TLSImTunnel:
    """Inneres IMAP-TLS über einen bereits verschlüsselten CONNECT-Socket."""
    def __init__(self, transport, ctx, host):
        super().__init__()
        self.transport = transport
        self.ein, self.aus = ssl.MemoryBIO(), ssl.MemoryBIO()
        self.tls = ctx.wrap_bio(self.ein, self.aus, server_hostname=host)
        self._aufruf(self.tls.do_handshake)

    def _senden(self):
        while self.aus.pending:
            self.transport.sendall(self.aus.read())

    def _aufruf(self, fn, *args):
        while True:
            try:
                ergebnis = fn(*args)
            except ssl.SSLWantReadError:
                self._senden()
                block = self.transport.recv(65536)
                if not block:
                    raise ssl.SSLEOFError("Proxy-Tunnel geschlossen")
                self.ein.write(block)
            except ssl.SSLWantWriteError:
                self._senden()
            else:
                self._senden()
                return ergebnis

    def readinto(self, buf):
        return self._aufruf(self.tls.read, len(buf), buf)

    def makefile(self, mode, buffering=-1):
        if mode != "rb":
            raise ValueError(mode)
        tunnel = self

        class Leser(io.RawIOBase):
            def readable(self):
                return True

            def readinto(self, buf):
                return tunnel.readinto(buf)
        return io.BufferedReader(Leser())

    def settimeout(self, timeout):
        self.transport.settimeout(timeout)

    def sendall(self, daten):
        rest = memoryview(daten)
        while rest:
            rest = rest[self._aufruf(self.tls.write, rest):]

    def shutdown(self, how):
        self.transport.shutdown(how)

    def close(self):
        self.transport.close()


class _LaufFrist:
    """Gesamtfrist eines IMAP-Befehls. Ruht während begonnener Transfers, für die eine eigene Nachfrist gilt."""
    def __init__(self, sekunden, basis_timeout):
        self.basis_timeout = basis_timeout
        self.ende = monotonic() + sekunden if sekunden is not None else None
        self.pausiert = 0
        self.pause_ende = None

    def abgelaufen(self):
        return self.ende is not None and not self.pausiert and monotonic() >= self.ende

    def rest(self):
        if self.pausiert:
            verbleibend = self.pause_ende - monotonic()
            if verbleibend <= 0:
                # Wie ein Verbindungsabbruch: Die Phase ist gespeichert, der nächste Lauf klärt den Transfer.
                raise TimeoutError("Nachfrist für den Transfer abgelaufen")
            return min(self.basis_timeout, verbleibend)
        if self.ende is None:
            return self.basis_timeout
        verbleibend = self.ende - monotonic()
        if verbleibend <= 0:
            raise LaufzeitAbgelaufen(_FRIST_MELDUNG)
        return min(self.basis_timeout, verbleibend)


def _frist_abgelaufen(c):
    f = getattr(c, "_lauffrist", None)
    return bool(f and f.abgelaufen())


def _pruefe_frist(c):
    if _frist_abgelaufen(c):
        raise LaufzeitAbgelaufen(_FRIST_MELDUNG)


@contextlib.contextmanager
def _ohne_frist(c):
    """Lässt die Gesamtfrist für begonnene Bewegungen und Transferklärungen ruhen, höchstens MAX_NACHFRIST."""
    f = getattr(c, "_lauffrist", None)
    if f is None:
        yield
        return
    if not f.pausiert:
        f.pause_ende = monotonic() + MAX_NACHFRIST
    f.pausiert += 1
    try:
        yield
    finally:
        f.pausiert -= 1


class _FristSocket:
    """Begrenzt jeden Socket-Lese-/Schreibvorgang auf die verbleibende Gesamtfrist.

    Nach einem Zeitablauf ist die Verbindung tot. Sonst gälte der Rest einer halb gelesenen Mail als Antwort des
    Servers auf den nächsten Befehl."""
    def __init__(self, sock, frist):
        self._sock = sock
        self._frist = frist
        self._tot = False

    @contextlib.contextmanager
    def _lebend(self):
        if self._tot:
            raise OSError("Verbindung nach Zeitablauf nicht mehr verwendbar")
        try:
            yield
        except (TimeoutError, LaufzeitAbgelaufen):
            self._tot = True
            raise

    def _schritt(self, fn, *args):
        with self._lebend():
            while True:
                timeout = self._frist.rest()
                self._sock.settimeout(timeout)
                try:
                    return fn(*args)
                except TimeoutError:
                    if timeout >= self._frist.basis_timeout:
                        raise
                    # Mit verkürzter Wartezeit entscheidet rest(), ob die Frist wirklich vorbei ist.

    def recv(self, n):
        return self._schritt(self._sock.recv, n)

    def recv_into(self, buf):
        return self._schritt(self._sock.recv_into, buf)

    def readinto(self, buf):
        fn = self._sock.recv_into if hasattr(self._sock, "recv_into") else self._sock.readinto
        return self._schritt(fn, buf)

    def sendall(self, daten):
        # Nie wiederholen: Nach einem Zeitablauf kann ein Teil schon gesendet sein.
        with self._lebend():
            timeout = self._frist.rest()
            self._sock.settimeout(timeout)
            try:
                return self._sock.sendall(daten)
            except TimeoutError:
                if timeout < self._frist.basis_timeout and not self._frist.pausiert:
                    raise LaufzeitAbgelaufen(_FRIST_MELDUNG) from None
                raise

    def makefile(self, mode="rb", buffering=-1):
        if mode != "rb":
            raise ValueError(mode)
        wrap = self

        class Leser(io.RawIOBase):
            def readable(self):
                return True

            def readinto(self, buf):
                return wrap.readinto(buf)
        return io.BufferedReader(Leser())

    def settimeout(self, timeout):
        self._sock.settimeout(timeout)

    def shutdown(self, how):
        self._sock.shutdown(how)

    def close(self):
        self._sock.close()

    def __getattr__(self, name):
        return getattr(self._sock, name)


class _FristIMAP(imaplib.IMAP4):
    def __init__(self, host, port, timeout=None, frist=None):
        self._lauffrist = frist
        super().__init__(host, port, timeout=timeout)

    def _create_socket(self, timeout):
        eff = self._lauffrist.rest() if self._lauffrist is not None else timeout
        sock = super()._create_socket(eff)
        return _FristSocket(sock, self._lauffrist) if self._lauffrist is not None else sock


class TunnelIMAP(imaplib.IMAP4_SSL):
    def __init__(self, host, port, ssl_context=None, timeout=None, frist=None):
        self._lauffrist = frist
        super().__init__(host, port, ssl_context=ssl_context, timeout=timeout)

    def _create_socket(self, timeout):
        sock = _tunnel(self.host, self.port, timeout, frist=self._lauffrist)
        try:
            innen = sock._sock if isinstance(sock, _FristSocket) else sock
            if isinstance(innen, ssl.SSLSocket):
                return _TLSImTunnel(sock, self.ssl_context, self.host)
            wrapped = self.ssl_context.wrap_socket(sock, server_hostname=self.host)
            return _FristSocket(wrapped, self._lauffrist) if self._lauffrist is not None else wrapped
        except BaseException:
            sock.close()
            raise


def verbinde(zustand, *, frist=None):
    imaplib.Debug = 0
    test = os.environ.get("ICLOUD_MAIL_TESTSERVER")
    if not test and os.environ.get("ICLOUD_MAIL_TESTMODUS") == "1":
        raise Stopp("Im Testmodus ist keine externe Anmeldung erlaubt.")
    lauffrist = frist if frist is not None else _LaufFrist(MAX_LAUFZEIT, 30 if test else 180)
    if test:
        if os.environ.get("ICLOUD_MAIL_TESTMODUS") != "1":
            raise Stopp("Testserver im Normalbetrieb gesperrt (ICLOUD_MAIL_TESTMODUS=1 erforderlich).")
        h, p = test.split(":")
        if h != "127.0.0.1":
            raise Stopp("Testserver nur auf 127.0.0.1 erlaubt.")
        if _TEST_TRANSPORT is None:
            raise Stopp("Testserver nur innerhalb der Offline-Tests zulässig.")
        geheim = passwort(zustand)
        if _TEST_TRANSPORT is imaplib.IMAP4:
            c = _FristIMAP(h, int(p), timeout=lauffrist.rest(), frist=lauffrist)
        else:
            c = _TEST_TRANSPORT(h, int(p), timeout=lauffrist.rest())
            c._lauffrist = lauffrist
    else:
        if not KONTO or KONTO == "name@example.invalid":
            raise Stopp("Kein Konto eingerichtet: ICLOUD_KONTO setzen oder zustand/einstellungen.json "
                        "mit \"konto\" anlegen (siehe einstellungen.example.json).")
        geheim = passwort(zustand)
        c = TunnelIMAP(HOST, PORT, ssl_context=ssl.create_default_context(), timeout=lauffrist.rest(), frist=lauffrist)
    c.debug = 0
    try:
        c.login(KONTO, geheim)
    except LaufzeitAbgelaufen:
        with contextlib.suppress(Exception):
            c.shutdown()
        raise
    except imaplib.IMAP4.abort:
        with contextlib.suppress(Exception):
            c.shutdown()
        raise Stopp("Verbindung zu iCloud während der Anmeldung abgebrochen. Später erneut versuchen.") from None
    except imaplib.IMAP4.error:
        with contextlib.suppress(Exception):
            c.shutdown()
        raise Stopp(f"iCloud hat das App-Passwort für {KONTO} nicht angenommen. Konto und App-Passwort prüfen.") from None
    finally:
        del geheim
    try:
        c.capabilities = tuple(ok(c.capability(), "Serverfunktionen")[-1].decode("ascii", "replace").upper().split())
        c.move_zustand = zustand
        c.move_testmodus = bool(test)
        c.move_bindung = _bindung(c, testordner())
        c.move_endpoint_ok = ((c.host, c.port) == (("127.0.0.1", int(p)) if test else (HOST, PORT)))
        return c
    except Exception:
        with contextlib.suppress(Exception):
            c.shutdown()
        raise


def _bindung(c, ordner):
    """Nachweis an Konto, Server und den Ordner mit der Testmail binden."""
    return _bindungswert(c.host, c.port, c.move_testmodus, ordner)


def _bindungswert(host, port, testmodus, ordner):
    return sha(json.dumps([KONTO.casefold(), host, port, testmodus, "INBOX", ordner], ensure_ascii=True).encode())


def _nachweis_ordner(z):
    """Ordner, an den der Nachweis gebunden ist, ohne Anmeldung. Bricht eine Erneuerung ab, bevor die Einstellung
    testordner entfernt ist, gilt der neue Nachweis schon dem Zielordner."""
    test = os.environ.get("ICLOUD_MAIL_TESTSERVER")
    host, port = test.split(":") if test else (HOST, PORT)
    gebunden = lade(z / "MoveNachweis.json", {}).get("bindung")
    return ZIEL if gebunden == _bindungswert(host, int(port), bool(test), ZIEL) else testordner()


# In diesen Phasen kann ein Schreibbefehl des Tests schon beim Server angekommen sein. vor_hinweg stammt von alten Versionen.
_ANKER_OFFEN = ("vor_append", "append_bestaetigt", "vor_hinweg", "hinweg_gestartet", "vor_rueckweg")


def _uid_zahl(n):
    return type(n) is int and 0 < n <= 0xffffffff


def _move_protokoll(c, *, fortsetzen=False, umzug=False, abgebrochen=False):
    """Offene Nachweise sind nur zur gezielten Prüfung vor dem ersten MOVE lesbar.

    abgebrochen: Die Anker-Diagnose liest auch einen mitten im Test abgebrochenen Nachweis."""
    z = getattr(c, "move_zustand", None)
    if z is None:
        return None
    p = z / "MoveNachweis.json"
    try:
        if p.is_symlink():
            raise ValueError
        if not p.exists():
            return None
        info = p.stat()
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                or info.st_nlink != 1 or info.st_mode & 0o077 or info.st_size > 8192):
            raise ValueError
        d = lade(p, {})
        u = d.get("umzug") if isinstance(d, dict) else None
        if u is not None and (not isinstance(u, dict) or u.get("phase") not in ("vor_move", "verschoben")
                              or not all(isinstance(u.get(k), str) and u[k] for k in ("von", "nach"))
                              or not all(_uid_zahl(u.get(k)) for k in ("von_val", "nach_val", "uid"))
                              or not re.fullmatch(r"[a-f0-9]{64}", str(u.get("neue_bindung", "")))
                              or (u["phase"] == "verschoben" and not _uid_zahl(u.get("neue_uid")))):
            raise ValueError
        if u is not None and not umzug:
            raise Stopp("Umzug der Testmail nicht abgeschlossen. Nur mit zielordner --umziehen "
                        "weiter (prüft zuerst lesend, wo die Testmail liegt).")
        gebunden = isinstance(d, dict) and (
            d.get("bindung") == c.move_bindung or (u is not None and u.get("neue_bindung") == c.move_bindung)
            or (abgebrochen and d.get("phase") in _ANKER_OFFEN and d.get("bindung") == _bindung(c, ZIEL)))
        if abgebrochen and isinstance(d, dict) and re.fullmatch(r"[a-f0-9]{64}", str(d.get("bindung", ""))) and not gebunden:
            raise Stopp("Der MOVE-Nachweis gehört zu einem anderen Konto oder Zielordner als eingestellt. Nichts geändert. "
                        "Der Nutzer stellt das Konto oder den früheren Zielordner wieder ein, dann klaeren --anker wiederholen.")
        if (not isinstance(d, dict) or type(d.get("format")) is not int or d["format"] != 1 or not gebunden
                or not re.fullmatch(r"[a-f0-9]{64}", d.get("sha256", ""))
                or not all(_uid_zahl(d.get(k)) for k in ("inbox_val", "ziel_val"))
                or not (_uid_zahl(d.get("append_uid")) or (abgebrochen and d.get("phase") == "vor_append"))):
            raise ValueError
        if (abgebrochen and d.get("phase") in _ANKER_OFFEN
                and re.fullmatch(r"[a-f0-9]{64}", d.get("server_sha256", d["sha256"]))):
            return d
        if d.get("phase") in ("vor_hinweg", "append_bestaetigt"):
            if (set(d) != {"format", "phase", "bindung", "zeit_utc", "sha256", "ziel_val",
                           "inbox_val", "append_uid"}
                    or not isinstance(d["zeit_utc"], str) or not d["zeit_utc"].endswith("+00:00")
                    or dt.datetime.fromisoformat(d["zeit_utc"]).isoformat() != d["zeit_utc"]):
                raise ValueError
            if fortsetzen:
                return d
            raise Stopp("Offener MOVE-Test. Nur mit move-test --fortsetzen lesend prüfen. Lehnt der ab: Weiter mit "
                        "klaeren --anker (liest nur).")
        if (d.get("phase") == "bestaetigt"
                and re.fullmatch(r"[a-f0-9]{64}", d.get("server_sha256", d["sha256"]))
                and all(_uid_zahl(d.get(k)) for k in ("inbox_uid", "ziel_uid"))
                and d["ziel_uid"] > d["append_uid"]
                and all(type(d.get(k)) is list and all(map(_uid_zahl, d[k])) for k in ("hin", "zurueck"))
                and d.get("hin") == [d["inbox_val"], d["append_uid"], d["inbox_uid"]]
                and d.get("zurueck") == [d["ziel_val"], d["inbox_uid"], d["ziel_uid"]]
                and (d.get("standort") is None
                     or (isinstance(d["standort"], dict)
                         and all(_uid_zahl(d["standort"].get(k)) for k in ("ordner_val", "uid"))))):
            return d
    except (OSError, ValueError, TypeError, RecursionError):
        pass
    raise Stopp("MOVE-Test ungeklärt oder Nachweis ungültig. Beide Ordner und MoveNachweis.json prüfen. Nicht wiederholen."
                + ("" if abgebrochen else " Weiter mit klaeren --anker (liest nur)."))


def hat_move(c):
    """Keine Heuristik und keine Schreibprobe im laufenden Betrieb."""
    if getattr(c, "move_endpoint_ok", False) is not True:
        return False
    d = _move_protokoll(c)
    if d is None:
        return "MOVE" in getattr(c, "capabilities", ())
    o = ordnerliste(c)
    _testordner(o)
    if oeffne(c, o, "INBOX") != d["inbox_val"]:
        raise Stopp("UIDVALIDITY des Posteingangs seit dem MOVE-Test geändert. Nichts verschoben. "
                    "Mit klaeren --anker prüfen.")
    if oeffne(c, o, testordner()) != _standort(d)["ordner_val"]:
        raise Stopp(f"UIDVALIDITY seit dem MOVE-Test geändert. „{testordner()}“ wurde ersetzt. Die Testmail mit "
                    "zielordner --umziehen suchen lassen.")
    return True


def _standort(d):
    """Wo die Testmail laut Nachweis liegt: nach einem Umzug der neue Ordner, sonst das Testziel."""
    return d.get("standort") or {"ordner_val": d["ziel_val"], "uid": d["ziel_uid"]}


def _testordner(o):
    pruefe_ziel(o)
    t = testordner()
    pruefe_ordner(o, t)
    if t not in o:
        raise Stopp(f"Ordner „{t}“ mit der Testmail fehlt. Wurde er umbenannt oder gelöscht? Nichts verschoben. "
                    "Ordner wiederherstellen oder umbenennen rückgängig machen. Soll es ein anderer Ordner werden, "
                    "ihn als zielordner einstellen und die Testmail mit zielordner --umziehen suchen lassen.")
    _pruefe_testpaar(o, t)


def _pruefe_testpaar(o, t):
    if "INBOX" not in o or b"\\noselect" in o["INBOX"][1]:
        raise Stopp("MOVE-Test erfordert einen vorhandenen Posteingang und Testordner.")
    if (t.casefold() == "inbox" or (t in o and o["INBOX"][0] == o[t][0])
            or o["INBOX"][1] & {b"\\junk", b"\\trash", b"\\sent", b"\\drafts"}):
        raise Stopp("Testordner nicht eindeutig. Der Server führt den Posteingang als Systemordner oder unter demselben "
                    "Namen wie den Testordner. Nichts geändert. Dem Nutzer melden.")


def _testmail(kennung, datum):
    return (f"From: Mail check <check@example.invalid>\r\n"
            f"Date: {datum}\r\n"
            f"Message-ID: <{kennung}@example.invalid>\r\n"
            f"Subject: Muse MOVE test {kennung}\r\n"
            "Auto-Submitted: auto-generated\r\n\r\nIMAP MOVE test.\r\n").encode("ascii")


_TESTMAIL_KOPF = re.compile(rb"\r\nDate: ([A-Za-z]{3}, \d{2} [A-Za-z]{3} \d{4} \d\d:\d\d:\d\d \+0000)"
                            rb"\r\nMessage-ID: <([a-f0-9]{48})@example\.invalid>\r\n")


def _testmail_vorlage(roh):
    """Vorlage, wenn roh Byte für Byte eine von diesem Programm angelegte Testmail ist, gleich aus welchem Test."""
    t = _TESTMAIL_KOPF.search(roh)
    if not t:
        return None
    datum = t[1].decode("ascii")
    try:  # Nur ein Datum, das dieses Programm so schreiben würde.
        if email.utils.format_datetime(email.utils.parsedate_to_datetime(datum)) != datum:
            return None
    except (TypeError, ValueError, OverflowError):
        return None
    vorlage = _testmail(t[2].decode("ascii"), datum)
    return vorlage if roh in (vorlage, vorlage + b"\r\n") else None


def _teststand(c, hd):
    if (not hd or not hd["flags_ok"] or {b"\\flagged", b"\\deleted"} & hd["flags"]
            or ("CONDSTORE" in c.capabilities and hd["modseq"] is None)):
        raise Stopp("Testmail nicht eindeutig oder geschützt. Keine weitere Aktion.")
    return hd["flags"], hd["modseq"]


def _uid_suche(c, was, *kriterien):
    """UIDs einer UID SEARCH. iCloud sendet bei null Treffern keine SEARCH-Zeile (imaplib: [None]).

    [None], [] und [b""] gelten nur dann als „kein Treffer“, wenn der Server auch keine
    ESEARCH-Antwort geschickt hat. Alles andere muss genau eine Zeile mit gültigen UIDs sein.
    """
    c.response("ESEARCH")
    daten = ok(c.uid("SEARCH", *kriterien), was)
    if c.response("ESEARCH")[1] != [None]:
        raise Stopp(f"{was}: Suchantwort in unerwartetem Format. Nichts verändert.")
    if daten in ([None], [], [b""]):
        return []
    if len(daten) != 1 or not isinstance(daten[0], bytes):
        raise Stopp(f"{was}: Suchantwort nicht eindeutig. Nichts verändert.")
    teile = daten[0].split()
    if any(not re.fullmatch(rb"[1-9]\d{0,9}", t) for t in teile) or len(set(teile)) != len(teile):
        raise Stopp(f"{was}: Suchantwort nicht lesbar. Nichts verändert.")
    return [int(t) for t in teile]


def _test_append_pruefen(c, o, d, *, fortsetzen):
    if oeffne(c, o, testordner()) != d["ziel_val"]:
        raise Stopp("UIDVALIDITY des Filterordners geändert. Test gestoppt.")
    hd = hole_detail(c, d["append_uid"])
    stand = _teststand(c, hd)
    roh = hd["roh"]
    # Auch beim Altstand muss die gesamte synthetische Vorlage zum gesendeten Hash passen.
    treffer = _TESTMAIL_KOPF.search(roh)
    if not treffer:
        raise Stopp("An der APPEND-UID liegt keine passende Testmail.")
    kennung = treffer[2].decode("ascii")
    vorlage = _testmail(kennung, treffer[1].decode("ascii"))
    if sha(vorlage) != d["sha256"] or roh not in (vorlage, vorlage + b"\r\n"):
        raise Stopp("APPEND-Inhalt weicht von der protokollierten Testmail ab. Keine weitere Aktion.")
    # In 17.1 blieb diese Phase auch bei unklarem MOVE bestehen. Nur mit dem
    # Extra-CRLF musste die alte Hash-Prüfung bereits vor dem ersten MOVE stoppen.
    if d["phase"] == "vor_hinweg" and roh == vorlage:
        raise Stopp("Altstand ohne CRLF-Abweichung. Früherer MOVE nicht auszuschließen. Nichts geändert. Weiter mit "
                    "klaeren --anker.")
    if fortsetzen:
        message_id = b"<" + treffer[2] + b"@example.invalid>"
        for name, val, erwartet in ((testordner(), d["ziel_val"], [d["append_uid"]]), ("INBOX", d["inbox_val"], [])):
            if oeffne(c, o, name) != val:
                raise Stopp("UIDVALIDITY während der Wiederaufnahme geändert.")
            if _uid_suche(c, "Testkennung prüfen", "HEADER", "Message-ID", zitat(message_id)) != erwartet:
                raise Stopp("Testkennung in Filterordner und INBOX nicht eindeutig. Nichts verschieben.")
    return sha(roh), stand


def _test_quelle(c, o, quelle, uid, val, digest, *, schreiben, stand=None):
    if oeffne(c, o, quelle, schreiben=schreiben) != val:
        raise Stopp("MOVE-Test gestoppt. UIDVALIDITY der Quelle geändert.")
    for _ in range(2):
        hd = hole_detail(c, uid)
        neu = _teststand(c, hd)
        if sha(hd["roh"]) != digest or (stand is not None and stand != neu):
            raise Stopp("Testmail geändert. Keine weitere Aktion.")
        stand = neu


def _test_schritt(c, o, quelle, ziel, uid, val, ziel_val, digest, *, stand=None, vor_move=None):
    _test_quelle(c, o, quelle, uid, val, digest, schreiben=True, stand=stand)
    sicher, grund = _pruefe_keine_deleted(c, quelle)
    if not sicher:
        raise Stopp(grund)
    if status_uidvalidity(c, o, ziel) != ziel_val:
        raise Stopp("Zielkennung unmittelbar vor Test-MOVE geändert. Nichts verschoben.")
    c.response("COPYUID")
    if vor_move is not None:
        vor_move()
    ok(c.uid("MOVE", str(uid), zitat(o[ziel][0])), "UID MOVE der Testmail")
    cu = _parse_copyuid(c)
    if not cu or cu[:2] != (ziel_val, uid):
        raise Stopp("MOVE-Test ohne eindeutiges COPYUID. Beide Ordner prüfen, nicht wiederholen.")
    if (oeffne(c, o, quelle) != val or _uid_suche(c, "Quellprüfung", "UID", str(uid)) != []
            or hole_detail(c, uid) is not None):
        raise Stopp("Quelle nach Test-MOVE unklar. Nicht wiederholen.")
    hd = _finde_kopie_im_ziel(c, o, ziel, digest, ziel_val, cu[2])
    if not hd or b"\\flagged" in hd["flags"]:
        raise Stopp("Ziel nach Test-MOVE unklar oder markiert. Nicht wiederholen.")
    return list(cu), _teststand(c, hd)


_TESTMAIL_MERKMALE = (("FROM", b"check@example.invalid"), ("SUBJECT", b"Muse MOVE test"))


def _testmail_kopfkontrolle(c, name, liste):
    """Ein noch nicht aktualisierter Suchindex darf kein zweites APPEND freigeben."""
    if _testmail_kopf_treffer(c, liste, "Keine Testmail erstellt."):
        raise Stopp(f"Frühere Testmail in „{name}“ gefunden. Keine zweite Testmail.")


def _testmail_kopf_treffer(c, liste, folge_text):
    """UIDs aus liste, deren Kopf die Merkmale der Testmail trägt. Unabhängig vom Suchindex."""
    gefunden = []
    for start in range(0, len(liste), 200):
        offen = set(liste[start:start + 200])
        folge = ",".join(map(str, sorted(offen)))
        daten = ok(c.uid("FETCH", folge, "(UID BODY.PEEK[HEADER.FIELDS (FROM SUBJECT)])"),
                   "Kopfprüfung vor APPEND")
        for i, teil in enumerate(daten):
            if not isinstance(teil, tuple):
                continue
            meta, kopf = teil
            if i + 1 < len(daten) and isinstance(daten[i + 1], bytes):
                meta += b" " + daten[i + 1]
            uids = re.findall(rb"\bUID (\d+)\b", meta)
            if len(uids) != 1 or int(uids[0]) not in offen:
                raise Stopp("Uneindeutige Kopfprüfung. " + folge_text)
            offen.remove(int(uids[0]))
            header = kopf.split(b"\r\n\r\n", 1)[0].lower()
            if any(wert.lower() in header for _, wert in _TESTMAIL_MERKMALE):
                gefunden.append(int(uids[0]))
        if offen:
            raise Stopp("Unvollständige Kopfprüfung. " + folge_text)
    return gefunden


def _testmail_bestand(c):
    liste = _uid_suche(c, "Ordnerbestand vor APPEND", "ALL")
    if c.untagged_responses.get("EXISTS") != [str(len(liste)).encode()]:
        raise Stopp("Ordnerbestand vor APPEND unklar. Keine Testmail erstellt.")
    return liste


def _keine_fruehere_testmail(c, o, ausser=frozenset()):
    """Vor jedem APPEND lesend in allen Ordnern suchen. Der lokale Nachweis allein genügt nicht.

    ausser: Ordner, deren Kopien nicht zählen. Nur anker-erneuern nimmt so den Papierkorb aus. Wandert eine
    Testmail von dort zurück, ändert sich der Bestand eines geprüften Ordners, und es gibt kein APPEND."""
    bestand = {}
    for name in sorted(o, key=str.casefold):
        if name in ausser or o[name][1] & {b"\\noselect", b"\\nonexistent"}:
            continue
        val = oeffne(c, o, name)
        for feld, wert in _TESTMAIL_MERKMALE:
            if _uid_suche(c, "Suche nach früherer Testmail", feld, zitat(wert)):
                raise Stopp(f"Frühere Testmail in „{name}“ gefunden. Keine zweite Testmail. "
                            "Nur mit dem ursprünglichen Nachweis und move-test --fortsetzen weiter. Fehlt er: klaeren --anker.")
        liste = _testmail_bestand(c)
        _testmail_kopfkontrolle(c, name, liste)
        bestand[name] = (val, sha(str(liste).encode()))
    # Eine Mail könnte zwischen zwei Ordnerprüfungen in einen bereits geprüften Ordner wandern.
    if ordnerliste(c) != o:
        raise Stopp("Ordnerliste geändert. Keine Testmail erstellt.")
    for name, stand in bestand.items():
        val = oeffne(c, o, name)
        if (val, sha(str(_testmail_bestand(c)).encode())) != stand:
            raise Stopp("Ordnerbestand geändert. Keine Testmail erstellt.")
        if name in ("INBOX", testordner()):
            sicher, grund = _pruefe_keine_deleted(c, name)
            if not sicher:
                raise Stopp(grund)


def _suchsperre_selbstpruefung(c, o, d):
    """Nur lesend: Findet iCloud die vorhandene Testmail über dieselben Merkmale wie die Sperre vor APPEND?

    Das Ergebnis wird gemeldet und sperrt die Wiederaufnahme nicht. Die Sperre schützt nur vor
    einem künftigen APPEND, die Wiederaufnahme legt keine Mail an.
    """
    if oeffne(c, o, testordner()) != d["ziel_val"]:
        raise Stopp("UIDVALIDITY während der Wiederaufnahme geändert.")
    erwartet, befunde, weitere = d["append_uid"], [], set()
    for feld, wert in _TESTMAIL_MERKMALE:
        try:
            teile = _uid_suche(c, "Selbstprüfung der Suchsperre", feld, zitat(wert))
        except imaplib.IMAP4.abort:
            raise
        except imaplib.IMAP4.error:
            befunde.append(f"{feld}: Suche abgelehnt")
            continue
        except Stopp as ex:
            befunde.append(f"{feld}: " + ("Suche abgelehnt" if "fehlgeschlagen" in str(ex) else "Antwort unklar"))
            continue
        if erwartet not in teile:
            befunde.append(f"{feld}: Testmail nicht gefunden")
        else:
            weitere.update(str(t) for t in teile if t != erwartet)
    if befunde:
        return ("Suchsperre gegen zweite Testmail: NICHT belegt (" + "; ".join(befunde) + "). "
                "Eine neue Probe ist dann nur durch den lokalen Nachweis gesperrt.")
    zusatz = f" Weitere passende Mails in „{testordner()}“: UID {', '.join(sorted(weitere, key=int))}." if weitere else ""
    return (f"Suchsperre gegen zweite Testmail: wirksam. FROM und SUBJECT finden in „{testordner()}“ "
            f"die Testmail an UID {d['append_uid']}.{zusatz}")


def _test_anlegen(c, o, iv, zv, pfad, gespeichert=lambda: None):
    daten = _testmail(secrets.token_hex(24), email.utils.format_datetime(dt.datetime.now(dt.timezone.utc)))
    d = {"format": 1, "bindung": c.move_bindung, "zeit_utc": jetzt(),
         "sha256": sha(daten), "ziel_val": zv, "inbox_val": iv, "phase": "vor_append"}
    schreibe(pfad, d)
    gespeichert()
    c.response("APPENDUID")
    ok(c.append(zitat(o[testordner()][0]), r"(\Seen)", None, daten), "APPEND der Testmail")
    au = _uid_antwort(c, "APPENDUID", 2)
    if not au or au[0] != zv:
        raise Stopp("APPENDUID fehlt oder passt nicht. Testmail manuell prüfen, nicht wiederholen.")
    d.update(phase="append_bestaetigt", append_uid=au[1])
    schreibe(pfad, d)
    return d


def _sicherung_lesen(z):
    """MoveNachweis.alt.json oder None, wenn es sie nicht gibt."""
    try:
        alt = lade(z / "MoveNachweis.alt.json", {})
    except Stopp:
        alt = {"sha256": ""}
    if alt and not re.fullmatch(r"[a-f0-9]{64}", str(alt.get("sha256", ""))):
        raise Stopp("MoveNachweis.alt.json, die Sicherung des früheren MOVE-Nachweises, ist nicht lesbar. Nichts geändert. Dem "
                    "Nutzer melden. Nach seinem Ja die Datei aus zustand/ an einen anderen Ort legen, nicht löschen, und den "
                    "Befehl wiederholen.")
    return alt or None


def _nachweis_sichern(z, d):
    """Alten Nachweis als Kopie aufheben. Ein abgebrochener Test oder Umzug verdrängt dort nie den letzten abgeschlossenen."""
    def fertig(n):
        return n is not None and n.get("phase") == "bestaetigt" and n.get("umzug") is None

    if d is not None and (fertig(d) or not fertig(_sicherung_lesen(z))):
        schreibe(z / "MoveNachweis.alt.json", d)


def _testordner_vergessen(z):
    """Erst wenn der neue Nachweis für den Zielordner gespeichert ist. So gibt es nie einen Stand ohne Nachweis."""
    pfad_e, datei = _einstellungen_datei(z)
    if "testordner" in datei:
        del datei["testordner"]
        schreibe(pfad_e, datei)


def _append_nie_gesendet(c, d):
    """Neuer Nachweis, aber die Einstellung testordner steht noch da: Sie fällt immer vor dem APPEND weg.

    Der Abbruch lag also davor, es ist keine Testmail unterwegs."""
    return d["phase"] == "vor_append" and d["bindung"] != c.move_bindung


def _bewegung_offen(z):
    return any(v.get("status") in ("in_arbeit", "unklar") or v.get("transfer") is not None
               for v in (*lade(z / "Verlauf.json", {}).values(), *_freigaben(z).values()))


def _bewegung_ungeklaert(z):
    """Nur Bewegungen, die klaeren abschließen kann. Eine ungeklärte Abmeldung hat mit dem Anker nichts zu tun."""
    return _offene_mailfreigabe(z) or any(v.get("transfer") is not None or v.get("status") == "in_arbeit"
                                          for v in lade(z / "Verlauf.json", {}).values())


def _neue_testmail(c, o, z, pfad, iv, zv, vorher=None, ausser=frozenset()):
    """Erst suchen, dann genau ein APPEND in den Testordner.

    vorher: Der Test ersetzt einen früheren. Es läuft nach der Suche und sichert den alten Nachweis."""
    # Auch verschiedene --zustand-Pfade derselben Installation serialisieren.
    with open(__file__, "rb") as probe:
        try:
            fcntl.flock(probe, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise Stopp("Andere MOVE-Probe läuft. Kein APPEND.") from None
        _keine_fruehere_testmail(c, o, ausser)
        if status_uidvalidity(c, o, testordner()) != zv:
            raise Stopp("Testordner ersetzt. Kein APPEND.")
        if vorher is None:
            return _test_anlegen(c, o, iv, zv, pfad)
        vorher()
        return _test_anlegen(c, o, iv, zv, pfad, lambda: _testordner_vergessen(z))


def _probe_ausfuehren(c, o, pfad, d, digest, stand):
    """Testmail in die INBOX und zurück. Schreibt jede Phase vor dem nächsten Schritt in den Nachweis."""
    uid, iv, zv = d["append_uid"], d["inbox_val"], d["ziel_val"]
    # Beide Quellen vor dem Hinweg prüfen, damit die Probe nicht in der INBOX strandet.
    for name in (testordner(), "INBOX"):
        oeffne(c, o, name)
        sicher, grund = _pruefe_keine_deleted(c, name)
        if not sicher:
            raise Stopp(grund)

    def hinweg_beginnen():
        # Vor dem Senden dauerhaft sperren. Ein unklarer MOVE darf nie wiederholt werden.
        d.update(phase="hinweg_gestartet", server_sha256=digest)
        schreibe(pfad, d)

    hin, angekommen = _test_schritt(c, o, testordner(), "INBOX", uid, zv, iv, digest,
                                    stand=stand, vor_move=hinweg_beginnen)
    d.update(phase="vor_rueckweg", hin=hin, inbox_uid=hin[2])
    schreibe(pfad, d)
    rueck, _ = _test_schritt(c, o, "INBOX", testordner(), hin[2], iv, zv, digest, stand=angekommen)
    if rueck[2] <= uid:
        raise Stopp("Ziel-UID nach Rückweg unplausibel. Testmail prüfen.")
    d.update(phase="bestaetigt", zurueck=rueck, ziel_uid=rueck[2])
    schreibe(pfad, d)
    print(f"MOVE bestätigt. Beide COPYUIDs und Inhalte geprüft. Die Testmail bleibt in „{testordner()}“.")


def cmd_move_test(a, z):
    """Eine synthetische Nachricht, zwei einzeln bestätigte UID MOVEs. Niemals aufräumen."""
    global TESTORDNER
    if a.ersetzen and a.fortsetzen:
        raise Stopp("--ersetzen und --fortsetzen schließen sich aus.")
    if not a.ausfuehren and not a.fortsetzen:
        t = ZIEL if a.ersetzen else testordner()
        print(f"Vorschau ohne Anmeldung. Eine Testmail per APPEND in „{t}“, "
              f"UID MOVE nach INBOX und zurück. Sie bleibt in „{t}“. Keine Löschung.")
        return
    with sperre(z):
        if _bewegung_offen(z):
            raise Stopp("Offener Transfer oder laufende Freigabe. MOVE-Test gesperrt.")
        pfad = z / "MoveNachweis.json"
        with sitzung(z, frist=False) as c:
            if not c.move_endpoint_ok:
                raise Stopp("Unerwarteter Server. Keine Testmail erstellt.")
            try:
                d, neu_beginnen = _move_protokoll(c, fortsetzen=a.fortsetzen), False
            except Stopp:
                d = _move_protokoll(c, abgebrochen=True) if a.ersetzen else None
                if d is None or not _append_nie_gesendet(c, d):
                    raise
                neu_beginnen = True
            if a.ersetzen:
                o = ordnerliste(c)
                if d is not None and not neu_beginnen and not _testordner_verloren(c, o, d):
                    raise Stopp("Der MOVE-Nachweis und sein Ordner sind noch da. Kein neuer Test. "
                                "Die Testmail nimmt zielordner --umziehen mit. Fehlt sie, klaeren --anker.")
                if ZIEL not in o:
                    raise Stopp(f"Zielordner „{ZIEL}“ fehlt. Erst zielordner --anlegen. Keine Testmail erstellt.")
                TESTORDNER = None  # Getestet wird im Zielordner. Gespeichert wird das erst nach der Suche.
                c.move_bindung = _bindung(c, ZIEL)
            elif d is not None and d["phase"] == "bestaetigt":
                hat_move(c)
                print("MOVE-Test bereits bestätigt. Keine weitere Testmail erstellt.")
                return
            o = ordnerliste(c)
            _testordner(o)
            iv, zv = oeffne(c, o, "INBOX"), oeffne(c, o, testordner())
            if a.fortsetzen:
                if d is None or (iv, zv) != (d["inbox_val"], d["ziel_val"]):
                    raise Stopp("Nachweis fehlt oder UIDVALIDITY geändert. Keine Wiederaufnahme.")
            else:
                alt = d
                d = _neue_testmail(c, o, z, pfad, iv, zv,
                                   (lambda: _nachweis_sichern(z, alt)) if a.ersetzen else None)
            digest, stand = _test_append_pruefen(c, o, d, fortsetzen=a.fortsetzen)
            if a.fortsetzen:
                print(_suchsperre_selbstpruefung(c, o, d))
            uid = d["append_uid"]
            if not a.ausfuehren:
                _test_quelle(c, o, testordner(), uid, zv, digest, schreiben=False, stand=stand)
                print("Wiederaufnahme geprüft. Testmail eindeutig, kein APPEND, kein MOVE. Nachweis unverändert.")
                return

            _probe_ausfuehren(c, o, pfad, d, digest, stand)


@contextlib.contextmanager
def sitzung(zustand, *, frist=True):
    basis = 30 if os.environ.get("ICLOUD_MAIL_TESTSERVER") else 180
    lauffrist = _LaufFrist(MAX_LAUFZEIT if frist else None, basis)
    c = verbinde(zustand, frist=lauffrist)
    try:
        yield c
    finally:
        # iCloud beendet die Abmeldung gelegentlich mit einem Abbruch. Das darf das Ergebnis nicht verwerfen.
        if not _frist_abgelaufen(c):
            with contextlib.suppress(Exception):
                c.logout()
        with contextlib.suppress(Exception):
            c.shutdown()


# ---------- IMAP-Helfer ----------
def ok(antwort, was):
    typ, daten = antwort
    if typ != "OK":
        raise Stopp(f"{was} fehlgeschlagen ({typ}).")
    return daten


def zitat(name):
    if any(z in name for z in (b"\r", b"\n", b"\0")):
        raise Stopp("Ungültiger Ordnername.")
    return (b'"' + name.replace(b"\\", b"\\\\").replace(b'"', b'\\"') + b'"').decode("ascii")


def utf7_lesen(b):
    def teil(m):
        z = m[1].replace(",", "/")
        return base64.b64decode(z + "=" * (-len(z) % 4)).decode("utf-16-be") if z else "&"
    return re.sub(r"&([^\-]*)-", teil, b.decode("ascii"))


def utf7_schreiben(text):
    """Ordnername in IMAP-UTF-7 (RFC 3501, Abschnitt 5.1.3)."""
    aus, puffer = [], []

    def leeren():
        if puffer:
            roh = "".join(puffer).encode("utf-16-be")
            aus.append("&" + base64.b64encode(roh).decode("ascii").rstrip("=").replace("/", ",") + "-")
            puffer.clear()
    for zeichen in text:
        if 0x20 <= ord(zeichen) <= 0x7e:
            leeren()
            aus.append("&-" if zeichen == "&" else zeichen)
        else:
            puffer.append(zeichen)
    leeren()
    roh = "".join(aus).encode("ascii")
    if utf7_lesen(roh) != text:
        raise Stopp("Ordnername lässt sich nicht eindeutig kodieren.")
    return roh


LISTE = re.compile(rb'^\(([^)]*)\) (NIL|"(?:[^"\\]|\\.)*") (.+)$')


class Ordnerliste(dict):
    """{lesbarer Name: (Name auf der Leitung, Flags)}, dazu die Angaben des Servers zur Hierarchie."""

    def __init__(self):
        super().__init__()
        self.trenner = set()  # alle gemeldeten Trennzeichen, ohne NIL
        self.teile = {}       # lesbarer Name -> Ordnernamen je Ebene
        self.leitung = {}     # lesbarer Name -> dieselben Ebenen, wie der Server sie schreibt

    def umbenennen(self, alt, neu):
        for d in (self, self.teile, self.leitung):
            d[neu] = d.pop(alt)


def _trennzeichen(feld):
    """Trennzeichen aus einer LIST-Zeile. None bei NIL oder unlesbarer Angabe, dann gibt es keine Pfade."""
    zeichen = re.sub(rb"\\(.)", rb"\1", feld[1:-1]) if feld and feld != b"NIL" else b""
    return zeichen if len(zeichen) == 1 and 0x20 <= zeichen[0] <= 0x7e else None


def _ebenen(roh, trenner):
    """Ebenen eines Ordners. Getrennt wird auf der Leitung: Ein kodiertes Trennzeichen gehört zum Namen."""
    teile = [b""]
    for stueck in re.findall(rb"&[^-]*-|[\s\S]", roh):
        if stueck == trenner:
            teile.append(b"")
        else:
            teile[-1] += stueck
    return tuple(teile)


def _sauber_kodiert(roh):
    """Steht jeder kodierte Abschnitt für genau die Zeichen, die er anzeigt? Sonst sieht ein fremder Name gleich aus."""
    for z in re.findall(rb"&([^-]+)-", roh):
        z = z.replace(b",", b"/")
        if base64.b64encode(base64.b64decode(z + b"=" * (-len(z) % 4))).rstrip(b"=") != z:
            return False
    return True


def ordnerliste(c):
    erg = Ordnerliste()
    for zeile in ok(c.list(), "Ordnerliste"):
        if zeile is None or zeile == b"":
            continue
        if isinstance(zeile, tuple):
            m, roh = re.match(rb'^\(([^)]*)\)(?: (NIL|"(?:[^"\\]|\\.)*"))?', zeile[0]), zeile[1]
        else:
            m = LISTE.fullmatch(zeile)
            roh = m[3] if m else b""
            if roh.startswith(b'"'):
                roh = re.sub(rb"\\(.)", rb"\1", roh[1:-1])
        if not m:
            raise Stopp("Ordnerliste nicht lesbar.")
        trenner = _trennzeichen(m[2])
        try:
            name, ebenen = utf7_lesen(roh), _ebenen(roh, trenner)
            teile = tuple(unicodedata.normalize("NFC", utf7_lesen(t)) for t in ebenen)
        except ValueError:
            raise Stopp(f"Der Name eines Ordners ist fehlerhaft kodiert ({ascii(roh)[2:-1]}). Nichts geändert. Der Nutzer "
                        "benennt ihn in Mail um.") from None
        if name in erg:
            raise Stopp(f"Mehrdeutige Ordnerliste. Zwei Ordner werden beide als „{name}“ angezeigt, einer ist fehlerhaft "
                        "kodiert. Nichts geändert. Der Nutzer benennt einen davon in Mail um.")
        erg[name] = (roh, set(m[1].lower().split()))
        erg.teile[name], erg.leitung[name] = teile, ebenen
        if trenner:
            erg.trenner.add(trenner.decode("ascii"))
    # Umlaute können auf dem Server zerlegt sein. Der eingestellte Name findet den Ordner trotzdem.
    # Der Spamordner behält seinen Servernamen. Er ist Quelle, seine Mails stehen so in Prüfliste und Verlauf.
    for name in {ZIEL, testordner(), *FRUEHERE_ZIEL} - set(erg):
        treffer = [n for n in erg if unicodedata.normalize("NFC", n) == name and _sauber_kodiert(erg[n][0])
                   and b"\\junk" not in erg[n][1]]
        if len(treffer) == 1:
            erg.umbenennen(treffer[0], name)
    return erg


def _servername(o, name):
    """Name des Ordners in der Schreibweise des Servers. Nur eingestellte Ordner heißen in der Liste anders."""
    return utf7_lesen(o[name][0]) if name in o else name


def finde_ordner(ordner, name, attr=None):
    if attr:
        matches = [n for n, (_, fl) in ordner.items() if attr in fl]
        if len(matches) > 1:
            raise Stopp("Mehrere Systemordner mit demselben Merkmal.")
        if matches:
            return matches[0]
    return name if name in ordner else None


def _passende_ordner(o, name):
    """Alle Ordner, die mit diesem Namen gemeint sein können: Name wie auf dem Server oder Pfad mit „/“.

    Ein Ordner mit „/“ im eigenen Namen ist kein Unterordner. Er passt nur mit seinem ganzen Namen."""
    gesucht = unicodedata.normalize("NFC", name)
    return [n for n in o if gesucht in _rufnamen(o, n)]


def _rufnamen(o, n):
    namen = {unicodedata.normalize("NFC", n)}
    if not any(PFAD in t for t in o.teile[n]):
        namen.add(PFAD.join(o.teile[n]))
    return namen


def _zwillinge(o):
    """Namen, die auf mehrere Ordner passen: [(Name, Ordner)]."""
    gruppen = {}
    for n in o:
        for ruf in _rufnamen(o, n):
            gruppen.setdefault(ruf, []).append(n)
    # Unter einem anderen Trennzeichen hat dasselbe Paar zwei Rufnamen. Gemeldet wird es einmal, mit „/“.
    einmal = {}
    for ruf, namen in sorted(gruppen.items(), key=lambda x: (PFAD not in x[0], x[0])):
        if len(namen) > 1:
            einmal.setdefault(frozenset(namen), (ruf, namen))
    return sorted(einmal.values())


def _zwilling_text(o, name, treffer):
    if len({o.teile[n] for n in treffer}) == 1:
        return (f"{len(treffer)} Ordner heißen „{name}“, ihre Umlaute sind nur verschieden gespeichert. "
                "Der Nutzer benennt in Mail einen davon um oder legt sie zusammen.")
    return (f"„{name}“ passt auf {len(treffer)} Ordner: " + " und ".join(sorted(f"„{' › '.join(o.teile[n])}“" for n in treffer))
            + f" (› trennt Ober- und Unterordner). Der Nutzer benennt in Mail den Ordner mit „{PFAD}“ im Namen um.")


def waehle_ordner(o, name):
    """Frei angegebener Ordner, so wie ihn die Ordnerliste führt. Umlaute dürfen in beiden Formen kommen.

    Nur dieser Name kommt in Verlauf und Freigaben. Passt die Angabe auf mehrere Ordner, stoppt sie, auch bei genau
    passender Schreibweise: Der Nutzer kann nicht erkennen, welcher gemeint ist."""
    treffer = _passende_ordner(o, name)
    if len(treffer) > 1:
        raise Stopp(_zwilling_text(o, unicodedata.normalize("NFC", name), treffer) + " Nichts geändert.")
    if treffer:
        if treffer[0] != name and not _sauber_kodiert(o[treffer[0]][0]):
            raise Stopp(f"Im Postfach sieht ein Ordner aus wie „{name}“, sein Name ist aber fehlerhaft kodiert. Nichts geändert. "
                        "Der Nutzer benennt ihn in Mail um.")
        return treffer[0]
    gesucht = unicodedata.normalize("NFC", name).strip().casefold()
    nah = sorted(n for n in o if gesucht in {unicodedata.normalize("NFC", n).strip().casefold(),
                                             PFAD.join(o.teile[n]).strip().casefold()})
    raise Stopp(f"Ordner „{name}“ gibt es nicht. Nichts geändert. "
                + ("Gemeint ist vielleicht " + " oder ".join(f"„{n}“" for n in nah) + "." if nah
                   else "verbindung zeigt alle Ordner."))


def quellen(o):
    namensliste = []
    for name in QUELLEN:
        real = finde_ordner(o, name, b"\\junk" if name == "Junk" else None)
        if not real or b"\\noselect" in o[real][1]:
            raise Stopp(f"Quellordner „{name}“ fehlt oder ist nicht lesbar.")
        if real in namensliste or real.casefold() in {ZIEL.casefold(), testordner().casefold()}:
            raise Stopp("Quellordner doppelt oder identisch mit Filterziel.")
        namensliste.append(real)
    return namensliste


def pruefe_ziel(o):
    _pruefe_trennzeichen(o, ZIEL)
    pruefe_ordner(o, ZIEL)


_SYSTEMMERKMALE = {b"\\junk", b"\\trash", b"\\sent", b"\\drafts", b"\\archive", b"\\all", b"\\flagged", b"\\important"}


def pruefe_ordner(o, target):
    gesucht = unicodedata.normalize("NFC", target).casefold()
    if target not in o and any(unicodedata.normalize("NFC", n) == target and b"\\junk" in o[n][1] for n in o):
        raise Stopp("Ein Systemordner darf nicht als Filterziel verwendet werden.")
    if any(n != target and unicodedata.normalize("NFC", n).casefold() == gesucht for n in o):
        raise Stopp(f"Ordner „{target}“ hat eine uneindeutige Schreibweise: Es gibt mehrere, die sich nur in Umlauten oder Groß- "
                    "und Kleinschreibung unterscheiden. Der Nutzer benennt in Mail einen davon um oder legt sie zusammen.")
    if target in o:
        flags = o[target][1]
        if flags & {b"\\noselect", *_SYSTEMMERKMALE}:
            raise Stopp("Ein Systemordner darf nicht als Filterziel verwendet werden.")


def status_uidvalidity(c, ordner, name):
    """UIDVALIDITY per STATUS, ohne den ausgewählten Ordner zu wechseln."""
    daten = ok(c.status(zitat(ordner[name][0]), "(UIDVALIDITY)"), f"Status von {name}")
    werte = {int(x) for d in daten if isinstance(d, bytes) for x in re.findall(rb"UIDVALIDITY (\d+)", d)}
    if len(werte) != 1:
        raise Stopp(f"UIDVALIDITY von „{name}“ nicht eindeutig. Nichts verschoben.")
    return werte.pop()


def oeffne(c, ordner, name, schreiben=False):
    if name not in ordner:
        raise Stopp(f"Ordner „{name}“ gibt es nicht.")
    ok(c.select(zitat(ordner[name][0]), readonly=not schreiben), f"Ordner {name} öffnen")
    if c.response("UIDNOTSTICKY")[1] != [None]:
        raise Stopp("Ordner ohne dauerhafte UIDs gesperrt.")
    val = _uid_antwort(c, "UIDVALIDITY", 1)
    if not val:
        raise Stopp("UIDVALIDITY fehlt oder ist nicht eindeutig.")
    return val[0]


def uids(c, *kriterien):
    """UIDs einer lesenden Suche. Eine nicht verstandene Antwort (etwa ESEARCH) ist ein Fehler, kein leeres Ergebnis."""
    c.response("ESEARCH")
    daten = ok(c.uid("SEARCH", *kriterien), "Suche")
    if c.response("ESEARCH")[1] != [None]:
        raise Stopp("Suche: Antwort in unerwartetem Format (ESEARCH). Nichts gespeichert.")
    if any(x is not None and not isinstance(x, bytes) for x in daten):
        raise Stopp("Suche: Antwort nicht lesbar. Nichts gespeichert.")
    teile = b" ".join(x for x in daten if isinstance(x, bytes)).split()
    if any(not re.fullmatch(rb"[1-9]\d{0,9}", t) for t in teile):
        raise Stopp("Suche: Antwort nicht lesbar. Nichts gespeichert.")
    return list(dict.fromkeys(int(t) for t in teile))


def _parse_internaldate(meta):
    m = re.search(rb'INTERNALDATE\s+"([^"]+)"', meta, re.I)
    if not m:
        return None
    try:
        t = email.utils.parsedate_to_datetime(m[1].decode("ascii", "replace"))
        return (t if t.tzinfo else t.replace(tzinfo=dt.timezone.utc)).astimezone(dt.timezone.utc).isoformat(timespec="seconds")
    except Exception:
        return None


def hole_detail(c, uid, teil="BODY.PEEK[]"):
    """Liefert dict {roh, flags, flags_ok, internal_utc, modseq} oder None. Prüft alle FETCH-Teile der UID."""
    want_modseq = "CONDSTORE" in getattr(c, "capabilities", ())
    felder = f"(UID FLAGS {'MODSEQ ' if want_modseq else ''}INTERNALDATE RFC822.SIZE {teil})"
    antwort = c.uid("FETCH", str(uid), felder)
    if antwort[0] == "NO":
        raise MailUnlesbar("Mail lesen fehlgeschlagen (NO).")
    daten = ok(antwort, "Mail lesen")
    bodies = []
    metas = []
    idx = 0
    uid_rx = re.compile(rb"\bUID\s+%d\b" % uid)
    while idx < len(daten):
        item = daten[idx]
        if isinstance(item, tuple):
            hdr, roh = item[0], item[1]
            tail = b""
            if idx + 1 < len(daten) and isinstance(daten[idx + 1], bytes) and b"FETCH" not in daten[idx + 1]:
                tail = daten[idx + 1]
                idx += 1
            meta = hdr + b" " + tail
            if uid_rx.search(meta):
                bodies.append((meta, roh))
                metas.append(meta)
        elif isinstance(item, bytes) and uid_rx.search(item):
            metas.append(item)
        idx += 1
    if not bodies:
        if metas or any(isinstance(i, tuple) for i in daten):
            raise MailUnlesbar("Unvollständige FETCH-Antwort. Mail nicht eindeutig lesbar.")
        return None
    if len(bodies) != 1:
        raise MailUnlesbar("Die Mail wurde nicht eindeutig geliefert.")
    body_meta, roh = bodies[0]
    if teil == "BODY.PEEK[]":
        gr = re.search(rb"RFC822\.SIZE\s+(\d+)", body_meta)
        if not gr or int(gr[1]) != len(roh):
            raise MailUnlesbar("Die Mail wurde nicht vollständig geliefert (Größe weicht ab).")
    flags = set()
    flag_staende = set()
    modseq = None
    for m_bytes in metas:
        fl = re.search(rb"FLAGS\s+\(([^)]*)\)", m_bytes, re.I)
        if fl:
            # \Recent ist sitzungsbezogen (RFC 3501 2.3.2) und keine Änderung der Mail.
            stand = frozenset(f.lower() for f in fl[1].split()) - {b"\\recent"}
            flag_staende.add(stand)
            flags.update(stand)
        ms = re.search(rb"MODSEQ\s+\((\d+)\)", m_bytes, re.I)
        if ms:
            val_ms = int(ms[1])
            modseq = val_ms if modseq is None else max(modseq, val_ms)
    return {
        "roh": roh,
        "flags": flags,
        "flags_ok": len(flag_staende) == 1,
        "internal_utc": _parse_internaldate(body_meta),
        "modseq": modseq,
    }


def hole(c, uid, teil="BODY.PEEK[]"):
    """(Rohdaten, Flags, internaldate_utc) oder (None, set(), None)."""
    d = hole_detail(c, uid, teil=teil)
    if not d:
        return None, set(), None
    return d["roh"], d["flags"], d["internal_utc"]


def sha(b):
    return hashlib.sha256(b).hexdigest()


def kopf(mail, name):
    """Kopfzeile als Text. Fehlerhaft gebaute Kopfzeilen dürfen den Lauf nicht abbrechen."""
    try:
        return str(mail.get(name, ""))
    except Exception:
        return " ".join(str(v) for k, v in mail.raw_items() if k.lower() == name.lower())


def content_hash(b):
    """Dropbox-Prüfsumme: SHA-256 über die aneinandergehängten SHA-256 der 4-MiB-Blöcke."""
    return sha(b"".join(hashlib.sha256(b[i:i + 4194304]).digest() for i in range(0, len(b), 4194304)))


def _download_pruefen(datei, original=None):
    """Dropbox-Hash einer separaten regulären Datei mit beschränktem Speicherbedarf."""
    pfad = Path(datei)
    fd = os.open(pfad, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as f:
        start = os.fstat(fd)
        if not stat.S_ISREG(start.st_mode) or start.st_nlink != 1:
            raise Stopp("Nur eine separate reguläre Datei als Rückdownload verwenden.")
        if original and original.exists() and os.path.samestat(start, original.stat()):
            raise Stopp("Die Arbeitsdatei ist kein Rückdownload.")
        gesamt, groesse = hashlib.sha256(), 0
        while block := f.read(4 * 1024 * 1024):
            gesamt.update(hashlib.sha256(block).digest())
            groesse += len(block)
        ende = os.fstat(fd)
        if (groesse != start.st_size or ende.st_size != start.st_size
                or ende.st_mtime_ns != start.st_mtime_ns or ende.st_ctime_ns != start.st_ctime_ns
                or not os.path.samestat(ende, pfad.lstat())):
            raise Stopp("Rückdownload wurde während der Prüfung verändert.")
    return {"size": groesse, "content_hash": gesamt.hexdigest()}


def cmd_dropbox_hash(a, z):
    print(json.dumps(_download_pruefen(a.datei)))


def mid_hash(mail):
    mid = re.sub(r"\s", "", kopf(mail, "Message-ID"))
    return sha(mid.encode("utf-8", "replace")) if mid else None


# ---------- Einmalcodes maskieren (Fund 8, #15) ----------
# Bewusst mehrere kleine Muster statt eines großen: Ein gemeinsames Muster lief bei Text wie
# "code-code-…" exzessiv zurück und hielt den ganzen Lauf auf. Jeder Schritt hier ist linear.
_CODE_WORT = re.compile(r"(?i)(?:code|passcode|otp|2fa|tan|pin|token)\b")
_CODE_VERBEN = (re.compile(r"(?i)\s+(?:ist|lautet|wäre|waere)"), re.compile(r"(?i)\s+is"))
_CODE_TRENNER = re.compile(r"\s*(?:[:=\-]\s*)?")
_CODE_DATUM = re.compile(r"20\d\d[-.]\d\d[-.]\d\d\b")
_CODE_ZIFFERN = re.compile(r"\d{2,4}(?:[\s-]\d{2,4})+\b")
_CODE_ZEICHEN = re.compile(r"(?i)[a-z0-9]{4,12}(?:-[a-z0-9]{2,6})*\b")
_CODE_LAUF = re.compile(r"(?i)[a-z0-9-]*")
# Alles, was (?i)[a-zäöüß] trifft, auch die Sonderfälle İ, ı, ſ und das Kelvinzeichen.
_CODE_BUCHSTABEN = frozenset("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZäöüßÄÖÜ\u1e9e\u0130\u0131\u017f\u212a")
_URL_TOKEN = re.compile(r"(?i)([?&](?:token|code|otp|auth|magic|session|ticket|key)=)([^&\s\"'<>]+)")
_BETREFF_CODE = re.compile(r"(?i)\b(?:otp|tan|pin|anmeld|bestätig|verifizier|sicherheit|login)\b")
_BETREFF_CODE_ENDE = re.compile(r"(?i)code\b")
_GRUPPIERTE_ZIFFERN = re.compile(r"\b(?:\d{3}[\s-]?\d{3}|\d{4}[\s-]\d{4}|\d{2}[\s-]\d{2}[\s-]\d{2})\b")


def _wortanfang(text, i):
    """Steht vor Position i nur noch der Anfang desselben Wortes? „Anmeldecode“ ja, „x9code“ nein."""
    while i and text[i - 1] in _CODE_BUCHSTABEN:
        i -= 1
    return not i or not (text[i - 1].isalnum() or text[i - 1] == "_")


def _maskiere_kontext(text):
    """Blendet Werte hinter einem Codewort aus („Ihr Code lautet: 1234“). Laufzeit linear zur Textlänge."""
    teile, kopiert, suche = [], 0, 0
    lauf = (0, 0, -1)  # Anfang, Ende und letzte Ziffer der zuletzt untersuchten Zeichenkette

    def ziffer_folgt(p):
        nonlocal lauf
        if not lauf[0] <= p < lauf[1]:
            ende = _CODE_LAUF.match(text, p).end()
            letzte = max(text.rfind(z, p, ende) for z in "0123456789")
            lauf = (p, ende, ende if text[ende:ende + 1].isdecimal() else letzte)
        return lauf[2] >= p

    def wert(ende):
        for verb in (*_CODE_VERBEN, None):
            m = verb.match(text, ende) if verb else None
            if verb and not m:
                continue
            p = _CODE_TRENNER.match(text, m.end() if m else ende).end()
            if _CODE_DATUM.match(text, p):
                continue
            w = _CODE_ZIFFERN.match(text, p) or (_CODE_ZEICHEN.match(text, p) if ziffer_folgt(p) else None)
            if w:
                return w
        return None

    while wort := _CODE_WORT.search(text, suche):
        w = wert(wort.end()) if _wortanfang(text, wort.start()) else None
        if w is None:
            suche = wort.start() + 1
            continue
        teile += (text[kopiert:w.start()], "[CODE AUSGEBLENDET]")
        kopiert = suche = w.end()
    return "".join(teile) + text[kopiert:]


def _nennt_code(text):
    return bool(_BETREFF_CODE.search(text)) or any(
        _wortanfang(text, m.start()) for m in _BETREFF_CODE_ENDE.finditer(text))


def maskiere_codes(text, betreff_hinweis=""):
    if not text:
        return text
    out = _URL_TOKEN.sub(r"\1[CODE AUSGEBLENDET]", _maskiere_kontext(text))
    if _nennt_code(text) or _nennt_code(betreff_hinweis or ""):
        out = _GRUPPIERTE_ZIFFERN.sub("[CODE AUSGEBLENDET]", out)
    return out


# ---------- Mail lesen ----------
class Eingabegrenze(Stopp):
    """Nur feste Feldnamen und Zahlen, keine fremden Kopfzeilen in Fehlermeldungen."""


class Lesezeitgrenze(Eingabegrenze):
    """Lokales Zeitlimit abgelaufen; hängt von der Maschine ab, nächster Lauf versucht es erneut."""


class _LesezeitAbgelaufen(BaseException):
    """Auch durch die lokalen except-Exception-Fallbacks des Parsers hindurch abbrechen."""


def _mit_lesezeit(fn, *args, **kwargs):
    """Nur für die lokale Auswertung im CLI-Hauptthread. Kein IMAP, MOVE oder Schreiben."""
    if threading.current_thread() is not threading.main_thread():
        return fn(*args, **kwargs)
    limit = MAX_LESEZEIT
    rest, intervall = signal.getitimer(signal.ITIMER_REAL)
    if 0 < rest <= limit:  # Schon durch den Aufrufer begrenzt.
        return fn(*args, **kwargs)

    aktiv = False

    def abbruch(*_):
        nonlocal aktiv
        if aktiv:
            aktiv = False
            raise _LesezeitAbgelaufen

    start = monotonic()
    vorher = signal.signal(signal.SIGALRM, abbruch)
    try:
        try:
            aktiv = True
            signal.setitimer(signal.ITIMER_REAL, limit)
            ergebnis = fn(*args, **kwargs)
            aktiv = False
        except BaseException:
            aktiv = False
            raise
    except _LesezeitAbgelaufen:
        raise Lesezeitgrenze("Zeitlimit beim Lesen") from None
    finally:
        aktiv = False
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, vorher)
        if rest:
            signal.setitimer(signal.ITIMER_REAL, max(0.000001, rest - (monotonic() - start)), intervall)
    return ergebnis


def _kuerzung(feld, n, einheit=""):
    return f"{feld} gekürzt, insgesamt {n}{einheit}"


def _mime_umfang(roh):
    """Nur für den Hinweis nach einem Parserstopp. Trennzeilen iterativ zählen, ohne MIME-Objekte.
    Die äußere Mail zählt nicht mit. Die Sperre hängt nie von dieser Zählung ab.
    """
    grenzen = {}
    anzahl = tiefe = maximum = 0
    im_kopf, typ, fortsetzung = True, b"", False
    statusblock = False
    for zeile in roh.splitlines():
        if zeile.startswith(b"--"):
            marke = zeile.rstrip(b" \t")
            ende = marke not in grenzen and marke.endswith(b"--")
            if ende:
                marke = marke[:-2]
            if marke in grenzen:
                while next(reversed(grenzen)) != marke:
                    grenzen.popitem()
                tiefe, digest = grenzen[marke]
                statusblock = False
                if ende:
                    grenzen.popitem()
                    im_kopf = False
                else:
                    tiefe += 1
                    anzahl += 1
                    maximum = max(maximum, tiefe)
                    im_kopf, typ, fortsetzung = True, b"message/rfc822" if digest else b"", False
                continue
        if statusblock:
            # Bei message/delivery-status beginnt nach jeder Leerzeile ein neuer Teil.
            if zeile and not im_kopf:
                anzahl += 1
            im_kopf = bool(zeile)
            continue
        if not im_kopf:
            continue
        if zeile:
            if zeile.startswith((b" ", b"\t")):
                if fortsetzung and len(typ) < 8192:
                    typ += zeile
            else:
                fortsetzung = zeile[:13].lower() == b"content-type:"
                if fortsetzung:
                    typ = zeile[13:].lstrip()
            continue
        im_kopf = False
        medientyp = typ.partition(b";")[0].strip().lower()
        if medientyp.startswith(b"multipart/"):
            m = re.search(rb'(?i);\s*boundary\s*=\s*(?:"([^"]+)"|([^;\s]+))', typ)
            if m:
                grenzen[b"--" + (m[1] or m[2])] = tiefe, medientyp == b"multipart/digest"
        elif medientyp == b"message/delivery-status":
            statusblock = True
            maximum = max(maximum, tiefe + 1)
        elif medientyp.startswith(b"message/"):
            tiefe += 1
            anzahl += 1
            maximum = max(maximum, tiefe)
            im_kopf, typ, fortsetzung = True, b"", False
    return anzahl, maximum


class _MailParser(email.feedparser.BytesFeedParser):
    """Am Eintritt in jeden Teil prüfen, bevor email strukturierte Felder dekodiert.
    Die beiden Hooks des FeedParser erfassen auch weitergeleitete Nachrichten.
    """
    def __init__(self, roh):
        for name in ("_new_message", "_parse_headers", "_set_headersonly"):
            if not callable(getattr(email.feedparser.BytesFeedParser, name, None)):
                raise RuntimeError("Interne FeedParser-Schnittstelle geändert")
        super().__init__(policy=email.policy.default)
        if not isinstance(getattr(self, "_msgstack", None), list):
            raise RuntimeError("Interne FeedParser-Schnittstelle geändert")
        self.roh = roh
        self.teile = -1  # ohne die äußere Mail
        self._kopf_geprueft = False

    def _new_message(self):
        self.teile += 1
        if self.teile > MAX_TEILE or len(self._msgstack) > MAX_TIEFE:
            teile, tiefe = _mime_umfang(self.roh)
            hinweise = []
            if teile > MAX_TEILE:
                hinweise.append(_kuerzung("MIME-Teile", teile))
            if tiefe > MAX_TIEFE:
                hinweise.append(_kuerzung("MIME-Tiefe", tiefe))
            # Bei uneindeutiger MIME-Struktur keine vermeintlich exakte Teilezahl behaupten.
            raise Eingabegrenze(", ".join(hinweise) or _kuerzung("MIME-Aufbau", len(self.roh), " Bytes"))
        super()._new_message()

    def _parse_headers(self, lines):
        self._kopf_geprueft = True
        umfang = sum(map(len, lines))
        if umfang > 65536:
            raise Eingabegrenze(_kuerzung("Kopfzeilen", umfang, " Bytes"))
        super()._parse_headers(lines)
        if self._cur is None or not hasattr(self._cur, "raw_items"):
            raise RuntimeError("Interne FeedParser-Schnittstelle geändert")
        for name, wert in self._cur.raw_items():
            feld = name.lower()
            if feld.startswith("content-"):
                limit = 2048
            elif feld in _DEKODIERTE_KOEPFE:
                limit = 8192
            else:
                continue
            if len(wert) > limit:
                raise Eingabegrenze(_kuerzung("Kopffeld", len(wert), " Bytes"))

    def close(self):
        msg = super().close()
        if self.teile < 0 or not self._kopf_geprueft:
            raise RuntimeError("Interne FeedParser-Schnittstelle geändert")
        return msg


def _parse_mail(roh, nur_kopf=False):
    parser = _MailParser(roh)
    if nur_kopf:
        parser._set_headersonly()
        trenner = re.search(rb"\r\n\r\n|\n\n|\r\r", roh)
        if trenner:
            roh = roh[:trenner.end()]
    parser.feed(roh)
    return parser.close()


def _vorschau(wert, feld, limit, hinweise, betreff=""):
    # Erst vollständig maskieren. Auch ein Code an der Schnittkante muss verschwinden.
    text = maskiere_codes(wert, betreff)
    if len(text) > limit:
        hinweise.append(_kuerzung(feld, len(wert), " Zeichen"))
        ende = limit - 2
        maske = "[CODE AUSGEBLENDET]"
        pos = text.find(maske, ende - len(maske) + 1, ende + len(maske) - 1)
        if pos != -1:
            ende = pos
        return text[:ende].rstrip() + " …"
    return text


def _anzeigekopf(mail, hinweise, limit=KOPF_LIMIT):
    betreff = kopf(mail, "Subject")
    return (_vorschau(kopf(mail, "From"), "Von", limit, hinweise, betreff),
            _vorschau(kopf(mail, "To"), "An", limit, hinweise, betreff),
            _vorschau(betreff, "Betreff", limit, hinweise, betreff))


class _Text(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.text, self.links, self._stumm, self._link = [], [], 0, None

    def handle_starttag(self, tag, attrs):
        attr_map = dict(attrs)
        if tag in ("style", "script", "title"):
            self._stumm += 1
        elif tag == "a":
            ziel = attr_map.get("href") or ""
            self._link = [ziel, ""] if ziel.lower().startswith(("http://", "https://")) else None
        elif tag == "img":
            alt = " ".join(str(attr_map.get("alt") or "").split())
            if alt and not self._stumm:
                self.text.append(f" [Bild: {alt}] ")
                if self._link:
                    self._link[1] += f" {alt}"
        elif tag in ("br", "p", "div", "tr", "li", "h1", "h2", "h3", "table"):
            self.text.append("\n")

    def handle_endtag(self, tag):
        if tag in ("style", "script", "title"):
            self._stumm = max(0, self._stumm - 1)
        elif tag == "a" and self._link:
            self.links.append((" ".join(self._link[1].split()), self._link[0]))
            self._link = None

    def handle_data(self, d):
        if not self._stumm:
            self.text.append(d)
            if self._link:
                self._link[1] += d


ABMELDEWORT = re.compile(r"abmeld|abbestell|austrag|unsubscri|opt.?out|newsletter.{0,20}(kündig|beend)|e-?mail.?(einstellung|preferenc|präferenz)", re.I)


def _teil_bytes(teil):
    """Gibt (daten_bytes, defekt_bool) zurück; erkennt Base64- und MIME-Dekodierfehler."""
    defekt = bool(getattr(teil, "defects", None))
    if teil.get_content_type() == "message/rfc822":
        # Form nie ändern: Der SHA-256 dieser Bytes ist der Schlüssel im Anhangjournal. Eine andere
        # Serialisierung ließe schon abgelegte weitergeleitete Mails nach einem Update als neu gelten.
        pl = teil.get_payload()
        if isinstance(pl, list) and pl:
            try:
                return pl[0].as_bytes(), defekt
            except Exception:
                return b"", True
        try:
            return teil.as_bytes(), defekt
        except Exception:
            return b"", True
    cte = str(teil.get("Content-Transfer-Encoding") or "").strip().lower()
    if cte == "base64":
        roh_pl = teil.get_payload(decode=False)
        if isinstance(roh_pl, str):
            kompakt = re.sub(rb"\s+", b"", roh_pl.encode("ascii", "replace"))
            try:
                return base64.b64decode(kompakt, validate=True), defekt
            except (binascii.Error, ValueError):
                return (teil.get_payload(decode=True) or b""), True
    try:
        daten = teil.get_payload(decode=True)
    except Exception:
        return b"", True
    if daten is None:
        return b"", True
    return daten, defekt


def _mime_ersatzname(teil, nr):
    typ = teil.get_content_type()
    ext = mimetypes.guess_extension(typ) or ""
    if typ == "message/rfc822":
        ext = ".eml"
    elif typ == "application/pdf":
        ext = ".pdf"
    praefix = "weitergeleitete_mail" if typ == "message/rfc822" else "inline"
    return f"{praefix}_{nr}{ext}"


def _durchlaufe_mime(mail):
    """Durchläuft MIME-Teile rekursiv, erfasst message/rfc822 als eigenen Anhang ohne Vermischung."""
    ergebnis = []
    nr = [0]

    def walk(teil):
        typ = teil.get_content_type()
        try:
            fn = teil.get_filename()
        except Exception:
            fn = "(Name nicht lesbar)"
        disp = teil.get_content_disposition()
        if typ == "message/rfc822":
            nr[0] += 1
            daten, defekt = _teil_bytes(teil)
            ergebnis.append(("anhang", teil, fn or _mime_ersatzname(teil, nr[0]), daten, defekt))
            return
        if teil.is_multipart():
            for kind in teil.get_payload() or ():
                walk(kind)
            return
        ist_text_koerper = (typ in ("text/plain", "text/html") and not fn and disp != "attachment")
        if ist_text_koerper:
            ergebnis.append(("text", teil, None, None, bool(getattr(teil, "defects", None))))
        else:
            nr[0] += 1
            daten, defekt = _teil_bytes(teil)
            ergebnis.append(("anhang", teil, fn or _mime_ersatzname(teil, nr[0]), daten, defekt))

    walk(mail)
    return ergebnis


def _zerlege(roh, *, vorschau=False):
    """Erst vollständig dekodieren und maskieren, dann die Anzeige begrenzen."""
    mail = _parse_mail(roh)
    klar, htmltext, htmlroh, links, anhaenge, hinweise = [], [], [], [], [], []
    betreff = kopf(mail, "Subject")
    for art, teil, name, daten, defekt in _durchlaufe_mime(mail):
        typ = teil.get_content_type()
        if art == "anhang":
            anhaenge.append({"name": name, "typ": typ, "bytes": len(daten), **({"defekt": True} if defekt else {})})
            continue
        try:
            inhalt = teil.get_content()
        except Exception:
            inhalt = (teil.get_payload(decode=True) or b"").decode("utf-8", "replace")
            hinweise.append(f"{typ}: Zeichensatz unklar, ersatzweise gelesen")
        if typ == "text/plain":
            klar.append(inhalt)
        else:
            htmlroh.append(inhalt)

    umfang = sum(map(len, htmlroh))
    if umfang > MAX_HTML:
        # Kein Präfix parsen: HTML kann das Codewort vom Wert trennen.
        raise Eingabegrenze(_kuerzung("HTML", umfang, " Zeichen"))
    for inhalt in htmlroh:
        p = _Text()
        p.feed(inhalt)
        p.close()
        htmltext.append("".join(p.text))
        links += p.links

    def sauber(t):
        return re.sub(r"\n{3,}", "\n\n", "\n".join(" ".join(z.split()) for z in "\n".join(t).splitlines())).strip()

    abm = [(t, z) for t, z in links if ABMELDEWORT.search(t) or ABMELDEWORT.search(z)]
    for feld, liste, limit in (("Links", links, 30), ("Abmeldelinks", abm, 5), ("Anhänge", anhaenge, MAX_ANHAENGE)):
        if len(liste) > limit:
            hinweise.append(_kuerzung(feld, len(liste)))

    def linkliste(liste, art):
        return [{"text": _vorschau(t, f"{art} {nr} – Linktext", 120, hinweise, betreff),
                 "ziel": _vorschau(z, f"{art} {nr} – Linkziel", 512, hinweise, betreff)}
                for nr, (t, z) in enumerate(liste, 1)]

    for nr, a in enumerate(anhaenge[:MAX_ANHAENGE], 1):
        a["name"] = _vorschau(a["name"], f"Anhang {nr} – Anhangname", 180, hinweise, betreff)
        a["typ"] = _vorschau(a["typ"], f"Anhang {nr} – Anhangtyp", 100, hinweise)
    text, html_klar = sauber(klar), sauber(htmltext)
    inhalt = {
        "anhaenge": anhaenge[:MAX_ANHAENGE],
        "alle_links": linkliste(links[:30], "Link"),
        "abmeldelinks": linkliste(abm[:5], "Abmeldelink"),
        "lesehinweise": hinweise,
    }
    if len(anhaenge) > MAX_ANHAENGE:
        inhalt["anhaenge_gekuerzt"] = True
    if vorschau:
        vorher = len(hinweise)
        inhalt["text"] = _vorschau(text, "Text", TEXT_LIMIT, hinweise, betreff)
        inhalt["html_als_text"] = _vorschau(html_klar, "HTML-Text", TEXT_LIMIT, hinweise, betreff)
        if len(hinweise) > vorher:
            inhalt["gekuerzt"] = True
    else:
        inhalt["text"] = maskiere_codes(text, betreff)
        inhalt["html_als_text"] = maskiere_codes(html_klar, betreff)
        inhalt["html_roh"] = maskiere_codes("\n".join(htmlroh), betreff)
    return mail, inhalt


def zerlege(roh, *, vorschau=False):
    return _mit_lesezeit(_zerlege, roh, vorschau=vorschau)


def _inhalt_echtheit(mail, inhalt):
    if inhalt.get("anhaenge_gekuerzt"):
        return _unlesbar_echtheit("Anhangsliste unvollständig. Anhänge bleiben gesperrt.")
    return header_pruefung(mail)


def domain(adresse):
    a = (adresse or "").strip().strip("<>").lower()
    return a.rsplit("@", 1)[-1] if "@" in a else ""


def stamm(d):
    t = [x for x in (d or "").lower().split(".") if x]
    if len(t) >= 3 and (".".join(t[-2:]) in PUBLIC_SUFFIX_2 or (len(t[-1]) == 2 and t[-2] in _GENERIC_2LD)):
        return ".".join(t[-3:])
    return ".".join(t[-2:])


def _ist_suffix_stamm(s):
    t = [x for x in (s or "").lower().split(".") if x]
    return (len(t) <= 2 and ".".join(t) in PUBLIC_SUFFIX_2) or (len(t) == 2 and len(t[-1]) == 2 and t[0] in _GENERIC_2LD)


def passt(a, b):
    return bool(a and b) and (a == b or a.endswith("." + b) or b.endswith("." + a))


def _apple_transport(d):
    """Domains, unter denen Apple selbst weiterleitet (Hide My Email, Relay), samt Subdomains.

    Ihre Nachweise belegen nur den Transport, nie eine in der Relay-Adresse kodierte Ursprungsdomain."""
    d = (d or "").strip("[](). ").lower()
    return any(d == t or d.endswith("." + t) for t in ("icloud.com", "privaterelay.appleid.com"))


def _ist_apple_host(h):
    h = (h or "").strip("[](). ").lower()
    return any(h == d or h.endswith("." + d) for d in APPLE_AUTH_HOSTS)


_APPLE_POD = re.compile(r"p[0-9]+-(icloudmta-smtpin|mailgateway-smtp)-[a-z0-9]+(?:-[a-z0-9]+)*")
_PRUEFSTELLEN = {"dmarc.icloud.com": "dmarc", "spf.icloud.com": "spf",
                 "dkim-verifier.icloud.com": "dkim", "arc.icloud.com": "arc", "bimi.icloud.com": "bimi"}


def _ist_apple_server_host(h):
    h = (h or "").lower().removesuffix(".")
    return bool(_APPLE_POD.fullmatch(h) or (
        re.fullmatch(r"[a-z0-9-]+(?:\.[a-z0-9-]+)+", h) and _ist_apple_host(h)))


def _ohne_kommentar(text):
    # Keine Schlüsselwörter aus Kommentaren übernehmen, auch nicht aus verschachtelten.
    aus, tiefe, escaped = [], 0, False
    for ch in text:
        if escaped:
            escaped = False
        elif tiefe and ch == "\\":
            escaped = True
        elif ch == "(":
            tiefe += 1
            if tiefe == 1:
                aus.append(" ")
        elif ch == ")":
            if not tiefe:
                return ""
            tiefe -= 1
        elif not tiefe:
            aus.append(ch)
    return "" if tiefe else " ".join("".join(aus).split())


def _transport(wert):
    text = _ohne_kommentar(wert).lower().split(";", 1)[0].strip()
    m = re.match(r"^(?:from\s+([^\s;]+)\s+(?:\[[^\]]+\]\s+)?)?by\s+([^\s;]+)(?:\s|$)", text)
    if not m or len(re.findall(r"(?:^|\s)by\s+", text)) != 1:
        return "", ""
    return (m[1] or "").removesuffix("."), m[2].removesuffix(".")


def _auth_zeile(wert):
    authserv, trenn, rest = wert.partition(";")
    if not trenn or not re.fullmatch(r"[a-z0-9.-]+(?:\s+\d+)?", authserv.strip(), re.I):
        return None
    dienst = authserv.split()[0].lower()
    rest = _ohne_kommentar(rest)
    # Keine versteckten zweiten Methoden oder doppelten Identitäten in einer Klausel.
    for klausel in rest.lower().split(";"):
        methoden = re.findall(r"(?:^|\s)(dmarc|dkim|spf|arc|bimi)\s*=", klausel)
        felder = re.findall(r"(?:^|\s)(header\.[dsib]|header\.from|smtp\.mailfrom)\s*=", klausel)
        if len(methoden) > 1 or len(felder) != len(set(felder)):
            return None
    if not _ist_apple_host(dienst) or not rest:
        return None
    return dienst, rest


def _signaturen(mail):
    signaturen = []
    for k, v in mail.raw_items():
        if k.lower() != "dkim-signature":
            continue
        tags = {}
        for feld in str(v).split(";"):
            if not feld.strip():
                continue
            name, sep, wert = feld.partition("=")
            name = name.strip().lower()
            if not sep or name in tags:
                return []
            tags[name] = re.sub(r"\s+", "", wert)
        if not all(tags.get(k) for k in ("d", "s", "b", "h")):
            return []
        signaturen.append(tags)
    return signaturen


def _dkim_treffer(e, signaturen, *, ohne_selektor_erlaubt=False):
    """Signatur zum Prüfergebnis finden. Das s= der Signatur selbst bleibt Pflicht."""
    if not e["d"]:
        return []
    if not e["s"]:
        # Die Zulässigkeit prüft der Aufrufer. Zuordnung nach RFC 6008 Abschnitt 4.
        # Der Anfang von b= muss die Signatur unabhängig von ihrer Domain
        # eindeutig identifizieren. Groß-/Kleinschreibung ist relevant.
        if (not ohne_selektor_erlaubt or len(e["b"]) < 8
                or not re.fullmatch(r"[a-zA-Z0-9+/]+={0,2}", e["b"])):
            return []
        praefix = [sig for sig in signaturen if sig["b"].startswith(e["b"])]
        if len(praefix) != 1 or praefix[0]["d"].lower() != e["d"]:
            return []
        return praefix
    return [sig for sig in signaturen
            if sig["d"].lower() == e["d"] and sig["s"].lower() == e["s"]
            and (not e["b"] or sig["b"].startswith(e["b"]))]


def _ohne_dmarc_regel(dmarc, spf, dkim, ref):
    """dmarc=none: Die Domain veröffentlicht keine DMARC-Regel. Belegt ist die Mail dann nur, wenn SPF
    und jedes DKIM-Ergebnis exakt für die Absenderdomain bestehen. Das ist mindestens so streng wie ein
    DMARC-pass, der ein ausgerichtetes DKIM- oder SPF-Ergebnis verlangt. Eine Unterdomain, eine
    übergeordnete Domain oder eine Signatur eines Dritten reichen hier nicht.

    dmarc und spf: der Text nach dem Prüfdienst. dkim: alle DKIM-Klauseln des Apple-Blocks.
    """
    ref = (ref or "").lower()
    if not ref or "." not in ref or _ist_suffix_stamm(ref):
        return False
    if not re.fullmatch(r"dmarc\s*=\s*none\s+header\.from\s*=\s*" + re.escape(ref), dmarc.strip(), re.I):
        return False
    if not re.fullmatch(r"spf\s*=\s*pass\s+smtp\.mailfrom\s*=\s*(?:[^@\s;<>]+@)?" + re.escape(ref),
                        _ohne_kommentar(spf).strip(), re.I):
        return False
    return bool(dkim) and all(
        re.fullmatch(r"dkim\s*=\s*pass(?:\s+header\.[dbi]\s*=\s*[^;\s]+)+", k.strip(), re.I)
        and re.search(r"(?:^|\s)header\.d\s*=\s*" + re.escape(ref) + r"(?=\s|$)", k, re.I)
        for k in dkim)


def _direkter_apple_block(mail, block, von, ref):
    """Enger Nachweis für direkte Mails, wenn Apple header.s nicht ausgibt.

    Der Eingang und die Prüfstellen wurden bereits geprüft. Die Reihenfolge
    allein ist kein Beleg. DMARC muss exakt zum sichtbaren From passen. SPF ebenso,
    oder SPF besteht für eine andere Domain und ein DKIM-pass gilt exakt für die From-Domain.
    """
    methoden = [_PRUEFSTELLEN.get(dienst) for dienst, _ in block]
    if (len(methoden) < 5 or methoden[:3] != ["bimi", "arc", "dmarc"]
            or methoden[-1] != "spf" or any(k != "dkim" for k in methoden[3:-1])):
        return False
    if (domain(von) != ref or ref in _APPLE_RELAYS
            or (ref == "icloud.com" and "_at_" in von)):
        return False
    felder = mail.get_all("From", [])
    if (len(felder) != 1 or getattr(felder[0], "defects", ())
            or len(getattr(felder[0], "addresses", ())) != 1
            or felder[0].addresses[0].addr_spec.lower() != von):
        return False
    ohne_regel = _ohne_dmarc_regel(block[2][1], block[-1][1], [w for _, w in block[3:-1]], ref)
    if not ohne_regel and not re.fullmatch(r"dmarc\s*=\s*pass\s+header\.from\s*=\s*" + re.escape(ref),
                                           block[2][1], re.I):
        return False
    spf = re.fullmatch(r"spf\s*=\s*pass\s+smtp\.mailfrom\s*=\s*(?:[^@\s;<>]+@)?"
                       + re.escape(ref), block[-1][1], re.I)
    if not spf:
        # Bounce-Subdomain (bounces.<From-Domain>) oder Weiterleitung mit SRS:
        # SPF besteht dann für eine andere Domain. Zulässig nur, wenn ein
        # DKIM-pass exakt für die From-Domain vorliegt (strikte Ausrichtung).
        # Die Zuordnung zur Signatur prüft der Aufrufer weiter einzeln.
        if not re.fullmatch(r"spf\s*=\s*pass\s+smtp\.mailfrom\s*=\s*(?:[^@\s;<>]+@)?"
                            r"(?:[a-z0-9-]+\.)+[a-z0-9-]+", block[-1][1], re.I):
            return False
        if not any(re.search(r"(?:^|\s)header\.d\s*=\s*" + re.escape(ref) + r"(?=\s|$)", wert, re.I)
                   for _, wert in block[3:-1]):
            return False
    # Nur eine positive DKIM-Klausel je Prüffeld. Keine unbekannten oder
    # widersprüchlichen Methoden über diese Ausnahme akzeptieren.
    for _, wert in block[3:-1]:
        if not re.fullmatch(r"dkim\s*=\s*pass(?:\s+header\.[dbis]\s*=\s*[^;\s]+)+", wert, re.I):
            return False
        if not re.search(r"\sheader\.d\s*=\s*(?:[a-z0-9-]+\.)+[a-z0-9-]+(?=\s|$)", wert, re.I):
            return False
        if not re.search(r'\sheader\.b\s*=\s*("?)[a-z0-9+/]+={0,2}\1(?=\s|$)', wert, re.I):
            return False
    return True


def _direkte_signatur_passt(zeile, sig):
    """Der Selektor der Signatur selbst bleibt Pflicht. Auch header.i abgleichen."""
    if not re.fullmatch(r"[a-z0-9_-]+(?:\.[a-z0-9_-]+)*", sig["s"], re.I):
        return False
    ids = re.findall(r"(?:^|\s)header\.i\s*=\s*([^\s;]+)", zeile, re.I)
    ident = sig.get("i", "@" + sig["d"])
    lokal, trenner, dom = ident.rpartition("@")
    if (len(ids) > 1 or not trenner or not dom or "@" in lokal
            or not (dom.lower() == sig["d"].lower() or dom.lower().endswith("." + sig["d"].lower()))):
        return False
    if not ids:
        return True
    name, at, domain_id = ids[0].rpartition("@")
    return bool(at and name == lokal and domain_id.lower() == dom.lower())


def _apple_einzelblock(mail, block):
    """Nur die benannten iCloud-Dienste direkt am erkannten Eingangsserver zulassen.

    Das DKIM-Ergebnis stammt von iCloud. Die Zuordnung zur Signatur ist
    eine zusätzliche Konsistenzprüfung, keine lokale Kryptoprüfung.
    """
    ergebnisse = {}
    for dienst, rest in block:
        methode = _PRUEFSTELLEN.get(dienst)
        if not methode or (methode in ergebnisse and methode != "dkim"):
            return []
        klauseln = [k.strip() for k in rest.split(";") if k.strip()]
        if not klauseln or any(not re.match(methode + r"\s*=", k, re.I) for k in klauseln):
            return []
        for klausel in klauseln:
            felder = re.findall(r"\b(header\.[dsb]|header\.from|smtp\.mailfrom)\s*=", klausel.lower())
            if len(felder) != len(set(felder)):
                return []
            # Eine explizite, aber leere Angabe ist kein ausgelassener Selektor.
            if (methode == "dkim" and "header.s" in felder
                    and not re.search(r"\bheader\.s\s*=\s*[a-z0-9_-]+(?:\.[a-z0-9_-]+)*(?=\s|$)", klausel, re.I)):
                return []
        if methode in ("dmarc", "spf") and len(klauseln) != 1:
            return []
        if methode == "dkim" and any(not re.match(
                r"dkim\s*=\s*(pass|fail|neutral|none|temperror|permerror)\b", k, re.I) for k in klauseln):
            return []
        ergebnisse.setdefault(methode, []).append(dienst + "; " + rest)
    if not {"dmarc", "dkim", "spf"} <= ergebnisse.keys():
        return []
    auth = [zeile for k in ("dmarc", "dkim", "spf") for zeile in ergebnisse[k]]
    domains = re.findall(r"\bheader\.from\s*=\s*([^\s;]+)", ergebnisse["dmarc"][0], re.I)
    if len(domains) != 1:
        return []
    dom = domains[0].lower().strip("<>")
    ref = domain(dom) if "@" in dom else dom
    von = email.utils.parseaddr(kopf(mail, "From"))[1].lower()
    claim = _relay_claim(von)
    if claim and (_ist_apple_host(ref) or ref in _APPLE_RELAYS):
        ref = claim
    if not ref or "." not in ref or _ist_suffix_stamm(ref):
        return []
    def _rest(zeile):
        return zeile.partition(";")[2]
    relay_ohne_selektor = bool(
        claim and passt(ref, claim)
        and (re.match(r"dmarc\.icloud\.com;\s*dmarc\s*=\s*pass(?=\s|;|$)", ergebnisse["dmarc"][0], re.I)
             or (ref == claim and len(ergebnisse["spf"]) == 1 and _ohne_dmarc_regel(
                 _rest(ergebnisse["dmarc"][0]), _rest(ergebnisse["spf"][0]),
                 [k for z in ergebnisse["dkim"] for k in _rest(z).split(";") if k.strip()], ref)))
    )
    signaturen = _signaturen(mail)
    zugeordnet = False
    verwendet = set()
    dkim = _parse_dkim_auth_results(auth)
    direkt = (not claim and any(e["status"] == "pass" and not e["s"] for e in dkim)
              and _direkter_apple_block(mail, block, von, ref))
    for nummer, e in enumerate(dkim):
        if e["status"] != "pass":
            continue
        if not e["d"] or len(e["b"]) < 4:
            return []
        treffer = _dkim_treffer(e, signaturen, ohne_selektor_erlaubt=relay_ohne_selektor or direkt)
        if len(treffer) != 1 or "from" not in treffer[0]["h"].lower().split(":"):
            return []
        if direkt and not _direkte_signatur_passt(ergebnisse["dkim"][nummer], treffer[0]):
            return []
        schluessel = (treffer[0]["d"].lower(), treffer[0]["s"].lower(), treffer[0]["b"])
        if schluessel in verwendet:
            return []
        verwendet.add(schluessel)
        if passt(e["d"], ref) and not _ist_suffix_stamm(e["d"]) and "." in e["d"]:
            zugeordnet = True
    return auth if (zugeordnet or _apple_relay_beleg(mail, auth)) else []


# Übergang nach einem bestätigten Eingangs-Hop. Die kompakte Folge ohne
# BIMI/ARC darf keine Lücken haben. Mehrere DKIM-Prüfergebnisse sind möglich.
_FOLGE = {
    "eingang": {"bimi": "bimi", "dmarc": "dmarc"},
    "bimi": {"arc": "arc"},
    "arc": {"dmarc": "dmarc"},
    "dmarc": {"dkim": "dkim"},
    "dkim": {"dkim": "dkim", "received-spf": "spur", "spf": "fertig"},
    "spur": {"spf": "fertig"},
    "fertig": {},
}
_BRIEFKOPF = {"from", "to", "subject", "date", "message-id", "mime-version"}


def _ergebnisse_am_eingang(zeilen):
    """Lese höchstens einen Dienstblock. Eine weitere Transportzeile beendet ihn."""
    phase, block = "eingang", []
    luecke = zusatz = False
    for pos, (name, wert) in enumerate(zeilen):
        if name in _BRIEFKOPF or name in ("received", "dkim-signature"):
            break
        if pos >= 32:
            return []
        if name == "authentication-results":
            teil = _auth_zeile(wert)
            if not teil:
                return []
            ereignis = _PRUEFSTELLEN.get(teil[0])
            block.append(teil)
        elif name == "received-spf":
            ereignis = name
            luecke = True
        elif phase == "fertig":
            # Keine zweite Prüffolge hinter einem beliebigen Zwischenfeld.
            continue
        elif name.startswith("x-"):
            luecke = True
            continue
        elif (phase == "bimi" and not zusatz
              and name not in ("return-path", "delivered-to", "sender", "reply-to")
              and not name.startswith(("arc-", "resent-", "received-", "authentication-"))):
            # Ein zusätzliches Metadatenfeld aus Variante A, ohne Beweiswert.
            zusatz = luecke = True
            continue
        else:
            return []
        phase = _FOLGE[phase].get(ereignis)
        if phase is None:
            return []
    if phase != "fertig" or (luecke and _PRUEFSTELLEN[block[0][0]] != "bimi"):
        return []
    return block


def _vertrauenswuerdige_auth_header(mail):
    """Verfolge die Apple-Kette nur von oben. Nach dem Eingang gibt es keinen Neustart."""
    zeilen = ((k.lower(), str(v)) for k, v in mail.raw_items())
    phase, erwartet, kombiniert = "kopf", "", None
    for pos, (name, wert) in enumerate(zeilen):
        if pos >= 64 or name in _BRIEFKOPF or name == "dkim-signature":
            return []
        if name == "authentication-results":
            teil = _auth_zeile(wert)
            if kombiniert or not teil:
                return []
            kombiniert = "; ".join(teil)
            continue
        if name != "received":
            continue
        sender, empfaenger = _transport(wert)
        if not _ist_apple_server_host(empfaenger) or (erwartet and erwartet != empfaenger):
            return []
        pod = _APPLE_POD.fullmatch(empfaenger)
        if pod and pod[1] == "icloudmta-smtpin":
            # Der fremde Sender in "from ... by <Eingang>" ist normal. Der
            # Empfänger muss mit dem zuvor gesehenen Apple-Hop verknüpft sein.
            if kombiniert:
                for k, _ in zeilen:
                    if k in _BRIEFKOPF or k in ("received", "dkim-signature"):
                        break
                    if k == "authentication-results":
                        return []
                return [kombiniert]
            if phase != "intern" or not sender:
                return []
            block = _ergebnisse_am_eingang(zeilen)
            return _apple_einzelblock(mail, block) if block else []
        if not _ist_apple_server_host(sender):
            return [kombiniert] if kombiniert else []
        phase, erwartet = "intern", sender
    return []


def _parse_dkim_auth_results(auth_list):
    eintraege = []
    for hdr in auth_list:
        for klausel in hdr.split(";")[1:]:
            m = re.match(r"\s*dkim\s*=\s*(pass|fail|neutral|none|temperror|permerror)\b", klausel, re.I)
            if not m:
                continue
            md = re.search(r"\bheader\.d\s*=\s*([^\s;]+)", klausel, re.I)
            ms = re.search(r"\bheader\.s\s*=\s*([^\s;]+)", klausel, re.I)
            mb = re.search(r"\bheader\.b\s*=\s*([^\s;]+)", klausel, re.I)
            eintraege.append({
                "status": m[1].lower(),
                "d": md[1].strip("<>").lower() if md else "",
                "s": ms[1].strip("<>").lower() if ms else "",
                "b": mb[1].strip('<>"') if mb else "",
            })
    return eintraege

_RELAY_TLD = {"test", "de", "com", "net", "org", "eu", "at", "ch", "nl", "fr", "it", "es", "pl",
              "uk", "us", "io", "info", "biz", "online", "shop", "email", "mail"}


# Relay-Domains von „Mit Apple anmelden“. Dorthin stellt Apple nur Mails registrierter Absender zu.
# private.icloud.com ist seit 2026 die Domain für neue Adressen, die alte gilt weiter.
# Hide My Email (icloud.com) gehört nicht dazu: Dorthin darf jeder schreiben.
_APPLE_RELAYS = ("privaterelay.appleid.com", "private.icloud.com")


def _relay_claim(von):
    """Erkenne eine oder zwei Apple-Kennungen hinter der Ursprungsdomain."""
    m = re.search(r"_at_(.+)@(?:privaterelay\.appleid\.com|private\.icloud\.com|icloud\.com)$", von or "")
    if not m:
        return ""
    alt = re.search(r"_at_(.+?)(?:_[a-z0-9]{6,})?@(?:privaterelay\.appleid\.com|private\.icloud\.com|icloud\.com)$",
                    von or "")
    legacy = alt[1].replace("_", ".") if alt else ""
    teile = m[1].split("_")
    treffer = None
    for i in range(1, len(teile)):
        # Endungen sind rein alphabetisch. Die feste Liste bleibt für Endungen mit Sonderfällen.
        if teile[i].lower() in _RELAY_TLD or re.fullmatch(r"[a-z]{2,24}", teile[i].lower()) or (
                i >= 2 and ".".join(x.lower() for x in teile[i - 1:i + 1]) in PUBLIC_SUFFIX_2):
            rest = teile[i + 1:]
            # Nur werten, wenn danach ausschließlich Apple-Kennungen folgen
            # (oder nichts). So gewinnt shop.test gegen die TLD „shop" im Namen.
            if all(re.fullmatch(r"[a-z0-9]{6,}", x) and any(z.isdigit() for z in x) for x in rest):
                treffer = i
    if treffer is not None:
        return ".".join(teile[:treffer + 1]).lower()
    return legacy


def _apple_relay_beleg(mail, auth):
    """„Mit Apple anmelden“: Apples Relay leitet nur Mails registrierter Absender des Anbieters weiter.

    Belegt ist damit der Anbieter, zu dem die Relay-Adresse gehört, nicht die Absenderdomain. Verlangt:
    eine Relay-Adresse derselben Relay-Domain als einziger Empfänger, deren Kennung im umgeschriebenen
    Absender steht, DMARC und SPF für diese Relay-Domain und genau eine passende Apple-Signatur über
    From und To.
    Für Hide-My-Email-Adressen unter icloud.com gilt das nicht, dorthin darf jeder schreiben.
    """
    von = email.utils.parseaddr(kopf(mail, "From"))[1].lower()
    relay = domain(von)
    if relay not in _APPLE_RELAYS or not _relay_claim(von):
        return False
    an = mail.get_all("To") or []
    adressen = email.utils.getaddresses([str(x) for x in an])
    if len(an) != 1 or len(adressen) != 1:
        return False
    empfaenger = adressen[0][1].lower()
    kennung = empfaenger.partition("@")[0]
    if domain(empfaenger) != relay or not re.fullmatch(r"[a-z0-9]{6,}", kennung):
        return False
    if kennung not in von.partition("@")[0].split("_")[-2:]:
        return False
    text = [z.lower() for z in auth]
    dmarc = [z for z in text if z.startswith("dmarc.icloud.com;")]
    spf = [z for z in text if z.startswith("spf.icloud.com;")]
    if (len(dmarc) != 1 or not re.fullmatch(r"dmarc\.icloud\.com;\s*dmarc\s*=\s*pass\s+header\.from\s*=\s*"
                                            + re.escape(relay), dmarc[0].strip())):
        return False
    if len(spf) != 1:
        return False
    treffer_spf = re.fullmatch(r"spf\.icloud\.com;\s*spf\s*=\s*pass\b.*?\bsmtp\.mailfrom\s*=\s*([^\s;]+)",
                               _ohne_kommentar(spf[0]).strip())
    if not treffer_spf or domain(treffer_spf[1].strip("<>")) != relay:
        return False
    signaturen = _signaturen(mail)
    for e in _parse_dkim_auth_results(auth):
        if e["status"] != "pass" or e["d"] != relay or len(e["b"]) < 4:
            continue
        # Apple nennt hier keinen Selektor. Domain und Signaturanfang müssen eindeutig passen.
        treffer = _dkim_treffer(e, signaturen, ohne_selektor_erlaubt=True)
        if (len(treffer) == 1 and treffer[0]["d"].lower() == relay
                and {"from", "to"} <= set(treffer[0]["h"].lower().replace(" ", "").split(":"))):
            return True
    return False


def echtheit_voll(echt):
    """Echt und Absenderdomain selbst belegt. Nur dann Lernregeln und Abmeldung."""
    return echt.get("urteil") == "ok" and echt.get("beleg") == "absender"


def anhaenge_erlaubt(echt):
    """Anhänge nur bei echten Mails: Absenderdomain belegt oder über Apples Relay („Mit Apple anmelden“)."""
    return echt.get("urteil") == "ok" and echt.get("beleg") in ("absender", "apple-relay")


def _relay_hinweis(echt):
    return "Über Apple-Relay, Absenderdomain nicht belegt." if echt.get("beleg") == "apple-relay" else ""


def header_pruefung(mail):
    """Echtheit nach den vertrauenswürdigen von iCloud eingetragenen Authentication-Results."""
    von = email.utils.parseaddr(kopf(mail, "From"))[1].lower()
    vd = domain(von)
    auth_list = _vertrauenswuerdige_auth_header(mail)
    auth = " ; ".join(auth_list).lower()
    ist_relay_adr = (vd in _APPLE_RELAYS) or (vd == "icloud.com" and "_at_" in von)
    relay_claim = _relay_claim(von) if ist_relay_adr else ""

    dmarc_hits = re.findall(r"(?:^|;)\s*dmarc\s*=\s*(pass|fail|softfail|neutral|none|bestguesspass|temperror|permerror)\b(?:[^;]*?\bheader\.from\s*=\s*([^\s;]+))?", auth)
    spf_hits = re.findall(r"(?:^|;)\s*spf\s*=\s*(pass|fail|softfail|neutral|none|temperror|permerror)\b(?:[^;]*?\bsmtp\.mailfrom\s*=\s*([^\s;]+))?", auth)
    dkim_eintraege = _parse_dkim_auth_results(auth_list)

    dmarc_vals = [s for s, _ in dmarc_hits]
    dmarc_froms = [domain(f) if "@" in f else f.strip("<>").lower() for _, f in dmarc_hits if f]
    dmarc_mehrdeutig = len(set(dmarc_vals)) > 1
    dmarc = "fail" if "fail" in dmarc_vals else ("pass" if (dmarc_vals and all(v == "pass" for v in dmarc_vals)) else (dmarc_vals[0] if dmarc_vals else None))

    spf_vals = [s for s, _ in spf_hits]
    spf = "fail" if "fail" in spf_vals else ("softfail" if "softfail" in spf_vals else ("pass" if (spf_vals and all(v == "pass" for v in spf_vals)) else (spf_vals[0] if spf_vals else None)))
    spf_pass_doms = [domain(mf) if "@" in mf else mf.strip("<>").lower() for s, mf in spf_hits if s == "pass" and mf]

    gut = [e["d"] for e in dkim_eintraege if e["status"] == "pass" and e["d"]]
    schlecht = [e["d"] for e in dkim_eintraege if e["status"] == "fail" and e["d"]]

    dmarc_from = dmarc_froms[0] if dmarc_froms else ""
    warn = []
    if not vd or sum(k.lower() == "from" for k, _ in mail.raw_items()) != 1:
        warn.append("Absender fehlt oder ist nicht eindeutig")
    if any(status == "pass" and not dom for status, dom in dmarc_hits):
        warn.append("DMARC-pass ohne header.from")
    if len(set(spf_vals)) > 1:
        warn.append("Widersprüchliche SPF-Ergebnisse")
    for e in dkim_eintraege:
        if e["status"] == "pass" and any(
                n["status"] == "fail" and e["d"] == n["d"]
                and (not e["s"] or not n["s"] or e["s"] == n["s"])
                and (not e["b"] or not n["b"] or e["b"].startswith(n["b"]) or n["b"].startswith(e["b"]))
                for n in dkim_eintraege):
            warn.append("Widersprüchliche DKIM-Ergebnisse für dieselbe Signatur")
            break
    if dmarc_mehrdeutig:
        warn.append("Mehrdeutige DMARC-Ergebnisse in Authentication-Results")
    if len(set(dmarc_froms)) > 1:
        warn.append("Mehrdeutige header.from-Angaben in Authentication-Results")

    if ist_relay_adr:
        ref = relay_claim or dmarc_from or vd
        if relay_claim and dmarc_from and not (passt(dmarc_from, relay_claim) or _ist_apple_host(dmarc_from) or dmarc_from in _APPLE_RELAYS):
            warn.append(f"Apple-Relay-Absender ({relay_claim}) weicht von DMARC header.from ({dmarc_from}) ab")
        # Apples eigene Relay-Nachweise belegen nur den Transport, nie die kodierte Ursprungsdomain,
        # auch nicht als übergeordnete Domain (etwa icloud.com über private.icloud.com).
        herkunft_belegt = not relay_claim or any(
            passt(d, relay_claim) and not _apple_transport(d)
            for d in gut + spf_pass_doms + ([dmarc_from] if dmarc == "pass" else []))
        apple_beleg = not herkunft_belegt and bool(auth_list) and _apple_relay_beleg(mail, auth_list)
        if not herkunft_belegt and not apple_beleg:
            warn.append("Ursprungsdomain der Relay-Adresse nicht bestätigt")
        relay_dom_ok = (not relay_claim) or (not dmarc_from) or passt(dmarc_from, relay_claim) or _ist_apple_host(dmarc_from) or dmarc_from in _APPLE_RELAYS
        relay_belegt = bool(auth_list) and relay_dom_ok and (
            (dmarc == "pass" and not dmarc_mehrdeutig)
            or any(passt(d, ref) for d in gut)
            or any(passt(d, ref) for d in spf_pass_doms)
        )
        relay = relay_belegt
    else:
        ref = vd
        relay = apple_beleg = False
        if dmarc_from and vd and dmarc_from != vd:
            warn.append(f"Absenderdomain ({vd}) weicht von DMARC-Header ({dmarc_from}) ab")

    if not auth_list:
        warn.append("Keine vertrauenswürdigen Apple-Authentication-Results")

    ausger = any(passt(d, ref) for d in gut) or (relay and dmarc == "pass" and any(_ist_apple_host(d) or d in _APPLE_RELAYS for d in gut))
    spf_ausger = any(passt(d, ref) for d in spf_pass_doms) or (relay and dmarc == "pass" and any(_ist_apple_host(d) or d in _APPLE_RELAYS for d in spf_pass_doms))
    dmarc_gueltig = (dmarc == "pass") and (not dmarc_mehrdeutig) and (
        (relay and (not relay_claim or not dmarc_from or passt(dmarc_from, relay_claim) or _ist_apple_host(dmarc_from) or dmarc_from in _APPLE_RELAYS))
        or ((not relay) and ((not dmarc_from) or passt(dmarc_from, ref)))
    ) and not any("weicht von DMARC" in w for w in warn)

    if dmarc == "fail":
        warn.append("DMARC nicht bestanden")
    elif not dmarc_gueltig:
        if spf in ("fail", "softfail") and not ausger:
            warn.append(f"SPF {spf} ohne passende DKIM-Signatur")
        elif any(passt(d, ref) for d in schlecht) and not spf_ausger:
            warn.append("DKIM nicht bestanden und kein passendes SPF-pass")
        elif not spf_ausger and not ausger:
            warn.append("Keine bestandene Echtheitsprüfung für Absenderdomain")
    elif any(passt(d, ref) for d in schlecht) and not ausger:
        warn.append("DKIM für Absenderdomain fehlgeschlagen")

    return {
        "absenderdomain": vd,
        "originaldomain": ref,
        "ueber_apple_relay": relay,
        "spf": spf,
        "dmarc": dmarc,
        "dkim": "fail" if (schlecht and not gut) else ("pass" if gut else None),
        "dkim_pass_domains": sorted(set(gut)),
        "dkim_eintraege": dkim_eintraege,
        "urteil": "auffaellig" if warn else "ok",
        # absender: Absenderdomain von iCloud belegt. apple-relay: nur der Anbieter hinter der Relay-Adresse.
        # keiner: auffällig, nichts belegt.
        "beleg": "keiner" if warn else ("apple-relay" if apple_beleg else "absender"),
        "warnungen": warn,
    }


def oneclick_dkim_ok(mail, echt=None):
    """Prüft nach RFC 8058, ob genau die erfolgreiche DKIM-Signatur List-Unsubscribe und List-Unsubscribe-Post signiert."""
    echt = echt or header_pruefung(mail)
    if not echtheit_voll(echt):
        return False
    if any(sum(k.lower() == name for k, _ in mail.raw_items()) != 1
           for name in ("list-unsubscribe", "list-unsubscribe-post")):
        return False
    signaturen = _signaturen(mail)
    for pe in echt.get("dkim_eintraege", ()):
        if pe["status"] != "pass" or not pe["d"] or not (pe["b"] or pe["s"]):
            continue
        # Die Signatur eines zweiten Versanddienstes allein gibt keine Abmeldung frei.
        if ("." not in pe["d"] or _ist_suffix_stamm(pe["d"])
                or not passt(pe["d"], echt.get("originaldomain", ""))):
            continue
        treffer = _dkim_treffer(
            pe, signaturen,
            # Kein zusätzlicher One-Click-Weg durch die Ausnahme für direkte Mails.
            ohne_selektor_erlaubt=bool(echt.get("ueber_apple_relay") and echt.get("dmarc") == "pass"),
        )
        if len(treffer) != 1:
            continue
        if any(other["status"] != "pass" and other["d"] == pe["d"]
               and (not other["s"] or other["s"] == treffer[0]["s"].lower())
               and (not other["b"] or treffer[0]["b"].startswith(other["b"]))
               for other in echt.get("dkim_eintraege", ())):
            continue
        signed = set(treffer[0]["h"].lower().split(":"))
        if {"from", "list-unsubscribe", "list-unsubscribe-post"} <= signed:
            return True
    return False


def absender_domains(mail):
    """Alle Domains, unter denen ein Abmelde-Eintrag diese Mail wiedererkennt (inkl. Apple Relay)."""
    von = email.utils.parseaddr(kopf(mail, "From"))[1].lower()
    h = header_pruefung(mail)
    d = {h["absenderdomain"], h["originaldomain"]} - {"", "icloud.com", *_APPLE_RELAYS}
    claim = _relay_claim(von)
    return d, ("." + claim if claim else "")


def oneclick(mail):
    """HTTPS-Ziel der One-Click-Abmeldung, falls der Absender sie nach RFC 8058 anbietet."""
    if "list-unsubscribe=one-click" != re.sub(r"\s", "", kopf(mail, "List-Unsubscribe-Post")).lower():
        return None
    for z in re.findall(r"<([^>]+)>", kopf(mail, "List-Unsubscribe")):
        z = re.sub(r"\s", "", z)
        if z.lower().startswith("https://"):
            return z
    return None


def zeitpunkt(mail):
    try:
        t = email.utils.parsedate_to_datetime(kopf(mail, "Date"))
        return (t if t.tzinfo else t.replace(tzinfo=dt.timezone.utc)).astimezone(dt.timezone.utc).isoformat(timespec="seconds")
    except Exception:
        return None


def jetzt():
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


# ---------- Befehle ----------
def cmd_verbindung(a, z):
    with sitzung(z) as c:
        o = ordnerliste(c)
        move_stopp = None
        try:
            has_move = hat_move(c)
        except Stopp as ex:  # Die Ordnerliste hilft gerade dann, wenn ein Ordner umbenannt wurde.
            has_move, move_stopp = False, ex
        print(_anker_zeile(c, o, move_stopp))
        has_uidplus = "UIDPLUS" in c.capabilities
        has_condstore = "CONDSTORE" in c.capabilities
        print(f"Serverfunktionen: MOVE={'ja' if has_move else 'nein'}, UIDPLUS={'ja' if has_uidplus else 'nein'}, CONDSTORE={'ja' if has_condstore else 'nein'}")
        if has_move:
            print("MOVE-Befund: " + ("Selbsttest mit zwei COPYUIDs" if _move_protokoll(c)
                                       else "CAPABILITY") + ". COPYUID bleibt je Transfer Pflicht.")
        elif move_stopp is None:
            print("WARNUNG: Kein MOVE-Nachweis. Verschieben gesperrt. Selbsttest nur nach Freigabe.")
        else:
            print("WARNUNG: MOVE-Nachweis derzeit nicht nutzbar. Verschieben gesperrt. Grund am Ende.")
        # Vor dem Zählen: Bricht es ab, ist die Warnung schon ausgegeben.
        for name, treffer in _zwillinge(o):
            print("WARNUNG: " + _zwilling_text(o, name, treffer) + f" Befehle mit „{name}“ sind gesperrt.")
        print(f"Anmeldung in Ordnung. Zugang: {ZUGANG_ART}. {len(o)} Ordner:")
        for name in sorted(o, key=str.casefold):
            if b"\\noselect" in o[name][1]:
                continue
            oeffne(c, o, name)
            print(f"  {name}: {len(uids(c, 'ALL'))}")
        quellen(o)
        pruefe_ziel(o)
        ueberwacht_del = []
        for kand in ("INBOX", finde_ordner(o, "Junk", b"\\junk"), ZIEL):
            if kand and kand in o and b"\\noselect" not in o[kand][1] and kand not in ueberwacht_del:
                ueberwacht_del.append(kand)
        print("Als gelöscht markiert (\\Deleted):")
        for name in ueberwacht_del:
            oeffne(c, o, name)
            n_del = len(_uid_suche(c, f"Prüfung auf \\Deleted in {name}", "DELETED"))
            hinweis = " (sperrt MOVE)" if n_del else ""
            print(f"  {name}: {n_del} \\Deleted{hinweis}")
        ziel_befund = _ziel_befund(z, status_uidvalidity(c, o, ZIEL) if ZIEL in o else None, _servername(o, ZIEL))
        if ZIEL not in o:
            print(f"Zielordner „{ZIEL}“ fehlt. Anlegen mit zielordner --anlegen.")
        elif ziel_befund:
            print(f"WARNUNG: {ziel_befund} Verschieben gesperrt. Der Nutzer prüft den Ordner, dann zielordner.")
        bereit = ziel_befund is None and has_move
        print("Schreibsimulation: " + ("Voraussetzungen erfüllt." if bereit else "Voraussetzungen fehlen.")
              + " Nur lesend geprüft. Schreibrechte bleiben ungetestet.")
        if move_stopp is not None:
            raise move_stopp


def _kopfzeilen(roh):
    """Nur die Kopfzeilen, ohne den Inhalt zu zerlegen. Für Mails, deren Aufbau sich nicht lesen lässt."""
    return _parse_mail(roh, nur_kopf=True)


def _unlesbar_echtheit(grund):
    """Echtheit einer nicht lesbaren Mail: nichts belegt. Sperrt Aussortieren, Anhänge und Lernregeln."""
    return {"absenderdomain": "", "originaldomain": "", "ueber_apple_relay": False, "spf": None, "dmarc": None,
            "dkim": None, "dkim_pass_domains": [], "dkim_eintraege": [], "urteil": "auffaellig", "beleg": "keiner",
            "warnungen": [grund]}


def _mailangaben(roh, ordner_name, uid, abm):
    """Der Teil eines Prüflisten-Eintrags, der aus dem Inhalt der Mail stammt."""
    mail, inhalt = zerlege(roh, vorschau=True)
    if inhalt.get("gekuerzt"):
        inhalt["gekuerzt"] = f"Ganze Mail: lesen --ordner {ordner_name} --uid {uid}"
    von, an, betreff = _anzeigekopf(mail, inhalt["lesehinweise"])
    return {
        "message_id_sha256": mid_hash(mail),
        "datum_utc": zeitpunkt(mail),
        "von": von,
        "an": an,
        "betreff": betreff,
        "echtheit": _inhalt_echtheit(mail, inhalt),
        "one_click_abmeldung": bool(oneclick(mail)),
        "bereits_abgemeldet": [e["id"] for e in abm if e["status"] in ("abgemeldet", "angenommen") and zuordnung(e, mail)],
        **inhalt,
    }


def _mailangaben_unlesbar(roh, fehler):
    """Ersatz für _mailangaben, wenn das Zerlegen scheitert. Die Mail bleibt sichtbar und gilt als auffällig."""
    fehlertyp = str(fehler) if isinstance(fehler, Eingabegrenze) else type(fehler).__name__
    grund = f"Mail nicht lesbar ({fehlertyp}). Nicht beurteilt, selbst in Mail ansehen."
    hinweise = [grund]
    von, an, betreff, mid, datum = "(nicht lesbar)", "", "(nicht lesbar)", None, None
    if roh is not None:
        try:
            mail = _kopfzeilen(roh)
            von, an, betreff = _anzeigekopf(mail, hinweise, 200)
            mid, datum = mid_hash(mail), zeitpunkt(mail)
        except Exception:
            pass
    return {
        "nicht_lesbar": True,
        "message_id_sha256": mid,
        "datum_utc": datum,
        "von": von,
        "an": an,
        "betreff": betreff,
        "echtheit": _unlesbar_echtheit(grund),
        "one_click_abmeldung": False,
        "bereits_abgemeldet": [],
        "text": "",
        "html_als_text": "",
        # Ein Platzhalter, damit „behalten“ die unbekannten Anhänge sperrt, statt sie zu übergehen.
        "anhaenge": [{"name": "(unbekannt, Mail nicht lesbar)", "typ": "application/octet-stream", "bytes": 0, "defekt": True}],
        "alle_links": [],
        "abmeldelinks": [],
        "lesehinweise": hinweise,
    }


def cmd_pruefen(a, z):
    with sperre(z), sitzung(z) as c:
        o, unklar = ordnerliste(c), []
        _verspaetete_rettungen(c, o, z)
        _verspaetete_umraeumungen(c, o, z)
        verlauf, index = lade(z / "Verlauf.json", {}), _lade_uid_index(z)
        bekannt_alt = set(lade(z / "Altbestand.json", {}).get("sha256", []))
        bekannt_legacy = bekannt_alt | verlauf_altbestand_hashes(verlauf)
        abm = lade(z / "Abmeldungen.json", {"eintraege": []})["eintraege"]
        liste, junk_hinweise, neuer_index, offen, gesamt = [], [], {}, 0, 0
        nicht_geliefert = []  # Ohne Inhalt keine instanz_id: nicht entscheidbar, nächster Lauf versucht es erneut.
        plaene = []
        aktuell_offen = None

        def status_fuer(ordner_name, val, uid, h, ist_junk):
            vk, ve = verlauf_nach_instanz_oder_hash(verlauf, ordner_name, val, uid, h, allow_legacy_hash=False) if h else (None, None)
            ve = _eigener_eintrag(ve)
            hat_klaerung = bool(ve and (
                ve.get("status") in ("fehler", "uebersprungen", "in_arbeit")
                or (ve.get("status") == "offen" and (ve.get("ordner") != ordner_name or ve.get("uidvalidity") != val))
            ))
            ist_junk_offen = bool(ist_junk and (
                (ve and ve.get("status") not in ("verschoben", "zurueckgeholt", "gerettet"))
                or (not ve and h in bekannt_legacy)
            ))
            ist_bekannt_inst = bool(ve or (h and h in bekannt_legacy))
            return ve, hat_klaerung, ist_junk_offen, ist_bekannt_inst

        for name in QUELLEN:
            ordner_name = finde_ordner(o, name, b"\\junk" if name == "Junk" else None)
            if not ordner_name:
                continue
            ist_junk = ordner_name.casefold() == "junk" or b"\\junk" in o[ordner_name][1]
            val = oeffne(c, o, ordner_name)
            aktuell_offen = ordner_name
            alle_uids = uids(c, "ALL")
            gesamt += len(alle_uids)
            plan = {
                "name": ordner_name,
                "val": val,
                "ist_junk": ist_junk,
                "kandidaten": deque(),
                "junk_offen_uids": [],
                "eintraege": [],
                "alt": 0,
                "neu": 0,
            }
            for uid in alle_uids:
                key = f"{ordner_name}|{val}|{uid}"
                h = index.get(key)
                if h:
                    _, hat_klaerung, ist_junk_offen, ist_bekannt_inst = status_fuer(ordner_name, val, uid, h, ist_junk)
                    if ist_bekannt_inst and not hat_klaerung and not ist_junk_offen:
                        neuer_index[key] = h
                        continue
                    neuer_index[key] = h
                    if ist_junk_offen:
                        plan["junk_offen_uids"].append(uid)
                        continue
                plan["kandidaten"].append(uid)
            plaene.append(plan)

        def sicher_offen(plan):
            nonlocal aktuell_offen
            if aktuell_offen != plan["name"]:
                if oeffne(c, o, plan["name"]) != plan["val"]:
                    raise Stopp("UIDVALIDITY während der Prüfung geändert.")
                aktuell_offen = plan["name"]

        def verarbeite_uid(plan, uid):
            ordner_name, val, ist_junk = plan["name"], plan["val"], plan["ist_junk"]
            key = f"{ordner_name}|{val}|{uid}"
            h = index.get(key)
            sicher_offen(plan)
            try:
                hd = hole_detail(c, uid)
                if hd is None:
                    # SEARCH hat die UID gemeldet. Auch ein leeres FETCH OK kenntlich machen.
                    raise MailUnlesbar("Keine Daten für diese UID erhalten.")
            except MailUnlesbar as ex:
                nicht_geliefert.append({"ordner": ordner_name, "uid": uid, "uidvalidity": val, "grund": str(ex)})
                if h:
                    neuer_index[key] = h
                return False
            roh, flags, internal_utc = hd["roh"], hd["flags"], hd["internal_utc"]
            h = sha(roh)
            neuer_index[key] = h
            ve, hat_klaerung, ist_junk_offen, ist_bekannt_inst = status_fuer(ordner_name, val, uid, h, ist_junk)
            if ist_bekannt_inst and not hat_klaerung and not ist_junk_offen:
                return False

            def lese_eintrag():
                try:
                    return _mailangaben(roh, ordner_name, uid, abm)
                except Lesezeitgrenze:
                    raise
                except Exception as ex:
                    return _mailangaben_unlesbar(roh, ex)

            try:
                angaben = _mit_lesezeit(lese_eintrag)
            except Lesezeitgrenze as ex:
                # Maschinenabhängiger Zeitablauf: nächster Lauf versucht es erneut, keine dauerhafte Sperre.
                nicht_geliefert.append({"ordner": ordner_name, "uid": uid, "uidvalidity": val, "grund": str(ex)})
                return False
            eintrag = {
                "instanz_id": instanz_id(ordner_name, val, uid, h),
                "sha256": h,
                "ordner": ordner_name,
                "uid": uid,
                "uidvalidity": val,
                "empfang_utc": internal_utc,
                "markiert": b"\\flagged" in flags,
                **angaben,
            }
            eintrag["datum_utc"] = internal_utc or eintrag["datum_utc"]
            if hat_klaerung:
                eintrag["klaerungsfall"] = True
                eintrag["klaerungsgrund"] = ve.get("status_grund") or f"Status={ve.get('status')} (ggf. Ordnerkennung geändert)"
            if ist_junk_offen:
                eintrag["junk_offen"] = True
                eintrag["junk_hinweis"] = "Liegt noch in Junk (Apple löscht Spam nach 30 Tagen). Nach Ja per 'retten' in INBOX holen."
                junk_hinweise.append(eintrag)
            plan["eintraege"].append(eintrag)
            return not ist_junk_offen

        def fuelle_ordner(plan, ziel_gesamt):
            nonlocal frist_erreicht
            # Hälftig älteste/neueste; bei ungerader Zahl geht der zusätzliche Platz an die neuesten.
            ziel_alt = ziel_gesamt // 2
            ziel_neu = ziel_gesamt - ziel_alt
            # Die Hälfte der erlaubten Fehlversuche bleibt für die neuesten Mails, sonst könnten dauerhaft
            # defekte alte Mails sie aussperren.
            # Die Frist läuft meist mitten in einem Abruf ab. Bereits gelesene Mails bleiben dann in der Liste.
            while plan["alt"] < ziel_alt and plan["kandidaten"] and len(nicht_geliefert) < MAX_NICHT_GELIEFERT // 2:
                uid = plan["kandidaten"].popleft()
                try:
                    _pruefe_frist(c)
                    plan["alt"] += verarbeite_uid(plan, uid)
                except LaufzeitAbgelaufen:
                    plan["kandidaten"].appendleft(uid)
                    frist_erreicht = True
                    return
            while plan["neu"] < ziel_neu and plan["kandidaten"] and len(nicht_geliefert) < MAX_NICHT_GELIEFERT:
                uid = plan["kandidaten"].pop()
                try:
                    _pruefe_frist(c)
                    plan["neu"] += verarbeite_uid(plan, uid)
                except LaufzeitAbgelaufen:
                    plan["kandidaten"].append(uid)
                    frist_erreicht = True
                    return

        frist_erreicht = False
        junk_offen = [(plan, uid) for plan in plaene for uid in plan["junk_offen_uids"]]

        def lies_junk_offen(plan, uid):
            nonlocal offen, frist_erreicht
            if not frist_erreicht and len(nicht_geliefert) < MAX_NICHT_GELIEFERT:
                try:
                    _pruefe_frist(c)
                    verarbeite_uid(plan, uid)
                    return True
                except LaufzeitAbgelaufen:
                    frist_erreicht = True
            offen += 1
            return False

        # Blieben im letzten Lauf offene Junk-Mails ungelesen, geht es bei der ersten davon weiter, und in jedem
        # zweiten Lauf kommt eine vor den neuen Mails dran. So verdrängt keine Seite die andere auf Dauer, auch wenn
        # nur ein einziger Abruf in die Frist passt.
        stelle = next((i for i, (plan, uid) in enumerate(junk_offen)
                       if f"{plan['name']}|{plan['val']}|{uid}" == index.get("_junk_ab")), 0)
        junk_offen = junk_offen[stelle:] + junk_offen[:stelle]
        ausgelassen, vorrang = [], bool(junk_offen and index.get("_junk_vorrang"))
        if vorrang and not lies_junk_offen(*junk_offen[0]):
            ausgelassen.append(junk_offen[0])
        junk_offen = junk_offen[vorrang:]

        limit = max(0, a.max)
        aktive = [p for p in plaene if p["kandidaten"]]
        if not frist_erreicht:
            if len(aktive) == 1:
                fuelle_ordner(aktive[0], limit)
            elif len(aktive) >= 2:
                # INBOX und Junk verdrängen sich nicht gegenseitig; ungenutzte Plätze gehen an den anderen Ordner.
                erst = (limit + 1) // 2
                fuelle_ordner(aktive[0], erst)
                belegt_0 = aktive[0]["alt"] + aktive[0]["neu"]
                if not frist_erreicht:
                    fuelle_ordner(aktive[1], limit - belegt_0)
                belegt_1 = aktive[1]["alt"] + aktive[1]["neu"]
                rest = limit - belegt_0 - belegt_1
                if not frist_erreicht and rest > 0 and aktive[0]["kandidaten"] and len(nicht_geliefert) < MAX_NICHT_GELIEFERT:
                    fuelle_ordner(aktive[0], limit - belegt_1)

        # Übrige offene Junk-Mails zuletzt. Sie kommen in jedem Lauf wieder und dürfen neuen Mails weder die Zeit
        # noch die erlaubten Fehlversuche nehmen.
        ausgelassen = [(plan, uid) for plan, uid in junk_offen if not lies_junk_offen(plan, uid)] + ausgelassen
        if ausgelassen:
            plan, uid = ausgelassen[0]
            neuer_index["_junk_ab"] = f"{plan['name']}|{plan['val']}|{uid}"
            if not vorrang:
                neuer_index["_junk_vorrang"] = "1"

        for plan in plaene:
            plan["eintraege"].sort(key=lambda e: e["uid"])
            liste.extend(plan["eintraege"])
            offen += len(plan["kandidaten"])

        neuer_index["_spamordner"] = finde_ordner(o, "Junk", b"\\junk") or ""  # für die Vorschau ohne Anmeldung
        schreibe(z / "UidIndex.json", {"_konto": _konto_hash(), **neuer_index})
        # Eine verspätete Rettung kann oben noch gefehlt haben: zu viel neue Post, oder der Server verschiebt erst
        # während des Laufs. Jetzt ist die Mail gelesen. Sie darf nicht als neu in der Prüfliste stehen.
        erwartet = ({f["mail_sha256"] for _, f in _versuchte_rettungen(z)}
                    | {v["sha256"] for v in _versuchte_umraeumungen(z).values() if v.get("ziel") == "INBOX"})
        spaet = [e for e in liste if e["ordner"] == "INBOX" and e["sha256"] in erwartet]
        if spaet and frist_erreicht:
            liste = [e for e in liste if e not in spaet]  # Der nächste Lauf verbucht sie gleich zu Beginn.
            offen += len(spaet)
        elif spaet:
            zahl, umgeraeumt = _verspaetete_rettungen(c, o, z, unklar), _verspaetete_umraeumungen(c, o, z)
            if zahl or umgeraeumt:
                verlauf = lade(z / "Verlauf.json", {})
                liste = [e for e in liste if e not in spaet or e["instanz_id"] not in umgeraeumt
                         and (verlauf.get(e["instanz_id"]) or {}).get("status") not in ("gerettet", "zurueckgeholt")]
        halten = _rueckkehr_ungeklaert(z, lade(z / "Verlauf.json", {})) + unklar
        zurueckgestellt = [e for e in liste if e["ordner"] == "INBOX" and any(
            e["sha256"] == h and (val is None or e["uidvalidity"] == val and e["uid"] > uid) for h, val, uid in halten)]
        liste = [e for e in liste if e not in zurueckgestellt]
        if frist_erreicht and not liste:
            # Nichts Neues gelesen: Die alte Prüfliste bleibt. Der Index ist gespeichert, der nächste Lauf kommt weiter.
            raise LaufzeitAbgelaufen(_FRIST_MELDUNG)
        schreibe(z / "Pruefliste.json", {
            "konto_hash": _konto_hash(),
            "erstellt_utc": jetzt(),
            "in_inbox_und_junk": gesamt,
            "neu": len(liste),
            "noch_offen": offen,
            "junk_offen": len(junk_hinweise),
            "zurueckgestellt": [{n: e[n] for n in ("ordner", "uid", "von", "betreff")} for e in zurueckgestellt],
            "nicht_geliefert": nicht_geliefert,
            "eintraege": liste,
        })
        schreibe(z / "Lauf.json", {"bewegt": 0})  # neuer Lauf, die Höchstgrenze beginnt neu
    print(f"{gesamt} Mails in INBOX und Junk, {len(liste)} neu/offen"
          + (f", {offen} weitere im nächsten Lauf" + (" (Gesamtfrist erreicht)" if frist_erreicht else "") if offen else "")
          + (f", {len(junk_hinweise)} ungeklärte/behaltene in Junk (30-Tage-Löschung beachten)" if junk_hinweise else "") + ".")
    for e in zurueckgestellt:
        print(f"  {e['ordner']} UID {e['uid']} | {e['von'][:60]} | {e['betreff'][:80]} | ZURÜCKGESTELLT: Rückkehr in den Posteingang "
              "noch ungeklärt. Erst klaeren, dann pruefen wiederholen. Ist der frühere Ordner nicht lesbar, höchstens "
              + ("sieben Tage." if e["sha256"] in {h for h, _, _ in unklar} else "24 Stunden."))
    for e in liste:
        print(f"  {e['ordner']} UID {e['uid']} | {e['von'][:60]} | {e['betreff'][:80]}"
              + (" | NICHT LESBAR" if e.get("nicht_lesbar") else "")
              + (" | AUFFÄLLIG" if e["echtheit"]["urteil"] != "ok" else "")
              + (" | JUNK-OFFEN (retten?)" if e.get("junk_offen") else "")
              + (" | KLÄRUNG" if e.get("klaerungsfall") else "")
              + (" | trotz Abmeldung?" if e["bereits_abgemeldet"] else ""))
    for n in nicht_geliefert:
        print(f"  {n['ordner']} UID {n['uid']} | NICHT GELIEFERT: {n['grund']} Nächster Lauf versucht es erneut.")


# ---------- Sichere lokale Dateiablage (Fund 9) ----------
def _sicherer_ordner(pfad):
    if pfad.exists() and pfad.is_symlink():
        raise Stopp(f"Zielordner {pfad} ist ein Symlink – abgelehnt.")
    pfad.mkdir(parents=True, exist_ok=True)
    if pfad.is_symlink():
        raise Stopp(f"Zielordner {pfad} ist ein Symlink – abgelehnt.")
    os.chmod(pfad, 0o700)


def _sicher_kuerzen(name, max_bytes=120):
    b = name.encode("utf-8", "replace")
    if len(b) <= max_bytes:
        return name
    p = Path(name)
    suf = p.suffix
    suf_b = suf.encode("utf-8", "replace")
    if len(suf_b) >= max_bytes - 4:
        suf = ""
        suf_b = b""
    rest = max_bytes - len(suf_b)
    stem_b = p.stem.encode("utf-8", "replace")[:rest]
    stem = stem_b.decode("utf-8", "ignore") or "anhang"
    return stem + suf


def _sicherer_name(roh_name):
    base = re.split(r"[/\\]", str(roh_name or "anhang"))[-1]
    clean = re.sub(r"[\x00-\x1f/\\:]", "_", base).lstrip(". ")
    if not clean or clean in (".", ".."):
        clean = "anhang"
    return _sicher_kuerzen(clean, 120)


def dateiname(teil):
    return _sicherer_name(teil.get_filename())


def _sicher_kuerzen_mit_zusatz(name, zusatz="", max_bytes=120):
    p = Path(name)
    suf = p.suffix
    zusatz_b = zusatz.encode("utf-8", "replace")
    suf_b = suf.encode("utf-8", "replace")
    if len(suf_b) + len(zusatz_b) >= max_bytes - 4:
        suf = ""
        suf_b = b""
    rest = max_bytes - len(suf_b) - len(zusatz_b)
    stem_b = p.stem.encode("utf-8", "replace")[:max(1, rest)]
    stem = stem_b.decode("utf-8", "ignore") or "anhang"
    return f"{stem}{zusatz}{suf}"


def _schreibe_exklusiv(ordner, name, daten):
    _sicherer_ordner(ordner)
    for n in range(0, 1000):
        kandidat = _sicher_kuerzen_mit_zusatz(name, "" if n == 0 else f" ({n})", 120)
        p = ordner / kandidat
        if p.is_symlink():
            raise Stopp(f"Zieldatei {p} ist ein Symlink – abgelehnt.")
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
        try:
            fd = os.open(p, flags, 0o600)
        except FileExistsError:
            continue
        with os.fdopen(fd, "wb") as f:
            f.write(daten)
        return p, kandidat
    raise Stopp("Kein freier Dateiname im Arbeitsverzeichnis.")


def cmd_lesen(a, z):
    with sitzung(z) as c:
        o = ordnerliste(c)
        a.ordner = waehle_ordner(o, a.ordner)
        val_lesen, server_lesen = oeffne(c, o, a.ordner), _servername(o, a.ordner)
        roh, _, internal_utc = hole(c, a.uid)
    if roh is None:
        raise Stopp("Diese UID gibt es in dem Ordner nicht.")
    mail, inhalt = zerlege(roh)
    von, an, betreff = _anzeigekopf(mail, inhalt["lesehinweise"])
    echt = _inhalt_echtheit(mail, inhalt)
    print(json.dumps({
        "von": von,
        "an": an,
        "kopie": kopf(mail, "Cc"),
        "betreff": betreff,
        "datum_utc": internal_utc or zeitpunkt(mail),
        "sha256": sha(roh),
        "echtheit": echt,
        "one_click_abmeldung": bool(oneclick(mail)),
        **inhalt,
    }, ensure_ascii=False, indent=1))
    if a.anhaenge:
        if echt["urteil"] != "ok":
            raise Stopp("Echtheit auffällig: " + ", ".join(echt["warnungen"]) + ". Anhänge nicht exportiert.")
        if not anhaenge_erlaubt(echt):
            raise Stopp("Echtheit nicht belegt. Anhänge nicht exportiert.")
        verlauf = lade(z / "Verlauf.json", {})
        _, v = verlauf_nach_instanz_oder_hash(verlauf, server_lesen, val_lesen, a.uid, sha(roh))
        if v is None:  # Eine Sperre unter dem eingestellten Namen gilt im Zweifel weiter. Freigeben kann er nichts.
            _, v = verlauf_nach_instanz_oder_hash(verlauf, a.ordner, val_lesen, a.uid, sha(roh))
        v = _eigener_eintrag(v)
        if v and (v.get("entscheidung") != "behalten" or v.get("anhaenge_status") == "gesperrt"):
            raise Stopp("Anhänge dieser Mail sind gesperrt oder nicht zum Behalten entschieden.")
        ziel = Path(a.anhaenge)
        _sicherer_ordner(ziel)
        for art, teil, name, daten, defekt in _durchlaufe_mime(mail):
            if art != "anhang":
                continue
            if defekt:
                raise Stopp("Beschädigter Anhang wird nicht exportiert.")
            p, _ = _schreibe_exklusiv(ziel, _sicherer_name(name), daten)
            print(f"Anhang gespeichert: {p} ({len(daten)} Bytes, SHA-256 {sha(daten)})")
        if _relay_hinweis(echt):
            print("Hinweis: " + _relay_hinweis(echt) + f" Im Bericht an {NUTZER} so vermerken.")


MONATE = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()


def imap_datum(iso):
    d = dt.date.fromisoformat(iso)
    return f"{d.day:02d}-{MONATE[d.month - 1]}-{d.year}"


def cmd_suchen(a, z):
    """Vorauswahl über das Datum auf dem Server, Textvergleich hier (Umlaute sicher, unabhängig vom Server)."""
    uebersprungen = []
    frist_erreicht = False
    with sitzung(z) as c:
        o, treffer, stop = ordnerliste(c), 0, False
        namen = [waehle_ordner(o, a.ordner)] if a.ordner else [n for n in o if b"\\noselect" not in o[n][1]]
        try:
            for name in namen:
                _pruefe_frist(c)
                oeffne(c, o, name)
                for uid in reversed(uids(c, "SINCE", imap_datum(a.seit)) if a.seit else uids(c, "ALL")):
                    _pruefe_frist(c)
                    roh, _, internal_utc = hole(c, uid, "BODY.PEEK[]" if a.text else "BODY.PEEK[HEADER]")
                    if roh is None:
                        continue
                    def suche_eintrag():
                        mail = _parse_mail(roh, nur_kopf=not a.text)
                        if a.von and a.von.casefold() not in kopf(mail, "From").casefold():
                            return None
                        if a.betreff and a.betreff.casefold() not in kopf(mail, "Subject").casefold():
                            return None
                        if a.text:
                            i = zerlege(roh)[1]
                            if a.text.casefold() not in (i["text"] + " " + i["html_als_text"] + " " + kopf(mail, "Subject")).casefold():
                                return None
                        betr = maskiere_codes(kopf(mail, "Subject"), kopf(mail, "Subject"))
                        von = maskiere_codes(kopf(mail, "From"), kopf(mail, "Subject"))
                        return (internal_utc or zeitpunkt(mail) or "?")[:16], von, betr

                    try:
                        gefunden = _mit_lesezeit(suche_eintrag)
                    except Eingabegrenze as ex:
                        uebersprungen.append((name, uid, str(ex)))
                        print(f"ÜBERSPRUNGEN: {name} | UID {uid} | {ex}")
                        continue
                    if gefunden is None:
                        continue
                    zeit_text, von_text, betr = gefunden
                    print(f"{name} | UID {uid} | {zeit_text} | {von_text} | {betr}")
                    treffer += 1
                    if a.max > 0 and treffer >= a.max:
                        stop = True
                        break
                if stop:
                    break
        except LaufzeitAbgelaufen:
            frist_erreicht = True  # Gefundenes bleibt, das Ergebnis gilt als unvollständig.
    gruende = []
    if stop:
        gruende.append("Trefferlimit erreicht – mit --max 0 vollständig suchen")
    if frist_erreicht:
        gruende.append("Gesamtfrist erreicht")
    if uebersprungen:
        gruende.append(f"{len(uebersprungen)} Mail(s) über Eingabegrenze übersprungen")
    if gruende:
        print(f"{treffer} Treffer. WARNUNG UNVOLLSTÄNDIG: " + "; ".join(gruende) + ".")
    else:
        print(f"{treffer} Treffer (vollständig durchsucht).")
    if not a.ordner:
        for name, ordner in _zwillinge(o):
            print("Hinweis: " + _zwilling_text(o, name, ordner) + ("" if gruende else " Durchsucht sind alle."))


def cmd_entscheiden(a, z):
    neu = inventar.read(Path(a.datei))
    if not isinstance(neu, list):
        raise Stopp("Entscheidungsdatei muss eine JSON-Liste von Objekten sein.")
    with sperre(z):
        pruefliste = lade(z / "Pruefliste.json", {"eintraege": []})
        if pruefliste.get("konto_hash") != _konto_hash():
            raise Stopp("Prüfliste ohne passende Kontobindung. Erst erneut pruefen.")
        eintraege = pruefliste["eintraege"]
        by_inst = {e.get("instanz_id") or instanz_id(e["ordner"], e["uidvalidity"], e["uid"], e["sha256"]): e for e in eintraege}
        verlauf = lade(z / "Verlauf.json", {})
        lern = _lern_laden(z, verlauf)
        lern_vorher = json.loads(json.dumps(lern))
        frueher = _fruehere_instanzen(verlauf)
        index = _lade_uid_index(z)
        fertig, probleme, bereits = [], [], []
        gesehene_iids_stapel = {}
        for nr, n in enumerate(neu, 1):
            if not isinstance(n, dict):
                probleme.append(f"Eintrag {nr}: muss ein JSON-Objekt sein")
                continue
            if "instanz_id" in n and not isinstance(n["instanz_id"], str):
                probleme.append(f"Eintrag {nr}: instanz_id muss ein Text sein")
                continue
            iid = n.get("instanz_id")
            e = by_inst.get(iid) if isinstance(iid, str) else None
            if e is None:
                probleme.append("instanz_id steht nicht in der Prüfliste oder fehlt")
                continue
            kurz = f"{e['betreff'][:50]}"
            if "sha256" in n and not isinstance(n["sha256"], str):
                probleme.append(f"{kurz}: sha256 muss ein Text sein")
                continue
            if "sha256" in n and n["sha256"] != e["sha256"]:
                probleme.append("sha256 stimmt nicht mit der instanz_id überein")
                continue
            if "ordner" in n and not isinstance(n["ordner"], str):
                probleme.append(f"{kurz}: ordner muss ein Text sein")
                continue
            if "uidvalidity" in n and type(n["uidvalidity"]) is not int:
                probleme.append(f"{kurz}: uidvalidity muss eine ganze Zahl sein")
                continue
            if "uid" in n and type(n["uid"]) is not int:
                probleme.append(f"{kurz}: uid muss eine ganze Zahl sein")
                continue
            if "entscheidung" in n and not isinstance(n["entscheidung"], str):
                probleme.append(f"{kurz}: entscheidung muss ein Text sein")
                continue
            if "art" in n and not isinstance(n["art"], str):
                probleme.append(f"{kurz}: art muss ein Text sein")
                continue
            if "grund" in n and not isinstance(n["grund"], str):
                probleme.append(f"{kurz}: grund muss ein Text sein")
                continue
            if "zielordner" in n and n["zielordner"] is not None and not isinstance(n["zielordner"], str):
                probleme.append(f"{kurz}: zielordner muss ein Text oder null sein")
                continue
            # Veralteten Stand prüfen
            if (("ordner" in n and n["ordner"] != e["ordner"])
                    or ("uidvalidity" in n and n["uidvalidity"] != e["uidvalidity"])
                    or ("uid" in n and n["uid"] != e["uid"])):
                probleme.append(f"{kurz}: Entscheidung bezieht sich auf einen veralteten Stand")
                continue
            idx_key = f"{e['ordner']}|{e['uidvalidity']}|{e['uid']}"
            if idx_key in index and index[idx_key] != e["sha256"]:
                probleme.append(f"{kurz}: Mail unter dieser UID hat sich geändert (veralteter Stand)")
                continue
            # Bestehende 'behalten'-Entscheidung darf nicht überschrieben werden
            e_iid = e.get("instanz_id") or instanz_id(e["ordner"], e["uidvalidity"], e["uid"], e["sha256"])
            if e_iid in gesehene_iids_stapel:
                probleme.append(f"{kurz}: doppelte oder widersprüchliche Entscheidung im selben Stapel")
                gesehene_iids_stapel[e_iid] = "KONFLIKT"
                continue
            gesehene_iids_stapel[e_iid] = True
            _, alt_v = verlauf_nach_instanz_oder_hash(verlauf, e["ordner"], e["uidvalidity"], e["uid"], e["sha256"], allow_legacy_hash=False)
            if alt_v and alt_v.get("transfer") is not None:
                probleme.append(f"{kurz}: Transfer ungeklärt, beide Ordner prüfen")
                continue
            # Ein Eintrag eines anderen Kontos zählt nicht als frühere Entscheidung dieses Kontos.
            alt_v = _eigener_eintrag(alt_v)
            if alt_v is None and e_iid in frueher:
                # Gerettet, zurückgeholt oder umgeräumt: Die Mail liegt jetzt unter einer neuen UID.
                weg = any(e_iid in (v.get("fruehere_instanzen") or []) and v.get("status") not in ("gerettet", "zurueckgeholt")
                          for v in verlauf.values())
                probleme.append(f"{kurz}: bereits abgeschlossen ({'umgeräumt' if weg else 'in die INBOX geholt'}), nicht neu entschieden")
                continue
            if alt_v and alt_v.get("status") in ("verschoben", "zurueckgelegt", "gerettet", "zurueckgeholt", "einsortiert"):
                probleme.append(f"{kurz}: bereits abgeschlossen ({alt_v['status']}), nicht neu entschieden")
                continue
            if alt_v and alt_v.get("entscheidung") == "behalten" and n.get("entscheidung") == "aussortieren":
                probleme.append(f"{kurz}: bereits mit 'behalten' entschieden – zum Ändern sperrt entsch.")
                continue
            ziel = n.get("zielordner")
            if ziel is not None:
                if n.get("entscheidung") != "behalten":
                    probleme.append(f"{kurz}: zielordner gibt es nur bei „behalten“")
                    continue
                if SORTIEREN == "aus":
                    probleme.append(f"{kurz}: Einsortieren ist abgeschaltet (Einstellung sortieren: aus)")
                    continue
                ziel = _erlaubtes_thema(ziel)
                if ziel is None:
                    probleme.append(f"{kurz}: zielordner steht nicht in der Einstellung themenordner")
                    continue
            ziel_alt = alt_v.get("zielordner") if alt_v and alt_v.get("entscheidung") == "behalten" else None
            if "zielordner" not in n and n.get("entscheidung") == "behalten":
                ziel = ziel_alt  # Feld fehlt: Vormerkung bleibt. null hebt sie auf.
            unlesbar = bool(e.get("nicht_lesbar"))
            if unlesbar and ziel is not None:
                if n.get("zielordner") is not None:
                    probleme.append(f"{kurz}: nicht lesbar, wird nicht einsortiert. Ohne zielordner entscheiden")
                    continue
                ziel = None  # Eine Vormerkung aus einer früheren Prüfung gilt nicht mehr.
            gleich = bool(alt_v and alt_v.get("status") in ("offen", "bleibt")
                          and alt_v.get("entscheidung") == n.get("entscheidung") and alt_v.get("art") == n.get("art"))
            if gleich and ziel == ziel_alt and unlesbar == bool(alt_v.get("nicht_lesbar")):
                # Wiederholt eingelesen: nichts ändern, nichts doppelt zählen, Anhangsstand behalten.
                bereits.append(kurz)
                continue
            if (n.get("entscheidung") not in ("behalten", "aussortieren")
                    or n.get("art") not in ARTEN
                    or not isinstance(n.get("grund"), str)
                    or not n["grund"].strip()):
                probleme.append(f"{kurz}: entscheidung (behalten/aussortieren), art ({', '.join(sorted(ARTEN))}) und grund sind Pflicht")
                continue
            if n["entscheidung"] == "aussortieren":
                d = e["echtheit"]["originaldomain"]
                if e["echtheit"]["urteil"] != "ok":
                    probleme.append(f"{kurz}: Echtheit auffällig, bleibt liegen und wird gemeldet")
                    continue
                if IMMER_BEHALTEN.search(d):
                    probleme.append(f"{kurz}: {d} wird immer behalten")
                    continue
                if e["markiert"]:
                    probleme.append(f"{kurz}: von {NUTZER} markiert, bleibt liegen")
                    continue
                if n["art"] in BEHALTEN_ARTEN:
                    probleme.append(f"{kurz}: Widerspruch – Art „{n['art']}“ darf nicht aussortiert werden")
                    continue
                if SORTIEREN == "aus":
                    probleme.append(f"{kurz}: Aussortieren ist abgeschaltet (Einstellung sortieren: aus)")
                    continue
                if n["art"] not in AUSSORTIEREN:
                    probleme.append(f"{kurz}: Art „{n['art']}“ ist in den Einstellungen nicht zum Aussortieren freigegeben")
                    continue
            fertig.append((n, e, e_iid, alt_v, ziel, gleich))
        fertig = [f for f in fertig if gesehene_iids_stapel.get(f[2]) is True]
        for n, e, e_iid, alt_v, ziel, gleich in fertig:
            betr_safe = "(Anmeldecode, Betreff ausgeblendet)" if n["art"] == "code" else maskiere_codes(e["betreff"], e["betreff"])
            verlauf[e_iid] = {
                "konto_hash": _konto_hash(),
                "sha256": e["sha256"],
                "entscheidung": n["entscheidung"],
                "art": n["art"],
                "grund": n["grund"],
                "von": e["von"],
                "betreff": betr_safe,
                "ordner": e["ordner"],
                "uid": e["uid"],
                "uidvalidity": e["uidvalidity"],
                "datum_utc": e["datum_utc"],
                "message_id_sha256": e["message_id_sha256"],
                "entschieden_utc": jetzt(),
                "status": "offen" if n["entscheidung"] == "aussortieren" else "bleibt",
            }
            if e.get("nicht_lesbar"):
                verlauf[e_iid]["nicht_lesbar"] = True  # sperrt auch vormerken und sortieren
            if ziel is not None:
                verlauf[e_iid].update(zielordner=ziel, sortierung="offen")
            if n["entscheidung"] == "behalten" and e["anhaenge"]:
                # Auffällige Mails: Anhänge nicht anfassen, nur melden
                verlauf[e_iid]["anhaenge_status"] = "offen" if anhaenge_erlaubt(e["echtheit"]) else "gesperrt"
                if (alt_v and alt_v.get("entscheidung") == "behalten" and anhaenge_erlaubt(e["echtheit"])
                        and alt_v.get("anhaenge_status") in ("offen", "fertig")):
                    # Nur die Art ändert sich: Stand der Anhänge bleibt.
                    verlauf[e_iid]["anhaenge_status"] = alt_v["anhaenge_status"]
                    if "anhaenge" in alt_v:
                        verlauf[e_iid]["anhaenge"] = alt_v["anhaenge"]
            # Nur der Themenordner geändert: Lernregeln erfahren davon nichts.
            if not gleich and echtheit_voll(e["echtheit"]) and e["echtheit"]["originaldomain"]:
                if alt_v and alt_v.get("entscheidung"):
                    # Frühere Entscheidung derselben Mail ersetzen, nicht zusätzlich zählen.
                    _lernregel_anpassen(lern, e["echtheit"]["originaldomain"], n["entscheidung"], n["art"],
                                        alt_v.get("entscheidung"), alt_v.get("art"), n["grund"])
                else:
                    r = lern.setdefault(e["echtheit"]["originaldomain"], {"behalten": 0, "aussortieren": 0, "arten": {}})
                    r[n["entscheidung"]] += 1
                    r["arten"][n["art"]] = r["arten"].get(n["art"], 0) + 1
        _verlauf_und_lern_speichern(z, verlauf, lern, lern_vorher, [f[2] for f in fertig])
    print(f"{len(fertig)} Entscheidungen übernommen: {sum(n['entscheidung'] == 'behalten' for n, *_ in fertig)} behalten, "
          f"{sum(n['entscheidung'] == 'aussortieren' for n, *_ in fertig)} aussortieren.")
    if bereits:
        print(f"{len(bereits)} schon genauso entschieden, unverändert: " + "; ".join(bereits[:5]))
    for p in probleme:
        print("NICHT übernommen –", p)
    alt_hashes = verlauf_altbestand_hashes(verlauf)
    eigene = {k for k, v in verlauf.items() if isinstance(v, dict) and _eigener_eintrag(v)}
    fehlt = [e for e in eintraege
             if (e.get("instanz_id") or instanz_id(e["ordner"], e["uidvalidity"], e["uid"], e["sha256"])) not in eigene | frueher
             and e["sha256"] not in alt_hashes]
    if fehlt:
        print(f"Noch ohne Entscheidung: {len(fehlt)}")
    return 1 if probleme else 0


def _lernregel_anpassen(lern, dom, neu_ent, neu_art, alt_ent=None, alt_art=None, grund=None):
    if not dom:
        return
    r = lern.setdefault(dom, {"behalten": 0, "aussortieren": 0, "arten": {}})
    if alt_ent and r.get(alt_ent, 0) > 0:
        r[alt_ent] -= 1
    if alt_art and r.get("arten", {}).get(alt_art, 0) > 0:
        r["arten"][alt_art] -= 1
        if r["arten"][alt_art] == 0:
            del r["arten"][alt_art]
    r[neu_ent] = r.get(neu_ent, 0) + 1
    r.setdefault("arten", {})[neu_art] = r["arten"].get(neu_art, 0) + 1
    if alt_ent is not None or grund:
        r.setdefault("korrekturen", []).append({
            "am_utc": jetzt(),
            "von_entscheidung": alt_ent,
            "zu_entscheidung": neu_ent,
            "von_art": alt_art,
            "zu_art": neu_art,
            "grund": grund or "",
        })


def _quellen_erlaubt(o):
    """Nur aus diesen Ordnern bewegen verschieben und sortieren etwas."""
    return {"INBOX", finde_ordner(o, "Junk", b"\\junk")}


_KEINE_QUELLE = "liegt weder im Posteingang noch im aktuellen Spamordner und bleibt dort"


def cmd_korrigieren(a, z):
    if a.entscheidung not in ("behalten", "aussortieren") or a.art not in ARTEN or not a.grund:
        raise Stopp(f"entscheidung (behalten/aussortieren), art ({', '.join(sorted(ARTEN))}) und grund sind Pflicht.")
    with sperre(z), sitzung(z) as c:
        o = ordnerliste(c)
        a.ordner = waehle_ordner(o, a.ordner)
        val, servername = oeffne(c, o, a.ordner), _servername(o, a.ordner)
        hd = hole_detail(c, a.uid)
        if hd is None:
            raise Stopp(f"UID {a.uid} gibt es in „{a.ordner}“ nicht.")
        roh, flags, flags_ok, internal_utc = hd["roh"], hd["flags"], hd["flags_ok"], hd["internal_utc"]
        mail, inhalt = zerlege(roh)
        echt = _inhalt_echtheit(mail, inhalt)
        if a.entscheidung == "aussortieren":
            if echt["urteil"] != "ok":
                raise Stopp("Echtheit auffällig, darf nicht aussortiert werden.")
            if IMMER_BEHALTEN.search(echt["originaldomain"]):
                raise Stopp(f"{echt['originaldomain']} wird immer behalten.")
            if not flags_ok:
                raise Stopp("Server lieferte keine FLAGS – Aussortieren gesperrt.")
            if b"\\flagged" in flags:
                raise Stopp(f"Von {NUTZER} markierte Mail darf nicht aussortiert werden.")
            if SORTIEREN == "aus" or a.art not in AUSSORTIEREN:
                raise Stopp("Aussortieren dieser Art laut Einstellungen gesperrt.")
            if a.art in BEHALTEN_ARTEN:
                raise Stopp(f"Widerspruch: Art „{a.art}“ darf nicht aussortiert werden.")
        h = sha(roh)
        iid = instanz_id(servername, val, a.uid, h)
        verlauf = lade(z / "Verlauf.json", {})
        lern = _lern_laden(z, verlauf)
        lern_vorher = json.loads(json.dumps(lern))
        if not isinstance(a.sha256, str) or a.sha256.lower() != h:
            # Pflicht: Nach einem UIDVALIDITY-Wechsel kann unter derselben UID eine andere, ebenfalls
            # entschiedene Mail liegen.
            raise Stopp(f"Unter UID {a.uid} liegt eine andere Mail als erwartet. Nichts geändert. Erst pruefen.")
        alt_k, alt_v = verlauf_nach_instanz_oder_hash(verlauf, servername, val, a.uid, h)
        if not alt_v:
            # Nur eine schon entschiedene Mail korrigieren. Nach einem UIDVALIDITY-Wechsel kann unter
            # derselben UID eine andere Mail liegen.
            raise Stopp(f"Für die Mail unter UID {a.uid} gibt es keine frühere Entscheidung. Nichts geändert. "
                        "Erst pruefen und entscheiden.")
        if alt_v.get("konto_hash") and alt_v["konto_hash"] != _konto_hash():
            raise Stopp("Die frühere Entscheidung gehört zu einem anderen Konto. Nichts geändert.")
        if alt_v.get("transfer") is not None:
            raise Stopp("Ungeklärter Transfer. Beide Ordner prüfen, keine erneute Bewegung auslösen.")
        if alt_v.get("status") == "umgeraeumt":
            raise Stopp("Diese Mail wurde umgeräumt, ihre frühere Entscheidung bleibt bestehen. Nichts geändert. Erst mit "
                        "zurueckholen in den Herkunftsordner legen, dann korrigieren.")
        alt_ent = alt_v.get("entscheidung") if alt_v else None
        alt_art = alt_v.get("art") if alt_v else None
        betr = "(Anmeldecode, Betreff ausgeblendet)" if a.art == "code" else maskiere_codes(kopf(mail, "Subject"), kopf(mail, "Subject"))
        neu_v = {
            **(alt_v or {}),
            "konto_hash": _konto_hash(),
            "sha256": h,
            "entscheidung": a.entscheidung,
            "art": a.art,
            "grund": a.grund,
            "von": kopf(mail, "From"),
            "betreff": betr,
            "ordner": servername,
            "uid": a.uid,
            "uidvalidity": val,
            "datum_utc": internal_utc or zeitpunkt(mail),
            "message_id_sha256": mid_hash(mail),
            "entschieden_utc": jetzt(),
            "korrigiert_utc": jetzt(),
            "status": "offen" if a.entscheidung == "aussortieren" else "bleibt",
        }
        neu_v.pop("nicht_lesbar", None)  # oben vollständig gelesen
        if neu_v.get("status_grund") == _KEINE_QUELLE:
            del neu_v["status_grund"]
        keine_quelle = a.entscheidung == "aussortieren" and servername not in _quellen_erlaubt(o)
        if keine_quelle:  # etwa in einem früheren Spamordner. Offen bliebe die Entscheidung für immer offen.
            neu_v.update(status="uebersprungen", status_grund=_KEINE_QUELLE)
        if a.entscheidung == "behalten" and inhalt["anhaenge"]:
            neu_v["anhaenge_status"] = "offen" if anhaenge_erlaubt(echt) else "gesperrt"
            if (alt_ent == "behalten" and anhaenge_erlaubt(echt)
                    and alt_v.get("anhaenge_status") in ("offen", "fertig")):
                # Nur die Art ändert sich: Stand der Anhänge bleibt, wie bei entscheiden.
                neu_v["anhaenge_status"] = alt_v["anhaenge_status"]
        elif a.entscheidung == "aussortieren":
            for k in ("anhaenge_status", "zielordner", "sortierung"):
                neu_v.pop(k, None)
        if alt_k and alt_k != iid and alt_k in verlauf:
            del verlauf[alt_k]
        verlauf[iid] = neu_v
        if echtheit_voll(echt) and echt["originaldomain"]:
            _lernregel_anpassen(lern, echt["originaldomain"], a.entscheidung, a.art, alt_ent, alt_art, a.grund)
        _verlauf_und_lern_speichern(z, verlauf, lern, lern_vorher, [iid])
        print(f"Korrigiert: {a.ordner} UID {a.uid} -> {a.entscheidung} ({a.art})")
        if keine_quelle:
            print(f"Nicht vorgemerkt: Die Mail {_KEINE_QUELLE}. Bei Bedarf verschiebt sie der Nutzer in Mail.")


# ---------- Anhänge ----------
ENDGUELTIG = ("abgelegt", "schon_in_dropbox", "nicht_noetig")


def ist_anhang(teil):
    typ = teil.get_content_type()
    if typ == "message/rfc822":
        return True
    if teil.is_multipart():
        return False
    return not (typ in ("text/plain", "text/html") and not teil.get_filename() and teil.get_content_disposition() != "attachment")


def _fremder_anhang(j, h=None, verlauf=None):
    """Gehört ein Journaleintrag zu einem anderen Konto? Alte Einträge ohne konto_hash (vor .24) gelten als
    fremd, wenn nur Verlaufseinträge eines anderen Kontos den Anhang nennen."""
    if not j:
        return False
    if j.get("konto_hash"):
        return j["konto_hash"] != _konto_hash()
    if h is None or verlauf is None:
        return False
    nennen = [v for v in verlauf.values() if isinstance(v, dict) and h in (v.get("anhaenge") or [])]
    return bool(nennen) and not any(_eigener_eintrag(v) for v in nennen)


def anhaenge_nachziehen(verlauf, journal, *, nur_oeffnen=False):
    """Stand der Mails an das Anhangjournal anpassen. Mit nur_oeffnen gibt es keine Mail frei. True, wenn sich etwas ändert."""
    geaendert = False
    for v in verlauf.values():
        if not _eigener_eintrag(v):
            continue  # Stand eines anderen Kontos bleibt unverändert.
        if v.get("anhaenge_status") in ("offen", "fertig") and "anhaenge" in v:
            alle_fertig = all(journal.get(h, {}).get("status") in ENDGUELTIG for h in v["anhaenge"])
            neu = "fertig" if alle_fertig else "offen"
            if neu != v["anhaenge_status"] and not (alle_fertig and nur_oeffnen):
                v["anhaenge_status"], geaendert = neu, True
    return geaendert


def _anhangstand_speichern(z, verlauf, journal):
    """Nach einem Abbruch darf nie eine Mail frei sein, deren Anhang wieder offen ist: erst Mails zurückhalten, dann das
    Journal, erst danach Mails freigeben."""
    if anhaenge_nachziehen(verlauf, journal, nur_oeffnen=True):
        schreibe(z / "Verlauf.json", verlauf)
    schreibe(z / "AnhangJournal.json", journal)
    anhaenge_nachziehen(verlauf, journal)
    schreibe(z / "Verlauf.json", verlauf)


def cmd_anhaenge_offen(a, z):
    offen = [v for v in lade(z / "Verlauf.json", {}).values()
             if v.get("anhaenge_status") == "offen" and _eigener_eintrag(v)]
    journal = lade(z / "AnhangJournal.json", {})
    for v in offen:
        anhaenge = [journal[h] for h in v.get("anhaenge", []) if h in journal]
        unklar = [j["name"] for j in anhaenge if j.get("status") == "unklar" and not _dublette_offen(j)]
        hinweis = (f" | wartet auf {NUTZER}: {', '.join(unklar)}" if unklar else "")
        if any(_dublette_offen(j) for j in anhaenge):
            hinweis += " | erst anhaenge wiederholen" if ABLAGEZIEL == "icloud" else " | Dropbox-Vergleich ausstehend"
        print(f"{v['ordner']} UID {v['uid']} | {v['von'][:60]} | {v['betreff'][:80]}" + hinweis)
    print(f"{len(offen)} Mails mit offenen Anhängen.")


_DROPBOX = inventar.Spec("dropbox", "/", exclude=(), path="path_display")
_ICLOUD = inventar.Spec("icloud", "/")
ABLAGEZIELE = ("dropbox", "icloud")
ABLAGEZIEL = "dropbox"   # wo Anhänge archiviert werden; iCloud Drive erreicht nur der Assistent, nie dieses Programm
# Nur diese Arten legt der Assistent ohne Rückfrage in iCloud Drive ab: Anfang des Inhalts, ein Merkmal, das einer
# abgeschnittenen Datei fehlt, und der in der Mail genannte Typ müssen zur Endung passen. Das ist keine vollständige Prüfung
# der Datei. Auch M4A und MP4 beginnen mit ftyp, erst die Kennung danach steht für ein Bild.
_JPEG = rb"\xff\xd8\xff", b"\xff\xd9", ("image/jpeg", "image/jpg", "image/pjpeg")
_OHNE_RUECKFRAGE = {
    ".pdf": (rb"%PDF-[12]\.[0-9][ \t]*[\r\n]", b"%%EOF", ("application/pdf", "application/x-pdf")), ".jpg": _JPEG, ".jpeg": _JPEG,
    ".png": (rb"\x89PNG\r\n\x1a\n\0\0\0\rIHDR", b"IEND\xaeB`\x82", ("image/png", "image/x-png")),
    ".heic": (rb"(?s:....)ftyp(?:hei[cxms]|mif1)", b"mdat", ("image/heic", "image/heif"))}


def _dropbox_spec(ausschluss):
    """Dropbox-Ordner, in die nie abgelegt wird, z. B. [["archiv", "sicherungen"]]. "archiv/sicherungen" meint dasselbe."""
    return inventar.Spec("dropbox", "/", exclude=tuple(
        tuple(inventar._key(teil) for teil in _ordnernamen(pfad)) for pfad in ausschluss
        # Ein gespeichertes ["/"] sperrte in früheren Fassungen nichts und darf jetzt nicht alles sperren.
        if pfad and (_ordnernamen(pfad) or not any(str(teil).strip() for teil in pfad))), path="path_display")


def _ordnernamen(pfad):
    return [t.strip() for teil in pfad for t in str(teil).split("/") if t.strip()]


def _ausschluss_pruefen(schluessel, liste):
    """Ein Eintrag, der nie greifen kann, soll auffallen und nicht still gespeichert werden."""
    if not isinstance(liste, list) or not all(isinstance(x, list) for x in liste):
        raise Stopp(f"{schluessel} muss eine Liste von Pfadlisten sein.")
    for pfad in liste:
        namen = _ordnernamen(pfad) if all(isinstance(t, str) and _ordnernamen([t]) for t in pfad) else []
        if not namen or not all(inventar._text(n) and n not in (".", "..") and "\\" not in n for n in namen):
            raise Stopp(f"{schluessel}: ungültiger Ordner {json.dumps(pfad, ensure_ascii=True)[:80]}. "
                        "Jeder Pfad ist eine Liste von Ordnernamen.")


def _rueckfrage_noetig(name, daten, typ):
    anfang, ende, typen = _OHNE_RUECKFRAGE.get(Path(name).suffix.lower(), (None, None, ()))
    return (anfang is None or not re.match(anfang, daten) or ende not in daten or not inventar._text(name)
            or typ not in (*typen, "application/octet-stream"))


def _in_icloud(j):
    # Release 18 lässt "ziel" stehen, wenn es danach eine Ablage in Dropbox einträgt. Dann gilt die neuere.
    return j.get("status") == "abgelegt" and j.get("ziel") == "icloud" and not j.get("dropbox_pfad")


def _ablage_erlaubt(pfad, spec=None):
    try:
        return not (spec or _DROPBOX).blocked(pfad)
    except inventar.Fehler:
        return False


def _lade_bestand(pfad):
    try:
        return inventar.inventory(inventar.read(pfad), _DROPBOX)
    except inventar.Fehler as ex:
        raise Stopp(str(ex)) from None


def _dublette_offen(j):
    # Auch vor diesem Update zurückgestellte Fälle der v2-Fassung erkennen.
    return j.get("status") == "unklar" and (
        "dropbox_pruefung" in j or str(j.get("grund", "")).startswith("Mögliches Duplikat in Dropbox: "))


def _vergleich_beenden(j):
    """Stand vor dem Dropbox-Vergleich wiederherstellen."""
    alt = j.pop("dropbox_pruefung", {})
    j["status"] = alt.get("status", "offen")
    j.pop("grund", None)
    if alt.get("grund"):
        j["grund"] = alt["grund"]


def _ablage_zurueck(j):
    """Eine nicht mehr belegte Ablage in Dropbox wieder öffnen. True, wenn es eine gab."""
    if j["status"] not in ("abgelegt", "schon_in_dropbox"):
        return False
    for feld in ("dropbox_pfad", "dropbox_id", "id", "rev"):
        j.pop(feld, None)
    j.update(status="offen")
    return True


def _abgleich_anhang(j, bestand, groesse):
    """Ein gültiger Treffer genügt. Sonst alle gleich großen Dateien ohne Hash prüfen."""
    wartend = _dublette_offen(j)
    if wartend and _in_icloud({**j, **j.get("dropbox_pruefung", {})}):
        _vergleich_beenden(j)  # Release 18 hat eine Ablage in iCloud Drive mit Dropbox verglichen.
    if _in_icloud(j):
        return [], None  # Ein Dropbox-Bestand sagt nichts über iCloud Drive.
    if bestand is None:
        if wartend and ABLAGEZIEL == "icloud":
            # Der offene Vergleich betraf nur Dropbox und ließe sich hier nie mehr abschließen. Ob eine frühere Ablage
            # noch da ist, war dabei gerade ungeklärt. Sie gilt deshalb nicht wieder als erledigt.
            _vergleich_beenden(j)
            if _ablage_zurueck(j):
                return [], "Frühere Ablage in Dropbox ungeklärt, erneut offen. Nach iCloud Drive ablegen"
        elif wartend:
            raise Stopp("Dropbox-Vergleich offen. Vollständigen Bestand mit --bestand angeben.")
        return [], None
    if j["status"] not in ("offen", "unklar", "abgelegt", "schon_in_dropbox"):
        return [], None
    key = j["content_hash"], groesse
    if key in bestand:
        for feld in ("dropbox_pruefung", "grund", "dropbox_id", "id", "rev"):
            j.pop(feld, None)
        j.update(status="schon_in_dropbox", dropbox_pfad=bestand[key], am_utc=jetzt())
        version = bestand.versionen[bestand[key]]
        if version["id"] and version["rev"]:
            j.update(id=version["id"], rev=version["rev"])
        return [], None
    # Dropbox-Dateien werden bei der Ablage umbenannt. Der ursprüngliche Name
    # darf deshalb keinen gleich großen Kandidaten aus dem Vergleich entfernen.
    kandidaten = [pfad for sz, _, pfad in bestand.ohne_hash if sz == groesse]
    if kandidaten:
        if not wartend:
            j["dropbox_pruefung"] = {"status": j["status"], "grund": j.get("grund")}
        else:
            j.setdefault("dropbox_pruefung", {"status": "offen"})
        j.update(status="unklar", grund="Gleiche Größe ohne Dropbox-Hash. Vor einer Ablage per Download prüfen.")
        return kandidaten, None
    if wartend:
        _vergleich_beenden(j)
    if _ablage_zurueck(j):
        return [], "Frühere Ablage im vollständigen Bestand nicht gefunden, erneut offen"
    return [], None


def cmd_anhaenge(a, z):
    """Legt die Anhänge unter zustand/anhaenge/ bereit. Schreibt nichts nach Dropbox oder iCloud Drive."""
    if a.bestand and ABLAGEZIEL == "icloud":
        raise Stopp("--bestand gilt nur für Dropbox. Das Ablageziel ist icloud. Nichts geändert.")
    with sperre(z):
        with sitzung(z) as c:
            o = ordnerliste(c)
            a.ordner = waehle_ordner(o, a.ordner)
            val, servername = oeffne(c, o, a.ordner), _servername(o, a.ordner)
            roh, _, _ = hole(c, a.uid)
        if roh is None:
            raise Stopp("Diese UID gibt es in dem Ordner nicht. Mail verschoben? Mit suchen finden.")
        h_mail = sha(roh)
        mail, inhalt = zerlege(roh)
        echt = _inhalt_echtheit(mail, inhalt)
        if echt["urteil"] != "ok":
            raise Stopp("Echtheit auffällig: " + ", ".join(echt["warnungen"]) + f". Anhänge nicht anfassen, {NUTZER} melden.")
        if not anhaenge_erlaubt(echt):
            raise Stopp(f"Echtheit nicht belegt. Anhänge nicht anfassen, {NUTZER} melden.")
        verlauf, journal = lade(z / "Verlauf.json", {}), lade(z / "AnhangJournal.json", {})
        _, v = verlauf_nach_instanz_oder_hash(verlauf, servername, val, a.uid, h_mail)
        v = _eigener_eintrag(v)
        if not v or v.get("entscheidung") != "behalten":
            raise Stopp("Anhänge nur für entschiedene Mails („behalten“) bereitlegen. Aktueller Stand/UID weicht ab.")
        if v.get("ordner") and v.get("uid") is not None and (v["ordner"] != servername or v["uid"] != a.uid
                                                                   or v.get("uidvalidity") != val):
            raise Stopp("Ordner, UIDVALIDITY oder UID stimmt nicht mit dem Verlauf überein.")
        if v.get("anhaenge_status") == "gesperrt":
            raise Stopp("Anhänge dieser Mail sind gesperrt.")
        vorab = []
        for art, _teil, _name, daten, defekt in _durchlaufe_mime(mail):
            if art != "anhang":
                continue
            h0 = sha(f"defekt|{h_mail}|{len(vorab)}|{sha(daten)}".encode()) if defekt else sha(daten)
            if h0 in vorab:
                continue
            vorab.append(h0)
            if _fremder_anhang(journal.get(h0), h0, verlauf):
                raise Stopp("Derselbe Anhang gehört in diesem Zustand zu einem anderen Konto. Für jedes Konto "
                            "einen eigenen Zustandsordner verwenden. Nichts geändert.")
        bestand = _lade_bestand(a.bestand) if a.bestand else None
        ablage = z / "anhaenge"
        _sicherer_ordner(ablage)
        liste, erg = [], []
        for art, teil, raw_name, daten, defekt in _durchlaufe_mime(mail):
            if art != "anhang":
                continue
            h, name = sha(daten), _sicherer_name(raw_name)
            if defekt:
                # Eine beschädigte Nutzlast darf weder leere noch intakte Anhänge
                # mit demselben dekodierten Inhalt im gemeinsamen Journal überschreiben.
                h = sha(f"defekt|{h_mail}|{len(liste)}|{h}".encode())
            if h in liste:
                continue
            liste.append(h)
            j = journal.setdefault(h, {
                "konto_hash": _konto_hash(),
                "name": name,
                "bytes": len(daten),
                "status": "offen",
                "mail": {"von": kopf(mail, "From"), "betreff": maskiere_codes(kopf(mail, "Subject")), "datum_utc": zeitpunkt(mail)},
            })
            j["content_hash"] = content_hash(daten)
            hinweis_bestand, kandidaten = None, []
            if defekt:
                j.update(status="unklar", defekt=True, grund="Anhang/MIME beschädigt (Dekodierfehler)")
            elif not daten:
                j.update(status="nicht_noetig", grund="leerer Anhang")
            else:
                kandidaten, hinweis_bestand = _abgleich_anhang(j, bestand, len(daten))
            e = {"sha256": h, "name": name, "bytes": len(daten), "typ": teil.get_content_type(),
                 "content_hash": j["content_hash"], "status": j["status"]}
            if teil.get_content_maintype() == "image" and teil.get("Content-ID"):
                e["eingebettet_cid"] = True
            if defekt or kandidaten:
                e["hinweis"] = j["grund"]
                if defekt:
                    e["defekt"] = True
                if kandidaten:
                    e["duplikat_verdacht"] = kandidaten[0]
                    e["duplikat_kandidaten"] = kandidaten
                    e["duplikat_versionen"] = [bestand.versionen[p] for p in kandidaten]
            elif j["status"] in ENDGUELTIG:
                e["hinweis"] = ("iCloud Drive: " + j["icloud_pfad"] if _in_icloud(j) else
                                j.get("dropbox_pfad") or j.get("grund", ""))
            else:
                arbeits_dir = ablage / h[:16]
                _sicherer_ordner(arbeits_dir)
                vorher = j.get("arbeitsdatei")
                if vorher and _sicherer_name(vorher) != vorher:
                    raise Stopp("Ungültiger Arbeitsdateiname im Journal.")
                if vorher and (arbeits_dir / vorher).exists() and not (arbeits_dir / vorher).is_symlink() and (arbeits_dir / vorher).read_bytes() == daten:
                    p, real_name = arbeits_dir / vorher, vorher
                else:
                    p, real_name = _schreibe_exklusiv(arbeits_dir, name, daten)
                    j["arbeitsdatei"] = real_name
                e["datei"] = str(p)
                # Die Arbeitskopie kann aus einer anderen Mail stammen und anders heißen.
                if ABLAGEZIEL == "icloud" and any(_rueckfrage_noetig(n, daten, e["typ"]) for n in (name, real_name)):
                    e["nachfragen"] = True
                if hinweis_bestand:
                    e["hinweis"] = hinweis_bestand
            erg.append(e)
        v["anhaenge"] = liste
        _anhangstand_speichern(z, verlauf, journal)
    print(json.dumps(erg, ensure_ascii=False, indent=1))
    if _relay_hinweis(echt):
        print("Hinweis: " + _relay_hinweis(echt) + f" Im Bericht an {NUTZER} so vermerken.")
    if ABLAGEZIEL == "icloud":
        if any("datei" in e for e in erg):
            print("Hinweis: Ablageziel ist iCloud Drive. Ziel zuerst mit ablage-pruefen --pfad prüfen, dann ablegen, "
                  "zurücklesen und mit anhang-fertig --rueckdownload belegen. Bei nachfragen: true nur nach dem Ja des Nutzers.")
    elif bestand is None:
        print("Hinweis: ohne --bestand wurde nur gegen das eigene Journal geprüft, nicht gegen ganz Dropbox.")


def _loesche_eigene_arbeitsdatei(basis_dir, sub_name, datei_name, soll_sha, soll_bytes, *, nur_pruefen=False):
    """Löscht ausschließlich die eigene unveränderte Arbeitsdatei über kontrollierte Verzeichnis-FDs."""
    if not re.fullmatch(r"[a-f0-9]{64}", soll_sha) or sub_name != soll_sha[:16]:
        raise Stopp("Ungültige Anhangkennung.")
    if not basis_dir.exists() or not datei_name:
        return
    fname = Path(datei_name).name
    if not fname or fname != datei_name or fname in (".", ".."):
        raise Stopp("Ungültiger Arbeitsdateiname.")
    o_dir = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0)
    try:
        base_fd = os.open(basis_dir, o_dir)
    except FileNotFoundError:
        return
    try:
        try:
            sub_fd = os.open(sub_name, o_dir, dir_fd=base_fd)
        except FileNotFoundError:
            return
        try:
            try:
                f_fd = os.open(fname, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW, dir_fd=sub_fd)
            except FileNotFoundError:
                return
            try:
                st_info = os.fstat(f_fd)
                if not stat.S_ISREG(st_info.st_mode):
                    raise Stopp("Arbeitsdatei ist keine reguläre Datei – nicht gelöscht.")
                with os.fdopen(os.dup(f_fd), "rb") as f:
                    daten = f.read(soll_bytes + 1)
            finally:
                os.close(f_fd)
            if len(daten) != soll_bytes or sha(daten) != soll_sha:
                raise Stopp(f"Arbeitsdatei {fname} wurde verändert – aus Sicherheit nicht gelöscht.")
            if nur_pruefen:
                return
            # Erst in ein eigenes privates Verzeichnis verschieben, dann Identität
            # erneut prüfen. Keine ersetzte Datei über den ursprünglichen Pfad löschen.
            isoliert = ".pruefung-" + secrets.token_hex(12)
            os.mkdir(isoliert, mode=0o700, dir_fd=sub_fd)
            tmp_fd = os.open(isoliert, o_dir, dir_fd=sub_fd)
            try:
                os.rename(fname, "inhalt", src_dir_fd=sub_fd, dst_dir_fd=tmp_fd)
                akt = os.stat("inhalt", dir_fd=tmp_fd, follow_symlinks=False)
                if not os.path.samestat(akt, st_info) or akt.st_size != soll_bytes or akt.st_mtime_ns != st_info.st_mtime_ns:
                    raise Stopp(f"Arbeitsdatei ausgetauscht. Inhalt in {isoliert}/inhalt gesichert.")
                os.unlink("inhalt", dir_fd=tmp_fd)
            finally:
                os.close(tmp_fd)
                with contextlib.suppress(OSError):
                    os.rmdir(isoliert, dir_fd=sub_fd)
        finally:
            os.close(sub_fd)
        with contextlib.suppress(OSError):
            os.rmdir(sub_name, dir_fd=base_fd)
    finally:
        os.close(base_fd)


def cmd_ablage_pruefen(a, z):
    """Nur lokal: Ist das geplante Ziel (Ordner und Dateiname) erlaubt? anhang-fertig prüft es nach der Ablage noch einmal."""
    ort = "iCloud Drive" if ABLAGEZIEL == "icloud" else "Dropbox"
    if not _ablage_erlaubt(a.pfad, _ICLOUD if ABLAGEZIEL == "icloud" else _DROPBOX):
        raise Stopp(f"In {ort} gesperrt oder kein gültiger Pfad. Dorthin nichts ablegen.")
    print(f"In {ort} erlaubt: {a.pfad}")


def cmd_anhang_fertig(a, z):
    """Datei: Liste von {"sha256","status","grund"} und bei "abgelegt"/"schon_in_dropbox" zusätzlich
    "dropbox_pfad","size" und ("dropbox_id" oder "rev") aus der Dropbox-Antwort NACH dem Upload.
    "content_hash" muss vom Connector stammen. Falls er fehlt, separat zurückladen und --rueckdownload nutzen.
    Mit ablageziel icloud stattdessen "icloud_pfad" (ab der obersten Ebene von iCloud Drive) und "size", immer mit
    --rueckdownload: Das ist die aus iCloud Drive zurückgelesene Datei."""
    neu = inventar.read(Path(a.datei))
    neu = neu if isinstance(neu, list) else [neu]
    if not neu or any(not isinstance(n, dict) or not isinstance(n.get("sha256"), str) for n in neu):
        raise Stopp("Ungültige Anhangbelege.")
    if len({n["sha256"] for n in neu}) != len(neu):
        raise Stopp("Widersprüchliche oder doppelte Anhangbelege.")
    download = getattr(a, "rueckdownload", None)
    if download and (len(neu) != 1 or neu[0].get("status") not in ("abgelegt", "schon_in_dropbox")):
        raise Stopp("Rückdownload nur für genau einen Ablagebeleg.")
    eigene = z / "anhaenge"
    if download and eigene.is_dir() and any(p.samefile(eigene) for p in Path(download).resolve().parents if p.exists()):
        raise Stopp("Die Arbeitsdatei ist kein Rückdownload.")  # auch keine ältere, die ein Abbruch liegen ließ
    probleme = 0
    aufraeumen = []
    icloud = ABLAGEZIEL == "icloud"
    with sperre(z):
        verlauf, journal = lade(z / "Verlauf.json", {}), lade(z / "AnhangJournal.json", {})
        for n in neu:
            j, st = journal.get(n["sha256"]), n.get("status")
            fehlt = None
            pfad = (n.get("icloud_pfad") if st == "abgelegt" else None) if icloud else n.get("dropbox_pfad")
            if not j:
                fehlt = "unbekannter Anhang, erst mit anhaenge bereitlegen"
            elif _fremder_anhang(j, n["sha256"], verlauf) or (
                    not any(n["sha256"] in (v.get("anhaenge") or []) for v in verlauf.values() if _eigener_eintrag(v))
                    and any(n["sha256"] in (v.get("anhaenge") or []) for v in verlauf.values())):
                fehlt = "Anhang gehört zu einer Mail eines anderen Kontos"
            elif _dublette_offen(j):
                fehlt = ("Dropbox-Vergleich offen. Erst anhaenge " + ("" if icloud else "mit aktuellem Bestand ") + "wiederholen")
            elif j.get("defekt") and st in ENDGUELTIG:
                fehlt = "beschädigter Anhang kann nicht als erledigt gelten"
            elif st not in ENDGUELTIG + ("unklar",):
                fehlt = "status fehlt oder ist unbekannt"
            elif st in ("nicht_noetig", "unklar") and (not isinstance(n.get("grund"), str) or not n["grund"].strip()):
                fehlt = "grund fehlt"
            elif st in ("abgelegt", "schon_in_dropbox"):
                ch = n.get("content_hash")
                if n.get("dropbox_pfad" if icloud else "icloud_pfad") is not None or (icloud and st != "abgelegt"):
                    fehlt = f"Beleg passt nicht zum eingestellten Ablageziel {ABLAGEZIEL}"
                elif not _ablage_erlaubt(pfad, _ICLOUD if icloud else _DROPBOX):
                    fehlt = "unzulässiges Ziel in iCloud Drive" if icloud else "unzulässiges Dropbox-Ziel"
                elif type(n.get("size")) is not int or n["size"] != j["bytes"]:
                    fehlt = "Größe stimmt nicht mit der Datei überein"
                elif not icloud and not any(isinstance(n.get(k), str) and n[k].strip() for k in ("dropbox_id", "rev", "id")):
                    fehlt = "frischer Dropbox-Beleg (dropbox_id oder rev) fehlt"
                elif ch is not None and (not isinstance(ch, str) or ch.lower() != j.get("content_hash")):
                    fehlt = "content_hash stimmt nicht mit der Datei überein"
                elif download:
                    name = j.get("arbeitsdatei")
                    if not name or Path(name).name != name or not re.fullmatch(r"[a-f0-9]{64}", n["sha256"]):
                        raise Stopp("Anhang hat keine eindeutige Arbeitsdatei.")
                    original = z / "anhaenge" / n["sha256"][:16] / name
                    nachweis = _download_pruefen(download, original)
                    if nachweis["size"] != n["size"] or nachweis["content_hash"] != j.get("content_hash"):
                        fehlt = "Rückdownload weicht vom Anhang ab"
                elif icloud:
                    fehlt = "aus iCloud Drive zurückgelesene Datei fehlt (--rueckdownload, je Aufruf ein Beleg)"
                elif ch is None:
                    fehlt = "content_hash der Dropbox-Antwort oder separater --rueckdownload fehlt"
            if fehlt:
                print(f"NICHT übernommen – {j['name'] if j else str(n.get('sha256'))[:12]}: {fehlt}")
                probleme += 1
                continue
            felder = ("grund",) if icloud else ("grund", "dropbox_pfad", "dropbox_id", "rev", "id")
            for k in ("grund", "dropbox_pfad", "dropbox_id", "rev", "id", "ziel", "icloud_pfad"):
                j.pop(k, None)
            j.update(status=st, am_utc=jetzt(),
                     **{k: n[k] for k in felder if isinstance(n.get(k), str) and n[k].strip()},
                     **({"ziel": "icloud", "icloud_pfad": pfad} if icloud and st == "abgelegt" else {}))
            print(f"{st}: {j['name']}" + (f" -> {pfad}" if pfad else f" ({n.get('grund')})"))
            if st in ENDGUELTIG:
                datei = (z / "anhaenge", n["sha256"][:16], j.get("arbeitsdatei"), n["sha256"], j["bytes"])
                _loesche_eigene_arbeitsdatei(*datei, nur_pruefen=True)
                aufraeumen.append(datei)
        _anhangstand_speichern(z, verlauf, journal)
        # Erst nach beiden Journalen löschen. Datei nach dem Schreiben erneut prüfen.
        for datei in aufraeumen:
            _loesche_eigene_arbeitsdatei(*datei)
    return 1 if probleme else 0


# ---------- Sicheres Verschieben (Funde 1, 2, 3, 10) ----------
def _uid_antwort(c, code, anzahl):
    werte = c.response(code)[1]
    if not werte or any(not isinstance(w, bytes) for w in werte):
        return None
    # Ein Server darf denselben Code untagged und im tagged OK melden.
    # Nur exakt gleiche Angaben zusammenfassen. Abweichende bleiben gesperrt.
    varianten = {tuple(w.split()) for w in werte}
    if len(varianten) != 1:
        return None
    teile = next(iter(varianten))
    if len(teile) != anzahl or any(not re.fullmatch(rb"[1-9]\d{0,9}", t) for t in teile):
        return None
    zahlen = tuple(map(int, teile))
    return zahlen if all(map(_uid_zahl, zahlen)) else None


def _parse_copyuid(c):
    return _uid_antwort(c, "COPYUID", 3)


def _speichere_transfer(zustand, verlauf, h_key, **felder):
    if zustand is None or verlauf is None or h_key is None:
        return
    v = verlauf[h_key]
    v.setdefault("transfer", {}).update(felder)
    v["status"] = "in_arbeit"
    schreibe(zustand / "Verlauf.json", verlauf)


def _finde_kopie_im_ziel(c, o, ziel, soll_sha, ziel_val, ziel_uid, schreiben=False):
    if not ziel_val or not ziel_uid or oeffne(c, o, ziel, schreiben=schreiben) != ziel_val:
        return None
    hd = hole_detail(c, ziel_uid)
    if not hd or not hd["flags_ok"] or b"\\deleted" in hd["flags"] or sha(hd["roh"]) != soll_sha:
        return None
    return hd


_QUELL_ALARM_PRAEFIX = "Quellkontrolle nach MOVE:"


_SUCHFEHLER = "Suche fehlgeschlagen:"


def _pruefe_keine_deleted(c, ordner):
    try:
        geloescht = _uid_suche(c, f"Prüfung auf \\Deleted in {ordner}", "DELETED")
    except LaufzeitAbgelaufen:
        raise
    except (Stopp, imaplib.IMAP4.error, OSError) as ex:
        # Technischer Fehler, kein Befund über gelöschte Mails.
        return False, (f"{_SUCHFEHLER} Prüfung auf gelöscht markierte Mails im Ordner {ordner} "
                       f"nicht möglich ({ex}). Nichts verschoben.")
    if geloescht:
        n = len(geloescht)
        verb = "ist 1 Mail" if n == 1 else f"sind {n} Mails"
        return False, (f"Im Ordner {ordner} {verb} als gelöscht markiert (\\Deleted). "
                       "MOVE könnte sie mit entfernen. Nichts verschoben.")
    return True, ""


def _pruefe_quellbestand_nach_move(c, o, quelle, val, bewegte_uid, uids_vorher):
    try:
        if oeffne(c, o, quelle) != val:
            return f"{_QUELL_ALARM_PRAEFIX} UIDVALIDITY von {quelle} nach MOVE geändert. Quellbestand nicht prüfbar.", []
        uids_nachher = set(_uid_suche(c, f"Quellbestand nach MOVE in {quelle}", "ALL"))
    except (Stopp, imaplib.IMAP4.error, OSError) as ex:
        return f"{_QUELL_ALARM_PRAEFIX} Quellbestand nach MOVE in {quelle} nicht lesbar ({ex}).", []
    erwartet = uids_vorher - {bewegte_uid}
    max_vorher = max(uids_vorher)
    fehlend = sorted(erwartet - uids_nachher)
    if fehlend:
        return (f"{_QUELL_ALARM_PRAEFIX} Im Ordner {quelle} fehlen unerwartet andere UIDs: "
                f"{', '.join(map(str, fehlend))}. Keine weiteren Verschiebungen in diesem Lauf."), fehlend
    unerwartet_neu = sorted(u for u in (uids_nachher - erwartet) if u <= max_vorher)
    if unerwartet_neu:
        return (f"{_QUELL_ALARM_PRAEFIX} Im Ordner {quelle} unerwarteter Quellbestand "
                f"(UIDs <= Maximum: {', '.join(map(str, unerwartet_neu))}). Keine weiteren Verschiebungen in diesem Lauf."), []
    return "", []


def _bestaetige_move(c, o, quelle, ziel, soll_sha, ziel_val, ziel_uid, zustand=None, verlauf=None, h_key=None, quell_val=None,
                     rueckweg=False):
    hd = _finde_kopie_im_ziel(c, o, ziel, soll_sha, ziel_val, ziel_uid)
    if not hd:
        return "fehler", "MOVE im Ziel nicht eindeutig bestätigt. Beide Ordner prüfen.", None
    if ziel != "INBOX" and not rueckweg and b"\\flagged" in hd["flags"]:
        # Ein anderer Client kann zwischen der letzten Prüfung und MOVE markieren.
        # Vor dem Zurücklegen dieselbe Zielinstanz nochmals schreibend prüfen.
        aktuell = _finde_kopie_im_ziel(c, o, ziel, soll_sha, ziel_val, ziel_uid, schreiben=True)
        if not aktuell or b"\\flagged" not in aktuell["flags"]:
            return "fehler", "Markierung oder Zielinstanz geändert. Beide Ordner prüfen.", None
        ok_del, grund_del = _pruefe_keine_deleted(c, ziel)
        if not ok_del:
            return "fehler", f"Zurücklegen gesperrt: {grund_del}", None
        if (quell_val is None or status_uidvalidity(c, o, quelle) != quell_val
                or ("CONDSTORE" in c.capabilities and aktuell["modseq"] is None)
                or (aktuell["modseq"], aktuell["flags"]) != (hd["modseq"], hd["flags"])):
            return "fehler", "Quelle oder Markierung vor Rückbewegung geändert. Beide Ordner prüfen.", None
        _speichere_transfer(zustand, verlauf, h_key, phase="vor_ruecklegen")
        c.response("COPYUID")
        ok(c.uid("MOVE", str(ziel_uid), zitat(o[quelle][0])), "Markierte Mail zurücklegen")
        cu = _parse_copyuid(c)
        if not cu or cu[:2] != (quell_val, ziel_uid):
            return "fehler", "Rückbewegung ohne eindeutiges COPYUID. Beide Ordner prüfen.", None
        _speichere_transfer(zustand, verlauf, h_key, phase="ruecklegen_bestaetigt", rueck_val=cu[0], rueck_uid=cu[2])
        if not _finde_kopie_im_ziel(c, o, quelle, soll_sha, cu[0], cu[2]):
            return "fehler", "Rückbewegung nicht eindeutig bestätigt. Beide Ordner prüfen.", None
        return "zurueckgelegt", "Während MOVE markiert und zurückgelegt", (cu[0], cu[2])
    return "verschoben", "", (ziel_val, ziel_uid)


def _ist_aussortierziel(name):
    """Aktueller oder früherer Zielordner für aussortierte Post. Dorthin geht nur, was die Echtheitsprüfung besteht."""
    name = unicodedata.normalize("NFC", name).casefold()
    return name in {n.casefold() for n in (ZIEL, testordner(), *FRUEHERE_ZIEL)}


def verschiebe(c, o, quelle, ziel, uid, val, soll_sha, zustand=None, verlauf=None, h_key=None, status_info=None,
               ziel_val_soll=None, *, ohne_echtheit=False, rueckweg=False, vor_move=None):
    """Nur serverseitiges UID MOVE. Ein unklarer Transfer darf keine weitere Aktion auslösen.

    ohne_echtheit: einzige Ausnahme von der Schutzregel vor dem Zielordner, für Mails aus dem Gesendet-Ordner mit
    umraeumen --gesendete. rueckweg: Rückholung in den Herkunftsordner. Eine Fahne sperrt sie so wenig wie die in die INBOX.
    vor_move: wird nach allen Prüfungen mit den UIDs der Quelle aufgerufen, unmittelbar bevor der Transfer beginnt."""
    if not hat_move(c):
        return "fehler", "Server meldet kein atomares MOVE und es fehlt ein gültiger Nachweis. Original bleibt liegen.", None
    bindung = dict(quelle=quelle, ziel=ziel, quell_val=val, quell_uid=uid)
    transfer = (verlauf.get(h_key) or {}).get("transfer") if (verlauf and h_key) else None
    if transfer is not None:
        if any(transfer.get(k) != v for k, v in bindung.items()) or transfer.get("sha256") != soll_sha:
            return "fehler", "Transfer nach Abbruch unklar. Keine Wiederholung. Beide Ordner prüfen.", None
        phase = transfer.get("phase")
        zv, zu = transfer.get("ziel_val"), transfer.get("ziel_uid")
        if phase == "move_bestaetigt":
            # Der Server hat MOVE bestätigt. Nur lesend abgleichen, keine erneute Bewegung.
            if oeffne(c, o, quelle) != val or hole_detail(c, uid) is not None:
                return "fehler", "Quelle nach MOVE nicht eindeutig. Beide Ordner prüfen.", None
            hd = _finde_kopie_im_ziel(c, o, ziel, soll_sha, zv, zu)
            if not hd or (ziel != "INBOX" and not rueckweg and b"\\flagged" in hd["flags"]):
                return "fehler", "Ziel nach Abbruch unklar oder markiert. Beide Ordner prüfen.", None
            return "verschoben", "nach Abbruch im Ziel bestätigt", (zv, zu)
        if phase == "vor_ruecklegen":
            if oeffne(c, o, quelle) != val or hole_detail(c, uid) is not None:
                return "fehler", "Quelle nach Zurücklegen unklar. Keine Wiederholung. Beide Ordner prüfen.", None
            hd = _finde_kopie_im_ziel(c, o, ziel, soll_sha, zv, zu)
            if not hd or (ziel != "INBOX" and not rueckweg and b"\\flagged" in hd["flags"]):
                return "fehler", "Rückbewegung nach Abbruch unklar oder Mail im Ziel markiert. Beide Ordner prüfen.", None
            return "verschoben", "nach Abbruch im Ziel bestätigt", (zv, zu)
        if phase == "ruecklegen_bestaetigt":
            rv, ru = transfer.get("rueck_val"), transfer.get("rueck_uid")
            hd_quelle = _finde_kopie_im_ziel(c, o, quelle, soll_sha, rv, ru)
            ziel_weg = zv and zu and oeffne(c, o, ziel) == zv and hole_detail(c, zu) is None
            if not hd_quelle or not ziel_weg:
                return "fehler", "Rückbewegung in der Quelle nicht eindeutig bestätigt. Beide Ordner prüfen.", None
            return "zurueckgelegt", "nach Abbruch in Quelle bestätigt", (rv, ru)
        return "fehler", "Transfer nach Abbruch unklar. Keine Wiederholung. Beide Ordner prüfen.", None

    if oeffne(c, o, quelle, schreiben=True) != val:
        return "uebersprungen", "Ordnerkennung (UIDVALIDITY) hat sich geändert", None
    vorher = None
    for _ in range(2):
        hd = hole_detail(c, uid)
        if not hd or sha(hd["roh"]) != soll_sha:
            return "uebersprungen", "Mail fehlt oder Inhalt weicht ab, nicht angefasst", None
        if not hd["flags_ok"]:
            return "fehler", "Server lieferte keine FLAGS oder uneindeutige FLAGS. Verschieben gesperrt.", None
        if b"\\deleted" in hd["flags"]:
            return "uebersprungen", "Als gelöscht markiert, bleibt liegen", None
        if ziel != "INBOX" and not rueckweg and b"\\flagged" in hd["flags"]:
            return "uebersprungen", "Als markiert (\\Flagged) geschützt, bleibt liegen", None
        if "CONDSTORE" in c.capabilities and hd["modseq"] is None:
            return "fehler", "CONDSTORE ohne MODSEQ. Verschieben gesperrt.", None
        stand = hd["modseq"], hd["flags"]
        if vorher is not None and vorher != stand:
            return "fehler", "Flags oder MODSEQ vor MOVE geändert. Original bleibt liegen.", None
        vorher = stand

    if (ziel not in (ZIEL, "INBOX") or ohne_echtheit) and not rueckweg:
        # Themenordner: Nur eine Mail, die sich jetzt lesen lässt. Der Verlauf kann aus einer Version stammen,
        # die nicht lesbare Mails noch nicht kennzeichnete.
        try:
            _mit_lesezeit(zerlege, hd["roh"])
        except Lesezeitgrenze as ex:
            return "fehler", f"{ex}. Original bleibt liegen.", None
        except Exception as ex:
            if verlauf is not None and isinstance(verlauf.get(h_key), dict):
                verlauf[h_key]["nicht_lesbar"] = True
            return "fehler", ("Mail nicht lesbar (" + (str(ex) if isinstance(ex, Eingabegrenze) else type(ex).__name__)
                              + "). Bleibt liegen, selbst in Mail ansehen."), None
    if _ist_aussortierziel(ziel) and not ohne_echtheit:
        try:
            echt = _inhalt_echtheit(*zerlege(hd["roh"]))
        except Eingabegrenze as ex:
            return "fehler", str(ex), None
        if echt["urteil"] != "ok" or IMMER_BEHALTEN.search(echt["originaldomain"]):
            return "fehler", "Schutzregel oder Echtheitsprüfung sperrt das Verschieben.", None
    ok_del, grund_del = _pruefe_keine_deleted(c, quelle)
    if not ok_del:
        return ("suchfehler" if grund_del.startswith(_SUCHFEHLER) else "uebersprungen"), grund_del, None
    try:
        uids_vorher = set(_uid_suche(c, f"Quellbestand vor MOVE in {quelle}", "ALL"))
    except LaufzeitAbgelaufen:
        raise
    except (Stopp, imaplib.IMAP4.error, OSError) as ex:
        return "suchfehler", f"{_SUCHFEHLER} Quellbestand vor MOVE in {quelle} nicht lesbar ({ex}). Nichts verschoben.", None
    if uid not in uids_vorher:
        return "uebersprungen", "Mail vor MOVE nicht mehr im Quellordner, nicht angefasst", None
    if ziel_val_soll is not None and status_uidvalidity(c, o, ziel) != ziel_val_soll:
        # Letzte Prüfung unmittelbar vor dem MOVE. Ein Restfenster bis zur Ausführung beim Server bleibt.
        raise ZielErsetzt(f"Zielordner „{ziel}“ wurde während des Laufs ersetzt. Nichts verschoben.")
    _pruefe_frist(c)
    with _ohne_frist(c):
        if vor_move is not None:
            vor_move(uids_vorher)
        _speichere_transfer(zustand, verlauf, h_key, phase="vor_move", sha256=soll_sha, **bindung)
        if status_info is not None:
            status_info["move_gesendet"] = True
        c.response("COPYUID")
        ok(c.uid("MOVE", str(uid), zitat(o[ziel][0])), "Verschieben nach " + ziel)
        antwort = c.untagged_responses.get("COPYUID")
        cu = _parse_copyuid(c)
        if not cu or cu[1] != uid:
            if antwort and antwort != [None]:
                # Der Server widerspricht sich. Anders als eine fehlende Antwort klärt das kein späterer Abgleich.
                _speichere_transfer(zustand, verlauf, h_key, copyuid_widerspruch=True)
            return "fehler", "COPYUID fehlt oder passt nicht. MOVE nicht wiederholen, beide Ordner prüfen.", None
        if ziel_val_soll is not None and cu[0] != ziel_val_soll:
            _speichere_transfer(zustand, verlauf, h_key, copyuid_widerspruch=True)
            return "fehler", (f"Zielordner „{ziel}“ wurde während des Laufs ersetzt (andere Kennung). "
                              "MOVE nicht wiederholen, beide Ordner prüfen."), None
        _speichere_transfer(zustand, verlauf, h_key, phase="move_bestaetigt", ziel_val=cu[0], ziel_uid=cu[2])
        status, grund, z_info = _bestaetige_move(
            c, o, quelle, ziel, soll_sha, cu[0], cu[2], zustand=zustand, verlauf=verlauf, h_key=h_key, quell_val=val,
            rueckweg=rueckweg,
        )
        if status in ("verschoben", "zurueckgelegt"):
            quell_fehler, fehlend = _pruefe_quellbestand_nach_move(c, o, quelle, val, uid, uids_vorher)
            if quell_fehler:
                alarm = {"ordner": quelle, "fehlende_uids": fehlend, "meldung": quell_fehler, "zeit_utc": jetzt()}
                if status_info is not None:
                    status_info["quellalarm"] = alarm
                grund = f"{grund}; {quell_fehler}" if grund else quell_fehler
        return status, grund, z_info


_NUR_GLEICH = "jetzt ein anderer Ordner als der bestätigte. Er sieht nur gleich aus, der Server speichert die Umlaute anders."


def _ziel_merken(z, val, server):
    """server: Name auf dem Server. Zwei Ordner können gleich aussehen und dieselbe Kennung haben."""
    alt = lade(z / "Zielordner.json", {})
    if (alt.get("name"), alt.get("uidvalidity"), alt.get("server")) == (ZIEL, val, server):
        return
    schreibe(z / "Zielordner.json", {"name": ZIEL, "uidvalidity": val, "server": server, "zeit_utc": jetzt()})


def _ziel_befund(z, val, server):
    """Warum verschieben am Zielordner stoppen würde, sonst None. val: heutige Kennung, None wenn er fehlt."""
    if val is None:
        return f"Der Zielordner „{ZIEL}“ fehlt."
    alt = lade(z / "Zielordner.json", {})
    if isinstance(alt, dict) and alt.get("name") == ZIEL and alt.get("uidvalidity") != val:
        return f"Die heutige Kennung von „{ZIEL}“ ist noch nicht bestätigt, der Ordner wurde ersetzt."
    if isinstance(alt, dict) and alt.get("name") == ZIEL and alt.get("server", server) != server:
        return f"„{ZIEL}“ ist {_NUR_GLEICH}"
    return None


def ziel_bestaetigen(c, o, z, *, merken=False):
    """Zielordner muss da sein und dieselbe Kennung (UIDVALIDITY) haben wie beim Einrichten.

    Im Betrieb wird nie ein Ordner angelegt. Ein umbenannter oder ersetzter Ordner stoppt, auch wenn ein anderer
    Ordner jetzt genauso aussieht. Bis Release 15 fehlt der Name auf dem Server, er wird dann nachgetragen.
    """
    pruefe_ziel(o)
    if ZIEL not in o:
        raise Stopp(f"Zielordner „{ZIEL}“ fehlt. Wurde er umbenannt oder gelöscht? Nichts verschoben. "
                    "Neu anlegen nur bewusst mit zielordner --anlegen.")
    val, server = oeffne(c, o, ZIEL), _servername(o, ZIEL)
    pfad = z / "Zielordner.json"
    alt = lade(pfad, {})
    gleich = isinstance(alt, dict) and alt.get("name") == ZIEL
    if gleich and alt.get("uidvalidity") != val and not merken:
        raise Stopp(f"Zielordner „{ZIEL}“ wurde ersetzt (andere Kennung als beim Einrichten). Nichts verschoben. "
                    "Ordner prüfen und mit zielordner bestätigen.")
    if gleich and alt.get("server", server) != server and not merken:
        raise Stopp(f"Zielordner „{ZIEL}“ ist {_NUR_GLEICH} Nichts verschoben. Der Nutzer prüft den Ordner, nach "
                    "seinem Ja mit zielordner bestätigen.")
    _ziel_merken(z, val, server)
    return o


def ziel_anlegen(c, o):
    pruefe_ziel(o)
    if ZIEL not in o:
        ok(c.create(zitat(utf7_schreiben(zielname_pruefen(ZIEL)))), f"Ordner {ZIEL} anlegen")
        o = ordnerliste(c)
        pruefe_ziel(o)
        if ZIEL not in o:
            raise Stopp(f"Ordner „{ZIEL}“ angelegt, aber nicht in der Ordnerliste. Nichts verschoben.")
    return o


# ---------- Einrichtung ----------
_EINRICHTUNG_SCHLUESSEL = ("konto", "name", "sortieren", "aussortieren", "zielordner", "themenordner",
                           "themenordner_erweitern", "immer_behalten", "ablageziel", "dropbox_ausschluss",
                           "icloud_ausschluss")


def _einstellungen_datei(z):
    pfad = z / "einstellungen.json"
    if pfad.is_symlink():
        raise Stopp("einstellungen.json darf kein Symlink sein.")
    if not pfad.is_file():
        return pfad, {}
    try:
        daten = json.loads(pfad.read_text(encoding="utf-8"))
    except ValueError:
        raise Stopp("einstellungen.json ist kein gültiges JSON.") from None
    if not isinstance(daten, dict):
        raise Stopp("einstellungen.json muss ein JSON-Objekt sein.")
    return pfad, daten


def _wirksame_einstellungen(datei):
    return {
        "konto": KONTO if KONTO != "name@example.invalid" else "",
        "name": NUTZER,
        "sortieren": SORTIEREN,
        "aussortieren": sorted(AUSSORTIEREN),
        "zielordner": ZIEL,
        "testordner": testordner(),
        "fruehere_zielordner": list(FRUEHERE_ZIEL),
        "themenordner": list(THEMENORDNER),
        "themenordner_erweitern": datei.get("themenordner_erweitern", "nein"),
        "immer_behalten": list(datei.get("immer_behalten", IMMER_BEHALTEN_STANDARD)),
        "ablageziel": ABLAGEZIEL,
        "dropbox_ausschluss": [list(x) for x in _DROPBOX.exclude],
        "icloud_ausschluss": [list(x) for x in _ICLOUD.exclude],
    }


def _offene_vorgaenge(z):
    # Eine Mail, die schon im Zielordner liegt, verschiebt niemand mehr. Sie hält den Wechsel nicht auf.
    verlauf = [v for v in lade(z / "Verlauf.json", {}).values() if isinstance(v, dict)
               and not (v.get("status") == "offen" and v.get("transfer") is None and isinstance(v.get("ordner"), str)
                        and unicodedata.normalize("NFC", v["ordner"]) == ZIEL)]
    return any(isinstance(v, dict) and (v.get("status") in ("offen", "in_arbeit", "unklar")
                                        or v.get("transfer") is not None)
               for v in (*verlauf, *_freigaben(z).values()))


def _einrichtung_fragen(move_nachweis):
    return [
        {"schluessel": "konto", "typ": "text", "pflicht": True,
         "frage": "Welche iCloud-Mailadresse soll ich verwenden? (Das App-Passwort kommt nie in den Chat.)"},
        {"schluessel": "name", "typ": "text", "standard": "Nutzer",
         "frage": "Wie soll ich dich in Meldungen nennen?"},
        {"schluessel": "sortieren", "typ": "auswahl", "optionen": list(SORTIER_MODI), "standard": "vorschlagen",
         "frage": "Darf ich Post aussortieren? aus: ich lese nur und berichte. vorschlagen: ich schlage vor, "
                  "verschoben wird nur, was du einzeln freigibst. automatisch: eindeutige Fälle verschiebe ich "
                  "im Lauf selbst, höchstens " + str(MAX_VERSCHIEBEN) + " pro Lauf. Gelöscht wird nie etwas."},
        {"schluessel": "aussortieren", "typ": "mehrfach", "optionen": sorted(AUSSORTIERBAR),
         "standard": sorted(WERBUNG), "nur_wenn": {"sortieren": ["vorschlagen", "automatisch"]},
         "frage": "Welche Arten darf ich aussortieren? Rechnungen, Verträge, Behördenpost, Fristen und "
                  "persönliche Mails sortiere ich nie aus."},
        {"schluessel": "zielordner", "typ": "text", "standard": ZIEL_STANDARD,
         "nur_wenn": {"sortieren": ["vorschlagen", "automatisch"]}, "aenderbar": True,
         "frage": "In welchen Ordner soll aussortierte Post? Gibt es ihn schon, übernehme ich ihn. Sonst lege "
                  "ich ihn nach deinem Ja an. Später änderbar. Bereits aussortierte Mails bleiben im "
                  "bisherigen Ordner" + ("; die Testmail ziehe ich nach deinem Ja mit um." if move_nachweis else ".")},
        {"schluessel": "themenordner", "typ": "liste", "standard": [],
         "nur_wenn": {"sortieren": ["vorschlagen", "automatisch"]}, "aenderbar": True,
         "frage": "In welche Themenordner darf ich behaltene Mails einsortieren? Den Ordner wähle ich je Mail nach "
                  "dem Inhalt, im Zweifel bleibt sie im Posteingang. Unterordner als Pfad, z. B. "
                  "Finanzen/Rechnungen. Fehlende Ordner und Unterordner lege ich beim ersten Gebrauch an. "
                  "Leer lassen, wenn behaltene Mails immer liegen bleiben sollen."},
        {"schluessel": "themenordner_erweitern", "typ": "auswahl", "optionen": ["nein", "ja"], "standard": "nein",
         "nur_wenn": {"sortieren": ["vorschlagen", "automatisch"]}, "aenderbar": True,
         "frage": "Darf ich selbst neue Haupt- und Unterordner in diese Liste aufnehmen, wenn kein vorhandener passt? "
                  f"Höchstens {MAX_THEMEN} insgesamt. Ich nenne dir jeden neuen. Entfernen, umbenennen oder löschen "
                  "werde ich keinen."},
        {"schluessel": "immer_behalten", "typ": "liste", "standard": list(IMMER_BEHALTEN_STANDARD),
         "frage": "Welche Absender sollen nie aussortiert werden? Teile der Absenderdomain, z. B. finanzamt "
                  "oder der Name deiner Bank."},
        {"schluessel": "ablageziel", "typ": "auswahl", "optionen": list(ABLAGEZIELE), "standard": "dropbox", "aenderbar": True,
         "frage": "Wo sollen Anhänge behaltener Mails archiviert werden? dropbox: über den Dropbox-Connector. icloud: in "
                  "iCloud Drive, dafür brauche ich selbst Zugriff auf diesen Ordner, etwa über deinen gekoppelten Mac. "
                  "Frühere Ablagen bleiben, wo sie sind."},
        {"schluessel": "dropbox_ausschluss", "typ": "pfadliste", "standard": [],
         "frage": "In welche Dropbox-Ordner dürfen nie Anhänge abgelegt werden? Jeder Pfad als Liste von "
                  "Ordnernamen, z. B. [\"archiv\", \"sicherungen\"]. Leer lassen, wenn du keine Dropbox nutzt."},
        {"schluessel": "icloud_ausschluss", "typ": "pfadliste", "standard": [], "nur_wenn": {"ablageziel": ["icloud"]},
         "aenderbar": True,
         "frage": "In welche Ordner in iCloud Drive dürfen nie Anhänge abgelegt werden? Jeder Pfad als Liste von "
                  "Ordnernamen ab der obersten Ebene. Die Dropbox-Liste gilt hier nicht."},
    ]


def cmd_einrichten(a, z):
    """Fragen ausgeben, wirksame Einstellungen zeigen oder Antworten prüfen und speichern. Ohne Anmeldung."""
    pfad, datei = _einstellungen_datei(z)
    move_nachweis = (z / "MoveNachweis.json").exists() or (z / "MoveNachweis.json").is_symlink()
    aktuell = _wirksame_einstellungen(datei)
    if a.fragen:
        fragen = _einrichtung_fragen(move_nachweis)
        for f in fragen:
            f["aktuell"] = aktuell[f["schluessel"]]
            if f["schluessel"] == "konto":
                vorschlag = _zugang_konto(z)
                if vorschlag:
                    f["standard"] = vorschlag
        print(json.dumps({"version": VERSION, "fragen": fragen}, ensure_ascii=False, indent=1))
        return 0
    if a.zeigen:
        print(json.dumps({**aktuell, "move_nachweis": move_nachweis,
                          "zielordner_aenderbar": not _offene_vorgaenge(z)}, ensure_ascii=False, indent=1))
        return 0
    quelle = Path(a.speichern)
    if quelle.is_symlink() or not quelle.is_file() or quelle.stat().st_size > 65536:
        raise Stopp("Antwortdatei fehlt oder ist zu groß.")
    try:
        neu = json.loads(quelle.read_text(encoding="utf-8"))
    except ValueError:
        raise Stopp("Antwortdatei ist kein gültiges JSON.") from None
    if not isinstance(neu, dict) or not neu:
        raise Stopp("Antwortdatei muss ein JSON-Objekt mit mindestens einer Antwort sein.")
    fremd = sorted(set(neu) - set(_EINRICHTUNG_SCHLUESSEL))
    if fremd:
        raise Stopp("Unbekannte Einstellung: " + ", ".join(fremd) + ".")
    if "konto" in neu and (not isinstance(neu["konto"], str)
                           or not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", neu["konto"].strip())):
        raise Stopp("konto muss eine Mailadresse sein.")
    if "name" in neu and (not isinstance(neu["name"], str) or not neu["name"].strip() or len(neu["name"]) > 60):
        raise Stopp("name muss ein kurzer Text sein.")
    if "dropbox_ausschluss" in neu:  # nur neue Angaben: Eine schon gespeicherte Liste darf den Betrieb nicht anhalten.
        _ausschluss_pruefen("dropbox_ausschluss", neu["dropbox_ausschluss"])
    vorher, zusammen = THEMENORDNER, {**datei, **neu}
    neues_ziel = zielname_pruefen(zusammen["zielordner"]) if "zielordner" in zusammen else ZIEL_STANDARD
    with sperre(z):
        if "umzug" in lade(z / "MoveNachweis.json", {}):
            raise Stopp("Umzug der Testmail nicht abgeschlossen. Erst zielordner --umziehen. Nichts gespeichert.")
        if neues_ziel != ZIEL:
            if _offene_vorgaenge(z):
                raise Stopp("Offene Vormerkungen, Freigaben oder Transfers. Erst abschließen, dann den "
                            "Zielordner ändern. Nichts gespeichert.")
            if move_nachweis:
                # Der Nachweis bleibt an den Ordner mit der Testmail gebunden. Kein neuer Test.
                zusammen["testordner"] = _nachweis_ordner(z)
            # Bereits aussortierte Mails bleiben im bisherigen Ordner, auch ohne lokalen Nachweis.
            frueher = [x for x in zusammen.get("fruehere_zielordner", []) if x != neues_ziel]
            if ZIEL not in frueher:
                frueher.append(ZIEL)
            zusammen["fruehere_zielordner"] = frueher[-20:]
        einstellungen_anwenden(zusammen)  # prüft alle Werte; bei Fehler wird nichts geschrieben
        schreibe(pfad, zusammen)
    print("Einstellungen gespeichert.")
    entfallen = [n for n in vorher if n not in THEMENORDNER]
    if entfallen:
        print("Hinweis: Nicht mehr in themenordner: " + ", ".join(f"„{n}“" for n in entfallen)
              + ". Die Ordner und ihre Mails bleiben im Postfach.")
    if move_nachweis and lade(z / "MoveNachweis.json", {}).get("phase") != "bestaetigt":
        print("Hinweis: Ein MOVE-Test ist nicht abgeschlossen. Weiter mit klaeren --anker.")
    elif move_nachweis and zusammen.get("testordner") and zusammen["testordner"] != ZIEL:
        print(f"Hinweis: Die Testmail liegt noch in „{zusammen['testordner']}“. Diesen Ordner nicht löschen. "
              "Mit zielordner --umziehen nehme ich sie in den neuen Zielordner mit.")
    print(json.dumps(_wirksame_einstellungen(zusammen), ensure_ascii=False, indent=1))
    if ABLAGEZIEL == "icloud" and not _ICLOUD.exclude:
        print("Hinweis: icloud_ausschluss ist leer, in iCloud Drive ist kein Ordner gesperrt. Die Dropbox-Liste gilt dort nicht.")
    if not zusammen.get("konto") and not os.environ.get("ICLOUD_KONTO"):
        print("Hinweis: Konto fehlt noch.")
    return 0


def _testmail_orte(c, o, namen, digest):
    """Nur lesend: je Ordner (UIDVALIDITY, UIDs mit genau dem Inhalt der Testmail)."""
    funde = {}
    for name in namen:
        if name not in o:
            funde[name] = None
            continue
        val = oeffne(c, o, name)
        treffer = []
        # Der Suchindex kann nachhinken: zusätzlich alle Köpfe des Ordners prüfen.
        kandidaten = set(_uid_suche(c, "Testmail suchen", "FROM", zitat(_TESTMAIL_MERKMALE[0][1])))
        kandidaten |= set(_testmail_kopf_treffer(c, _uid_suche(c, "Ordnerbestand", "ALL"), "Nichts geändert."))
        for uid in sorted(kandidaten):
            hd = hole_detail(c, uid)
            if hd and sha(hd["roh"]) == digest:
                if not hd["flags_ok"] or b"\\deleted" in hd["flags"]:
                    raise Stopp(f"Testmail in „{name}“ ist zum Löschen markiert oder ihre Flags sind unklar. "
                                "Ordner prüfen. Nichts geändert.")
                _teststand(c, hd)
                treffer.append(uid)
        funde[name] = (val, treffer)
    return funde


def _umzug_abschliessen(z, pfad, d, neue_uid, bewegt=True):
    """Reihenfolge: Nachweis (verschoben), Einstellungen, Nachweis (fertig). Jeder Schritt ist wiederholbar."""
    global TESTORDNER
    u = d["umzug"]
    u.update(phase="verschoben", neue_uid=neue_uid)
    schreibe(pfad, d)
    pfad_e, datei = _einstellungen_datei(z)
    if datei.get("zielordner", ZIEL_STANDARD) != u["nach"]:
        raise Stopp("Zielordner wurde während des Umzugs geändert. Einstellungen prüfen.")
    if "testordner" in datei:
        del datei["testordner"]
        schreibe(pfad_e, datei)
    TESTORDNER = None
    d.update(bindung=u["neue_bindung"], standort={"ordner_val": u["nach_val"], "uid": neue_uid})
    d["umzuege"] = (d.get("umzuege", []) + [{"von": u["von"], "nach": u["nach"], "zeit_utc": jetzt()}])[-5:]
    del d["umzug"]
    schreibe(pfad, d)
    if not bewegt:
        print(f"MOVE-Nachweis an der Testmail in „{u['nach']}“ neu verankert. Keine Mail bewegt.")
    else:
        print(f"Testmail nach „{u['nach']}“ umgezogen. Der MOVE-Nachweis gilt weiter. "
              f"„{u['von']}“ wird für die Testmail nicht mehr gebraucht.")


def _testordner_verloren(c, o, d):
    """Den Ordner mit der Testmail gibt es nicht mehr, oder er wurde durch einen anderen gleichen Namens ersetzt."""
    t = testordner()
    return t not in o or b"\\noselect" in o[t][1] or oeffne(c, o, t) != _standort(d)["ordner_val"]


def _testmail_wiederfinden(c, o, z, pfad, d, digest):
    """Testordner verschwunden: Testmail lesend in allen Ordnern suchen. Liegt sie genau einmal vor, und zwar im
    Zielordner, gilt der Nachweis dort weiter. Bewegt nie eine Mail."""
    if ZIEL not in o:
        raise Stopp(f"Zielordner „{ZIEL}“ fehlt. Erst zielordner --anlegen oder einen vorhandenen Ordner einstellen.")
    betreff = _TESTMAIL_MERKMALE[1][1].decode()
    namen = [n for n in sorted(o, key=str.casefold) if not o[n][1] & {b"\\noselect", b"\\nonexistent"}]
    orte = {n: ort for n, ort in _testmail_orte(c, o, namen, digest).items() if ort[1]}
    if not orte:
        raise Stopp(f"„{testordner()}“ mit der Testmail ist verschwunden, und sie liegt in keinem anderen Ordner. "
                    "Nichts geändert. Nur nach dem Ja des Nutzers: move-test --ersetzen --ausfuehren. "
                    "Lehnt der ab, weiter mit klaeren --anker.")
    if sum(len(u) for _, u in orte.values()) > 1:
        raise Stopp("Testmail nicht eindeutig, sie liegt mehrfach vor: " + ", ".join(f"„{n}“" for n in orte)
                    + ". Nichts geändert. Weiter mit klaeren --anker.")
    (name, (val, (uid,))), = orte.items()
    if name != ZIEL:
        raise Stopp(f"Die Testmail (Betreff „{betreff}“) liegt jetzt in „{name}“. Nichts geändert. Der Nutzer legt "
                    f"sie in „{ZIEL}“, danach denselben Befehl wiederholen.")
    st = _standort(d)
    print(f"Testmail in „{ZIEL}“ wiedergefunden. Keine Mail bewegt.")
    d["umzug"] = {"phase": "vor_move", "von": testordner(), "nach": ZIEL, "von_val": st["ordner_val"], "nach_val": val,
                  "uid": st["uid"], "neue_bindung": _bindung(c, ZIEL), "zeit_utc": jetzt()}
    _umzug_abschliessen(z, pfad, d, uid)


def _testmail_umziehen(c, o, z):
    pfad = z / "MoveNachweis.json"
    d = _move_protokoll(c, umzug=True)
    if d is None or d.get("phase") != "bestaetigt":
        raise Stopp("Kein bestätigter MOVE-Nachweis. Nichts umzuziehen.")
    digest = d.get("server_sha256", d["sha256"])
    u = d.get("umzug")
    if u is not None:
        # Wiederaufnahme: zuerst nur lesend feststellen, wo die Testmail liegt.
        if u["phase"] == "verschoben":
            # Auch hier zuerst lesend bestätigen, dass die Testmail an der gemerkten Stelle liegt.
            funde = _testmail_orte(c, o, (u["von"], u["nach"]), digest)
            von, nach = funde[u["von"]], funde[u["nach"]]
            if nach != (u["nach_val"], [u["neue_uid"]]) or (u["von"] != u["nach"] and von is not None and von[1]):
                raise Stopp("Testmail nach abgebrochenem Umzug nicht an der erwarteten Stelle. "
                            "Ordner prüfen. Nichts geändert.")
            return _umzug_abschliessen(z, pfad, d, u["neue_uid"])
        funde = _testmail_orte(c, o, (u["von"], u["nach"]), digest)
        von, nach = funde[u["von"]], funde[u["nach"]]
        if von == (u["von_val"], [u["uid"]]) and nach == (u["nach_val"], []):
            del d["umzug"]
            schreibe(pfad, d)
            print(f"Der Umzug hat nicht stattgefunden. Die Testmail liegt weiter in „{u['von']}“. Nichts geändert.")
            return
        if von == (u["von_val"], []) and nach is not None and nach[0] == u["nach_val"] and len(nach[1]) == 1:
            return _umzug_abschliessen(z, pfad, d, nach[1][0])
        raise Stopp("Testmail nach abgebrochenem Umzug nicht eindeutig. Beide Ordner prüfen. Nichts verschoben.")
    alt, neu = testordner(), ZIEL
    if _testordner_verloren(c, o, d):
        if _offene_vorgaenge(z):
            raise Stopp("Offene Vormerkungen, Freigaben oder Transfers. Erst abschließen. Nichts geändert.")
        return _testmail_wiederfinden(c, o, z, pfad, d, digest)
    if alt == neu:
        ziel_bestaetigen(c, o, z, merken=True)
        befund = _anker_stelle(c, o, d)
        if befund:
            raise Stopp(f"{befund} Keine Mail bewegt, der Zielordner ist bestätigt. Weiter mit klaeren --anker.")
        print(f"Die Testmail liegt bereits im Zielordner „{neu}“. Nichts zu tun.")
        return
    if _offene_vorgaenge(z):
        raise Stopp("Offene Vormerkungen, Freigaben oder Transfers. Erst abschließen. Nichts verschoben.")
    pruefe_ordner(o, alt)
    if neu not in o:
        raise Stopp(f"Zielordner „{neu}“ fehlt. Erst zielordner --anlegen.")
    st = _standort(d)
    von_val = oeffne(c, o, alt, schreiben=True)
    if von_val != st["ordner_val"]:
        raise Stopp(f"Kennung von „{alt}“ geändert. Nachweis und Ordner prüfen. Nichts verschoben.")
    ok_del, grund = _pruefe_keine_deleted(c, alt)
    if not ok_del:
        raise Stopp(grund)
    # Nur lesend: genau eine Testmail an der gemerkten Stelle, keine Kopie im neuen Zielordner.
    funde = _testmail_orte(c, o, (alt, neu), digest)
    if funde[alt] != (von_val, [st["uid"]]) or funde[neu] is None or funde[neu][1]:
        raise Stopp(f"Testmail nicht eindeutig: Sie muss genau einmal in „{alt}“ liegen und darf in „{neu}“ "
                    "noch nicht vorkommen. Beide Ordner prüfen. Nichts verschoben.")
    von_val = oeffne(c, o, alt, schreiben=True)
    if von_val != st["ordner_val"]:
        raise Stopp(f"Kennung von „{alt}“ geändert. Nichts verschoben.")
    nach_val = oeffne(c, o, neu)
    if nach_val != funde[neu][0]:
        raise Stopp(f"Kennung von „{neu}“ geändert. Nichts verschoben.")
    u = {"phase": "vor_move", "von": alt, "nach": neu, "von_val": von_val, "nach_val": nach_val,
         "uid": st["uid"], "neue_bindung": _bindung(c, neu), "zeit_utc": jetzt()}

    def beginnen():
        # Vor dem Senden dauerhaft vermerken. Ein unklarer MOVE wird nie blind wiederholt.
        d["umzug"] = u
        schreibe(pfad, d)

    cu, _ = _test_schritt(c, o, alt, neu, st["uid"], von_val, nach_val, digest, vor_move=beginnen)
    _umzug_abschliessen(z, pfad, d, cu[2])


# ---------- Anker: Testmail und MOVE-Nachweis prüfen und wiederherstellen ----------
def _anker_stelle(c, o, d):
    """Liegt die Testmail an der gemerkten Stelle? None oder ein Satz. Liest genau eine Mail."""
    t, st = testordner(), _standort(d)
    if t not in o or b"\\noselect" in o[t][1]:
        return f"Der Ordner „{t}“ mit der Testmail fehlt."
    if oeffne(c, o, t) != st["ordner_val"]:
        return f"„{t}“ hat eine andere Kennung als beim MOVE-Test."
    try:
        hd = hole_detail(c, st["uid"])
    except MailUnlesbar:
        return f"Die Testmail in „{t}“ ist derzeit nicht lesbar."
    if hd is None:
        return f"Die Testmail liegt nicht mehr an der gemerkten Stelle in „{t}“."
    if sha(hd["roh"]) != d.get("server_sha256", d["sha256"]):
        return f"An der gemerkten Stelle in „{t}“ liegt eine andere Mail."
    if not hd["flags_ok"] or hd["flags"] & {b"\\flagged", b"\\deleted"}:
        return f"Die Testmail in „{t}“ ist mit Fahne oder zum Löschen markiert."
    return None


def _anker_zeile(c, o, move_stopp):
    """Eine Zeile für verbindung. Prüft nur die gemerkte Stelle, weitere Kopien findet klaeren --anker."""
    if move_stopp is not None:
        return "MOVE-Anker: GESPERRT, kein Verschieben. Weiter mit klaeren --anker."
    d = _move_protokoll(c)
    if d is None:
        return "MOVE-Anker: " + ("nicht nötig, der Server meldet MOVE." if "MOVE" in c.capabilities else "kein Nachweis.")
    befund = _anker_stelle(c, o, d)
    if befund:
        return f"MOVE-Anker: WARNUNG. {befund} Der Nachweis gilt noch und sperrt das Verschieben nicht. Weiter mit klaeren --anker."
    return f"MOVE-Anker: in Ordnung, Testmail an der gemerkten Stelle in „{testordner()}“."


def _papierkorb(o):
    """Papierkorb samt Unterordnern, nie die INBOX. Leer, wenn er nicht erkennbar ist, dann zählt jede Kopie."""
    wurzeln = [n for n in o if b"\\trash" in o[n][1]] or [n for n in o if n == "Deleted Messages"]
    return frozenset(n for n in o for w in wurzeln
                     # Verglichen wird der Name auf der Leitung. Ein gleich aussehender Ordner ist nicht der Papierkorb.
                     if o.leitung[n][:len(o.leitung[w])] == o.leitung[w] and "INBOX" not in (n, w))


def _anker_kandidaten(c, o, name):
    """(UIDVALIDITY, UIDs mit den Merkmalen der Testmail, Bestand vollständig gelesen)."""
    for _ in range(2):  # Neue Post während des Lesens ändert den Bestand. Dann einmal neu lesen.
        val = oeffne(c, o, name)
        # Der Suchindex kann nachhinken: zusätzlich alle Köpfe des Ordners prüfen.
        kandidaten = set(_uid_suche(c, "Testmail suchen", "FROM", zitat(_TESTMAIL_MERKMALE[0][1])))
        liste = _uid_suche(c, "Ordnerbestand", "ALL")
        voll = c.untagged_responses.get("EXISTS") == [str(len(liste)).encode()]
        if voll:
            break
    return val, sorted(kandidaten | set(_testmail_kopf_treffer(c, liste, "Nichts geändert."))), voll


def _testmail_suchen(c, o, passt, geprueft):
    """Nur lesend: (Funde, Unklares) aus allen Ordnern. geprueft wächst mit jedem fertigen Ordner.

    art: nachweis (die Testmail des Nachweises), andere (eigene Testmail aus einem anderen Test),
    aehnlich (keine Testmail) oder unklar (nicht lesbar oder ohne Flags, darf nie als ähnlich gelten)."""
    korb, funde, unklar = _papierkorb(o), [], []
    for name in sorted(o, key=str.casefold):
        if o[name][1] & {b"\\noselect", b"\\nonexistent"}:
            continue
        _pruefe_frist(c)
        try:
            val, kandidaten, voll = _anker_kandidaten(c, o, name)
        except LaufzeitAbgelaufen:
            raise
        except Stopp as ex:
            if name not in korb:
                unklar.append(f"„{name}“ ließ sich nicht vollständig lesen: {ex}")
            continue
        if not voll and name not in korb:
            unklar.append(f"Der Bestand von „{name}“ ließ sich nicht vollständig lesen.")
        for uid in kandidaten:
            try:
                hd = hole_detail(c, uid)
            except MailUnlesbar:
                hd = {"roh": b"", "flags": set(), "flags_ok": False}
            if hd is None:
                continue
            vorlage = _testmail_vorlage(hd["roh"])
            art = ("unklar" if not hd["roh"] else "nachweis" if passt(hd["roh"]) else
                   "andere" if vorlage is not None else "aehnlich")
            if art in ("nachweis", "andere") and not hd["flags_ok"]:
                art = "unklar"
            if art == "unklar" and name not in korb:
                unklar.append(f"UID {uid} in „{name}“ ließ sich nicht vollständig lesen.")
            funde.append({"ordner": name, "val": val, "uid": uid, "sha256": sha(hd["roh"]), "art": art,
                          "vorlage": sha(vorlage) if vorlage is not None else None,
                          "markiert": bool(hd["flags"] & {b"\\flagged", b"\\deleted"}), "papierkorb": name in korb})
        geprueft.append(name)
    return funde, unklar


def _anker_passt(d):
    """Erkennt die Testmail eines Nachweises. Vor dem ersten MOVE darf der Server ein CRLF angehängt haben."""
    if d is None:
        return lambda roh: False
    fest = d.get("server_sha256") or (d["sha256"] if d.get("phase") == "bestaetigt" else None)

    def passt(roh):
        if fest:
            return sha(roh) == fest
        return sha(roh) == d["sha256"] or (roh.endswith(b"\r\n") and sha(roh[:-2]) == d["sha256"])
    return passt


# So lange kann der Server eine Testmail noch ablegen, deren APPEND keine Antwort mehr bekam.
APPEND_NACHLAUF = dt.timedelta(hours=1)


def _append_ausstehend(d):
    """Zeitpunkt, ab dem ein unbeantwortetes APPEND als verloren gilt. None, wenn keines mehr aussteht.

    Eine zurückgestellte Uhr hebt die Wartezeit nicht auf. Mehr als einen Tag wartet das Programm deshalb aber nie."""
    if d["phase"] != "vor_append":
        return None
    try:
        ab = dt.datetime.fromisoformat(d["zeit_utc"])
        alter = dt.datetime.now(dt.timezone.utc) - ab
    except (KeyError, TypeError, ValueError):
        return None
    return ab + APPEND_NACHLAUF if -dt.timedelta(days=1) <= alter < APPEND_NACHLAUF else None


def _ziel_handgriff(val):
    """Zustand und Handgriff, wenn nur der Zielordner das Verschieben sperrt."""
    if val is None:
        return {"zustand": "Ziel fehlt", "handgriff": "Nach dem Ja des Nutzers zielordner --anlegen, dann klaeren --anker "
                                                      "wiederholen."}
    return {"zustand": "Ziel nicht bestätigt",
            "handgriff": f"Der Nutzer prüft, ob „{ZIEL}“ der richtige Ordner ist. Nach seinem Ja: zielordner."}


def _gesperrte_quellen(c, o):
    """Quellordner, aus denen wegen \\Deleted oder einer gescheiterten Prüfung nichts bewegt wird."""
    gesperrt = []
    for name in dict.fromkeys(("INBOX", finde_ordner(o, "Junk", b"\\junk"))):
        if name in o and b"\\noselect" not in o[name][1]:
            oeffne(c, o, name)
            if not _pruefe_keine_deleted(c, name)[0]:
                gesperrt.append(name)
    return gesperrt


def _anker_lage(c, o, z, geprueft):
    """Nur lesend: genau ein Zustand, der nächste Handgriff und, wenn möglich, der Weg für anker-erneuern.

    verankern: Testmail liegt schon im Zielordner, nur der Nachweis wird umgeschrieben.
    wiederholen: Hin- und Rückweg mit der vorhandenen Testmail.
    neu: Außerhalb des Papierkorbs gibt es keine Testmail mehr. Eine neue wird angelegt."""
    global TESTORDNER
    d = bekannt = _move_protokoll(c, umzug=True, abgebrochen=True)
    lage = {"zustand": "", "handgriff": "", "weg": None, "funde": [], "hinweise": [], "fund": None,
            "bekannt": None, "nachweis": d, "verschieben": False, "ausser": []}
    if d is None:
        if "MOVE" in c.capabilities:
            pruefe_ziel(o)
            lage["ziel_val"] = oeffne(c, o, ZIEL) if ZIEL in o else None
            befund = _ziel_befund(z, lage["ziel_val"], _servername(o, ZIEL))
            if befund:
                lage["hinweise"] += ["Einen Anker braucht es nicht, der Server meldet MOVE.", befund]
                lage.update(_ziel_handgriff(lage["ziel_val"]))
            else:
                lage.update(zustand="nicht nötig", handgriff="Keiner. Der Server meldet MOVE.", verschieben=True,
                            ausser=_gesperrte_quellen(c, o))
            return lage
        bekannt = _sicherung_lesen(z)
    warten = None if d is None or _append_nie_gesendet(c, d) else _append_ausstehend(d)
    if d is not None and d.get("umzug") is None and d["bindung"] != c.move_bindung:
        TESTORDNER = None  # Der neue Test gilt schon dem Zielordner, nur die Einstellung wurde nicht mehr entfernt.
        c.move_bindung = d["bindung"]
    lage["bekannt"] = bekannt
    umzug = d is not None and d.get("umzug") is not None
    fest = d is not None and d["phase"] == "bestaetigt" and not umzug
    t = testordner()
    pruefe_ziel(o)
    _pruefe_testpaar(o, ZIEL)
    lage["inbox_val"] = oeffne(c, o, "INBOX")
    lage["ziel_val"] = oeffne(c, o, ZIEL) if ZIEL in o else None
    inbox_ok = fest and d["inbox_val"] == lage["inbox_val"]
    ort_ok = fest and not _testordner_verloren(c, o, d)
    if ort_ok:
        try:
            pruefe_ordner(o, t)  # Genau daran würden verschieben und zielordner --umziehen stoppen.
        except Stopp:
            ort_ok = False
            lage["hinweise"].append(f"„{t}“ aus dem Nachweis ist jetzt ein Systemordner." if o[t][1] & _SYSTEMMERKMALE else
                                    f"„{t}“ aus dem Nachweis gibt es jetzt mehrfach, nur verschieden geschrieben. Deshalb ist "
                                    "er für das Programm gesperrt.")
    ziel_befund = _ziel_befund(z, lage["ziel_val"], _servername(o, ZIEL))
    lage["verschieben"] = inbox_ok and ort_ok and ziel_befund is None
    if d is None:
        lage["hinweise"].append("Es gibt keinen MOVE-Nachweis." if bekannt is None else
                                "Eine frühere Erneuerung wurde abgebrochen, der alte Nachweis ist aufgehoben.")
    elif umzug:
        lage["hinweise"].append("Ein Umzug der Testmail wurde abgebrochen.")
    elif not fest:
        lage["hinweise"].append(f"Der MOVE-Test wurde abgebrochen (Phase {d['phase']}).")
    else:
        if t not in o:
            lage["hinweise"].append(f"Der Ordner „{t}“ aus dem Nachweis fehlt.")
        elif not ort_ok and not lage["hinweise"]:
            lage["hinweise"].append(f"„{t}“ hat eine andere Kennung als beim MOVE-Test.")
        if not inbox_ok:
            lage["hinweise"].append("Der Posteingang hat eine andere Kennung als beim MOVE-Test.")
    if ziel_befund:
        lage["hinweise"].append(ziel_befund)
    funde, unklar = _testmail_suchen(c, o, _anker_passt(bekannt), geprueft)
    lage["funde"] = funde
    lage["hinweise"] += unklar
    echt = [f for f in funde if f["art"] in ("nachweis", "andere") and not f["papierkorb"]]
    fremd = [f for f in funde if f["art"] == "aehnlich" and not f["papierkorb"]]
    if any(f["art"] == "nachweis" for f in funde):
        warten = None
    if len(echt) > 1:
        lage.update(zustand="mehrfach", handgriff=f"Der Nutzer lässt genau eine Testmail in „{ZIEL}“, gleich welche, und "
                                                  "legt die übrigen in den Papierkorb. Dann klaeren --anker wiederholen.")
    elif unklar:
        lage.update(zustand="nicht bestimmt", handgriff="klaeren --anker später wiederholen. Bleibt es dabei, dem Nutzer "
                                                        "Ordner und UID nennen. Bis dahin keine Testmail bewegen oder löschen.")
    elif warten is not None:
        minuten = int((warten - dt.datetime.now(dt.timezone.utc)) / dt.timedelta(minutes=1)) + 1
        ab = (warten + dt.timedelta(minutes=1)).astimezone(BERLIN)
        lage.update(zustand="Test abgebrochen",
                    handgriff=f"Der Server kann die letzte Testmail noch ablegen. Frühestens um {ab:%H:%M} Uhr, in etwa "
                              f"{minuten} Minuten, klaeren --anker wiederholen.")
        if minuten > APPEND_NACHLAUF / dt.timedelta(minutes=1) + 1:
            lage["hinweise"].append("Die Uhr dieses Rechners geht nach oder wurde zurückgestellt. Bitte prüfen.")
    elif not echt:
        lage.update(zustand="fehlt" if bekannt is not None else "kein Nachweis")
        if fremd:
            lage["handgriff"] = ("Außerhalb des Papierkorbs liegt eine Mail, die wie eine Testmail aussieht (siehe Fundorte). "
                                 "Solange sie dort liegt, entsteht keine neue. Dem Nutzer zeigen: Braucht er sie nicht, "
                                 "legt er sie in den Papierkorb.")
        else:
            lage["weg"] = "neu"
    else:
        f = lage["fund"] = echt[0]
        eigene = f["art"] == "nachweis"
        if f["markiert"]:
            lage.update(zustand="markiert", handgriff=f"Der Nutzer entfernt in „{f['ordner']}“ die Fahne oder "
                                                      "Löschmarkierung der Testmail.")
        elif eigene and inbox_ok and ort_ok and (f["ordner"], f["uid"]) == (t, _standort(d)["uid"]):
            if ziel_befund:
                lage.update(_ziel_handgriff(lage["ziel_val"]))
            else:
                lage.update(zustand="eindeutig", handgriff="Keiner." if t == ZIEL else
                            f"Keiner. Die Testmail liegt noch in „{t}“, zielordner --umziehen nimmt sie nach „{ZIEL}“ mit.")
        elif f["ordner"] != ZIEL:
            lage.update(zustand="falscher Ordner",
                        handgriff=f"Der Nutzer legt die Testmail (Betreff „{_TESTMAIL_MERKMALE[1][1].decode()} …“) aus "
                                  f"„{f['ordner']}“ in „{ZIEL}“. Dann klaeren --anker wiederholen.")
        else:
            lage["weg"] = "verankern" if inbox_ok and eigene else "wiederholen"
            lage["zustand"] = ("kein Nachweis" if bekannt is None else "Umzug abgebrochen" if umzug else
                               "Test abgebrochen" if not fest else "andere Testmail" if not eigene else
                               "Ordner fehlt" if t not in o and inbox_ok else
                               "neue Stelle" if inbox_ok and ort_ok else "Kennung gewechselt")
    if lage["ziel_val"] is None and lage["zustand"] not in ("Ziel fehlt", "nicht bestimmt"):
        lage.update(weg=None, handgriff=f"Der Zielordner „{ZIEL}“ fehlt. Zuerst nach dem Ja des Nutzers zielordner --anlegen "
                                        "oder einen vorhandenen Ordner einstellen. Dann klaeren --anker wiederholen.")
    if lage["weg"] in ("wiederholen", "neu"):
        for name in (ZIEL, "INBOX"):
            oeffne(c, o, name)
            sicher, grund = _pruefe_keine_deleted(c, name)
            if not sicher:
                lage.update(weg=None, handgriff=grund + " Der Nutzer klärt das in Mail.")
                break
    if lage["weg"]:
        lage["handgriff"] = "anker-erneuern zeigt den Plan und eine Freigabe-ID. Ausführen nur nach dem Ja des Nutzers."
    if umzug:
        lage["handgriff"] = "Zuerst zielordner --umziehen wiederholen. Nur wenn das stoppt: " + lage["handgriff"]
    if lage["verschieben"]:
        lage["ausser"] = _gesperrte_quellen(c, o)
    if lage["zustand"] == "eindeutig" and (oeffne(c, o, "INBOX") != d["inbox_val"] or _anker_stelle(c, o, d)):
        # Die Suche dauert bei großen Postfächern. Was sich dabei geändert hat, darf keine Entwarnung geben.
        lage.update(zustand="nicht bestimmt", verschieben=False, handgriff="Das Postfach hat sich während der Prüfung "
                    "geändert. klaeren --anker wiederholen.")
    return lage


_ANKER_ARTEN = {"nachweis": "Testmail", "andere": "Testmail aus einem anderen Test",
                "aehnlich": "ähnliche Mail, keine Testmail", "unklar": "nicht vollständig lesbar, Art unbekannt"}


def _anker_zeigen(lage):
    print(f"Anker: {lage['zustand']}")
    for h in lage["hinweise"]:
        print(f"  {h}")
    for f in lage["funde"]:
        print(f"  {f['ordner']} | UID {f['uid']} | {_ANKER_ARTEN[f['art']]}" + (" | markiert" if f["markiert"] else "")
              + (" | im Papierkorb, zählt nicht" if f["papierkorb"] else ""))
    print("Verschieben: " + ("gesperrt." if not lage["verschieben"] else "läuft weiter." if not lage["ausser"] else
          "läuft weiter, aber nicht aus " + " und ".join(f"„{n}“" for n in lage["ausser"])
          + ". Dort sind Mails als gelöscht markiert, oder die Prüfung darauf ist gescheitert."))
    print(f"Nächster Handgriff: {lage['handgriff']}")


def _anker_klaeren(z):
    """klaeren --anker: liest nur und schreibt weder ins Postfach noch in den Nachweis."""
    geprueft = []
    with sperre(z):
        try:
            with sitzung(z) as c:
                lage = _anker_lage(c, ordnerliste(c), z, geprueft)
        except LaufzeitAbgelaufen:
            print(f"Anker: nicht bestimmt. Gesamtfrist nach {len(geprueft)} Ordnern erreicht. Nichts geändert.\n"
                  "Nächster Handgriff: klaeren --anker später wiederholen.")
            return 1
        if _bewegung_ungeklaert(z):
            lage["hinweise"].append("Eine frühere Bewegung ist ungeklärt.")
            lage["handgriff"] = "Zuerst klaeren." + ("" if lage["handgriff"] == "Keiner." else f" Danach: {lage['handgriff']}")
            verlauf = lade(z / "Verlauf.json", {})
            if _offene_mailfreigabe(z) or _begonnen(verlauf, "behalten") or _umraeumung_offen(verlauf):
                lage["verschieben"] = False
    _anker_zeigen(lage)
    print("Nur gelesen, nichts geändert.")
    return 0 if lage["zustand"] in ("eindeutig", "nicht nötig") else 1


_ANKER_PLAN = {
    "verankern": "Der Nachweis wird auf die Testmail in „{ziel}“ umgeschrieben. Im Postfach ändert sich nichts.",
    "wiederholen": "Die vorhandene Testmail wandert aus „{ziel}“ in den Posteingang und zurück. Keine neue Mail.",
    "neu": "Eine neue Testmail entsteht in „{ziel}“, wandert in den Posteingang und zurück und bleibt dann in „{ziel}“.",
}


def cmd_anker_erneuern(a, z):
    """MOVE-Nachweis nach einer Freigabe wiederherstellen. Bewegt höchstens die Testmail und löscht nichts."""
    global TESTORDNER
    if a.ausfuehren and not a.freigabe:
        raise Stopp("Für --ausfuehren ist die Freigabe-ID aus anker-erneuern nötig. Nichts geändert.")
    with sperre(z):
        if _bewegung_ungeklaert(z):
            raise Stopp("Eine frühere Bewegung ist ungeklärt. Erst klaeren ausführen. Nichts geändert.")
        with sitzung(z, frist=not a.ausfuehren) as c:
            if not c.move_endpoint_ok:
                raise Stopp("Unerwarteter Server. Nichts geändert.")
            o = ordnerliste(c)
            lage = _anker_lage(c, o, z, [])
            _anker_zeigen(lage)
            weg, fund, d = lage["weg"], lage["fund"], lage["nachweis"]
            if weg is None:
                print("Nichts geändert.")
                return 0 if lage["zustand"] in ("eindeutig", "nicht nötig") else 1
            if weg != "verankern":
                _sicherung_lesen(z)  # Eine unlesbare Sicherung stoppt vor dem Plan, nicht erst nach verbrauchter Freigabe.
            uid, zv, iv = fund["uid"] if fund else 0, lage["ziel_val"], lage["inbox_val"]
            stand = sha(json.dumps([weg, ZIEL, _servername(o, ZIEL), zv, iv, testordner(), d and d["phase"],
                                    lage["bekannt"] and lage["bekannt"]["sha256"],
                                    [[f["ordner"], f["val"], f["uid"], f["sha256"]] for f in lage["funde"]
                                     if not f["papierkorb"]]]).encode())
            plan = _ANKER_PLAN[weg].format(ziel=ZIEL)
            if not a.ausfuehren:
                reg = lade(z / "Freigaben.json", {})
                alte = [k for k, f in reg.items() if (f.get("konto"), f.get("aktion")) == (KONTO, "anker-erneuern")]
                if alte:
                    schreibe(z / "Freigaben.json", {k: f for k, f in reg.items() if k not in alte})
                fid = _erstelle_freigabe(z, "anker-erneuern", ZIEL, zv, uid, stand, weg)
                print(f"Plan: {plan}\nProbelauf, nichts geändert. Freigabe-ID: {fid}\n"
                      "Nach dem Ja des Nutzers: anker-erneuern --ausfuehren --freigabe ID")
                return 0
            _pruefe_freigabe(z, a.freigabe, "anker-erneuern", ZIEL, zv, uid, stand, weg)
            pfad = z / "MoveNachweis.json"

            def beginnen():
                # Der Zielordner wird vor dem Nachweis bestätigt. Bricht es danach ab, ist der Nachweis noch offen
                # und klaeren --anker führt weiter. Umgekehrt bliebe verschieben trotz gutem Nachweis gesperrt.
                _verbrauche_freigabe(z, a.freigabe)
                _ziel_merken(z, zv, _servername(o, ZIEL))

            if weg == "verankern":
                _test_quelle(c, o, ZIEL, uid, zv, fund["sha256"], schreiben=False)
                if status_uidvalidity(c, o, "INBOX") != iv or status_uidvalidity(c, o, ZIEL) != zv:
                    raise Stopp("Posteingang oder Zielordner wurde gerade ersetzt. Nichts geändert. "
                                "klaeren --anker wiederholen.")
                beginnen()
                st = _standort(d)
                d["umzug"] = {"phase": "vor_move", "von": testordner(), "nach": ZIEL, "von_val": st["ordner_val"],
                              "nach_val": zv, "uid": st["uid"], "neue_bindung": _bindung(c, ZIEL), "zeit_utc": jetzt()}
                _umzug_abschliessen(z, pfad, d, uid, bewegt=False)
                c.move_bindung = _bindung(c, ZIEL)
            else:
                TESTORDNER = None  # Getestet wird im Zielordner. Gespeichert wird das erst nach dem neuen Nachweis.
                c.move_bindung = _bindung(c, ZIEL)

                def sichern():
                    beginnen()
                    _nachweis_sichern(z, d)

                if weg == "neu":
                    neu = _neue_testmail(c, o, z, pfad, iv, zv, sichern, _papierkorb(o))
                else:
                    neu = {"format": 1, "bindung": c.move_bindung, "zeit_utc": jetzt(),
                           "sha256": fund["vorlage"] or lage["bekannt"]["sha256"],
                           "ziel_val": zv, "inbox_val": iv, "phase": "append_bestaetigt", "append_uid": uid}
                    _test_append_pruefen(c, o, neu, fortsetzen=False)  # vor dem ersten Schreiben
                    sichern()
                    schreibe(pfad, neu)
                    _testordner_vergessen(z)
                digest, flags = _test_append_pruefen(c, o, neu, fortsetzen=False)
                _probe_ausfuehren(c, o, pfad, neu, digest, flags)
            # Andere Geräte können bis zuletzt eingreifen. Erfolg meldet nur eine neue, vollständige Prüfung.
            print("Nachweis gespeichert. Schlussprüfung:")
            lage = _anker_lage(c, ordnerliste(c), z, [])
            _anker_zeigen(lage)
            print("Keine andere Mail bewegt, nichts gelöscht.")
            if lage["zustand"] != "eindeutig":
                print("Während der Erneuerung hat sich das Postfach geändert. Der Handgriff oben ist noch nötig.")
                return 1
            print("Anker erneuert.")
    return 0


def cmd_zielordner(a, z):
    """Zielordner bestätigen, mit --anlegen neu anlegen oder mit --umziehen die Testmail mitnehmen.

    Es wird keine echte Mail bewegt.
    """
    zielname_pruefen(ZIEL)
    with sperre(z), sitzung(z, frist=False) as c:
        o = ordnerliste(c)
        pruefe_ziel(o)
        if a.umziehen:
            nachweis = lade(z / "MoveNachweis.json", {})
            umzug_offen = isinstance(nachweis, dict) and nachweis.get("umzug") is not None
            if ZIEL not in o and a.anlegen and not umzug_offen:
                o = ziel_anlegen(c, o)
            _testmail_umziehen(c, o, z)
            if ZIEL in o:
                ziel_bestaetigen(c, ordnerliste(c), z, merken=True)
            return 0
        if ZIEL in o:
            ziel_bestaetigen(c, o, z, merken=True)
            print(f"Zielordner „{ZIEL}“ ist vorhanden und wird übernommen. Nichts geändert.")
        elif not a.anlegen:
            print(f"Zielordner „{ZIEL}“ fehlt. Mit zielordner --anlegen lege ich ihn an. Es wird nichts verschoben.")
            return 0
        else:
            o = ziel_anlegen(c, o)
            ziel_bestaetigen(c, o, z, merken=True)
            print(f"Zielordner „{ZIEL}“ angelegt. Es wurde nichts verschoben.")
        if testordner() != ZIEL and (z / "MoveNachweis.json").exists():
            print(f"Die Testmail liegt noch in „{testordner()}“. Mit zielordner --umziehen nehme ich sie mit. "
                  f"Danach wird „{testordner()}“ dafür nicht mehr gebraucht.")
    return 0


def _offene_mailfreigabe(z):
    return any(f.get("aktion") in ("retten", "zurueckholen") and f.get("status") == "in_arbeit"
               for f in _freigaben(z).values())


def cmd_update_bereit(a, z):
    """Nur lesend, ohne Anmeldung: Darf das Programm jetzt ersetzt werden?

    Sperrt nur bei Vorgängen mitten in einer Aktion. Offene Vormerkungen und Prüflisten sperren
    nicht. Abgebrochene Bewegungen schließt klaeren ab. Die Laufsperre hält der Aufrufer (muse_update.py), deshalb wird sie hier nicht genommen.
    """
    if z.is_symlink() or not z.is_dir():
        raise Stopp("Zustand fehlt oder ist kein regulärer Ordner.")
    gruende = []
    for name, text in (("Verlauf.json", "Transfer in Arbeit oder ungeklärt"),
                       ("Freigaben.json", "Freigabe in Arbeit oder ungeklärt")):
        daten = lade(z / name, {})
        if not isinstance(daten, dict):
            raise Stopp(f"{name} hat ein unerwartetes Format.")
        if name == "Freigaben.json":
            daten = _freigaben(z)
        if any(isinstance(v, dict) and (v.get("status") in ("in_arbeit", "unklar") or v.get("transfer") is not None)
               for v in daten.values()):
            gruende.append(text)
    if (z / "LernAuftrag.json").exists() or (z / "LernAuftrag.json").is_symlink():
        gruende.append("Lernregeln nicht vollständig gespeichert (nächstes entscheiden holt es nach)")
    nachweis = lade(z / "MoveNachweis.json", None)
    if nachweis is not None:
        if not isinstance(nachweis, dict) or nachweis.get("phase") != "bestaetigt":
            gruende.append("MOVE-Probe nicht abgeschlossen")
        elif nachweis.get("umzug") is not None:
            gruende.append("Testmail-Umzug offen")
    if nachweis is not None and gruende and gruende[-1].startswith(("MOVE-Probe", "Testmail-Umzug")):
        gruende[-1] += " (klaeren --anker nennt den Handgriff)"
    if gruende:
        raise Stopp("Update jetzt nicht möglich: " + "; ".join(gruende) + ". Erst klären, dann erneut versuchen."
                    + (" Abgebrochene Bewegungen schließt klaeren ab, Abmeldungen nennt es mit ihrem Befehl."
                       if any("ungeklärt" in g for g in gruende) else ""))
    print("UPDATE-BEREIT: kein Vorgang mitten in einer Aktion.")


_QUELLE_BEGONNEN = ("Der Quellordner einer begonnenen Bewegung ist weder INBOX noch der aktuelle Spamordner. Nichts verschoben. "
                    "Erst klaeren ausführen.")


def cmd_verschieben(a, z):
    with sperre(z):
        verlauf = lade(z / "Verlauf.json", {})
        offen = sorted(
            ((h, v) for h, v in verlauf.items()
             if v.get("entscheidung") == "aussortieren"
             and (v.get("status") in ("offen", "in_arbeit")
                  or (v.get("status") == "fehler" and v.get("transfer") is not None))
             and v.get("ordner") and unicodedata.normalize("NFC", v["ordner"]) != ZIEL),
            key=lambda x: (x[1].get("transfer") is None, x[1].get("datum_utc") or ""),
        )
        auswahl = getattr(a, "nur_instanz", None)
        if auswahl is not None:
            # Prüfung und Auswahl erfolgen unter derselben Sperre wie der Transfer.
            # Eine Einzelaktion darf eine bestehende Transfersperre nie umgehen.
            if any(v.get("transfer") is not None or v.get("status") == "in_arbeit"
                   for v in verlauf.values()):
                raise Stopp("Transfer ungeklärt. Einzelverschiebung gesperrt.")
            if len(auswahl) != 1:
                raise Stopp("Nur eine instanz_id pro Einzelverschiebung zulässig.")
            auswahl = auswahl[0]
            offen = [(k, v) for k, v in offen if k == auswahl]
            if len(offen) != 1:
                raise Stopp("Die angeforderte Instanz ist nicht eindeutig offen.")
            _, v = offen[0]
            if (v.get("status") != "offen" or not isinstance(v.get("sha256"), str)
                    or not re.fullmatch(r"[a-f0-9]{64}", v["sha256"])
                    or type(v.get("uid")) is not int or v["uid"] <= 0
                    or type(v.get("uidvalidity")) is not int or v["uidvalidity"] <= 0
                    or instanz_id(v["ordner"], v["uidvalidity"], v["uid"], v["sha256"]) != auswahl):
                raise Stopp("Instanz und gespeicherte Entscheidung stimmen nicht überein.")
        if any(v.get("status") == "in_arbeit" and v.get("transfer") is None for _, v in offen):
            raise Stopp("Transfer unklar. Kein neuer Versuch ohne überprüfbaren Transfernachweis.")
        offen = _ohne_pausierte(z, offen)
        if not a.ausfuehren or not offen:
            offen, hinweis = _ohne_frueheren_spam(z, offen)
            if len(offen) == 1:
                print(f"1 Mail würde nach „{ZIEL}“ verschoben.")
            else:
                print(f"{len(offen)} Mails würden nach „{ZIEL}“ verschoben." if offen else "Nichts zu verschieben.")
            for _, v in offen:
                print(f"  {v['ordner']} | {v['von'][:60]} | {v['betreff'][:80]}")
            if hinweis:
                print(hinweis)
            return 0
        if SORTIEREN != "automatisch" and not (SORTIEREN == "vorschlagen" and auswahl is not None):
            # Nur ein bereits begonnener Transfer darf noch geklärt werden.
            offen = [(k, v) for k, v in offen if v.get("transfer") is not None]
            if not offen:
                raise Stopp(f"Verschieben laut Einstellungen gesperrt (sortieren: {SORTIEREN}). "
                            + ("Einzeln nach Freigabe mit --nur-instanz möglich."
                               if SORTIEREN == "vorschlagen" else "Nichts verschoben."))
        if _offene_mailfreigabe(z):
            raise Stopp("Frühere Rückholung oder Rettung ungeklärt. Erst klaeren ausführen. Nichts verschoben.")
        if _begonnen(verlauf, "behalten"):
            raise Stopp("Begonnene Einsortierung ungeklärt. Erst sortieren --ausfuehren. Nichts verschoben.")
        if _umraeumung_offen(verlauf):
            raise Stopp("Begonnene Umräumung ungeklärt. Erst klaeren ausführen. Nichts verschoben.")
        for k, v in offen:
            if v.get("transfer") is not None and v.get("konto_hash") and v["konto_hash"] != _konto_hash():
                raise Stopp("Transfer eines anderen Kontos ungeklärt. Mit dem Konto abschließen, das ihn begonnen "
                            "hat. Nichts verschoben.")
            if v.get("transfer") is None:
                if v.get("konto_hash") != _konto_hash():
                    raise Stopp("Vormerkung ohne passende Kontobindung. Konto und Entscheidung prüfen.")
                if (not _uid_zahl(v.get("uid")) or not _uid_zahl(v.get("uidvalidity"))
                        or k != instanz_id(v["ordner"], v["uidvalidity"], v["uid"], v.get("sha256"))):
                    raise Stopp("Instanz und gespeicherte Entscheidung stimmen nicht überein.")
        nicht_frei = [(k, v) for k, v in offen
                      if v.get("transfer") is None and v.get("art") not in AUSSORTIEREN]
        if nicht_frei:
            print(f"{len(nicht_frei)} vorgemerkte Mail(s) übersprungen: Art laut Einstellungen nicht mehr freigegeben.")
            offen = [x for x in offen if x not in nicht_frei]
            if not offen:
                return 0
        # Begonnene Transfers stehen vorn und werden auch bei erreichter Höchstgrenze geklärt.
        frei = _freie_bewegungen(z) + sum(v.get("transfer") is not None for _, v in offen)
        if not frei:
            print(f"{_GRENZE_ERREICHT} {len(offen)} offen.")
            return 0
        fehler = 0
        deleted_uebersprungen = {}
        with sitzung(z) as c:
            if not hat_move(c):
                raise Stopp("Server meldet kein atomares MOVE und es fehlt ein gültiger Nachweis. Nichts verschoben.")
            o = ordnerliste(c)
            erlaubt = _quellen_erlaubt(o)
            if any(v["ordner"] not in erlaubt and v.get("transfer") is not None for _, v in offen):
                raise Stopp(_QUELLE_BEGONNEN)
            if ZIEL not in o and any(v.get("transfer") is not None for _, v in offen):
                raise Stopp("Zielordner nach Transfer nicht gefunden. Beide Ordner prüfen.")
            o = ziel_bestaetigen(c, o, z)
            ziel_soll = lade(z / "Zielordner.json", {})["uidvalidity"]
            frist_erreicht = False
            bearbeitet = 0
            for h_key, v in offen[:frei]:
                ist_klaerung = v.get("transfer") is not None
                if not ist_klaerung and _frist_abgelaufen(c):
                    frist_erreicht = True
                    break
                bearbeitet += 1
                soll_sha = verlauf_hash(h_key, v)
                info_move, stand_fehlt = {}, False
                try:
                    with (_ohne_frist(c) if ist_klaerung else contextlib.nullcontext()):
                        # Vor jedem MOVE: derselbe Zielordner wie gemerkt (nicht zwischendurch ersetzt).
                        if oeffne(c, o, ZIEL) != ziel_soll:
                            raise Stopp(f"Zielordner „{ZIEL}“ wurde während des Laufs ersetzt. Keine weiteren Mails verschoben.")
                        if ist_klaerung and v["transfer"].get("ziel") == ZIEL:
                            status, grund, z_info = _klaere_transfer(c, o, z, verlauf, h_key, v)
                        elif v["ordner"] not in erlaubt and not v.get("move_versucht"):
                            status, grund, z_info = "uebersprungen", _KEINE_QUELLE, None
                        elif v["ordner"] not in erlaubt:
                            stand_fehlt = True
                            z_info = _verspaetet_angekommen(c, o, v, soll_sha, ZIEL)
                            stand_fehlt = False
                            status, grund = ("verschoben", _VERSPAETET) if z_info else ("uebersprungen", _KEINE_QUELLE)
                        else:
                            if not ist_klaerung:
                                # Stand im Ziel vor dem MOVE. verschiebe speichert ihn mit dem Transfer, damit sich
                                # ein Abbruch später allein durch Lesen klären lässt.
                                stand_fehlt = True
                                v["ziel_stand_val"], v["ziel_stand_uid"] = ziel_soll, max(
                                    _uid_suche(c, f"Ordnerbestand {ZIEL}", "ALL"), default=0)
                                stand_fehlt = False
                            status, grund, z_info = verschiebe(
                                c, o, v["ordner"], ZIEL, v["uid"], v["uidvalidity"], soll_sha,
                                zustand=z, verlauf=verlauf, h_key=h_key, status_info=info_move,
                                ziel_val_soll=ziel_soll, vor_move=lambda _: _zaehle_vor_move(z, info_move),
                            )
                            if status == "uebersprungen" and v.get("move_versucht"):
                                stand_fehlt = True
                                stelle = _verspaetet_angekommen(c, o, v, soll_sha, ZIEL)
                                stand_fehlt = False
                                if stelle:
                                    status, grund, z_info = "verschoben", _VERSPAETET, stelle
                except (ZielErsetzt, LaufzeitAbgelaufen):
                    raise
                except (Stopp, imaplib.IMAP4.error, OSError) as ex:
                    if info_move.get("zaehlt"):
                        raise
                    status = "in_arbeit" if v.get("transfer") else "suchfehler" if stand_fehlt else "fehler"
                    grund = _stoergrund(ex)
                    if stand_fehlt:
                        grund = f"{_SUCHFEHLER} Bestand in {ZIEL} nicht lesbar ({grund}). Nichts verschoben."
                    z_info = None
                if status == "fehler" and v.get("transfer") is not None:
                    status = "in_arbeit"
                ist_deleted_skip = status == "uebersprungen" and "(\\Deleted)" in grund
                alarm = info_move.get("quellalarm")
                if status == "nicht_bewegt":
                    # Nur lesend geklärt: Die Mail liegt unverändert in der Quelle und nicht im Ziel.
                    _merke_versuch(v, z_info)
                    v.pop("transfer", None)
                    v.update(status="offen", status_grund=grund, status_utc=jetzt())
                elif status == "suchfehler":
                    # Vor dem MOVE gescheitert: nichts bewegt, Vormerkung bleibt für den nächsten Lauf.
                    v.update(status="offen", status_grund=grund, status_utc=jetzt())
                elif ist_deleted_skip:
                    deleted_uebersprungen[v["ordner"]] = deleted_uebersprungen.get(v["ordner"], 0) + 1
                    v.update(status="offen", status_grund=grund, status_utc=jetzt())
                else:
                    v.update(status=status, status_grund=grund, status_utc=jetzt())
                if status == "verschoben":
                    v.pop("transfer", None)
                    if z_info:
                        _ziel_eintragen(v, ZIEL, _servername(o, ZIEL), z_info)
                elif status == "zurueckgelegt":
                    v.pop("transfer", None)
                    if z_info:
                        v["uidvalidity"], v["uid"] = z_info[0], z_info[1]
                        v["rueck_uidvalidity"], v["rueck_uid"] = z_info[0], z_info[1]
                if v.get("transfer") is None:
                    v.pop("ziel_stand_uid", None)
                    v.pop("ziel_stand_val", None)
                if v.get("status") in ("verschoben", "zurueckgelegt", "uebersprungen"):
                    v.pop("move_versucht", None)
                if alarm:
                    v["quellalarm"] = alarm
                schreibe(z / "Verlauf.json", verlauf)
                fehler += (status in ("fehler", "in_arbeit", "suchfehler")) or bool(alarm)
                print(f"  {status}: {v['von'][:60]} | {v['betreff'][:80]}" + (f" ({grund})" if grund else ""))
                if status == "in_arbeit":
                    print("Transfer unklar. Keine weiteren Mails verschoben. Mit klaeren abschließen.")
                    return 1
                if alarm:
                    print("Quellordner nach MOVE unerwartet verändert. Keine weiteren Mails in diesem Lauf verschoben.")
                    break
        if deleted_uebersprungen:
            teile = ", ".join(f"{ordner}: {anz}" for ordner, anz in sorted(deleted_uebersprungen.items()))
            gesamt_del = sum(deleted_uebersprungen.values())
            wort = "1 Mail" if gesamt_del == 1 else f"{gesamt_del} Mails"
            print(f"Wegen markierter \\Deleted-Mails übersprungen: {wort} ({teile}).")
        if frist_erreicht:
            rest = len(offen) - bearbeitet
            if rest > 0:
                print(f"Gesamtfrist erreicht. {rest} weitere folgen im nächsten Lauf.")
        else:
            rest = len(offen) - frei
            if rest > 0:
                print(f"{rest} weitere folgen im nächsten Lauf (höchstens {MAX_VERSCHIEBEN} je Lauf).")
    return 1 if fehler else 0


# ---------- Themenordner für behaltene Mails ----------
_GRENZE_ERREICHT = f"Höchstgrenze von {MAX_VERSCHIEBEN} Bewegungen seit dem letzten pruefen erreicht."


def _zaehle_bewegung(z):
    """Vor dem Senden aufrufen: So zählt eine Bewegung auch, wenn das Programm mittendrin abbricht."""
    schreibe(z / "Lauf.json", {"bewegt": lade(z / "Lauf.json", {}).get("bewegt", 0) + 1})


def _zaehle_vor_move(z, info):
    """Für verschiebe(vor_move=...). Scheitert das Speichern, endet der Lauf vor dem Senden, und die Mail bleibt vorgemerkt."""
    info["zaehlt"] = True
    _zaehle_bewegung(z)
    info["zaehlt"] = False


def _stoergrund(ex):
    if isinstance(ex, Stopp):
        return str(ex)
    voll = isinstance(ex, OSError) and ex.errno in (errno.ENOSPC, errno.EDQUOT)
    return "kein freier Speicherplatz" if voll else f"Verbindungsabbruch ({type(ex).__name__})"


def _freie_bewegungen(z):
    """Rest der Höchstgrenze, die verschieben und sortieren sich je Lauf (ab pruefen) teilen."""
    return max(0, MAX_VERSCHIEBEN - lade(z / "Lauf.json", {}).get("bewegt", 0))


def _begonnen(verlauf, entscheidung):
    return [(k, v) for k, v in verlauf.items()
            if isinstance(v, dict) and v.get("entscheidung") == entscheidung and v.get("transfer") is not None]


def _erlaubtes_thema(name):
    """Name aus der Einstellung themenordner oder None. Mehr prüft das Programm an der Ordnerwahl nicht."""
    name = unicodedata.normalize("NFC", name) if isinstance(name, str) else None
    return name if name in THEMENORDNER else None


def _pruefe_trennzeichen(o, name):
    """Lässt sich der Name mit dem Trennzeichen dieses Servers eindeutig ausdrücken? Sonst Stopp."""
    teile = name.split(PFAD)
    if len(teile) > 1 and len(o.trenner) != 1:
        raise Stopp(f"„{name}“: Der Server " + ("nennt mehrere Trennzeichen" if o.trenner else "kennt keine Unterordner")
                    + ". Pfade sind hier nicht möglich. Nichts verschoben.")
    for t in teile:
        for x in o.trenner:
            if x in t:
                raise Stopp(f"„{name}“: „{t}“ enthält „{x}“, das Trennzeichen des Servers. Dieser Name wird nicht "
                            "unterstützt. Nichts verschoben.")


def _finde_stufe(o, teile):
    """Servername des Ordners mit genau diesen Ebenen oder None. Umlaute können dort zerlegt sein."""
    name, gesucht = PFAD.join(teile), [t.casefold() for t in teile]
    treffer = [n for n in o if [t.casefold() for t in o.teile[n]] == gesucht]
    if any(n not in treffer and unicodedata.normalize("NFC", n).casefold() == name.casefold() for n in o):
        raise Stopp(f"Im Postfach gibt es einen Ordner, der „{name}“ heißt und das Zeichen „{PFAD}“ im Namen trägt. "
                    "Er ist kein Unterordner und wird nicht unterstützt. Bitte umbenennen. Nichts verschoben.")
    if not treffer:
        return None
    if len(treffer) > 1 or PFAD.join(o.teile[treffer[0]]) != name:
        raise Stopp(f"Ordner „{name}“ hat eine uneindeutige Schreibweise. Nichts verschoben.")
    if not _sauber_kodiert(o[treffer[0]][0]):
        raise Stopp(f"Im Postfach sieht ein Ordner aus wie „{name}“, sein Name ist aber fehlerhaft kodiert. "
                    "Bitte umbenennen. Nichts verschoben.")
    return treffer[0]


def _finde_thema(o, name):
    """Name auf dem Server oder None. Prüft auch alle Oberordner."""
    _pruefe_trennzeichen(o, name)
    teile = name.split(PFAD)
    for i in range(1, len(teile)):
        ober = _finde_stufe(o, teile[:i])
        if ober is not None and o[ober][1] & _SYSTEMMERKMALE:
            raise Stopp(f"„{name}“ liegt unter dem Systemordner „{ober}“. Nichts verschoben.")
    real = _finde_stufe(o, teile)
    if real is not None:
        if o[real][1] & {b"\\noselect", b"\\nonexistent"}:
            raise Stopp(f"„{name}“ enthält nur Unterordner und kann keine Mails aufnehmen. Nichts verschoben.")
        pruefe_ordner(o, real)
    return real


def _fehlende_stufen(o, name):
    teile = name.split(PFAD)
    return [PFAD.join(teile[:i]) for i in range(1, len(teile) + 1) if _finde_stufe(o, teile[:i]) is None]


def _pfad_anlegen(c, o, name):
    """Fehlenden Ordner samt Oberordnern anlegen, von oben nach unten. Ob er angelegt werden darf, prüft der Aufrufer."""
    for stufe in _fehlende_stufen(o, name):
        *oben, letzter = stufe.split(PFAD)
        roh = utf7_schreiben(letzter)
        if oben:
            ober = _finde_stufe(o, oben)
            if b"\\noinferiors" in o[ober][1]:
                raise Stopp(f"„{ober}“ erlaubt keine Unterordner. „{stufe}“ nicht angelegt.")
            trenner, = o.trenner
            roh = o[ober][0] + trenner.encode("ascii") + roh
        ok(c.create(zitat(roh)), f"Ordner {stufe} anlegen")
        o = ordnerliste(c)
        if _finde_stufe(o, stufe.split(PFAD)) is None:
            raise Stopp(f"Ordner „{stufe}“ angelegt, aber nicht in der Ordnerliste. Nichts verschoben.")
        print(f"Ordner „{stufe}“ angelegt.")
    return o


def _benutzt_und_weg(o, name, kennungen):
    """Name eines schon benutzten Ordners, der auf dem Weg zu „name“ fehlt, oder None.

    Dann wurde er umbenannt, verschoben oder gelöscht. Ihn stillschweigend neu anzulegen, ergäbe einen zweiten."""
    for stufe in _fehlende_stufen(o, name):
        for k in kennungen:
            if (k + PFAD).casefold().startswith((stufe + PFAD).casefold()):
                return k
    return None


def _pruefe_themen(o, namen, kennungen):
    """Stoppt vor dem ersten Anlegen und vor jeder Bewegung, wenn ein gebrauchter Ordner nicht nutzbar ist.
    Rückgabe: die Namen, die es im Postfach schon gibt."""
    da = set()
    for n in dict.fromkeys(namen):
        if _finde_thema(o, n) is not None:
            da.add(n)
        elif (weg := _benutzt_und_weg(o, n, kennungen)) is not None:
            raise Stopp(f"Themenordner „{weg}“ fehlt, war schon in Gebrauch. Wurde er umbenannt, verschoben oder "
                        "gelöscht? Nichts verschoben und nichts angelegt. Den Nutzer fragen. Liegt er jetzt woanders, "
                        "den neuen Pfad in themenordner eintragen und vormerken anpassen. Sonst mit "
                        f"themenordner --bestaetigen „{n}“ neu anlegen.")
    return da


def _themen_kennungen(z):
    d = lade(z / "ThemenKennungen.json", {})
    return dict(d["ordner"]) if d.get("konto_hash") == _konto_hash() else {}


def _themen_server(z):
    """Name jedes benutzten Themenordners auf dem Server. Bis Release 15 fehlt er."""
    d = lade(z / "ThemenKennungen.json", {})
    return dict(d.get("server", {})) if d.get("konto_hash") == _konto_hash() else {}


def _themen_kennungen_speichern(z, kennungen, server):
    schreibe(z / "ThemenKennungen.json", {"konto_hash": _konto_hash(), "ordner": kennungen,
                                          "server": {n: s for n, s in server.items() if n in kennungen}})


def _thema_bereit(c, o, z, name, anlegen=True):
    """(Ordnerliste, Servername, UIDVALIDITY). Legt einen noch nie benutzten Ordner samt Oberordnern an. Stoppt,
    wenn ein benutzter fehlt oder ersetzt wurde. Der Ordner ist danach lesend geöffnet."""
    kennungen, server = _themen_kennungen(z), _themen_server(z)
    real = _finde_thema(o, name)
    if real is None:
        _pruefe_themen(o, [name], kennungen)
        if not anlegen:
            raise Stopp(f"Themenordner „{name}“ ist während des Laufs verschwunden. Nichts verschoben. "
                        "Später erneut versuchen.")
        o = _pfad_anlegen(c, o, name)
        real = _finde_thema(o, name)
        if real is None:
            raise Stopp(f"Ordner „{name}“ fehlt gleich nach dem Anlegen. Nichts verschoben.")
    val, heute = oeffne(c, o, real), _servername(o, real)
    if kennungen.get(name, val) != val:
        raise Stopp(f"Themenordner „{name}“ wurde ersetzt (andere Kennung). Nichts dorthin verschoben. "
                    "Prüfen und mit themenordner --bestaetigen bestätigen.")
    if name in kennungen and server.get(name, heute) != heute:
        raise Stopp(f"Themenordner „{name}“ ist {_NUR_GLEICH} Nichts dorthin verschoben. Der Nutzer prüft den Ordner, "
                    "nach seinem Ja mit themenordner --bestaetigen bestätigen.")
    if name not in kennungen or name not in server:
        _themen_kennungen_speichern(z, {**kennungen, name: val}, {**server, name: heute})
    return o, real, val


MAX_KLAER_LESEN = 500  # Ohne gemerkten Zielstand: so viele der neuesten Mails im Ziel vergleichen.


def _bewegungslage(c, o, quelle, val, uid, soll, ziel, stand_val=None, stand_uid=None):
    """Nur lesen: Wo liegt die Mail eines begonnenen MOVE jetzt?

    quelle: "da", "fehlt", "anderer Inhalt", "nicht lesbar" oder "unbekannt" (Ordner fehlt oder hat eine neue Kennung).
    kopien: gleiche Mails im Ziel, nur oberhalb von stand_uid. Ohne Stand zählen die neuesten MAX_KLAER_LESEN.
    urteil: "angekommen", "nicht_bewegt" oder None. Angekommen ist die Mail nur, wenn sie in der Quelle fehlt
    und oberhalb des Stands vor dem MOVE genau einmal liegt. Nicht bewegt ist sie, wenn sie in der Quelle liegt
    und im vollständig gelesenen Ziel fehlt.
    """
    lage = {"quelle": "unbekannt", "kopien": [], "vollstaendig": True, "urteil": None}
    flags = None
    if quelle in o and oeffne(c, o, quelle) == val:
        try:
            hd = hole_detail(c, uid)
        except MailUnlesbar:
            lage["quelle"] = "nicht lesbar"
        else:
            lage["quelle"] = "fehlt" if hd is None else "da" if sha(hd["roh"]) == soll else "anderer Inhalt"
            flags = hd["flags"] if hd and hd["flags_ok"] else None
    ziel_val = lage["ziel_val"] = oeffne(c, o, ziel)
    mit_stand = isinstance(stand_uid, int) and ziel_val == stand_val
    alle = sorted(_uid_suche(c, f"Ordnerbestand {ziel}", "ALL"))
    lage["hoechste_uid"] = max(alle, default=0)
    lesen = [u for u in alle if u > stand_uid] if mit_stand else alle[-MAX_KLAER_LESEN:]
    lage["vollstaendig"] = mit_stand or len(lesen) == len(alle)
    for u in lesen:
        try:
            hd = hole_detail(c, u)
        except MailUnlesbar:
            lage["vollstaendig"] = False  # Eine andere, nicht lieferbare Mail darf die Klärung nicht für immer sperren.
            continue
        if hd and sha(hd["roh"]) == soll:
            lage["kopien"].append((u, hd))
    kopien = lage["kopien"]
    if (lage["quelle"] == "fehlt" and mit_stand and len(kopien) == 1 and kopien[0][1]["flags_ok"]
            and b"\\deleted" not in kopien[0][1]["flags"]):
        lage["urteil"] = "angekommen"
    elif (lage["quelle"] == "da" and isinstance(flags, (set, frozenset)) and b"\\deleted" not in flags
            and not kopien and lage["vollstaendig"] and (mit_stand or stand_uid is None)):
        lage["urteil"] = "nicht_bewegt"
    return lage


def _klaere_transfer(c, o, z, verlauf, k, v):
    """Begonnenen MOVE nur lesend klären, nie wiederholen. Liefert (Status, Grund, Stelle).

    Stelle ist bei nicht_bewegt der Zielstand, ab dem ein verspätet ausgeführter MOVE noch zu erkennen ist."""
    t, soll, rueckweg = v["transfer"], verlauf_hash(k, v), _ist_rueckweg(v)
    if t.get("ziel") not in o:
        return "fehler", "Zielordner nach Transfer nicht gefunden. Beide Ordner prüfen.", None
    if t.get("phase") != "vor_move":
        erg = verschiebe(c, o, v["ordner"], t["ziel"], v["uid"], v["uidvalidity"], soll,
                         zustand=z, verlauf=verlauf, h_key=k, rueckweg=rueckweg)
        stelle = _schon_zurueckgelegt(c, o, v, soll) if erg[0] == "fehler" and _umraeumung(v) else None
        return ("zurueckgelegt", "nach Abbruch in Quelle bestätigt", stelle) if stelle else erg
    unklar = "fehler", "Transfer nach Abbruch unklar. Keine Wiederholung. Beide Ordner prüfen.", None
    if (t.get("sha256") != soll or t.get("copyuid_widerspruch")
            or (t.get("quelle"), t.get("quell_val"), t.get("quell_uid")) != (v["ordner"], v["uidvalidity"], v["uid"])):
        return unklar
    lage = _bewegungslage(c, o, v["ordner"], v["uidvalidity"], v["uid"], soll, t["ziel"],
                          v.get("ziel_stand_val"), v.get("ziel_stand_uid"))
    if lage["urteil"] == "angekommen":
        uid, hd = lage["kopien"][0]
        markiert = b"\\flagged" in hd["flags"]
        if markiert and t["ziel"] == ZIEL and not rueckweg:
            return unklar
        return ("verschoben", "nach Abbruch im Ziel bestätigt" + (", dort inzwischen markiert" if markiert else ""),
                (lage["ziel_val"], uid))
    if lage["urteil"] == "nicht_bewegt":
        stand = v.get("ziel_stand_uid")
        return ("nicht_bewegt", "MOVE hat nicht stattgefunden, bleibt vorgemerkt",
                (lage["ziel_val"], stand if isinstance(stand, int) else lage["hoechste_uid"]))
    return unklar


def _merke_versuch(v, stelle, ziel=None):
    """Nach nicht_bewegt: Der Server kann den alten MOVE noch verspätet ausführen. Dafür den frühesten Stand merken."""
    neu = {"ziel": ziel or v["transfer"]["ziel"], "stand_val": stelle[0], "stand_uid": stelle[1]}
    alt = v.get("move_versucht")
    if isinstance(alt, dict) and (alt.get("ziel"), alt.get("stand_val")) == (neu["ziel"], neu["stand_val"]):
        neu["stand_uid"] = min(neu["stand_uid"], alt["stand_uid"])
    v["move_versucht"] = {**neu, "zeit_utc": jetzt()}


def _verspaetet_angekommen(c, o, v, soll, ziel):
    """(UIDVALIDITY, UID) im Ziel, wenn ein früherer, als nicht ausgeführt geklärter MOVE doch noch lief. Sonst None."""
    m = v.get("move_versucht")
    if not isinstance(m, dict) or m.get("ziel") != ziel:
        return None
    lage = _bewegungslage(c, o, v["ordner"], v["uidvalidity"], v["uid"], soll, ziel, m.get("stand_val"), m.get("stand_uid"))
    return (lage["ziel_val"], lage["kopien"][0][0]) if lage["urteil"] == "angekommen" else None


_VERSPAETET = "früherer MOVE wurde verspätet ausgeführt, im Ziel bestätigt"


def cmd_sortieren(a, z):
    """Behaltene Mails in den Themenordner bewegen, den die Entscheidung nennt."""
    with sperre(z):
        verlauf = lade(z / "Verlauf.json", {})
        begonnen = _begonnen(verlauf, "behalten")
        offen, wartend = [], []
        for k, v in verlauf.items():
            if (not isinstance(v, dict) or not _eigener_eintrag(v) or v.get("entscheidung") != "behalten"
                    or v.get("sortierung") != "offen" or v.get("transfer") is not None):
                continue
            if v.get("zielordner") not in THEMENORDNER:
                wartend.append((v, "Ordner nicht mehr in der Einstellung themenordner"))
            elif v.get("nicht_lesbar"):
                wartend.append((v, "Mail nicht lesbar, selbst in Mail ansehen"))
            elif v.get("anhaenge_status") == "offen":
                wartend.append((v, "Anhänge noch offen, erst anhang-fertig"))
            else:
                offen.append((k, v))
        offen.sort(key=lambda x: x[1].get("datum_utc") or "")
        auswahl = a.nur_instanz
        if auswahl is not None:
            if begonnen:
                raise Stopp("Transfer ungeklärt. Einzelne Einsortierung gesperrt.")
            offen = [(k, v) for k, v in offen if [k] == auswahl]
            if len(offen) != 1:
                raise Stopp("Die angeforderte Instanz ist nicht eindeutig zum Einsortieren offen.")
            wartend = []

        def zeile(v, zusatz=""):
            print(f"  {v['ordner']} | {v['von'][:60]} | {v['betreff'][:80]} -> {v['zielordner']}" + zusatz)

        for v, grund in wartend:
            zeile(v, f" | bleibt liegen: {grund}")
        offen = _ohne_pausierte(z, offen)
        if not a.ausfuehren or not (offen or begonnen):
            offen, hinweis = _ohne_frueheren_spam(z, offen)
            for _, v in begonnen:
                zeile(v, " | begonnen, wird beim Ausführen zuerst geklärt")
            for _, v in offen:
                zeile(v)
            print(f"{len(offen)} Mail(s) würden einsortiert." if offen or begonnen else "Nichts einzusortieren.")
            neu = [n for n in dict.fromkeys(v["zielordner"] for _, v in offen) if n not in _themen_kennungen(z)]
            if neu:
                print("Noch nicht benutzt: " + ", ".join(f"„{n}“" for n in neu)
                      + ". Was davon im Postfach fehlt, legt sortieren --ausfuehren an.")
            if hinweis:
                print(hinweis)
            return 0
        if SORTIEREN != "automatisch" and not (SORTIEREN == "vorschlagen" and auswahl is not None):
            offen = []  # Nur ein bereits begonnener Transfer darf noch geklärt werden.
            if not begonnen:
                raise Stopp(f"Einsortieren laut Einstellungen gesperrt (sortieren: {SORTIEREN}). "
                            + ("Einzeln nach Freigabe mit --nur-instanz möglich."
                               if SORTIEREN == "vorschlagen" else "Nichts verschoben."))
        if _offene_mailfreigabe(z) or _begonnen(verlauf, "aussortieren") or _umraeumung_offen(verlauf):
            raise Stopp("Anderer Transfer, Rückholung oder Rettung ungeklärt. Erst klaeren ausführen. Nichts verschoben.")
        if any(not _eigener_eintrag(v) for _, v in begonnen):
            raise Stopp("Transfer eines anderen Kontos ungeklärt. Mit dem Konto abschließen, das ihn begonnen hat.")
        for k, v in offen:
            if (v.get("konto_hash") != _konto_hash() or not _uid_zahl(v.get("uid")) or not _uid_zahl(v.get("uidvalidity"))
                    or k != instanz_id(v["ordner"], v["uidvalidity"], v["uid"], v.get("sha256"))):
                raise Stopp("Instanz und gespeicherte Entscheidung stimmen nicht überein.")
        fehler = bewegt = 0
        with sitzung(z) as c:
            if not hat_move(c):
                raise Stopp("Server meldet kein atomares MOVE und es fehlt ein gültiger Nachweis. Nichts verschoben.")
            o = ordnerliste(c)
            erlaubt = _quellen_erlaubt(o)
            if any(v["ordner"] not in erlaubt for _, v in begonnen):
                raise Stopp(_QUELLE_BEGONNEN)

            def verbuche(k, v, status, grund, z_info, alarm=None):
                """Ergebnis speichern und melden. True, wenn der Lauf enden muss."""
                nonlocal fehler, bewegt
                liegt, thema = status == "uebersprungen" and "markiert" in grund, v["zielordner"]
                if status in ("verschoben", "zurueckgelegt"):
                    real = (v.pop("transfer", None) or v.get("move_versucht"))["ziel"]
                    status = "einsortiert" if status == "verschoben" else status
                    v.update(status=status, sortierung=status)
                    if status == "einsortiert":
                        bewegt += 1
                        _ziel_eintragen(v, thema, _servername(o, real), z_info)
                    else:
                        v["uidvalidity"], v["uid"] = v["rueck_uidvalidity"], v["rueck_uid"] = z_info
                elif status == "nicht_bewegt":
                    _merke_versuch(v, z_info)
                    v.pop("transfer", None)
                    v.update(status="bleibt", sortierung="offen")
                elif v.get("transfer") is not None:
                    status = "in_arbeit"
                    v.update(status=status, sortierung=status)
                elif status == "aufgehoben":
                    for x in ("zielordner", "sortierung", "move_versucht"):
                        v.pop(x, None)
                elif status == "uebersprungen" and not liegt:
                    status = v["sortierung"] = "nicht_gefunden"
                if v.get("transfer") is None:
                    v.pop("ziel_stand_uid", None)
                    v.pop("ziel_stand_val", None)
                if v.get("sortierung") in ("einsortiert", "zurueckgelegt", "nicht_gefunden"):
                    v.pop("move_versucht", None)
                v.update(status_grund=grund, status_utc=jetzt())
                if alarm:
                    v["quellalarm"] = alarm
                schreibe(z / "Verlauf.json", verlauf)
                fehler += bool(alarm) or status not in ("einsortiert", "zurueckgelegt", "nicht_bewegt", "aufgehoben") and not liegt
                print(f"  {status}: {v['von'][:60]} | {v['betreff'][:80]} -> {thema}" + (f" ({grund})" if grund else ""))
                if status == "in_arbeit":
                    print("Transfer unklar. Keine weiteren Mails verschoben. Mit klaeren abschließen.")
                if alarm:
                    print("Quellordner nach MOVE unerwartet verändert. Keine weiteren Mails in diesem Lauf verschoben.")
                return status == "in_arbeit" or bool(alarm)

            with _ohne_frist(c):
                for k, v in begonnen:
                    if verbuche(k, v, *_klaere_transfer(c, o, z, verlauf, k, v)):
                        return 1
            for k, v in [(k, v) for k, v in offen if v["ordner"] not in erlaubt]:
                # Etwa aus einem früheren Spamordner. Die übrigen Mails gehen weiter.
                m = v.get("move_versucht") or {}
                stelle = _verspaetet_angekommen(c, o, v, verlauf_hash(k, v), m["ziel"]) if m.get("ziel") in o else None
                verbuche(k, v, *(("verschoben", _VERSPAETET, stelle) if stelle else ("aufgehoben", _KEINE_QUELLE, None)))
            offen = [(k, v) for k, v in offen if v["ordner"] in erlaubt]
            frei = _freie_bewegungen(z)
            if offen and not frei:
                print(f"{_GRENZE_ERREICHT} {len(offen)} offen.")
                return 1 if fehler else 0
            frist_erreicht = False
            # Alle Zielordner prüfen und anlegen, bevor die erste Mail bewegt wird.
            da = _pruefe_themen(o, [v["zielordner"] for _, v in offen], _themen_kennungen(z))
            for name in dict.fromkeys(v["zielordner"] for _, v in offen[:frei]):
                if _frist_abgelaufen(c):
                    frist_erreicht = True
                    break
                o, _, _ = _thema_bereit(c, o, z, name, anlegen=name not in da)
            rest = len(offen)
            if not frist_erreicht:
                for k, v in offen:
                    if not _freie_bewegungen(z):
                        break
                    if _frist_abgelaufen(c):
                        frist_erreicht = True
                        break
                    rest -= 1
                    o, real, val = _thema_bereit(c, o, z, v["zielordner"])
                    info = {}
                    try:
                        # Stand im Ziel vor dem MOVE. verschiebe speichert ihn mit dem Transfer.
                        v["ziel_stand_val"], v["ziel_stand_uid"] = val, max(
                            _uid_suche(c, f"Ordnerbestand {real}", "ALL"), default=0)
                        _testmail_sperre(z, v["ordner"], v["uidvalidity"], v["uid"], verlauf_hash(k, v))
                        status, grund, z_info = verschiebe(
                            c, o, v["ordner"], real, v["uid"], v["uidvalidity"], verlauf_hash(k, v),
                            zustand=z, verlauf=verlauf, h_key=k, status_info=info, ziel_val_soll=val,
                            vor_move=lambda _: _zaehle_vor_move(z, info))
                        if status == "uebersprungen" and v.get("move_versucht"):
                            stelle = _verspaetet_angekommen(c, o, v, verlauf_hash(k, v), real)
                            if stelle:
                                status, grund, z_info = "verschoben", _VERSPAETET, stelle
                    except (ZielErsetzt, LaufzeitAbgelaufen):
                        raise
                    except (Stopp, imaplib.IMAP4.error, OSError) as ex:
                        if info.get("zaehlt"):
                            raise
                        status, z_info, grund = "fehler", None, _stoergrund(ex)
                    if verbuche(k, v, status, grund, z_info, info.get("quellalarm")):
                        return 1
        print(f"{bewegt} Mail(s) einsortiert.")
        if rest:
            print(f"Gesamtfrist erreicht. {rest} weitere folgen im nächsten Lauf." if frist_erreicht
                  else f"{rest} weitere folgen im nächsten Lauf (höchstens {MAX_VERSCHIEBEN} Bewegungen je Lauf).")
    return 1 if fehler else 0


def cmd_vormerken(a, z):
    """Themenordner für schon behaltene Mails nachtragen (zielordner: Name) oder aufheben (null). Alles oder nichts."""
    neu = inventar.read(Path(a.datei))
    if not isinstance(neu, list) or not neu or not all(isinstance(n, dict) for n in neu):
        raise Stopp("Vormerkungen müssen eine JSON-Liste mit instanz_id und zielordner sein.")
    if SORTIEREN == "aus":
        raise Stopp("Einsortieren ist abgeschaltet (Einstellung sortieren: aus). Nichts übernommen.")
    with sperre(z):
        verlauf = lade(z / "Verlauf.json", {})
        for n in neu:
            iid = n.get("instanz_id")
            v = verlauf.get(iid) if isinstance(iid, str) else None
            if (not isinstance(v, dict) or v.get("konto_hash") != _konto_hash() or v.get("entscheidung") != "behalten"
                    or v.get("status") not in ("bleibt", "gerettet", "zurueckgeholt") or v.get("transfer") is not None
                    or v.get("sortierung") not in (None, "offen")
                    or iid != instanz_id(v.get("ordner"), v.get("uidvalidity"), v.get("uid"), v.get("sha256"))):
                raise Stopp("Vormerken geht nur für behaltene, noch nicht einsortierte Mails dieses Kontos. "
                            "Nichts übernommen.")
            if "zielordner" not in n:
                raise Stopp("zielordner fehlt (null hebt eine Vormerkung auf). Nichts übernommen.")
            if n["zielordner"] is None:
                v.pop("zielordner", None)
                v.pop("sortierung", None)
                continue
            ziel = _erlaubtes_thema(n["zielordner"])
            if ziel is None:
                raise Stopp("zielordner steht nicht in der Einstellung themenordner. Nichts übernommen.")
            if v.get("nicht_lesbar"):
                raise Stopp("Eine nicht lesbare Mail wird nicht einsortiert. Nichts übernommen.")
            v.update(zielordner=ziel, sortierung="offen")
        schreibe(z / "Verlauf.json", verlauf)
    print(f"{len(neu)} Vormerkung(en) übernommen. Nichts verschoben.")
    return 0


def _thema_stand(c, o, name, kennungen, server):
    """(Text, nutzbar) für die Übersicht."""
    try:
        real = _finde_thema(o, name)
    except Stopp as ex:
        return f"NICHT NUTZBAR. {ex}", False
    if real is None:
        weg = _benutzt_und_weg(o, name, kennungen)
        if weg is not None:
            return "FEHLT, war schon in Gebrauch" if weg == name else f"FEHLT, „{weg}“ war schon in Gebrauch", True
        ober = _fehlende_stufen(o, name)[:-1]
        return "fehlt, wird bei Bedarf angelegt" + (" (samt " + ", ".join(f"„{x}“" for x in ober) + ")" if ober else ""), True
    if name not in kennungen:
        return "vorhanden, noch nicht benutzt", True
    heute = _servername(o, real)
    return "in Ordnung" if (oeffne(c, o, real), server.get(name, heute)) == (kennungen[name], heute) else "ERSETZT", True


def _thema_aufnehmen(z, name):
    """Genau einen Eintrag in themenordner ergänzen. Andere Einträge und Einstellungen bleiben, wie sie sind."""
    name = unicodedata.normalize("NFC", name)
    with sperre(z):
        pfad, datei = _einstellungen_datei(z)  # unter der Sperre neu lesen
        if datei.get("themenordner_erweitern") != "ja":
            raise Stopp("Der Nutzer hat nicht erlaubt, die Liste selbst zu erweitern (Einstellung "
                        "themenordner_erweitern). Ihn fragen und die Antwort mit einrichten --speichern festhalten. "
                        "Nichts geändert.")
        liste = list(datei.get("themenordner", []))
        for alt in liste:
            if unicodedata.normalize("NFC", alt).casefold() == name.casefold():
                print(f"„{alt}“ steht schon in themenordner. Genau diese Schreibweise verwenden. Nichts geändert.")
                return 0
        if len(liste) >= MAX_THEMEN:
            raise Stopp(f"themenordner enthält schon {MAX_THEMEN} Ordner, mehr sind nicht möglich. Einen vorhandenen "
                        "verwenden oder den Nutzer fragen, welcher Eintrag entfallen kann. Nichts geändert.")
        neu = {**datei, "themenordner": [*liste, name]}
        einstellungen_anwenden(neu)  # prüft alle Werte; bei Fehler wird nichts geschrieben
        schreibe(pfad, neu)
    print(f"„{name}“ in themenordner aufgenommen, {len(liste) + 1} von höchstens {MAX_THEMEN}. Im Postfach ist noch "
          "nichts geändert. Fehlt der Ordner dort, legt ihn sortieren beim ersten Gebrauch an.")
    return 0


def cmd_themenordner(a, z):
    """Erlaubte Themenordner und ihr Stand auf dem Server. Bewegt nichts. Legt nur mit --bestaetigen an, und nur
    einen fehlenden Unterordner samt Oberordnern. --aufnehmen ergänzt die Einstellung, ohne Anmeldung."""
    if a.aufnehmen is not None:
        return _thema_aufnehmen(z, a.aufnehmen)
    if a.bestaetigen is not None and _erlaubtes_thema(a.bestaetigen) is None:
        raise Stopp("Dieser Ordner steht nicht in der Einstellung themenordner.")
    if not THEMENORDNER:
        print("Keine Themenordner eingestellt. Behaltene Mails bleiben liegen.")
        return 0
    with sperre(z), sitzung(z) as c:
        o, kennungen, server = ordnerliste(c), _themen_kennungen(z), _themen_server(z)
        if a.bestaetigen is not None:
            if _begonnen(lade(z / "Verlauf.json", {}), "behalten"):
                raise Stopp("Begonnene Einsortierung ungeklärt. Erst sortieren --ausfuehren.")
            if _umraeumung_offen(lade(z / "Verlauf.json", {})):
                raise Stopp("Begonnene Umräumung ungeklärt. Erst klaeren ausführen. Nichts geändert.")
            name = _erlaubtes_thema(a.bestaetigen)
            real = _finde_thema(o, name)
            kennungen.pop(name, None)
            if real is None and (PFAD in name or _benutzt_und_weg(o, name, kennungen) is not None):
                o = _pfad_anlegen(c, o, name)
                real = _finde_thema(o, name)
            if real is not None:
                kennungen[name], server[name] = oeffne(c, o, real), _servername(o, real)
            _themen_kennungen_speichern(z, kennungen, server)
            print(f"„{name}“ bestätigt" + ("." if real is not None else ". Er fehlt und wird beim nächsten Einsortieren angelegt."))
            return 0
        if any(PFAD in n for n in THEMENORDNER):
            print("Trennzeichen laut Server: " + (", ".join(f"„{x}“" for x in sorted(o.trenner)) or "keines")
                  + f". Pfade stehen hier immer mit „{PFAD}“.")
        alle_nutzbar = True
        for name in THEMENORDNER:
            stand, nutzbar = _thema_stand(c, o, name, kennungen, server)
            alle_nutzbar &= nutzbar
            print(f"  {name}: {stand}")
    return 0 if alle_nutzbar else 1


# ---------- Abgebrochene Bewegungen klären ----------
_TRANSFER_PHASEN = ("vor_move", "move_bestaetigt", "vor_ruecklegen", "ruecklegen_bestaetigt")


def _klaerbarer_transfer(v):
    """Vollständig festgehaltener Transfer, den klaeren abschließen kann."""
    t = v.get("transfer") if isinstance(v, dict) else None
    return (isinstance(t, dict) and t.get("phase") in _TRANSFER_PHASEN and isinstance(t.get("ziel"), str)
            and isinstance(t.get("sha256"), str) and (v.get("entscheidung") in ("aussortieren", "behalten") or _umraeumung(v))
            and (t.get("quelle"), t.get("quell_val"), t.get("quell_uid")) == (v.get("ordner"), v.get("uidvalidity"), v.get("uid"))
            and _uid_zahl(v.get("uid")) and _uid_zahl(v.get("uidvalidity")))


def _klaerbare_freigabe(f):
    """Begonnene Rettung oder Rückholung, die klaeren abschließen kann."""
    return (isinstance(f, dict) and f.get("aktion") in ("retten", "zurueckholen") and f.get("status") == "in_arbeit"
            and f.get("ziel") == "INBOX" and all(isinstance(f.get(k), str) for k in ("konto", "ordner", "mail_sha256"))
            and _uid_zahl(f.get("uid")) and _uid_zahl(f.get("uidvalidity")))


def _ziel_eintragen(v, ziel, server, stelle):
    """Wohin die Mail bewegt wurde: Name aus den Einstellungen und Name auf dem Server."""
    v["ziel_ordner"], v["ziel_ordner_server"], v["ziel_uidvalidity"], v["ziel_uid"] = ziel, server, *stelle


def _ziel_passt(v, server):
    """Liegt die verschobene Mail in diesem Ordner des Servers? Release 15 schreibt den Servernamen nicht und lässt
    einen älteren stehen. Er zählt nur, wenn er zum eingestellten Namen gehört."""
    alt = v.get("ziel_ordner_server", server)
    return alt == server or unicodedata.normalize("NFC", alt) != v["ziel_ordner"]


def _buche_transfer(v, o, status, grund, stelle):
    """Ergebnis einer Klärung in den Verlaufseintrag übernehmen. Der Aufrufer speichert."""
    thema = v.get("entscheidung") == "behalten"
    if status == "nicht_bewegt" and stelle:
        _merke_versuch(v, stelle)
    else:
        v.pop("move_versucht", None)
    if status == "verschoben":
        real = v["transfer"]["ziel"]
        _ziel_eintragen(v, v["zielordner"] if thema else real, _servername(o, real), stelle)
        v["status"] = "einsortiert" if thema else "verschoben"
    elif status == "zurueckgelegt":
        v["uidvalidity"], v["uid"] = v["rueck_uidvalidity"], v["rueck_uid"] = stelle
        v["status"] = "zurueckgelegt"
    elif status == "nicht_bewegt":
        v["status"] = "bleibt" if thema else "offen"
    else:  # erledigt: keine Bewegung mehr. Liegt die Mail noch in INBOX oder Junk, nennt pruefen sie wieder.
        v["status"] = "bleibt" if thema else "uebersprungen"
    if thema:
        v["sortierung"] = {"nicht_bewegt": "offen", "erledigt": "nicht_gefunden"}.get(status, v["status"])
    for k in ("transfer", "ziel_stand_val", "ziel_stand_uid"):
        v.pop(k, None)
    v.update(status_grund=grund, status_utc=jetzt())


def _lage_zeigen(quelle, ziel, lage):
    worte = {"da": "Mail liegt noch dort", "fehlt": "Mail liegt nicht mehr dort",
             "anderer Inhalt": "an dieser Stelle liegt eine andere Mail",
             "nicht lesbar": "der Server liefert die Mail nicht",
             "unbekannt": "nicht prüfbar, Ordner fehlt oder wurde ersetzt"}
    print(f"   {quelle}: {worte[lage['quelle']]}")
    n = len(lage["kopien"])
    zusatz = "" if lage["vollstaendig"] else f" (nur die neuesten {MAX_KLAER_LESEN} oder nicht alle lesbar)"
    print(f"   {ziel}: " + ("keine gleiche Mail" if not n else "1 gleiche Mail" if n == 1 else f"{n} gleiche Mails") + zusatz)


RETTUNG_NACHSEHEN = dt.timedelta(days=7)
RETTUNG_LESEN = 50  # So viele noch unbekannte INBOX-Mails je Lauf. Mehr würde pruefen aufhalten.


def _versuchte_rettungen(z):
    """Freigaben, deren MOVE als nicht ausgeführt gilt, den der Server aber noch verspätet ausführen könnte."""
    grenze = (dt.datetime.now(dt.timezone.utc) - RETTUNG_NACHSEHEN).isoformat()
    return [(k, f) for k, f in _freigaben(z).items() if _klaerbare_freigabe({**f, "status": "in_arbeit"})
            and f.get("status") in ("offen", "abgebrochen") and f["konto"] == KONTO
            and isinstance(f.get("move_versucht"), dict) and str(f["move_versucht"].get("zeit_utc", "")) >= grenze]


def _verspaetete_rettungen(c, o, z, unklar=None):
    """Verspätet ausgeführte Rettungen und Rückholungen verbuchen, bevor die Mail in der INBOX als neu gilt.

    Liest auf dem Server nur. Liefert die Zahl der verbuchten Vorgänge. Eine bytegleiche Mail gilt als dieselbe:
    Jede neue Zustellung trägt eigene Received-Zeilen. Ließ sich ein Vorgang nicht prüfen, steht danach in der Liste
    unklar (Inhalt, UIDVALIDITY der INBOX, höchste UID vorher). Das hält andere Post nicht auf."""
    zahl, index, gelesen = 0, None, 0
    for k, f in _versuchte_rettungen(z):
        quelle, val, uid, soll = f["ordner"], f["uidvalidity"], f["uid"], f["mail_sha256"]
        try:
            # Liegt die Mail noch in der Quelle, muss die INBOX nicht gelesen werden.
            if quelle not in o or oeffne(c, o, quelle) != val or hole_detail(c, uid, teil="BODY.PEEK[HEADER]") is not None:
                continue
            m = f["move_versucht"]
            inbox_val = oeffne(c, o, "INBOX")
            if inbox_val != m.get("stand_val") or type(m.get("stand_uid")) is not int:
                continue
            index = _lade_uid_index(z) if index is None else index
            treffer = []
            for u in sorted(_uid_suche(c, "Ordnerbestand INBOX", "ALL")):
                if u <= m["stand_uid"]:
                    continue
                h = index.get(f"INBOX|{inbox_val}|{u}")
                if h is None and gelesen < RETTUNG_LESEN:
                    gelesen += 1
                    try:
                        hd = hole_detail(c, u)
                    except MailUnlesbar:
                        continue
                    h = hd and sha(hd["roh"])
                if h == soll:
                    treffer.append(u)
            hd = hole_detail(c, treffer[0]) if len(treffer) == 1 else None
        except (LaufzeitAbgelaufen, Zustandsfehler, imaplib.IMAP4.abort):
            raise
        except (Stopp, imaplib.IMAP4.error):
            # Ordner oder Mail gerade nicht lesbar. Die Freigabe bleibt, der nächste Lauf sieht wieder nach.
            m = f["move_versucht"]
            if unklar is not None and _uid_zahl(m.get("stand_val")) and type(m.get("stand_uid")) is int:
                unklar.append((soll, m["stand_val"], m["stand_uid"]))
            continue
        if not hd or sha(hd["roh"]) != soll or not hd["flags_ok"] or b"\\deleted" in hd["flags"]:
            continue
        neu_uid = treffer[0]
        _rettung_verbuchen(z, f["aktion"], k, quelle, val, uid, soll, _rettung_angaben(hd["roh"]), (inbox_val, neu_uid),
                           _servername(o, quelle))
        print(f"Frühere {'Rettung' if f['aktion'] == 'retten' else 'Rückholung'} aus „{quelle}“ (UID {uid}) wurde verspätet "
              f"ausgeführt und ist jetzt verbucht (INBOX UID {neu_uid}).")
        zahl += 1
    return zahl


def cmd_klaeren(a, z):
    """Abgebrochene Bewegungen abschließen. Liest nur, bewegt nichts und sendet nichts.

    Eindeutige Fälle klärt der Befehl selbst. Die übrigen nur mit --vorgang und --als, nach Angabe des Nutzers."""
    if a.anker:
        if a.vorgang is not None or a.als is not None:
            raise Stopp("--anker steht allein, ohne --vorgang und --als. Nichts geändert.")
        return _anker_klaeren(z)
    if (a.vorgang is None) != (a.als is None):
        raise Stopp("--vorgang und --als gehören zusammen. Nichts geändert.")
    with sperre(z):
        verlauf = lade(z / "Verlauf.json", {})
        transfers = [(k, v) for k, v in verlauf.items() if isinstance(v, dict)
                     and (v.get("transfer") is not None or v.get("status") == "in_arbeit")]
        freigaben = [(k, f) for k, f in _freigaben(z).items() if isinstance(f, dict)
                     and f.get("aktion") in ("retten", "zurueckholen") and f.get("status") == "in_arbeit"]
        if a.vorgang is not None:
            transfers = [x for x in transfers if x[0] == a.vorgang]
            freigaben = [x for x in freigaben if x[0] == a.vorgang]
            if not transfers and not freigaben:
                raise Stopp("Diesen ungeklärten Vorgang gibt es nicht. Nichts geändert.")
        if a.vorgang is None:
            for k in _offene_abmeldungen(z):
                print(f"Eine Abmeldung ist ungeklärt, klaeren schließt sie nicht ab. Den Nutzer nach dem Ergebnis fragen, dann: "
                      f"abmelden --klaeren --freigabe {k} --als nicht_gesendet|angenommen.")
        if not transfers and not freigaben and not (
                _versuchte_rettungen(z) or _versuchte_umraeumungen(z) or _umraeum_reste(verlauf)):
            print("Keine Bewegung zu klären." if _offene_abmeldungen(z) else "Nichts zu klären.")
            return 0
        offen = 0
        with sitzung(z, frist=False) as c:
            o = ordnerliste(c)
            unklar = []
            nachgeholt = _verspaetete_rettungen(c, o, z, unklar) + len(_verspaetete_umraeumungen(c, o, z)) if a.vorgang is None else 0
            if unklar:
                print(f"{len(unklar)} frühere Rettung(en) oder Rückholung(en) gerade nicht prüfbar: Ordner oder Mail nicht lesbar. "
                      "Nichts geändert. Die nächsten Läufe sehen wieder nach, höchstens sieben Tage lang.")
            if a.vorgang is None and not nachgeholt and not transfers and not freigaben:
                print("Sonst nichts zu klären." if unklar else "Nichts zu klären.")
                return 0
            verlauf = lade(z / "Verlauf.json", {})
            transfers = [(k, verlauf[k]) for k, _ in transfers if k in verlauf]
            for art, k, v in [("t", k, v) for k, v in transfers] + [("f", k, v) for k, v in freigaben]:
                transfer = art == "t"
                eigen = bool(_eigener_eintrag(v)) if transfer else v.get("konto") == KONTO
                klaerbar = _klaerbarer_transfer(v) if transfer else _klaerbare_freigabe(v)
                umraeumung = _umraeumung(v) if transfer else None
                if umraeumung and klaerbar:
                    # Ein Ordner, der nur gleich aussieht oder inzwischen anders heißt, belegt nichts.
                    klaerbar = all(n not in o or _servername(o, n) == umraeumung[s] for n, s in
                                   ((v["ordner"], "quelle_server"), (v["transfer"]["ziel"], "ziel_server")))
                quelle = v.get("ordner")
                ziel = (v.get("transfer") or {}).get("ziel") if transfer and klaerbar else "INBOX"
                if transfer:
                    print(f"- {v.get('von', '')[:60]} | {v.get('betreff', '')[:80]}")
                else:
                    print(f"- {'Rettung' if v['aktion'] == 'retten' else 'Rückholung'} aus „{quelle}“, UID {v.get('uid')}")
                print(f"   Vorgang: {k}")
                if not eigen:
                    print("   Gehört zu einem anderen Konto. Mit diesem Konto klären.")
                    offen += 1
                    continue
                lage, status, grund, stelle = None, "fehler", "", None
                soll = verlauf_hash(k, v) if transfer else v.get("mail_sha256")
                if klaerbar and ziel in o:
                    if transfer:
                        try:
                            status, grund, stelle = _klaere_transfer(c, o, z, verlauf, k, v)
                        except Stopp:
                            pass  # Nicht eindeutig lesbar. Die Lage unten zeigt, was noch feststeht.
                    else:
                        lage = _bewegungslage(c, o, quelle, v["uidvalidity"], v["uid"], soll, ziel,
                                              v.get("ziel_stand_val"), v.get("ziel_stand_uid"))
                        status = {"angekommen": "verschoben", "nicht_bewegt": "nicht_bewegt"}.get(lage["urteil"], "fehler")
                        if status == "verschoben":
                            stelle = lage["ziel_val"], lage["kopien"][0][0]
                        elif status == "nicht_bewegt":
                            stand = v.get("ziel_stand_uid")
                            stelle = lage["ziel_val"], stand if isinstance(stand, int) else lage["hoechste_uid"]
                if status == "fehler":
                    moeglich = ["erledigt"]
                    if klaerbar and ziel in o:
                        # Für den Nutzer zählen alle gleichen Mails im Ziel, auch ältere.
                        lage = _bewegungslage(c, o, quelle, v["uidvalidity"], v["uid"], soll, ziel)
                        _lage_zeigen(quelle, ziel, lage)
                        if lage["quelle"] == "fehlt" and lage["kopien"]:
                            moeglich.insert(0, "angekommen")
                        elif lage["quelle"] == "da":
                            moeglich.insert(0, "nicht_bewegt")
                    else:
                        print("   Zielordner fehlt oder der Nachweis ist unvollständig.")
                    if a.als is None:
                        print(f"   Nicht eindeutig. Den Nutzer fragen, dann --vorgang mit --als {'|'.join(moeglich)}.")
                        offen += 1
                        continue
                    if a.als not in moeglich:
                        raise Stopp(f"--als {a.als} widerspricht dem Stand auf dem Server. Möglich: {', '.join(moeglich)}. "
                                    "Nichts geändert.")
                    status = {"angekommen": "verschoben"}.get(a.als, a.als)
                    grund = f"geklärt durch {NUTZER} als {a.als}"
                    if status == "verschoben":
                        stelle = lage["ziel_val"], lage["kopien"][-1][0]
                    elif status == "nicht_bewegt":
                        # Was jetzt im Ziel liegt, zählt nicht. Nur Neueres belegt einen verspäteten MOVE.
                        stelle = lage["ziel_val"], lage["hoechste_uid"]
                    v["klaerung"] = {"als": a.als, "durch": NUTZER, "zeit_utc": jetzt()}
                elif a.als is not None:
                    print("   Auf dem Server eindeutig, die Angabe --als wurde nicht gebraucht.")
                if umraeumung:
                    if status == "nicht_bewegt":
                        _verspaetet_merken(z, k, v, stelle)
                    _umraeum_buchen(verlauf, k, v, status, grund, stelle)
                    schreibe(z / "Verlauf.json", verlauf)
                    if status in ("verschoben", "zurueckgelegt"):
                        _versuche_abschliessen(z, v)
                elif transfer:
                    _buche_transfer(v, o, status, grund, stelle)
                    schreibe(z / "Verlauf.json", verlauf)
                elif status == "verschoben":
                    hd = next(hd for u, hd in lage["kopien"] if u == stelle[1])
                    _rettung_verbuchen(z, v["aktion"], k, quelle, v["uidvalidity"], v["uid"], soll,
                                       _rettung_angaben(hd["roh"]), stelle, _servername(o, quelle))
                    verlauf = lade(z / "Verlauf.json", {})
                else:
                    if status == "nicht_bewegt":
                        _merke_versuch(v, stelle, ziel)
                    _setze_freigabe_status(z, k, "abgebrochen" if status == "nicht_bewegt" else "erledigt",
                                           grund=grund or "MOVE hat nicht stattgefunden",
                                           **{n: v[n] for n in ("klaerung", "move_versucht") if n in v})
                print("   Geklärt: " + {"verschoben": f"Mail ist in „{ziel}“ angekommen.",
                                        "nicht_bewegt": f"Mail wurde nicht bewegt und liegt in „{quelle}“.",
                                        "zurueckgelegt": f"Mail wurde nach „{quelle}“ zurückgelegt.",
                                        "erledigt": "abgeschlossen, das Programm bewegt sie nicht mehr."}[status])
        if offen:
            print(f"{offen} Vorgang/Vorgänge weiter ungeklärt. Nichts bewegt.")
    return 1 if offen else 0


# ---------- Gebundene Freigaben (Fund 4) ----------
def _freigabe_abgeschlossen(fid, f, verlauf):
    """Rettung oder Rückholung ist erfolgt, nur das Entfernen der Freigabe ist gescheitert.

    Belegt durch den eigenen Verlaufseintrag mit dieser Freigabe-ID, Quelle, Ziel, Inhalt und Konto."""
    if (not isinstance(f, dict) or f.get("aktion") not in ("retten", "zurueckholen")
            or f.get("status") != "in_arbeit" or not isinstance(f.get("konto"), str) or f.get("ziel") != "INBOX"):
        return False
    quelle = instanz_id(f.get("ordner"), f.get("uidvalidity"), f.get("uid"), f.get("mail_sha256"))
    soll_status = "gerettet" if f["aktion"] == "retten" else "zurueckgeholt"
    k_hash = sha(f["konto"].casefold().encode("utf-8"))
    return any(isinstance(v, dict) and v.get("freigabe") == {"id": fid, "quelle": quelle}
               and v.get("status") == soll_status and v.get("ordner") == "INBOX"
               and v.get("sha256") == f.get("mail_sha256") and v.get("konto_hash") == k_hash
               for v in verlauf.values())


def _freigaben(z):
    """Freigaben ohne die, deren Aktion nachweislich abgeschlossen ist."""
    reg, verlauf = lade(z / "Freigaben.json", {}), lade(z / "Verlauf.json", {})
    if not isinstance(reg, dict) or not isinstance(verlauf, dict):
        raise Stopp("Freigaben.json oder Verlauf.json hat ein unerwartetes Format.")
    return {k: f for k, f in reg.items() if not _freigabe_abgeschlossen(k, f, verlauf)}


def cmd_freigabe_verwerfen(a, z):
    """Eine ungenutzte Freigabe aus einem Probelauf verwerfen. Begonnene Aktionen bleiben gesperrt."""
    with sperre(z):
        reg = lade(z / "Freigaben.json", {})
        f = reg.get(a.freigabe)
        if not isinstance(f, dict):
            raise Stopp(f"Freigabe {a.freigabe} gibt es nicht. Nichts geändert.")
        if f.get("konto") != KONTO:
            raise Stopp("Die Freigabe gehört zu einem anderen Konto. Nichts geändert.")
        if f.get("status", "offen") != "offen":
            raise Stopp(f"Nur ungenutzte Freigaben (status offen) lassen sich verwerfen. Diese hat status "
                        f"{f.get('status')}. Nichts geändert.")
        if f.get("move_versucht"):
            f.update(status="abgebrochen", grund="verworfen")  # Ein früherer MOVE derselben Mail kann noch ankommen.
        else:
            del reg[a.freigabe]
        schreibe(z / "Freigaben.json", reg)
    print(f"Freigabe {a.freigabe} verworfen. Nichts verschoben und nichts gesendet.")
    return 0


def _offene_abmeldungen(z):
    """Freigaben abgebrochener Abmeldungen dieses Kontos. Nur abmelden --klaeren schließt sie ab."""
    return [k for k, f in _freigaben(z).items() if (f.get("konto"), f.get("aktion")) == (KONTO, "abmelden")
            and f.get("status") in ("in_arbeit", "unklar")]


def _erstelle_freigabe(z, aktion, ordner, val, uid, mail_sha, ziel):
    reg = lade(z / "Freigaben.json", {})
    erledigt = set(reg) - set(_freigaben(z))
    versucht = None
    for key in erledigt:
        del reg[key]  # Rettung oder Rückholung abgeschlossen, Freigabe nur nicht entfernt.
    for key, alt in list(reg.items()):
        if (alt.get("konto"), alt.get("aktion"), alt.get("ordner"), alt.get("uidvalidity"),
                alt.get("uid"), alt.get("mail_sha256")) != (KONTO, aktion, ordner, val, uid, mail_sha):
            continue
        if alt.get("status") == "unklar" or (aktion == "abmelden" and alt.get("status") == "in_arbeit"):
            raise Stopp(f"Letzter Versuch ungeklärt (status={alt['status']}, Freigabe-ID {key}). "
                        f"Erst Ergebnis prüfen und mit 'abmelden --klaeren --freigabe {key} "
                        "--als nicht_gesendet|angenommen' klären.")
        if alt.get("status") == "in_arbeit":
            raise Stopp("Letzter Versuch ungeklärt (in_arbeit). Erst klaeren ausführen.")
        versucht = alt.get("move_versucht") or versucht
        del reg[key]
    fid = secrets.token_hex(16)
    reg[fid] = {
        "konto": KONTO,
        "aktion": aktion,
        "ordner": ordner,
        "uidvalidity": val,
        "uid": uid,
        "mail_sha256": mail_sha,
        "ziel": ziel,
        "status": "offen",
        "erstellt_utc": jetzt(),
    }
    if versucht:
        reg[fid]["move_versucht"] = versucht  # Der frühere MOVE derselben Mail kann noch ankommen.
    schreibe(z / "Freigaben.json", reg)
    return fid


def _pruefe_freigabe(z, fid, aktion, ordner, val, uid, mail_sha, ziel):
    if not fid:
        raise Stopp("Für --ausfuehren ist eine gültige --freigabe aus dem Probelauf erforderlich.")
    reg = lade(z / "Freigaben.json", {})
    f = reg.get(fid)
    if not f:
        raise Stopp(f"Freigabe {fid} existiert nicht oder wurde bereits verwendet.")
    if f.get("status", "offen") != "offen":
        raise Stopp(f"Freigabe {fid} ist bereits in Bearbeitung oder abgeschlossen (status={f.get('status')}). Bitte Zustand prüfen und ggf. neu freigeben.")
    soll = {"konto": KONTO, "aktion": aktion, "ordner": ordner, "uidvalidity": val, "uid": uid, "mail_sha256": mail_sha, "ziel": ziel}
    for k, v in soll.items():
        if f.get(k) != v:
            raise Stopp(f"Freigabe {fid} stimmt nicht mit aktuellem Stand überein ({k} geändert). Bitte neuen Probelauf ausführen.")
    return reg


def _markiere_freigabe_in_arbeit(z, fid, **zusatz):
    reg = lade(z / "Freigaben.json", {})
    if fid in reg:
        reg[fid]["status"] = "in_arbeit"
        reg[fid]["gestartet_utc"] = jetzt()
        reg[fid].update(zusatz)
        schreibe(z / "Freigaben.json", reg)


def _setze_freigabe_status(z, fid, status, **zusatz):
    reg = lade(z / "Freigaben.json", {})
    if fid in reg:
        reg[fid]["status"] = status
        reg[fid]["beendet_utc"] = jetzt()
        reg[fid].update(zusatz)
        schreibe(z / "Freigaben.json", reg)


def _verbrauche_freigabe(z, fid):
    reg = lade(z / "Freigaben.json", {})
    if fid in reg:
        del reg[fid]
        schreibe(z / "Freigaben.json", reg)


def _rettung_angaben(roh):
    """Alles, was am Inhalt scheitern kann. Vor der Freigabe aufrufen, nach dem MOVE wird nur noch gespeichert."""
    try:
        mail, inhalt = zerlege(roh)
        echt, anhaenge = _inhalt_echtheit(mail, inhalt), bool(inhalt["anhaenge"])
        von, _, betreff = _anzeigekopf(mail, inhalt["lesehinweise"])
        unlesbar = ""
    except Lesezeitgrenze:
        raise
    except Exception as ex:
        ersatz = _mailangaben_unlesbar(roh, ex)
        von, betreff = ersatz["von"], ersatz["betreff"]
        echt, anhaenge = ersatz["echtheit"], True
        unlesbar = ersatz["lesehinweise"][0] + " Anhänge bleiben gesperrt."
    return {"von": von, "betreff": betreff, "echt": echt, "anhaenge": anhaenge, "unlesbar": unlesbar}


def _rettung_verbuchen(z, aktion, fid, quelle, val, uid, h, angaben, stelle, servername, alarm=None):
    """Erfolgte Rettung oder Rückholung in Verlauf und Lernregeln festhalten, danach die Freigabe entfernen."""
    ziel_status = "gerettet" if aktion == "retten" else "zurueckgeholt"
    grund_text = f"auf Wunsch von {NUTZER} " + ("aus Junk in INBOX gerettet" if aktion == "retten" else "zurückgeholt")
    echt = angaben["echt"]
    verlauf = lade(z / "Verlauf.json", {})
    lern = _lern_laden(z, verlauf)
    lern_vorher = json.loads(json.dumps(lern))
    alt_k, alt = verlauf_nach_instanz_oder_hash(verlauf, servername, val, uid, h)
    if _eigener_eintrag(alt) is None and aktion == "zurueckholen":
        # Nach verschieben steht die Mail unter ihrer Quelle im Verlauf, der Zielort in ziel_*.
        alt_k, alt = next(((k, v) for k, v in verlauf.items()
                           if isinstance(v, dict) and _eigener_eintrag(v) and v.get("status") == "verschoben"
                           and (v.get("ziel_ordner"), v.get("ziel_uidvalidity"), v.get("ziel_uid")) == (quelle, val, uid)
                           and _ziel_passt(v, servername)
                           and verlauf_hash(k, v) == h), (alt_k, alt))
    alt = _eigener_eintrag(alt) or {"sha256": h, "von": angaben["von"], "betreff": angaben["betreff"], "art": "sonstiges"}
    neu_val, neu_uid = stelle
    neu_iid = instanz_id("INBOX", neu_val, neu_uid, h)
    quelle_iid = instanz_id(quelle, val, uid, h)
    neu_e = {**alt, "konto_hash": _konto_hash(), "sha256": h, "ordner": "INBOX", "uidvalidity": neu_val, "uid": neu_uid,
             "entscheidung": "behalten", "status": ziel_status, "grund": grund_text, "status_utc": jetzt(),
             "freigabe": {"id": fid, "quelle": quelle_iid}}
    for k in ("zielordner", "sortierung", "ziel_ordner", "ziel_ordner_server", "ziel_uidvalidity", "ziel_uid", "rueck_uidvalidity", "rueck_uid",
              "status_grund", "quellalarm", "transfer", "lern_token", "nicht_lesbar", "move_versucht", "klaerung"):
        neu_e.pop(k, None)
    if angaben["unlesbar"]:
        neu_e["nicht_lesbar"] = True
    # Alte Prüflisten nennen die frühere Stelle. Dort wird die Mail nicht neu entschieden.
    frueher = [k for k in (*(alt.get("fruehere_instanzen") or []), alt_k, instanz_id(servername, val, uid, h))
               if isinstance(k, str) and "|" in k and k != neu_iid]
    neu_e["fruehere_instanzen"] = list(dict.fromkeys(frueher))[-20:]
    if alarm:
        neu_e["quellalarm"] = alarm
        neu_e["status_grund"] = alarm["meldung"]
    if angaben["anhaenge"]:
        neu_e["anhaenge_status"] = "offen" if anhaenge_erlaubt(echt) else "gesperrt"
    if alt_k and alt_k != neu_iid and alt_k in verlauf:
        del verlauf[alt_k]
    verlauf[neu_iid] = neu_e
    if echtheit_voll(echt) and echt["originaldomain"]:
        _lernregel_anpassen(lern, echt["originaldomain"], "behalten", neu_e.get("art", "sonstiges"),
                            alt.get("entscheidung"), alt.get("art"), grund_text)
    _verlauf_und_lern_speichern(z, verlauf, lern, lern_vorher, [neu_iid])
    _verbrauche_freigabe(z, fid)


def _in_inbox_retten_oder_zurueckholen(a, z, quell_ordner, aktion, quell_attr=None):
    with sperre(z), sitzung(z, frist=False) as c:
        if _offene_mailfreigabe(z) or any(v.get("transfer") is not None or v.get("status") == "in_arbeit"
                                         for v in lade(z / "Verlauf.json", {}).values()):
            raise Stopp("Eine frühere Bewegung ist ungeklärt (in_arbeit). Erst klaeren ausführen. Nichts verschoben.")
        o = ordnerliste(c)
        _verspaetete_rettungen(c, o, z)
        quell_real = finde_ordner(o, quell_ordner, quell_attr) or quell_ordner
        if aktion == "zurueckholen":
            pruefe_ordner(o, quell_real)  # kein Systemordner, keine abweichende Schreibweise
        val = oeffne(c, o, quell_real)
        if aktion == "zurueckholen":
            _testmail_sperre(z, quell_real, val, a.uid)
        roh, _, _ = hole(c, a.uid)
        if roh is None:
            raise Stopp(f"UID {a.uid} gibt es in „{quell_real}“ nicht.")
        h = sha(roh)
        angaben = _rettung_angaben(roh)
        _testmail_sperre(z, quell_real, val, a.uid, h)  # auch nach einer Verschiebung in Junk
        if _testmail_vorlage(roh) or _von_testadresse(roh):  # aus einem früheren Test oder ohne Nachweis
            raise Stopp("Das ist eine Testmail für den MOVE-Nachweis, sie bleibt liegen. Nichts verschoben. "
                        "Den nächsten Handgriff nennt klaeren --anker.")
        _stopp_bei_pause(z, h)
        print(f"{angaben['von']} | {angaben['betreff']}")
        if angaben["unlesbar"]:
            print("Hinweis: " + angaben["unlesbar"])
        if not a.ausfuehren:
            fid = _erstelle_freigabe(z, aktion, quell_real, val, a.uid, h, "INBOX")
            print(f"Probelauf, nichts verschoben. Freigabe-ID: {fid} (Konto {KONTO}, {quell_real} UIDVALIDITY={val} UID={a.uid}, Ziel INBOX)")
            return 0
        if not hat_move(c):
            raise Stopp("Server meldet kein atomares MOVE und es fehlt ein gültiger Nachweis. Nichts verschoben.")
        _pruefe_freigabe(z, a.freigabe, aktion, quell_real, val, a.uid, h, "INBOX")
        _markiere_freigabe_in_arbeit(z, a.freigabe)
        info_move = {}
        try:
            inbox_val = oeffne(c, o, "INBOX")
            # Stand in der INBOX vor dem MOVE, damit klaeren einen Abbruch später allein durch Lesen auflösen kann.
            _markiere_freigabe_in_arbeit(z, a.freigabe, ziel_stand_val=inbox_val,
                                         ziel_stand_uid=max(_uid_suche(c, "Ordnerbestand INBOX", "ALL"), default=0))
            status, grund, z_info = verschiebe(c, o, quell_real, "INBOX", a.uid, val, h,
                                                status_info=info_move, ziel_val_soll=inbox_val)
        except (Stopp, imaplib.IMAP4.error, OSError) as ex:
            if not info_move.get("move_gesendet"):
                _setze_freigabe_status(z, a.freigabe, "abgebrochen", grund=str(ex) if isinstance(ex, Stopp) else type(ex).__name__)
            else:
                print("Verbindung während der Bewegung abgebrochen. Mit klaeren den Verbleib prüfen.")
            raise
        print(f"{status} {grund}".strip())
        if status == "verschoben":
            alarm = info_move.get("quellalarm")
            _rettung_verbuchen(z, aktion, a.freigabe, quell_real, val, a.uid, h, angaben, z_info or (val, a.uid),
                               _servername(o, quell_real), alarm)
            if alarm:
                print(f"ALARM: Quellordner nach MOVE unerwartet verändert. {NUTZER} melden.")
                return 1
            return 0
        if not info_move.get("move_gesendet"):
            _setze_freigabe_status(z, a.freigabe, "abgebrochen", grund=grund)
        else:
            print("Nicht eindeutig bestätigt. Mit klaeren den Verbleib prüfen.")
        return 1


def _testmail_sperre(z, ordner, val, uid, digest=None):
    """Die Testmail des MOVE-Nachweises bewegt nur zielordner --umziehen.

    Erkannt wird sie an jeder Stelle, die der Nachweis kennt (offener Test, bestätigter Standort,
    beide Seiten eines offenen Umzugs) und mit digest auch am Inhalt, etwa nach einer neuen UID.
    """
    p = z / "MoveNachweis.json"
    if not p.exists() and not p.is_symlink():
        return
    d = lade(p, {})
    try:
        hashes = {d["sha256"], d.get("server_sha256", d["sha256"])}
        orte = set()
        if d.get("phase") in ("vor_hinweg", "append_bestaetigt"):
            orte.add((testordner(), d["ziel_val"], d["append_uid"]))
        elif d.get("phase") == "bestaetigt":
            st = _standort(d)
            orte.add((testordner(), st["ordner_val"], st["uid"]))
        u = d.get("umzug")
        if u is not None:
            orte.add((u["von"], u["von_val"], u["uid"]))
            if u.get("neue_uid") is not None:
                orte.add((u["nach"], u["nach_val"], u["neue_uid"]))
    except (KeyError, TypeError, AttributeError):
        raise Stopp("MOVE-Nachweis nicht lesbar. Nichts verschoben.") from None
    if (ordner, val, uid) in orte or (digest is not None and digest in hashes):
        raise Stopp("Das ist die Testmail des MOVE-Nachweises. Sie wird nur mit zielordner --umziehen bewegt.")


def cmd_zurueckholen(a, z):
    verlauf = lade(z / "Verlauf.json", {})
    if (_versuchte_umraeumungen(z) or _umraeum_reste(verlauf) or _umraeumung_offen(verlauf)
            or any(v.get("status") == "umgeraeumt" and v.get("uid") == a.uid for v in verlauf.values())):
        ergebnis = _zurueck_zur_herkunft(a, z)
        if ergebnis is not None:
            return ergebnis
    quelle = unicodedata.normalize("NFC", a.ordner or ZIEL)  # Einstellungen stehen immer in dieser Form.
    if quelle not in dict.fromkeys((ZIEL, testordner(), *FRUEHERE_ZIEL)):
        raise Stopp("zurueckholen nur aus dem Zielordner oder einem früheren Zielordner.")
    return _in_inbox_retten_oder_zurueckholen(a, z, quelle, "zurueckholen")


def cmd_retten(a, z):
    return _in_inbox_retten_oder_zurueckholen(a, z, "Junk", "retten", quell_attr=b"\\junk")


# ---------- Nachträglich umräumen ----------
# Journal: Während der Bewegung steht unter der Quelle ein eigener Eintrag mit "umraeumen" (Aktion, früherer Eintrag,
# Namen auf dem Server) und "transfer". Er trägt keine Entscheidung, damit verschieben und sortieren ihn nie abschließen.
# Danach steht die Mail mit status "umgeraeumt" und "herkunft" an ihrem neuen Ort. "frueherer_stand" ist der Eintrag von
# vorher. zurueckholen setzt ihn wieder ein.
_POSTFACH_ENTFERNT = ({b"\\trash"}, {"deleted messages", "trash", "papierkorb"})
_POSTFACH_SPAM = ({b"\\junk"}, {"junk", "spam"})
_POSTFACH_ENTWURF = ({b"\\drafts"}, {"drafts", "entwürfe"})
_POSTFACH_GESENDET = ({b"\\sent"}, {"sent messages", "sent", "gesendet"})
_SAMMELANSICHT = ({b"\\all", b"\\flagged", b"\\important"}, set())
_VERSPAETET_DATEI = "Umraeumen.json"  # nicht ausgeführte MOVE, die der Server noch nachholen könnte
_MAX_INSTANZEN = 3 * MAX_VERSCHIEBEN
_UMRAEUM_WEG = ("zielordner", "sortierung", "ziel_ordner", "ziel_ordner_server", "ziel_uidvalidity", "ziel_uid",
                "ziel_stand_val", "ziel_stand_uid", "rueck_uidvalidity", "rueck_uid", "status_grund", "quellalarm",
                "transfer", "move_versucht", "klaerung", "freigabe", "umraeumen")


def _umraeumung(v):
    """Angaben zu einer begonnenen Umräumung oder None."""
    u = v.get("umraeumen") if isinstance(v, dict) else None
    return u if isinstance(u, dict) and v.get("transfer") is not None else None


def _umraeumung_offen(verlauf):
    return any(_umraeumung(v) for v in verlauf.values())


def _ist_rueckweg(v):
    return (_umraeumung(v) or {}).get("aktion") == "zurueckholen"


def _listenname(o, server):
    """Name in der Ordnerliste zu genau diesem Namen auf dem Server oder None. Ein gleich aussehender zählt nicht."""
    return next((n for n in o if _servername(o, n) == server), None)


def _gehoert_zu(o, name, art):
    """Ist das der Systemordner dieser Art oder liegt der Ordner darunter? Am Merkmal des Servers oder am Namen."""
    merkmale, namen = art
    if name == "INBOX":
        return False
    # Der Name zählt auch, wenn der Server zu einem Unterordner die Zeile des oberen Ordners weglässt.
    return o.teile[name][0].casefold() in namen or any(
        o[w][1] & merkmale and o.leitung[name][:len(o.leitung[w])] == o.leitung[w] for w in o if w != "INBOX")


def _pruefe_umraeum_ziel(o, name):
    """Stoppt, wenn dieser Ordner kein Ziel für umraeumen ist."""
    sperre_text = f"„{name}“ ist kein Ziel für umraeumen: "
    if name.casefold() == "inbox":
        raise Stopp(sperre_text + "Im Posteingang gälte die Mail wieder als neu. Dorthin führt nur zurueckholen. Nichts geändert.")
    teile = o.teile[name]
    if any(t.casefold() in _NIE_THEMA for t in teile):
        raise Stopp(sperre_text + "„Zugangsdaten“ ist nie Ziel. Nichts geändert.")
    ober = [w for w in o if w != "INBOX" and o.leitung[name][:len(o.leitung[w])] == o.leitung[w]]
    if (teile[0].casefold() in _RESERVIERTE_ORDNER - {"inbox"} or any(o[w][1] & _SYSTEMMERKMALE for w in ober)
            or name in _papierkorb(o)):
        raise Stopp(sperre_text + "Er ist ein Systemordner oder liegt darunter. Nichts geändert.")
    if o[name][1] & {b"\\noselect", b"\\nonexistent"}:
        raise Stopp(sperre_text + "Er enthält nur Unterordner und kann keine Mails aufnehmen. Nichts geändert.")
    pruefe_ordner(o, name)


def _umraeum_quelle_gesperrt(o, name):
    """Grund, warum aus diesem Ordner nichts umgeräumt wird, sonst ''."""
    if any(t.casefold() in _NIE_THEMA for t in o.teile[name]):
        return "„Zugangsdaten“ ist gesperrt"
    if name in _papierkorb(o) or _gehoert_zu(o, name, _POSTFACH_ENTFERNT):
        return "aus dem Papierkorb wird nichts umgeräumt"
    if _gehoert_zu(o, name, _POSTFACH_SPAM):
        return "aus dem Spamordner holt nur retten eine Mail"
    if _gehoert_zu(o, name, _POSTFACH_ENTWURF):
        return "Entwürfe bleiben liegen"
    if _gehoert_zu(o, name, _SAMMELANSICHT):
        return "das ist eine Sammelansicht, kein eigener Ordner"
    if o[name][1] & {b"\\noselect", b"\\nonexistent"}:
        return "er enthält nur Unterordner"
    return ""


def _umraeum_ziel_bereit(c, o, z, name, *, merken):
    """UIDVALIDITY des Ziels. Für den Zielordner und Themenordner gelten die gemerkten Kennungen."""
    _pruefe_umraeum_ziel(o, name)
    thema = next((n for n in THEMENORDNER if n in _rufnamen(o, name)), None)
    if name == ZIEL:
        befund = _ziel_befund(z, oeffne(c, o, name), _servername(o, name))
        if befund:
            raise Stopp(f"{befund} Nichts verschoben. Der Nutzer prüft den Ordner, nach seinem Ja mit zielordner bestätigen.")
        if merken:
            ziel_bestaetigen(c, o, z)
    elif thema is not None:
        if merken:
            _thema_bereit(c, o, z, thema, anlegen=False)
        else:
            _pruefe_trennzeichen(o, thema)
            alt = _themen_kennungen(z).get(thema)
            if alt is not None and (alt != oeffne(c, o, name)
                                    or _themen_server(z).get(thema, _servername(o, name)) != _servername(o, name)):
                raise Stopp(f"Themenordner „{thema}“ wurde ersetzt. Nichts verschoben. Der Nutzer prüft den Ordner, nach "
                            "seinem Ja mit themenordner --bestaetigen bestätigen.")
    return oeffne(c, o, name)


def _schon_zurueckgelegt(c, o, v, soll):
    """(UIDVALIDITY, UID) in der Quelle, wenn das Zurücklegen noch lief, die Antwort aber fehlt. Liest nur."""
    t = v["transfer"]
    if t.get("phase") != "vor_ruecklegen" or not t.get("ziel_uid"):
        return None
    if oeffne(c, o, t["ziel"]) != t.get("ziel_val") or hole_detail(c, t["ziel_uid"], teil="BODY.PEEK[HEADER]") is not None:
        return None
    bestand = _Zielbestand(c, o, v["ordner"])
    bestand.stand(v["uidvalidity"])
    treffer, sicher = bestand.gleiche(v["umraeumen"]["groesse"], soll, v["umraeumen"]["quelle_stand"])
    hd = hole_detail(c, treffer[0]) if len(treffer) == 1 and sicher else None
    return (v["uidvalidity"], treffer[0]) if hd and hd["flags_ok"] and b"\\deleted" not in hd["flags"] else None


def _eintrag_am_ort(verlauf, o, name, val, uid, h):
    """(Schlüssel, Eintrag) der Mail, die jetzt hier liegt. Nach verschieben und sortieren steht der Ort in ziel_*."""
    server = _servername(o, name)
    k, v = verlauf_nach_instanz_oder_hash(verlauf, server, val, uid, h, allow_legacy_hash=False)
    if v is not None:
        return k, v
    return next(((k, v) for k, v in verlauf.items() if v.get("status") in ("verschoben", "einsortiert")
                 and (v.get("ziel_uidvalidity"), v.get("ziel_uid")) == (val, uid) and v.get("ziel_ordner") in _rufnamen(o, name)
                 and _ziel_passt(v, server) and verlauf_hash(k, v) == h), (None, None))


def _groessen(c, liste):
    """{UID: Größe}. Fehlt eine Angabe oder widerspricht sie sich, fehlt die UID."""
    erg, unklar = {}, set()
    for i in range(0, len(liste), 200):
        for teil in ok(c.uid("FETCH", ",".join(map(str, liste[i:i + 200])), "(UID RFC822.SIZE)"), "Größen lesen"):
            teil = b" ".join(x for x in teil if isinstance(x, bytes)) if isinstance(teil, tuple) else teil or b""
            u, g = re.findall(rb"\bUID (\d+)\b", teil), re.findall(rb"\bRFC822\.SIZE (\d+)\b", teil)
            if len(u) == len(g) == 1:
                u, g = int(u[0]), int(g[0])
                if erg.setdefault(u, g) != g:
                    unklar.add(u)
    return {u: g for u, g in erg.items() if u in liste and u not in unklar}


class _Zielbestand:
    """Welche Mails liegen im Ziel? Gelesen werden nur Größen und dann Mails genau gleicher Größe.

    Darauf ist Verlass: hole_detail nimmt keine Mail an, deren Größe von RFC822.SIZE abweicht."""

    def __init__(self, c, o, name):
        self.c, self.o, self.name, self.groessen = c, o, name, {}

    def stand(self, val):
        """Ziel öffnen, neue Größen nachlesen, höchste UID liefern."""
        if oeffne(self.c, self.o, self.name) != val:
            raise ZielErsetzt(f"Zielordner „{self.name}“ wurde während des Laufs ersetzt. Nichts verschoben.")
        alle = _uid_suche(self.c, f"Ordnerbestand {self.name}", "ALL")
        neu = sorted(set(alle) - set(self.groessen))
        self.groessen = {u: g for u, g in {**self.groessen, **_groessen(self.c, neu)}.items() if u in set(alle)}
        self.alle = alle
        return max(alle, default=0)

    def gleiche(self, groesse, h, ab=0):
        """(UIDs mit genau diesem Inhalt, vollständig geprüft?). Nach stand() aufrufen, das Ziel ist noch offen."""
        treffer, sicher = [], all(u in self.groessen for u in self.alle if u > ab)
        for u in self.alle:
            if u > ab and self.groessen.get(u) == groesse:
                try:
                    hd = hole_detail(self.c, u)
                except MailUnlesbar:
                    sicher = False
                    continue
                if hd and sha(hd["roh"]) == h:
                    treffer.append(u)
        return treffer, sicher


def _umraeum_mail(c, o, z, verlauf, name, val, uid, gesendete, ziel, bestand, ziel_val, *, soll=None):
    """Eine Mail lesen und alle Regeln prüfen. Liefert (Grund, warum sie liegen bleibt, oder '', Angaben)."""
    m = {"quelle": name, "uidvalidity": val, "uid": uid, "von": "", "betreff": ""}
    if oeffne(c, o, name) != val:
        return "der Ordner wurde ersetzt (andere Kennung)", m
    try:
        hd = hole_detail(c, uid)
    except MailUnlesbar as ex:
        return f"nicht lesbar ({ex})", m
    if hd is None:
        return "unter dieser UID liegt keine Mail", m
    roh, h = hd["roh"], sha(hd["roh"])
    if soll is not None and h != soll:
        return "unter dieser UID liegt eine andere Mail als in der Vorschau", m
    m.update(sha256=h, groesse=len(roh))
    try:
        angaben = _rettung_angaben(roh)
    except Lesezeitgrenze as ex:
        return f"nicht lesbar ({ex})", m
    k, alt = _eintrag_am_ort(verlauf, o, name, val, uid, h)
    m.update(von=angaben["von"], betreff=angaben["betreff"], alt_k=k, alt=alt)
    if alt is not None and alt.get("art") == "code":
        m["betreff"] = alt.get("betreff", "")
    try:
        _testmail_sperre(z, name, val, uid, h)
    except Stopp as ex:
        return str(ex), m
    if _testmail_vorlage(roh) or _wie_testmail(roh) or _von_testadresse(roh):
        return "das ist eine Testmail des MOVE-Nachweises, sie bleibt liegen", m
    pause = _pausiert(z, h)
    if pause:
        return pause, m
    frei, grund = _pruefe_keine_deleted(c, name)
    if not frei:
        return grund, m
    if not hd["flags_ok"]:
        return "der Server lieferte keine eindeutigen Markierungen", m
    if b"\\flagged" in hd["flags"]:
        return f"von {NUTZER} markiert (Fahne)", m
    if angaben["unlesbar"]:
        return angaben["unlesbar"], m
    if alt is not None:
        if _eigener_eintrag(alt) is None:
            return "gehört in diesem Zustand zu einem anderen Konto", m
        if alt.get("sortierung") == "offen" or (alt.get("entscheidung") == "aussortieren" and alt.get("status") == "offen"):
            return "noch vorgemerkt, erst verschieben oder sortieren ausführen oder die Vormerkung aufheben", m
        if alt.get("anhaenge_status") == "offen":
            return "Anhänge noch offen, erst anhang-fertig", m
    if _gehoert_zu(o, name, _POSTFACH_GESENDET) and not gesendete:
        return "gesendete Mail, nur mit --gesendete", m
    if name == ziel:
        return "liegt schon dort", m
    # Die Ausnahme von der Schutzregel braucht das Merkmal des Servers. Der Schalter oder der Name allein genügt nie.
    m["ohne_echtheit"] = bool(gesendete and b"\\sent" in o[name][1])
    echt = angaben["echt"]
    if _ist_aussortierziel(ziel) and not m["ohne_echtheit"]:
        if echt["urteil"] != "ok":
            return "Echtheit auffällig, kommt nicht in den Zielordner", m
        if IMMER_BEHALTEN.search(echt["originaldomain"]):
            return f"{echt['originaldomain']} wird immer behalten, kommt nicht in den Zielordner", m
    m["ziel_stand"] = bestand.stand(ziel_val)
    gleiche, sicher = bestand.gleiche(len(roh), h)
    if gleiche:
        return "der gleiche Inhalt liegt schon im Ziel", m
    if not sicher:
        return "ob der gleiche Inhalt schon im Ziel liegt, ließ sich nicht sicher feststellen", m
    return "", m


def _wie_testmail(roh):
    """Kopfzeilen einer Testmail, auch wenn der Inhalt nicht mehr Byte für Byte stimmt."""
    try:
        mail = _kopfzeilen(roh)
        von, betreff = kopf(mail, "From").lower(), kopf(mail, "Subject").strip().lower()
    except Exception:
        return False
    return "check@example.invalid" in von and betreff.startswith("muse move test")


def _von_testadresse(roh):
    """Testmail, auch verändert: Ihre Adresse ist wirklich einer der Absender, dazu kommt ihr Betreff oder ihre Kennung.

    Den Absender liest der Mailparser. Anzeigenamen, Kommentare und ähnliche Adressen zählen deshalb nicht."""
    try:
        mail = _kopfzeilen(roh)
        if not any(x.addr_spec.lower() == "check@example.invalid" for von in mail.get_all("From", []) for x in von.addresses):
            return False
        betreff, mid = (" ".join(kopf(mail, n).lower().split()) for n in ("Subject", "Message-ID"))
    except Exception:
        return False
    return "muse move test" in betreff or bool(re.search(r"[a-f0-9]{48}", f"{betreff} {mid}"))


def _umraeum_buchen(verlauf, k, v, status, grund, stelle, alarm=None):
    """Ergebnis einer Umräumung oder ihrer Rückholung in den Verlauf übernehmen. Der Aufrufer speichert.

    Liefert den neuen Schlüssel oder None, wenn für diese Mail danach kein Eintrag mehr nötig ist."""
    u = v["umraeumen"]
    alt_k, alt = u.get("alt_k"), u.get("alt")
    verlauf.pop(k, None)
    if status not in ("verschoben", "zurueckgelegt"):
        if alt_k == k:
            verlauf[k] = alt
        return alt_k
    if status == "zurueckgelegt":
        return _wieder_einsetzen(verlauf, alt_k, alt, u["quelle_server"], stelle, k, grund, alarm)
    verlauf.pop(alt_k, None)
    if u["aktion"] == "zurueckholen":
        kette = alt.get("fruehere_herkunft") or []
        if not kette:
            return _wieder_einsetzen(verlauf, alt.get("frueherer_schluessel"), alt.get("frueherer_stand"), u["ziel_server"],
                                     stelle, k, grund, alarm, alt)
        basis, herkunft, kette = alt, kette[-1], kette[:-1]
        stand_k, stand = alt.get("frueherer_schluessel"), alt.get("frueherer_stand")
    else:
        basis, herkunft = alt or {}, {"ordner": u["quelle_server"], "uidvalidity": v["uidvalidity"], "uid": v["uid"]}
        if basis.get("status") == "umgeraeumt":
            kette = [*(basis.get("fruehere_herkunft") or []), basis["herkunft"]]
            stand_k, stand = basis.get("frueherer_schluessel"), basis.get("frueherer_stand")
        else:
            kette, stand_k, stand = [], alt_k, alt
    val, uid = stelle
    neu_k = instanz_id(u["ziel_server"], val, uid, v["sha256"])
    neu = {**{n: w for n, w in basis.items() if n not in _UMRAEUM_WEG},
           **{n: v[n] for n in ("konto_hash", "sha256", "von", "betreff")},
           "ordner": u["ziel_server"], "uidvalidity": val, "uid": uid, "status": "umgeraeumt", "herkunft": herkunft,
           "fruehere_herkunft": kette, "frueherer_schluessel": stand_k, "frueherer_stand": stand,
           "fruehere_instanzen": _instanzen(basis, alt_k, k), "status_grund": grund, "status_utc": jetzt()}
    if alarm:
        neu["quellalarm"] = alarm
    if v.get("klaerung"):
        neu["klaerung"] = v["klaerung"]
    verlauf[neu_k] = neu
    return neu_k


def _instanzen(eintrag, *schluessel):
    """Frühere Stellen der Mail, damit eine alte Prüfliste sie nicht neu entscheidet. Die erste fällt nie heraus.

    Zwischen zwei pruefen kommen höchstens MAX_VERSCHIEBEN Stellen beim Umräumen dazu und ebenso viele beim Zurückholen."""
    alle = [*((eintrag or {}).get("fruehere_instanzen") or []), *schluessel]
    alle = list(dict.fromkeys(k for k in alle if isinstance(k, str) and "|" in k))
    return alle if len(alle) <= _MAX_INSTANZEN else [alle[0], *alle[1 - _MAX_INSTANZEN:]]


def _wieder_einsetzen(verlauf, k, eintrag, server, stelle, instanz, grund, alarm=None, zuletzt=None):
    """Früheren Eintrag wieder gelten lassen, nur mit der neuen UID im selben Ordner. Ohne früheren Eintrag bleibt keiner:
    Eine nie entschiedene Mail gilt im Posteingang dann wieder als neu."""
    verlauf.pop(k, None)
    if eintrag is None:
        return None
    neu = dict(eintrag)
    for n in ("anhaenge", "anhaenge_status"):  # kann sich am anderen Ort geändert haben
        if zuletzt and n in zuletzt:
            neu[n] = zuletzt[n]
    val, uid = stelle
    if neu.get("status") in ("verschoben", "einsortiert"):
        neu["ziel_uidvalidity"], neu["ziel_uid"], neu["ziel_ordner_server"] = val, uid, server
    else:
        k = instanz_id(server, val, uid, verlauf_hash(k, eintrag))
        neu.update(ordner=server, uidvalidity=val, uid=uid)
    neu["fruehere_instanzen"] = [i for i in _instanzen(zuletzt or eintrag, instanz) if i != k]
    if (verlauf.get(k) or {}).get("entscheidung"):
        # Hier wurde inzwischen neu entschieden, etwa mit Release 16. Die neuere Entscheidung gilt.
        verlauf[k]["fruehere_instanzen"] = [i for i in _instanzen(verlauf[k], *neu["fruehere_instanzen"]) if i != k]
        return k
    neu.update(status_grund=grund, status_utc=jetzt())
    if alarm:
        neu["quellalarm"] = alarm
    verlauf[k] = neu
    return k


def _umraeum_bewegen(c, o, z, verlauf, m, ziel, ziel_val, aktion):
    """Genau eine geprüfte Mail bewegen und verbuchen. Liefert (Status, Grund, Alarm).

    Der Journaleintrag erreicht die Platte erst zusammen mit dem Transfer, unmittelbar vor dem MOVE. Wird nichts gesendet,
    bleibt von ihm nichts übrig. Nach dem Senden bleibt er stehen, bis das Ergebnis gespeichert ist."""
    k = instanz_id(_servername(o, m["quelle"]), m["uidvalidity"], m["uid"], m["sha256"])
    v = {"konto_hash": _konto_hash(), "sha256": m["sha256"], "von": m["von"], "betreff": m["betreff"],
         "ordner": m["quelle"], "uidvalidity": m["uidvalidity"], "uid": m["uid"], "status": "vorbereitet",
         "ziel_stand_val": ziel_val, "ziel_stand_uid": m["ziel_stand"],
         "umraeumen": {"aktion": aktion, "alt_k": m["alt_k"], "alt": m["alt"], "groesse": m["groesse"],
                       "quelle_server": _servername(o, m["quelle"]), "ziel_server": _servername(o, ziel),
                       "ziel": ziel, "stand": [ziel_val, m["ziel_stand"]]}}
    info = {}
    verlauf[k] = v

    def vor_move(uids_quelle):
        # Was jetzt schon in der Quelle liegt, kann später nicht die zurückgelegte Mail sein.
        v["umraeumen"]["quelle_stand"] = max(uids_quelle)
        if aktion == "umraeumen":  # Vor dem Senden gezählt: So zählt die Bewegung auch nach einem Abbruch.
            _zaehle_bewegung(z)
    try:
        status, grund, stelle = verschiebe(
            c, o, m["quelle"], ziel, m["uid"], m["uidvalidity"], m["sha256"], zustand=z, verlauf=verlauf, h_key=k,
            status_info=info, ziel_val_soll=ziel_val, ohne_echtheit=m.get("ohne_echtheit", False),
            rueckweg=aktion == "zurueckholen", vor_move=vor_move)
        if v.get("transfer") is not None and status not in ("verschoben", "zurueckgelegt"):
            return "in_arbeit", grund, None
        alarm = info.get("quellalarm")
        _umraeum_buchen(verlauf, k, v, status, grund, stelle, alarm)
        if status in ("verschoben", "zurueckgelegt"):
            schreibe(z / "Verlauf.json", verlauf)
            with contextlib.suppress(Stopp, OSError):  # verbucht ist verbucht, das Nachsehen räumt sich selbst auf
                _versuche_abschliessen(z, v)
        return status, grund, alarm
    except (Stopp, imaplib.IMAP4.error, OSError) as ex:
        if info.get("move_gesendet"):
            return "in_arbeit", _stoergrund(ex), None
        _umraeum_buchen(verlauf, k, v, "nicht_bewegt", "", None)
        raise


# Ein MOVE, der als nicht ausgeführt geklärt wurde, kann beim Server noch nachkommen. So lange wird nachgesehen, und so lange
# bewegt das Programm Mails mit diesem Inhalt nicht. Es gibt also nie zwei Versuche, von denen jeder angekommen sein könnte.
UMRAEUM_PAUSE = dt.timedelta(hours=24)


def _versuchte_umraeumungen(z, *, fremde=False):
    grenze = (dt.datetime.now(dt.timezone.utc) - UMRAEUM_PAUSE).isoformat()
    return {k: v for k, v in lade(z / _VERSPAETET_DATEI, {}).items() if isinstance(v, dict)
            and (fremde or v.get("konto_hash") == _konto_hash()) and isinstance(v.get("umraeumen"), dict)
            and str(v.get("zeit_utc", "")) >= grenze}


def _pausiert(z, h):
    """Grund, warum die Mail mit diesem Inhalt gerade nicht bewegt wird, sonst ''."""
    zeiten = [v["zeit_utc"] for v in _versuchte_umraeumungen(z).values() if v.get("sha256") == h]
    if not zeiten:
        return ""
    ab = (dt.datetime.fromisoformat(max(zeiten)) + UMRAEUM_PAUSE + dt.timedelta(minutes=1)).astimezone(BERLIN)
    return (f"ein früherer Versuch kam nicht an, der Server könnte ihn noch nachholen. Wieder möglich ab {ab:%d.%m.%Y %H:%M}, "
            "in Mail von Hand jederzeit")


def _stopp_bei_pause(z, h):
    grund = _pausiert(z, h)
    if grund:
        raise Stopp(f"Diese Mail bleibt liegen: {grund}. Nichts verschoben.")


def _ohne_frueheren_spam(z, offen):
    """Für die Vorschau ohne Anmeldung: (was --ausfuehren bewegen kann, Hinweis). Gilt nach dem Stand des letzten pruefen."""
    try:
        spam = _lade_uid_index(z).get("_spamordner")
    except Zustandsfehler:
        spam = None
    if spam is None:  # noch nicht bekannt, dann zeigt die Vorschau alles
        return offen, ""
    bleibt = [(k, v) for k, v in offen if v.get("transfer") is not None or v["ordner"] in ("INBOX", spam)]
    weg = len(offen) - len(bleibt)
    return bleibt, (f"{weg} vorgemerkte Mail(s) liegen weder im Posteingang noch im aktuellen Spamordner "
                    "(Stand: letztes pruefen) und bleiben dort." if weg else "")


def _ohne_pausierte(z, offen):
    """verschieben und sortieren lassen pausierte Mails vorgemerkt und machen mit den übrigen weiter."""
    frei = []
    for k, v in offen:
        grund = _pausiert(z, verlauf_hash(k, v)) if v.get("transfer") is None else ""
        if grund:
            print(f"  {v['ordner']} | {v['von'][:60]} | {v['betreff'][:80]} | bleibt vorgemerkt: {grund}")
        else:
            frei.append((k, v))
    return frei


def _verspaetet_merken(z, k, v, stelle, *, rest=False):
    """rest: aus Release 16 übernommen. Ob die Mail dabei schon zurückgelegt war, ist nicht mehr zu sehen."""
    neu = {n: v[n] for n in ("konto_hash", "sha256", "von", "betreff", "ordner", "uidvalidity", "uid", "umraeumen")}
    neu.update(ziel=v["umraeumen"]["ziel"], stand_val=stelle[0], stand_uid=stelle[1], rest=rest, zeit_utc=jetzt())
    schreibe(z / _VERSPAETET_DATEI, {**_versuchte_umraeumungen(z, fremde=True), k: neu})  # Abgelaufenes entfällt dabei


def _versuche_abschliessen(z, v):
    """Die Mail hat ihre Stelle verlassen. Kein früherer Versuch von dort kann noch ankommen, auch keine Rettung."""
    reg = lade(z / _VERSPAETET_DATEI, {})
    neu = {k: x for k, x in reg.items() if not isinstance(x, dict) or (x.get("konto_hash"), x.get("sha256")) != (v["konto_hash"], v["sha256"])}
    if neu != reg:
        schreibe(z / _VERSPAETET_DATEI, neu)
    stelle = v["umraeumen"]["quelle_server"], v["uidvalidity"], v["uid"], v["sha256"]
    if any(f.get("move_versucht") and (f["ordner"], f["uidvalidity"], f["uid"], f["mail_sha256"]) == stelle
           for _, f in _versuchte_rettungen(z)):
        _freigaben_aufraeumen(z, lambda _, f: f.get("konto") == KONTO and f.get("aktion") in ("retten", "zurueckholen") and stelle == (
            f.get("ordner"), f.get("uidvalidity"), f.get("uid"), f.get("mail_sha256")))


def _rueckkehr_ungeklaert(z, verlauf):
    """[(Inhalt, UIDVALIDITY, höchste UID vorher)]: Diese Mails könnten im Posteingang stehen, weil das Programm sie dorthin
    bewegt hat. pruefen bietet sie nicht als neu an, solange das nicht geklärt ist."""
    erg = []
    for v in (x for x in verlauf.values() if _umraeumung(x) and _eigener_eintrag(x)):
        if "INBOX" in (v["umraeumen"]["quelle_server"], v["umraeumen"]["ziel_server"]):
            erg.append((v["sha256"], None, 0))
    for v in _versuchte_umraeumungen(z).values():
        if v["umraeumen"]["ziel_server"] == "INBOX":
            erg.append((v["sha256"], v["stand_val"], v["stand_uid"]))
        elif v["rest"] and v["umraeumen"]["quelle_server"] == "INBOX":
            erg.append((v["sha256"], v["uidvalidity"], v["umraeumen"]["quelle_stand"]))
    return erg


def _umraeum_reste(verlauf):
    """Umräumungen, die Release 16 als erledigt abgeschlossen hat: Der Transfer ist weg, der Journaleintrag steht noch."""
    return [(k, v) for k, v in verlauf.items() if isinstance(v, dict) and isinstance(v.get("umraeumen"), dict)
            and v.get("transfer") is None and _eigener_eintrag(v)]


def _verspaetete_umraeumungen(c, o, z):
    """Nachträglich ausgeführte Umräumungen verbuchen. Liest auf dem Server nur. Liefert die neuen Schlüssel im Verlauf."""
    gebucht, verlauf = [], lade(z / "Verlauf.json", {})
    reste = _umraeum_reste(verlauf)
    for k, v in reste:  # Der frühere Eintrag gilt wieder. Kam die Mail doch an, findet sie die Suche gleich hier.
        _verspaetet_merken(z, k, v, v["umraeumen"]["stand"], rest=True)
        _umraeum_buchen(verlauf, k, v, "erledigt", "", None)
    if reste:
        schreibe(z / "Verlauf.json", verlauf)
    for k, v in _versuchte_umraeumungen(z).items():
        u, quelle = v["umraeumen"], _listenname(o, v["umraeumen"]["quelle_server"])
        ziel, verlauf = _listenname(o, u["ziel_server"]), lade(z / "Verlauf.json", {})
        if quelle is None or ziel is None or (verlauf.get(k) or {}).get("transfer") is not None:
            continue  # Einen offenen Transfer von derselben Stelle, etwa aus Release 16, schließt zuerst klaeren ab.
        try:
            stelle, status = _nachgeholt(c, o, v, quelle, ziel)
        except (LaufzeitAbgelaufen, imaplib.IMAP4.abort):
            raise
        except (Stopp, imaplib.IMAP4.error):
            continue  # Ordner oder Mail gerade nicht lesbar. Das hält andere Post nicht auf, der Vermerk bleibt.
        if stelle is None:
            continue
        ort = ziel if status == "verschoben" else quelle
        # Der Eintrag kann sich seit dem Versuch geändert haben. Es gilt der heutige.
        alt_k, alt = _eintrag_am_ort(verlauf, o, quelle, v["uidvalidity"], v["uid"], v["sha256"])
        # Release 16 kann die Mail inzwischen selbst bewegt haben. Dann war es nicht der frühere Versuch.
        weg = alt_k == k and (alt or {}).get("status") in ("verschoben", "einsortiert")
        if not weg and _eintrag_am_ort(verlauf, o, ort, *stelle, v["sha256"])[1] is None:
            if u["aktion"] == "zurueckholen" and (alt or {}).get("status") != "umgeraeumt":
                alt_k, alt = u["alt_k"], u["alt"]
            gebucht.append(_umraeum_buchen(verlauf, k, {**v, "umraeumen": {**u, "alt_k": alt_k, "alt": alt}}, status,
                                           _VERSPAETET if status == "verschoben" else "nach Abbruch in Quelle bestätigt", stelle))
            schreibe(z / "Verlauf.json", verlauf)
            if status == "verschoben":
                print(f"Frühere {'Rückholung' if u['aktion'] == 'zurueckholen' else 'Umräumung'} aus „{quelle}“ (UID {v['uid']}) "
                      f"wurde verspätet ausgeführt und ist jetzt verbucht („{ziel}“ UID {stelle[1]}).")
            else:
                print(f"Frühere Umräumung aus „{quelle}“ (UID {v['uid']}) wurde zurückgelegt und ist jetzt verbucht "
                      f"(„{quelle}“ UID {stelle[1]}).")
        _versuche_abschliessen(z, v)
    return gebucht


def _nachgeholt(c, o, v, quelle, ziel):
    """((UIDVALIDITY, UID), "verschoben" oder "zurueckgelegt") eines früheren Versuchs, sonst (None, ""). Liest nur."""
    # Liegt die Mail noch in der Quelle, muss das Ziel nicht gelesen werden.
    if (oeffne(c, o, quelle) != v["uidvalidity"] or hole_detail(c, v["uid"], teil="BODY.PEEK[HEADER]") is not None
            or oeffne(c, o, ziel) != v["stand_val"]):
        return None, ""
    orte = [(ziel, v["stand_val"], v["stand_uid"], "verschoben")]
    if v["rest"] and v["umraeumen"]["aktion"] == "umraeumen":
        orte.append((quelle, v["uidvalidity"], v["umraeumen"]["quelle_stand"], "zurueckgelegt"))
    for name, val, ab, status in orte:
        bestand = _Zielbestand(c, o, name)
        bestand.stand(val)
        treffer, sicher = bestand.gleiche(v["umraeumen"]["groesse"], v["sha256"], ab)
        if not treffer and sicher:
            continue
        hd = hole_detail(c, treffer[0]) if len(treffer) == 1 and sicher else None
        gut = hd and hd["flags_ok"] and b"\\deleted" not in hd["flags"]
        return ((val, treffer[0]), status) if gut else (None, "")
    return None, ""


def _umraeum_eingabe(a):
    """[(Ordner, UID)] aus --datei oder --ordner und --uid. Alles oder nichts."""
    if a.datei is not None:
        if a.ordner is not None or a.uid is not None:
            raise Stopp("--datei steht statt --ordner und --uid. Nichts geändert.")
        try:
            neu = inventar.read(Path(a.datei))
        except OSError as ex:
            raise Stopp(f"Die Datei ist nicht lesbar ({type(ex).__name__}). Pfad prüfen. Nichts geändert.") from None
        except (ValueError, RecursionError):
            raise Stopp("Die Datei ist kein gültiges JSON (UTF-8). Nichts geändert.") from None
        if (not isinstance(neu, list) or not neu
                or not all(isinstance(n, dict) and set(n) == {"ordner", "uid"} and isinstance(n["ordner"], str)
                           and _uid_zahl(n["uid"]) for n in neu)):
            raise Stopp("Die Datei muss eine JSON-Liste sein, je Mail genau ordner (Text) und uid (Zahl). Nichts geändert.")
        return [(n["ordner"], n["uid"]) for n in neu]
    if a.ordner is None or not _uid_zahl(a.uid):
        raise Stopp("Entweder --datei oder --ordner zusammen mit --uid angeben. Nichts geändert.")
    return [(a.ordner, a.uid)]


def _umraeum_freigabe(z, fid):
    f = lade(z / "Freigaben.json", {}).get(fid)
    if not isinstance(f, dict) or f.get("aktion") != "umraeumen":
        raise Stopp(f"Freigabe {fid} gibt es für umraeumen nicht, oder sie wurde schon verwendet. Nichts verschoben. "
                    "umraeumen ohne --ausfuehren zeigt eine neue Vorschau.")
    if f.get("konto") != KONTO:
        raise Stopp("Die Freigabe gehört zu einem anderen Konto. Nichts verschoben.")
    mails = f.get("mails")
    if (f.get("status") != "offen" or not isinstance(f.get("ziel"), str) or not _uid_zahl(f.get("ziel_uidvalidity"))
            or type(f.get("gesendete")) is not bool or not isinstance(mails, list) or not mails
            or not all(isinstance(m, dict) and isinstance(m.get("ordner"), str) and isinstance(m.get("mail_sha256"), str)
                       and _uid_zahl(m.get("uid")) and _uid_zahl(m.get("uidvalidity")) for m in mails)):
        raise Stopp("Die Freigabe ist nicht nutzbar. Nichts verschoben. umraeumen ohne --ausfuehren zeigt eine neue Vorschau.")
    return f


def _freigaben_aufraeumen(z, ausser=lambda k, f: False):
    """Freigaben ohne die nachweislich abgeschlossenen und ohne die mit ausser gewählten. Speichert nur bei Änderung."""
    reg = lade(z / "Freigaben.json", {})
    neu = {k: f for k, f in _freigaben(z).items() if not ausser(k, f)}
    if neu != reg:
        schreibe(z / "Freigaben.json", neu)
    return neu


def _umraeum_zeile(m, zusatz):
    print(f"  {m['quelle']} UID {m['uid']} | {m['von'][:60]} | {m['betreff'][:80]}" + zusatz)


_UMRAEUM_OFFEN = "Eine frühere Bewegung ist ungeklärt. Erst klaeren ausführen. Nichts verschoben."


def cmd_umraeumen(a, z):
    """Mails aus beliebigen Ordnern nach Vorschau und Freigabe in einen anderen Ordner bewegen. Legt nichts an, löscht nichts."""
    if a.ausfuehren:
        if any(x is not None for x in (a.datei, a.ordner, a.uid, a.ziel)) or a.gesendete:
            raise Stopp("--ausfuehren nimmt nur --freigabe. Ziel und Mails stehen in der Freigabe. Nichts verschoben.")
        if not a.freigabe:
            raise Stopp("Für --ausfuehren ist die Freigabe-ID aus der Vorschau nötig. Nichts verschoben.")
        return _umraeumen_ausfuehren(a.freigabe, z)
    if a.freigabe is not None:
        raise Stopp("--freigabe gehört zu --ausfuehren. Nichts geändert.")
    if a.ziel is None:
        raise Stopp("--ziel fehlt. Nichts geändert.")
    eingabe = _umraeum_eingabe(a)
    try:
        return _umraeumen_vorschau(a, z, eingabe)
    except LaufzeitAbgelaufen:
        raise Stopp("Gesamtfrist während der Vorschau erreicht. Nichts verschoben, keine Freigabe. "
                    "Mit weniger Mails wiederholen.") from None


def _umraeumen_vorschau(a, z, eingabe):
    with sperre(z), sitzung(z) as c:
        if _bewegung_ungeklaert(z):
            raise Stopp(_UMRAEUM_OFFEN)
        o = ordnerliste(c)
        _verspaetete_umraeumungen(c, o, z)
        if not _passende_ordner(o, a.ziel):
            try:
                waehle_ordner(o, a.ziel)
            except Stopp as ex:
                raise Stopp(f"{ex} umraeumen legt keinen Ordner an. Einen neuen legt der Nutzer in Mail an.") from None
        ziel = waehle_ordner(o, a.ziel)
        ziel_val = _umraeum_ziel_bereit(c, o, z, ziel, merken=False)
        kennung, posten = {}, []
        for ordner, uid in eingabe:
            name = waehle_ordner(o, ordner)
            grund = _umraeum_quelle_gesperrt(o, name)
            if grund:
                raise Stopp(f"„{name}“ ist keine Quelle für umraeumen: {grund}. Nichts geändert.")
            if (name, uid) in posten:
                raise Stopp(f"„{name}“ UID {uid} steht doppelt in der Eingabe. Nichts geändert.")
            posten.append((name, uid))
        verlauf, bestand = lade(z / "Verlauf.json", {}), _Zielbestand(c, o, ziel)
        gut, gesehen, liegen = [], set(), 0
        print(f"Ziel: „{ziel}“")
        for name, uid in posten:
            if name not in kennung:
                kennung[name] = oeffne(c, o, name)
            grund, m = _umraeum_mail(c, o, z, verlauf, name, kennung[name], uid, a.gesendete, ziel, bestand, ziel_val)
            if not grund and m["sha256"] in gesehen:
                grund = "der gleiche Inhalt steht schon weiter oben in dieser Auswahl"
            _umraeum_zeile(m, f" | bleibt liegen: {grund}" if grund else "")
            if grund:
                liegen += 1
            else:
                gesehen.add(m["sha256"])
                gut.append({"ordner": _servername(o, name), "uidvalidity": m["uidvalidity"], "uid": uid, "mail_sha256": m["sha256"]})
        _pruefe_frist(c)
        if not gut:
            print("Keine Mail zum Umräumen übrig. Nichts verschoben, keine Freigabe.")
            return 1
        stellen = {(x["ordner"], x["uidvalidity"], x["uid"]) for x in gut}
        # Eine neue Vorschau ersetzt jede frühere, die eine dieser Mails nennt.
        reg = _freigaben_aufraeumen(z, lambda k, f: (f.get("konto"), f.get("aktion"), f.get("status")) == (KONTO, "umraeumen", "offen")
                                    and any((x.get("ordner"), x.get("uidvalidity"), x.get("uid")) in stellen for x in f["mails"]))
        fid = secrets.token_hex(16)
        reg[fid] = {"konto": KONTO, "aktion": "umraeumen", "ziel": _servername(o, ziel), "ziel_uidvalidity": ziel_val,
                    "gesendete": a.gesendete, "mails": gut, "status": "offen", "erstellt_utc": jetzt()}
        schreibe(z / "Freigaben.json", reg)
        print(f"{len(gut)} Mail(s) würden nach „{ziel}“ umgeräumt" + (f", {liegen} bleiben liegen" if liegen else "") + ".")
        if len(gut) > _freie_bewegungen(z):
            print(f"Vor dem nächsten pruefen sind noch {_freie_bewegungen(z)} Bewegungen frei (höchstens {MAX_VERSCHIEBEN} je Lauf). "
                  "Für den Rest ist danach eine neue Vorschau nötig.")
        if SORTIEREN == "aus":
            print("Ausführen ist laut Einstellungen gesperrt (sortieren: aus).")
        print(f"Vorschau, nichts verschoben. Freigabe-ID: {fid}\n"
              "Nach dem Ja des Nutzers: umraeumen --ausfuehren --freigabe ID")
    return 0


def _umraeumen_ausfuehren(fid, z):
    with sperre(z):
        if SORTIEREN == "aus":
            raise Stopp("Umräumen laut Einstellungen gesperrt (sortieren: aus). Nichts verschoben.")
        if _bewegung_ungeklaert(z):
            raise Stopp(_UMRAEUM_OFFEN)
        f = _umraeum_freigabe(z, fid)
        if not _freie_bewegungen(z):
            print(f"{_GRENZE_ERREICHT} {len(f['mails'])} offen. Nichts verschoben, die Freigabe gilt nach dem nächsten pruefen weiter.")
            return 0
        with sitzung(z) as c:
            if not hat_move(c):
                raise Stopp("Server meldet kein atomares MOVE und es fehlt ein gültiger Nachweis. Nichts verschoben.")
            o = ordnerliste(c)
            _verspaetete_umraeumungen(c, o, z)
            ziel = _listenname(o, f["ziel"])
            if ziel is None or waehle_ordner(o, f["ziel"]) != ziel:
                raise Stopp(f"Der Zielordner „{f['ziel']}“ aus der Vorschau fehlt oder heißt auf dem Server jetzt anders. Nichts "
                            "verschoben. Ordner prüfen, dann umraeumen ohne --ausfuehren wiederholen.")
            if oeffne(c, o, ziel) != f["ziel_uidvalidity"]:
                raise Stopp(f"Der Zielordner „{ziel}“ wurde seit der Vorschau ersetzt (andere Kennung). Nichts verschoben. "
                            "Ordner prüfen, dann umraeumen ohne --ausfuehren wiederholen.")
            ziel_val = _umraeum_ziel_bereit(c, o, z, ziel, merken=True)
            if ziel_val != f["ziel_uidvalidity"]:
                raise Stopp(f"Der Zielordner „{ziel}“ wurde gerade ersetzt. Nichts verschoben.")
            _pruefe_frist(c)
            # Ab hier zählt nur noch das Journal im Verlauf. Eine halb benutzte Freigabe kann so nie stehen bleiben.
            _freigaben_aufraeumen(z, lambda k, _: k == fid)
            return _umraeum_lauf(c, o, z, f, ziel, ziel_val)


def _umraeum_lauf(c, o, z, f, ziel, ziel_val):
    verlauf, bestand = lade(z / "Verlauf.json", {}), _Zielbestand(c, o, ziel)
    bewegt = liegen = erledigt = 0
    ende = ""
    try:
        for x in f["mails"]:
            if not _freie_bewegungen(z):
                ende = _GRENZE_ERREICHT
                break
            if _frist_abgelaufen(c):
                ende = "Gesamtfrist erreicht."
                break
            m = {"quelle": x["ordner"], "uid": x["uid"], "von": "", "betreff": ""}
            alarm = None
            try:
                name = _listenname(o, x["ordner"])
                grund = "der Ordner fehlt oder heißt auf dem Server jetzt anders" if name is None else _umraeum_quelle_gesperrt(o, name)
                if not grund:
                    grund, m = _umraeum_mail(c, o, z, verlauf, name, x["uidvalidity"], x["uid"], f["gesendete"], ziel, bestand,
                                             ziel_val, soll=x["mail_sha256"])
                status = "uebersprungen"
                if not grund:
                    status, grund, alarm = _umraeum_bewegen(c, o, z, verlauf, m, ziel, ziel_val, "umraeumen")
            except (LaufzeitAbgelaufen, ZielErsetzt) as ex:
                ende = "Gesamtfrist erreicht." if isinstance(ex, LaufzeitAbgelaufen) else str(ex)
                liegen += isinstance(ex, ZielErsetzt)
                break
            except Stopp as ex:
                status, grund = "uebersprungen", str(ex)
            erledigt += 1
            if status == "in_arbeit":
                _umraeum_zeile(m, f" | UNKLAR: {grund}")
                ende = "Transfer unklar. Keine weiteren Mails verschoben. Mit klaeren abschließen."
                liegen += 1
                break
            if status == "verschoben":
                bewegt += 1
                _umraeum_zeile(m, f" -> {ziel}" + (f" ({grund})" if grund else ""))
            else:
                liegen += 1
                _umraeum_zeile(m, f" | bleibt liegen: {grund}")
            if alarm:
                ende = f"ALARM: Quellordner nach MOVE unerwartet verändert. Keine weiteren Mails verschoben. {NUTZER} melden."
                liegen += 1
                break
    finally:
        rest = len(f["mails"]) - erledigt
        print(f"{bewegt} Mail(s) nach „{ziel}“ umgeräumt.")
        if ende:
            print(ende)
        if rest:
            print(f"{rest} Mail(s) nicht mehr bearbeitet, sie liegen unverändert. Dafür umraeumen ohne --ausfuehren neu aufrufen.")
    return 1 if liegen else 0


def _zurueck_zur_herkunft(a, z):
    """zurueckholen für eine umgeräumte Mail: zurück in den Ordner, aus dem sie kam. None, wenn es keine umgeräumte ist."""
    with sperre(z), sitzung(z, frist=False) as c:
        if _bewegung_ungeklaert(z):
            raise Stopp("Eine frühere Bewegung ist ungeklärt (in_arbeit). Erst klaeren ausführen. Nichts verschoben.")
        o = ordnerliste(c)
        _verspaetete_umraeumungen(c, o, z)
        name = waehle_ordner(o, a.ordner or ZIEL)
        val = oeffne(c, o, name)
        hd = hole_detail(c, a.uid)
        if hd is None:
            raise Stopp(f"UID {a.uid} gibt es in „{name}“ nicht.")
        h = sha(hd["roh"])
        verlauf = lade(z / "Verlauf.json", {})
        k, alt = _eintrag_am_ort(verlauf, o, name, val, a.uid, h)
        if alt is None or alt.get("status") != "umgeraeumt" or _eigener_eintrag(alt) is None:
            return None
        _testmail_sperre(z, name, val, a.uid, h)
        _stopp_bei_pause(z, h)
        herkunft = alt["herkunft"]
        ziel, ausweg = _listenname(o, herkunft["ordner"]), ("Nichts verschoben. Mit umraeumen lässt sie sich in einen anderen "
                                                            "Ordner legen.")
        print(f"{alt['von']} | {alt['betreff']}")
        if ziel is None or o[ziel][1] & {b"\\noselect", b"\\nonexistent"}:
            raise Stopp(f"Der Herkunftsordner „{herkunft['ordner']}“ fehlt oder heißt auf dem Server jetzt anders. {ausweg}")
        if oeffne(c, o, ziel) != herkunft["uidvalidity"]:
            raise Stopp(f"Der Herkunftsordner „{ziel}“ wurde ersetzt (andere Kennung). {ausweg}")
        bindung = f"{herkunft['ordner']}|{herkunft['uidvalidity']}"
        if not a.ausfuehren:
            fid = _erstelle_freigabe(z, "herkunft", _servername(o, name), val, a.uid, h, bindung)
            print(f"Probelauf, nichts verschoben. Freigabe-ID: {fid} (Konto {KONTO}, {name} UIDVALIDITY={val} UID={a.uid}, "
                  f"zurück in den Herkunftsordner „{ziel}“)")
            return 0
        if not hat_move(c):
            raise Stopp("Server meldet kein atomares MOVE und es fehlt ein gültiger Nachweis. Nichts verschoben.")
        _pruefe_freigabe(z, a.freigabe, "herkunft", _servername(o, name), val, a.uid, h, bindung)
        m = {"quelle": name, "uidvalidity": val, "uid": a.uid, "sha256": h, "groesse": len(hd["roh"]), "von": alt["von"],
             "betreff": alt["betreff"], "alt_k": k, "alt": alt}
        m["ziel_stand"] = _Zielbestand(c, o, ziel).stand(herkunft["uidvalidity"])
        _freigaben_aufraeumen(z, lambda n, _: n == a.freigabe)
        status, grund, alarm = _umraeum_bewegen(c, o, z, verlauf, m, ziel, herkunft["uidvalidity"], "zurueckholen")
        print(f"{status} {grund}".strip())
        if status == "in_arbeit":
            print("Nicht eindeutig bestätigt. Mit klaeren den Verbleib prüfen.")
        elif status == "verschoben":
            print(f"Zurück in „{ziel}“.")
        else:
            print(f"Die Mail liegt unverändert in „{name}“. Für einen neuen Versuch ist eine neue Vorschau nötig.")
        if alarm:
            print(f"ALARM: Quellordner nach MOVE unerwartet verändert. {NUTZER} melden.")
    return 0 if status == "verschoben" and not alarm else 1


# ---------- Newsletter (Funde 4, 5, 12) ----------
def zuordnung(eintrag, mail):
    """'genau' = derselbe Absender / List-ID / bestätigter Alias, 'verwandt' = andere Unterdomain desselben Anbieters."""
    feld = kopf(mail, "List-ID")
    ident = re.search(r"<([^<>]+)>", feld)
    list_id = re.sub(r"\s", "", ident[1] if ident else feld).lower()
    if list_id and any(lid.strip("<>").lower() == list_id for lid in (eintrag.get("list_ids") or [])):
        return "genau"
    d, relay = absender_domains(mail)
    alle_soll = [x.lower() for x in (list(eintrag.get("domains") or []) + list(eintrag.get("alias_domains") or []))]
    for soll in alle_soll:
        if soll in d or (relay and "." + soll + "." in relay + "."):
            return "genau"
    for x in d:
        sx = stamm(x)
        if not sx or _ist_suffix_stamm(sx):
            continue
        for s in alle_soll:
            ss = stamm(s)
            if ss and not _ist_suffix_stamm(ss) and sx == ss:
                return "verwandt"
    return None


def _ist_globale_ip(ip_str):
    ip = ipaddress.ip_address(ip_str)
    if getattr(ip, "ipv4_mapped", None) is not None:
        ip = ip.ipv4_mapped
    return ip.is_global and not ip.is_multicast and not ip.is_reserved and not ip.is_unspecified


def abmelde_ziel_pruefen(url):
    u = urllib.parse.urlsplit(url)
    try:
        ipaddress.ip_address(u.hostname or "")
        ist_ip = True
    except ValueError:
        ist_ip = False
    if u.scheme != "https" or not u.hostname or ist_ip or u.port not in (None, 443) or u.username or "." not in u.hostname:
        raise Stopp("Abmeldeziel ist keine normale HTTPS-Adresse. Nicht aufgerufen.")
    try:
        infos = socket.getaddrinfo(u.hostname, 443, type=socket.SOCK_STREAM)
    except socket.gaierror:
        raise Stopp("Abmeldeziel konnte nicht aufgelöst werden. Nicht aufgerufen.") from None
    ips = []
    for _, _, _, _, sockaddr in infos:
        ip_str = sockaddr[0].split("%")[0]
        if not _ist_globale_ip(ip_str):
            raise Stopp("Abmeldeziel löst auf eine interne oder gesperrte IP-Adresse auf. Nicht aufgerufen.")
        if ip_str not in ips:
            ips.append(ip_str)
    if not ips:
        raise Stopp("Abmeldeziel liefert keine gültige IP-Adresse.")
    return u, ips


class _PinnedHTTPS(http.client.HTTPSConnection):
    def __init__(self, host, pinned_ip, timeout=60, context=None):
        super().__init__(host, port=443, timeout=timeout, context=context)
        self._pinned_ip = pinned_ip

    def connect(self):
        sock = _tunnel(self._pinned_ip, self.port, self.timeout)
        try:
            if isinstance(sock, ssl.SSLSocket):
                self.sock = _TLSImTunnel(sock, self._context, self.host)
            else:
                self.sock = self._context.wrap_socket(sock, server_hostname=self.host)
        except BaseException:
            sock.close()
            raise


def abmelde_post(url):
    u, ips = abmelde_ziel_pruefen(url)
    pfad = (u.path or "/") + (f"?{u.query}" if u.query else "")
    ctx = ssl.create_default_context()
    conn = _PinnedHTTPS(u.hostname, ips[0], timeout=60, context=ctx)
    try:
        try:
            conn.connect()
        except Exception as ex:
            grund = str(ex) if isinstance(ex, Stopp) else type(ex).__name__
            return None, grund, "nicht_gesendet"
        conn.request("POST", pfad, body=b"List-Unsubscribe=One-Click",
                     headers={"Host": u.hostname, "Content-Type": "application/x-www-form-urlencoded", "User-Agent": "Mozilla/5.0"})
        resp = conn.getresponse()
        info = "Weiterleitung" if 300 <= resp.status < 400 else ("" if 200 <= resp.status < 300 else str(resp.reason or ""))
        return resp.status, info, "antwort"
    except Exception as ex:
        return None, type(ex).__name__, "unklar"
    finally:
        with contextlib.suppress(Exception):
            conn.close()


def _abmelden_klaeren(a, z):
    if a.ausfuehren:
        raise Stopp("--klaeren darf nicht mit --ausfuehren kombiniert werden.")
    if not a.freigabe or a.als not in ("nicht_gesendet", "angenommen"):
        raise Stopp("Für --klaeren sind --freigabe ID und --als nicht_gesendet|angenommen erforderlich.")
    wer = (getattr(a, "wer", None) or NUTZER).strip() or NUTZER
    with sperre(z):
        reg = lade(z / "Freigaben.json", {})
        f = reg.get(a.freigabe)
        if not f or f.get("aktion") != "abmelden":
            raise Stopp(f"Keine passende Abmelde-Freigabe {a.freigabe} gefunden.")
        if f.get("konto") != KONTO:
            raise Stopp("Die Freigabe gehört zu einem anderen Konto. Nichts geändert.")
        if f.get("status") not in ("unklar", "in_arbeit"):
            raise Stopp(f"Freigabe {a.freigabe} hat Status {f.get('status')}; nur 'unklar' oder 'in_arbeit' sind klärbar.")
        jetzt_utc = jetzt()
        abm = lade(z / "Abmeldungen.json", {"eintraege": []})
        # Nur die geprüfte Absenderdomain aus der Freigabe zählt, nie der Host des Abmeldedienstes.
        d = f.get("domain").lower() if isinstance(f.get("domain"), str) and f["domain"].strip() else ""
        # Alte Freigaben (vor .24) nennen keine Domain. Dann wird nur die Freigabe geklärt, und der Absender
        # wird getrennt mit abmeldung-eintragen festgehalten. Geraten wird nichts.
        vorhanden = next((e for e in abm["eintraege"] if d and d in [x.lower() for x in e.get("domains", [])]), None)
        if vorhanden is not None and vorhanden.get("status") == "ausgenommen":
            raise Stopp(f"{vorhanden.get('name')} ist von {NUTZER} ausgenommen. Nichts geändert.")
        if vorhanden is not None or d:
            e = vorhanden or {"id": d, "name": f.get("name") or d, "domains": [d]}
            if vorhanden is None:
                abm["eintraege"].append(e)
            notiz = f"{jetzt_utc}: geklärt durch {wer} als {a.als} (Freigabe {a.freigabe})"
            if a.als == "angenommen":
                e.update(
                    status="angenommen",
                    datum=dt.datetime.now(BERLIN).date().isoformat(),
                    weg="One-Click-POST (RFC 8058)",
                    versandende_bestaetigt=False,
                    angenommen_utc=jetzt_utc,
                )
            elif e.get("status") not in ("abgemeldet", "angenommen"):
                e.update(
                    status="offen",
                    datum=dt.datetime.now(BERLIN).date().isoformat(),
                    weg="One-Click-POST (RFC 8058)",
                    versandende_bestaetigt=False,
                )
            e["beleg"] = notiz
            e["geklaert_von"] = wer
            e["geklaert_utc"] = jetzt_utc
            e["geklaert_als"] = a.als
            schreibe(z / "Abmeldungen.json", abm)
        f["status"] = "nicht_gesendet" if a.als == "nicht_gesendet" else "geklaert_angenommen"
        f["geklaert_von"] = wer
        f["geklaert_utc"] = jetzt_utc
        f["geklaert_als"] = a.als
        schreibe(z / "Freigaben.json", reg)
        print(f"Freigabe {a.freigabe} geklärt durch {wer} als {a.als} ({jetzt_utc}). Nichts gesendet.")
        if not d and a.als == "angenommen":
            print("Die Freigabe nennt keine Absenderdomain. Abmeldungen.json ist unverändert. Den richtigen "
                  "Absender mit abmeldung-eintragen festhalten.")
        return 0


def cmd_abmelden(a, z):
    if getattr(a, "klaeren", False):
        return _abmelden_klaeren(a, z)
    if not a.ordner or a.uid is None:
        raise Stopp("Für abmelden sind --ordner und --uid erforderlich.")
    if getattr(a, "als", None):
        raise Stopp("--als ist nur zusammen mit --klaeren zulässig.")
    with sperre(z):
        reg = lade(z / "Abmeldungen.json", {"eintraege": []})
        with sitzung(z) as c:
            o = ordnerliste(c)
            if a.ordner.casefold() != "junk":
                a.ordner = waehle_ordner(o, a.ordner)
            if a.ordner.casefold() == "junk" or b"\\junk" in o[a.ordner][1]:
                raise Stopp("Abmeldung aus dem Spamordner (Junk) ist nicht erlaubt.")
            val = oeffne(c, o, a.ordner)
            roh, _, _ = hole(c, a.uid, "BODY.PEEK[]")
        if roh is None:
            raise Stopp("Diese UID gibt es in dem Ordner nicht.")
        mail, h = _parse_mail(roh), sha(roh)
        echt, ziel = header_pruefung(mail), oneclick(mail)
        d = echt["originaldomain"]
        print(f"{kopf(mail, 'From')} | {maskiere_codes(kopf(mail, 'Subject'), kopf(mail, 'Subject'))}")
        for e in reg["eintraege"]:
            if e["status"] == "ausgenommen" and zuordnung(e, mail):
                raise Stopp(f"{e['name']} ist von {NUTZER} ausgenommen. Keine Abmeldung.")
        if echt["urteil"] != "ok":
            raise Stopp("Echtheit auffällig: " + ", ".join(echt["warnungen"]) + ". Keine Abmeldung, keine Links öffnen.")
        if not echtheit_voll(echt):
            raise Stopp("Über „Mit Apple anmelden“ zugestellt, Absenderdomain nicht belegt. Keine Abmeldung über das "
                        "Programm. Die Weiterleitung lässt sich in den Einstellungen des Apple-Accounts abschalten.")
        if not ziel:
            raise Stopp("Der Absender bietet keine One-Click-Abmeldung an. Abmeldelink der Mail im Browser nutzen, "
                        "danach mit abmeldung-eintragen festhalten.")
        if not oneclick_dkim_ok(mail, echt):
            raise Stopp("List-Unsubscribe-Header sind nicht durch eine gültige DKIM-Signatur geschützt. Keine automatische Abmeldung.")
        abmelde_ziel_pruefen(ziel)
        print("Ziel der Abmeldung:", urllib.parse.urlsplit(ziel).hostname)
        if not a.ausfuehren:
            fid = _erstelle_freigabe(z, "abmelden", a.ordner, val, a.uid, h, ziel)
            print(f"Probelauf, nichts gesendet. Freigabe-ID: {fid} (Konto {KONTO}, {a.ordner} UIDVALIDITY={val} UID={a.uid})")
            return 0
        _pruefe_freigabe(z, a.freigabe, "abmelden", a.ordner, val, a.uid, h, ziel)
        _markiere_freigabe_in_arbeit(z, a.freigabe, domain=d,
                                     name=email.utils.parseaddr(kopf(mail, "From"))[0] or d)
        erg = abmelde_post(ziel)
        if len(erg) == 3:
            code, info, post_status = erg
        else:
            code, info = erg
            post_status = "antwort" if code is not None else "unklar"
        gut = code is not None and 200 <= code < 300
        vorhanden = next((e for e in reg["eintraege"] if d in e["domains"]), None)
        e = vorhanden or {"id": d, "name": email.utils.parseaddr(kopf(mail, "From"))[0] or d, "domains": [d]}
        if vorhanden is None:
            reg["eintraege"].append(e)
        jetzt_utc = jetzt()
        if gut or e.get("status") not in ("abgemeldet", "angenommen"):
            e.update(
                status="angenommen" if gut else "offen",
                datum=dt.datetime.now(BERLIN).date().isoformat(),
                weg="One-Click-POST (RFC 8058)",
                versandende_bestaetigt=False,
            )
            if gut:
                e["angenommen_utc"] = jetzt_utc
                e["http_status"] = code
        e["beleg"] = f"{jetzt_utc}: " + (f"HTTP {code}" if code else "keine Antwort") + (f", {info}" if info else "")
        schreibe(z / "Abmeldungen.json", reg)
        if code is not None:
            _verbrauche_freigabe(z, a.freigabe)
        else:
            neuer_status = "nicht_gesendet" if post_status == "nicht_gesendet" else "unklar"
            _setze_freigabe_status(z, a.freigabe, neuer_status, grund=info, domain=d, name=e["name"])
        print("Abmeldung angenommen (Versandende unbestätigt)." if gut else "NICHT bestätigt.", e["beleg"])
        return 0 if gut else 1


def cmd_abmeldung_eintragen(a, z):
    """Datei: {"name","domains":[...],"datum","status":"abgemeldet|angenommen|offen|ausgenommen","weg","beleg"} oder Liste davon."""
    try:
        neu = json.loads(Path(a.datei).read_text(encoding="utf-8"))
    except (ValueError, RecursionError):
        raise Stopp("Eingabedatei ist kein gültiges JSON (UTF-8). Nichts eingetragen.") from None
    with sperre(z):
        reg = lade(z / "Abmeldungen.json", {"eintraege": []})
        for n in neu if isinstance(neu, list) else [neu]:
            if not isinstance(n, dict):
                raise Stopp("Jeder Eintrag muss ein JSON-Objekt sein. Nichts eingetragen.")
            if (not n.get("name") or not n.get("domains") or not n.get("datum") or not n.get("beleg")
                    or n.get("status") not in ("abgemeldet", "angenommen", "offen", "ausgenommen")):
                raise Stopp("Pflichtfelder: name, domains, datum, status, weg, beleg.")
            if (not isinstance(n["domains"], list)
                    or not all(isinstance(x, str) and re.fullmatch(r"(?:[a-z0-9-]+\.)+[a-z0-9-]+", x.strip().lower())
                               for x in n["domains"])):
                raise Stopp('domains muss eine Liste von Domains sein, etwa ["example.test"]. Nichts eingetragen.')
            try:
                dt.date.fromisoformat(n["datum"])
            except (TypeError, ValueError):
                raise Stopp("datum muss ein Tag im Format JJJJ-MM-TT sein. Nichts eingetragen.") from None
            n["domains"] = [x.strip().lower() for x in n["domains"]]
            alt = next((e for e in reg["eintraege"] if set(e["domains"]) & set(n["domains"])), None)
            if alt:
                alt.update(n)
            else:
                reg["eintraege"].append({"id": n["domains"][0], **n})
            print(f"Eingetragen: {n['name']} ({n['status']}, {n['datum']})")
        schreibe(z / "Abmeldungen.json", reg)


def cmd_abmeldungen(a, z):
    with sperre(z):
        reg = lade(z / "Abmeldungen.json", {"eintraege": []})["eintraege"]
        # Nur eigene Entscheidungen zählen, nicht die eines anderen Kontos im selben Zustand.
        verlauf = {k: v for k, v in lade(z / "Verlauf.json", {}).items() if isinstance(v, dict) and _eigener_eintrag(v)}
        art_sha = {}
        for key, v in verlauf.items():
            h = verlauf_hash(key, v)
            art_sha[h] = v.get("art") if h not in art_sha or art_sha[h] == v.get("art") else None
        aktiv = [e for e in reg if e["status"] in ("abgemeldet", "angenommen")]
        funde, gesehen_sha, geprueft, fehlende_ordner, ohne_zeit, uebersprungen = {e["id"]: [] for e in reg}, set(), {}, [], [], []
        frist_erreicht = False
        attr_map = {"Junk": b"\\junk", "Deleted Messages": b"\\trash"}
        if aktiv:
            ab_tag = dt.date.fromisoformat(min(e["datum"] for e in aktiv)) - dt.timedelta(days=1)
            ab = ab_tag.isoformat()
            with sitzung(z) as c:
                o = ordnerliste(c)
                try:
                    for soll_name in UEBERWACHT:
                        _pruefe_frist(c)
                        name = finde_ordner(o, soll_name, attr_map.get(soll_name))
                        if any(n == unicodedata.normalize("NFC", name or soll_name) for n, _ in _zwillinge(o)):
                            fehlende_ordner.append(f"{soll_name} (mehrere Ordner mit diesem Namen, höchstens einer geprüft)")
                            if not name:
                                continue
                        if not name:
                            if soll_name not in FRUEHERE_ZIEL:
                                fehlende_ordner.append(soll_name)
                            continue
                        val = oeffne(c, o, name)
                        nummern = uids(c, "SINCE", imap_datum(ab))
                        geprueft[name] = 0
                        for uid in nummern:
                            _pruefe_frist(c)
                            geprueft[name] += 1
                            # Zuordnung braucht nur Kopfzeilen. Die ganze Mail wird nur bei einem
                            # Kandidaten geladen (Prüfsumme, Verlauf, Empfangszeit).
                            kopf_roh, _, _ = hole(c, uid, "BODY.PEEK[HEADER]")
                            if kopf_roh is None:
                                continue
                            def kopf_passt():
                                kopf_mail = _parse_mail(kopf_roh, nur_kopf=True)
                                return any(zuordnung(e, kopf_mail) for e in aktiv)

                            try:
                                if not _mit_lesezeit(kopf_passt):
                                    continue
                            except Eingabegrenze as ex:
                                uebersprungen.append({"ordner": name, "uid": uid, "grund": str(ex)})
                                continue
                            _pruefe_frist(c)
                            roh, _, internal_utc = hole(c, uid, "BODY.PEEK[]")
                            if roh is None:
                                continue
                            h_roh = sha(roh)
                            if (h_roh, internal_utc) in gesehen_sha:
                                continue
                            try:
                                mail = _mit_lesezeit(_parse_mail, roh)
                            except Eingabegrenze as ex:
                                uebersprungen.append({"ordner": name, "uid": uid, "grund": str(ex)})
                                continue
                            wann_utc = internal_utc
                            for e in aktiv:
                                nah = zuordnung(e, mail)
                                if not nah:
                                    continue
                                if not wann_utc:
                                    eintrag_f = {
                                        "datum_utc": None,
                                        "datum_berlin": None,
                                        "tage_danach": None,
                                        "ordner": name,
                                        "uid": uid,
                                        "treffer": nah,
                                        "klasse": "zu_pruefen",
                                        "hinweis": "Empfangszeit fehlt",
                                        "von": kopf(mail, "From"),
                                        "betreff": maskiere_codes(kopf(mail, "Subject"), kopf(mail, "Subject")),
                                    }
                                    funde[e["id"]].append(eintrag_f)
                                    ohne_zeit.append(f"{name} UID {uid}")
                                    gesehen_sha.add((h_roh, internal_utc))
                                    break
                                wann_berlin = dt.datetime.fromisoformat(wann_utc).astimezone(BERLIN)
                                tage = (wann_berlin.date() - dt.date.fromisoformat(e["datum"])).days
                                if tage < 0:
                                    continue
                                if tage == 0:
                                    ab_ts = e.get("angenommen_utc") or e.get("abgemeldet_utc")
                                    if ab_ts:
                                        if dt.datetime.fromisoformat(wann_utc) <= dt.datetime.fromisoformat(ab_ts):
                                            continue
                                inst = verlauf.get(instanz_id(_servername(o, name), val, uid, h_roh))
                                k = inst.get("art") if inst else art_sha.get(h_roh)
                                if tage == 0 and not ab_ts:
                                    k = None
                                klasse = "werbung" if k in WERBUNG else ("keine_werbung" if k and k != "unklar" else "zu_pruefen")
                                funde[e["id"]].append({
                                    "datum_utc": wann_utc,
                                    "datum_berlin": wann_berlin.isoformat(timespec="seconds"),
                                    "tage_danach": tage,
                                    "ordner": name,
                                    "uid": uid,
                                    "treffer": nah,
                                    "klasse": klasse,
                                    "hinweis": "gleicher Tag ohne exakte Abmeldezeit" if (tage == 0 and not (e.get("angenommen_utc") or e.get("abgemeldet_utc")) and klasse == "zu_pruefen") else "",
                                    "von": kopf(mail, "From"),
                                    "betreff": maskiere_codes(kopf(mail, "Subject"), kopf(mail, "Subject")),
                                })
                                gesehen_sha.add((h_roh, internal_utc))
                                break
                except LaufzeitAbgelaufen:
                    frist_erreicht = True  # Gefundenes bleibt, das Ergebnis gilt als unvollständig.
        zeilen = []
        for e in reg:
            f = sorted(funde[e["id"]], key=lambda x: x["datum_utc"] or "")
            wer = [x for x in f if x["klasse"] == "werbung"]
            spaet = [x for x in wer if x["tage_danach"] is not None and x["tage_danach"] > a.frist]
            unkl = [x for x in f if x["klasse"] == "zu_pruefen"]
            if e["status"] not in ("abgemeldet", "angenommen"):
                stand = "Abmeldung offen" if e["status"] == "offen" else "ausgenommen"
            elif spaet:
                stand = "TROTZ ABMELDUNG WERBUNG"
            elif unkl:
                stand = "neue Mail, noch zu prüfen"
            elif wer:
                stand = f"Nachzügler innerhalb {a.frist} Tagen"
            elif e["status"] == "angenommen" and not e.get("versandende_bestaetigt"):
                stand = "angenommen (Versandende unbestätigt)" if (dt.datetime.now(BERLIN).date() - dt.date.fromisoformat(e["datum"])).days <= a.frist else "ruhig"
            else:
                stand = "ruhig"
            zeilen.append({
                "id": e["id"],
                "name": e["name"],
                "datum": e["datum"],
                "status": e["status"],
                "stand": stand,
                "werbung_danach": len(wer),
                "davon_nach_frist": len(spaet),
                "zu_pruefen": len(unkl),
                "letzte": (wer[-1]["datum_berlin"] or wer[-1]["datum_utc"] or "")[:10] if wer else None,
                "mails": [x for x in f if x["klasse"] != "keine_werbung"],
            })
        rang = {"TROTZ": 0, "neue ": 1, "Abmel": 2, "angen": 3, "Nachz": 4, "ruhig": 5, "ausge": 6}
        zeilen.sort(key=lambda x: (rang.get(x["stand"][:5], 9), x["name"].casefold()))
        zahl = lambda s: sum(x["stand"].startswith(s) for x in zeilen)
        md = [
            f"# Newsletter-Abmeldungen, Stand {dt.datetime.now(BERLIN).strftime('%d.%m.%Y')}",
            "",
            f"{len(aktiv)} abgemeldet/angenommen: {zahl('ruhig')} ruhig, {zahl('angen')} angenommen (Frist läuft), "
            f"{zahl('Nachz')} mit Nachzüglern, {zahl('TROTZ')} werben trotz Abmeldung weiter, "
            f"{zahl('neue')} zu prüfen. {zahl('Abmel')} Abmeldungen offen.",
            "",
            "| Absender | abgemeldet am | Stand | Werbung danach | letzte |",
            "|---|---|---|---|---|",
        ]
        md += [f"| {x['name']} | {x['datum']} | {x['stand']} | {x['werbung_danach']} | {x['letzte'] or '–'} |" for x in zeilen]
        for x in zeilen:
            if x["stand"].startswith(("TROTZ", "neue")):
                md += ["", f"**{x['name']}**"] + [
                    f"- {(m['datum_berlin'] or m['datum_utc'] or 'Zeit fehlt')[:16]} ({m['tage_danach'] if m['tage_danach'] is not None else '?'} Tage danach), {m['ordner']} UID {m['uid']}: {m['betreff']}"
                    + (f" [{m['hinweis']}]" if m.get("hinweis") else "")
                    for m in x["mails"]
                ]
        if fehlende_ordner:
            md += ["", "WARNUNG fehlende überwachte Ordner: " + ", ".join(fehlende_ordner)]
        if ohne_zeit:
            md += ["", "WARNUNG Mails ohne Empfangszeit: " + ", ".join(ohne_zeit)]
        if uebersprungen:
            md += ["", "WARNUNG UNVOLLSTÄNDIG – übersprungene Mails: " + ", ".join(
                f"{u['ordner']} UID {u['uid']} ({u['grund']})" for u in uebersprungen)]
        if frist_erreicht:
            md += ["", "WARNUNG UNVOLLSTÄNDIG: Gesamtfrist erreicht."]
        md += ["", "Durchsucht: " + (", ".join(f"{k} {v}" for k, v in geprueft.items()) or "nichts") + " Mails seit der ersten Abmeldung."]
        schreibe(z / "Abmeldebericht.json", {
            "erstellt_utc": jetzt(),
            "frist_tage": a.frist,
            "vollstaendig": not uebersprungen and not fehlende_ordner and not frist_erreicht,
            "durchsucht": geprueft,
            "fehlende_ordner": fehlende_ordner,
            "uebersprungen": uebersprungen,
            "eintraege": zeilen,
        })
        schreibe(z / "Abmeldebericht.md", "\n".join(md) + "\n")
        print("\n".join(md))


_FIXTURES = Path(__file__).resolve().with_name("header_fixtures.json")
_FIXTURES_SHA = "f8a3828bb210117e704cda280372731e7730b4cca08e3e72e8c435c5bc829ee2"


def vorab():
    """Prüfe dieselben Parser wie im Betrieb ohne Anmeldung, Konfiguration oder Journal."""
    try:
        if _FIXTURES.is_symlink() or not _FIXTURES.is_file() or _FIXTURES.stat().st_size > 65536:
            raise ValueError
        daten = _FIXTURES.read_bytes().replace(b"\r\n", b"\n")
        if sha(daten) != _FIXTURES_SHA:
            raise ValueError
        faelle = json.loads(daten)
        for name, zeilen in faelle.items():
            mail = email.message_from_bytes("\r\n".join(zeilen).encode("ascii"), policy=email.policy.default)
            echt = header_pruefung(mail)
            relay = name in ("relay-a", "relay-b")
            gut = relay or name == "direkt"
            if (echt["urteil"] != ("ok" if gut else "auffaellig")
                    or echt["ueber_apple_relay"] is not relay or oneclick_dkim_ok(mail, echt)
                    or (gut and (echt["originaldomain"] != ("shop.test" if relay else "brief.example.test")
                                or any(echt[k] != "pass" for k in ("dkim", "dmarc", "spf"))
                                or len(echt["dkim_eintraege"]) != (2 if relay else 1)))):
                print(f"GESTOPPT: Headervergleich fehlgeschlagen ({name}).", file=sys.stderr)
                return 1
        print(f"{VERSION} - Headervergleich {len(faelle)}/{len(faelle)} OK (offline)")
        return 0
    except (OSError, ValueError, TypeError, KeyError, AttributeError, IndexError):
        print("GESTOPPT: Header-Fixtures fehlen, sind verändert oder nicht lesbar.", file=sys.stderr)
        return 1



def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, allow_abbrev=False, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--zustand", default=str(Path(__file__).resolve().parent / "zustand"))
    p.add_argument("--version", action="version", version=VERSION)
    p.add_argument("--aenderungen", action="version", version=AENDERUNGEN)
    p.add_argument("--vorab", action="store_true", help="Allein aufrufen, Header-Fixtures offline vergleichen")
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv == ["--vorab"]:
        return vorab()
    if "--vorab" in argv:
        p.error("--vorab nur allein aufrufen")
    s = p.add_subparsers(dest="befehl", required=True)
    inventar.parsers(s)
    x = s.add_parser("move-test", help="Einmalige synthetische MOVE-Probe. Ohne Schalter nur Vorschau.")
    x.add_argument("--ausfuehren", action="store_true", help="Test nach Freigabe wirklich ausführen")
    x.add_argument("--fortsetzen", action="store_true",
                   help="Nur vorhandene Testmail prüfen. Ohne --ausfuehren rein lesend. Nie ein neues APPEND.")
    x.add_argument("--ersetzen", action="store_true",
                   help="Neuer Test im Zielordner, wenn der alte Ordner und die Testmail nachweislich weg sind.")
    s.add_parser("verbindung")
    x = s.add_parser("zugang", help="Hochgeladene Zugangsdatei (ZIP oder JSON) übernehmen")
    x.add_argument("--einlesen", metavar="DATEI", required=True)
    x = s.add_parser("einrichten"); g = x.add_mutually_exclusive_group(required=True)
    g.add_argument("--fragen", action="store_true"); g.add_argument("--zeigen", action="store_true")
    g.add_argument("--speichern", metavar="DATEI")
    x = s.add_parser("zielordner"); x.add_argument("--anlegen", action="store_true")
    x.add_argument("--umziehen", action="store_true", help="Testmail in den aktuellen Zielordner mitnehmen")
    x = s.add_parser("pruefen"); x.add_argument("--max", type=int, default=60)
    x = s.add_parser("lesen"); x.add_argument("--ordner", required=True); x.add_argument("--uid", type=int, required=True); x.add_argument("--anhaenge")
    x = s.add_parser("suchen"); x.add_argument("--max", type=int, default=50)
    for n in ("--ordner", "--von", "--betreff", "--text", "--seit"):
        x.add_argument(n)
    x = s.add_parser("entscheiden"); x.add_argument("--datei", required=True)
    x = s.add_parser("korrigieren"); x.add_argument("--ordner", required=True); x.add_argument("--uid", type=int, required=True)
    x.add_argument("--entscheidung", required=True); x.add_argument("--art", required=True); x.add_argument("--grund", required=True)
    x.add_argument("--sha256", required=True, help="SHA-256 der Mail aus der Prüfliste: bindet die Korrektur an genau diese Mail")
    s.add_parser("anhaenge-offen")
    x = s.add_parser("anhaenge"); x.add_argument("--ordner", required=True); x.add_argument("--uid", type=int, required=True); x.add_argument("--bestand")
    x = s.add_parser("anhang-fertig"); x.add_argument("--datei", required=True)
    x.add_argument("--rueckdownload", help="Frischer Rückdownload für genau einen Beleg ohne Upload-Hash, mit ablageziel icloud immer nötig")
    x = s.add_parser("ablage-pruefen"); x.add_argument("--pfad", required=True)
    x = s.add_parser("dropbox-hash"); x.add_argument("--datei", required=True)
    x = s.add_parser("verschieben"); x.add_argument("--ausfuehren", action="store_true"); x.add_argument("--erlaube-uidplus", action="store_true", help=argparse.SUPPRESS)
    x.add_argument("--nur-instanz", metavar="ID", action="append", help="Nur die exakt angegebene offene instanz_id zulassen")
    x = s.add_parser("sortieren", help="Behaltene Mails in ihren Themenordner bewegen. Ohne --ausfuehren nur Vorschau.")
    x.add_argument("--ausfuehren", action="store_true")
    x.add_argument("--nur-instanz", metavar="ID", action="append", help="Nur die exakt angegebene instanz_id einsortieren")
    x = s.add_parser("vormerken"); x.add_argument("--datei", required=True)
    x = s.add_parser("themenordner").add_mutually_exclusive_group()
    x.add_argument("--bestaetigen", metavar="ORDNER"); x.add_argument("--aufnehmen", metavar="ORDNER")
    x = s.add_parser("zurueckholen"); x.add_argument("--ordner"); x.add_argument("--uid", type=int, required=True); x.add_argument("--ausfuehren", action="store_true"); x.add_argument("--freigabe"); x.add_argument("--erlaube-uidplus", action="store_true", help=argparse.SUPPRESS)
    x = s.add_parser("umraeumen", help="Mails nachträglich in einen anderen Ordner bewegen. Ohne --ausfuehren nur Vorschau.")
    x.add_argument("--datei", help='JSON-Liste aus {"ordner": …, "uid": …}'); x.add_argument("--ordner"); x.add_argument("--uid", type=int)
    x.add_argument("--ziel"); x.add_argument("--gesendete", action="store_true", help="Auch Mails aus dem Gesendet-Ordner")
    x.add_argument("--ausfuehren", action="store_true"); x.add_argument("--freigabe")
    x = s.add_parser("retten"); x.add_argument("--uid", type=int, required=True); x.add_argument("--ausfuehren", action="store_true"); x.add_argument("--freigabe"); x.add_argument("--erlaube-uidplus", action="store_true", help=argparse.SUPPRESS)
    x = s.add_parser("klaeren", help="Abgebrochene Bewegungen nur lesend prüfen und abschließen. Bewegt nichts.")
    x.add_argument("--vorgang", metavar="ID", help="Ein nicht eindeutiger Vorgang aus der Ausgabe von klaeren")
    x.add_argument("--als", choices=("angekommen", "nicht_bewegt", "erledigt"), help="Angabe des Nutzers zu diesem Vorgang")
    x.add_argument("--anker", action="store_true", help="Testmail und MOVE-Nachweis lesend in allen Ordnern prüfen")
    x = s.add_parser("anker-erneuern", help="MOVE-Nachweis nach klaeren --anker wiederherstellen. Ohne --ausfuehren nur Plan.")
    x.add_argument("--ausfuehren", action="store_true"); x.add_argument("--freigabe")
    x = s.add_parser("freigabe-verwerfen"); x.add_argument("--freigabe", required=True)
    x = s.add_parser("abmelden"); x.add_argument("--ordner"); x.add_argument("--uid", type=int); x.add_argument("--ausfuehren", action="store_true"); x.add_argument("--freigabe")
    x.add_argument("--klaeren", action="store_true", help="Unklare Abmelde-Freigabe nach Prüfung durch den Nutzer abschließen")
    x.add_argument("--als", choices=("nicht_gesendet", "angenommen"), help="Klärungsergebnis für --klaeren")
    x.add_argument("--wer", default=None, help="Name der klärenden Person (Standard: name aus einstellungen.json)")
    x = s.add_parser("abmeldung-eintragen"); x.add_argument("--datei", required=True)
    x = s.add_parser("abmeldungen"); x.add_argument("--frist", type=int, default=14)
    s.add_parser("update-bereit", help="Nur lesend: Darf das Programm jetzt ersetzt werden?")
    for parser in s.choices.values():
        parser.allow_abbrev = False
    a = p.parse_args(argv)
    if a.befehl == "move-test" and not a.ausfuehren and not a.fortsetzen:
        cmd_move_test(a, None)
        return 0
    if getattr(a, "erlaube_uidplus", False):
        print("GESTOPPT: Der frühere UIDPLUS-Ersatzweg ist deaktiviert. Nur UID MOVE ist zulässig.", file=sys.stderr)
        return 1
    os.umask(0o077)
    for strom in (sys.stdout, sys.stderr):
        if hasattr(strom, "reconfigure"):
            strom.reconfigure(encoding="utf-8", errors="replace")
    z = Path(a.zustand)
    try:
        if a.befehl in ("bestand", "bestand-hash"):
            # Dieselben Dropbox-Ausschlüsse wie bei anhaenge, sonst passt die Liste nicht.
            if z.is_symlink():
                raise Stopp("Zustand darf kein Symlink sein.")
            if z.is_dir():
                einstellungen_laden(z)
            return inventar.run(a, _DROPBOX, _download_pruefen, z)
        if a.befehl == "update-bereit":
            # Ohne Einstellungen und ohne Anlegen von zustand/: nur vorhandene Journale lesen.
            return cmd_update_bereit(a, z) or 0
        if a.befehl != "dropbox-hash":
            if z.is_symlink():
                raise Stopp("Zustand darf kein Symlink sein.")
            if a.befehl == "move-test" and a.fortsetzen:
                p_nachweis = z / "MoveNachweis.json"
                if p_nachweis.is_symlink() or not p_nachweis.is_file():
                    raise Stopp("Kein regulärer MOVE-Nachweis zur Wiederaufnahme. Kein APPEND.")
            if a.befehl != "ablage-pruefen":  # liest nur die Einstellungen
                z.mkdir(parents=True, mode=0o700, exist_ok=True)
            try:
                einstellungen_laden(z)
            except Stopp as ex:
                if a.befehl not in ("einrichten", "zugang"):
                    raise
                # Eine fehlerhafte Datei soll sich über den Dialog reparieren lassen.
                print(f"Hinweis: Bisherige Einstellungen unvollständig gelesen ({ex}).", file=sys.stderr)
        return globals()["cmd_" + a.befehl.replace("-", "_")](a, z) or 0
    except (Stopp, inventar.Fehler) as ex:
        print("GESTOPPT:", ex, file=sys.stderr)
    except (imaplib.IMAP4.error, OSError, ValueError, KeyError, TypeError, AttributeError, IndexError, MemoryError, RecursionError) as ex:
        # Nur der Fehlertyp: Servertexte könnten Inhalte enthalten.
        voll = isinstance(ex, OSError) and ex.errno in (errno.ENOSPC, errno.EDQUOT)
        print("GESTOPPT: Kein freier Speicherplatz. Platz schaffen, aber nichts in zustand/ löschen." if voll
              else f"GESTOPPT: technischer Fehler ({type(ex).__name__})", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
