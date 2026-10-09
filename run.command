#!/bin/zsh
# Double-click in Finder (or run from Terminal) to start PDF Signer.
cd "$(dirname "$0")"
if [ ! -x .venv/bin/python ]; then
  python3 -m venv .venv && .venv/bin/pip install -q -r requirements.txt
fi
exec .venv/bin/python app.py "$@"
