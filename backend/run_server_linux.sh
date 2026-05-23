#!/usr/bin/env bash
set -e
cd "$(dirname "$0")"

if [ -f .env ]; then
  set -a
  . ./.env
  set +a
fi

python3 -m pip install -r requirements.txt
python3 server.py --host 0.0.0.0 --port 8080 --open
