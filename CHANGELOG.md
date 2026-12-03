# Changelog

Alle wesentlichen Änderungen an **Owlet Schlafkreis** werden in dieser Datei dokumentiert.  
Das Format orientiert sich an [Keep a Changelog](https://keepachangelog.com/de/1.1.0/) und nutzt [Semantic Versioning](https://semver.org/lang/de/).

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
