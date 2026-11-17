"""Epic 03, T3.1.2 (stage 2): the catalog tables, their workspace rules, and the per-person migration machine
(docs/EPIC3-3.1-DESIGN.md, section 16). Runs with service mode off, as the VM does."""
import json
import threading
import unittest
from datetime import datetime, timedelta, timezone

from APP import db, rls
from APP.accounts import catalog, catalog_store as store
from tests.test_rls import Rls, needs_server

TEAM = "ws-catalog-team"


def rows(sql, params=()):
    with db._connect(owner=True) as conn:
        return [tuple(r) for r in conn.execute(sql, params).fetchall()]


def legacy_for(doc_id):
    return {"orgs": [{"id": "personal", "name": "Personal", "spaces": [
        {"id": "org", "name": "My workspace",
         "docs": [{"id": doc_id, "name": "A-secret.pdf", "pages": 1, "status": "Ready", "folder": "f1", "category": "Finance", "categorySource": "user"},
                  {"id": "inflight", "name": "x.pdf", "status": "Processing", "jobId": "j1", "folder": None}],
         "folders": [{"id": "f1", "name": "Reports"}], "collections": [{"id": "c1", "name": "Q3", "documentIds": [doc_id]}]}]}],
        "profile": {"name": "Asha"}}


@needs_server
class Classified(Rls):
    def test_every_catalog_table_is_under_the_workspace_rules(self):
        for table in store.WORKSPACE_TABLES:
            self.assertIn(table, rls.WORKSPACE, table)
        self.assertIn("catalog_migration", rls.GATED)           # a person reads their own move; only the service-mode functions in db.py write it
        self.assertIn("person_profile", rls.ACCOUNT)
        with db.as_service(), db._connect(owner=True) as conn:
            forced = {r[0] for r in conn.execute("SELECT relname FROM pg_class WHERE relrowsecurity AND relforcerowsecurity "
                                                 "AND relnamespace = current_schema()::regnamespace").fetchall()}
        self.assertTrue({*store.WORKSPACE_TABLES, "catalog_migration"} <= forced)


@needs_server
class Rows(Rls):
    def setUp(self):
        super().setUp()
        with db.as_service():
            self.m = db.create_user("m@example.invalid", email_verified=True)         # a teammate of a
            with db._connect() as conn:
                conn.execute("INSERT INTO workspaces (id, kind, name, state, created_at) VALUES (?, 'team', 'T', 'active', 'now')", (TEAM,))
                for user, role in ((self.a, "owner"), (self.m, "member")):
                    conn.execute("INSERT INTO memberships (workspace_id, user_id, role, state) VALUES (?, ?, ?, 'active')", (TEAM, user, role))
        with db.as_tenant(TEAM, self.a):
            self.team_doc = db.create_document(self.a, "team.pdf", pages=1, tenant_id=TEAM)
        self.plan = catalog.plan(legacy_for(self.team_doc), {self.team_doc: {}})

    def test_rows_written_for_a_workspace_read_back_unchanged(self):
        with db.as_tenant(TEAM, self.a):
            store.write_rows(TEAM, self.a, self.plan)
            expected = {k: self.plan[k] for k in ("spaces", "folders", "collections", "collection_documents", "placements", "categories")}
            self.assertEqual(store.read_rows(TEAM), expected | {"profile": {}})

    def test_every_member_of_the_workspace_reads_them_and_an_outsider_and_another_workspace_read_nothing(self):
        with db.as_tenant(TEAM, self.a):
            store.write_rows(TEAM, self.a, self.plan)
        with db.as_tenant(TEAM, self.m):
            self.assertEqual(len(store.read_rows(TEAM)["folders"]), 1)
        with db.as_tenant(self.b, self.b):
            self.assertEqual(store.read_rows(TEAM)["folders"], [], "another person naming the team's id sees nothing")
        with db.as_tenant(self.b, self.b):
            self.assertEqual(store.read_rows(self.b)["spaces"], [])

    def test_a_request_cannot_write_rows_into_a_workspace_it_is_not_in(self):
        with db.as_tenant(TEAM, self.b), self.assertRaises(Exception):
            store.write_rows(TEAM, self.b, self.plan)
        self.assertEqual(rows("SELECT COUNT(*) FROM catalog_folders WHERE tenant_id = ?", (TEAM,)), [(0,)])

    def test_writing_again_replaces_the_rows_it_does_not_add_to_them(self):
        with db.as_tenant(TEAM, self.a):
            store.write_rows(TEAM, self.a, self.plan)
            store.write_rows(TEAM, self.a, self.plan)
            self.assertEqual(len(store.read_rows(TEAM)["folders"]), 1)

    def test_deleting_a_document_takes_its_placement_and_collection_membership_with_it(self):
        with db.as_tenant(TEAM, self.a):
            store.write_rows(TEAM, self.a, self.plan)
            self.assertTrue(db.delete_document(self.team_doc, self.a))
            after = store.read_rows(TEAM)
        self.assertEqual((after["placements"], after["collection_documents"]), ([], []))
        self.assertEqual(len(after["collections"]), 1, "the collection stays, empty")


@needs_server
class MigrationMachine(Rls):
    def state(self, user=None):
        found = rows("SELECT state FROM catalog_migration WHERE owner_id = ?", (user or self.a,))
        return found[0][0] if found else None

    def test_the_declared_moves_and_nothing_else(self):
        self.assertEqual(store.MOVES, {("pending", "migrating"), ("migrating", "verified"), ("migrating", "failed"), ("failed", "migrating")})
        with db.as_personal(self.a):
            store.ensure(self.a)
            for expected, to in (("pending", "verified"), ("verified", "pending"), ("failed", "verified"), ("verified", "migrating"), ("pending", "failed")):
                with self.subTest(move=(expected, to)), self.assertRaises(ValueError):
                    store.move(self.a, expected, to)

    def test_a_move_only_happens_from_the_state_it_expects(self):
        with db.as_personal(self.a):
            store.ensure(self.a)
            self.assertFalse(store.move(self.a, "migrating", "verified"), "it is pending, not migrating")
            self.assertTrue(store.move(self.a, "pending", "migrating"))
            self.assertFalse(store.move(self.a, "pending", "migrating"), "the second claim loses")
            self.assertTrue(store.move(self.a, "migrating", "failed", error="boom"))
            self.assertTrue(store.move(self.a, "failed", "migrating"))
        self.assertEqual(self.state(), "migrating")

    def test_two_requests_claiming_at_once_get_one_run(self):
        with db.as_personal(self.a):
            store.ensure(self.a)
        wins, gate = [], threading.Barrier(2)
        def claim():
            gate.wait()
            with db.as_personal(self.a):
                wins.append(store.move(self.a, "pending", "migrating"))
        threads = [threading.Thread(target=claim) for _ in range(2)]
        [t.start() for t in threads]
        [t.join() for t in threads]
        self.assertEqual(sorted(wins), [False, True])

    def test_a_run_that_nobody_finished_becomes_failed_by_age_and_can_be_retried(self):
        with db.as_personal(self.a):
            store.ensure(self.a)
            store.move(self.a, "pending", "migrating")
        with db._connect(owner=True) as conn:
            conn.execute("UPDATE catalog_migration SET started_at = ? WHERE owner_id = ?",
                         ((datetime.now(timezone.utc) - timedelta(minutes=store.STALE_MINUTES + 1)).isoformat(), self.a))
        with db.as_personal(self.a):
            self.assertTrue(store.expire_stale(self.a))
            self.assertEqual(store.current(self.a)["state"], "failed")
            self.assertFalse(store.expire_stale(self.a), "a second sweep finds nothing to move")
            self.assertTrue(store.move(self.a, "failed", "migrating"))

    def test_a_recent_run_is_left_alone(self):
        with db.as_personal(self.a):
            store.ensure(self.a)
            store.move(self.a, "pending", "migrating")
            self.assertFalse(store.expire_stale(self.a))
            self.assertEqual(store.current(self.a)["state"], "migrating")


@needs_server
class Migrate(Rls):
    def save_legacy(self, record, user=None):
        user = user or self.a
        with db.as_personal(user):
            return db.write_state(user, "catalog", json.dumps(record), 0)

    def test_a_person_with_a_catalog_is_moved_verified_and_their_old_record_is_left_exactly_as_it_was(self):
        record = legacy_for(self.doc_a)
        self.save_legacy(record)
        with db.as_personal(self.a):
            self.assertEqual(store.migrate(self.a), "verified")
            self.assertEqual(json.loads(db.read_state(self.a, "catalog")[0]), record)
            rebuilt = store.catalog_for(self.a, self.a)
        self.assertEqual(catalog.verify(record, rebuilt, {self.doc_a}), [])
        self.assertEqual(rebuilt["profile"], {"name": "Asha"})
        self.assertEqual(rebuilt["orgs"][0]["spaces"][0]["docs"][0]["category"], "Finance")

    def test_a_person_who_never_saved_a_catalog_gets_the_default_space(self):
        with db.as_personal(self.a):
            self.assertEqual(store.migrate(self.a), "verified")
            rebuilt = store.catalog_for(self.a, self.a)
        self.assertEqual([s["id"] for s in rebuilt["orgs"][0]["spaces"]], ["org"])
        self.assertEqual([d["id"] for d in rebuilt["orgs"][0]["spaces"][0]["docs"]], [self.doc_a])

    def test_a_record_with_an_unknown_key_fails_visibly_with_the_key_named_and_changes_nothing_for_the_person(self):
        record = legacy_for(self.doc_a)
        record["orgs"][0]["spaces"][0]["surprise"] = 1
        self.save_legacy(record)
        with db.as_personal(self.a):
            self.assertEqual(store.migrate(self.a), "failed")
            self.assertIn("surprise", store.current(self.a)["error"])
            self.assertEqual(json.loads(db.read_state(self.a, "catalog")[0]), record)

    def test_after_the_record_is_fixed_a_retry_succeeds(self):
        record = legacy_for(self.doc_a)
        record["surprise"] = 1
        revision = self.save_legacy(record)
        with db.as_personal(self.a):
            self.assertEqual(store.migrate(self.a), "failed")
            del record["surprise"]
            db.write_state(self.a, "catalog", json.dumps(record), revision)
            self.assertEqual(store.migrate(self.a), "verified")

    def test_running_a_verified_person_again_does_nothing(self):
        self.save_legacy(legacy_for(self.doc_a))
        with db.as_personal(self.a):
            store.migrate(self.a)
            before = rows("SELECT started_at, finished_at FROM catalog_migration WHERE owner_id = ?", (self.a,))
            self.assertEqual(store.migrate(self.a), "verified")
        self.assertEqual(rows("SELECT started_at, finished_at FROM catalog_migration WHERE owner_id = ?", (self.a,)), before)

    def test_a_verification_mismatch_fails_instead_of_switching(self):
        self.save_legacy(legacy_for(self.doc_a))
        original = catalog.rebuild
        catalog.rebuild = lambda r, d: {**original(r, d), "profile": {"name": "tampered"}}
        self.addCleanup(setattr, catalog, "rebuild", original)
        with db.as_personal(self.a):
            self.assertEqual(store.migrate(self.a), "failed")
            self.assertIn("profile", store.current(self.a)["error"])

    def test_two_people_migrate_independently_and_never_see_each_others_rows(self):
        self.save_legacy(legacy_for(self.doc_a))
        with db.as_personal(self.a):
            store.migrate(self.a)
        with db.as_personal(self.b):
            store.migrate(self.b)
            theirs = store.catalog_for(self.b, self.b)
        self.assertEqual(theirs["orgs"][0]["spaces"][0]["folders"], [])
        self.assertEqual([d["id"] for d in theirs["orgs"][0]["spaces"][0]["docs"]], [self.doc_b])


if __name__ == "__main__":
    unittest.main()
