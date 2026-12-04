# Changelog

Alle wesentlichen Änderungen an **Owlet Schlafkreis** werden in dieser Datei dokumentiert.  
Das Format orientiert sich an [Keep a Changelog](https://keepachangelog.com/de/1.1.0/) und nutzt [Semantic Versioning](https://semver.org/lang/de/).

## [0.2.3] - 2026-12-04

### Behoben & Verbessert
- **Echte Owlet-Daten beim Löschen von Demo-Daten geschützt:**
  - Neue Spalte `is_demo` in der Tabelle `readings` (inkl. automatischer Migration bestehender Datenbanken: bisherige Demo-Messwerte ohne `raw_json` werden als Demo markiert, echte Owlet-Messwerte mit `raw_json` bleiben geschützt).
  - **„Demo-Daten löschen“** (`/api/demo/clear`) sowie **„Neue Demo-Daten erzeugen“** (`/api/demo/reset`) löschen ab sofort ausschließlich Demo-Messwerte und lassen alle real aufgezeichneten Owlet-Daten unangetastet.

## [0.2.2] - 2026-12-04

### Hinzugefügt
- **Schlafkreis als Startseite & neues unteres Menü (Bottom Navigation):**
  - Auf der Startseite stehen ausschließlich der interaktive Schlafkreis (inkl. Modus-Umschalter, Datumsauswahl, Schnell-Chips & Legende) sowie die aktuellen Live-Daten im Fokus.
  - Alle weiteren Bereiche sind übersichtlich über die feste 4-Tab-Navigation am unteren Rand erreichbar: **Kreis**, **Tagesplan**, **Phasen** (Übersicht & Wachphasen) und **Kurven** (Detail-Kurven).
- **Schlaf- zu Wachphasen-Umwandlung & Teilbereichs-Bearbeitung:**
  - Erkannte Schlafphasen lassen sich direkt im Kreiszentrum per 1-Klick (**„War wach“**) oder über das neue **„Phase korrigieren“-Modal** (**„Teilbereich…“**) ganz oder teilweise in Wachphasen umwandeln.
  - Auch Wachphasen können nun sowohl komplett (**„War Schlaf“**) als auch für frei wählbare Teilzeiträume (Von/Bis) korrigiert werden — der restliche Teil der Phase bleibt sauber erhalten.
  - Alle manuellen Korrekturen (`Wach → Schlaf` und `Schlaf → Wach`) werden gesammelt unter **Manuelle Korrekturen** im Tab *Phasen* angezeigt und können einzeln rückgängig gemacht werden.
- **Demo-Daten im Menü löschen:**
  - Neuer Button **„Demo-Daten löschen“** im Einstellungs-Menü (Backend `/api/demo/clear` & GitHub-Pages-Modus): löscht nur die gespeicherten Schlaf-Messwerte und behält Einstellungen, manuelle Nickerchen und Korrekturen bei.

### Behoben
- Laufende Live-Nickerchen-Timer werden in `/api/predictions` nun auch am Abend nach 18:30 Uhr zuverlässig angezeigt und können jederzeit gestoppt werden.

## [0.2.1] - 2026-12-03

### Verbessert
- **Übersichtlichkeit & Null-Überlappung am Schlafkreis:**
  - Alle frei schwebenden Zeit-Pills innerhalb des Rings entfernt, sodass die zentrale Anzeige (Gesamtschlaf / ausgewählte Phase) auch auf schmalen Smartphones jederzeit komplett frei lesbar bleibt.
  - Kompakte Marker direkt **auf** dem Ring: nummerierte Punkte (`1`, `2`, `3`) auf den gestrichelten Nickerchen-Prognosen, kompakter Mond-Pin (`☾`) für die Schlafenszeit und klare bernsteinfarbene Wach-Pins.
  - Neue **Schnellübersicht-Chip-Leiste** direkt unter dem Kreis: zeigt alle Wachzeiten, prognostizierten Nickerchen und die Schlafenszeit übersichtlich, antippbar und automatisch umbrechend ohne Überlappung.
- **Mobiles Layout & Farbharmonie:**
  - Kompaktere Titel und flexibles Umbrechen in der Tagesplan-Karte (`flex-wrap`) für schmale Handy-Displays.
  - Ruhiges Mondlicht-Blau für die Schlafenszeit passend zur Nacht-Farbpalette.

## [0.2.0] - 2026-12-03

### Hinzugefügt
- **Hybrid-Vorhersage für Nickerchen & Schlafenszeit:**
  - Berechnet altersgerechte Tagespläne auf Basis des hinterlegten Baby-Geburtsdatums kombiniert mit automatisch gelernten, individuellen Wachfenstern.
- **Dynamische Tagesplan-Karte & Prognose im 24h-Kreis:**
  - Neue Übersichtskarte **„Heute geplant“** mit erwarteten Nickerchen und empfohlener Schlafenszeit.
  - Gestrichelte Prognose-Segmente direkt im 24h-Schlafkreis für sofortige Orientierung im Tagesverlauf.
- **Manuelle Nickerchen & Live-Timer:**
  - Nickerchen (z. B. im Kinderwagen oder Tragetuch ohne Owlet-Socke) manuell hinzufügen, bearbeiten, mit Notiz versehen und löschen.
  - Integrierter Live-Timer (**„Nickerchen jetzt starten / stoppen“**) mit automatischer Aktualisierung der Tagesprognose.
- **1-Tipp-Korrektur für Wachphasen:**
  - Falsch erkannte Wachphasen lassen sich mit einem Tipp aus der Auswertung entfernen und bei Bedarf jederzeit wiederherstellen.

### Verbessert
- **Smarte Wachphasen-Erkennung:**
  - Verbesserter Filter mit individueller Puls-Baseline, konfigurierbarer Mindestdauer und wählbarer Empfindlichkeit (`streng`, `ausgewogen`, `sensibel`), um kurzes Unruhigsein zuverlässig von echten Wachphasen zu trennen.

## [0.1.0] - 2026-12-03

### Hinzugefügt
- **Interaktiver Schlafkreis (PWA):**
  - Standardansicht **Nacht (18:00 – 09:00 Uhr, 15 Stunden)** sowie umschaltbare **24h-Tag-Ansicht (00:00 – 24:00 Uhr)**.
  - Farbcodierte Segmente für Tiefschlaf, leichten Schlaf, Wachphasen und „Socke aus“.
  - Automatische Wach-Marker am Kreis mit exakten Uhrzeiten sowie synchronisierte Wachphasen-Liste.
  - Interaktive Segment-Auswahl mit Live-Anzeige im Kreiszentrum (Zeitraum, Dauer, Ø Puls, Min. SpO₂).
  - Detail-Kurven für Herzfrequenz (BPM), Sauerstoffsättigung (SpO₂ %) und Bewegung inkl. Zoom und Touch-Scrubber.
  - Augenschonender Nachtmodus (Standard) und umschaltbarer Tagmodus.
- **Python-Backend & Owlet-Integration:**
  - FastAPI-Server mit SQLite-Speicherung (WAL-Modus) und Hintergrund-Sammler via `pyowletapi`.
  - Realistischer Demo-Modus (Backend + clientseitiger Fallback für GitHub Pages).
  - Einstellungsdialog zum Umschalten zwischen Demo-Modus und eigenem Owlet-Konto (`Region: Europa/Welt`).
- **Samsung Galaxy Tab S6 Lite (2022) & Termux:**
  - Automatische Installations- und Startskripte (`scripts/setup_termux.sh`, `scripts/start.sh`) inkl. `termux-wake-lock`.
  - Ausführliche deutsche Schritt-für-Schritt-Anleitung in `README.md`.
- **GitHub Pages & Automatisierung:**
  - Automatisches GitHub-Pages-Deployment per GitHub Actions (`.github/workflows/pages.yml`).
  - Automatisierte API-Testsuite (`tests/test_api.py`).
