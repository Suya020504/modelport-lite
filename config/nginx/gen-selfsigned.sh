#!/usr/bin/env bash
# Generate the self-signed TLS certificate used by nginx (W07 Part C).
# Output: config/nginx/ssl/modelport.{crt,key}  (both are .gitignored — never commit)
#
# usage: config/nginx/gen-selfsigned.sh [CN_or_IP] [extra SAN IP ...]
#   e.g. config/nginx/gen-selfsigned.sh 10.0.12.100 10.0.12.11 10.0.12.12
set -euo pipefail

CN="${1:-localhost}"
shift || true
DIR="$(cd "$(dirname "$0")" && pwd)/ssl"
mkdir -p "$DIR"

SAN="DNS:localhost,IP:127.0.0.1"
if [[ "$CN" =~ ^[0-9.]+$ ]]; then SAN="$SAN,IP:$CN"; else SAN="$SAN,DNS:$CN"; fi
for ip in "$@"; do SAN="$SAN,IP:$ip"; done

umask 077
openssl req -x509 -nodes -days 365 -newkey rsa:2048 \
  -keyout "$DIR/modelport.key" -out "$DIR/modelport.crt" \
  -subj "/C=KR/ST=Gyeonggi/L=Yongin/O=DKU/OU=Infra/CN=$CN" \
  -addext "subjectAltName=$SAN"
chmod 600 "$DIR/modelport.key"
chmod 644 "$DIR/modelport.crt"
echo "[ok] $DIR/modelport.crt (SAN: $SAN)"
openssl x509 -in "$DIR/modelport.crt" -noout -subject -dates
