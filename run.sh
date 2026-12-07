#!/usr/bin/env bash
# Usage:
#   ./run.sh         -> LIVE mode: hotkey reacts to your screen, with voice (recommended)
#   ./run.sh app     -> Upload-a-video Streamlit app in the browser
set -e
cd "$(dirname "$0")"

[ -f .env ] || cp .env.example .env
set -a; . ./.env; set +a   # so CLAUDE_BIN from .env counts in the check below

if ! command -v claude >/dev/null 2>&1 && [ -z "$CLAUDE_BIN" ]; then
  echo "❌ 'claude' (Claude Code) not found on PATH. Install it and run 'claude' once to log in."
  exit 1
fi

if [ ! -d .venv ]; then
  echo "Creating virtualenv..."
  python3 -m venv .venv
fi
.venv/bin/python -m pip install -q --upgrade pip
.venv/bin/python -m pip install -q -r requirements.txt

[ -f .env ] || cp .env.example .env

if [ "$1" = "app" ]; then
  exec .venv/bin/python -m streamlit run main.py
elif [ "$1" = "debug" ]; then
  exec .venv/bin/python live.py --debug
else
  exec .venv/bin/python live.py
fi
