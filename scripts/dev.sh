#!/usr/bin/env bash
set -euo pipefail

# Local development runner: starts FastAPI backend (--reload) + Vite frontend dev server.
NVM_NODE_BIN="$(ls -d "$HOME"/.nvm/versions/node/*/bin 2>/dev/null | sort -V | tail -n 1 || true)"
export PATH="${NVM_NODE_BIN:+${NVM_NODE_BIN}:}$HOME/.local/bin:$PATH"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"

mkdir -p "${REPO_ROOT}/data"

BACKEND_HOST="${HOST:-127.0.0.1}"
BACKEND_PORT="${PORT:-8000}"
FRONTEND_PORT="${FRONTEND_PORT:-5173}"

BACKEND_PID=""
FRONTEND_PID=""

cleanup() {
  local exit_code=$?
  trap - INT TERM EXIT
  if [[ -n "${FRONTEND_PID}" ]] && kill -0 "${FRONTEND_PID}" 2>/dev/null; then
    kill "${FRONTEND_PID}" 2>/dev/null || true
    wait "${FRONTEND_PID}" 2>/dev/null || true
  fi
  if [[ -n "${BACKEND_PID}" ]] && kill -0 "${BACKEND_PID}" 2>/dev/null; then
    kill "${BACKEND_PID}" 2>/dev/null || true
    wait "${BACKEND_PID}" 2>/dev/null || true
  fi
  exit "${exit_code}"
}

trap cleanup INT TERM EXIT

echo "Starting XHS Radar backend on http://${BACKEND_HOST}:${BACKEND_PORT} ..."
(
  cd "${REPO_ROOT}/backend"
  export SERVE_FRONTEND_DIST="${SERVE_FRONTEND_DIST:-false}"
  export ENABLE_SCHEDULER="${ENABLE_SCHEDULER:-true}"
  exec uv run uvicorn app.main:app \
    --host "${BACKEND_HOST}" \
    --port "${BACKEND_PORT}" \
    --workers 1 \
    --reload
) &
BACKEND_PID=$!

echo "Waiting for backend /healthz ..."
for _ in $(seq 1 30); do
  if curl -fsS "http://${BACKEND_HOST}:${BACKEND_PORT}/healthz" >/dev/null 2>&1; then
    break
  fi
  sleep 0.5
done

echo "Starting Vite frontend dev server on http://127.0.0.1:${FRONTEND_PORT} ..."
(
  cd "${REPO_ROOT}/frontend"
  exec npm run dev -- --host 127.0.0.1 --port "${FRONTEND_PORT}"
) &
FRONTEND_PID=$!

echo "Dev environment running:"
echo "  Frontend UI : http://127.0.0.1:${FRONTEND_PORT}"
echo "  Backend API : http://${BACKEND_HOST}:${BACKEND_PORT}/docs"
echo "Press Ctrl+C to stop both services."

wait -n "${BACKEND_PID}" "${FRONTEND_PID}"
