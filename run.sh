#!/usr/bin/env bash
# Pravāha — one command: data in, command centre out.
set -euo pipefail
cd "$(dirname "$0")"

PY=.venv/bin/python
if [ ! -x "$PY" ]; then
  echo "· creating venv + installing deps"
  python3 -m venv .venv
  .venv/bin/python -m pip install -q --upgrade pip
  .venv/bin/python -m pip install -q -r requirements.txt
fi

echo "· running pipeline"
$PY src/pipeline.py

echo
echo "✅ Command centre:  web/index.html   (double-click, no server, fully offline)"
echo "   Pitch deck:      web/deck.html    (arrow keys to navigate)"
