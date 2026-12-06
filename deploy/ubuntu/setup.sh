#!/usr/bin/env bash
set -euo pipefail

# Ubuntu 22.04 / 24.04 Cloud Server Setup Script for XHS Radar
# Usage: sudo bash deploy/ubuntu/setup.sh [--with-nginx]

APP_USER="${APP_USER:-xhsradar}"
APP_DIR="${APP_DIR:-/opt/xhs-radar}"
ENV_DIR="/etc/xhs-radar"
ENV_FILE="${ENV_DIR}/xhs-radar.env"
WITH_NGINX="false"

for arg in "$@"; do
  case "$arg" in
    --with-nginx)
      WITH_NGINX="true"
      ;;
    *)
      echo "Unknown option: $arg" >&2
      echo "Usage: sudo bash $0 [--with-nginx]" >&2
      exit 1
      ;;
  esac
done

if [[ "$(id -u)" -ne 0 ]]; then
  echo "ERROR: Please run as root (e.g., sudo bash $0)." >&2
  exit 1
fi

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/../.." && pwd)"

echo "[1/7] Installing system prerequisites..."
export DEBIAN_FRONTEND=noninteractive
apt-get update -y
apt-get install -y --no-install-recommends \
  curl ca-certificates git build-essential python3 python3-venv python3-pip sqlite3

if [[ "${WITH_NGINX}" == "true" ]]; then
  apt-get install -y --no-install-recommends nginx
fi

if ! command -v node >/dev/null 2>&1 || [[ "$(node -v | sed 's/v//' | cut -d. -f1)" -lt 20 ]]; then
  echo "[2/7] Installing Node.js 22.x..."
  curl -fsSL https://deb.nodesource.com/setup_22.x | bash -
  apt-get install -y --no-install-recommends nodejs
else
  echo "[2/7] Node.js $(node -v) already installed."
fi

echo "[3/7] Ensuring service user '${APP_USER}' and directories..."
if ! id -u "${APP_USER}" >/dev/null 2>&1; then
  useradd --system --create-home --home-dir "${APP_DIR}" --shell /usr/sbin/nologin "${APP_USER}"
fi
mkdir -p "${APP_DIR}" "${APP_DIR}/data" "${ENV_DIR}"

echo "[4/7] Syncing application source to ${APP_DIR}..."
# Copy code cleanly while excluding local secrets, .env, git history, caches, and local data
tar -C "${REPO_ROOT}" \
  --exclude=".git" \
  --exclude=".env" \
  --exclude=".env.*" \
  --exclude="docs/secret.md" \
  --exclude="data" \
  --exclude="backend/.venv" \
  --exclude="backend/__pycache__" \
  --exclude="frontend/node_modules" \
  --exclude="frontend/dist" \
  -cf - . | tar -C "${APP_DIR}" -xf -

chown -R "${APP_USER}:${APP_USER}" "${APP_DIR}"

echo "[5/7] Installing uv & Python dependencies..."
if ! sudo -u "${APP_USER}" bash -c 'command -v uv >/dev/null 2>&1 || [ -x "$HOME/.local/bin/uv" ]'; then
  sudo -u "${APP_USER}" bash -c 'curl -LsSf https://astral.sh/uv/install.sh | sh'
fi
sudo -u "${APP_USER}" bash -c "export PATH=\"${APP_DIR}/.local/bin:\$PATH\" && cd '${APP_DIR}/backend' && uv sync --no-dev"

echo "[6/7] Building frontend SPA..."
sudo -u "${APP_USER}" bash -c "cd '${APP_DIR}/frontend' && npm ci --no-audit --no-fund && NODE_OPTIONS='--max-old-space-size=768' npm run build"

if [[ ! -f "${ENV_FILE}" ]]; then
  cat > "${ENV_FILE}" <<EOF
APP_ENV=production
HOST=127.0.0.1
PORT=8000
LOG_LEVEL=INFO
DATABASE_URL=sqlite+aiosqlite:///${APP_DIR}/data/xhs_radar.db
ENABLE_SCHEDULER=true
ALLOW_EXTRACTIVE_FALLBACK=false
SERVE_FRONTEND_DIST=true
FRONTEND_DIST_DIR=${APP_DIR}/frontend/dist
EOF
fi
chown root:"${APP_USER}" "${ENV_FILE}"
chmod 0640 "${ENV_FILE}"
chmod 0750 "${APP_DIR}/data"

echo "[7/7] Installing systemd service..."
cp "${APP_DIR}/deploy/ubuntu/xhs-radar.service" /etc/systemd/system/xhs-radar.service
systemctl daemon-reload
systemctl enable xhs-radar.service
systemctl restart xhs-radar.service

if [[ "${WITH_NGINX}" == "true" ]]; then
  cp "${APP_DIR}/deploy/ubuntu/nginx.conf" /etc/nginx/sites-available/xhs-radar
  ln -sf /etc/nginx/sites-available/xhs-radar /etc/nginx/sites-enabled/xhs-radar
  rm -f /etc/nginx/sites-enabled/default
  nginx -t
  systemctl enable nginx
  systemctl restart nginx
fi

echo "Setup complete! Checking service health..."
sleep 2
curl -fsS http://127.0.0.1:8000/healthz && echo ""
echo "Manage service with: sudo systemctl status xhs-radar"
