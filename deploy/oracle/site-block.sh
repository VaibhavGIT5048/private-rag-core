#!/usr/bin/env bash
# One environment's site block for the shared Caddy (sourced by deploy.sh).
#   site_block <host> <api-alias> <dev|prod> [dev-api-key]
# Dev with a key refuses every request that lacks the header "X-Dev-Key: <key>", except the exact /health and
# /ready (the deploy check, monitors) and OPTIONS (a browser preflight cannot carry the header).
# Prod is never locked. The key goes into a Caddyfile, so only letters and digits are accepted.
site_block() {
  local host="$1" alias="$2" target="$3" key="${4:-}" lock=""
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
  printf '%s {\n%s%s\treverse_proxy %s:8000 {\n\t\t# Answers stream line by line (/query/stream): pass each line on at once.\n\t\tflush_interval -1\n\t}\n}\n' "$host" "$lock" "$caps" "$alias"
}
