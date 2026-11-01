"""Run by deploy.sh on every deploy, as the table owner, before the API starts (T1.1.3): builds the schema,
turns row-level security on, and gives the API's limited role (APP/rls.py) its login password. The API then
connects as that role and cannot change the schema or the policies.
Needs DATABASE_ADMIN_URL (the owner) and APP_ROLE_PASSWORD (letters and digits)."""
import os
import re
import sys

from APP import db, rls


def main(argv=None) -> int:
    admin, password = os.getenv("DATABASE_ADMIN_URL", "").strip(), os.getenv("APP_ROLE_PASSWORD", "")
    if not admin or not password:
        print("DATABASE_ADMIN_URL and APP_ROLE_PASSWORD are both required", file=sys.stderr)
        return 2
    if not re.fullmatch(r"[A-Za-z0-9-]{8,128}", password):
        print("APP_ROLE_PASSWORD must be 8 to 128 letters, digits or hyphens", file=sys.stderr)
        return 2
    os.environ["DATABASE_URL"] = admin                     # the schema step is the owner's
    db.init_db()                                           # tables, migrations, policies, grants
    with db._connect(owner=True) as conn:                  # the password is checked above, so it is safe to inline
        conn.execute(f"ALTER ROLE {rls.ROLE} LOGIN PASSWORD '{password}'")
    print("PostgreSQL schema, row-level security and the API role are in place")
    return 0


if __name__ == "__main__":
    sys.exit(main())
