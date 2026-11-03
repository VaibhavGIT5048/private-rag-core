#!/usr/bin/env bash
# One environment's site block for the shared Caddy (sourced by deploy.sh).
#   site_block <host> <api-alias> <dev|prod> [dev-api-key] [cf]
#   caddyfile                       the global config, with Cloudflare's address ranges filled in
# Dev with a key refuses every request that lacks the header "X-Dev-Key: <key>", except the exact /health and
# /ready (the deploy check, monitors) and OPTIONS (a browser preflight cannot carry the header).
# Prod is never locked. The key goes into a Caddyfile, so only letters and digits are accepted.
# cf=on (Cloudflare is in front of this host): connections that did not come through Cloudflare are refused,
# and the API is handed one address, the visitor's as Cloudflare reported it. Empty: nothing changes.
_EDGE_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

# Cloudflare's ranges as one line, from CF_IPS_FILE (default: cloudflare-ips.txt). Every line must be a
# network, because the list goes into a Caddyfile: a bad file stops the deploy, it is never half-used.
cf_ranges() {
  local file="${CF_IPS_FILE:-$_EDGE_DIR/cloudflare-ips.txt}" line out=""
  [ -r "$file" ] || { echo "Cloudflare ranges file $file is not readable" >&2; return 1; }
  while IFS= read -r line || [ -n "$line" ]; do
    [[ -z "$line" || "$line" == \#* ]] && continue
    [[ "$line" =~ ^([0-9]{1,3}\.){3}[0-9]{1,3}/[0-9]{1,2}$ || "$line" =~ ^[0-9a-fA-F:]+:[0-9a-fA-F:]*/[0-9]{1,3}$ ]] \
      || { echo "Cloudflare ranges file: '$line' is not a network" >&2; return 1; }
    out="$out $line"
  done < "$file"
  [ -n "$out" ] || { echo "Cloudflare ranges file $file lists no networks" >&2; return 1; }
  printf '%s' "${out# }"
}

caddyfile() {
  local ranges content
  ranges="$(cf_ranges)" || return 1
  content="$(<"$_EDGE_DIR/Caddyfile")"
  printf '%s\n' "${content//__CLOUDFLARE_RANGES__/$ranges}"
}

site_block() {
  local host="$1" alias="$2" target="$3" key="${4:-}" cf="${5:-}" lock="" cfgate="" cfproxy=""
  [[ -z "$cf" || "$cf" == on ]] || { echo "cf must be empty or 'on'" >&2; return 1; }
  if [ "$cf" = on ]; then
    local ranges; ranges="$(cf_ranges)" || return 1
    cfgate="	@notcloudflare not remote_ip $ranges
	respond @notcloudflare \"Forbidden\" 403

"
    cfproxy="		header_up X-Forwarded-For {client_ip}
"
  fi
  if [ "$target" = dev ] && [ -n "$key" ]; then
    [[ "$key" =~ ^[A-Za-z0-9]{24,128}$ ]] || { echo "DEV_API_KEY must be 24 to 128 letters and digits" >&2; return 1; }
    lock="	@locked {
		not header X-Dev-Key $key
		not method OPTIONS
		not path_regexp ^/(health|ready)$
	}
	respond @locked \"Forbidden\" 403

"
  fi
  # Bodies are capped here first (the API holds the exact caps): uploads up to 60 MiB, anything else 4 MiB.
  local caps="	@upload path /ingest/async /admin/samples
	request_body @upload {
		max_size 60MiB
	}
	@other not path /ingest/async /admin/samples
	request_body @other {
		max_size 4MiB
	}

"
  printf '%s {\n%s%s%s\treverse_proxy %s:8000 {\n\t\t# Answers stream line by line (/query/stream): pass each line on at once.\n\t\tflush_interval -1\n%s\t}\n}\n' "$host" "$cfgate" "$lock" "$caps" "$alias" "$cfproxy"
}
