#!/usr/bin/env bash
set -euo pipefail

# Native local / VPS launcher for Binance Dual-Market Quantitative Workbench
# Runs all 75 Quantclass factors directly in native Python (zero browser Pyodide CDN dependency).

ROOT_DIR="$(cd "$(dirname "$0")" && pwd)"
PORT="${PORT:-8000}"
HOST="${HOST:-127.0.0.1}"

echo "==> [1/3] Checking Python & Node environment..."
python3 --version

if [ ! -d "$ROOT_DIR/frontend/dist" ]; then
  echo "==> [2/3] Building frontend bundle..."
  if command -v pnpm >/dev/null 2>&1; then
    pnpm --dir "$ROOT_DIR/frontend" install --frozen-lockfile || pnpm --dir "$ROOT_DIR/frontend" install
    pnpm --dir "$ROOT_DIR/frontend" build
  else
    npm --prefix "$ROOT_DIR/frontend" install
    npm --prefix "$ROOT_DIR/frontend" run build
  fi
else
  echo "==> [2/3] Frontend dist already built (skip build; delete frontend/dist to rebuild)."
fi

echo "==> [3/3] Starting native FastAPI backend on http://${HOST}:${PORT} ..."
echo "    Open http://${HOST}:${PORT}/backtest?market=crypto in your browser."
cd "$ROOT_DIR/backend"
exec python3 -m uvicorn app.main:app --host "$HOST" --port "$PORT"
