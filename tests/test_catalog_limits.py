"""Epic 03, T3.1.2 (pen-test and audit follow-up): what a person may send to the catalog routes, and what a probe leaves behind.

On top of the app-wide default, catalog changes have their own tighter allowance and a bulk import a stricter one, counted per person.
Naming a document that is not there (in the body of /query or a catalog call) is recorded as a refusal, so a person guessing ids
reaches the burst alert the same way a person guessing path ids does."""
import json
from unittest import mock

from APP import db
from tests.test_isolation import World


class Limits(World):
    def setUp(self):
        super().setUp()
        import APP.main as main_module
        main_module.throttle.reset()
        self.addCleanup(main_module.throttle.reset)

    def send(self, user, method, path, body=None):
        return getattr(self.client, method)(path, headers=self.headers(user), **({"json": body} if body is not None else {}))

    def test_catalog_changes_are_limited_per_person_and_the_message_is_a_429(self):
        with mock.patch("APP.main.CATALOG_WRITE_RATE_LIMIT", "5/minute"):
            codes = [self.send(self.alice, "post", "/catalog/folders", {"id": f"f{i}", "space_id": "org", "name": f"F{i}"}).status_code for i in range(8)]
            self.assertEqual(codes.count(429), 3, codes)
            self.assertNotEqual(self.send(self.bob, "post", "/catalog/folders", {"id": "b1", "space_id": "org", "name": "B1"}).status_code, 429,
                                "another person has their own allowance")

    def test_reading_the_catalog_is_not_counted_against_the_change_allowance(self):
        with mock.patch("APP.main.CATALOG_WRITE_RATE_LIMIT", "2/minute"):
            self.assertEqual([self.send(self.alice, "get", "/catalog").status_code for _ in range(6)].count(429), 0)

    def test_a_bulk_import_has_a_stricter_allowance_than_other_changes(self):
        body = {"new_space": None, "target_space_id": "org", "folders": [], "collections": [], "placements": []}
        with mock.patch("APP.main.CATALOG_IMPORT_RATE_LIMIT", "3/minute"):
            codes = [self.send(self.alice, "post", "/catalog/import", body).status_code for _ in range(5)]
        self.assertEqual(codes.count(429), 2, codes)

    def test_the_profile_and_a_category_change_share_the_change_allowance(self):
        with mock.patch("APP.main.CATALOG_WRITE_RATE_LIMIT", "3/minute"):
            codes = [self.send(self.alice, "put", "/me/profile", {"profile": {"n": i}, "revision": 0}).status_code for i in range(5)]
        self.assertEqual(codes.count(429), 2, codes)


class UnknownDocumentsInABody(World):
    def setUp(self):
        super().setUp()
        from APP.accounts import catalog_store
        self.finish_the_upload_job()
        with db.as_personal(self.alice):
            catalog_store.migrate(self.alice)                  # the catalog calls need a person whose folders are on the server

    def alerts(self, user):
        with db._connect(owner=True) as conn:
            return [r[0] for r in conn.execute("SELECT detail FROM events WHERE type = 'security.denial_burst' AND user_id = ?", (user,)).fetchall()]

    def test_naming_documents_that_are_not_there_in_a_question_or_a_catalog_call_reaches_the_burst_alert(self):
        import uuid
        for i in range(db.DENIAL_BURST_REFUSALS):
            if i % 2:
                self.client.post("/query", headers=self.headers(self.alice), json={"document_id": str(uuid.uuid4()), "question": "q"})
            else:
                self.client.put("/catalog/placements", headers=self.headers(self.alice),
                                json={"space_id": "org", "folder_id": None, "document_ids": [str(uuid.uuid4())]})
        self.assertEqual(len(self.alerts(self.alice)), 1)
        with db._connect(owner=True) as conn:
            row = conn.execute("SELECT resource_type, reason FROM denials WHERE actor_id = ? LIMIT 1", (self.alice,)).fetchone()
        self.assertEqual(tuple(row), ("document", "unknown_document"))

    def test_a_person_who_names_only_their_own_documents_leaves_no_denial(self):
        for _ in range(3):
            self.assertEqual(self.client.put("/catalog/placements", headers=self.headers(self.alice),
                                             json={"space_id": "org", "folder_id": None, "document_ids": [self.doc]}).status_code, 200)
        with db._connect(owner=True) as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM denials WHERE actor_id = ?", (self.alice,)).fetchone()[0], 0)


if __name__ == "__main__":
    import unittest
    unittest.main()
