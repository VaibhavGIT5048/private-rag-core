#!/usr/bin/env bash
# Prints the API image tag for the checked-out commit: a hash of exactly the
# files the Dockerfile reads. Two commits with the same backend files (a
# develop commit and its merge into main, or a frontend-only change) get the
# same tag, so an image built and checked once is reused, never rebuilt.
set -euo pipefail
hash=$(git ls-tree -r HEAD -- APP prompts docker requirements-api.txt .dockerignore | sha256sum | cut -c1-20)
echo "content-$hash"
