#!/usr/bin/env bash
set -euo pipefail

# Manual remote update helper (fallback when not using GitHub Actions).
# Usage:
#   bash scripts/deploy_remote.sh [ssh-host-alias]

SSH_HOST="${1:-xhs-aliyun}"

ssh -o BatchMode=yes "${SSH_HOST}" \
  "git -C /opt/xhs-radar-src fetch origin main && git -C /opt/xhs-radar-src reset --hard origin/main && bash /opt/xhs-radar-src/deploy/ubuntu/update.sh --skip-git-pull"
