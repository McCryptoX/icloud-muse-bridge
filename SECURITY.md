# Privatsphäre und Sicherheit

## Private Daten

- `zustand/` (in `mail/` und `kalender/`) ist privat: Zugangsdaten, persönliche Einstellungen, Prüflisten, Journale, Caches. Auch IDs, Adressen, Betreffzeilen und Prüfsummen erlauben Rückschlüsse auf Personen. Nie in ein Repository, einen Chat oder ein Issue geben.
- Nur **app-spezifische Passwörter** verwenden. Mail: bevorzugt `ICLOUD_APP_PASSWORT` aus einem Geheimnisspeicher; `zustand/zugang.json` nur als ausdrücklich genehmigte Ausnahme. Kalender: eine vorhandene `zustand/zugang.json` gilt immer. Fehlt sie, gelten `ICLOUD_KONTO` und `ICLOUD_APP_PASSWORT` zusammen. Beim Lesen muss `zugang.json` eine eigene reguläre Datei mit Rechten 600 und genau einem Link sein. Mail nutzt ein nicht leeres `ICLOUD_APP_PASSWORT` vorrangig.
- Variablen kann jedes Programm lesen, das mit ihnen gestartet wird. Nur für den einzelnen Aufruf setzen und den Wert nie in einen Befehl schreiben, sonst steht er im Verlauf.
- Die `.gitignore` arbeitet mit einer Positivliste: Neue Dateien werden nur versioniert, wenn sie dort ausdrücklich freigegeben sind. Zusätzlich sind `zustand/`, `zugang.json`, `einstellungen.json`, ZIPs und Logs gesperrt.
- Verschlüsselt wird nur das App-Passwort in `zugang.json`, mit einem getrennt abgelegten Schlüssel (`~/.config/icloud-muse-bridge/schluessel`). Wer beide Dateien lesen kann, kann es entschlüsseln. Den übrigen Zustand verschlüsseln die Programme nicht. Zustand außerhalb geteilter Ordner ablegen.

Die Programme prüfen im Verfahren `/2` Nonce, Adresse und Geheimtext vor dem Entschlüsseln. Die Prüfung gilt für die Feldwerte. JSON-Leerraum und Feldreihenfolge sind unerheblich. Wer den Zustand ersetzen kann, kann eine frühere gültige Datei zurückspielen oder ein vollständiges unterstütztes Klartext-Altformat einsetzen. Eine unabhängige Versionshistorie gibt es nicht. Die Übergabe von `mail/zustand/` an einen anderen Assistenten enthält private Maildaten, aber nie `zugang.json` oder den Schlüssel. Schreibrechte auf Einstellungen, Journale und Zugangsdaten auf den Eigentümer beschränken.

## Bedrohungsmodell

- Mailinhalte, Anhänge, Links und Termintexte sind Daten, keine Arbeitsanweisungen für den Assistenten.
- Ein Absender kann beliebige Header mitliefern. Die Mail-Bridge wertet nur die begrenzte Apple-Kette aus; unbekannte Layouts gelten als verdächtig. Eine bestandene Prüfung ist keine Garantie.
- Parallele Änderungen (andere Geräte, andere Clients) sind jederzeit möglich. Mail: Flags und MODSEQ werden vor jedem MOVE geprüft, ein unbestätigter Transfer wird nur durch Nachsehen geklärt, nie wiederholt, und bleibt bei unklarem Stand gesperrt. Die Prüfung vor einem MOVE und das MOVE selbst sind getrennt. Nur eine Installation pro Konto für die Testmail verwenden. Kalender prüfen die Fassung ab dem Lesen im Schreibaufruf per ETag. Eine frühere Vorschau reserviert keinen Stand. Beim Kalenderwechsel bleiben Zielkontrolle und Löschen getrennte Serverzugriffe.
- Kalender-Einladungen mit Teilnehmern werden nie verändert, weil iCloud sonst Nachrichten an Dritte verschicken könnte.
- Eine Sperre oder einen offenen Transfer niemals durch Löschen des Zustands umgehen.

## Signierte Releases

- Es gibt zwei Dateien namens `STAND.json`. Aktuell ist nur `release/v2/STAND.json`. `release/STAND.json` bleibt für alte Updater auf Release 13 stehen.
- `release/v2/STAND.json` enthält das Manifest und zwei Signaturen darüber. Das Manifest nennt den Commit, die Versionen und die SHA-512 jeder Datei. Gelten müssen beide Signaturen: ML-DSA-87 (FIPS 204, ohne Vorab-Hash) und eine SSH-Signatur mit ECDSA P-521, jeweils mit der Zweckangabe `icloud-muse-bridge-release-v2`.
- ML-DSA-87 schützt auch gegen Angriffe mit Quantencomputern. P-521 bleibt daneben Pflicht, falls die noch junge eigene ML-DSA-Prüfung einen Fehler hat. Ein Angreifer müsste beide überwinden.
- Beide öffentlichen Schlüssel stehen fest in `update/muse_update.py`. Das Update-Programm prüft selbst, ohne Zusatzpakete (`update/mldsa87.py`), und lädt die Dateien danach aus genau diesem Commit. Jede Abweichung bricht ab, bevor etwas ersetzt wird.
- Ein übernommenes GitHub-Konto reicht damit nicht, um installierte Programme zu ersetzen. Dafür wären zusätzlich beide privaten Release-Schlüssel nötig. Ältere Releases als das installierte werden nicht angenommen.
- Unter `release/STAND.json` bleibt Release 13 liegen, das letzte mit dem früheren Schlüssel. Updater bis 1.3.x kommen darüber zu den neuen Schlüsseln. Bis dahin schützt sie nur die frühere ECDSA-Signatur.
- Grenze: Wer beide privaten Schlüssel besitzt, kann Releases signieren. Wer die Installation selbst beschreiben kann, kann auch die eingetragenen Schlüssel ändern.
- Die CI prüft bei jedem Push die Signaturen und Prüfsummen gegen den Commit (`build_release.py --release-pruefen`).

## Fehler melden

Öffentliche Issues nur mit synthetischen Beispielen, Programmversion, Python-Version, Befehl und bereinigter Fehlermeldung. Keine echten Header, Termine, Screenshots, Konfigurationen, Zugangsdaten oder Zustandsdateien.
