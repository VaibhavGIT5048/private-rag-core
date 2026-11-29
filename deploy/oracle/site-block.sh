#!/usr/bin/env bash
# One environment's site block for the shared Caddy (sourced by deploy.sh).
#   site_block <host> <api-alias> <dev|prod> [dev-api-key] [cf]
#   caddyfile                       the global config, with Cloudflare's address ranges filled in
# Dev with a key refuses every request that lacks the header "X-Dev-Key: <key>", except the exact /health and
# /ready (the deploy check, monitors), OPTIONS and the ticket-authenticated /ws/orgs upgrade.
# Prod is never locked. The key goes into a Caddyfile, so only letters and digits are accepted.
# cf=on (Cloudflare is in front of this host; off, or empty, is the same as no Cloudflare): connections that did not come through Cloudflare are refused.
# Empty: nothing is refused.
_EDGE_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

# Cloudflare's ranges as one line, from CF_IPS_FILE (default: cloudflare-ips.txt). Every line must be a
# network, because the list goes into a Caddyfile: a bad file stops the deploy, it is never half-used.
cf_ranges() {
  local file="${CF_IPS_FILE:-$_EDGE_DIR/cloudflare-ips.txt}"
  [ -r "$file" ] || { echo "Cloudflare ranges file $file is not readable" >&2; return 1; }
  # Parsed as real networks (a pattern lets 999.1.1.1/20 or :::/0 through, and Caddy would then refuse to
  # start). Printed in canonical form, so nothing but addresses and slashes can reach the Caddyfile.
  python3 - "$file" <<'PY'
import ipaddress, sys
nets = []
for line in open(sys.argv[1]):
    line = line.strip()
    if not line or line.startswith("#"):
        continue
    try:
        nets.append(str(ipaddress.ip_network(line, strict=True)))
    except ValueError:
        print(f"Cloudflare ranges file: '{line}' is not a network", file=sys.stderr)
        sys.exit(1)
if not nets:
    print("Cloudflare ranges file lists no networks", file=sys.stderr)
    sys.exit(1)
print(" ".join(nets), end="")
PY
}

caddyfile() {
  local ranges content
  ranges="$(cf_ranges)" || return 1
  content="$(<"$_EDGE_DIR/Caddyfile")"
  printf '%s\n' "${content//__CLOUDFLARE_RANGES__/$ranges}"
}

site_block() {
  local host="$1" alias="$2" target="$3" key="${4:-}" cf="${5:-}" lock="" cfgate="" cfproxy=""
  [[ -z "$cf" || "$cf" == off || "$cf" == on ]] || { echo "cf must be off, on or empty" >&2; return 1; }
  if [ "$cf" = on ]; then
    local ranges; ranges="$(cf_ranges)" || return 1
    cfgate="	@notcloudflare not remote_ip $ranges
	respond @notcloudflare \"Forbidden\" 403

"
  fi
  # The API is always handed ONE address: the visitor's. Caddy works it out (the connection's own address, or
  # CF-Connecting-IP when the connection comes from Cloudflare), so a list a visitor could extend never
  # reaches the API, and a proxied host with cf still off does not put every visitor on one rate-limit key.
  cfproxy="		header_up X-Forwarded-For {client_ip}
"
  if [ "$target" = dev ] && [ -n "$key" ]; then
    [[ "$key" =~ ^[A-Za-z0-9]{24,128}$ ]] || { echo "DEV_API_KEY must be 24 to 128 letters and digits" >&2; return 1; }
    lock="	@locked {
		not header X-Dev-Key $key
		not method OPTIONS
		not path_regexp ^/(health|ready)$
		not {
			method GET
			vars {http.request.uri} /ws/orgs
			header_regexp live_upgrade Upgrade (?i)^websocket$
			header_regexp live_connection Connection (?i)(^|,)[[:space:]]*upgrade[[:space:]]*(,|$)
		}
	}
	# The refusal names itself, and a page on another origin may read that, so the workspace can say \"this browser
	# is not unlocked\" instead of a network error. Fixed words, no credentials header: nothing else can follow.
	header @locked {
		X-Citely-Lock dev
		Access-Control-Allow-Origin {http.request.header.Origin}
		Access-Control-Allow-Credentials true
		Access-Control-Expose-Headers X-Citely-Lock
		Vary Origin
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
