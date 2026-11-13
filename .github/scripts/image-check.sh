#!/usr/bin/env bash
# Proves a freshly built API image works before it is pushed:
#  1. with networking switched off, every module imports and the reranker
#     loads from the image (so nothing is downloaded after a wake);
#  2. the server starts and answers /health with no real services around.
# Usage: image-check.sh <image>
set -euo pipefail
IMAGE="$1"

echo "1/2 Imports and reranker, offline"
docker run --rm --network none -e EMBEDDING_BACKEND=cloudflare "$IMAGE" python -c "
import APP.main
from APP.rag.vector_store import warm_reranker
assert warm_reranker(), 'reranker did not load from the image'
print('imports and reranker OK')"

echo "2/2 Server starts and answers /health"
docker run -d --name api-check -p 8000:8000 \
  -e CITELY_ENV=local -e JWT_SECRET_KEY=ci-image-check -e QDRANT_URL=http://127.0.0.1:9 "$IMAGE" >/dev/null
trap 'docker rm -f api-check >/dev/null 2>&1 || true' EXIT
for i in $(seq 1 30); do
  if curl -fsS --max-time 3 http://127.0.0.1:8000/health >/tmp/health.json 2>/dev/null; then
    echo "Server answered after ${i} attempt(s): $(head -c 200 /tmp/health.json)"
    exit 0
  fi
  sleep 2
done
echo "::error::The image built but the server never answered /health"
docker logs api-check | tail -50
exit 1
