"""Epic 03, story 3.2, T3.2.1 (docs/EPIC3-3.2-PLAN.md, section 5): plans and entitlements as data.

What a workspace is allowed is a row in the database, resolved fresh on every call by APP/accounts/entitlements.py:
the workspace's own override, else its plan's value, else the registry default. Nothing enforces these yet (that is
T3.2.7), so nothing a user sees changes. The PostgreSQL tests need CITELY_TEST_PG_URL."""
import json
import os
import re
import unittest
from pathlib import Path
from unittest.mock import patch

from APP import db
from APP.accounts import entitlements, usage
from tests.test_rls import Rls, needs_server

ROOT = Path(__file__).resolve().parent.parent

# The owner's "Case A" numbers (docs/EPIC3-3.2-PLAN.md, section 3), written out independently of the code under test.
CASE_A = {
    # Updated 2026-11-21 (plan section 9): questions are a daily and a weekly meter in credit points (100 = one average question),
    # Free has no per-day upload limit (the held cap of 10 is the limit), Free storage is 100 MB.
    "free": {"uploads": 10, "pages_held": 300, "max_upload_mb": 10, "max_pages_per_document": 30,
             "questions_per_document": 10, "questions_per_hour": 20, "storage_mb": 100,
             "members": 1, "max_concurrent_ai": 1, "credits_per_day": 4000, "credits_per_week": 10_000},
    "plus": {"uploads": 50, "pages_held": 3000, "max_upload_mb": 25, "max_pages_per_document": 100,
             "questions_per_document": 50, "questions_per_hour": 60, "uploads_per_day": 10, "storage_mb": 1024,
             "members": 1, "max_concurrent_ai": 2, "credits_per_day": 1000, "credits_per_week": 3500},
    "team": {"uploads": 100, "pages_held": 5000, "max_upload_mb": 25, "max_pages_per_document": 100,
             "questions_per_document": 50, "questions_per_hour": 60, "uploads_per_day": 20, "storage_mb": 2048,
             "members": 5, "max_concurrent_ai": 2, "credits_per_day": 2000, "credits_per_week": 7000},
}


def rows(sql, params=()):
    with db._connect(owner=True) as conn:
        return [tuple(r) for r in conn.execute(sql, params).fetchall()]


def events():
    return rows("SELECT type, user_id, detail FROM events WHERE type LIKE 'plan.%' OR type LIKE 'entitlement.%' ORDER BY id")


class TheRegistry(unittest.TestCase):
    def test_every_key_the_story_names_is_in_the_registry_and_nothing_else(self):
        self.assertEqual(set(entitlements.KEYS), {
            "uploads", "pages_held", "questions_per_document", "questions_per_hour",
            "uploads_per_day", "max_upload_mb", "max_pages_per_document", "storage_mb", "members", "features",
            "max_concurrent_ai", "credits_per_day", "credits_per_week", "models_allowed"})

    def test_an_unknown_key_is_refused(self):
        with self.assertRaises(entitlements.EntitlementError):
            entitlements.validate("ponies", 3)

    def test_out_of_range_and_wrongly_typed_values_are_refused(self):
        for key, value in (("uploads", -1), ("uploads", entitlements.KEYS["uploads"].max + 1), ("uploads", 1.5), ("uploads", "3"),
                           ("uploads", True), ("uploads", None), ("max_upload_mb", 0), ("members", 0), ("credits_per_day", -1),
                           ("credits_per_week", "800"), ("features", "evidence_ocr"), ("features", [1]), ("features", [""]),
                           ("features", ["x"] * 65), ("models_allowed", {"a": 1})):
            with self.subTest(key=key, value=value), self.assertRaises(entitlements.EntitlementError):
                entitlements.validate(key, value)

    def test_the_edges_of_the_range_and_good_values_are_accepted(self):
        spec = entitlements.KEYS["uploads"]
        self.assertEqual(entitlements.validate("uploads", spec.min), spec.min)
        self.assertEqual(entitlements.validate("uploads", spec.max), spec.max)
        self.assertEqual(entitlements.validate("credits_per_week", 3500), 3500)
        self.assertEqual(entitlements.validate("features", ["team_workspace"]), ["team_workspace"])

    def test_every_default_is_itself_valid(self):
        for key, spec in entitlements.KEYS.items():
            with self.subTest(key=key):
                self.assertEqual(entitlements.validate(key, spec.default), spec.default)

    def test_the_defaults_equal_the_limits_in_force_today(self):
        with patch.dict(os.environ, clear=False):
            for name in [n for n in os.environ if n.startswith("QUOTA_")]:
                os.environ.pop(name)
            today = usage.defaults()
        default = {k: s.default for k, s in entitlements.KEYS.items()}
        self.assertEqual(default["uploads"], today["uploads"])
        self.assertEqual(default["max_upload_mb"], today["max_upload_mb"])
        self.assertEqual(default["max_pages_per_document"], today["max_pages"])
        from APP.rag import originals
        self.assertEqual(default["storage_mb"] * 1024 * 1024, originals.ORIGINALS_MAX_BYTES_PER_OWNER)

    def test_every_seed_value_is_valid_under_the_registry(self):
        for plan_id, _name, _order, _visible, values in entitlements.PLANS:
            for key, value in values.items():
                with self.subTest(plan=plan_id, key=key):
                    self.assertEqual(entitlements.validate(key, value), value)

    def test_the_module_holds_no_sql_the_database_functions_do_the_writing(self):
        source = (ROOT / "APP" / "accounts" / "entitlements.py").read_text()
        self.assertNotRegex(source, r"(INSERT INTO|UPDATE|DELETE FROM)\s+(plans|entitlements|workspace_plans|model_rates)\b")


@needs_server
class TheTables(Rls):
    def test_the_four_tables_exist_are_forced_and_classified_gated(self):
        from APP import rls
        for table in ("plans", "entitlements", "workspace_plans", "model_rates"):
            self.assertIn(table, rls.GATED)
            self.assertEqual(rls.GATED[table], "false", "no request reads these: a named service-mode function does")
        forced = rows("SELECT relname FROM pg_class WHERE relrowsecurity AND relforcerowsecurity AND relnamespace = current_schema()::regnamespace")
        self.assertTrue({"plans", "entitlements", "workspace_plans", "model_rates"} <= {r[0] for r in forced})

    def test_a_normal_request_can_neither_read_nor_write_them(self):
        with db.as_service(), db._connect() as conn:
            conn.execute("INSERT INTO model_rates (model, basis, units, micro_usd, active_from) VALUES ('m', 'per_call', 1, 1, 'now')")
            conn.execute("INSERT INTO entitlements (scope_kind, scope_id, key, value, reason, set_by, set_at) "
                         "VALUES ('workspace', ?, 'uploads', '7', 'because', 'admin', 'now')", (self.b,))
        for table in ("plans", "entitlements", "workspace_plans", "model_rates"):
            with self.subTest(table=table), db.as_personal(self.a), db._connect() as conn:
                self.assertEqual(conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0], 0)
        with db.as_personal(self.a):
            for sql, args in (
                ("INSERT INTO entitlements (scope_kind, scope_id, key, value, reason, set_by, set_at) "
                 "VALUES ('workspace', ?, 'uploads', '9999', 'self', 'me', 'now')", (self.a,)),
                ("INSERT INTO workspace_plans (workspace_id, plan_id, changed_at, changed_by) VALUES ('x', 'internal', 'now', 'me')", ()),
                ("INSERT INTO plans (id, name, sort_order, visible) VALUES ('mine', 'Mine', 1, true)", ()),
                ("INSERT INTO model_rates (model, basis, units, micro_usd, active_from) VALUES ('m2', 'per_call', 0, 0, 'now')", ()),
            ):
                with self.subTest(sql=sql[:40]), self.assertRaises(Exception):
                    with db._connect() as conn:
                        conn.execute(sql, args)
            with db._connect() as conn:                      # and rows that exist cannot be changed or removed
                self.assertEqual(conn.execute("UPDATE workspace_plans SET plan_id = 'internal' WHERE workspace_id = ?", (self.a,)).rowcount, 0)
                self.assertEqual(conn.execute("UPDATE entitlements SET value = '1' WHERE scope_id = ?", (self.b,)).rowcount, 0)
                self.assertEqual(conn.execute("DELETE FROM entitlements WHERE scope_id = ?", (self.b,)).rowcount, 0)
                self.assertEqual(conn.execute("DELETE FROM plans WHERE id = 'free'").rowcount, 0)
        self.assertEqual(rows("SELECT plan_id FROM workspace_plans WHERE workspace_id = ?", (self.a,)), [("free",)])
        self.assertEqual(rows("SELECT value FROM entitlements WHERE scope_id = ?", (self.b,)), [("7",)])

    def test_the_tables_refuse_nonsense_by_themselves(self):
        with db.as_service():
            for sql in ("INSERT INTO entitlements (scope_kind, scope_id, key, value, reason, set_by, set_at) VALUES ('galaxy', 'x', 'uploads', '1', 'r', 'b', 'now')",
                        "INSERT INTO workspace_plans (workspace_id, plan_id, changed_at, changed_by) VALUES ('no-such-workspace', 'free', 'now', 'b')",
                        f"INSERT INTO workspace_plans (workspace_id, plan_id, changed_at, changed_by) VALUES ('{self.a}', 'no-such-plan', 'now', 'b') "
                        "ON CONFLICT (workspace_id) DO UPDATE SET plan_id = EXCLUDED.plan_id",
                        "INSERT INTO model_rates (model, basis, units, micro_usd, active_from) VALUES ('m', 'per_vibe', 1, 1, 'now')"):
                with self.subTest(sql=sql[:60]), self.assertRaises(Exception):
                    with db._connect() as conn:
                        conn.execute(sql)


@needs_server
class TheSeeds(Rls):
    def test_each_plan_reads_back_with_the_case_a_numbers(self):
        for plan_id, expected in CASE_A.items():
            got = {k: json.loads(v) for k, v in rows("SELECT key, value FROM entitlements WHERE scope_kind = 'plan' AND scope_id = ?", (plan_id,))}
            with self.subTest(plan=plan_id):
                self.assertEqual(got, expected)

    def test_the_plans_and_their_order_and_visibility(self):
        self.assertEqual(rows("SELECT id, name, visible FROM plans ORDER BY sort_order"),
                         [("free", "Free", True), ("plus", "Plus", True), ("organization", "Organization", False), ("team", "Team", True),
                          ("internal", "Internal", False)])

    def test_internal_has_no_limits_the_registry_maximum_of_every_number(self):
        got = {k: json.loads(v) for k, v in rows("SELECT key, value FROM entitlements WHERE scope_kind = 'plan' AND scope_id = 'internal'")}
        for key, spec in entitlements.KEYS.items():
            if spec.type == "int":
                self.assertEqual(got[key], spec.max, key)

    def test_a_restart_does_not_overwrite_an_edited_plan_value_or_add_rows(self):
        with db.as_service(), db._connect() as conn:
            conn.execute("UPDATE entitlements SET value = '99' WHERE scope_kind = 'plan' AND scope_id = 'free' AND key = 'uploads'")
            conn.execute("UPDATE plans SET name = 'Gratis' WHERE id = 'free'")
        before = rows("SELECT COUNT(*) FROM entitlements")[0][0]
        db.init_db()
        db.init_db()
        self.assertEqual(rows("SELECT value FROM entitlements WHERE scope_kind = 'plan' AND scope_id = 'free' AND key = 'uploads'"), [("99",)])
        self.assertEqual(rows("SELECT name FROM plans WHERE id = 'free'"), [("Gratis",)])
        self.assertEqual(rows("SELECT COUNT(*) FROM entitlements")[0][0], before)


@needs_server
class Effective(Rls):
    def test_a_new_personal_workspace_resolves_to_the_free_plan(self):
        eff = entitlements.effective(self.a)
        for key, value in CASE_A["free"].items():
            self.assertEqual(eff[key], value, key)
        self.assertEqual(eff["features"], [])                      # a key the plan does not set falls back to the registry default

    def test_every_registry_key_is_always_present(self):
        self.assertEqual(set(entitlements.effective(self.a)), set(entitlements.KEYS))
        self.assertEqual(set(entitlements.effective("no-such-workspace")), set(entitlements.KEYS))      # no plan row: the defaults

    def test_a_workspace_with_no_plan_row_gets_the_registry_defaults_not_a_plan(self):
        with db._connect(owner=True) as conn:
            conn.execute("DELETE FROM workspace_plans WHERE workspace_id = ?", (self.a,))
        self.assertEqual(entitlements.effective(self.a)["uploads"], entitlements.KEYS["uploads"].default)

    def test_a_plan_change_is_visible_on_the_very_next_call_with_everything_warm(self):
        for _ in range(3):
            self.assertEqual(entitlements.effective(self.a)["uploads"], 10)       # warm every cache there might be
        db.assign_plan(self.a, "plus", by="admin-1", reason="paid")
        self.assertEqual(entitlements.effective(self.a)["uploads"], 50)
        self.assertEqual(entitlements.effective(self.a)["credits_per_week"], 3500)
        self.assertEqual(entitlements.effective(self.b)["uploads"], 10)           # nobody else moved

    def test_an_edit_to_a_plan_value_is_visible_on_the_very_next_call_too(self):
        self.assertEqual(entitlements.effective(self.a)["uploads"], 10)
        with db.as_service(), db._connect() as conn:
            conn.execute("UPDATE entitlements SET value = '12' WHERE scope_kind = 'plan' AND scope_id = 'free' AND key = 'uploads'")
        self.assertEqual(entitlements.effective(self.a)["uploads"], 12)

    def test_an_override_beats_the_plan_and_clearing_it_restores_the_plan_value(self):
        self.assertEqual(entitlements.effective(self.a)["uploads"], 10)
        db.set_override(self.a, "uploads", 25, by="admin-1", reason="pilot")
        self.assertEqual(entitlements.effective(self.a)["uploads"], 25)
        self.assertEqual(entitlements.effective(self.a)["pages_held"], 300)       # only that key moved
        db.assign_plan(self.a, "plus", by="admin-1", reason="paid")
        self.assertEqual(entitlements.effective(self.a)["uploads"], 25)           # still the override over the new plan
        self.assertTrue(db.clear_override(self.a, "uploads", by="admin-1", reason="done"))
        self.assertEqual(entitlements.effective(self.a)["uploads"], 50)

    def test_an_override_can_set_a_key_the_plan_does_not_have(self):
        db.set_override(self.a, "features", ["team_workspace"], by="admin-1", reason="trial")
        self.assertEqual(entitlements.effective(self.a)["features"], ["team_workspace"])
        db.set_override(self.a, "features", ["evidence_ocr"], by="admin-1", reason="trial 2")      # replace, one row per key
        self.assertEqual(entitlements.effective(self.a)["features"], ["evidence_ocr"])
        self.assertEqual(rows("SELECT COUNT(*) FROM entitlements WHERE scope_kind = 'workspace' AND scope_id = ?", (self.a,)), [(1,)])

    def test_an_override_on_one_workspace_never_reaches_another(self):
        db.set_override(self.a, "uploads", 25, by="admin-1", reason="pilot")
        self.assertEqual(entitlements.effective(self.b)["uploads"], 10)


@needs_server
class Refusals(Rls):
    def nothing_changed(self, events_before, overrides_before):
        self.assertEqual(events(), events_before)
        self.assertEqual(rows("SELECT COUNT(*) FROM entitlements WHERE scope_kind = 'workspace'")[0][0], overrides_before)

    def test_an_unknown_key_or_bad_value_is_refused_and_nothing_is_written(self):
        before = events()
        for key, value in (("ponies", 1), ("uploads", -5), ("uploads", entitlements.KEYS["uploads"].max + 1), ("credits_per_day", -1)):
            with self.subTest(key=key, value=value), self.assertRaises(entitlements.EntitlementError):
                db.set_override(self.a, key, value, by="admin-1", reason="x")
        self.nothing_changed(before, 0)

    def test_an_unknown_workspace_or_plan_is_refused_and_nothing_is_written(self):
        before = events()
        with self.assertRaises(entitlements.EntitlementError):
            db.assign_plan("no-such-workspace", "plus", by="admin-1", reason="x")
        with self.assertRaises(entitlements.EntitlementError):
            db.assign_plan(self.a, "no-such-plan", by="admin-1", reason="x")
        with self.assertRaises(entitlements.EntitlementError):
            db.set_override("no-such-workspace", "uploads", 5, by="admin-1", reason="x")
        with self.assertRaises(entitlements.EntitlementError):
            db.clear_override("no-such-workspace", "uploads", by="admin-1", reason="x")
        self.nothing_changed(before, 0)
        self.assertEqual(rows("SELECT plan_id FROM workspace_plans WHERE workspace_id = ?", (self.a,)), [("free",)])
        self.assertEqual(rows("SELECT COUNT(*) FROM workspace_plans WHERE workspace_id = 'no-such-workspace'"), [(0,)])

    def test_a_missing_actor_or_reason_is_refused(self):
        for by, reason in (("", "r"), ("admin-1", ""), ("admin-1", "   "), (None, "r"), ("admin-1", "x" * 501)):
            with self.subTest(by=by, reason=reason), self.assertRaises(entitlements.EntitlementError):
                db.assign_plan(self.a, "plus", by=by, reason=reason)
        self.assertEqual(events(), [])

    def test_an_unknown_key_cannot_be_cleared_either(self):
        with self.assertRaises(entitlements.EntitlementError):
            db.clear_override(self.a, "ponies", by="admin-1", reason="x")


@needs_server
class Audit(Rls):
    def test_assign_writes_exactly_one_event_naming_the_change(self):
        db.assign_plan(self.a, "plus", by="admin-1", reason="paid in full")
        self.assertEqual(len(events()), 1)
        kind, user_id, detail = events()[0]
        self.assertEqual((kind, user_id), ("plan.changed", self.a))             # a personal workspace's id is its user's
        self.assertEqual(json.loads(detail), {"workspace_id": self.a, "from": "free", "to": "plus", "by": "admin-1", "reason": "paid in full"})

    def test_set_and_clear_write_exactly_one_event_each(self):
        db.set_override(self.a, "uploads", 25, by="admin-1", reason="pilot")
        db.clear_override(self.a, "uploads", by="admin-1", reason="done")
        got = events()
        self.assertEqual([e[0] for e in got], ["entitlement.override_set", "entitlement.override_cleared"])
        self.assertEqual(json.loads(got[0][2]), {"workspace_id": self.a, "key": "uploads", "from": None, "to": 25, "by": "admin-1", "reason": "pilot"})
        self.assertEqual(json.loads(got[1][2]), {"workspace_id": self.a, "key": "uploads", "from": 25, "to": None, "by": "admin-1", "reason": "done"})

    def test_clearing_an_override_that_is_not_there_does_nothing_and_writes_no_event(self):
        self.assertFalse(db.clear_override(self.a, "uploads", by="admin-1", reason="again"))
        self.assertEqual(events(), [])

    def test_a_team_workspace_event_has_no_user(self):
        with db.as_service(), db._connect() as conn:
            conn.execute("INSERT INTO workspaces (id, kind, name, state, created_at) VALUES ('team-1', 'team', 'T', 'active', 'now')")
        db.assign_plan("team-1", "team", by="admin-1", reason="signed")
        self.assertEqual(events()[0][1], None)

    def test_the_change_and_its_event_are_one_transaction(self):
        for call in (lambda: db.assign_plan(self.a, "plus", by="admin-1", reason="r"),
                     lambda: db.set_override(self.a, "uploads", 25, by="admin-1", reason="r")):
            with patch.object(db, "_record_event_in", side_effect=RuntimeError("log is down")), self.assertRaises(RuntimeError):
                call()
        self.assertEqual(rows("SELECT plan_id FROM workspace_plans WHERE workspace_id = ?", (self.a,)), [("free",)])
        self.assertEqual(rows("SELECT COUNT(*) FROM entitlements WHERE scope_kind = 'workspace'"), [(0,)])
        db.set_override(self.a, "uploads", 25, by="admin-1", reason="r")
        with patch.object(db, "_record_event_in", side_effect=RuntimeError("log is down")), self.assertRaises(RuntimeError):
            db.clear_override(self.a, "uploads", by="admin-1", reason="r")
        self.assertEqual(entitlements.effective(self.a)["uploads"], 25)             # the delete was rolled back with the event


@needs_server
class Assignment(Rls):
    def test_a_personal_workspace_made_by_create_user_gets_free_in_the_same_transaction(self):
        user = db.create_user("fresh@example.invalid", email_verified=True)
        self.assertEqual(rows("SELECT plan_id, changed_by FROM workspace_plans WHERE workspace_id = ?", (user,)), [("free", "system:created")])
        with db.as_service():
            before = rows("SELECT COUNT(*) FROM workspace_plans")[0][0]
            with self.assertRaises(Exception):
                db.create_user("a@example.invalid")                                    # the inbox is taken: the user insert fails
        self.assertEqual(rows("SELECT COUNT(*) FROM workspace_plans")[0][0], before)    # and no plan row was left behind

    def test_every_way_of_creating_a_user_leaves_a_plan_row(self):
        import hashlib
        token_hash = hashlib.sha256(b"plan-test-token").hexdigest()
        self.assertTrue(db.issue_email_link("signup", "linked-plan@example.invalid", token_hash))
        linked = db.complete_signup_link(token_hash, "hash", "approved")
        social = db.get_or_create_user_for_oauth("social-plan@example.invalid", "google", "google-subject-plan")
        for user in (linked, social):
            self.assertEqual(rows("SELECT plan_id FROM workspace_plans WHERE workspace_id = ?", (user,)), [("free",)])

    def test_a_team_workspace_created_by_any_path_gets_a_plan_row(self):
        with db.as_service(), db._connect() as conn:
            conn.execute("INSERT INTO workspaces (id, kind, name, state, created_at) VALUES ('team-1', 'team', 'T', 'active', 'now')")
            conn.execute("INSERT INTO workspaces (id, kind, name, state, created_at) VALUES ('org-1', 'org', 'O', 'provisioning', 'now')")
        self.assertEqual(rows("SELECT workspace_id, plan_id FROM workspace_plans WHERE workspace_id IN ('team-1', 'org-1') ORDER BY 1"),
                         [("org-1", "free"), ("team-1", "free")])

    def test_the_backfill_gives_every_workspace_without_a_row_free_and_a_rerun_changes_nothing(self):
        with db.as_service(), db._connect() as conn:
            conn.execute("INSERT INTO workspaces (id, kind, name, state, created_at) VALUES ('team-1', 'team', 'T', 'active', 'now')")
            conn.execute("UPDATE workspace_plans SET plan_id = 'team', changed_by = 'admin-1' WHERE workspace_id = 'team-1'")
        with db._connect(owner=True) as conn:
            conn.execute("DELETE FROM workspace_plans WHERE workspace_id <> 'team-1'")        # the state before this release
        db.init_db()
        first = rows("SELECT workspace_id, plan_id, changed_by, changed_at FROM workspace_plans ORDER BY 1")
        db.init_db()
        self.assertEqual(rows("SELECT workspace_id, plan_id, changed_by, changed_at FROM workspace_plans ORDER BY 1"), first)
        by_id = {r[0]: r[1:3] for r in first}
        self.assertEqual(by_id[self.a], ("free", "system:backfill"))
        self.assertEqual(by_id[self.b], ("free", "system:backfill"))
        self.assertEqual(by_id["team-1"], ("team", "admin-1"))                                # a row that exists is never touched
        self.assertEqual(events(), [])                                                         # an initial state is not a change

    def test_an_admins_workspace_gets_internal_at_creation(self):
        with patch.dict(os.environ, {"CITELY_ADMIN_EMAILS": "boss@example.invalid"}):
            boss = db.create_user("Boss@Example.invalid", email_verified=True)
            other = db.create_user("worker@example.invalid", email_verified=True)
        self.assertEqual(rows("SELECT plan_id FROM workspace_plans WHERE workspace_id = ?", (boss,)), [("internal",)])
        self.assertEqual(rows("SELECT plan_id FROM workspace_plans WHERE workspace_id = ?", (other,)), [("free",)])
        self.assertEqual(entitlements.effective(boss)["uploads"], entitlements.KEYS["uploads"].max)

    def test_the_sync_moves_an_existing_admin_to_internal_once_and_records_it(self):
        with patch.dict(os.environ, {"CITELY_ADMIN_EMAILS": "a@example.invalid"}):
            db.init_db()
            db.init_db()
        self.assertEqual(rows("SELECT plan_id, changed_by FROM workspace_plans WHERE workspace_id = ?", (self.a,)), [("internal", "system:admin-sync")])
        self.assertEqual(rows("SELECT plan_id FROM workspace_plans WHERE workspace_id = ?", (self.b,)), [("free",)])
        got = events()
        self.assertEqual(len(got), 1)                                                         # the second start changed nothing
        self.assertEqual(got[0][0], "plan.changed")
        self.assertEqual(json.loads(got[0][2])["to"], "internal")

    def test_the_sync_never_overrides_a_plan_a_person_chose(self):
        db.assign_plan(self.a, "plus", by="admin-1", reason="testing the paid tier")
        with patch.dict(os.environ, {"CITELY_ADMIN_EMAILS": "a@example.invalid"}):
            db.init_db()
        self.assertEqual(entitlements.effective(self.a)["uploads"], 50)

    def test_without_admin_emails_the_sync_changes_nothing(self):
        with patch.dict(os.environ, {"CITELY_ADMIN_EMAILS": ""}):
            db.init_db()
        self.assertEqual(rows("SELECT COUNT(*) FROM workspace_plans WHERE plan_id = 'internal'"), [(0,)])


@needs_server
class Deletion(Rls):
    def test_deleting_an_account_removes_its_plan_row_and_overrides_and_nobody_elses(self):
        db.set_override(self.a, "uploads", 25, by="admin-1", reason="pilot")
        db.set_override(self.b, "uploads", 26, by="admin-1", reason="pilot")
        db.set_override(self.b, "features", ["x"], by="admin-1", reason="pilot")
        with db.as_service():
            db.delete_user_rows(self.b)
        self.assertEqual(rows("SELECT COUNT(*) FROM workspace_plans WHERE workspace_id = ?", (self.b,)), [(0,)])
        self.assertEqual(rows("SELECT COUNT(*) FROM entitlements WHERE scope_kind = 'workspace' AND scope_id = ?", (self.b,)), [(0,)])
        self.assertEqual(rows("SELECT COUNT(*) FROM workspace_plans WHERE workspace_id = ?", (self.a,)), [(1,)])
        self.assertEqual(rows("SELECT COUNT(*) FROM entitlements WHERE scope_kind = 'workspace' AND scope_id = ?", (self.a,)), [(1,)])
        self.assertEqual(rows("SELECT COUNT(*) FROM entitlements WHERE scope_kind = 'plan'")[0][0] > 0, True)       # plan rows are not a person's

    def test_the_legacy_unverified_delete_and_the_startup_delete_clean_up_too(self):
        with db.as_service():
            ghost = db.create_user("legacy-ghost-plan@example.invalid")
            db.set_override(ghost, "uploads", 4, by="admin-1", reason="x")
            db.delete_unverified_user(ghost)
            ghost2 = db.create_user("ghost2-plan@example.invalid")
            db.set_override(ghost2, "uploads", 4, by="admin-1", reason="x")
        db.init_db()                                                                           # deletes unverified users on every start
        for user in (ghost, ghost2):
            self.assertEqual(rows("SELECT COUNT(*) FROM workspace_plans WHERE workspace_id = ?", (user,)), [(0,)])
            self.assertEqual(rows("SELECT COUNT(*) FROM entitlements WHERE scope_id = ?", (user,)), [(0,)])

    def test_the_previous_image_can_still_delete_a_workspace_the_plan_row_goes_with_it(self):
        self.assertEqual(rows("SELECT COUNT(*) FROM workspace_plans WHERE workspace_id = ?", (self.b,)), [(1,)])
        with db._connect(owner=True) as conn:                    # what the previous image does: deletes the workspace, knows nothing of plans
            conn.execute("DELETE FROM workspaces WHERE id = ?", (self.b,))
        self.assertEqual(rows("SELECT COUNT(*) FROM workspace_plans WHERE workspace_id = ?", (self.b,)), [(0,)])


if __name__ == "__main__":
    unittest.main()
