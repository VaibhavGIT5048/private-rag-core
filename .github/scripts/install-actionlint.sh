#!/usr/bin/env bash
# Puts the pinned actionlint in the current folder, and only if the download
# matches the checksum actionlint publishes for it (actionlint_<version>_checksums.txt).
# CI runs it on every change, so a broken workflow fails its pull request, not a deploy.
set -euo pipefail
VERSION=1.7.12
SHA256=8aca8db96f1b94770f1b0d72b6dddcb1ebb8123cb3712530b08cc387b349a3d8
FILE="actionlint_${VERSION}_linux_amd64.tar.gz"

curl -fsSL --retry 3 --retry-delay 5 -o "$FILE" \
  "https://github.com/rhysd/actionlint/releases/download/v${VERSION}/${FILE}"
echo "$SHA256  $FILE" | sha256sum -c -
tar -xzf "$FILE" actionlint
rm -f "$FILE"
./actionlint -version | head -1
