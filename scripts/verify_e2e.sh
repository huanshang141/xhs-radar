#!/usr/bin/env bash
set -euo pipefail

# End-to-End Verification Script for XHS Radar
# Runs:
#   1. Backend pytest suite (unit + integration tests with fixture/mock data)
#   2. Frontend production build
#   3. Headless Playwright UI verification (if frontend/tests/e2e_verify.mjs exists)
#   4. Optional --live verification using docs/secret.md (never printing raw secrets)
#
# Usage:
#   bash scripts/verify_e2e.sh [--live] [--skip-playwright]

NVM_NODE_BIN="$(ls -d "$HOME"/.nvm/versions/node/*/bin 2>/dev/null | sort -V | tail -n 1 || true)"
export PATH="${NVM_NODE_BIN:+${NVM_NODE_BIN}:}$HOME/.local/bin:$PATH"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"

RUN_LIVE="false"
SKIP_PLAYWRIGHT="false"

for arg in "$@"; do
  case "$arg" in
    --live)
      RUN_LIVE="true"
      ;;
    --skip-playwright)
      SKIP_PLAYWRIGHT="true"
      ;;
    *)
      echo "Unknown option: $arg" >&2
      echo "Usage: $0 [--live] [--skip-playwright]" >&2
      exit 1
      ;;
  esac
done

echo "=== [1/4] Backend Unit & Integration Tests ==="
(
  cd "${REPO_ROOT}/backend"
  uv sync --dev
  uv run pytest -v
)

echo "=== [2/4] Frontend Typecheck & Production Build ==="
(
  cd "${REPO_ROOT}/frontend"
  if [[ ! -d node_modules ]]; then
    npm ci --no-audit --no-fund || npm install --no-audit --no-fund
  fi
  npm run build
)

SERVER_PID=""
TMP_DIR=""
LIVE_TMP=""
cleanup() {
  local exit_code=$?
  trap - INT TERM EXIT
  if [[ -n "${SERVER_PID}" ]] && kill -0 "${SERVER_PID}" 2>/dev/null; then
    kill "${SERVER_PID}" 2>/dev/null || true
    wait "${SERVER_PID}" 2>/dev/null || true
  fi
  if [[ -n "${TMP_DIR}" && -d "${TMP_DIR}" ]]; then
    rm -rf "${TMP_DIR}"
  fi
  if [[ -n "${LIVE_TMP}" && -d "${LIVE_TMP}" ]]; then
    rm -rf "${LIVE_TMP}"
  fi
  exit "${exit_code}"
}
trap cleanup INT TERM EXIT

start_ephemeral_server() {
  local db_path="$1"
  local port="$2"
  export DATABASE_URL="sqlite+aiosqlite:///${db_path}"
  export SERVE_FRONTEND_DIST="true"
  export FRONTEND_DIST_DIR="${REPO_ROOT}/frontend/dist"
  export ENABLE_SCHEDULER="true"
  export ALLOW_EXTRACTIVE_FALLBACK="true"
  export HOST="127.0.0.1"
  export PORT="${port}"

  (
    cd "${REPO_ROOT}/backend"
    exec uv run uvicorn app.main:app --host 127.0.0.1 --port "${port}" --workers 1
  ) &
  SERVER_PID=$!

  for _ in $(seq 1 40); do
    if ! kill -0 "${SERVER_PID}" 2>/dev/null; then
      echo "ERROR: Ephemeral server exited unexpectedly." >&2
      return 1
    fi
    if curl -fsS "http://127.0.0.1:${port}/healthz" >/dev/null 2>&1; then
      return 0
    fi
    sleep 0.5
  done
  echo "ERROR: Timed out waiting for http://127.0.0.1:${port}/healthz" >&2
  return 1
}

if [[ "${SKIP_PLAYWRIGHT}" != "true" && -f "${REPO_ROOT}/frontend/tests/e2e_verify.mjs" ]]; then
  echo "=== [3/4] Headless Browser Verification (Playwright) ==="
  TMP_DIR="$(mktemp -d)"
  E2E_PORT="${E2E_PORT:-18000}"
  start_ephemeral_server "${TMP_DIR}/e2e_test.db" "${E2E_PORT}"
  (
    cd "${REPO_ROOT}/frontend"
    APP_URL="http://127.0.0.1:${E2E_PORT}" BASE_URL="http://127.0.0.1:${E2E_PORT}" node tests/e2e_verify.mjs
  )
  kill "${SERVER_PID}" 2>/dev/null || true
  wait "${SERVER_PID}" 2>/dev/null || true
  SERVER_PID=""
else
  echo "=== [3/4] Skipping Headless Browser Verification ==="
fi

if [[ "${RUN_LIVE}" == "true" ]]; then
  echo "=== [4/4] Live Verification (docs/secret.md) ==="
  if [[ ! -f "${REPO_ROOT}/docs/secret.md" ]]; then
    echo "ERROR: --live requested, but ${REPO_ROOT}/docs/secret.md is missing." >&2
    exit 1
  fi
  LIVE_TMP="$(mktemp -d)"
  LIVE_PORT="${LIVE_PORT:-18001}"
  start_ephemeral_server "${LIVE_TMP}/live_verify.db" "${LIVE_PORT}"
  uv run --project "${REPO_ROOT}/backend" python "${REPO_ROOT}/scripts/seed_from_secret.py" \
    --api-url "http://127.0.0.1:${LIVE_PORT}" \
    --verify-live
else
  echo "=== [4/4] Live Verification Skipped (pass --live to run) ==="
fi

echo "All requested verification stages completed."
