#!/usr/bin/env bash
# Install everything the Quote Desk needs.
#   ./install.sh          install only
#   ./install.sh --run    install, then start the review UI on http://127.0.0.1:8000
set -euo pipefail
cd "$(dirname "$0")"

need() { command -v "$1" >/dev/null 2>&1; }

need python3 || { echo "Install Python 3.9 or newer first." >&2; exit 1; }
python3 -c 'import sys; sys.exit(sys.version_info < (3, 9))' || { echo "Python 3.9+ is required." >&2; exit 1; }

if ! need tesseract; then
  echo "Installing Tesseract (OCR)..."
  if need brew; then brew install tesseract
  elif need apt-get; then sudo apt-get update && sudo apt-get install -y tesseract-ocr
  else echo "Install Tesseract by hand, then run this again." >&2; exit 1
  fi
fi

[ -d .venv ] || python3 -m venv .venv
.venv/bin/pip install --quiet -r requirements.txt

[ -f .env ] || { cp .env.example .env && chmod 600 .env; }
grep -q '^GROQ_API_KEY=.' .env || echo "Add your Groq key to .env (GROQ_API_KEY=...) before pressing Process."

echo "Installed."
if [ "${1:-}" = "--run" ]; then
  exec .venv/bin/python app/server.py
fi
echo "Start the app with: ./install.sh --run"
