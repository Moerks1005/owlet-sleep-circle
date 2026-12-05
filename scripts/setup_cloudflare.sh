#!/usr/bin/env bash
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$PROJECT_DIR"

ENV_FILE="$PROJECT_DIR/.env"

echo "============================================================"
echo "  Owlet Schlafkreis – Cloudflare Tunnel Einrichtung (Var. A)"
echo "============================================================"
echo ""
echo "Damit kannst du sicher & ohne VPN von unterwegs auf die App"
echo "zugreifen. Der Zugriff wird über Cloudflare Access (Zero Trust)"
echo "auf deine freigegebenen E-Mail-Adressen beschränkt."
echo ""

# 1. cloudflared installieren / prüfen
if command -v cloudflared >/dev/null 2>&1; then
    echo "[1/3] cloudflared ist bereits installiert: $(cloudflared --version | head -n 1)"
else
    echo "[1/3] cloudflared wurde nicht gefunden."
    if command -v pkg >/dev/null 2>&1; then
        echo "      Installiere cloudflared über Termux (pkg install cloudflared) ..."
        pkg update -y && pkg install -y cloudflared
    elif command -v brew >/dev/null 2>&1; then
        echo "      Installiere cloudflared über Homebrew ..."
        brew install cloudflared
    else
        echo ""
        echo "Bitte installiere 'cloudflared' zuerst auf deinem System:"
        echo "  - Termux (Android):  pkg install cloudflared"
        echo "  - Debian/Ubuntu:     https://developers.cloudflare.com/cloudflare-one/connections/connect-networks/downloads/"
        echo ""
        exit 1
    fi
fi

echo ""
echo "[2/3] Cloudflare Tunnel Token eingeben"
echo "      Du findest den Token im Cloudflare Zero Trust Dashboard unter:"
echo "      Networks -> Tunnels -> Create a tunnel -> Cloudflared"
echo "      (Der lange Code hinter '--token eyJh...')"
echo ""

read -r -p "Cloudflare Tunnel Token: " CF_TOKEN
CF_TOKEN="$(printf '%s' "$CF_TOKEN" | tr -d '[:space:]')"

if [ -z "$CF_TOKEN" ]; then
    echo "Abbruch: Kein Token eingegeben."
    exit 1
fi

echo ""
read -r -p "Deine öffentliche App-URL (optional, z. B. https://schlaf.deinedomain.de): " CF_URL
CF_URL="$(printf '%s' "$CF_URL" | tr -d '[:space:]')"

# 3. Sicher in .env speichern (ohne andere Einträge zu löschen)
echo ""
echo "[3/3] Speichere Konfiguration sicher in .env ..."
touch "$ENV_FILE"
chmod 600 "$ENV_FILE"

upsert_env() {
    local key="$1"
    local val="$2"
    if grep -q "^${key}=" "$ENV_FILE" 2>/dev/null; then
        # Portable in-place update via temp file
        awk -v k="$key" -v v="$val" '
            index($0, k "=") == 1 { print k "=" v; next }
            { print }
        ' "$ENV_FILE" > "${ENV_FILE}.tmp" && mv "${ENV_FILE}.tmp" "$ENV_FILE"
    else
        printf '%s=%s\n' "$key" "$val" >> "$ENV_FILE"
    fi
}

upsert_env "CLOUDFLARE_TUNNEL_TOKEN" "$CF_TOKEN"
if [ -n "$CF_URL" ]; then
    upsert_env "CLOUDFLARE_PUBLIC_URL" "$CF_URL"
fi
chmod 600 "$ENV_FILE"

echo ""
echo "============================================================"
echo "  Cloudflare Tunnel ist eingerichtet!"
echo "============================================================"
echo ""
echo "Nächste Schritte:"
echo "  1. Stelle im Cloudflare Zero Trust Dashboard sicher, dass:"
echo "     - beim Tunnel als Ziel 'HTTP' -> 'localhost:8080' eingetragen ist"
echo "     - unter Access -> Applications deine Domain geschützt ist"
echo "       (Policy: Allow -> Emails -> nur eure E-Mail-Adressen)"
echo ""
echo "  2. Starte die App wie gewohnt:"
echo "       ./scripts/start.sh"
echo "     Der Cloudflare Tunnel startet jetzt automatisch mit!"
echo ""
echo "  (Zum Deaktivieren einfach CLOUDFLARE_TUNNEL_TOKEN aus .env entfernen.)"
echo ""
