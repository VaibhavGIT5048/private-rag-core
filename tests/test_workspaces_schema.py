"""Epic 03, story 3.1, T3.1.1 and the first part of T3.1.4 (docs/EPIC3-3.1-DESIGN.md): workspaces and memberships exist on the server, every content table
carries a tenant_id next to the creator's owner_id, the new keys are added next to the old ones, a user and its personal
workspace are created and deleted together, and the new tables are written only in service mode.

Nothing here changes what any request sees: a personal workspace's id is its user's id, so tenant_id equals owner_id for
every row that exists. Runs against a real PostgreSQL: set CITELY_TEST_PG_URL."""
import re
import unittest
from pathlib import Path

from APP import db, rls
from tests.test_rls import Rls, needs_server

ROOT = Path(__file__).resolve().parent.parent
GATED = ("workspaces", "memberships", "denials")


def rows(sql, params=()):
    with db._connect(owner=True) as conn:
        return [tuple(r) for r in conn.execute(sql, params).fetchall()]


@needs_server
class NewTables(Rls):
    def test_workspaces_and_memberships_exist_and_refuse_nonsense(self):
        names = {r[0] for r in rows("SELECT table_name FROM information_schema.tables WHERE table_schema = current_schema()")}
        self.assertTrue({"workspaces", "memberships"} <= names)
        with db.as_service():
            with self.assertRaises(Exception):
                with db._connect() as conn:
                    conn.execute("INSERT INTO workspaces (id, kind, name, state, created_at) VALUES ('w', 'galaxy', 'x', 'active', 'now')")
            with self.assertRaises(Exception):
                with db._connect() as conn:
                    conn.execute("INSERT INTO workspaces (id, kind, name, state, created_at) VALUES ('w', 'team', 'x', 'dreaming', 'now')")
            with db._connect() as conn:
                conn.execute("INSERT INTO workspaces (id, kind, name, state, created_at) VALUES ('w1', 'team', 'x', 'active', 'now')")
            with self.assertRaises(Exception):
                with db._connect() as conn:
                    conn.execute("INSERT INTO memberships (workspace_id, user_id, role, state) VALUES ('w1', ?, 'emperor', 'active')", (self.a,))
            with self.assertRaises(Exception):
                with db._connect() as conn:
                    conn.execute("INSERT INTO memberships (workspace_id, user_id, role, state) VALUES ('w1', ?, 'member', 'lurking')", (self.a,))

    def test_a_member_row_is_unique_per_workspace_and_user(self):
        with db.as_service():
            with db._connect() as conn:
                conn.execute("INSERT INTO workspaces (id, kind, name, state, created_at) VALUES ('w1', 'team', 'x', 'active', 'now')")
                conn.execute("INSERT INTO memberships (workspace_id, user_id, role, state) VALUES ('w1', ?, 'owner', 'active')", (self.a,))
            with self.assertRaises(Exception):
                with db._connect() as conn:
                    conn.execute("INSERT INTO memberships (workspace_id, user_id, role, state) VALUES ('w1', ?, 'member', 'active')", (self.a,))


@needs_server
class PersonalWorkspace(Rls):
    def test_every_user_has_a_personal_workspace_named_by_the_users_id_and_no_membership_row(self):
        for user in (self.a, self.b):
            self.assertEqual(rows("SELECT kind, state, created_by FROM workspaces WHERE id = ?", (user,)), [("personal", "active", user)])
            self.assertEqual(rows("SELECT COUNT(*) FROM memberships WHERE user_id = ?", (user,)), [(0,)])   # personal membership is derived

    def test_users_that_predate_workspaces_get_one_and_a_second_start_changes_nothing(self):
        with db._connect(owner=True) as conn:
            conn.execute("DELETE FROM workspaces")
        db.init_db()
        db.init_db()
        self.assertEqual(rows("SELECT id FROM workspaces WHERE kind = 'personal' ORDER BY id"), sorted([(self.a,), (self.b,)]))

    def test_a_user_and_its_workspace_are_created_in_one_transaction(self):
        with db.as_service():
            before = rows("SELECT COUNT(*) FROM workspaces")[0][0]
            with self.assertRaises(Exception):
                db.create_user("a@example.invalid")          # the inbox is taken: the user insert fails
        self.assertEqual(rows("SELECT COUNT(*) FROM workspaces")[0][0], before)    # and no workspace was left behind

    def test_creating_a_user_works_in_a_request_with_service_mode_off(self):
        # Sign-up completion has no bound user and the VM defaults service mode off; the workspace insert must still land.
        token = db._service.set(False)
        try:
            user = db.create_user("late@example.invalid", email_verified=True)
        finally:
            db._service.reset(token)
        self.assertEqual(rows("SELECT kind FROM workspaces WHERE id = ?", (user,)), [("personal",)])

    def test_every_way_of_creating_a_user_creates_the_personal_workspace(self):
        # Sign-up completion by emailed link, Google or GitHub sign-in, and plain creation: all insert a user, all must leave a workspace.
        import hashlib
        token_hash = hashlib.sha256(b"workspace-test-token").hexdigest()
        self.assertTrue(db.issue_email_link("signup", "linked@example.invalid", token_hash))
        linked = db.complete_signup_link(token_hash, "hash", "approved")
        social = db.get_or_create_user_for_oauth("social@example.invalid", "google", "google-subject-1")
        for label, user in (("sign-up link", linked), ("google", social)):
            with self.subTest(path=label):
                self.assertEqual(rows("SELECT kind, state, created_by FROM workspaces WHERE id = ?", (user,)), [("personal", "active", user)])

    def test_the_only_places_that_insert_a_user_are_the_ones_that_also_create_the_workspace(self):
        source = (ROOT / "APP" / "db.py").read_text()
        sites = [m.start() for m in re.finditer(r"INSERT INTO users \(", source)]
        self.assertEqual(len(sites), 1, "one place inserts a user (a shared helper); a second one must create the workspace too")

    def test_the_legacy_unverified_user_delete_removes_the_workspace_too(self):
        with db.as_service():
            ghost = db.create_user("legacy-ghost@example.invalid")
            db.delete_unverified_user(ghost)
        self.assertEqual(rows("SELECT COUNT(*) FROM users WHERE id = ?", (ghost,)), [(0,)])
        self.assertEqual(rows("SELECT COUNT(*) FROM workspaces WHERE id = ?", (ghost,)), [(0,)])

    def test_deleting_a_user_removes_the_workspace_and_any_memberships(self):
        with db.as_service():
            with db._connect() as conn:
                conn.execute("INSERT INTO workspaces (id, kind, name, state, created_at) VALUES ('w1', 'team', 'x', 'active', 'now')")
                conn.execute("INSERT INTO memberships (workspace_id, user_id, role, state) VALUES ('w1', ?, 'member', 'active')", (self.b,))
            db.delete_user_rows(self.b)
        self.assertEqual(rows("SELECT COUNT(*) FROM workspaces WHERE id = ?", (self.b,)), [(0,)])
        self.assertEqual(rows("SELECT COUNT(*) FROM memberships WHERE user_id = ?", (self.b,)), [(0,)])
        self.assertEqual(rows("SELECT COUNT(*) FROM users WHERE id = ?", (self.b,)), [(0,)])
        self.assertEqual(rows("SELECT COUNT(*) FROM workspaces WHERE id = ?", (self.a,)), [(1,)])     # nobody else's

    def test_deleting_a_user_removes_their_question_requests_and_nobody_elses(self):
        with db.as_service():
            with db._connect() as conn:
                for owner in (self.a, self.b):
                    conn.execute("INSERT INTO question_requests (owner_id, client_key, fingerprint, state, updated_at) VALUES (?, 'k', 'f', 'asked', 1)", (owner,))
            db.delete_user_rows(self.b)
        self.assertEqual(rows("SELECT COUNT(*) FROM question_requests WHERE owner_id = ?", (self.b,)), [(0,)])
        self.assertEqual(rows("SELECT COUNT(*) FROM question_requests WHERE owner_id = ?", (self.a,)), [(1,)])

    def test_a_deploy_with_an_unverified_user_present_still_starts_and_removes_that_user_and_its_workspace(self):
        with db.as_service():
            ghost = db.create_user("ghost@example.invalid")             # never verified, no documents
            with db._connect() as conn:
                conn.execute("INSERT INTO workspaces (id, kind, name, state, created_at) VALUES ('w1', 'team', 'x', 'active', 'now')")
                conn.execute("INSERT INTO memberships (workspace_id, user_id, role, state) VALUES ('w1', ?, 'member', 'invited')", (ghost,))
        db.init_db()                                                     # every deploy runs it, and deletes unverified users
        self.assertEqual(rows("SELECT COUNT(*) FROM users WHERE id = ?", (ghost,)), [(0,)])
        self.assertEqual(rows("SELECT COUNT(*) FROM workspaces WHERE id = ?", (ghost,)), [(0,)])
        self.assertEqual(rows("SELECT COUNT(*) FROM memberships WHERE user_id = ?", (ghost,)), [(0,)])


@needs_server
class TenantColumn(Rls):
    def test_every_content_table_has_a_not_null_tenant_id_with_a_default(self):
        for table in db.TENANT_TABLES:
            with self.subTest(table=table):
                col = rows("SELECT is_nullable, column_default FROM information_schema.columns "
                           "WHERE table_schema = current_schema() AND table_name = ? AND column_name = 'tenant_id'", (table,))
                self.assertEqual(len(col), 1)
                self.assertEqual(col[0][0], "NO")
                self.assertIn("app.tenant_id", col[0][1])

    def test_the_list_is_every_table_the_design_makes_workspace_or_private(self):
        self.assertEqual(set(db.TENANT_TABLES), {
            "documents", "answer_cache", "chat_turns", "annotations", "notes", "user_state", "storage_ledger",
            "storage_reservations", "evidence_files", "extraction_cache", "extraction_charges", "ingest_jobs", "question_requests"})

    def test_a_row_made_through_the_code_gets_its_creators_workspace(self):
        self.assertEqual(rows("SELECT tenant_id FROM documents WHERE id = ?", (self.doc_a,)), [(self.a,)])
        self.assertEqual(rows("SELECT tenant_id FROM documents WHERE id = ?", (self.doc_b,)), [(self.b,)])

    def test_an_insert_that_omits_the_column_like_an_older_build_gets_the_bound_tenant(self):
        with db.as_personal(self.a):
            with db._connect() as conn:
                conn.execute("INSERT INTO user_state (owner_id, key, value, revision, updated_at) VALUES (?, 'k', 'v', 1, 'now')", (self.a,))
        self.assertEqual(rows("SELECT tenant_id FROM user_state WHERE owner_id = ? AND key = 'k'", (self.a,)), [(self.a,)])

    def test_a_row_created_with_no_tenant_bound_gets_its_creators_workspace_not_an_empty_one(self):
        # The service ingesting for a user, a background job, an admin script: service mode, no tenant bound. An empty tenant_id
        # would make the permission service refuse the row's own owner.
        with db.as_service():
            doc = db.create_document(self.a, "made-by-the-service.pdf", pages=1)
        self.assertEqual(rows("SELECT tenant_id FROM documents WHERE id = ?", (doc,)), [(self.a,)])

    def test_a_tenant_that_is_bound_or_given_is_kept_not_replaced_by_the_creator(self):
        with db.as_service(), db._connect() as conn:
            conn.execute("INSERT INTO workspaces (id, kind, name, state, created_at) VALUES ('ws-1', 'team', 'x', 'active', 'now')")
        with db._connect(owner=True) as conn:
            conn.execute("INSERT INTO documents (id, owner_id, filename, ingested_at, tenant_id) VALUES ('given', ?, 'x.pdf', 'now', 'ws-1')", (self.a,))
            conn.execute("SELECT set_config('app.tenant_id', 'ws-1', true)")
            conn.execute("INSERT INTO documents (id, owner_id, filename, ingested_at) VALUES ('bound', ?, 'y.pdf', 'now')", (self.a,))
        self.assertEqual(rows("SELECT id, tenant_id FROM documents WHERE id IN ('given', 'bound') ORDER BY id"), [("bound", "ws-1"), ("given", "ws-1")])

    def test_rows_that_existed_before_the_column_are_filled_from_the_owner_and_a_rerun_changes_nothing(self):
        with db._connect(owner=True) as conn:
            conn.execute("DROP TRIGGER tenant_fill ON documents")                    # the schema as it was before this release:
            conn.execute("ALTER TABLE documents DROP COLUMN tenant_id CASCADE")      # no trigger, no column
        with db._connect(owner=True) as conn:
            conn.execute("INSERT INTO documents (id, owner_id, filename, ingested_at) VALUES ('old', ?, 'old.pdf', 'now')", (self.a,))
        db.init_db()
        db.init_db()
        self.assertEqual(rows("SELECT tenant_id FROM documents WHERE id = 'old'"), [(self.a,)])
        self.assertEqual(rows("SELECT tenant_id FROM documents WHERE id = ?", (self.doc_b,)), [(self.b,)])

    def test_the_creator_column_stays_and_the_chat_turn_check_follows_the_workspace(self):
        for table in ("documents", "chat_turns", "annotations", "notes", "user_state"):
            self.assertEqual(rows("SELECT COUNT(*) FROM information_schema.columns WHERE table_schema = current_schema() "
                                  "AND table_name = ? AND column_name = 'owner_id'", (table,)), [(1,)], table)
        fks = {r[0] for r in rows("SELECT conname FROM pg_constraint WHERE contype = 'f' AND connamespace = current_schema()::regnamespace")}   # this test's schema only
        self.assertIn("chat_turns_document_tenant_fk", fks)       # the chat-turn check follows the workspace (design section 13, item 4)
        self.assertNotIn("chat_turns_document_owner_fk", fks)
        self.assertNotIn("documents_owner_id_fkey", fks)          # the creator column is a plain "created by" (T3.2.6, design 3.2 section 7): a removed member's team documents stay


@needs_server
class NewKeysNextToOldOnes(Rls):
    def indexes(self):
        return {r[0]: r[1] for r in rows("SELECT indexname, indexdef FROM pg_indexes WHERE schemaname = current_schema()")}

    def test_the_tenant_keys_exist_and_the_old_ones_are_still_there(self):
        idx = self.indexes()
        new = {
            "idx_documents_id_tenant": ("UNIQUE", "documents", "(id, tenant_id)"),
            "idx_chat_turns_tenant_conversation": ("", "chat_turns", "(tenant_id, owner_id, conversation_id, created_at)"),
            "idx_notes_tenant_owner_conversation": ("UNIQUE", "notes", "(tenant_id, owner_id, conversation_id)"),
            "idx_annotations_tenant_conversation": ("", "annotations", "(tenant_id, owner_id, conversation_id)"),
            "idx_user_state_tenant_owner_key": ("UNIQUE", "user_state", "(tenant_id, owner_id, key)"),
            "idx_question_requests_tenant_key": ("UNIQUE", "question_requests", "(tenant_id, owner_id, client_key)"),
            "idx_ingest_jobs_tenant_live_key": ("UNIQUE", "ingest_jobs", "(tenant_id, owner_id, client_key)"),
            "idx_extraction_cache_tenant_key": ("UNIQUE", "extraction_cache", "(tenant_id, cache_key)"),
            "idx_storage_ledger_tenant": ("UNIQUE", "storage_ledger", "(tenant_id)"),
            "idx_answer_cache_tenant_owner_key": ("UNIQUE", "answer_cache", "(tenant_id, owner_id, cache_key)"),
        }
        for name, (kind, table, cols) in new.items():
            with self.subTest(index=name):
                self.assertIn(name, idx)
                self.assertIn(cols, idx[name])
                self.assertIn(table, idx[name])
                self.assertEqual("UNIQUE" in idx[name], kind == "UNIQUE")
        for old in ("idx_documents_id_owner", "idx_ingest_jobs_live_key", "idx_chat_turns_conversation", "idx_annotations_conversation"):
            self.assertIn(old, idx, f"{old} is dropped only in the later contract release")


@needs_server
class GatedWrites(Rls):
    """The design's section 2: memberships and workspaces are readable by their own user and written only in service mode."""

    def test_a_request_cannot_enrol_itself_or_edit_a_membership(self):
        with db.as_service():
            with db._connect() as conn:
                conn.execute("INSERT INTO workspaces (id, kind, name, state, created_at) VALUES ('w1', 'team', 'x', 'active', 'now')")
                conn.execute("INSERT INTO memberships (workspace_id, user_id, role, state) VALUES ('w1', ?, 'owner', 'active')", (self.a,))
        with db.as_personal(self.b):                                            # service mode off: a normal request
            with self.assertRaises(Exception):
                with db._connect() as conn:
                    conn.execute("INSERT INTO memberships (workspace_id, user_id, role, state) VALUES ('w1', ?, 'owner', 'active')", (self.b,))
            with self.assertRaises(Exception):
                with db._connect() as conn:
                    conn.execute("INSERT INTO workspaces (id, kind, name, state, created_at) VALUES ('w2', 'team', 'mine', 'active', 'now')")
        with db.as_personal(self.a):
            with db._connect() as conn:
                changed = conn.execute("UPDATE memberships SET state = 'removed' WHERE user_id = ?", (self.a,)).rowcount
                gone = conn.execute("DELETE FROM memberships WHERE user_id = ?", (self.a,)).rowcount
            self.assertEqual((changed, gone), (0, 0))                         # even the owner of the row cannot change it in a request
        self.assertEqual(rows("SELECT COUNT(*) FROM memberships"), [(1,)])

    def test_a_request_sees_only_its_own_workspace_and_membership_rows(self):
        with db.as_service():
            with db._connect() as conn:
                conn.execute("INSERT INTO workspaces (id, kind, name, state, created_at) VALUES ('w1', 'team', 'x', 'active', 'now')")
                conn.execute("INSERT INTO memberships (workspace_id, user_id, role, state) VALUES ('w1', ?, 'member', 'active')", (self.a,))
                conn.execute("INSERT INTO memberships (workspace_id, user_id, role, state) VALUES ('w1', ?, 'owner', 'active')", (self.b,))
        with db.as_personal(self.a), db._connect() as conn:
            self.assertEqual([r[0] for r in conn.execute("SELECT user_id FROM memberships").fetchall()], [self.a])
            self.assertEqual(sorted(r[0] for r in conn.execute("SELECT id FROM workspaces").fetchall()),
                             sorted([self.a, "w1"]))                  # its personal one, and the team it is an active member of
        with db.as_service(), db._connect() as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM memberships").fetchone()[0], 2)

    def test_with_no_tenant_nothing_is_visible(self):
        self.assertEqual(self.ids("SELECT id FROM workspaces"), [])
        self.assertEqual(self.ids("SELECT workspace_id FROM memberships"), [])

    def test_the_new_tables_are_forced_and_classified(self):
        for table in GATED:
            self.assertIn(table, rls.TABLES)
        with db.as_service(), db._connect(owner=True) as conn:
            forced = {r[0] for r in conn.execute("SELECT relname FROM pg_class WHERE relrowsecurity AND relforcerowsecurity "
                                                 "AND relnamespace = current_schema()::regnamespace").fetchall()}
        self.assertTrue(set(GATED) <= forced)


@needs_server
class NoPrivilegeEscalationInFunctions(Rls):
    def test_no_function_in_the_schema_runs_with_its_owners_rights(self):
        """A SECURITY DEFINER function would run as the table owner and could step around the row rules (design section 9)."""
        self.assertEqual(rows("SELECT proname FROM pg_proc WHERE prosecdef AND pronamespace = current_schema()::regnamespace"), [])


class ServiceModeIsEnteredOnlyWhereAllowed(unittest.TestCase):
    """Service mode inside a request is the bypass. Writes to the gated tables happen only in these functions."""
    ALLOWED = {"_insert_user", "delete_user_rows", "delete_unverified_user", "delete_document",
               "catalog_claim", "catalog_finish", "catalog_fail", "catalog_expire", "catalog_ensure", "catalog_move",     # the migration machine's moves
               "entitlement_rows", "assign_plan", "set_override", "clear_override",     # plans and entitlements (T3.2.1)
               "list_plans", "update_plan", "workspace_overrides", "admin_ledger",     # the admin console (T3.2.7): plans, overrides and the ledger are gated tables nobody's request may read; update_plan is the one writer of a plan's values, the others are read-only
               "ledger_reserve", "ledger_mark_paid", "ledger_settle", "ledger_release", "ledger_expire", "ledger_adjust", "ledger_refund",
               "ledger_reserve_azure", "ledger_settle_azure",  # service-only monetary holds and settlement
               "ledger_balance", "ledger_entry", "workspace_state", "workspace_kind", "set_display_name", "workspace_plan_id", "ledger_attempts",
               "ledger_pool_usage",       # aggregate the platform pool and, when supplied, one user's own share
               "credit_block", "ledger_recent_users",  # read-only inputs for the authorized workspace's five-hour allowance
               "ledger_reset_allowance",  # the admin-only audited adjustment of plan allowances or the global pool
               "finish_interrupted_upload",  # the owning upload job finishes its own ledger entry in the same transaction
               "org_uploads_in_progress",  # every member sees an organization's uploads still being read (2026-12-10): named fields of live jobs of one authorized organization only
               "save_upgrade_feedback", "claim_feedback_notice", "finish_feedback_notice",     # the admin email about one Plus-form submission: a gated table, moved only by these (db.py "feedback notices")
               "budget_row", "safety_gate", "azure_spend", "budget_move",     # platform safety (3.3): the one budget row and the one-query read every paid call makes; budget_move is the only writer of platform_budget
               "spend_since",     # the hourly spend alerts: sums over the gated ledger, and the one person who spent most
               "switch_set", "switch_rows",     # the kill switches: switch_set is the only writer of platform_switches
               "key_record", "key_rotation_rows", "alert_mark",     # the key rotation dates (the only writer is key_record), and the claim of an hourly alert (the only writer of alert_marks besides budget_move)
               "create_org", "rename_org", "transition_org", "org_seats",     # personal organizations (Story A): the organization's state and memberships are gated tables, moved only by these
               "membership_join", "_membership_end", "membership_set_role", "org_post_message", "org_add_highlight", "org_delete_highlight", "org_save_note", "org_delete_note", "org_save_reply", "org_create_export", "org_export_move", "org_exports_cancel", "org_exports_due", "org_export_data", "org_touch_upload", "org_keep", "org_warning_candidates", "org_claim_warning", "org_record_warning",
               "resource_uploader", "issue_invitation", "accept_invitation", "revoke_invitation", "decline_invitation", "resend_invitation", "org_invitations", "my_invitations",     # invitations: a gated table
               "record_document_view", "org_library", "my_workspaces", "org_members", "org_name", "orgs_due_for_purge", "purge_org", "purge_owned_orgs",     # the library, last viewed, and the purge (Story A)
               "workspace_summary",     # T3.2.5: a read-only join of one workspace's id, name, kind and plan name for GET /workspace/allowance, after the route authorized the request in that workspace
               "reserve_storage",
               "org_set_icon",       # the owner's choice of organization icon: the only writer of workspaces.org_icon, owner and open organization checked inside
               "org_icon", "org_logo_versions", "invitation_logo_org",     # read-only: the icon after the route authorized a member, the sweep of logo files, and an invitee's own invitation logo
               "org_inactivity_notice",     # read-only: whether the current warning was accepted and its deadline, after the route authorized a member
               "org_keep_citations",     # #66 kept citations: takes the organization lock and checks the actor may post (_lock_org_document) before any read or write; every query is bound to that organization, file and actor
               "org_message_react",     # #72 chat reactions: takes the organization lock and checks the actor may post (_lock_org_document) before any write, and every query is bound to that organization and file
               "workspace_holdings"}  # workspace_holdings (T3.2.6b1): a read-only count of a workspace's documents, pages and live upload jobs; the jobs are private to each member, so the count needs service mode; two numbers come out. reserve_storage (T3.2.6): creates a team's storage row, which no member's own id names; the other storage moves run under the workspace rules. The ledger (T3.2.2); the one state mover, _ledger_move, runs inside their transactions; workspace_state reads workspaces.state (T3.2.4)

    def test_only_the_allow_listed_functions_enter_service_mode_inside_a_transaction(self):
        source = (ROOT / "APP" / "db.py").read_text()
        found = set()
        for match in re.finditer(r"(?<!def )_service_in\(", source):       # calls, not the definition
            found.add(re.findall(r"^def (\w+)\(", source[:match.start()], re.M)[-1])
        self.assertEqual(found, self.ALLOWED)

    def test_only_the_named_lookups_run_a_whole_query_in_service_mode_inside_db_py(self):
        # The permission service has to ask whose a guessed id is, and what a user is in a workspace, across workspaces; and the
        # denial log is written in service mode. These three and nothing else in db.py (the background workers do it elsewhere).
        source = (ROOT / "APP" / "db.py").read_text()
        found = {re.findall(r"^def (\w+)\(", source[:m.start()], re.M)[-1] for m in re.finditer(r"with as_service\(\)", source)}
        self.assertEqual(found, {"resource_tenant", "membership_info", "record_denial"})

    def test_no_other_module_writes_the_gated_tables(self):
        for path in (ROOT / "APP").rglob("*.py"):
            if path.name == "db.py":
                continue
            text = path.read_text()
            self.assertNotRegex(text, r"(INSERT INTO|UPDATE|DELETE FROM)\s+(workspaces|memberships|plans|entitlements|workspace_plans|model_rates|ledger_entries|platform_budget|platform_switches|key_rotations|alert_marks|org_invitations|document_views|org_messages|org_highlights|org_note_revisions)\b", str(path))


if __name__ == "__main__":
    unittest.main()
