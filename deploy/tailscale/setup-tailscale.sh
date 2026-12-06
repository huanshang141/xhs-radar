#!/usr/bin/env bash
set -euo pipefail

# Tailscale Private Access Setup for XHS Radar (Ubuntu Cloud VPS)
# Exposes local 127.0.0.1:8000 exclusively over your private Tailnet with automatic HTTPS,
# without opening port 8000 (or 80/443) to the public internet.
#
# Usage:
#   sudo bash deploy/tailscale/setup-tailscale.sh [--authkey tskey-...] [--port 8000] [--with-ufw]

LOCAL_PORT="8000"
AUTH_KEY=""
WITH_UFW="false"

while [[ $# -gt 0 ]]; do
  case "$1" in
    --authkey)
      AUTH_KEY="${2:-}"
      shift 2
      ;;
    --port)
      LOCAL_PORT="${2:-8000}"
      shift 2
      ;;
    --with-ufw)
      WITH_UFW="true"
      shift
      ;;
    *)
      echo "Unknown argument: $1" >&2
      echo "Usage: sudo bash $0 [--authkey tskey-...] [--port 8000] [--with-ufw]" >&2
      exit 1
      ;;
  esac
done

if [[ "$(id -u)" -ne 0 ]]; then
  echo "ERROR: Please run as root (e.g., sudo bash $0)." >&2
  exit 1
fi

echo "[1/4] Installing Tailscale if missing..."
if ! command -v tailscale >/dev/null 2>&1; then
  curl -fsSL https://tailscale.com/install.sh | sh
fi

systemctl enable --now tailscaled

echo "[2/4] Connecting node to Tailnet..."
if [[ -n "${AUTH_KEY}" ]]; then
  tailscale up --auth-key="${AUTH_KEY}" --ssh
else
  tailscale up
fi

echo "[3/4] Configuring Tailscale Serve -> http://127.0.0.1:${LOCAL_PORT}..."
# Keeps XHS Radar bound strictly to 127.0.0.1:8000 while exposing HTTPS inside your Tailnet
tailscale serve --bg "http://127.0.0.1:${LOCAL_PORT}"

if [[ "${WITH_UFW}" == "true" ]]; then
  echo "[4/4] Hardening UFW firewall (SSH + tailscale0 only, block public :${LOCAL_PORT})..."
  if command -v ufw >/dev/null 2>&1; then
    ufw allow OpenSSH
    ufw allow in on tailscale0
    ufw deny "${LOCAL_PORT}/tcp"
    ufw --force enable
  else
    echo "WARNING: ufw not installed; skipping firewall rules." >&2
  fi
else
  echo "[4/4] Skipping UFW configuration (pass --with-ufw to enable)."
fi

echo "Tailscale Serve status:"
tailscale serve status
TS_DNS="$(tailscale status --json | python3 -c 'import json,sys; d=json.load(sys.stdin); print(d.get("Self",{}).get("DNSName","").rstrip("."))' 2>/dev/null || true)"
if [[ -n "${TS_DNS}" ]]; then
  echo "Access XHS Radar privately at: https://${TS_DNS}/"
fi
