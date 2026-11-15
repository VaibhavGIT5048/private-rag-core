#!/usr/bin/env bash
# One command to the Oracle VM, through OCI Bastion (port 22 is closed to the internet). Reuses an active bastion
# session with at least 10 minutes left, or creates one (3 hours), opens the tunnel, SSHes in, and closes the
# tunnel when you leave. Any arguments run as a command on the VM instead of a shell.
#
# One-time setup on this Mac (docs/VM-ACCESS.md): `brew install oci-cli`, then `oci setup config` (it makes an API
# key; paste its public half under your user's API keys in the OCI console).
#
# Usage: scripts/ssh-vm.sh                      a shell on the VM
#        scripts/ssh-vm.sh docker ps            one command
set -euo pipefail

BASTION_ID="${CITELY_BASTION_ID:-ocid1.bastion.oc1.eu-frankfurt-1.amaaaaaaix25lyaamgntre7rabuexdox5lsoxyrd52mfr4e3kvi6rrxkiieq}"
TARGET_IP="${CITELY_VM_PRIVATE_IP:-10.0.0.208}"
REGION="${CITELY_OCI_REGION:-eu-frankfurt-1}"
KEY="${CITELY_VM_KEY:-$HOME/.ssh/ssh-key-2026-10-24.key}"
PORT="${CITELY_TUNNEL_PORT:-2222}"
TTL=10800                       # the longest session OCI Bastion allows (3 hours)
MIN_LEFT=600                    # a session with less than this left is not reused

command -v oci >/dev/null || { echo "Install the OCI CLI first: brew install oci-cli && oci setup config" >&2; exit 1; }
[ -r "$KEY" ] && [ -r "$KEY.pub" ] || { echo "The VM key and its .pub are needed: $KEY" >&2; exit 1; }

# An active session for this VM that has time left, else a new one.
session="$(oci bastion session list --bastion-id "$BASTION_ID" --session-lifecycle-state ACTIVE --all --output json 2>/dev/null \
  | python3 -c '
import json, sys, datetime
target, min_left = sys.argv[1], int(sys.argv[2])
now = datetime.datetime.now(datetime.timezone.utc)
for s in json.load(sys.stdin).get("data", []):
    details = s.get("target-resource-details") or {}
    created = datetime.datetime.fromisoformat(s["time-created"].replace("Z", "+00:00"))
    left = (created + datetime.timedelta(seconds=s.get("session-ttl-in-seconds", 0)) - now).total_seconds()
    if details.get("target-resource-private-ip-address") == target and left > min_left:
        print(s["id"]); break
' "$TARGET_IP" "$MIN_LEFT" || true)"
if [ -z "$session" ]; then
  echo "Opening a bastion session (3 hours)..." >&2
  session="$(oci bastion session create-port-forwarding --bastion-id "$BASTION_ID" --display-name "ssh-vm-$(whoami)" \
    --key-type PUB --ssh-public-key-file "$KEY.pub" --target-private-ip "$TARGET_IP" --target-port 22 \
    --session-ttl "$TTL" --wait-for-state SUCCEEDED --query 'data.resources[0].identifier' --raw-output)"
fi
[ -n "$session" ] || { echo "Could not get a bastion session" >&2; exit 1; }

# The tunnel runs in the background under a control socket, and is closed however this script ends.
socket="$(mktemp -u "${TMPDIR:-/tmp}/ssh-vm.XXXXXX")"
trap 'ssh -S "$socket" -O exit bastion >/dev/null 2>&1 || true' EXIT
ssh -i "$KEY" -M -S "$socket" -fN -o ExitOnForwardFailure=yes -o ServerAliveInterval=30 \
  -L "127.0.0.1:$PORT:$TARGET_IP:22" -p 22 "$session@host.bastion.$REGION.oci.oraclecloud.com"
ssh -i "$KEY" -p "$PORT" -o HostKeyAlias=citely-vm ubuntu@127.0.0.1 "$@"
