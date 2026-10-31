#!/usr/bin/env bash
# A private CA and a server certificate for one environment's PostgreSQL (TLS is required, see
# docs/DECISION-POSTGRES.md).   pg-certs.sh <dir> <server-host-name>
# Writes ca.crt, ca.key (600), server.crt, server.key (600). Existing certificates are left alone, so a
# redeploy never rotates them by accident.
set -euo pipefail
dir="${1:?dir}" host="${2:?host}"
[[ "$host" =~ ^[A-Za-z0-9.-]+$ ]] || { echo "pg-certs: bad host name" >&2; exit 1; }
mkdir -p "$dir"
cd "$dir"
if [ -s ca.crt ] && [ -s server.crt ] && [ -s server.key ]; then echo "pg-certs: already present in $dir"; exit 0; fi
umask 077
printf 'basicConstraints=critical,CA:TRUE\nkeyUsage=critical,keyCertSign,cRLSign\n' > ca.ext
openssl ecparam -name prime256v1 -genkey -noout -out ca.key
openssl req -new -key ca.key -subj "/CN=Citely PostgreSQL CA" -out ca.csr
openssl x509 -req -in ca.csr -signkey ca.key -sha256 -days 3650 -extfile ca.ext -out ca.crt 2>/dev/null
printf 'subjectAltName=DNS:%s\nbasicConstraints=CA:FALSE\nkeyUsage=critical,digitalSignature\nextendedKeyUsage=serverAuth\n' "$host" > server.ext
openssl ecparam -name prime256v1 -genkey -noout -out server.key
openssl req -new -key server.key -subj "/CN=$host" -out server.csr
# shortcut: 825 days, then this script must be rerun with the old files moved away (calendar it).
openssl x509 -req -in server.csr -CA ca.crt -CAkey ca.key -CAcreateserial -sha256 -days 825 -extfile server.ext -out server.crt 2>/dev/null
rm -f ca.csr ca.ext server.csr server.ext ca.srl
chmod 600 ca.key server.key
chmod 644 ca.crt server.crt
echo "pg-certs: wrote a CA and a certificate for $host in $dir"
