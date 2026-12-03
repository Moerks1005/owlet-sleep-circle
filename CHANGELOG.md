# Changelog

Alle wesentlichen Änderungen an **Owlet Schlafkreis** werden in dieser Datei dokumentiert.  
Das Format orientiert sich an [Keep a Changelog](https://keepachangelog.com/de/1.1.0/) und nutzt [Semantic Versioning](https://semver.org/lang/de/).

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
