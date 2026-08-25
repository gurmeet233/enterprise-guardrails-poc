#!/usr/bin/env bash
# Runs the full Promptfoo suite against a locally running EAGG backend.
#
# Usage (from repo root or from promptfoo/):
#   bash promptfoo/scripts/run-local.sh
#   bash promptfoo/scripts/run-local.sh blocking
#
# Assumes the backend is already running (see repo root README for
# `uvicorn backend.main:app` / docker-compose instructions). This script
# does not start it.
set -euo pipefail

TIER="${1:-all}"
TARGET_URL="${EAGG_TARGET_URL:-http://localhost:8000}"

cd "$(dirname "${BASH_SOURCE[0]}")/.."

echo "Checking backend health at ${TARGET_URL}/api/v1/health ..."
if ! curl -sf --max-time 5 "${TARGET_URL}/api/v1/health" > /dev/null; then
  echo "Could not reach the backend at ${TARGET_URL}. Start it first (see repo root README), or set EAGG_TARGET_URL." >&2
  exit 1
fi
echo "Backend is up."

if [ ! -d "node_modules" ]; then
  echo "Installing promptfoo (npm install) ..."
  npm install
fi

export EAGG_TARGET_URL="${TARGET_URL}"

case "$TIER" in
  blocking) npm run eval:blocking ;;
  advisory) npm run eval:advisory ;;
  *)        npm run eval:report ;;
esac

echo ""
echo "Reports written to promptfoo/reports/. Run 'npm run view' for the interactive UI."
