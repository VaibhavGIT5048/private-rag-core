"""Story A: a real upload into an organization, through the real route, catalog, job and ingest (only the parser, the embedder and the
vector index are stubs, as in tests/test_team_uploads.py). Settles that an organization behaves like any other non-personal workspace
where uploads are concerned, and that an upload that finishes after the organization closed leaves nothing behind."""
from unittest import mock

import APP.main as main_module
from APP import db
from tests.test_team_uploads import TeamUploadBase, owner_rows


class OrgUploads(TeamUploadBase):
    def setUp(self):
        super().setUp()
        self.owner, self.editor, self.reader = self.cm, self.cm2, self.member
        self.org_id = db.create_org(self.owner["id"], "Study Group")
        db.membership_join(self.org_id, self.editor["id"], "editor", actor=self.owner["id"])
        db.membership_join(self.org_id, self.reader["id"], "reader", actor=self.owner["id"])

    def up(self, user, **kw):
        return self.upload(user, workspace=self.org_id, **kw)

    def test_an_editor_uploads_and_the_organization_owns_the_document_and_lists_it_with_the_uploader(self):
        r = self.up(self.editor)
        self.assertEqual(r.status_code, 202, r.text)
        self.assertEqual(self.finish(self.editor, r)["status"], "succeeded")
        [(tenant, owner)] = owner_rows("SELECT tenant_id, owner_id FROM documents")
        self.assertEqual((tenant, owner), (self.org_id, self.editor["id"]))
        [row] = db.org_library(self.org_id)
        self.assertEqual(row["uploaded_by"]["email"], self.editor["email"])
        self.assertEqual(self.seen[0]["workspace_id"], self.org_id)
        self.assertGreater(self.storage(self.org_id)[0], 0)                                    # counted for the organization, not the editor
        self.assertEqual(self.storage(self.editor["id"])[0], 0)

    def test_a_reader_cannot_upload_and_nothing_is_started(self):
        r = self.up(self.reader)
        self.assertEqual(r.status_code, 404, r.text)
        self.assertEqual((self.seen, owner_rows("SELECT COUNT(*) FROM ingest_jobs"), self.reservations()), ([], [(0,)], []))

    def test_the_eleventh_document_is_refused_with_nothing_left_behind(self):
        for n in range(10):
            db.create_document(self.owner["id"], f"d{n}.pdf", pages=1, tenant_id=self.org_id)
        r = self.up(self.owner, key="org-upload-10-aaaa")
        self.assertEqual(r.status_code, 429, r.text)
        self.assertEqual(r.json()["limit_key"], "documents")
        self.assertEqual((owner_rows("SELECT COUNT(*) FROM documents WHERE tenant_id = ?", (self.org_id,)), self.reservations(self.org_id)), ([(10,)], []))

    def test_uploads_into_an_organization_use_the_uploaders_own_daily_upload_share(self):
        """A stated limit: the platform pool counts a person's uploads across all their workspaces (the per-member organization window
        comes with the shared workspace). Here the share runs out before the organization's 10 documents do."""
        codes = [self.up(self.owner, key=f"org-share-{n:02d}-aaaa").status_code for n in range(8)]
        self.assertEqual(codes[:4], [202] * 4)
        self.assertIn(429, codes)

    def test_an_upload_that_finishes_after_the_organization_closed_leaves_nothing_behind(self):
        held = []
        with mock.patch.object(main_module._ingest_pool, "submit", side_effect=held.append):
            r = self.up(self.editor, key="org-late-upload-aaaa")
            self.assertEqual(r.status_code, 202, r.text)
        db.transition_org(self.org_id, "close", actor=self.owner["id"])
        for job in held:
            job()                                                                              # the worker gets to it after the close
        self.drain()
        self.assertEqual(owner_rows("SELECT COUNT(*) FROM documents WHERE tenant_id = ?", (self.org_id,)), [(0,)])
        self.assertEqual(owner_rows("SELECT status FROM ingest_jobs"), [("failed",)])
        self.assertEqual(self.reservations(self.org_id), [])
        self.assertEqual(owner_rows("SELECT COUNT(*) FROM ledger_entries WHERE workspace_id = ? AND state = 'reserved'", (self.org_id,)), [(0,)])
