#!/bin/zsh
set -euo pipefail
cd "$(dirname "$0")"

if ! command -v python3 >/dev/null 2>&1; then
  echo "python3 is required"
  exit 1
fi

if [ ! -d .venv ]; then
  echo "Creating virtualenv…"
  python3 -m venv .venv
fi

# shellcheck disable=SC1091
source .venv/bin/activate
python -m pip install --upgrade pip >/dev/null
echo "Installing dependencies…"
python -m pip install -r requirements.txt

if [ ! -f .env ]; then
  cp .env.example .env
  echo "Wrote .env from .env.example (optional: add XAI_API_KEY)"
fi

HOST="${HOST:-127.0.0.1}"
PORT="${PORT:-8000}"
echo
echo "Open this URL in Chrome (Safari blocks the mic on 127.0.0.1):"
echo "  http://localhost:${PORT}"
echo "Then click  Load demo company (Northline)"
echo
exec python -m uvicorn app.main:app --host "$HOST" --port "$PORT"
