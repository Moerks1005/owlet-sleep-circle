#!/usr/bin/env bash
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$PROJECT_DIR"

echo "============================================================"
echo "  Owlet Schlafkreis – Termux-Einrichtung (Galaxy Tab S6 Lite)"
echo "============================================================"
echo ""

echo "[1/4] Aktualisiere Termux-Pakete ..."
pkg update -y && pkg upgrade -y

echo ""
echo "[2/4] Installiere benötigte Pakete (Python, SQLite, Build-Tools) ..."
pkg install -y python sqlite git openssl libffi clang

echo ""
echo "[3/4] Erstelle virtuelle Python-Umgebung (.venv) ..."
if [ ! -d ".venv" ]; then
    python -m venv .venv
fi

# shellcheck disable=SC1091
source .venv/bin/activate

echo ""
echo "[4/4] Installiere Python-Abhängigkeiten aus requirements.txt ..."
pip install --upgrade pip
pip install -r requirements.txt

chmod +x scripts/start.sh scripts/setup_termux.sh scripts/setup_cloudflare.sh

echo ""
echo "============================================================"
echo "  Einrichtung erfolgreich abgeschlossen!"
echo "============================================================"
echo ""
echo "Nächste Schritte auf dem Samsung Galaxy Tab S6 Lite:"
echo ""
echo "  1. (Optional) Wake-Lock manuell testen:"
echo "       termux-wake-lock"
echo "     (wird von start.sh auch automatisch aktiviert)"
echo ""
echo "  2. Owlet Schlafkreis starten:"
echo "       ./scripts/start.sh"
echo ""
echo "  3. Danach im Browser auf dem Tablet öffnen:"
echo "       http://localhost:8080"
echo "     oder vom Smartphone im gleichen WLAN die angezeigte"
echo "     IP-Adresse (http://<Tablet-IP>:8080) aufrufen."
echo ""
echo "Hinweis: Für den 24/7-Betrieb in den Samsung-Einstellungen"
echo "für Termux den Akku auf 'Nicht eingeschränkt' stellen und"
echo "den Akkuschutz (80 %) aktivieren."
echo ""
