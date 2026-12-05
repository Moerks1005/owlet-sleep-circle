# Owlet Schlafkreis

**Owlet Schlafkreis** ist eine lokale, übersichtliche Web-App für Eltern, die den Schlafverlauf ihres Babys als ruhige, sofort ablesbare Schlafuhr darstellt – optimiert für ein **Samsung Galaxy Tab S6 Lite (2022)** im 24/7-Heimbetrieb und den Zugriff vom Smartphone im selben WLAN.

## Überblick

- **18:00–09:00 Nachtkreis:** Die gesamte Nacht auf einen Blick als 15-Stunden-Kreisdiagramm.
- **24h-Ansicht:** Vollständiger Tages- und Nachtüberblick inklusive Tagschläfchen.
- **Wachphasen-Erkennung:** Markiert Wachphasen und Unterbrechungen automatisch und zählt Dauer sowie Häufigkeit.
- **Live-Werte:** Aktueller Schlafstatus, Herzfrequenz, Sauerstoffsättigung und Verbindungsstatus.
- **Demo-Modus:** Sofort einsatzbereit mit realistischen Beispieldaten – ganz ohne Owlet-Zugangsdaten zum Ausprobieren.

> **Wichtiger Sicherheitshinweis**
> Die originale **Owlet-Basisstation** bleibt zu **100 % autark** und ist weiterhin das **einzige primäre Alarmsystem**. *Owlet Schlafkreis* liest lediglich Daten für die visuelle Schlafübersicht aus und ersetzt **keine** medizinische Überwachung und **keine** akustischen/optischen Alarme der Basisstation.

## Neu in v0.2.0

- **Schlaf- & Nickerchen-Prognose:** Kombiniert das Geburtsdatum deines Babys mit gelernten Wachfenstern zu einer dynamischen Tagesplan-Karte (*„Heute geplant“*) inklusive gestrichelter Prognose-Segmente direkt im 24h-Kreis.
- **Manuelle Nickerchen & Live-Timer:** Schläfchen ohne Socke (z. B. im Kinderwagen) per Live-Timer (*„Nickerchen jetzt starten / stoppen“*) erfassen oder manuell anlegen, bearbeiten und löschen.
- **Wachphasen-Korrektur mit 1 Tipp:** Falsch erkannte Wachphasen direkt aus der Nachtübersicht ausblenden und bei Bedarf wiederherstellen.
- **Smarter Empfindlichkeits-Filter:** Verbesserte Wachphasen-Erkennung mit Puls-Baseline, anpassbarer Mindestdauer und drei Stufen (*streng*, *ausgewogen*, *sensibel*) in den Einstellungen.

---

## Schritt-für-Schritt-Anleitung für das Samsung Galaxy Tab S6 Lite (2022)

### 1. Samsung-Einstellungen für den 24/7-Betrieb vorbereiten

Damit Android die App über Nacht nicht beendet und der Akku geschont wird:

1. **Akkuschutz auf 80 % aktivieren:**
   *Einstellungen → Akku → Akkuschutz → Maximal (80 %)* (bei älterer One-UI-Version: *Akku → Weitere Akkueinstellungen → Akku schützen*). So kann das Tablet dauerhaft am Ladegerät bleiben.
2. **Akku-Einschränkung für Termux aufheben** *(nach Schritt 2)*:
   *Einstellungen → Apps → Termux → Akku → **Nicht eingeschränkt***.
3. **Tiefer Standby für Termux deaktivieren** *(nach Schritt 2)*:
   *Einstellungen → Akku → Grenzen der Hintergrundnutzung → Apps im tiefen Standby* prüfen und sicherstellen, dass **Termux** dort **nicht** eingetragen ist (am besten zu *Apps nie im Standby* hinzufügen).

### 2. Termux über F-Droid installieren

> **Wichtig:** Installiere **nicht** die veraltete Termux-Version aus dem Google Play Store – diese erhält keine Paket-Updates mehr und funktioniert nicht zuverlässig.

1. Lade **F-Droid** auf dem Tablet herunter: [https://f-droid.org](https://f-droid.org)
2. Öffne F-Droid, suche nach **Termux** und installiere die App.
3. Öffne Termux einmal und führe danach die Schritte aus Punkt 1 (Akku → *Nicht eingeschränkt* & *Tiefer Standby* aus) für Termux durch.

### 3. Projekt auf das Tablet übertragen & einrichten

Übertrage den Ordner `owlet-sleep-circle` auf das Tablet (z. B. per `git clone`, USB-Kabel oder ZIP-Download). Falls du Dateien aus dem Android-Download-Ordner kopieren möchtest, gib Termux einmalig Speicherzugriff (`termux-setup-storage`) und kopiere das Projekt ins Termux-Home-Verzeichnis (`~/owlet-sleep-circle`), da dort Ausführungsrechte unterstützt werden:

```bash
cd ~/owlet-sleep-circle
chmod +x scripts/setup_termux.sh scripts/start.sh
./scripts/setup_termux.sh
```

Das Setup-Skript aktualisiert Termux, installiert Python, SQLite und benötigte Build-Werkzeuge, legt eine virtuelle Umgebung (`.venv`) an und installiert alle Python-Abhängigkeiten.

### 4. Owlet Schlafkreis starten

```bash
./scripts/start.sh
```

Das Skript aktiviert automatisch `termux-wake-lock` (damit das Tablet den Datensammler nicht pausiert) und zeigt dir beide Adressen im Terminal an:

- **Direkt auf dem Tablet:** `http://localhost:8080`
- **Für Smartphones im selben WLAN:** `http://<Tablet-IP>:8080`

### 5. Auf dem Smartphone als App installieren

1. Öffne im Browser deines Smartphones (im selben WLAN) die angezeigte Adresse `http://<Tablet-IP>:8080`.
2. Tippe im Browser-Menü auf **„Zum Startbildschirm hinzufügen“** (Android/Chrome bzw. iOS/Safari → Teilen-Symbol → *Zum Home-Bildschirm*).
3. Danach startet *Owlet Schlafkreis* wie eine native App im Vollbild.

### 6. Vom Demo-Modus auf dein echtes Owlet-Konto wechseln

Standardmäßig startet *Owlet Schlafkreis* im **Demo-Modus**, damit du die Oberfläche sofort testen kannst. Sobald alles läuft:

1. Öffne in der App die **Einstellungen** (Zahnrad-Symbol).
2. Deaktiviere den **Demo-Modus** bzw. wähle den Live-/Owlet-Modus.
3. Gib deine Owlet-Zugangsdaten ein und wähle als Region **`Europe`** (`eu`).
4. Speichere die Einstellungen – der Datensammler verbindet sich anschließend automatisch mit deinem Owlet-Konto.

---

## Lokal auf PC / Mac / Linux testen

Zum schnellen Ausprobieren oder Entwickeln auf einem normalen Rechner:

```bash
cd owlet-sleep-circle
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
./scripts/start.sh
```

Anschließend im Browser `http://localhost:8080` öffnen.

### Automatisierte Tests ausführen

```bash
pytest -v
```

---

## Fernzugriff von unterwegs (ohne VPN) mit Cloudflare Tunnel & Access

Mit **Cloudflare Tunnel + Cloudflare Access (Zero Trust)** kannst du von unterwegs sicher per HTTPS auf *Owlet Schlafkreis* zugreifen – **ohne VPN am Handy**, **ohne Port-Freigabe im Router** und dauerhaft kostenlos im Cloudflare-Free-Tarif (du benötigst lediglich eine eigene Domain).

### 1. Domain bei Cloudflare einbinden (einmalig)
1. Kostenloses Konto auf [dash.cloudflare.com](https://dash.cloudflare.com) anlegen.
2. Eigene Domain hinzufügen (Free-Plan) und die Nameserver bei deinem Domain-Anbieter auf Cloudflare umstellen.

### 2. Cloudflare Tunnel anlegen
1. Öffne **Cloudflare Zero Trust** ([one.dash.cloudflare.com](https://one.dash.cloudflare.com)) → **Networks → Tunnels → Create a tunnel → Cloudflared**.
2. Vergib einen Namen (z. B. `owlet-tablet`) und kopiere den angezeigten **Tunnel-Token** (`eyJh...`).
3. Unter **Public Hostname** eine Subdomain eintragen:
   - **Subdomain:** z. B. `schlaf` → **Domain:** `deinedomain.de`
   - **Service Type:** `HTTP` → **URL:** `localhost:8080`

### 3. Zugriff mit Cloudflare Access absichern (wichtig!)
Damit die Schlafdaten **nicht** öffentlich im Internet sichtbar sind:
1. Im Zero-Trust-Dashboard: **Access → Applications → Add an application → Self-hosted**.
2. Als Domain deine Subdomain (`schlaf.deinedomain.de`) eintragen, **Session Duration** z. B. auf `1 month` stellen.
3. Eine **Policy** anlegen:
   - **Action:** `Allow`
   - **Include → Emails:** nur eure eigenen E-Mail-Adressen eintragen (z. B. Mama & Papa).
4. Als Login-Methode ist **One-time PIN** (Einmal-Code per E-Mail) sofort aktiv – optional lässt sich auch Google-Login aktivieren.

### 4. Auf dem Tablet (Termux) aktivieren
```bash
cd ~/owlet-sleep-circle
chmod +x scripts/setup_cloudflare.sh
./scripts/setup_cloudflare.sh
```
Das Skript installiert `cloudflared` in Termux und speichert deinen Tunnel-Token sicher in `.env`. Beim nächsten Start von `./scripts/start.sh` startet der Tunnel automatisch mit! Danach kannst du `https://schlaf.deinedomain.de` am Handy öffnen, einmalig per E-Mail-Code anmelden und als App auf den Startbildschirm legen.

