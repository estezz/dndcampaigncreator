#!/usr/bin/env bash
set -euo pipefail

CERT_DIR="${TLS_CERT_DIR:-./certs}"
CERT_FILE="${TLS_CERT_FILE:-${CERT_DIR}/cert.pem}"
KEY_FILE="${TLS_KEY_FILE:-${CERT_DIR}/key.pem}"
DAYS="${TLS_CERT_DAYS:-365}"
FORCE=0

if [ "${1:-}" = "--force" ]; then
    FORCE=1
fi

mkdir -p "$(dirname "$CERT_FILE")" "$(dirname "$KEY_FILE")"

if [ "$FORCE" -ne 1 ] && [ -f "$CERT_FILE" ] && [ -f "$KEY_FILE" ]; then
    echo "TLS certificate already exists at $CERT_FILE and $KEY_FILE (use --force to regenerate)."
    exit 0
fi

SAN_LIST="DNS:localhost,IP:127.0.0.1,IP:::1"
if [ -n "${TLS_SAN_EXTRA:-}" ]; then
    SAN_LIST="${SAN_LIST},${TLS_SAN_EXTRA}"
fi

openssl req -x509 -newkey rsa:2048 -nodes \
    -keyout "$KEY_FILE" \
    -out "$CERT_FILE" \
    -days "$DAYS" \
    -subj "/CN=localhost/O=DND Campaign Creator" \
    -addext "subjectAltName=${SAN_LIST}"

chmod 600 "$KEY_FILE"
echo "Generated self-signed TLS certificate: $CERT_FILE (key: $KEY_FILE, SANs: $SAN_LIST)"
