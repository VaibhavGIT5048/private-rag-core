"""Epic 03, T3.1.2 (stage 4): the catalog changed one small step at a time (docs/EPIC3-3.1-DESIGN.md, section 16).

Each action the browser used to save as a whole record is one server call: create a folder, move documents, create or edit a
collection, create or rename a space, set a category, save the profile. The id the caller supplies is the retry key: sending the
same one again with the same content changes nothing. Changing the catalog needs `organize`; reading it needs `list_documents`.
Runs with service mode off."""
import threading
import uuid

from APP import db
from APP.accounts import catalog_ops as ops
from APP.accounts import catalog_store as store
from tests.test_isolation import World

TEAM = "ws-catalog-ops"


class Ops(World):
    def setUp(self):
        super().setUp()
        with db.as_personal(self.alice):
            self.finish_the_upload_job()
            store.migrate(self.alice)                                    # alice is on the server catalog, with her one document
        with db.as_service():
            self.erin, self.hana, self.frank, self.gus = (self.person(f"{n}@example.com") for n in ("erin", "hana", "frank", "gus"))
            with db._connect() as conn:
                conn.execute("INSERT INTO workspaces (id, kind, name, state, created_at) VALUES (?, 'team', 'T', 'active', 'now')", (TEAM,))
                for user, role in ((self.erin, "owner"), (self.hana, "content_manager"), (self.frank, "member")):
                    conn.execute("INSERT INTO memberships (workspace_id, user_id, role, state) VALUES (?, ?, ?, 'active')", (TEAM, user, role))
        with db.as_tenant(TEAM, self.erin):
            self.t1 = db.create_document(self.erin, "t1.pdf", pages=1, tenant_id=TEAM)
            self.t2 = db.create_document(self.erin, "t2.pdf", pages=1, tenant_id=TEAM)

    def send(self, user, method, path, body=None, workspace=None):
        headers = {**self.headers(user), **({"X-Citely-Workspace": workspace} if workspace else {})}
        return getattr(self.client, method)(path, headers=headers, **({"json": body} if body is not None else {}))

    def catalog(self, user, workspace=None):
        return self.send(user, "get", "/catalog", workspace=workspace).json()["catalog"]["orgs"][0]["spaces"]

    def space(self, user, workspace=None, space_id="org"):
        return next(s for s in self.catalog(user, workspace) if s["id"] == space_id)

    def folder(self, user, name="Reports", workspace=None, space_id="org", id=None):
        return self.send(user, "post", "/catalog/folders", {"id": id or uuid.uuid4().hex[:12], "space_id": space_id, "name": name}, workspace)

    # ---- not on the server yet ------------------------------------------------------------------------------------------------
    def test_someone_whose_folders_have_not_moved_cannot_change_the_server_catalog(self):
        response = self.folder(self.bob)
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["detail"], "Your folders have not moved to the new version yet.")

    # ---- folders -----------------------------------------------------------------------------------------------------------------
    def test_a_folder_is_created_and_shows_in_the_catalog(self):
        self.assertEqual(self.folder(self.alice, "Reports", id="f-1").status_code, 200)
        self.assertEqual([(f["id"], f["name"]) for f in self.space(self.alice)["folders"]], [("f-1", "Reports")])

    def test_a_folder_created_with_documents_takes_them_in_the_same_step_and_a_failure_leaves_neither(self):
        body = {"id": "f-1", "space_id": "org", "name": "Reports", "document_ids": [self.doc]}
        self.assertEqual(self.send(self.alice, "post", "/catalog/folders", body).status_code, 200)
        self.assertEqual({d["id"]: d["folder"] for d in self.space(self.alice)["docs"]}, {self.doc: "f-1"})
        bad = {"id": "f-2", "space_id": "org", "name": "Other", "document_ids": ["ghost"]}
        self.assertEqual(self.send(self.alice, "post", "/catalog/folders", bad).status_code, 404)
        self.assertEqual([f["id"] for f in self.space(self.alice)["folders"]], ["f-1"], "no empty folder was left behind")

    def test_retrying_a_folder_that_already_took_its_documents_changes_nothing(self):
        body = {"id": "f-1", "space_id": "org", "name": "Reports", "document_ids": [self.doc]}
        self.send(self.alice, "post", "/catalog/folders", body)
        self.assertEqual(self.send(self.alice, "post", "/catalog/folders", body).status_code, 200)
        self.assertEqual(len(self.space(self.alice)["folders"]), 1)

    def test_the_same_id_and_name_again_is_a_retry_and_changes_nothing_a_different_name_is_refused(self):
        self.folder(self.alice, "Reports", id="f-1")
        self.assertEqual(self.folder(self.alice, "Reports", id="f-1").status_code, 200)
        self.assertEqual(len(self.space(self.alice)["folders"]), 1)
        self.assertEqual(self.folder(self.alice, "Other", id="f-1").status_code, 409)

    def test_a_name_already_used_in_the_space_is_refused_whatever_its_case(self):
        self.folder(self.alice, "Reports")
        response = self.folder(self.alice, "  reports ")
        self.assertEqual((response.status_code, response.json()["detail"]), (409, "A folder with that name already exists."))

    def test_bad_ids_names_and_spaces_are_refused(self):
        for body in ({"id": "x" * 65, "space_id": "org", "name": "ok"}, {"id": "a b", "space_id": "org", "name": "ok"},
                     {"id": "f", "space_id": "org", "name": ""}, {"id": "f", "space_id": "org", "name": "x" * 121},
                     {"id": "f", "space_id": "org", "name": "bad\nname"}, {"id": "f", "space_id": "org"}):
            self.assertEqual(self.send(self.alice, "post", "/catalog/folders", body).status_code, 422, body)
        self.assertEqual(self.folder(self.alice, "ok", space_id="no-such-space").status_code, 404)

    def test_deleting_a_folder_keeps_its_documents_and_moves_them_to_the_root_in_the_same_step(self):
        self.folder(self.alice, "Reports", id="f-1")
        self.send(self.alice, "put", "/catalog/placements", {"space_id": "org", "folder_id": "f-1", "document_ids": [self.doc]})
        self.assertEqual(self.send(self.alice, "delete", "/catalog/folders/f-1").json(), {"deleted": True})
        space = self.space(self.alice)
        self.assertEqual(({d["id"]: d["folder"] for d in space["docs"]}, space["folders"]), ({self.doc: None}, []))
        self.assertEqual(db_rows("SELECT folder_id FROM catalog_placements WHERE tenant_id = ?", (self.alice,)), [(None,)])

    def test_in_a_second_space_the_documents_of_a_deleted_folder_stay_in_that_space(self):
        self.send(self.alice, "post", "/catalog/spaces", {"id": "sp-2", "name": "Research"})
        self.folder(self.alice, "Papers", id="f-2", space_id="sp-2")
        self.send(self.alice, "put", "/catalog/placements", {"space_id": "sp-2", "folder_id": "f-2", "document_ids": [self.doc]})
        self.send(self.alice, "delete", "/catalog/folders/f-2")
        self.assertEqual({d["id"]: d["folder"] for d in self.space(self.alice, space_id="sp-2")["docs"]}, {self.doc: None})
        self.assertEqual({d["id"]: d["folder"] for d in self.space(self.alice)["docs"]}, {self.doc: None}, "placing it in a second space copies, it does not move it out of the first")

    def test_a_folder_that_is_already_gone_is_deleted_again_without_error(self):
        self.folder(self.alice, "Reports", id="f-1")
        self.assertEqual(self.send(self.alice, "delete", "/catalog/folders/f-1").json(), {"deleted": True})
        self.assertEqual(self.send(self.alice, "delete", "/catalog/folders/f-1").json(), {"deleted": False})

    # ---- moving documents -------------------------------------------------------------------------------------------------------
    def test_documents_move_into_a_folder_and_back_to_the_root(self):
        self.folder(self.alice, "Reports", id="f-1")
        self.assertEqual(self.send(self.alice, "put", "/catalog/placements", {"space_id": "org", "folder_id": "f-1", "document_ids": [self.doc]}).status_code, 200)
        self.assertEqual({d["id"]: d["folder"] for d in self.space(self.alice)["docs"]}, {self.doc: "f-1"})
        self.send(self.alice, "put", "/catalog/placements", {"space_id": "org", "folder_id": None, "document_ids": [self.doc]})
        self.assertEqual({d["id"]: d["folder"] for d in self.space(self.alice)["docs"]}, {self.doc: None})
        self.assertEqual(db_rows("SELECT document_id, space_id, folder_id FROM catalog_placements WHERE tenant_id = ?", (self.alice,)),
                         [(self.doc, "org", None)], "it stays placed in the space, at its root")

    def test_a_move_to_a_folder_or_space_that_does_not_exist_or_of_a_document_that_does_not_is_refused_whole(self):
        self.folder(self.alice, "Reports", id="f-1")
        before = self.space(self.alice)["docs"]
        for body in ({"space_id": "org", "folder_id": "nope", "document_ids": [self.doc]}, {"space_id": "nope", "folder_id": None, "document_ids": [self.doc]},
                     {"space_id": "org", "folder_id": "f-1", "document_ids": [self.doc, "no-such-document"]}):
            self.assertEqual(self.send(self.alice, "put", "/catalog/placements", body).status_code, 404, body)
        self.assertEqual(self.space(self.alice)["docs"], before, "nothing was half-moved")

    def test_a_document_of_someone_elses_workspace_cannot_be_moved_through_mine(self):
        self.folder(self.alice, "Reports", id="f-1")
        with db.as_personal(self.bob):
            bobs = db.create_document(self.bob, "bob.pdf", pages=1)
        response = self.send(self.alice, "put", "/catalog/placements", {"space_id": "org", "folder_id": "f-1", "document_ids": [bobs]})
        self.assertEqual(response.status_code, 404)

    def test_a_document_can_sit_in_two_spaces_each_with_its_own_folder_and_moving_it_in_one_leaves_the_other(self):
        self.send(self.alice, "post", "/catalog/spaces", {"id": "sp-2", "name": "Research"})
        self.folder(self.alice, "Reports", id="f-1")
        self.folder(self.alice, "Papers", id="f-2", space_id="sp-2")
        self.send(self.alice, "put", "/catalog/placements", {"space_id": "org", "folder_id": "f-1", "document_ids": [self.doc]})
        self.send(self.alice, "put", "/catalog/placements", {"space_id": "sp-2", "folder_id": "f-2", "document_ids": [self.doc]})
        self.send(self.alice, "put", "/catalog/placements", {"space_id": "org", "folder_id": None, "document_ids": [self.doc]})
        self.assertEqual({s["id"]: {d["id"]: d["folder"] for d in s["docs"]} for s in self.catalog(self.alice)},
                         {"org": {self.doc: None}, "sp-2": {self.doc: "f-2"}})

    # ---- collections -------------------------------------------------------------------------------------------------------------
    def test_a_collection_is_created_edited_added_to_and_removed(self):
        self.assertEqual(self.send(self.alice, "post", "/catalog/collections", {"id": "c-1", "space_id": "org", "name": "Q3", "document_ids": []}).status_code, 200)
        self.assertEqual(self.send(self.alice, "post", "/catalog/collections/c-1/documents", {"document_ids": [self.doc, self.doc]}).status_code, 200)
        self.assertEqual(self.space(self.alice)["collections"], [{"id": "c-1", "name": "Q3", "documentIds": [self.doc]}])
        self.send(self.alice, "put", "/catalog/collections/c-1", {"name": "Q4", "document_ids": []})
        self.assertEqual(self.space(self.alice)["collections"], [{"id": "c-1", "name": "Q4", "documentIds": []}])
        self.assertEqual(self.send(self.alice, "delete", "/catalog/collections/c-1").json(), {"deleted": True})
        self.assertEqual(self.space(self.alice)["collections"], [])

    def test_a_collection_name_is_unique_in_its_space_and_the_same_id_is_a_retry(self):
        body = {"id": "c-1", "space_id": "org", "name": "Q3", "document_ids": []}
        self.send(self.alice, "post", "/catalog/collections", body)
        self.assertEqual(self.send(self.alice, "post", "/catalog/collections", body).status_code, 200)
        self.assertEqual(self.send(self.alice, "post", "/catalog/collections", {**body, "id": "c-2", "name": "q3"}).status_code, 409)
        self.assertEqual(len(self.space(self.alice)["collections"]), 1)

    def test_a_collection_cannot_hold_a_document_that_does_not_exist(self):
        response = self.send(self.alice, "post", "/catalog/collections", {"id": "c-1", "space_id": "org", "name": "Q3", "document_ids": ["ghost"]})
        self.assertEqual(response.status_code, 404)
        self.assertEqual(self.space(self.alice)["collections"], [])

    # ---- spaces ------------------------------------------------------------------------------------------------------------------
    def test_a_space_is_created_and_renamed_and_names_are_unique(self):
        self.assertEqual(self.send(self.alice, "post", "/catalog/spaces", {"id": "sp-2", "name": "Research"}).status_code, 200)
        self.assertEqual(self.send(self.alice, "post", "/catalog/spaces", {"id": "sp-2", "name": "Research"}).status_code, 200)
        self.assertEqual(self.send(self.alice, "post", "/catalog/spaces", {"id": "sp-3", "name": "research"}).status_code, 409)
        self.assertEqual(self.send(self.alice, "patch", "/catalog/spaces/sp-2", {"name": "Papers"}).status_code, 200)
        self.assertEqual(self.send(self.alice, "patch", "/catalog/spaces/sp-2", {"name": "My workspace"}).status_code, 409)
        self.assertEqual(self.send(self.alice, "patch", "/catalog/spaces/nope", {"name": "X"}).status_code, 404)
        self.assertEqual([s["name"] for s in self.catalog(self.alice)], ["My workspace", "Papers"])

    # ---- categories and the profile ----------------------------------------------------------------------------------------------
    def test_a_category_set_by_hand_shows_up_and_the_classifier_never_overwrites_it(self):
        self.assertEqual(self.send(self.alice, "patch", f"/documents/{self.doc}/category", {"label": "Finance"}).status_code, 200)
        entry = self.space(self.alice)["docs"][0]
        self.assertEqual((entry["category"], entry["categorySource"]), ("Finance", "user"))
        with db.as_personal(self.alice):
            self.assertFalse(db.record_category_result(self.doc, self.alice, None, unassignable=True), "the classifier's moves need todo")
        self.assertEqual(self.space(self.alice)["docs"][0]["category"], "Finance")
        self.send(self.alice, "patch", f"/documents/{self.doc}/category", {"label": ""})
        self.assertEqual(self.space(self.alice)["docs"][0]["category"], "", "a category a person cleared stays cleared")

    def test_a_category_label_that_is_too_long_or_not_text_is_refused(self):
        for label in ("x" * 81, 5, None):
            self.assertEqual(self.send(self.alice, "patch", f"/documents/{self.doc}/category", {"label": label}).status_code, 422, label)

    def test_the_profile_saves_with_a_revision_and_follows_the_person_into_a_team(self):
        first = self.send(self.alice, "put", "/me/profile", {"profile": {"name": "Alice", "compact": True}, "revision": 0})
        self.assertEqual(first.status_code, 200)
        self.assertEqual(self.send(self.alice, "put", "/me/profile", {"profile": {"name": "Stale"}, "revision": 0}).status_code, 409)
        self.assertEqual(self.send(self.alice, "get", "/catalog").json()["catalog"]["profile"], {"name": "Alice", "compact": True})
        with db.as_service(), db._connect() as conn:
            conn.execute("INSERT INTO memberships (workspace_id, user_id, role, state) VALUES (?, ?, 'member', 'active')", (TEAM, self.alice))
        self.assertEqual(self.send(self.alice, "get", "/catalog", workspace=TEAM).json()["catalog"]["profile"], {"name": "Alice", "compact": True})
        self.assertEqual(self.send(self.bob, "get", "/catalog").json()["mode"], "legacy")

    def test_a_profile_that_is_not_an_object_or_is_too_large_is_refused(self):
        for profile in ("text", [1], {"big": "x" * 9000}):
            self.assertEqual(self.send(self.alice, "put", "/me/profile", {"profile": profile, "revision": 0}).status_code, 422)

    # ---- importing or copying a workspace bundle: everything or nothing ---------------------------------------------------------
    def import_body(self, **over):
        body = {"new_space": {"id": "sp-9", "name": "Imported"}, "target_space_id": None,
                "folders": [{"id": "if-1", "name": "Reports"}], "collections": [{"id": "ic-1", "name": "Q3", "document_ids": [self.doc]}],
                "placements": [{"document_id": self.doc, "folder_id": "if-1"}]}
        return {**body, **over}

    def test_a_bundle_creates_its_space_folders_collections_and_placements_in_one_step(self):
        self.assertEqual(self.send(self.alice, "post", "/catalog/import", self.import_body()).status_code, 200)
        space = self.space(self.alice, space_id="sp-9")
        self.assertEqual(([f["name"] for f in space["folders"]], {d["id"]: d["folder"] for d in space["docs"]},
                          [(c["name"], c["documentIds"]) for c in space["collections"]]), (["Reports"], {self.doc: "if-1"}, [("Q3", [self.doc])]))
        self.assertEqual({d["id"]: d["folder"] for d in self.space(self.alice)["docs"]}, {self.doc: None}, "the source space is untouched")

    def test_a_bundle_can_go_into_an_existing_space(self):
        body = self.import_body(new_space=None, target_space_id="org")
        self.assertEqual(self.send(self.alice, "post", "/catalog/import", body).status_code, 200)
        self.assertEqual([f["id"] for f in self.space(self.alice)["folders"]], ["if-1"])

    def test_a_bundle_that_has_one_bad_part_creates_nothing_at_all(self):
        for label, body, status in (("a document that does not exist", self.import_body(placements=[{"document_id": "ghost", "folder_id": "if-1"}]), 404),
                                    ("a folder name used twice", self.import_body(folders=[{"id": "a", "name": "X"}, {"id": "b", "name": "x"}], placements=[]), 409),
                                    ("a space name already used", self.import_body(new_space={"id": "sp-9", "name": "my workspace"}), 409),
                                    ("a placement in a folder not in the bundle", self.import_body(placements=[{"document_id": self.doc, "folder_id": "nope"}]), 404),
                                    ("no space at all", self.import_body(new_space=None, target_space_id=None), 422),
                                    ("a space that does not exist", self.import_body(new_space=None, target_space_id="nope"), 404)):
            with self.subTest(label):
                self.assertEqual(self.send(self.alice, "post", "/catalog/import", body).status_code, status)
                self.assertEqual([s["id"] for s in self.catalog(self.alice)], ["org"])
                self.assertEqual(self.space(self.alice)["folders"], [])

    def test_sending_the_same_bundle_again_is_a_retry_and_adds_nothing(self):
        self.send(self.alice, "post", "/catalog/import", self.import_body())
        self.assertEqual(self.send(self.alice, "post", "/catalog/import", self.import_body()).status_code, 200)
        space = self.space(self.alice, space_id="sp-9")
        self.assertEqual((len(space["folders"]), len(space["collections"]), len(self.catalog(self.alice))), (1, 1, 2))

    def test_importing_into_a_team_needs_organize_and_never_reaches_another_workspace(self):
        body = self.import_body(new_space=None, target_space_id="org", placements=[{"document_id": self.t1, "folder_id": "if-1"}], collections=[])
        self.assertEqual(self.send(self.frank, "post", "/catalog/import", body, TEAM).status_code, 404)
        self.assertEqual(self.send(self.hana, "post", "/catalog/import", body, TEAM).status_code, 200)
        self.assertEqual(self.send(self.alice, "post", "/catalog/import", {**body, "placements": [{"document_id": self.t1, "folder_id": "if-1"}]}).status_code, 404,
                         "a team's document cannot be placed from my own workspace")

    # ---- who may change a team's catalog ------------------------------------------------------------------------------------------
    def test_content_managers_and_above_organize_a_team_and_chat_only_members_and_outsiders_cannot(self):
        for who, user, expected in (("erin", self.erin, 200), ("hana", self.hana, 200), ("frank", self.frank, 404), ("gus", self.gus, 404)):
            response = self.folder(user, f"by {who}", workspace=TEAM)
            with self.subTest(user=who):
                self.assertEqual(response.status_code, expected, response.text)
        self.assertEqual({f["name"] for f in self.space(self.frank, TEAM)["folders"]}, {"by erin", "by hana"}, "chat-only members can read it")

    def test_a_team_catalog_is_shared_by_its_members_and_separate_from_every_other_workspace(self):
        self.folder(self.hana, "Team folder", workspace=TEAM, id="tf-1")
        self.assertEqual([f["name"] for f in self.space(self.erin, TEAM)["folders"]], ["Team folder"])
        self.assertEqual(self.space(self.alice)["folders"], [])
        moved = self.send(self.hana, "put", "/catalog/placements", {"space_id": "org", "folder_id": "tf-1", "document_ids": [self.t1]}, workspace=TEAM)
        self.assertEqual(moved.status_code, 200)
        self.assertEqual({d["id"]: d["folder"] for d in self.space(self.frank, TEAM)["docs"]}, {self.t1: "tf-1", self.t2: None})

    def test_a_removed_member_cannot_change_the_catalog_on_the_very_next_request(self):
        self.assertEqual(self.folder(self.hana, "one", workspace=TEAM).status_code, 200)
        with db.as_service(), db._connect() as conn:
            conn.execute("UPDATE memberships SET state = 'removed' WHERE user_id = ?", (self.hana,))
        self.assertEqual(self.folder(self.hana, "two", workspace=TEAM).status_code, 404)
        self.assertEqual(self.send(self.hana, "put", "/catalog/placements", {"space_id": "org", "folder_id": None, "document_ids": [self.t1]}, TEAM).status_code, 404)

    # ---- races and clean-up -------------------------------------------------------------------------------------------------------
    def test_two_folders_with_one_name_created_at_once_leave_exactly_one(self):
        results, gate = [], threading.Barrier(2)
        def create(n):
            gate.wait()
            with db.as_personal(self.alice):
                try:
                    ops.create_folder(self.alice, f"id-{n}", "org", "Same")
                    results.append(200)
                except ops.CatalogError as e:
                    results.append(e.status)
        threads = [threading.Thread(target=create, args=(n,)) for n in (1, 2)]
        [t.start() for t in threads]
        [t.join() for t in threads]
        self.assertEqual(sorted(results), [200, 409])
        self.assertEqual(len(self.space(self.alice)["folders"]), 1)

    def test_deleting_a_document_takes_its_place_in_folders_and_collections_with_it(self):
        self.folder(self.alice, "Reports", id="f-1")
        self.send(self.alice, "put", "/catalog/placements", {"space_id": "org", "folder_id": "f-1", "document_ids": [self.doc]})
        self.send(self.alice, "post", "/catalog/collections", {"id": "c-1", "space_id": "org", "name": "Q3", "document_ids": [self.doc]})
        self.assertEqual(self.send(self.alice, "delete", f"/documents/{self.doc}").status_code, 200)
        space = self.space(self.alice)
        self.assertEqual((space["docs"], space["collections"][0]["documentIds"], len(space["folders"])), ([], [], 1))

    def test_an_upload_in_flight_never_appears_in_the_catalog(self):
        self.assertEqual([d["id"] for d in self.space(self.alice)["docs"]], [self.doc], "only documents that exist on the server are listed")


def db_rows(sql, params=()):
    with db._connect(owner=True) as conn:
        return [tuple(r) for r in conn.execute(sql, params).fetchall()]


if __name__ == "__main__":
    import unittest
    unittest.main()
