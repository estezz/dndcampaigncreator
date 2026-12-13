#!/usr/bin/bash
set -euo pipefail

if [ ! -d .venv ]; then
    python -m venv .venv
fi

source .venv/bin/activate
python3 -m ensurepip --upgrade
pip install -r requirements.txt

export PORT="${PORT:-8000}"
export PYTHONPATH=./src
export ENABLE_HTTPS="${ENABLE_HTTPS:-1}"

if [ "$ENABLE_HTTPS" = "1" ] || [ "$ENABLE_HTTPS" = "true" ]; then
    export TLS_CERT_FILE="${TLS_CERT_FILE:-./certs/cert.pem}"
    export TLS_KEY_FILE="${TLS_KEY_FILE:-./certs/key.pem}"
    if [ ! -f "$TLS_CERT_FILE" ] || [ ! -f "$TLS_KEY_FILE" ]; then
        ./generate_ssl_cert.sh
    fi
    python -m flask --app main:app run --port "$PORT" --host 0.0.0.0 --cert "$TLS_CERT_FILE" --key "$TLS_KEY_FILE"
else
    python -m flask --app main:app run --port "$PORT" --host 0.0.0.0
fi
