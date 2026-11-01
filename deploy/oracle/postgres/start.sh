#!/bin/bash
# Runs inside the postgres container. PostgreSQL refuses a key it does not own with mode 600, and the deploy
# user cannot chown on the host, so the certificate and key are copied in here; then PostgreSQL starts with
# TLS 1.3 required and the pg_hba.conf that has no plain-text line.
set -euo pipefail
install -o postgres -g postgres -m 600 /certs/server.key /var/lib/postgresql/server.key
install -o postgres -g postgres -m 644 /certs/server.crt /var/lib/postgresql/server.crt
if [ -f /certs/password ]; then                       # the VM's generated password (tests pass POSTGRES_PASSWORD)
  install -o postgres -g postgres -m 600 /certs/password /var/lib/postgresql/password
  export POSTGRES_PASSWORD_FILE=/var/lib/postgresql/password
fi
exec docker-entrypoint.sh postgres \
  -c ssl=on -c ssl_min_protocol_version=TLSv1.3 \
  -c ssl_cert_file=/var/lib/postgresql/server.crt -c ssl_key_file=/var/lib/postgresql/server.key \
  -c password_encryption=scram-sha-256 -c hba_file=/etc/citely/pg_hba.conf
