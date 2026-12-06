#!/usr/bin/env bash
set -euo pipefail

# Manual remote update helper (fallback when not using GitHub Actions).
# Syncs local code directly over SSH via rsync (does not require server -> GitHub access).
# Usage:
#   bash scripts/deploy_remote.sh [ssh-host-alias]

SSH_HOST="${1:-xhs-aliyun}"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"

ssh -o BatchMode=yes "${SSH_HOST}" \
  "mkdir -p /opt/xhs-radar-src/backend /opt/xhs-radar-src/deploy /opt/xhs-radar-src/scripts /opt/xhs-radar-src/frontend"

rsync -az --delete --exclude='.venv/' --exclude='__pycache__/' --exclude='.pytest_cache/' --exclude='.ruff_cache/' \
  "${REPO_ROOT}/backend/" "${SSH_HOST}:/opt/xhs-radar-src/backend/"

rsync -az --delete "${REPO_ROOT}/deploy/" "${SSH_HOST}:/opt/xhs-radar-src/deploy/"
rsync -az --delete --exclude='__pycache__/' "${REPO_ROOT}/scripts/" "${SSH_HOST}:/opt/xhs-radar-src/scripts/"
rsync -az --delete --exclude='node_modules/' --exclude='dist/' \
  "${REPO_ROOT}/frontend/" "${SSH_HOST}:/opt/xhs-radar-src/frontend/"

ssh -o BatchMode=yes "${SSH_HOST}" "bash /opt/xhs-radar-src/deploy/ubuntu/update.sh --skip-git-pull"
