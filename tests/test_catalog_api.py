"""Epic 03, T3.1.2 (stage 3): reading the catalog from the server, the switch, the move, and what an old tab is told.

GET /catalog answers in one of three modes. `legacy`: use the old browser-written record (the switch is off, the caller is an old
frontend, or the move failed). `migrating`: a move is running, reload. `server`: the rows are the truth. A team workspace is always
`server`. Once a person's move has started or finished, the old record can no longer be written (423). Runs with service mode off."""
import json
import os
from unittest import mock

from APP import db
from APP.accounts import catalog_store as store
from tests.test_isolation import World

NEW = {"X-Citely-Client": "catalog-1"}          # what the new frontend sends; an old one sends nothing
ADMIN = "catalog-admin@example.com"


def legacy_record(doc_id):
    return {"orgs": [{"id": "personal", "name": "Personal", "spaces": [
        {"id": "org", "name": "My workspace", "docs": [{"id": doc_id, "name": "alice-secret.docx", "status": "Ready", "folder": "f1"}],
         "folders": [{"id": "f1", "name": "Reports"}], "collections": []}]}], "profile": {"name": "Alice"}}


class CatalogApi(World):
    def setUp(self):
        super().setUp()
        env = mock.patch.dict(os.environ, {"CITELY_ADMIN_EMAILS": ADMIN}); env.start()
        self.addCleanup(env.stop)
        with db.as_service():
            self.admin = self.person(ADMIN)
        with db.as_tenant(self.alice):
            self.revision = db.write_state(self.alice, "catalog", json.dumps(legacy_record(self.doc)), 0)

    def get(self, user, headers=None, workspace=None):
        extra = {**(headers or {}), **({"X-Citely-Workspace": workspace} if workspace else {})}
        return self.client.get("/catalog", headers={**self.headers(user), **extra})

    def turn_on(self):
        with db.as_service():
            self.assertTrue(store.set_switch(True))

    def migration(self, user=None):
        with db.as_tenant(user or self.alice):
            return (store.current(user or self.alice) or {}).get("state")

    def test_with_the_switch_off_the_old_record_stays_the_truth_and_nothing_is_started_even_for_the_new_frontend(self):
        body = self.get(self.alice, NEW).json()
        self.assertEqual(body["mode"], "legacy")
        self.assertIsNone(self.migration())

    def test_an_old_frontend_never_triggers_a_move_even_with_the_switch_on(self):
        self.turn_on()
        self.assertEqual(self.get(self.alice).json()["mode"], "legacy")
        self.assertIsNone(self.migration())

    def test_the_first_request_from_the_new_frontend_moves_the_person_and_answers_from_the_server(self):
        self.turn_on()
        body = self.get(self.alice, NEW).json()
        self.assertEqual(body["mode"], "server")
        space = body["catalog"]["orgs"][0]["spaces"][0]
        self.assertEqual([f["name"] for f in space["folders"]], ["Reports"])
        self.assertEqual({d["id"]: d["folder"] for d in space["docs"]}, {self.doc: "f1"})
        self.assertEqual(body["catalog"]["profile"], {"name": "Alice"})
        self.assertGreaterEqual(body["profile_revision"], 1, "the browser needs the profile's revision to save it")
        self.assertEqual(self.migration(), "verified")
        self.assertEqual(self.get(self.alice, NEW).json()["mode"], "server")           # and again: the same, nothing re-run
        self.assertEqual(self.get(self.alice).json()["mode"], "server")                # an old frontend is told the truth too

    def test_someone_else_is_not_moved_by_a_neighbours_move(self):
        self.turn_on()
        self.get(self.alice, NEW)
        self.assertIsNone(self.migration(self.bob))
        self.assertEqual(self.get(self.bob).json()["mode"], "legacy")

    def test_once_moved_or_moving_the_old_record_cannot_be_written_or_deleted_and_is_still_readable(self):
        self.turn_on()
        for state in ("migrating", "verified"):
            with db.as_tenant(self.alice):
                store.ensure(self.alice)
            if state == "migrating":
                with db.as_tenant(self.alice):
                    self.assertTrue(store.move(self.alice, "pending", "migrating"))
            else:
                with db._connect(owner=True) as conn:
                    conn.execute("UPDATE catalog_migration SET state = 'verified' WHERE owner_id = ?", (self.alice,))
            with self.subTest(state=state):
                put = self.client.put("/state/catalog", headers=self.headers(self.alice), json={"value": {"orgs": []}, "revision": self.revision})
                self.assertEqual(put.status_code, 423, put.text)
                self.assertIn("Reload", put.json()["detail"])
                self.assertEqual(self.client.delete("/state/catalog", headers=self.headers(self.alice)).status_code, 423)
                self.assertEqual(self.client.get("/state/catalog", headers=self.headers(self.alice)).status_code, 200)
                other = self.client.put(f"/state/some-other-key-{state}", headers=self.headers(self.alice), json={"value": {"a": 1}, "revision": 0})
                self.assertEqual(other.status_code, 200, "only the catalog record is locked")

    def test_a_failed_move_leaves_the_old_record_in_charge_and_says_why(self):
        self.turn_on()
        bad = legacy_record(self.doc)
        bad["surprise"] = 1
        with db.as_tenant(self.alice):
            db.write_state(self.alice, "catalog", json.dumps(bad), self.revision)
        body = self.get(self.alice, NEW).json()
        self.assertEqual((body["mode"], body["migration"]), ("legacy", "failed"))
        self.assertIn("surprise", body["error"])
        self.assertEqual(self.client.put("/state/catalog", headers=self.headers(self.alice),
                                         json={"value": legacy_record(self.doc), "revision": self.revision + 1}).status_code, 200)

    def test_a_team_workspace_is_always_on_the_server_for_every_member_and_never_for_an_outsider(self):
        TEAM = "ws-catalog-api"
        with db.as_service():
            self.erin, self.frank, self.gus = (self.person(f"{n}@example.com") for n in ("erin", "frank", "gus"))
            with db._connect() as conn:
                conn.execute("INSERT INTO workspaces (id, kind, name, state, created_at) VALUES (?, 'team', 'T', 'active', 'now')", (TEAM,))
                for user, role in ((self.erin, "owner"), (self.frank, "member")):
                    conn.execute("INSERT INTO memberships (workspace_id, user_id, role, state) VALUES (?, ?, ?, 'active')", (TEAM, user, role))
        for user in (self.erin, self.frank):
            body = self.get(user, workspace=TEAM).json()
            self.assertEqual(body["mode"], "server", user)
            self.assertEqual([s["id"] for s in body["catalog"]["orgs"][0]["spaces"]], ["org"])
        self.assertEqual(self.get(self.gus, workspace=TEAM).status_code, 404)
        put = self.client.put("/state/catalog", headers={**self.headers(self.erin), "X-Citely-Workspace": TEAM}, json={"value": {}, "revision": 0})
        self.assertEqual(put.status_code, 423, "a team has no browser-written catalog")
        self.assertIsNone(self.migration(self.erin), "a team member is not put through a move")

    def test_the_new_clients_header_is_allowed_through_cors(self):
        from fastapi.testclient import TestClient
        from APP.main import app
        response = TestClient(app).options("/catalog", headers={"Origin": os.getenv("TEST_ORIGIN", "http://localhost:3000"),
                                                                "Access-Control-Request-Method": "GET",
                                                                "Access-Control-Request-Headers": "x-citely-client"})
        self.assertIn("x-citely-client", response.headers.get("access-control-allow-headers", "").lower())


class Switch(World):
    def setUp(self):
        super().setUp()
        env = mock.patch.dict(os.environ, {"CITELY_ADMIN_EMAILS": ADMIN}); env.start()
        self.addCleanup(env.stop)
        with db.as_service():
            self.admin = self.person(ADMIN)

    def put(self, user, on):
        return self.client.put("/admin/catalog-switch", headers=self.headers(user), json={"on": on})

    def test_it_ships_off_and_only_the_admin_can_read_or_change_it(self):
        self.assertEqual(self.client.get("/admin/catalog-switch", headers=self.headers(self.admin)).json()["on"], False)
        self.assertEqual(self.put(self.alice, True).status_code, 403)
        self.assertEqual(self.client.get("/admin/catalog-switch", headers=self.headers(self.alice)).status_code, 403)
        self.assertEqual(self.put(self.admin, True).json()["on"], True)
        self.assertEqual(self.client.get("/admin/catalog-switch", headers=self.headers(self.admin)).json()["on"], True)

    def test_it_cannot_be_turned_off_while_anyone_has_moved_or_is_moving(self):
        self.assertEqual(self.put(self.admin, True).status_code, 200)
        with db.as_tenant(self.alice):
            self.assertEqual(store.migrate(self.alice), "verified")
        refused = self.put(self.admin, False)
        self.assertEqual(refused.status_code, 409)
        self.assertEqual(self.client.get("/admin/catalog-switch", headers=self.headers(self.admin)).json()["on"], True)
        self.assertEqual(self.client.get("/admin/catalog-switch", headers=self.headers(self.admin)).json()["moved"], 1)

    def test_it_can_be_turned_off_when_nobody_has_moved(self):
        self.put(self.admin, True)
        self.assertEqual(self.put(self.admin, False).json()["on"], False)

    def test_each_change_is_recorded_for_the_admin_activity_feed(self):
        self.put(self.admin, True)
        with db.as_service():
            [event] = db.list_events(types=["admin.catalog_switch"])
        self.assertEqual(json.loads(event["detail"]), {"on": True})


if __name__ == "__main__":
    import unittest
    unittest.main()
