#!/usr/bin/env bash
# The hackathon environment: its own server, storage, vectors and site, apart
# from prod and dev. Everything it owns is named *hack*, and delete removes
# exactly those things and nothing else.
#
#   ./scripts/hack_env.sh create     build it (idempotent: re-run to finish a half-made one)
#   ./scripts/hack_env.sh delete     remove all of it (asks you to type "hack"; --yes skips the question)
#   ./scripts/hack_env.sh status     what exists right now
#
# What it owns:
#   server    Container App  rag-api-hack  (a copy of rag-api-staging's settings, scale to zero, 1 replica max)
#   storage   Azure Files share + environment mount  rag-data-hack  (its own SQLite database)
#   vectors   Qdrant collection  chunks_collection_v2_hack  (on the shared cluster)
#   site      Cloudflare Pages project  citely-hack  at  https://hack.citelyapp.tech/
#   secrets   its own JWT secret; the other keys are the same ones staging uses
#
# Run on your Mac after `az login`. `create` needs ~/.citely/cloudflare.env
# (CLOUDFLARE_API_TOKEN, CLOUDFLARE_ACCOUNT_ID); the values are never printed.
# In GitHub Actions the Delete hack environment workflow runs `delete --yes`
# with the same names in the environment.
set -euo pipefail

RG=rag-api-rg
ENVIRONMENT=rag-api-env
APP=rag-api-hack
SOURCE_APP=rag-api-staging
SHARE=rag-data-hack
MOUNT=/home/appuser/app/data
COLLECTION=chunks_collection_v2_hack
PAGES_PROJECT=citely-hack
DOMAIN=hack.citelyapp.tech
SITE=https://$DOMAIN
CF=https://api.cloudflare.com/client/v4
TMP=""

cd "$(dirname "$0")/.."

say() { printf '==> %s\n' "$*"; }
die() { printf 'ERROR: %s\n' "$*" >&2; exit 1; }

load_cloudflare() {
  if [ -z "${CLOUDFLARE_API_TOKEN:-}" ] && [ -f "$HOME/.citely/cloudflare.env" ]; then
    set -a; . "$HOME/.citely/cloudflare.env"; set +a
  fi
  [ -n "${CLOUDFLARE_API_TOKEN:-}" ] || die "CLOUDFLARE_API_TOKEN is not set (and ~/.citely/cloudflare.env has none)"
  [ -n "${CLOUDFLARE_ACCOUNT_ID:-}" ] || die "CLOUDFLARE_ACCOUNT_ID is not set"
}

# cf METHOD PATH [JSON]  -> prints the response body; fails on a non-JSON or transport error
cf() {
  local method=$1 path=$2 body=${3:-}
  if [ -n "$body" ]; then
    curl -sS -X "$method" -H "Authorization: Bearer $CLOUDFLARE_API_TOKEN" -H 'Content-Type: application/json' --data "$body" "$CF$path"
  else
    curl -sS -X "$method" -H "Authorization: Bearer $CLOUDFLARE_API_TOKEN" "$CF$path"
  fi
}
cf_code() { curl -s -o /dev/null -w '%{http_code}' -X "${1}" -H "Authorization: Bearer $CLOUDFLARE_API_TOKEN" "$CF$2"; }

az_exists() { az containerapp show -n "$APP" -g "$RG" --query name -o tsv >/dev/null 2>&1; }

storage_account() {
  az containerapp env storage list -n "$ENVIRONMENT" -g "$RG" \
    --query "[?name=='rag-data-storage'].properties.azureFile.accountName | [0]" -o tsv
}

# app_setting NAME -> the value of an environment variable of the hack server, plain or held as a secret
app_setting() {
  local item value ref
  item=$(az containerapp show -n "$APP" -g "$RG" --query "properties.template.containers[0].env[?name=='$1'] | [0].[value, secretRef]" -o tsv)
  value=$(printf '%s' "$item" | cut -f1); ref=$(printf '%s' "$item" | cut -f2)
  if [ -n "$value" ] && [ "$value" != None ]; then printf '%s' "$value"; return; fi
  [ -n "$ref" ] && [ "$ref" != None ] || return 0
  az containerapp secret list -n "$APP" -g "$RG" --show-values --query "[?name=='$ref'].value | [0]" -o tsv
}

# ----------------------------------------------------------------------------- status
status() {
  load_cloudflare
  printf 'server   %s\n' "$(az_exists && echo "present ($(az containerapp show -n $APP -g $RG --query properties.configuration.ingress.fqdn -o tsv))" || echo absent)"
  local sa; sa=$(storage_account)
  printf 'storage  %s\n' "$(az storage share-rm show --storage-account "$sa" -g "$RG" --name "$SHARE" --query name -o tsv 2>/dev/null || echo absent)"
  printf 'site     %s\n' "$( [ "$(cf_code GET /accounts/$CLOUDFLARE_ACCOUNT_ID/pages/projects/$PAGES_PROJECT)" = 200 ] && echo "present ($SITE)" || echo absent)"
}

# ----------------------------------------------------------------------------- create
create() {
  load_cloudflare
  az account show >/dev/null 2>&1 || die "run 'az login' first"
  az containerapp show -n "$SOURCE_APP" -g "$RG" --query name -o tsv >/dev/null || die "cannot read $SOURCE_APP (the settings hack copies)"

  say "1/4  Storage: its own share, so hack never shares a database with dev or prod"
  local SA KEY
  SA=$(storage_account); [ -n "$SA" ] && [ "$SA" != null ] || die "could not resolve the storage account from the prod mount"
  KEY=$(az storage account keys list -n "$SA" -g "$RG" --query "[0].value" -o tsv)
  if ! az storage share-rm show --storage-account "$SA" -g "$RG" --name "$SHARE" >/dev/null 2>&1; then
    az storage share-rm create --storage-account "$SA" -g "$RG" --name "$SHARE" --quota 5 --only-show-errors >/dev/null
    echo "    share '$SHARE' created"
  else
    echo "    share '$SHARE' already exists"
  fi
  az containerapp env storage set -n "$ENVIRONMENT" -g "$RG" --storage-name "$SHARE" \
    --azure-file-account-name "$SA" --azure-file-account-key "$KEY" --azure-file-share-name "$SHARE" \
    --access-mode ReadWrite --only-show-errors >/dev/null
  echo "    environment mount '$SHARE' registered"

  say "2/4  Server: $APP, a copy of $SOURCE_APP's settings with hack's own address, database, vectors and JWT secret"
  if az_exists; then
    echo "    $APP already exists: leaving it as it is (deploy with: gh workflow run deploy-backend.yml --ref develop -f target=hack)"
  else
    TMP=$(mktemp -d); chmod 700 "$TMP"; trap '[ -n "${TMP:-}" ] && rm -rf -- "$TMP"' EXIT
    az containerapp show -n "$SOURCE_APP" -g "$RG" -o json > "$TMP/app.json"
    # Secret values go straight from one app to the other through a private temp file, never to the screen.
    az containerapp secret list -n "$SOURCE_APP" -g "$RG" --show-values -o json > "$TMP/secrets.json"
    python3 - "$TMP/app.json" "$TMP/secrets.json" "$TMP/hack.json" "$APP" "$SHARE" "$MOUNT" "$COLLECTION" "$SITE" <<'PY'
import json, secrets, sys
src, sec, out, app, share, mount, collection, site = sys.argv[1:9]
doc = json.load(open(src))
values = {s["name"]: s["value"] for s in json.load(open(sec))}
p = doc["properties"]
tpl, cfg = p["template"], p["configuration"]
c = tpl["containers"][0]

# Hack's own JWT secret: a token minted here must never be accepted by dev or prod.
values["jwt-secret-key"] = secrets.token_urlsafe(32)
cfg["secrets"] = [{"name": n, "value": v} for n, v in values.items()]

env = {e["name"]: e for e in c.get("env", [])}
def put(name, value): env[name] = {"name": name, "value": value}
put("QDRANT_COLLECTION", collection)
put("APP_PUBLIC_URL", site + "/")
put("EMAIL_ASSET_BASE", site + "/branding/email/")
put("CORS_ALLOWED_ORIGINS", f"{site},https://admin.citelyapp.tech,http://localhost:3000")
put("ACCESS_MODE", "open")          # every new account is approved at once
put("LOGIN_EMAIL_CODE", "off")      # no emailed sign-in code for judges
put("DEPLOYED_COMMIT", "created-by-hack_env.sh")
c["env"] = list(env.values())

tpl["volumes"] = [{"name": "rag-data-volume", "storageName": share, "storageType": "AzureFile",
                   "mountOptions": "uid=1000,gid=1000,dir_mode=0777,file_mode=0777,nobrl"}]
c["volumeMounts"] = [{"volumeName": "rag-data-volume", "mountPath": mount}]
tpl["scale"] = {"minReplicas": 0, "maxReplicas": 1, "cooldownPeriod": 300, "pollingInterval": 30}
tpl.pop("revisionSuffix", None)

body = {"location": doc["location"],
        "properties": {"environmentId": p["environmentId"],
                       "configuration": {k: cfg[k] for k in ("activeRevisionsMode", "ingress", "registries", "secrets") if k in cfg},
                       "template": tpl}}
json.dump(body, open(out, "w"))
PY
    az containerapp create -n "$APP" -g "$RG" --yaml "$TMP/hack.json" --only-show-errors >/dev/null
    echo "    $APP created ($(az containerapp show -n "$APP" -g "$RG" --query properties.configuration.ingress.fqdn -o tsv))"
    rm -rf -- "$TMP"; TMP=""      # held copied secrets: gone as soon as the server exists
  fi

  say "3/4  Site: Cloudflare Pages project $PAGES_PROJECT"
  if [ "$(cf_code GET /accounts/$CLOUDFLARE_ACCOUNT_ID/pages/projects/$PAGES_PROJECT)" = 200 ]; then
    echo "    project already exists"
  else
    local r; r=$(cf POST "/accounts/$CLOUDFLARE_ACCOUNT_ID/pages/projects" "{\"name\":\"$PAGES_PROJECT\",\"production_branch\":\"main\"}")
    echo "$r" | python3 -c 'import sys,json;d=json.load(sys.stdin);sys.exit(0 if d.get("success") else (print(d.get("errors")) or 1))' || die "could not create the Pages project"
    echo "    project created"
  fi
  local dom; dom=$(cf POST "/accounts/$CLOUDFLARE_ACCOUNT_ID/pages/projects/$PAGES_PROJECT/domains" "{\"name\":\"$DOMAIN\"}")
  echo "$dom" | python3 -c '
import sys,json
d=json.load(sys.stdin)
if d.get("success"): print("    custom domain attached: '"$DOMAIN"'")
elif any(e.get("code")==8000018 for e in d.get("errors",[])): print("    custom domain already attached")
else: print("    could not attach the domain:", d.get("errors")); sys.exit(1)' || die "custom domain failed"

  say "4/4  DNS"
  cat <<EOF
    The address $DOMAIN needs one DNS record in the citelyapp.tech zone (Cloudflare dashboard -> DNS):
        CNAME   hack   ->   $PAGES_PROJECT.pages.dev     (proxied)
    The Cloudflare token kept for deploys cannot edit DNS, so this one record is added by hand.

Next:
  1. Add https://hack.citelyapp.tech/auth/callback/ to the Google OAuth client's redirect URIs.
  2. gh workflow run deploy-backend.yml --ref develop -f target=hack     (puts the current image on the hack server)
  3. gh workflow run deploy-frontend.yml --ref develop                    (publishes the hack site and adds it to the admin console)
EOF
}

# ----------------------------------------------------------------------------- delete
delete() {
  local yes=${1:-}
  load_cloudflare
  az account show >/dev/null 2>&1 || die "run 'az login' first (or azure/login in Actions)"
  # Everything below is addressed by the fixed names at the top, never by anything passed in.
  [ "$APP" = rag-api-hack ] && [ "$SHARE" = rag-data-hack ] && [ "$PAGES_PROJECT" = citely-hack ] || die "names changed: refusing to delete"
  cat <<EOF
This deletes the WHOLE hack environment:
  server   $APP (and every judge account and document on it)
  storage  share $SHARE
  vectors  Qdrant collection $COLLECTION
  site     Cloudflare Pages project $PAGES_PROJECT ($DOMAIN)
Production (rag-api) and dev ($SOURCE_APP) are not touched.
EOF
  if [ "$yes" != "--yes" ]; then
    read -r -p 'Type "hack" to confirm: ' answer
    [ "$answer" = hack ] || die "not confirmed, nothing deleted"
  fi

  say "1/4  Vectors"
  if az_exists; then
    local url key
    url=$(app_setting QDRANT_URL); key=$(app_setting QDRANT_API_KEY)
    [ -n "$url" ] && [ -n "$key" ] || die "could not read hack's Qdrant address and key: nothing deleted"
    code=$(curl -s -o /dev/null -w '%{http_code}' -X DELETE -H "api-key: $key" "${url%/}/collections/$COLLECTION")
    case "$code" in 200|404) echo "    collection $COLLECTION removed (HTTP $code)";; *) die "Qdrant refused the delete (HTTP $code): nothing else deleted";; esac
  else
    echo "    no server, so its Qdrant address is unknown: if collection $COLLECTION still exists on the cluster, delete it there"
  fi

  say "2/4  Server"
  if az_exists; then az containerapp delete -n "$APP" -g "$RG" --yes --only-show-errors >/dev/null; echo "    $APP deleted"; else echo "    already gone"; fi

  say "3/4  Storage"
  az containerapp env storage remove -n "$ENVIRONMENT" -g "$RG" --storage-name "$SHARE" --yes --only-show-errors >/dev/null 2>&1 && echo "    mount removed" || echo "    mount already gone"
  local sa; sa=$(storage_account)
  if az storage share-rm show --storage-account "$sa" -g "$RG" --name "$SHARE" >/dev/null 2>&1; then
    az storage share-rm delete --storage-account "$sa" -g "$RG" --name "$SHARE" --yes --only-show-errors >/dev/null; echo "    share deleted"
  else echo "    share already gone"; fi

  say "4/4  Site"
  cf DELETE "/accounts/$CLOUDFLARE_ACCOUNT_ID/pages/projects/$PAGES_PROJECT/domains/$DOMAIN" >/dev/null || true
  code=$(cf_code DELETE "/accounts/$CLOUDFLARE_ACCOUNT_ID/pages/projects/$PAGES_PROJECT")
  case "$code" in 200|404) echo "    Pages project removed (HTTP $code)";; *) die "Cloudflare refused to delete the Pages project (HTTP $code)";; esac

  say "Verifying"
  local left=""
  az_exists && left="$left server"
  az storage share-rm show --storage-account "$sa" -g "$RG" --name "$SHARE" >/dev/null 2>&1 && left="$left share"
  [ "$(cf_code GET /accounts/$CLOUDFLARE_ACCOUNT_ID/pages/projects/$PAGES_PROJECT)" = 404 ] || left="$left site"
  [ -z "$left" ] || die "still present:$left"
  cat <<EOF
Deleted. Prod and dev were not touched.
One manual leftover if it was added: the DNS record  hack.citelyapp.tech  (CNAME) in Cloudflare DNS; it now points at nothing.
EOF
}

case "${1:-}" in
  create) create ;;
  delete) delete "${2:-}" ;;
  status) status ;;
  *) sed -n '2,22p' "$0"; exit 2 ;;
esac
