#!/bin/sh
source .venv/bin/activate
PORT="${PORT:-8000}"
PYTHONPATH=./src ENABLE_HTTPS=0 python -u -m flask --app main:app run --host 0.0.0.0 -p "$PORT" --debug