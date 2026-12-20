#!/usr/bin/env bash
set -euo pipefail

# One-command local installer for the full self-hosted JobScrap backend.
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

PYTHON_BIN="${PYTHON_BIN:-python3}"
if ! command -v "$PYTHON_BIN" >/dev/null 2>&1; then
  PYTHON_BIN="python"
fi

echo "==> Creating virtual environment (.venv)..."
"$PYTHON_BIN" -m venv .venv

echo "==> Installing JobScrap full backend (.[api])..."
./.venv/bin/pip install --upgrade pip >/dev/null
./.venv/bin/pip install -e ".[api]"

if [ ! -f .env ] && [ -f .env.example ]; then
  cp .env.example .env
  echo "==> Created .env from .env.example"
fi

echo "==> Verifying employer catalog..."
./.venv/bin/jobscrap catalog --stats

echo ""
echo "Done! Start your local JobScrap backend with:"
echo "  ./.venv/bin/jobscrap serve --host 127.0.0.1 --port 8000"
echo "Or sync Tier 1 companies first and then serve:"
echo "  ./.venv/bin/jobscrap serve --sync-tier 1 --port 8000"
echo "API docs will be available at: http://127.0.0.1:8000/docs"
