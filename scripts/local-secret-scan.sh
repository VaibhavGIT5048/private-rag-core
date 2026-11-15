#!/usr/bin/env bash
# The secret scan CI runs, on your machine, with the SAME gitleaks version CI pins, so a finding shows up here and
# not for the first time on a pull request (a newer gitleaks reports different matches than CI's).
# The version is read from .github/scripts/install-gitleaks.sh (the one place it is pinned); the download is checked
# against the checksums gitleaks publishes for that release. Run from anywhere:   scripts/local-secret-scan.sh [base]
# `base` is the commit your branch started from (default origin/develop).
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
VERSION="$(sed -n 's/^VERSION=//p' "$ROOT/.github/scripts/install-gitleaks.sh")"
case "$(uname -s)-$(uname -m)" in
  Darwin-arm64)  PLATFORM=darwin_arm64 ;;
  Darwin-x86_64) PLATFORM=darwin_x64 ;;
  Linux-x86_64)  PLATFORM=linux_x64 ;;
  Linux-aarch64|Linux-arm64) PLATFORM=linux_arm64 ;;
  *) echo "No gitleaks build for $(uname -sm)" >&2; exit 1 ;;
esac
CACHE="${XDG_CACHE_HOME:-$HOME/.cache}/citely-gitleaks/$VERSION"
if [ ! -x "$CACHE/gitleaks" ]; then
  mkdir -p "$CACHE"; TMP="$(mktemp -d)"; trap 'rm -rf "$TMP"' EXIT
  FILE="gitleaks_${VERSION}_${PLATFORM}.tar.gz"
  BASE_URL="https://github.com/gitleaks/gitleaks/releases/download/v${VERSION}"
  curl -fsSL --retry 3 -o "$TMP/$FILE" "$BASE_URL/$FILE"
  curl -fsSL --retry 3 -o "$TMP/checksums.txt" "$BASE_URL/gitleaks_${VERSION}_checksums.txt"
  (cd "$TMP" && grep " $FILE\$" checksums.txt | shasum -a 256 -c -)       # sha256 of the download must match the published one
  tar -xzf "$TMP/$FILE" -C "$CACHE" gitleaks
fi
BASE="${1:-origin/develop}"
cd "$ROOT"
"$CACHE/gitleaks" version
"$CACHE/gitleaks" detect --no-banner --redact -c .gitleaks.toml --log-opts="$BASE..HEAD"
