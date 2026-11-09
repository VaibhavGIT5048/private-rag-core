#!/usr/bin/env bash
# Run ON THE VM: which settings do dev and prod share? Prints only names and a verdict, never a value
# (values are compared by SHA-256 inside this script and the hashes are not printed either).
#
#   sudo scripts/compare-env-secrets.sh [dev-app.env] [prod-app.env]
#
# SAME      same value in both: for a secret this is what must be fixed (a dev leak reaches prod)
# DIFFERENT fine
# ONLY-DEV / ONLY-PROD   set in one file only
# Exit status 1 when a secret-looking name is SAME, so it can gate a checklist.
set -euo pipefail
DEV="${1:-/opt/citely/env/dev/app.env}"
PROD="${2:-/opt/citely/env/prod/app.env}"
[ -r "$DEV" ] && [ -r "$PROD" ] || { echo "Cannot read $DEV and $PROD (run with sudo)" >&2; exit 2; }

hash_of() { printf '%s' "$1" | shasum -a 256 | cut -d' ' -f1; }
value() { sed -n "s/^$2=//p" "$1" | tail -n 1; }
names() { sed -n 's/^\([A-Z][A-Z0-9_]*\)=.*/\1/p' "$@" | sort -u; }
SECRET='(KEY|SECRET|TOKEN|PASSWORD|CONNECTION_STRING|DATABASE_URL)'

shared=0
for name in $(names "$DEV" "$PROD"); do
  d="$(value "$DEV" "$name")"; p="$(value "$PROD" "$name")"
  if   [ -z "$d" ] && [ -z "$p" ]; then continue
  elif [ -z "$d" ]; then verdict=ONLY-PROD
  elif [ -z "$p" ]; then verdict=ONLY-DEV
  elif [ "$(hash_of "$d")" = "$(hash_of "$p")" ]; then verdict=SAME
  else verdict=DIFFERENT; fi
  kind=setting; [[ "$name" =~ $SECRET ]] && kind=SECRET
  printf '%-10s %-9s %s\n' "$verdict" "$kind" "$name"
  if [ "$verdict" = SAME ] && [ "$kind" = SECRET ]; then shared=$((shared + 1)); fi
done
echo "---"
echo "$shared secret(s) are the same in dev and prod."
[ "$shared" -eq 0 ]
