#!/usr/bin/env bash
# One-command start: creates the Python environment the first time, then runs the app.
set -e
cd "$(dirname "$0")"
if [ ! -x .venv/bin/python ]; then
  echo "First run: setting up (takes a minute)..."
  python3 -m venv .venv
  .venv/bin/pip install -q --upgrade pip
  .venv/bin/pip install -q -r requirements.txt
fi
[ -f .env ] || { cp .env.example .env; chmod 600 .env; echo "Created .env - fill in your Gmail details."; }
exec .venv/bin/python run.py "$@"
