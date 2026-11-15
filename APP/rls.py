"""Row-level security for PostgreSQL (T1.1.3, docs/DECISION-POSTGRES.md).

The API connects as ROLE, which is not a superuser, not the table owner and cannot bypass RLS. For every
table below a policy lets it see and write only the rows whose owner is the tenant the server set for this
transaction (`app.tenant_id`, from the verified login), or any row when the server sets `app.service`
(admin pages and background workers). With neither set it sees nothing. Today every user is their own
tenant, so the tenant is the row's owner_id; organisations (Epic 3) change who the tenant is, not these
policies."""

ROLE = "citely_app"
_SERVICE = "current_setting('app.service', true) = 'on'"
_TENANT = "owner_id = current_setting('app.tenant_id', true)"

# Rows with an owner_id column.
OWNED = ("documents", "answer_cache", "chat_turns", "annotations", "notes", "user_state", "storage_ledger",
         "storage_reservations", "usage_totals", "usage_account_daily", "evidence_files", "extraction_cache",
         "extraction_charges", "ingest_jobs", "question_requests")
# Rows reached through a parent: visible only when the parent row is (the parent's policy applies inside).
CHILD = {
    "note_revisions": "EXISTS (SELECT 1 FROM notes p WHERE p.id = note_revisions.note_id)",
    "evidence_inventoried": "EXISTS (SELECT 1 FROM evidence_files p WHERE p.document_id = evidence_inventoried.document_id)",
    "evidence_regions": "EXISTS (SELECT 1 FROM evidence_files p WHERE p.document_id = evidence_regions.document_id)",
    "evidence_records": "EXISTS (SELECT 1 FROM evidence_regions p WHERE p.id = evidence_records.region_id)",
    "evidence_jobs": "EXISTS (SELECT 1 FROM evidence_files p WHERE p.document_id = evidence_jobs.document_id)",
}
TABLES = (*OWNED, *CHILD)
# Named by user but read before anyone is logged in (sign-in, codes, resets) or by the admin pages, so they
# cannot carry a tenant. Application checks guard them; a test fails if a new table is left out of both lists.
IDENTITY = {"auth_identities", "otp_codes", "password_reset_tokens", "email_links", "trusted_browsers", "revoked_sessions", "events"}


def statements() -> list[str]:
    out = [
        f"DO $$ BEGIN IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = '{ROLE}') THEN "
        f"CREATE ROLE {ROLE} NOLOGIN NOSUPERUSER NOBYPASSRLS NOCREATEROLE NOCREATEDB; END IF; END $$",
        f"DO $$ BEGIN EXECUTE format('GRANT USAGE ON SCHEMA %I TO {ROLE}', current_schema()); "
        f"EXECUTE format('GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA %I TO {ROLE}', current_schema()); "
        f"EXECUTE format('GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA %I TO {ROLE}', current_schema()); END $$",
    ]
    for table in TABLES:
        rule = f"({CHILD[table]})" if table in CHILD else f"({_TENANT} OR {_SERVICE})"
        out += [f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY", f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY",
                f"DROP POLICY IF EXISTS tenant ON {table}",
                f"CREATE POLICY tenant ON {table} FOR ALL TO {ROLE} USING {rule} WITH CHECK {rule}"]
    return out


def apply(conn) -> None:
    """Idempotent: run on every start by whoever owns the tables."""
    for statement in statements():
        conn.execute(statement)
