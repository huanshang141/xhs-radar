#!/usr/bin/env bash
set -euo pipefail

# Lightweight incremental update script for XHS Radar on Ubuntu Cloud VPS.
# Preserves /opt/xhs-radar/data (SQLite DB), /etc/xhs-radar/xhs-radar.env,
# backend/.venv, and xhsradar user's ~/.local / ~/.cache / ~/.npm.
#
# Usage:
#   sudo bash deploy/ubuntu/update.sh [--skip-git-pull] [--skip-frontend-build]

APP_USER="${APP_USER:-xhsradar}"
APP_DIR="${APP_DIR:-/opt/xhs-radar}"
SKIP_GIT_PULL="false"
SKIP_FRONTEND_BUILD="false"

for arg in "$@"; do
  case "$arg" in
    --skip-git-pull)
      SKIP_GIT_PULL="true"
      ;;
    --skip-frontend-build)
      SKIP_FRONTEND_BUILD="true"
      ;;
    *)
      echo "Unknown option: $arg" >&2
      echo "Usage: sudo bash $0 [--skip-git-pull] [--skip-frontend-build]" >&2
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

echo "[1/6] Updating source repository..."
if [[ "${SKIP_GIT_PULL}" == "false" ]]; then
  git -C "${REPO_ROOT}" fetch origin main
  git -C "${REPO_ROOT}" reset --hard origin/main
else
  echo "Skipping git pull (--skip-git-pull)."
fi

echo "[2/6] Creating online SQLite backup..."
DB_FILE="${APP_DIR}/data/xhs_radar.db"
BACKUP_DIR="${APP_DIR}/data/backups"
if [[ -f "${DB_FILE}" ]]; then
  mkdir -p "${BACKUP_DIR}"
  BACKUP_FILE="${BACKUP_DIR}/xhs_radar_$(date +%Y%m%d_%H%M%S).db"
  sqlite3 "${DB_FILE}" ".backup '${BACKUP_FILE}'"
  chown -R "${APP_USER}:${APP_USER}" "${BACKUP_DIR}"
  chmod 0750 "${BACKUP_DIR}"
  ls -1t "${BACKUP_DIR}"/xhs_radar_*.db 2>/dev/null | tail -n +6 | xargs -r rm -f
  echo "Backup saved: ${BACKUP_FILE}"
else
  echo "No existing database at ${DB_FILE}; skipping backup."
fi

echo "[3/6] Syncing application files..."
rsync -a --delete \
  --exclude='.venv/' \
  --exclude='__pycache__/' \
  --exclude='.pytest_cache/' \
  --exclude='.ruff_cache/' \
  "${REPO_ROOT}/backend/" "${APP_DIR}/backend/"

rsync -a --delete "${REPO_ROOT}/deploy/" "${APP_DIR}/deploy/"
rsync -a --delete --exclude='__pycache__/' "${REPO_ROOT}/scripts/" "${APP_DIR}/scripts/"

if [[ "${SKIP_FRONTEND_BUILD}" == "true" ]]; then
  if [[ ! -f "${REPO_ROOT}/frontend/dist/index.html" ]]; then
    echo "ERROR: ${REPO_ROOT}/frontend/dist/index.html not found with --skip-frontend-build." >&2
    exit 1
  fi
  mkdir -p "${APP_DIR}/frontend/dist"
  rsync -a --delete "${REPO_ROOT}/frontend/dist/" "${APP_DIR}/frontend/dist/"
else
  rsync -a --delete \
    --exclude='node_modules/' \
    --exclude='dist/' \
    "${REPO_ROOT}/frontend/" "${APP_DIR}/frontend/"
  chown -R "${APP_USER}:${APP_USER}" "${APP_DIR}/frontend"
  sudo -u "${APP_USER}" bash -c "cd '${APP_DIR}/frontend' && npm ci --no-audit --no-fund && NODE_OPTIONS='--max-old-space-size=768' npm run build"
fi

chown -R "${APP_USER}:${APP_USER}" \
  "${APP_DIR}/backend" \
  "${APP_DIR}/frontend" \
  "${APP_DIR}/deploy" \
  "${APP_DIR}/scripts"

echo "[4/6] Syncing Python dependencies..."
sudo -u "${APP_USER}" bash -c "export PATH=\"${APP_DIR}/.local/bin:\$PATH\" && cd '${APP_DIR}/backend' && uv sync --no-dev"

echo "[5/6] Checking systemd unit & restarting service..."
if ! cmp -s "${APP_DIR}/deploy/ubuntu/xhs-radar.service" /etc/systemd/system/xhs-radar.service; then
  cp "${APP_DIR}/deploy/ubuntu/xhs-radar.service" /etc/systemd/system/xhs-radar.service
  systemctl daemon-reload
fi
systemctl restart xhs-radar.service

echo "[6/6] Verifying service health..."
HEALTH_JSON=""
for _ in $(seq 1 15); do
  if HEALTH_JSON="$(curl -fsS http://127.0.0.1:8000/healthz 2>/dev/null)"; then
    ROOT_CODE="$(curl -fsS -o /dev/null -w '%{http_code}' http://127.0.0.1:8000/ 2>/dev/null || echo 000)"
    if [[ "${ROOT_CODE}" == "200" ]]; then
      COMMIT_SHA="$(git -C "${REPO_ROOT}" rev-parse --short HEAD 2>/dev/null || echo unknown)"
      echo "Deploy healthy! Commit: ${COMMIT_SHA}"
      echo "Health: ${HEALTH_JSON}"
      exit 0
    fi
  fi
  sleep 1
done

echo "ERROR: xhs-radar failed health verification after restart." >&2
systemctl status xhs-radar --no-pager || true
journalctl -u xhs-radar -n 50 --no-pager || true
exit 1
