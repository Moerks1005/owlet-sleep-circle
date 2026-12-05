#!/usr/bin/env bash
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$PROJECT_DIR"

# Optionale .env laden (z. B. CLOUDFLARE_TUNNEL_TOKEN, PORT)
if [ -f ".env" ]; then
    set -a
    # shellcheck disable=SC1091
    source ".env"
    set +a
fi

PORT="${PORT:-8080}"
CLOUDFLARE_TUNNEL_TOKEN="${CLOUDFLARE_TUNNEL_TOKEN:-}"
CLOUDFLARE_PUBLIC_URL="${CLOUDFLARE_PUBLIC_URL:-}"
CF_PID=""

cleanup() {
    if [ -n "$CF_PID" ] && kill -0 "$CF_PID" 2>/dev/null; then
        echo ""
        echo "[Cloudflare] Beende Tunnel (PID ${CF_PID}) ..."
        kill "$CF_PID" 2>/dev/null || true
        wait "$CF_PID" 2>/dev/null || true
    fi
}
trap cleanup EXIT INT TERM

# Virtuelle Umgebung aktivieren, falls vorhanden
if [ -f ".venv/bin/activate" ]; then
    # shellcheck disable=SC1091
    source .venv/bin/activate
fi

# Auf Termux/Android Wake-Lock aktivieren, damit Android den Sammler nicht schläft
if command -v termux-wake-lock >/dev/null 2>&1; then
    termux-wake-lock || true
    echo "[Termux] Wake-Lock aktiviert (Android hält den Dienst im Hintergrund wach)."
fi

# Optional: Cloudflare Tunnel automatisch mitstarten (Variante A)
if [ -n "$CLOUDFLARE_TUNNEL_TOKEN" ]; then
    if command -v cloudflared >/dev/null 2>&1; then
        mkdir -p data
        cloudflared tunnel --no-autoupdate run --token "$CLOUDFLARE_TUNNEL_TOKEN" > data/cloudflared.log 2>&1 &
        CF_PID=$!
        echo "[Cloudflare] Tunnel gestartet (PID ${CF_PID}, Log: data/cloudflared.log)."
    else
        echo "[Cloudflare] Warnung: CLOUDFLARE_TUNNEL_TOKEN ist gesetzt, aber 'cloudflared' ist nicht installiert."
        echo "             Bitte ./scripts/setup_cloudflare.sh ausführen."
    fi
fi

# Lokale WLAN-IP-Adresse ermitteln (Termux, Linux & macOS)
detect_local_ip() {
    local ip=""

    if command -v ip >/dev/null 2>&1; then
        ip="$(ip -4 route get 1.1.1.1 2>/dev/null | awk '{for (i=1; i<=NF; i++) if ($i=="src") {print $(i+1); exit}}' || true)"
        if [ -z "$ip" ]; then
            ip="$(ip -4 addr show wlan0 2>/dev/null | awk '/inet / {sub(/\/.*/, "", $2); print $2; exit}' || true)"
        fi
    fi

    if [ -z "$ip" ] && command -v python3 >/dev/null 2>&1; then
        ip="$(python3 -c "import socket; s=socket.socket(socket.AF_INET, socket.SOCK_DGRAM); s.connect(('8.8.8.8', 80)); print(s.getsockname()[0]); s.close()" 2>/dev/null || true)"
    fi

    if [ -z "$ip" ] && command -v hostname >/dev/null 2>&1; then
        ip="$(hostname -I 2>/dev/null | awk '{print $1}' || true)"
    fi

    if [ -z "$ip" ]; then
        echo "<Tablet-IP>"
    else
        echo "$ip"
    fi
}

LOCAL_IP="$(detect_local_ip)"

echo ""
echo "============================================================"
echo "  Owlet Schlafkreis wird gestartet"
echo "============================================================"
echo ""
echo "  Lokal auf diesem Gerät (Tablet):"
echo "    -> http://localhost:${PORT}"
echo ""
echo "  Für Smartphones im selben WLAN:"
echo "    -> http://${LOCAL_IP}:${PORT}"
if [ -n "$CF_PID" ]; then
    echo ""
    echo "  Von unterwegs (Cloudflare Tunnel aktiv):"
    if [ -n "$CLOUDFLARE_PUBLIC_URL" ]; then
        echo "    -> ${CLOUDFLARE_PUBLIC_URL}"
    else
        echo "    -> Über deine konfigurierte Cloudflare-Domain"
    fi
fi
echo ""
echo "  Zum Beenden: Strg + C drücken"
echo "============================================================"
echo ""

if command -v uvicorn >/dev/null 2>&1; then
    uvicorn app.main:app --host 0.0.0.0 --port "${PORT}" --proxy-headers --forwarded-allow-ips="127.0.0.1"
else
    python3 -m uvicorn app.main:app --host 0.0.0.0 --port "${PORT}" --proxy-headers --forwarded-allow-ips="127.0.0.1"
fi
