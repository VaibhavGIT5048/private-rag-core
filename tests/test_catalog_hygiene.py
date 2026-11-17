"""Epic 03, T3.1.2: name and id hygiene, a read that writes nothing, a document that vanishes mid-call, a collection retried with other members.

Pen-test findings 8, 10, 11 and 12. Runs with service mode off, each test in its own schema (see tests.test_isolation)."""
import unicodedata
import uuid
from unittest import mock
from urllib.parse import quote

from APP import db
from APP.accounts import catalog_ops as ops
from APP.accounts import catalog_store as store
from tests.test_isolation import World

TEAM = "ws-catalog-hygiene"


def rows(sql, params=()):
    with db._connect(owner=True) as conn:
        return [tuple(r) for r in conn.execute(sql, params).fetchall()]


class Hygiene(World):
    def setUp(self):
        super().setUp()
        with db.as_tenant(self.alice):
            self.finish_the_upload_job()
            store.migrate(self.alice)

    def send(self, user, method, path, body=None, workspace=None):
        headers = {**self.headers(user), **({"X-Citely-Workspace": workspace} if workspace else {})}
        return getattr(self.client, method)(path, headers=headers, **({"json": body} if body is not None else {}))

    def folder(self, name, id=None):
        return self.send(self.alice, "post", "/catalog/folders", {"id": id or uuid.uuid4().hex[:12], "space_id": "org", "name": name})

    # ---- names (unit) -------------------------------------------------------------------------------------------------------
    def test_a_name_with_no_visible_character_or_a_control_or_direction_character_is_refused(self):
        invisible = ["​", "‍", "⁠", "﻿", "­", "͏", "᠎", "ㅤ", "ﾠ", "ᅟ", "ᅠ", "⠀", "️"]
        controls = ["a‮b", "a⁦b", "a‏b", "a؜b", "a b", "a b", "a\u0085b", "a\x00b", "a\x7fb", "a\tb", "a​b", "a\ud800b"]
        for bad in invisible + controls + ["", "   ", "　"]:
            with self.subTest(name=repr(bad)), self.assertRaises(ops.CatalogError) as caught:
                ops._name(bad)
            self.assertEqual(caught.exception.status, 422)

    def test_names_in_any_script_with_spaces_are_kept_and_stored_composed(self):
        for good in ("Café", "Rapports 2026", "日本語のフォルダ", "Привет мир", "📁 Docs", "x" * 120, "😀" * 120, "O'Brien & Sons"):
            self.assertEqual(ops._name(good), unicodedata.normalize("NFC", good))
        self.assertEqual(ops._name("Café"), "Café")
        with self.assertRaises(ops.CatalogError):
            ops._name("😀" * 121)

    def test_a_category_label_may_be_empty_but_has_the_same_character_rules(self):
        self.assertEqual(ops._label(""), "")
        self.assertEqual(ops._label("  Invoices "), "Invoices")
        for bad in ("​", "a‮b", "a b", "x" * 81, "ㅤ", "​" * 10, 5, None):
            with self.subTest(label=repr(bad)), self.assertRaises(ops.CatalogError):
                ops._label(bad)

    # ---- names (stored) -----------------------------------------------------------------------------------------------------
    def test_a_name_that_is_the_same_after_normalising_and_lowercasing_is_a_duplicate_in_every_kind(self):
        self.assertEqual(self.folder("Café").status_code, 200)
        self.assertEqual(self.folder("Café").status_code, 409)
        self.assertEqual(self.folder("CAFÉ").status_code, 409)
        self.assertEqual(self.folder("Reports").status_code, 200)
        self.assertEqual(self.folder("Ｒeports").status_code, 409)
        coll = {"space_id": "org", "document_ids": []}
        self.assertEqual(self.send(self.alice, "post", "/catalog/collections", {"id": "c1", "name": "Café", **coll}).status_code, 200)
        self.assertEqual(self.send(self.alice, "post", "/catalog/collections", {"id": "c2", "name": "Café", **coll}).status_code, 409)
        self.assertEqual(self.send(self.alice, "post", "/catalog/spaces", {"id": "s1", "name": "Hub"}).status_code, 200)
        self.assertEqual(self.send(self.alice, "post", "/catalog/spaces", {"id": "s2", "name": "Ｈub"}).status_code, 409)
        self.assertEqual(self.send(self.alice, "patch", "/catalog/spaces/s1", {"name": "My workspace"}).status_code, 409)

    def test_the_stored_name_is_trimmed_and_composed(self):
        self.assertEqual(self.folder("  Café  ", id="f1").status_code, 200)
        self.assertEqual(rows("SELECT name FROM catalog_folders WHERE folder_id = 'f1'"), [("Café",)])

    # ---- ids ----------------------------------------------------------------------------------------------------------------
    def test_an_id_with_a_trailing_newline_or_only_dots_is_refused(self):
        for bad in ("f\n", ".", "..", "", "a" * 65, "a b", "é"):
            with self.subTest(id=repr(bad)), self.assertRaises(ops.CatalogError) as caught:
                ops._id(bad)
            self.assertEqual(caught.exception.status, 422)
        for good in ("f1", "a.b", "...x", "a:b_c-d", "a" * 64, str(uuid.uuid4())):
            self.assertEqual(ops._id(good), good)

    def test_the_upload_form_ids_refuse_a_trailing_newline(self):
        for fields in ({"space_id": "org\n"}, {"folder_id": "f1\n"}, {"space_id": "org", "folder_id": "a\n"}):
            r = self.client.post("/ingest/async", headers=self.headers(self.alice), data=fields, files={"file": ("r.docx", b"BODY " * 200, "application/octet-stream")})
            self.assertEqual(r.status_code, 422, (fields, r.text[:100]))

    def test_a_nul_or_odd_id_in_a_url_is_a_4xx_not_a_500(self):
        for template, method, body in (("/catalog/spaces/{}", "patch", {"name": "N"}), ("/catalog/folders/{}", "delete", None),
                                       ("/catalog/collections/{}", "put", {"name": "N"}), ("/catalog/collections/{}", "delete", None),
                                       ("/catalog/collections/{}/documents", "post", {"document_ids": []}),
                                       ("/documents/{}/category", "patch", {"label": "x"})):
            for value in ("%00", "a%00b", "%ED%A0%80"):
                with self.subTest(route=template, value=value):
                    r = self.send(self.alice, method, template.format(value), body)
                    if "00" in value:
                        self.assertIn(r.status_code, (404, 422), r.text[:100])
                    else:
                        self.assertLess(r.status_code, 500, r.text[:100])         # a delete of an id that is not there is a 200, by design

    def test_a_folder_id_the_old_browser_wrote_can_still_be_deleted(self):
        weird = "é\n" + "x" * 100
        with db.as_tenant(self.alice):
            ops.create_space(self.alice, "s9", "S9")
        with db._connect(owner=True) as conn:
            conn.execute("INSERT INTO catalog_folders (tenant_id, folder_id, space_id, owner_id, name, sort_order) VALUES (?, ?, 's9', ?, 'Old', 0)",
                         (self.alice, weird, self.alice))
        r = self.send(self.alice, "delete", "/catalog/folders/" + quote(weird, safe=""))
        self.assertEqual((r.status_code, r.json()), (200, {"deleted": True}))

    # ---- a read writes nothing ----------------------------------------------------------------------------------------------
    def test_opening_a_team_catalog_that_has_no_space_yet_writes_nothing_and_shows_the_default_space(self):
        with db.as_service(), db._connect() as conn:
            self.erin = self.person("erin@example.com")
            conn.execute("INSERT INTO workspaces (id, kind, name, state, created_at) VALUES (?, 'team', 'T', 'active', 'now')", (TEAM,))
            conn.execute("INSERT INTO memberships (workspace_id, user_id, role, state) VALUES (?, ?, 'member', 'active')", (TEAM, self.erin))
        body = self.send(self.erin, "get", "/catalog", workspace=TEAM).json()
        space = body["catalog"]["orgs"][0]["spaces"]
        self.assertEqual([(s["id"], s["name"], s["docs"], s["folders"], s["collections"]) for s in space], [("org", "My workspace", [], [], [])])
        self.assertEqual(rows("SELECT * FROM catalog_spaces WHERE tenant_id = ?", (TEAM,)), [])

    def test_the_default_space_is_still_written_when_someone_who_may_organize_acts(self):
        with db.as_service(), db._connect() as conn:
            self.hana = self.person("hana@example.com")
            conn.execute("INSERT INTO workspaces (id, kind, name, state, created_at) VALUES (?, 'team', 'T', 'active', 'now')", (TEAM,))
            conn.execute("INSERT INTO memberships (workspace_id, user_id, role, state) VALUES (?, ?, 'content_manager', 'active')", (TEAM, self.hana))
        r = self.send(self.hana, "post", "/catalog/folders", {"id": "f1", "space_id": "org", "name": "F"}, workspace=TEAM)
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(rows("SELECT space_id FROM catalog_spaces WHERE tenant_id = ?", (TEAM,)), [("org",)])

    # ---- a document that vanishes between the check and the write -----------------------------------------------------------
    def vanishing(self):
        real = ops._place

        def delete_first(conn, tenant, user_id, doc_id, space_id, folder_id):
            with db.as_tenant(self.alice):
                db.delete_document(doc_id, self.alice)
            return real(conn, tenant, user_id, doc_id, space_id, folder_id)
        return mock.patch.object(ops, "_place", delete_first)

    def test_a_document_deleted_before_it_is_placed_is_a_404_and_the_whole_call_is_undone(self):
        with self.vanishing():
            r = self.send(self.alice, "put", "/catalog/placements", {"space_id": "org", "folder_id": None, "document_ids": [self.doc]})
            self.assertEqual((r.status_code, r.json()["detail"]), (404, "Document not found"))
            r = self.send(self.alice, "post", "/catalog/folders", {"id": "f1", "space_id": "org", "name": "Sel", "document_ids": [self.doc]})
            self.assertEqual((r.status_code, r.json()["detail"]), (404, "Document not found"))
        self.assertEqual(rows("SELECT COUNT(*) FROM catalog_folders WHERE tenant_id = ?", (self.alice,)), [(0,)])

    def test_a_document_deleted_before_it_joins_a_collection_or_an_import_is_a_404(self):
        real = ops._add_members

        def delete_first(conn, tenant, user_id, collection_id, ids):
            with db.as_tenant(self.alice):
                db.delete_document(ids[0], self.alice)
            return real(conn, tenant, user_id, collection_id, ids)
        with mock.patch.object(ops, "_add_members", delete_first):
            r = self.send(self.alice, "post", "/catalog/collections", {"id": "c1", "space_id": "org", "name": "C", "document_ids": [self.doc]})
            self.assertEqual((r.status_code, r.json()["detail"]), (404, "Document not found"))
        self.assertEqual(rows("SELECT COUNT(*) FROM catalog_collections WHERE tenant_id = ?", (self.alice,)), [(0,)])

    def test_a_folder_deleted_before_the_placement_is_a_404_about_the_folder_not_the_document(self):
        self.assertEqual(self.folder("F", id="f1").status_code, 200)
        real = ops._place

        def drop_folder(conn, tenant, user_id, doc_id, space_id, folder_id):
            with db._connect() as other:
                other.execute("DELETE FROM catalog_folders WHERE tenant_id = ? AND folder_id = 'f1'", (tenant,))
            return real(conn, tenant, user_id, doc_id, space_id, folder_id)
        with mock.patch.object(ops, "_place", drop_folder), db.as_tenant(self.alice):
            with self.assertRaises(ops.CatalogError) as caught:
                ops.move_documents(self.alice, "org", "f1", [self.doc])
        self.assertEqual((caught.exception.status, caught.exception.message), (404, "That folder no longer exists."))

    # ---- a collection retried with other members ----------------------------------------------------------------------------
    def test_a_collection_retried_with_other_members_is_a_409_and_with_the_same_members_a_no_op(self):
        with db.as_tenant(self.alice):
            second = db.create_document(self.alice, "second.pdf", pages=1)
        make = lambda ids, name="C": self.send(self.alice, "post", "/catalog/collections",
                                              {"id": "c1", "space_id": "org", "name": name, "document_ids": ids})
        self.assertEqual(make([self.doc]).status_code, 200)
        self.assertEqual(make([self.doc]).status_code, 200)
        again = make([self.doc, second])
        self.assertEqual((again.status_code, again.json()["detail"]), (409, "That id is already used."))
        self.assertEqual(make([]).status_code, 409)
        self.assertEqual(make([self.doc], name="Other").status_code, 409)
        self.assertEqual(rows("SELECT document_id FROM catalog_collection_documents WHERE tenant_id = ?", (self.alice,)), [(self.doc,)])

    def test_a_bundle_sent_twice_is_still_a_no_op_but_with_other_members_is_a_409(self):
        body = {"target_space_id": "org", "collections": [{"id": "ic", "name": "Coll", "document_ids": [self.doc]}]}
        self.assertEqual(self.send(self.alice, "post", "/catalog/import", body).status_code, 200)
        self.assertEqual(self.send(self.alice, "post", "/catalog/import", body).status_code, 200)
        body["collections"][0]["document_ids"] = []
        self.assertEqual(self.send(self.alice, "post", "/catalog/import", body).status_code, 409)

    # ---- a database that still has the old indexes ---------------------------------------------------------------------------
    def test_the_schema_replaces_the_old_name_indexes_and_can_be_applied_again(self):
        with db._connect(owner=True) as conn:
            conn.execute("CREATE UNIQUE INDEX idx_catalog_folders_name ON catalog_folders (tenant_id, space_id, lower(name))")
            conn.executescript(store.SCHEMA)
            conn.executescript(store.SCHEMA)
        names = {r[0] for r in rows("SELECT indexname FROM pg_indexes WHERE schemaname = current_schema() AND indexname LIKE 'idx_catalog_%_name%'")}
        self.assertEqual(names, {"idx_catalog_spaces_name_nfkc", "idx_catalog_folders_name_nfkc", "idx_catalog_collections_name_nfkc"})
