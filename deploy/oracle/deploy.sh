#!/usr/bin/env bash
# Deploys one Citely environment on the Oracle VM: its API and Qdrant
# (compose.app.yml) and its site on the shared Caddy (compose.edge.yml).
# Run by the self-hosted runner from .github/workflows/deploy-oracle.yml, or by
# hand on the VM from a checkout of the repo (roll back by passing an older image).
#
# Usage: deploy.sh <dev|prod> <image>
#   e.g. deploy.sh dev ghcr.io/vaibhavgit5048/private-rag-core-api:content-0123abcd-arm64
# Optional, from the workflow: DEPLOYED_COMMIT, CITELY_ADMIN_EMAILS,
# CITELY_DEMO_RECIPIENT, CLOUDFLARE_ACCOUNT_ID, CLOUDFLARE_ANALYTICS_TOKEN,
# UPTIMEROBOT_READONLY_KEY. An empty one is left out, so app.env keeps its own.
set -euo pipefail

TARGET="${1:?usage: deploy.sh <dev|prod> <image>}"
IMAGE="${2:?usage: deploy.sh <dev|prod> <image>}"
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# Work from here: Compose reads the current folder, and a caller's folder (say
# /home/ubuntu, via sudo -u github-runner) may not be readable by this user.
cd "$HERE"

case "$TARGET" in
  # Dev is capped below prod so a heavy test can never starve production.
  dev)  HOST=dev-api.citelyapp.tech; API_MEM=2g; QDRANT_MEM=768m ;;
  prod) HOST=api.citelyapp.tech;     API_MEM=4g; QDRANT_MEM=2g ;;
  *) echo "Unknown environment '$TARGET' (expected dev or prod)" >&2; exit 2 ;;
esac

export CITELY_ENV="$TARGET" API_IMAGE="$IMAGE" API_ALIAS="api-$TARGET"
export API_MEM_LIMIT="$API_MEM" QDRANT_MEM_LIMIT="$QDRANT_MEM"
export DATA_ROOT="/srv/citely-$TARGET" CONFIG_ROOT="/opt/citely/env/$TARGET"
PROJECT="citely-$TARGET"
CADDY_CONF=/opt/citely/caddy/conf

fail() { echo "::error::$*" >&2; exit 1; }

# The data must land on the environment's own volume. If the volume were not
# mounted, the app would quietly write to the boot disk under the mount point,
# and that data would vanish behind the volume when it came back.
mountpoint -q "$DATA_ROOT" || fail "$DATA_ROOT is not mounted"
for dir in app-data qdrant; do
  [ -d "$DATA_ROOT/$dir" ] || fail "$DATA_ROOT/$dir is missing"
done
# The API runs as the image's appuser, uid 1000 (on this VM that uid is opc, not
# ubuntu). Otherwise the app could not write rag.db or a single upload.
[ "$(stat -c %u "$DATA_ROOT/app-data")" = 1000 ] \
  || fail "$DATA_ROOT/app-data must be owned by uid 1000 (sudo chown -R 1000:1000 $DATA_ROOT/app-data)"
[ -r "$CONFIG_ROOT/app.env" ] || fail "$CONFIG_ROOT/app.env is missing (the environment's settings and secrets)"
[ "$(stat -c %a "$CONFIG_ROOT/app.env")" = 600 ] || fail "$CONFIG_ROOT/app.env must be mode 600"

# This deploy's values, written whole and then moved into place.
umask 077
runtime="$(mktemp "$CONFIG_ROOT/runtime.env.XXXXXX")"
for name in DEPLOYED_COMMIT CITELY_ADMIN_EMAILS CITELY_DEMO_RECIPIENT CLOUDFLARE_ACCOUNT_ID \
            CLOUDFLARE_ANALYTICS_TOKEN UPTIMEROBOT_READONLY_KEY; do
  if [ -n "${!name:-}" ]; then printf '%s=%s\n' "$name" "${!name}" >> "$runtime"; fi
done
mv "$runtime" "$CONFIG_ROOT/runtime.env"

docker network inspect citely-edge >/dev/null 2>&1 || docker network create citely-edge >/dev/null

echo "Pulling $IMAGE"
docker pull --quiet "$IMAGE"

echo "Starting $PROJECT (waits for the API's own health check)"
if ! docker compose -p "$PROJECT" -f "$HERE/compose.app.yml" up -d --remove-orphans --wait --wait-timeout 240; then
  docker compose -p "$PROJECT" -f "$HERE/compose.app.yml" logs --tail 80 api qdrant || true
  fail "$PROJECT did not become healthy"
fi

# This environment's site on the shared Caddy, then a reload (certificates
# are kept in Caddy's data folder, so nothing is requested again).
mkdir -p "$CADDY_CONF/sites" /opt/citely/caddy/data /opt/citely/caddy/config
install -m 644 "$HERE/Caddyfile" "$CADDY_CONF/Caddyfile"
site="$CADDY_CONF/sites/$TARGET.caddy"
cat > "$site.tmp" <<EOF
$HOST {
	reverse_proxy $API_ALIAS:8000 {
		# Answers stream line by line (/query/stream): pass each line on at once.
		flush_interval -1
	}
}
EOF
chmod 644 "$site.tmp"
mv "$site.tmp" "$site"
docker compose -p citely-edge -f "$HERE/compose.edge.yml" up -d
docker compose -p citely-edge -f "$HERE/compose.edge.yml" exec -T caddy \
  caddy reload --config /etc/caddy/Caddyfile --force

# Proof from outside: the public address answers, with this deploy's commit.
echo "Waiting for https://$HOST/health${DEPLOYED_COMMIT:+ to report $DEPLOYED_COMMIT}"
for attempt in $(seq 1 60); do
  if body="$(curl -fsS --max-time 10 "https://$HOST/health" 2>/dev/null)" \
     && { [ -z "${DEPLOYED_COMMIT:-}" ] || grep -q "\"commit\":\"$DEPLOYED_COMMIT\"" <<<"$body"; }; then
    echo "Live after $attempt attempt(s): $(head -c 300 <<<"$body")"
    break
  fi
  [ "$attempt" -lt 60 ] || fail "https://$HOST/health never reported this deployment"
  sleep 5
done

# Old images the containers no longer use (a month's worth stays for rollback).
docker image prune -af --filter "until=720h" >/dev/null
echo "Deployed $IMAGE to $TARGET"
