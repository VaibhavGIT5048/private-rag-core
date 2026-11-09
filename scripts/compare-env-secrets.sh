#!/usr/bin/env bash
# Run ON THE VM: which settings do dev and prod share? Prints only names and a verdict, never a value
# (values are compared by SHA-256 inside this script and the hashes are not printed either).
#
#   sudo scripts/compare-env-secrets.sh [dev-app.env] [prod-app.env]
#
# SAME      same value in both: for a secret this is what must be fixed (a dev leak reaches prod)
# DIFFERENT fine
# ONLY-DEV / ONLY-PROD   set in one file only
# SAME (accepted)  shared on purpose, listed in ACCEPTED below with the reason. Does not fail the check.
# Exit status 1 when any other secret-looking name is SAME, so it can gate a checklist.
set -euo pipefail
DEV="${1:-/opt/citely/env/dev/app.env}"
PROD="${2:-/opt/citely/env/prod/app.env}"
[ -r "$DEV" ] && [ -r "$PROD" ] || { echo "Cannot read $DEV and $PROD (run with sudo)" >&2; exit 2; }

hash_of() { printf '%s' "$1" | shasum -a 256 | cut -d' ' -f1; }
value() { sed -n "s/^$2=//p" "$1" | tail -n 1; }
names() { sed -n 's/^\([A-Z][A-Z0-9_]*\)=.*/\1/p' "$@" | sort -u; }
SECRET='(KEY|SECRET|TOKEN|PASSWORD|CONNECTION_STRING|DATABASE_URL)'

# Secrets dev and prod share ON PURPOSE. Decision 9 November 2026 (docs/SECRET-INVENTORY.md, part F): both are
# lower-risk and moving them later costs minutes. Revisit before inviting a team. Remove a name from here when it is split.
#   GOOGLE_CLIENT_SECRET: one Google OAuth client (its id is public); also keeps the admin console's Google button working.
#   (GITHUB_CLIENT_SECRET is NOT here: prod and dev already use separate OAuth apps, so each file must hold its own app's secret.)
#   ACS_PRIMARY_CONNECTION_STRING: one Azure Communication Services key for the sign-in emails.
ACCEPTED=" GOOGLE_CLIENT_SECRET ACS_PRIMARY_CONNECTION_STRING "

shared=0
for name in $(names "$DEV" "$PROD"); do
  d="$(value "$DEV" "$name")"; p="$(value "$PROD" "$name")"
  if   [ -z "$d" ] && [ -z "$p" ]; then continue
  elif [ -z "$d" ]; then verdict=ONLY-PROD
  elif [ -z "$p" ]; then verdict=ONLY-DEV
  elif [ "$(hash_of "$d")" = "$(hash_of "$p")" ]; then verdict=SAME
  else verdict=DIFFERENT; fi
  kind=setting; [[ "$name" =~ $SECRET ]] && kind=SECRET
  note=""
  if [ "$verdict" = SAME ] && [ "$kind" = SECRET ] && [[ "$ACCEPTED" == *" $name "* ]]; then note=" (accepted)"; fi
  printf '%-10s %-9s %s%s\n' "$verdict" "$kind" "$name" "$note"
  if [ "$verdict" = SAME ] && [ "$kind" = SECRET ] && [ -z "$note" ]; then shared=$((shared + 1)); fi
done
echo "---"
echo "$shared secret(s) are the same in dev and prod (not counting the accepted ones)."
[ "$shared" -eq 0 ]
