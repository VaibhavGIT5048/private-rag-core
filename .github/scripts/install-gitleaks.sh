#!/usr/bin/env bash
# Puts the pinned gitleaks in the current folder, and only if the download
# matches the checksum gitleaks publishes for it (gitleaks_<version>_checksums.txt).
# A changed or tampered download fails here instead of running in CI.
# Used by ci.yml (each change's new commits) and secret-scan.yml (full history, weekly).
set -euo pipefail
VERSION=8.18.4
SHA256=ba6dbb656933921c775ee5a2d1c13a91046e7952e9d919f9bac4cec61d628e7d
FILE="gitleaks_${VERSION}_linux_x64.tar.gz"

curl -fsSL --retry 3 --retry-delay 5 -o "$FILE" \
  "https://github.com/gitleaks/gitleaks/releases/download/v${VERSION}/${FILE}"
echo "$SHA256  $FILE" | sha256sum -c -
tar -xzf "$FILE" gitleaks
rm -f "$FILE"
./gitleaks version
