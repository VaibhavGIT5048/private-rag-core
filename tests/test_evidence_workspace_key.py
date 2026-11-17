"""Epic 03: the evidence store files and finds a document's evidence by its WORKSPACE.

`evidence_files.owner_id` is the person who created the file (it keeps that meaning and the insert rule that checks it), and
`evidence_files.tenant_id` is the workspace. The key every store function and every route is handed is the workspace's id, so
the store's reads must filter on `tenant_id`: for a personal workspace the two columns are the same string (nothing changes),
for a team document the creator's id is a different string and matched nothing before. `queue_evidence` is the route that used
to pass the asking user's id as that key.

A team upload does not exist until story 3.2 (the upload dependency refuses it with a 403), so the route test overrides that
one gate, exactly as 3.2 will lift it, and nothing else."""
import json
import os
import uuid
from pathlib import Path
from unittest import mock

from fastapi import Depends

from APP import db
from APP.auth import get_current_user
from APP.extraction import inventory, store
from APP.main import app
from tests.test_isolation import World


class WorkspaceKey(World):
    TEAM, OTHER = "ws-evidence-team", "ws-evidence-other"

    def setUp(self):
        super().setUp()
        with db.as_service():
            self.erin, self.hana = self.person("erin-ev@example.com"), self.person("hana-ev@example.com")
            with db._connect() as conn:
                for ws in (self.TEAM, self.OTHER):
                    conn.execute("INSERT INTO workspaces (id, kind, name, state, created_at) VALUES (?, 'team', ?, 'active', 'now')", (ws, ws))
                for user, role in ((self.erin, "owner"), (self.hana, "content_manager")):
                    conn.execute("INSERT INTO memberships (workspace_id, user_id, role, state) VALUES (?, ?, ?, 'active')", (self.TEAM, user, role))
        with db.as_tenant(self.TEAM, self.erin):
            self.tdoc = db.create_document(self.erin, "team.docx", pages=1, tenant_id=self.TEAM)
        self.service._save_page_texts(self.TEAM, self.tdoc, {1: "TEAM page one"})

    def columns(self, document=None):
        with db.as_service(), db._connect() as conn:
            return [dict(r) for r in conn.execute("SELECT owner_id, tenant_id FROM evidence_files WHERE document_id = ?", (document or self.tdoc,))]

    def register_as_erin(self):
        with db.as_tenant(self.TEAM, self.erin):
            return self.service.backfill_evidence(self.TEAM, self.tdoc, creator=self.erin)

    def test_a_team_documents_evidence_is_found_by_the_workspace_key_and_by_no_other_key(self):
        self.assertTrue(self.register_as_erin())
        self.assertEqual(self.columns(), [{"owner_id": self.erin, "tenant_id": self.TEAM}], "the creator is kept; the workspace is the key")
        with db.as_tenant(self.TEAM, self.hana):                        # a teammate asks: the same key, whoever asks
            self.assertEqual(store.status(self.TEAM, self.tdoc)["state"], "complete")
            self.assertEqual([r["text"] for r in store.records(self.TEAM, self.tdoc)], ["TEAM page one"])
            self.assertEqual(store.revision(self.TEAM, self.tdoc), 0)
        for wrong in (self.OTHER, self.erin, self.hana):                # another workspace, the creator's id, a teammate's id
            with self.subTest(key=wrong):
                self.assertEqual(store.status(wrong, self.tdoc), {"revision": 0, "state": "not_started", "regions": []})
                self.assertEqual(store.records(wrong, self.tdoc), [])
                self.assertFalse(store.has_inventory(wrong, self.tdoc))
                self.assertIsNone(store.record_for_page(wrong, self.tdoc, 1, ""))
                self.assertEqual(store.revision(wrong, self.tdoc), 0)

    def test_has_inventory_and_the_published_revision_follow_the_workspace(self):
        self.register_as_erin()
        with db.as_tenant(self.TEAM, self.erin):
            self.assertFalse(store.has_inventory(self.TEAM, self.tdoc), "backfilled page text alone is not an inventory")
        with db.as_tenant(self.TEAM, self.erin):
            store.mark_inventoried(self.tdoc)
            self.assertTrue(store.has_inventory(self.TEAM, self.tdoc))
            self.assertFalse(store.has_inventory(self.OTHER, self.tdoc))
            with self.assertRaises(RuntimeError):
                store.publish(self.OTHER, self.tdoc, 0)                 # another workspace cannot publish this document's evidence
            self.assertEqual(store.revision(self.TEAM, self.tdoc), 0)
            store.publish(self.TEAM, self.tdoc, 0)
            self.assertEqual(store.revision(self.TEAM, self.tdoc), 1)

    def test_the_worker_is_told_the_workspace_to_publish_under_not_the_creator(self):
        self.register_as_erin()
        with db.as_service():
            region = store.add_region(self.tdoc, "v", {"format": "pdf", "page": 1}, asset_hash="abc", asset_path="/x.png")
            job = store.claim()
            self.assertEqual(job["region_id"], region)
            store.finish(job, "indexed_pending")
            self.assertEqual(store.documents_ready_to_publish(now=job["updated"] + 1000), [(self.TEAM, self.tdoc)])

    def test_a_personal_document_is_filed_exactly_as_before(self):
        # Alice's own document: the creator and the workspace are the same string, so the key means the same thing either way.
        with db.as_personal(self.alice):
            self.assertTrue(self.service.backfill_evidence(self.alice, self.doc))
        self.assertEqual(self.columns(self.doc), [{"owner_id": self.alice, "tenant_id": self.alice}])
        with db.as_personal(self.alice):
            self.assertEqual(store.status(self.alice, self.doc)["state"], "complete")
            self.assertTrue(store.records(self.alice, self.doc))
        self.assertEqual(store.status(self.erin, self.doc)["state"], "not_started")

    # ---- the route -------------------------------------------------------------------------------------------------------
    def post_as(self, user):
        """POST /documents/{id}/evidence for the team document as `user`, with the one gate story 3.2 lifts (the 403 for an upload
        into a shared workspace) replaced by what it does after it: bind the user to the workspace."""
        route = next(r for r in app.routes if getattr(r, "path", "") == "/documents/{document_id}/evidence" and "POST" in r.methods)
        gate = next(d.call for d in route.dependant.dependencies if getattr(d.call, "__authz__", None) == ("upload", "document", "document_id"))

        async def open_gate(current_user=Depends(get_current_user)):      # like the real gate, after the sign-in binds the personal workspace
            db.bind_workspace(user, self.TEAM)

        app.dependency_overrides[gate] = open_gate
        self.addCleanup(app.dependency_overrides.pop, gate, None)
        folder = Path(self.service._page_texts_path(self.TEAM, self.tdoc)).parent
        raw = folder / "original.docx"
        raw.write_bytes(b"raw bytes")
        with db._connect(owner=True) as conn:
            conn.execute("UPDATE documents SET original_path = ? WHERE id = ?", (str(raw), self.tdoc))
        with mock.patch.dict(os.environ, {"EVIDENCE_ENRICHMENT": "true"}), \
                mock.patch.object(self.service, "_load_document_artifacts", return_value=("", None, [])), \
                mock.patch("APP.extraction.inventory.inspect", return_value=inventory.Inventory(1)) as inspected:
            response = self.client.post(f"/documents/{self.tdoc}/evidence", headers={**self.headers(user), "X-Citely-Workspace": self.TEAM})
        return response, inspected

    def test_queue_evidence_for_a_team_document_files_and_reads_everything_under_the_workspace(self):
        first, inspected = self.post_as(self.erin)
        self.assertEqual(first.status_code, 200, first.text)
        self.assertEqual(first.json()["state"], "complete")
        self.assertEqual(self.columns(), [{"owner_id": self.erin, "tenant_id": self.TEAM}])
        with db.as_tenant(self.TEAM, self.hana):
            self.assertTrue(store.has_inventory(self.TEAM, self.tdoc))
            self.assertEqual([r["text"] for r in store.records(self.TEAM, self.tdoc)], ["TEAM page one"], "the page text was backfilled under the workspace")
        # A teammate asking again finds what the first one filed: nothing is inspected or registered twice, and her answer is the
        # document's status, not "not started".
        again, inspected_again = self.post_as(self.hana)
        self.assertEqual(again.status_code, 200, again.text)
        self.assertEqual(again.json()["state"], "complete")
        inspected_again.assert_not_called()
        self.assertEqual(self.columns(), [{"owner_id": self.erin, "tenant_id": self.TEAM}])
