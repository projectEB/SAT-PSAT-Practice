#!/usr/bin/env bash
set -euo pipefail

# start.sh — activate venv, install deps (if present), load .env and run Streamlit
# Usage: ./start.sh [port]

PORT=${1:-8501}
VENV_DIR=".venv"
REQ_FILE="requirements.txt"

if [ ! -d "$VENV_DIR" ]; then
  echo "No virtualenv found at $VENV_DIR. Creating..."
  python3 -m venv "$VENV_DIR"
  echo "Virtualenv created at $VENV_DIR"
fi

# shellcheck source=/dev/null
source "$VENV_DIR/bin/activate"

if [ -f "$REQ_FILE" ]; then
  echo "Installing python dependencies from $REQ_FILE (this may take a moment)..."
  python -m pip install --upgrade pip || true
  python -m pip install -r "$REQ_FILE" || true
fi

if [ -f ".env" ]; then
  echo "Loading environment variables from .env"
  # Export simple KEY=VALUE lines (ignore comments and empty lines)
  set -o allexport
  # shellcheck disable=SC2046
  export $(grep -v '^\s*#' .env | sed '/^\s*$/d') || true
  set +o allexport
fi

echo "Starting Streamlit on http://localhost:${PORT}"
streamlit run app.py --server.headless true --server.port "$PORT"
