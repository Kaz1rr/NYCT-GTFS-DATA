#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")"

VENV_DIR=".venv"
PYTHON="${PYTHON:-python3}"

if ! command -v "$PYTHON" >/dev/null 2>&1; then
    echo "Error: $PYTHON is not installed or not on PATH." >&2
    exit 1
fi

if [ ! -x "$VENV_DIR/bin/python" ]; then
    echo "Creating virtual environment in $VENV_DIR..."
    "$PYTHON" -m venv "$VENV_DIR"
fi

REQ_STAMP="$VENV_DIR/.requirements.sha256"
CUR_HASH="$("$VENV_DIR/bin/python" -c 'import hashlib; print(hashlib.sha256(open("requirements.txt","rb").read()).hexdigest())')"

if [ ! -f "$REQ_STAMP" ] || [ "$(cat "$REQ_STAMP")" != "$CUR_HASH" ]; then
    echo "Installing dependencies..."
    "$VENV_DIR/bin/python" -m pip install --quiet --upgrade pip
    "$VENV_DIR/bin/python" -m pip install --quiet -r requirements.txt
    echo "$CUR_HASH" > "$REQ_STAMP"
fi

export PORT="${PORT:-5002}"
export HOST="${HOST:-127.0.0.1}"

echo "Starting Headway on http://${HOST}:${PORT}"
exec "$VENV_DIR/bin/python" app.py
