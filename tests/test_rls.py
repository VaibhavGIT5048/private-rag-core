"""Row-level security (T1.1.3): the API's database role can only see and write the rows of the tenant the
server set for this transaction (from the verified login). Each user is their own tenant today; the policies
read the owner column. Runs against a real PostgreSQL: set CITELY_TEST_PG_URL."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from APP import db, rls

URL = os.getenv("CITELY_TEST_PG_URL")
needs_server = unittest.skipUnless(URL, "set CITELY_TEST_PG_URL to run the PostgreSQL tests")


def small_limits(case, five_hours=400, week=800, pool=1000):
    """Tests of how limits are counted use small round numbers (the Free plan before 2026-12-01: 400 points per five hours, 800 a
    week, a 1,000-point shared pool with 500 for one person), so a handful of questions fills them. The real plan values have their
    own test (tests/test_free_limits.py). Call after the database is set up."""
    import json
    from APP.accounts import allowance
    with db._connect(owner=True) as conn:
        for plan in ("free", "organization"):
            for key, value in (("credits_per_day", five_hours), ("credits_per_week", week)):
                conn.execute("UPDATE entitlements SET value = ? WHERE scope_kind = 'plan' AND scope_id = ? AND key = ?",
                             (json.dumps(value), plan, key))
    p = patch.dict(allowance.SITE_DAILY_LIMITS, {"question": pool})
    p.start()
    case.addCleanup(p.stop)


class Rls(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        env = {"DATABASE_URL": URL, "CITELY_PG_SCHEMA_PER_DB_PATH": "1", "CITELY_PG_SET_ROLE": rls.ROLE,
               "JWT_SECRET_KEY": "citely-tests-only-signing-key-never-for-deployment"}
        for p in (patch.object(db, "DB_PATH", Path(temp.name) / "rls.db"), patch.dict(os.environ, env)):
            p.start()
            self.addCleanup(p.stop)
        token = db._service.set(False)                   # strict, whatever the suite's default is
        self.addCleanup(db._service.reset, token)
        db.init_db()
        with db.as_service():
            self.a = db.create_user("a@example.invalid", email_verified=True)
            self.b = db.create_user("b@example.invalid", email_verified=True)
        with db.as_personal(self.a):
            self.doc_a = db.create_document(self.a, "A-secret.pdf", pages=1)
        with db.as_personal(self.b):
            self.doc_b = db.create_document(self.b, "B-secret.pdf", pages=1)

    def ids(self, sql="SELECT id FROM documents"):
        with db._connect() as conn:
            return sorted(r[0] for r in conn.execute(sql).fetchall())


@needs_server
class Policies(Rls):
    def test_the_role_cannot_bypass_and_every_protected_table_is_forced(self):
        with db.as_service(), db._connect(owner=True) as conn:
            role = conn.execute("SELECT rolsuper, rolbypassrls, rolcreaterole FROM pg_roles WHERE rolname = ?", (rls.ROLE,)).fetchone()
            self.assertEqual(tuple(role), (False, False, False))
            forced = {r[0] for r in conn.execute("SELECT relname FROM pg_class WHERE relrowsecurity AND relforcerowsecurity AND relnamespace = current_schema()::regnamespace")}
            self.assertEqual(forced, set(rls.TABLES))

    def test_every_table_that_names_an_owner_is_protected_or_listed_as_identity(self):
        with db.as_service(), db._connect(owner=True) as conn:
            owned = {r[0] for r in conn.execute("""SELECT DISTINCT table_name FROM information_schema.columns
                WHERE table_schema = current_schema() AND column_name IN ('owner_id', 'user_id')""")}
        self.assertEqual(sorted(owned - set(rls.TABLES) - rls.IDENTITY), [], "protect it in APP/rls.py, or list it there with the reason")


# EVERY table in the schema and its class, written out by hand. The test above only sees tables that have an owner_id or user_id
# column, so a table such as `plans` (no owner at all) would otherwise ship with no policy and pass. Adding a table means adding
# a line here, and the line says how the table is protected. "app" means no row-level policy: only the server's own checks guard it
# (global settings, counters and the login table, none of which holds one workspace's content).
EVERY_TABLE = {
    **{t: "workspace" for t in ("documents", "evidence_files", "extraction_cache", "extraction_charges", "storage_ledger",
                                "storage_reservations", "catalog_spaces", "catalog_folders", "catalog_collections",
                                "catalog_collection_documents", "catalog_placements")},
    **{t: "private" for t in ("answer_cache", "chat_turns", "annotations", "notes", "user_state", "ingest_jobs", "question_requests")},
    **{t: "account" for t in ("usage_totals", "usage_account_daily", "person_profile")},
    **{t: "child" for t in ("note_revisions", "evidence_inventoried", "evidence_regions", "evidence_records", "evidence_jobs")},
    **{t: "gated" for t in ("workspaces", "memberships", "denials", "catalog_migration",
                            "plans", "entitlements", "workspace_plans", "model_rates", "ledger_entries", "feedback_notices",
                            "platform_budget", "platform_switches", "key_rotations", "alert_marks", "org_invitations", "document_views", "org_message_reactions", "org_messages", "org_highlights", "org_note_revisions", "org_exports", "org_warning_outbox")},
    **{t: "identity" for t in ("auth_identities", "otp_codes", "password_reset_tokens", "email_links", "trusted_browsers",
                               "revoked_sessions", "events")},
    **{t: "app" for t in ("users", "access_approvals", "api_requests_daily", "app_settings", "demo_requests", "sample_documents",
                          "usage_daily", "embedding_budget_daily")},
}


@needs_server
class EveryTableIsClassified(Rls):
    def test_every_table_in_the_schema_has_an_explicit_class_and_the_class_matches_apps_rls(self):
        with db.as_service(), db._connect(owner=True) as conn:
            actual = {r[0] for r in conn.execute("SELECT table_name FROM information_schema.tables WHERE table_schema = current_schema()")}
        self.assertEqual(sorted(actual - set(EVERY_TABLE)), [], "a new table: add it to EVERY_TABLE and protect it in APP/rls.py")
        self.assertEqual(sorted(set(EVERY_TABLE) - actual), [], "a listed table that does not exist")
        in_rls = {"workspace": set(rls.WORKSPACE), "private": set(rls.PRIVATE), "account": set(rls.ACCOUNT), "child": set(rls.CHILD),
                  "gated": set(rls.GATED), "identity": set(rls.IDENTITY), "app": set()}
        for table, kind in EVERY_TABLE.items():
            with self.subTest(table=table):
                self.assertIn(kind, in_rls)
                if kind != "app":
                    self.assertIn(table, in_rls[kind])
                else:
                    self.assertNotIn(table, rls.TABLES)
                    self.assertNotIn(table, rls.IDENTITY)


@needs_server
class OrganizationChatPolicies(Rls):
    def setUp(self):
        super().setUp()
        with db.as_service():
            self.org = db.create_org(self.a, "Study Group")
            db.membership_join(self.org, self.b, "reader", actor=self.a)
        with db.as_tenant(self.org, self.a):
            self.document = db.create_document(self.a, "Shared.pdf", pages=1, tenant_id=self.org)

    def insert(self, document=None):
        with db._connect() as conn:
            conn.execute(
                "INSERT INTO org_messages (id, tenant_id, document_id, author_id, client_message_id, body, seq) "
                "VALUES (?, ?, ?, ?, ?, ?, 1)",
                ("message-id", self.org, document or self.document, self.a, "client-id", "A shared message"),
            )

    def test_chat_requires_a_current_editor_or_owner_bound_to_the_organization(self):
        with db.as_service():
            self.insert()
        with db.as_personal(self.b):
            self.assertEqual(self.ids("SELECT id FROM org_messages"), [])
        with db.as_tenant(self.org, self.b):
            self.assertEqual(self.ids("SELECT id FROM org_messages"), [])
        with db.as_service():
            db.membership_set_role(self.org, self.b, "editor", actor=self.a)
        with db.as_tenant(self.org, self.b):
            self.assertEqual(self.ids("SELECT id FROM org_messages"), ["message-id"])
        with db.as_service():
            db.membership_remove(self.org, self.b, actor=self.a)
        with db.as_tenant(self.org, self.b):
            self.assertEqual(self.ids("SELECT id FROM org_messages"), [])

    def test_member_cannot_write_without_the_application_service(self):
        import psycopg
        with db.as_tenant(self.org, self.a), self.assertRaises(psycopg.errors.InsufficientPrivilege):
            self.insert()

    def test_service_cannot_attach_another_tenants_document(self):
        import psycopg
        with db.as_service(), self.assertRaises(psycopg.errors.ForeignKeyViolation):
            self.insert(self.doc_b)

    def test_organization_purge_removes_chat(self):
        with db.as_service():
            self.insert()
            db.transition_org(self.org, "close", actor=self.a)
            self.assertTrue(db.purge_org(self.org, lambda _doc: None))
            self.assertEqual(self.ids("SELECT id FROM org_messages"), [])


@needs_server
class TwoTenants(Rls):
    def test_each_tenant_sees_only_its_own_rows_even_without_a_where_clause(self):
        with db.as_personal(self.a):
            self.assertEqual(self.ids(), [self.doc_a])
        with db.as_personal(self.b):
            self.assertEqual(self.ids(), [self.doc_b])

    def test_another_tenants_id_is_invisible_by_any_route_to_the_row(self):
        with db.as_personal(self.b):
            self.assertEqual(self.ids(f"SELECT id FROM documents WHERE id = '{self.doc_a}'"), [])
            self.assertIsNone(db.get_document(self.doc_a, self.b))
            self.assertIsNone(db.get_document(self.doc_a, self.a))        # even asking as the owner, from B's session
            self.assertEqual(self.ids("SELECT d.id FROM documents d JOIN users u ON u.id = d.owner_id"), [self.doc_b])

    def test_child_tables_follow_their_parent(self):
        with db.as_personal(self.a):
            db.create_annotation(self.a, workspace_id="w", conversation_id="c", document_id=self.doc_a, kind="citation", page_number=1, quote="q")
        with db.as_personal(self.b):
            self.assertEqual(self.ids("SELECT id FROM annotations"), [])
        with db.as_personal(self.a):
            self.assertEqual(len(self.ids("SELECT id FROM annotations")), 1)

    def test_a_tenant_cannot_write_rows_for_another(self):
        with db.as_personal(self.b), self.assertRaises(Exception):
            db.create_document(self.a, "planted.pdf", pages=1)

    def test_a_tenant_cannot_update_or_delete_anothers_rows(self):
        with db.as_personal(self.b), db._connect() as conn:
            self.assertEqual(conn.execute("UPDATE documents SET filename = 'x' WHERE id = ?", (self.doc_a,)).rowcount, 0)
            self.assertEqual(conn.execute("DELETE FROM documents WHERE id = ?", (self.doc_a,)).rowcount, 0)
        with db.as_service():
            self.assertEqual(self.ids(), sorted([self.doc_a, self.doc_b]))

    def test_with_no_tenant_set_nothing_is_visible_and_nothing_can_be_written(self):
        self.assertEqual(self.ids(), [])
        with self.assertRaises(Exception):
            db.create_document(self.a, "x.pdf", pages=1)

    def test_service_mode_sees_every_tenant_for_admin_and_background_work(self):
        with db.as_service():
            self.assertEqual(self.ids(), sorted([self.doc_a, self.doc_b]))

    def test_the_tenant_comes_back_to_nothing_when_the_block_ends(self):
        with db.as_personal(self.a):
            pass
        self.assertEqual(self.ids(), [])

    def test_the_limited_role_cannot_switch_rls_off_or_become_someone_else(self):
        for sql in ("ALTER TABLE documents DISABLE ROW LEVEL SECURITY", "DROP POLICY tenant ON documents",
                    "CREATE ROLE intruder", "ALTER ROLE citely_app BYPASSRLS"):
            with self.subTest(sql), self.assertRaises(Exception):
                with db.as_personal(self.a), db._connect() as conn:
                    conn.execute(sql)

    def test_a_real_login_as_the_role_is_confined(self):
        """In production the API logs in as the role itself (the tests above borrow it from a superuser)."""
        import psycopg
        with db.as_service(), db._connect(owner=True) as conn:
            conn.execute(f"ALTER ROLE {rls.ROLE} LOGIN PASSWORD 'rls-test-only'")
            schema = conn.execute("SELECT current_schema()").fetchone()[0]
        self.addCleanup(self._nologin)
        base = psycopg.conninfo.conninfo_to_dict(URL)
        with psycopg.connect(**{**base, "user": rls.ROLE, "password": "rls-test-only", "options": f"-c search_path={schema}"}) as raw:
            self.assertEqual(raw.execute("SELECT count(*) FROM documents").fetchone()[0], 0)       # no tenant: nothing
            for sql in ("SET ROLE postgres", "ALTER TABLE documents DISABLE ROW LEVEL SECURITY", "CREATE TABLE t (x int)"):
                with self.subTest(sql), self.assertRaises(psycopg.Error):
                    raw.execute(sql)
                raw.rollback()

    def _nologin(self):
        with db.as_service(), db._connect(owner=True) as conn:
            conn.execute(f"ALTER ROLE {rls.ROLE} NOLOGIN")


@needs_server
class OverHttp(Rls):
    def setUp(self):
        super().setUp()
        from fastapi.testclient import TestClient
        from APP import auth
        from APP.main import PRIVACY_POLICY_VERSION, app
        for uid in (self.a, self.b):                           # both use the workspace: policy accepted
            db.record_privacy_policy_acceptance(uid, PRIVACY_POLICY_VERSION)
        app.state.rag_service = type("S", (), {"list_documents": lambda s, o: [], "get_document_pages": lambda s, d, o: []})()
        self.client = TestClient(app)
        self.headers = lambda uid: {"Authorization": "Bearer " + auth.create_access_token(uid, db.get_user_by_id(uid)["token_version"])}

    def test_the_owner_reaches_their_document_and_another_user_gets_404_by_direct_url(self):
        theirs = self.client.delete(f"/documents/{self.doc_a}/history", headers=self.headers(self.b))
        mine = self.client.delete(f"/documents/{self.doc_a}/history", headers=self.headers(self.a))
        self.assertEqual(theirs.status_code, 404)
        self.assertEqual(mine.status_code, 200, mine.text)

    def test_the_login_binds_the_tenant_so_a_forgotten_owner_check_still_returns_nothing(self):
        from fastapi import Depends
        from APP.auth.service import get_current_user
        from APP.main import app
        seen = {}

        @app.get("/__rls_probe")
        def probe(current_user=Depends(get_current_user)):
            seen["rows"] = self.ids("SELECT id FROM documents")           # no owner filter at all
            return {}
        # The probe is added to the shared app: take it away again, or the route-coverage test run later in the same process
        # finds an undeclared route.
        self.addCleanup(lambda: app.router.routes.remove(next(r for r in app.router.routes if getattr(r, "path", "") == "/__rls_probe")))
        self.assertEqual(self.client.get("/__rls_probe", headers=self.headers(self.a)).status_code, 200)
        self.assertEqual(seen["rows"], [self.doc_a])
        self.assertEqual(self.client.get("/__rls_probe", headers=self.headers(self.b)).status_code, 200)
        self.assertEqual(seen["rows"], [self.doc_b])


if __name__ == "__main__":
    unittest.main()


@needs_server
class ChatTurnsStayWithTheirDocumentsOwner(Rls):
    """A chat turn names a document and an owner. The database itself refuses a pair that
    does not match a document, so a turn can never be saved against someone else's document
    (which would also stop its real owner deleting it)."""

    def test_a_turn_for_another_owners_document_is_refused_by_the_database(self):
        with db.as_personal(self.b), self.assertRaises(Exception) as caught:
            db.create_chat_turn(self.doc_a, self.b, "q", "a", "[]")
        self.assertIn("foreign key", str(caught.exception).lower())

    def test_a_turn_for_ones_own_document_is_saved(self):
        with db.as_personal(self.a):
            self.assertTrue(db.create_chat_turn(self.doc_a, self.a, "q", "a", "[]"))

    def test_the_constraint_survives_a_second_startup(self):
        db.init_db()                                   # migrations run on every start
        with db.as_service(), db._connect(owner=True) as conn:
            found = conn.execute("SELECT COUNT(*) FROM pg_constraint WHERE conname = 'chat_turns_document_tenant_fk' AND conrelid = 'chat_turns'::regclass").fetchone()[0]
            old = conn.execute("SELECT COUNT(*) FROM pg_constraint WHERE conname = 'chat_turns_document_owner_fk' AND conrelid = 'chat_turns'::regclass").fetchone()[0]
        self.assertEqual((found, old), (1, 0), "the check follows the workspace now, and the old creator-only one stays dropped")
