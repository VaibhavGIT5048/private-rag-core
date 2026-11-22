#!/usr/bin/env bash
# Deploys one Citely environment on the Oracle VM: its API and Qdrant
# (compose.app.yml) and its site on the shared Caddy (compose.edge.yml).
# Run by the self-hosted runner from .github/workflows/deploy-oracle.yml (CI calls
# it on every merge), or by hand on the VM from a checkout of the repo.
#
# A deploy counts only once the public address reports its commit and /ready is 200.
# If the new image does not get there, the previous image comes back by itself and
# the deploy still fails, so a broken version is never left running.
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
. "$HERE/site-block.sh"

case "$TARGET" in
  # Dev is capped below prod so a heavy test can never starve production.
  # Redis: a hard ceiling for the cache (maxmemory) and a container cap just above it.
  # PG_MEM: PostgreSQL's memory cap (every environment runs PostgreSQL; there is no other database).
  # CF: "on" once Cloudflare proxies this environment's API host AND the VM's firewall lets only Cloudflare
  # reach ports 80/443 (README, "Cloudflare in front"): Caddy then refuses any connection that did not come
  # through it. Switching it on before the DNS change takes that API offline.
  dev)  HOST=dev-api.citelyapp.tech; API_MEM=2g; QDRANT_MEM=768m; REDIS_MAX=128mb; REDIS_MEM=192m; PG_MEM=384m; CF=on  ;;
  prod) HOST=api.citelyapp.tech;     API_MEM=4g; QDRANT_MEM=2g;   REDIS_MAX=768mb; REDIS_MEM=1g;   PG_MEM=1g; CF=on  ;;
  *) echo "Unknown environment '$TARGET' (expected dev or prod)" >&2; exit 2 ;;
esac

export CITELY_ENV="$TARGET" API_IMAGE="$IMAGE" API_ALIAS="api-$TARGET"
export API_MEM_LIMIT="$API_MEM" QDRANT_MEM_LIMIT="$QDRANT_MEM" REDIS_MAXMEMORY="$REDIS_MAX" REDIS_MEM_LIMIT="$REDIS_MEM"
export DATA_ROOT="/srv/citely-$TARGET" CONFIG_ROOT="/opt/citely/env/$TARGET"
PROJECT="citely-$TARGET"
CADDY_CONF=/opt/citely/caddy/conf
SITE="$CADDY_CONF/sites/$TARGET.caddy"
EDGE_CHANGED=""

fail() { echo "::error::$*" >&2; exit 1; }

# The data must land on the environment's own volume. If the volume were not
# mounted, the app would quietly write to the boot disk under the mount point,
# and that data would vanish behind the volume when it came back.
mountpoint -q "$DATA_ROOT" || fail "$DATA_ROOT is not mounted"
for dir in app-data qdrant; do
  [ -d "$DATA_ROOT/$dir" ] || fail "$DATA_ROOT/$dir is missing"
done
# Rate limits and cooldowns are saved here (compose.app.yml, redis-state).
[ -d "$DATA_ROOT/redis-state" ] || fail "$DATA_ROOT/redis-state is missing (sudo mkdir $DATA_ROOT/redis-state)"
# The API runs as the image's appuser, uid 1000 (on this VM that uid is opc, not
# ubuntu). Otherwise the app could not write a single upload.
[ "$(stat -c %u "$DATA_ROOT/app-data")" = 1000 ] \
  || fail "$DATA_ROOT/app-data must be owned by uid 1000 (sudo chown -R 1000:1000 $DATA_ROOT/app-data)"
# Each environment's config folder belongs to its own runner user (docs/VM-RUNNER-SPLIT.md). Another user's
# folder means this deploy is on the wrong runner: stop before reading or changing anything.
[ "$(stat -c %U "$CONFIG_ROOT")" = "$(id -un)" ] \
  || fail "$CONFIG_ROOT belongs to $(stat -c %U "$CONFIG_ROOT"), not $(id -un): each environment deploys on its own runner"
[ -r "$CONFIG_ROOT/app.env" ] || fail "$CONFIG_ROOT/app.env is missing (the environment's settings and secrets)"
[ "$(stat -c %a "$CONFIG_ROOT/app.env")" = 600 ] || fail "$CONFIG_ROOT/app.env must be mode 600"
# This file must be this environment's own (a prod file copied onto dev, or the reverse, must stop here, before
# anything changes). The API checks the same marker when it starts (APP/security/environment.py).
grep -q "^SECRETS_FOR=$TARGET\$" "$CONFIG_ROOT/app.env" \
  || fail "$CONFIG_ROOT/app.env must contain the line SECRETS_FOR=$TARGET (it marks the file as this environment's own)"

# Dev's API refuses requests without this secret header (site-block.sh). Checked before anything
# changes, so a malformed key stops the deploy instead of reaching the shared Caddy.
DEV_API_KEY=""
if [ "$TARGET" = dev ]; then
  DEV_API_KEY="$(sed -n 's/^DEV_API_KEY=//p' "$CONFIG_ROOT/app.env" | tail -n 1)"
  # Dev is never served open: without its key the deploy stops here, before anything changes.
  [ -n "$DEV_API_KEY" ] || fail "DEV_API_KEY is not set in $CONFIG_ROOT/app.env (add DEV_API_KEY=<24-128 letters and digits>): dev is never served open"
  site_block "$HOST" "$API_ALIAS" "$TARGET" "$DEV_API_KEY" >/dev/null || fail "DEV_API_KEY in $CONFIG_ROOT/app.env is malformed"
fi

# PostgreSQL: TLS only, with certificates and two random passwords made once on this machine (never in git).
# The API logs in as the limited role citely_app (row-level security applies to it) and gets the CA certificate
# alone, in pg-public/. The owner's password stays here, for the setup step below.
mkdir -p "$CONFIG_ROOT/pg-public"
[ -d "$DATA_ROOT/postgres" ] || fail "$DATA_ROOT/postgres is missing (sudo mkdir $DATA_ROOT/postgres)"
"$HERE/pg-certs.sh" "$CONFIG_ROOT/pg" postgres
[ -s "$CONFIG_ROOT/pg/password" ] || (umask 077; openssl rand -hex 32 > "$CONFIG_ROOT/pg/password")
[ -s "$CONFIG_ROOT/pg/app-password" ] || (umask 077; openssl rand -hex 32 > "$CONFIG_ROOT/pg/app-password")
install -m 644 "$CONFIG_ROOT/pg/ca.crt" "$CONFIG_ROOT/pg-public/ca.crt"
TLS="sslmode=verify-full&sslrootcert=/run/citely-pg/ca.crt"
DATABASE_URL="postgresql://citely_app:$(cat "$CONFIG_ROOT/pg/app-password")@postgres:5432/citely?$TLS"
DATABASE_SCHEMA_MANAGED=1
export COMPOSE_PROFILES=postgres PG_MEM_LIMIT="$PG_MEM"

# The shared Caddy's global config must render before anything changes: a bad cloudflare-ips.txt stops the
# deploy here, not after the new API is already running.
caddyfile >/dev/null || fail "Could not render the Caddyfile (cloudflare-ips.txt is missing or has a line that is not a network)"

# One deploy at a time on this VM: dev and prod share Caddy's files (and the machine). The lock lives in the
# folder both runner users already write; it is released when this script ends, however it ends.
mkdir -p "$CADDY_CONF/sites"
DEPLOY_LOCK="$CADDY_CONF/.deploy.lock"
[ -e "$DEPLOY_LOCK" ] || (umask 000; : > "$DEPLOY_LOCK")
exec 9<>"$DEPLOY_LOCK" || fail "Cannot open $DEPLOY_LOCK: both runner users must be able to write it"
echo "Waiting for any other deploy on this VM to finish"
flock -w 1800 9 || fail "Another deploy held $DEPLOY_LOCK for 30 minutes"

# What runs now, so a deploy that does not come up healthy can put it back.
PREVIOUS_IMAGE="$(docker inspect -f '{{.Config.Image}}' "$PROJECT-api-1" 2>/dev/null || true)"
umask 077
# A manual deployment may leave root-owned runtime metadata. Restore the
# runner ownership required by the deployment setup, without reading secrets
# into logs or changing app.env. Use only the already-running local API image.
for metadata in runtime.env runtime.env.previous; do
  path="$CONFIG_ROOT/$metadata"
  if [ -f "$path" ] && { [ ! -r "$path" ] || [ ! -w "$path" ]; }; then
    [ ! -L "$path" ] || fail "$path must not be a symlink"
    [ -n "$PREVIOUS_IMAGE" ] || fail "Cannot repair $path without the running API image"
    docker run --rm --pull=never --network none --user 0 --entrypoint /bin/sh \
      --mount "type=bind,src=$path,dst=/runtime.env" "$PREVIOUS_IMAGE" \
      -c 'chown "$1:$2" /runtime.env && chmod 600 /runtime.env' \
      sh "$(id -u)" "$(id -g)"
    [ -r "$path" ] && [ -w "$path" ] || fail "$path is still inaccessible"
  fi
done
if [ -f "$CONFIG_ROOT/runtime.env" ]; then cp -p "$CONFIG_ROOT/runtime.env" "$CONFIG_ROOT/runtime.env.previous"; fi
# The settings file this release runs with is frozen next to its runtime values (compose.app.yml reads the copy, not
# the checkout), so a rollback runs the previous image with the settings it ran with. The very first deploy of this
# scheme has no frozen copy yet; it keeps the new settings as the previous ones.
if [ -f "$CONFIG_ROOT/settings.env" ]; then cp -p "$CONFIG_ROOT/settings.env" "$CONFIG_ROOT/settings.env.previous"
else cp "$HERE/settings/$TARGET.env" "$CONFIG_ROOT/settings.env.previous"; fi
cp "$HERE/settings/$TARGET.env" "$CONFIG_ROOT/settings.env"

# This deploy's values, written whole and then moved into place.
runtime="$(mktemp "$CONFIG_ROOT/runtime.env.XXXXXX")"
for name in DEPLOYED_COMMIT CITELY_ADMIN_EMAILS CITELY_DEMO_RECIPIENT CLOUDFLARE_ACCOUNT_ID \
            CLOUDFLARE_ANALYTICS_TOKEN UPTIMEROBOT_READONLY_KEY DATABASE_URL DATABASE_SCHEMA_MANAGED; do
  if [ -n "${!name:-}" ]; then printf '%s=%s\n' "$name" "${!name}" >> "$runtime"; fi
done
mv "$runtime" "$CONFIG_ROOT/runtime.env"

# One network per environment between Caddy and its API (so dev can never reach prod's API directly),
# one for metrics (the apps and the monitoring agent, no trust), and the old shared one, which Caddy
# keeps for now so an environment that has not been redeployed yet is still served ("legacy": drop it
# from compose.edge.yml, then `docker network rm citely-edge`, once both have been).
for network in citely-edge citely-edge-dev citely-edge-prod citely-metrics; do
  docker network inspect "$network" >/dev/null 2>&1 || docker network create "$network" >/dev/null
done

# The API takes the visitor's address from X-Forwarded-For only on connections from this environment's own
# network (Caddy and this API are the only things on it), so the range is read from Docker rather than
# assumed. Only one private IPv4 range is accepted: anything wider would let a caller choose its address.
EDGE_NETWORK="citely-edge-$TARGET"
EDGE_SUBNET="$(docker network inspect "$EDGE_NETWORK" -f '{{range .IPAM.Config}}{{.Subnet}}{{end}}')"
[[ "$EDGE_SUBNET" =~ ^(10\.[0-9]{1,3}\.[0-9]{1,3}|172\.(1[6-9]|2[0-9]|3[01])\.[0-9]{1,3}|192\.168\.[0-9]{1,3})\.[0-9]{1,3}/(1[2-9]|2[0-9]|3[0-2])$ ]] \
  || fail "$EDGE_NETWORK has an unexpected subnet: '$EDGE_SUBNET'"
export EDGE_SUBNET EDGE_NETWORK

# Starts the environment with an image and waits for the API's own health check.
start() {
  API_IMAGE="$1" docker compose -p "$PROJECT" -f "$HERE/compose.app.yml" \
    up -d --remove-orphans --wait --wait-timeout 240
}

# The version an image reports on /health (its baked-in IMAGE_VERSION), so the check
# proves the new image itself runs, not just a container given the new commit.
image_version() {
  docker image inspect -f '{{range .Config.Env}}{{println .}}{{end}}' "$1" 2>/dev/null | sed -n 's/^IMAGE_VERSION=//p'
}

# Behind Cloudflare (CF=on) the host must be reached THROUGH Cloudflare: Caddy refuses a direct connection. For a while after a
# record is proxied, this VM's own resolver (Oracle's, which cannot be flushed) can still hold the old direct address, and the
# check below would be refused and the deploy rolled back. So with CF=on the check asks Cloudflare's DNS (DNS over HTTPS) for the
# address and connects to that. With CF=off, or when the lookup gives nothing usable, the VM's normal resolution is used.
edge_args=()
edge_resolve() {
  edge_args=()
  [ "$CF" = on ] || return 0
  local answer ip
  answer="$(curl -fsS --max-time 10 -H 'accept: application/dns-json' "https://cloudflare-dns.com/dns-query?name=$HOST&type=A" 2>/dev/null \
    | python3 -c 'import json,sys; print(" ".join(a["data"] for a in json.load(sys.stdin).get("Answer", []) if a.get("type") == 1))' 2>/dev/null)" || true
  for ip in $answer; do
    if [[ "$ip" =~ ^[0-9]{1,3}(\.[0-9]{1,3}){3}$ ]]; then edge_args=(--resolve "$HOST:443:$ip"); return 0; fi
  done
  return 0
}

# Proof from outside, through Caddy and the public address: /health reports the
# expected commit and image version (each if known), then /ready answers 200
# (Qdrant and the chat model reachable).
public_check() {
  local commit="$1" version="$2" body attempt
  edge_resolve
  echo "Waiting for https://$HOST/health${commit:+ to report $commit}${version:+ on $version}"
  for attempt in $(seq 1 60); do
    if body="$(curl -fsS --max-time 10 ${edge_args[@]+"${edge_args[@]}"} "https://$HOST/health" 2>/dev/null)" \
       && { [ -z "$commit" ] || grep -q "\"commit\":\"$commit\"" <<<"$body"; } \
       && { [ -z "$version" ] || grep -q "\"version\":\"$version\"" <<<"$body"; }; then
      echo "Live after $attempt attempt(s): $(head -c 300 <<<"$body")"
      break
    fi
    [ "$attempt" -lt 60 ] || return 1
    sleep 5
  done
  for attempt in $(seq 1 24); do
    if [ "$(curl -s -o /dev/null -w '%{http_code}' --max-time 10 ${edge_args[@]+"${edge_args[@]}"} "https://$HOST/ready")" = 200 ]; then
      echo "Ready after $attempt attempt(s)"
      return 0
    fi
    sleep 5
  done
  return 1
}

# This environment's Caddy files as they were before this deploy, and a reload. Only once they were changed.
restore_edge() {
  [ -n "$EDGE_CHANGED" ] || return 0
  if [ -f "$CADDY_CONF/Caddyfile.prev" ]; then mv "$CADDY_CONF/Caddyfile.prev" "$CADDY_CONF/Caddyfile"; fi
  if [ -f "$SITE.prev" ]; then mv "$SITE.prev" "$SITE"; else rm -f "$SITE"; fi
  docker compose -p citely-edge -f "$HERE/compose.edge.yml" exec -T caddy \
    caddy reload --config /etc/caddy/Caddyfile --force || true
  EDGE_CHANGED=""
}

# A deploy that is not healthy is never left running: the previous release comes back whole (image, runtime values,
# settings, Caddy files), and the deploy still fails so it is seen.
rollback_and_fail() {
  local reason="$1" previous_commit
  docker compose -p "$PROJECT" -f "$HERE/compose.app.yml" logs --tail 80 api qdrant || true
  if [ -z "$PREVIOUS_IMAGE" ] || [ "$PREVIOUS_IMAGE" = "$IMAGE" ]; then
    fail "$reason (no earlier image to roll back to)"
  fi
  echo "::warning::Rolling $TARGET back to $PREVIOUS_IMAGE"
  restore_edge
  if [ -f "$CONFIG_ROOT/runtime.env.previous" ]; then cp -p "$CONFIG_ROOT/runtime.env.previous" "$CONFIG_ROOT/runtime.env"; fi
  if [ -f "$CONFIG_ROOT/settings.env.previous" ]; then cp -p "$CONFIG_ROOT/settings.env.previous" "$CONFIG_ROOT/settings.env"; fi
  previous_commit="$(sed -n 's/^DEPLOYED_COMMIT=//p' "$CONFIG_ROOT/runtime.env" 2>/dev/null || true)"
  if start "$PREVIOUS_IMAGE" && public_check "$previous_commit" "$(image_version "$PREVIOUS_IMAGE")"; then
    fail "$reason. Rolled back: $TARGET runs $PREVIOUS_IMAGE again."
  fi
  fail "$reason. The rollback to $PREVIOUS_IMAGE did not come up healthy either: $TARGET needs attention."
}

echo "Pulling $IMAGE"
docker pull --quiet "$IMAGE"

compose() { docker compose -p "$PROJECT" -f "$HERE/compose.app.yml" "$@"; }

# The owner's side of PostgreSQL (the API never holds this): written for one container, then removed.
pg_owner() {   # pg_owner <command...>: runs it in a one-shot container on this environment's network
  (umask 077; printf 'DATABASE_ADMIN_URL=postgresql://postgres:%s@postgres:5432/citely?%s\nDATABASE_URL=postgresql://postgres:%s@postgres:5432/citely?%s\nAPP_ROLE_PASSWORD=%s\n' \
    "$(cat "$CONFIG_ROOT/pg/password")" "$TLS" "$(cat "$CONFIG_ROOT/pg/password")" "$TLS" "$(cat "$CONFIG_ROOT/pg/app-password")" > "$CONFIG_ROOT/pg/admin.env")
  local status=0
  # CITELY_ADMIN_EMAILS (inherited, never on the command line) is for init_db's admin sync: the API skips init_db when the deploy
  # manages the schema, so this container is the only place that moves an admin's workspace to the Internal plan.
  docker run --rm --pull=never --network "${PROJECT}_internal" --env-file "$CONFIG_ROOT/pg/admin.env" \
    --env-file "$HERE/settings/$TARGET.env" -e CITELY_ADMIN_EMAILS -v "$CONFIG_ROOT/pg-public:/run/citely-pg:ro" "$IMAGE" "$@" || status=$?
  rm -f "$CONFIG_ROOT/pg/admin.env"
  return $status
}

compose() { docker compose -p "$PROJECT" -f "$HERE/compose.app.yml" "$@"; }

# PostgreSQL, on every deploy: start it, then the owner's one-shot sets up the schema, row-level security and the
# API role's password. A failure leaves the running API untouched.
compose up -d --wait --wait-timeout 120 postgres || fail "PostgreSQL did not become healthy; $TARGET keeps running what it ran"
pg_owner python -m APP.ops.pg_setup || fail "The PostgreSQL schema step failed; $TARGET keeps running what it ran"

echo "Starting $PROJECT (waits for the API's own health check)"
start "$IMAGE" || rollback_and_fail "$PROJECT did not become healthy"

# This environment's site on the shared Caddy, then a reload (certificates
# are kept in Caddy's data folder, so nothing is requested again).
mkdir -p /opt/citely/caddy/data /opt/citely/caddy/config
caddyfile > "$CADDY_CONF/Caddyfile.tmp" || fail "Could not render the Caddyfile (cloudflare-ips.txt is missing or has a line that is not a network)"
chmod 644 "$CADDY_CONF/Caddyfile.tmp"
if [ -f "$CADDY_CONF/Caddyfile" ]; then cp -p "$CADDY_CONF/Caddyfile" "$CADDY_CONF/Caddyfile.prev"; else rm -f "$CADDY_CONF/Caddyfile.prev"; fi
EDGE_CHANGED=1                                      # from here a rollback puts the old Caddy files back
mv "$CADDY_CONF/Caddyfile.tmp" "$CADDY_CONF/Caddyfile"
site_block "$HOST" "$API_ALIAS" "$TARGET" "$DEV_API_KEY" "$CF" > "$SITE.tmp"
# The block holds the dev key when locked, so only its owner reads it (Caddy runs as root).
if [ -n "$DEV_API_KEY" ]; then chmod 600 "$SITE.tmp"; else chmod 644 "$SITE.tmp"; fi
# One Caddy serves dev and prod: if it refuses the new block, the old one goes back, so a restart
# of Caddy never meets a config it cannot load.
if [ -f "$SITE" ]; then cp -p "$SITE" "$SITE.prev"; else rm -f "$SITE.prev"; fi
mv "$SITE.tmp" "$SITE"
docker compose -p citely-edge -f "$HERE/compose.edge.yml" up -d
if ! docker compose -p citely-edge -f "$HERE/compose.edge.yml" exec -T caddy \
     caddy reload --config /etc/caddy/Caddyfile --force; then
  rollback_and_fail "Caddy refused the site block for $HOST"
fi

public_check "${DEPLOYED_COMMIT:-}" "$(image_version "$IMAGE")" || rollback_and_fail "https://$HOST did not come up healthy with this deployment"
# Healthy from outside: only now are the old Caddy files no longer needed.
rm -f "$SITE.prev" "$CADDY_CONF/Caddyfile.prev"

# Old images the containers no longer use (a month's worth stays for rollback).
docker image prune -af --filter "until=720h" >/dev/null
echo "Deployed $IMAGE to $TARGET"
