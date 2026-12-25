#!/usr/bin/env bash
set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$REPO_DIR"

HOST="${PT_ASSISTANT_HOST:-0.0.0.0}"
PORT="${PT_ASSISTANT_PORT:-8765}"
MODE="${PT_ASSISTANT_MODE:-auto}"

if command -v python3 >/dev/null 2>&1; then
  PYTHON_BIN="python3"
elif command -v python >/dev/null 2>&1; then
  PYTHON_BIN="python"
else
  echo "Error: Python 3.11+ is required but was not found on PATH." >&2
  exit 1
fi

if [ ! -d ".venv" ]; then
  echo "[PT Audio Assistant] Creating Python virtual environment in .venv ..."
  "$PYTHON_BIN" -m venv .venv
fi

VENV_PY="$REPO_DIR/.venv/bin/python"
if [ ! -x "$VENV_PY" ]; then
  echo "Error: Virtualenv python not found at $VENV_PY" >&2
  exit 1
fi

echo "[PT Audio Assistant] Installing/updating Python dependencies ..."
"$VENV_PY" -m pip install --quiet --upgrade pip
"$VENV_PY" -m pip install --quiet -e ".[dev]"

if [ ! -f "$REPO_DIR/frontend/dist/index.html" ]; then
  if command -v npm >/dev/null 2>&1 && [ -f "$REPO_DIR/frontend/package.json" ]; then
    echo "[PT Audio Assistant] Building frontend bundle ..."
    (cd "$REPO_DIR/frontend" && npm install && npm run build)
  else
    echo "[PT Audio Assistant] Note: frontend/dist not found and npm is unavailable; starting API only."
  fi
fi

LAN_IP="$("$VENV_PY" -c "
import socket
try:
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.connect(('8.8.8.8', 80))
    print(s.getsockname()[0])
    s.close()
except Exception:
    print('127.0.0.1')
")"

echo ""
echo "=========================================================="
echo "  PT Audio Assistant — Music Mixing Edition"
echo "  Local URL : http://127.0.0.1:${PORT}"
echo "  iPad/LAN  : http://${LAN_IP}:${PORT}"
echo "  PTSL Mode : ${MODE} (Pro Tools 2026.11 @ 127.0.0.1:31416)"
echo "=========================================================="
echo ""

exec "$VENV_PY" -m pt_audio_assistant serve --host "$HOST" --port "$PORT" --mode "$MODE"
