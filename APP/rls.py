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

# Content and its keepers, by who may see a row (docs/EPIC3-3.1-DESIGN.md, section 4):
#   WORKSPACE: every member of the row's workspace (documents, their evidence, the workspace's storage and OCR cache);
#   PRIVATE:   only the member who created it, inside the workspace (chats, notes, highlights, state, uploads, retries);
#              one named exception: db.org_uploads_in_progress lets every member of an organization see the filename, status,
#              start time and uploader of its live upload jobs (asked for on 2026-12-10, so others see a file being added);
#   ACCOUNT:   the person, whatever workspace the request names (their usage).
WORKSPACE = ("documents", "evidence_files", "extraction_cache", "extraction_charges", "storage_ledger", "storage_reservations",
             "catalog_spaces", "catalog_folders", "catalog_collections", "catalog_collection_documents", "catalog_placements")
PRIVATE = ("answer_cache", "chat_turns", "annotations", "notes", "user_state", "ingest_jobs", "question_requests")
ACCOUNT = ("usage_totals", "usage_account_daily", "person_profile")
OWNED = (*WORKSPACE, *PRIVATE, *ACCOUNT)
# Rows reached through a parent: visible only when the parent row is (the parent's policy applies inside).
CHILD = {
    "note_revisions": "EXISTS (SELECT 1 FROM notes p WHERE p.id = note_revisions.note_id)",
    "evidence_inventoried": "EXISTS (SELECT 1 FROM evidence_files p WHERE p.document_id = evidence_inventoried.document_id)",
    "evidence_regions": "EXISTS (SELECT 1 FROM evidence_files p WHERE p.document_id = evidence_regions.document_id)",
    "evidence_records": "EXISTS (SELECT 1 FROM evidence_regions p WHERE p.id = evidence_records.region_id)",
    "evidence_jobs": "EXISTS (SELECT 1 FROM evidence_files p WHERE p.document_id = evidence_jobs.document_id)",
}
# Epic 03 tables (docs/EPIC3-3.1-DESIGN.md, section 2). Readable by their own user, written ONLY in service mode: a request
# can never enrol itself or edit a membership (proven in the Postgres harness). "Their own user" is the acting user, which is
# the bound user when there is one and otherwise the tenant: the previous image binds only the tenant (the user's own id), so
# it keeps working against these rules during a deploy and after a rollback.
_ACTING = "COALESCE(NULLIF(current_setting('app.user_id', true), ''), current_setting('app.tenant_id', true))"
GATED = {
    # A person reads their personal workspace and the teams they are an ACTIVE member of (to see the team's state), never another's.
    "workspaces": f"id = {_ACTING} OR EXISTS (SELECT 1 FROM memberships m WHERE m.workspace_id = workspaces.id AND m.user_id = {_ACTING} AND m.state = 'active')",
    "memberships": f"user_id = {_ACTING}",
    "denials": "false",          # the security log: no request reads it; the server writes it in service mode
    "catalog_migration": f"owner_id = {_ACTING}",    # a person reads their own move; only the named service-mode functions in db.py write it
    # Plans and entitlements (docs/EPIC3-3.2-DESIGN.md, section 3.2). There is no "reference" class, and none is added: these are
    # platform data (what a workspace is allowed), not a person's content, so no request has any reason to read or write them.
    # GATED with a read rule of "false" is the least privilege the existing classes give (the same as `denials`): a request sees
    # no row, and the server reads and writes them only in service mode, through the named functions in db.py (entitlement_rows,
    # assign_plan, set_override, clear_override and init_db's seeds). The allowance a person sees comes from such a function.
    "plans": "false",
    "entitlements": "false",
    "workspace_plans": "false",
    "model_rates": "false",
    # The ledger of paid calls (T3.2.2): one row per reservation. Same reasoning as the four above: no request reads or writes it;
    # the ledger_* functions in db.py do, in service mode. user_id has no foreign key so an account can be deleted from it.
    "ledger_entries": "false",
    # The admin email about one Plus-form submission (no feedback text in it): the server alone moves it, in service mode, through
    # save_upgrade_feedback, claim_feedback_notice and finish_feedback_notice in db.py.
    "feedback_notices": "false",
    # Platform safety (story 3.3, docs/STATE-REGISTER-3.3.md): the budget decision, the kill switches that are on, the dates the owner
    # recorded for provider keys, and the claims of alert emails. Platform data, no person's content: no request reads or writes them;
    # the named service-mode functions in db.py do (budget_move, safety_gate, switch_set, key_record, alert_mark and their readers).
    "platform_budget": "false",
    "platform_switches": "false",
    "key_rotations": "false",
    "alert_marks": "false",
    # Organization invitations (Story A): for one verified email, found by that person through a named function; no request reads the table.
    "org_invitations": "false",
    # Who opened which organization file: the owner reads it through a named function; a request never does.
    "document_views": "false",
    "org_warning_outbox": "false",
    "org_exports": f"owner_id = {_ACTING} AND owner_id = current_setting('app.tenant_id', true)",
    "org_highlights": (
        "tenant_id = current_setting('app.tenant_id', true) AND "
        "EXISTS (SELECT 1 FROM memberships m JOIN workspaces w ON w.id = m.workspace_id "
        f"WHERE m.workspace_id = org_highlights.tenant_id AND m.user_id = {_ACTING} "
        "AND m.state = 'active' AND w.kind = 'org' AND w.state = 'active')"
    ),
    "org_note_revisions": (
        "tenant_id = current_setting('app.tenant_id', true) AND "
        "EXISTS (SELECT 1 FROM memberships m JOIN workspaces w ON w.id = m.workspace_id "
        f"WHERE m.workspace_id = org_note_revisions.tenant_id AND m.user_id = {_ACTING} "
        "AND m.state = 'active' AND m.role IN ('owner', 'content_manager') AND w.kind = 'org' AND w.state = 'active')"
    ),
    # #72: a reaction is seen by whoever may read the chat it is on (the same rule as org_messages).
    "org_message_reactions": (
        "tenant_id = current_setting('app.tenant_id', true) AND "
        "EXISTS (SELECT 1 FROM memberships m JOIN workspaces w ON w.id = m.workspace_id "
        f"WHERE m.workspace_id = org_message_reactions.tenant_id AND m.user_id = {_ACTING} "
        "AND m.state = 'active' AND m.role IN ('owner', 'content_manager') AND w.kind = 'org' AND w.state = 'active')"
    ),
    "org_messages": (
        "tenant_id = current_setting('app.tenant_id', true) AND "
        "EXISTS (SELECT 1 FROM memberships m JOIN workspaces w ON w.id = m.workspace_id "
        f"WHERE m.workspace_id = org_messages.tenant_id AND m.user_id = {_ACTING} "
        "AND m.state = 'active' AND m.role IN ('owner', 'content_manager') AND w.kind = 'org' AND w.state = 'active')"
    ),
}
TABLES = (*OWNED, *CHILD, *GATED)
# Named by user but read before anyone is logged in (sign-in, codes, resets) or by the admin pages, so they
# cannot carry a tenant. Application checks guard them; a test fails if a new table is left out of both lists.
IDENTITY = {"auth_identities", "otp_codes", "password_reset_tokens", "email_links", "trusted_browsers", "revoked_sessions", "events"}


# "The acting user", with the previous image's binding in mind: it sets only the tenant (the user's own id), so with no user
# bound the acting user IS the tenant, which makes the old image a personal owner of the workspace it names. That fallback is
# removed, with the previous image out of the rollback window (design doc, section 12, item 1).
_MEMBER = (f"({_ACTING} = tenant_id OR EXISTS (SELECT 1 FROM memberships m WHERE m.workspace_id = tenant_id "
           f"AND m.user_id = {_ACTING} AND m.state = 'active'))")
_IN_THE_WORKSPACE = f"(tenant_id = current_setting('app.tenant_id', true) AND {_MEMBER})"
_RULE = {**{t: _IN_THE_WORKSPACE for t in WORKSPACE},
         **{t: f"({_IN_THE_WORKSPACE} AND owner_id = {_ACTING})" for t in PRIVATE},
         **{t: f"(owner_id = {_ACTING})" for t in ACCOUNT}}


def statements() -> list[str]:
    out = [
        f"DO $$ BEGIN IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = '{ROLE}') THEN "
        f"CREATE ROLE {ROLE} NOLOGIN NOSUPERUSER NOBYPASSRLS NOCREATEROLE NOCREATEDB; END IF; END $$",
        f"DO $$ BEGIN EXECUTE format('GRANT USAGE ON SCHEMA %I TO {ROLE}', current_schema()); "
        f"EXECUTE format('GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA %I TO {ROLE}', current_schema()); "
        f"EXECUTE format('GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA %I TO {ROLE}', current_schema()); END $$",
    ]
    for table in TABLES:
        out += [f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY", f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY"]
        if table in GATED:
            out += [f"DROP POLICY IF EXISTS tenant ON {table}", f"DROP POLICY IF EXISTS read_own ON {table}",
                    f"DROP POLICY IF EXISTS write_service ON {table}", f"DROP POLICY IF EXISTS update_service ON {table}",
                    f"DROP POLICY IF EXISTS delete_service ON {table}",
                    f"CREATE POLICY read_own ON {table} FOR SELECT TO {ROLE} USING (({GATED[table]}) OR {_SERVICE})",
                    f"CREATE POLICY write_service ON {table} FOR INSERT TO {ROLE} WITH CHECK ({_SERVICE})",
                    f"CREATE POLICY update_service ON {table} FOR UPDATE TO {ROLE} USING ({_SERVICE}) WITH CHECK ({_SERVICE})",
                    f"CREATE POLICY delete_service ON {table} FOR DELETE TO {ROLE} USING ({_SERVICE})"]
            continue
        rule = f"({CHILD[table]})" if table in CHILD else f"({_RULE[table]} OR {_SERVICE})"
        out += [f"DROP POLICY IF EXISTS tenant ON {table}", f"DROP POLICY IF EXISTS tenant_read ON {table}",
                f"DROP POLICY IF EXISTS tenant_insert ON {table}", f"DROP POLICY IF EXISTS tenant_update ON {table}",
                f"DROP POLICY IF EXISTS tenant_delete ON {table}"]
        if table in WORKSPACE:
            # Any member may read, update and delete what the workspace holds (what ROLE may do is authorize()'s decision), but a
            # row is INSERTED by its creator: a caller that names someone else as the creator is a bug, and is refused here.
            inserted = f"({_RULE[table]} AND owner_id = {_ACTING} OR {_SERVICE})"
            out += [f"CREATE POLICY tenant_read ON {table} FOR SELECT TO {ROLE} USING {rule}",
                    f"CREATE POLICY tenant_insert ON {table} FOR INSERT TO {ROLE} WITH CHECK {inserted}",
                    f"CREATE POLICY tenant_update ON {table} FOR UPDATE TO {ROLE} USING {rule} WITH CHECK {rule}",
                    f"CREATE POLICY tenant_delete ON {table} FOR DELETE TO {ROLE} USING {rule}"]
        else:
            out += [f"CREATE POLICY tenant ON {table} FOR ALL TO {ROLE} USING {rule} WITH CHECK {rule}"]
    return out


def apply(conn) -> None:
    """Idempotent: run on every start by whoever owns the tables."""
    for statement in statements():
        conn.execute(statement)
