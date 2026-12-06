#!/usr/bin/env bash
set -euo pipefail

# Simulates Ubuntu cloud production deployment locally in WSL:
#   1. Syncs backend environment (uv sync)
#   2. Builds frontend SPA (frontend/dist)
#   3. Launches single-worker uvicorn bound to 127.0.0.1:8000 serving frontend/dist + API
#   4. Verifies /healthz and SPA / response
#
# Usage:
#   bash scripts/simulate_ubuntu_prod.sh             # Run in foreground (Ctrl+C to stop)
#   bash scripts/simulate_ubuntu_prod.sh --check-only # Start, verify /healthz + /, then stop cleanly
#   bash scripts/simulate_ubuntu_prod.sh --skip-build # Reuse existing frontend/dist

NVM_NODE_BIN="$(ls -d "$HOME"/.nvm/versions/node/*/bin 2>/dev/null | sort -V | tail -n 1 || true)"
export PATH="${NVM_NODE_BIN:+${NVM_NODE_BIN}:}$HOME/.local/bin:$PATH"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"

CHECK_ONLY="false"
SKIP_BUILD="false"
HOST="${HOST:-127.0.0.1}"
PORT="${PORT:-8000}"

for arg in "$@"; do
  case "$arg" in
    --check-only)
      CHECK_ONLY="true"
      ;;
    --skip-build)
      SKIP_BUILD="true"
      ;;
    *)
      echo "Unknown option: $arg" >&2
      echo "Usage: $0 [--check-only] [--skip-build]" >&2
      exit 1
      ;;
  esac
done

mkdir -p "${REPO_ROOT}/data"

echo "[1/4] Syncing backend dependencies..."
(
  cd "${REPO_ROOT}/backend"
  uv sync --no-dev
)

if [[ "${SKIP_BUILD}" != "true" ]]; then
  echo "[2/4] Installing frontend dependencies and building production SPA..."
  (
    cd "${REPO_ROOT}/frontend"
    if [[ ! -d node_modules ]]; then
      npm ci --no-audit --no-fund || npm install --no-audit --no-fund
    fi
    npm run build
  )
else
  echo "[2/4] Skipping frontend build (--skip-build)."
fi

if [[ ! -f "${REPO_ROOT}/frontend/dist/index.html" ]]; then
  echo "ERROR: ${REPO_ROOT}/frontend/dist/index.html not found." >&2
  exit 1
fi

export SERVE_FRONTEND_DIST="true"
export FRONTEND_DIST_DIR="${REPO_ROOT}/frontend/dist"
export ENABLE_SCHEDULER="${ENABLE_SCHEDULER:-true}"
export DATABASE_URL="${DATABASE_URL:-sqlite+aiosqlite:///${REPO_ROOT}/data/xhs_radar.db}"
export HOST="${HOST}"
export PORT="${PORT}"

UVICORN_PID=""
cleanup() {
  local exit_code=$?
  trap - INT TERM EXIT
  if [[ -n "${UVICORN_PID}" ]] && kill -0 "${UVICORN_PID}" 2>/dev/null; then
    kill "${UVICORN_PID}" 2>/dev/null || true
    wait "${UVICORN_PID}" 2>/dev/null || true
  fi
  exit "${exit_code}"
}
trap cleanup INT TERM EXIT

echo "[3/4] Starting single-worker production uvicorn on http://${HOST}:${PORT} ..."
(
  cd "${REPO_ROOT}/backend"
  exec uv run --no-sync uvicorn app.main:app \
    --host "${HOST}" \
    --port "${PORT}" \
    --workers 1 \
    --proxy-headers \
    --forwarded-allow-ips=127.0.0.1
) &
UVICORN_PID=$!

echo "[4/4] Waiting for /healthz ..."
HEALTH_OK="false"
for _ in $(seq 1 40); do
  if ! kill -0 "${UVICORN_PID}" 2>/dev/null; then
    echo "ERROR: uvicorn process exited unexpectedly." >&2
    exit 1
  fi
  if curl -fsS "http://${HOST}:${PORT}/healthz" >/dev/null 2>&1; then
    HEALTH_OK="true"
    break
  fi
  sleep 0.5
done

if [[ "${HEALTH_OK}" != "true" ]]; then
  echo "ERROR: Timed out waiting for http://${HOST}:${PORT}/healthz" >&2
  exit 1
fi

HEALTH_BODY="$(curl -fsS "http://${HOST}:${PORT}/healthz")"
echo "Health check OK: ${HEALTH_BODY}"

SPA_STATUS="$(curl -s -o /dev/null -w '%{http_code}' "http://${HOST}:${PORT}/")"
if [[ "${SPA_STATUS}" != "200" ]]; then
  echo "ERROR: Expected HTTP 200 for SPA root '/', got ${SPA_STATUS}" >&2
  exit 1
fi
echo "Frontend SPA root '/' serving HTTP 200 OK."

if [[ "${CHECK_ONLY}" == "true" ]]; then
  echo "Production simulation check succeeded (--check-only); shutting down cleanly."
  exit 0
fi

echo "XHS Radar Ubuntu production simulation running at http://${HOST}:${PORT}"
echo "Press Ctrl+C to stop."
wait "${UVICORN_PID}"
