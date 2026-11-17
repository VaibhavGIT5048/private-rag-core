"""Epic 03, T3.1.2 (stage 5): an upload carries its destination (docs/EPIC3-3.1-DESIGN.md, section 16).

The destination (space and folder) is stored on the upload job when it is created, so a reload during the upload cannot lose it,
and the document is placed in the same transaction that marks it ready. A destination that no longer exists (a folder deleted
meanwhile) or that is not available to the person (their folders have not moved yet) never fails the upload: the document lands at
the root of the default space, where nothing is lost. Runs with service mode off."""
import threading

from APP import db
from APP.accounts import catalog_store as store
from tests.test_isolation import World

DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


class UploadDestination(World):
    def setUp(self):
        super().setUp()
        with db.as_personal(self.alice):
            self.finish_the_upload_job()
            store.migrate(self.alice)
        self.send_catalog("post", "/catalog/folders", {"id": "f-1", "space_id": "org", "name": "Reports"})

    def send_catalog(self, method, path, body, user=None):
        return getattr(self.client, method)(path, headers=self.headers(user or self.alice), json=body)

    def upload(self, user=None, **fields):
        return self.client.post("/ingest/async", headers=self.headers(user or self.alice), data=fields,
                                files={"file": ("report.docx", b"UPLOAD-BODY " * 200, DOCX)})

    def finish(self, job_id, user=None):
        for _ in range(200):
            status = self.client.get(f"/ingest/jobs/{job_id}", headers=self.headers(user or self.alice)).json()
            if status["status"] in ("succeeded", "failed"):
                return status
            threading.Event().wait(0.05)
        self.fail("the job did not finish")

    def placements(self, user=None):
        with db._connect(owner=True) as conn:
            return {r[0]: (r[1], r[2]) for r in conn.execute(
                "SELECT document_id, space_id, folder_id FROM catalog_placements WHERE tenant_id = ?", (user or self.alice,)).fetchall()}

    def test_a_document_uploaded_to_a_folder_lands_in_it(self):
        job = self.upload(space_id="org", folder_id="f-1")
        self.assertEqual(job.status_code, 202)
        done = self.finish(job.json()["job_id"])
        self.assertEqual(done["status"], "succeeded", done)
        new = done["result"]["document_id"]
        self.assertEqual(self.placements()[new], ("org", "f-1"))
        space = self.client.get("/catalog", headers=self.headers(self.alice)).json()["catalog"]["orgs"][0]["spaces"][0]
        self.assertEqual({d["id"]: d["folder"] for d in space["docs"]}[new], "f-1")

    def test_the_destination_is_stored_on_the_job_so_a_reload_cannot_lose_it(self):
        job = self.upload(space_id="org", folder_id="f-1").json()["job_id"]
        with db._connect(owner=True) as conn:
            self.assertEqual(tuple(conn.execute("SELECT space_id, folder_id FROM ingest_jobs WHERE id = ?", (job,)).fetchone()), ("org", "f-1"))
        self.finish(job)

    def test_an_upload_with_no_destination_lands_at_the_root_with_no_row(self):
        done = self.finish(self.upload().json()["job_id"])
        self.assertEqual(done["status"], "succeeded")
        self.assertNotIn(done["result"]["document_id"], self.placements())

    def test_a_folder_that_was_deleted_meanwhile_does_not_fail_the_upload(self):
        done = self.finish(self.upload(space_id="org", folder_id="gone").json()["job_id"])
        self.assertEqual(done["status"], "succeeded", done)
        self.assertEqual(self.placements()[done["result"]["document_id"]], ("org", None), "it lands at the root of the space it was sent to")

    def test_a_retry_with_the_same_upload_id_keeps_the_first_destination_and_makes_one_document(self):
        first = self.upload(client_upload_id="row-1", space_id="org", folder_id="f-1").json()["job_id"]
        again = self.upload(client_upload_id="row-1").json()["job_id"]
        self.assertEqual(first, again)
        done = self.finish(first)
        self.assertEqual(done["status"], "succeeded", done)
        self.assertEqual(self.placements()[done["result"]["document_id"]], ("org", "f-1"))

    def test_an_invalid_destination_is_refused_before_anything_is_stored(self):
        for fields in ({"space_id": "x" * 65}, {"folder_id": "a b"}, {"folder_id": "x" * 65}):
            self.assertEqual(self.upload(**fields).status_code, 422, fields)

    def test_someone_whose_folders_have_not_moved_still_uploads_and_it_lands_at_the_root(self):
        done = self.finish(self.upload(user=self.bob, space_id="org", folder_id="f-1").json()["job_id"], user=self.bob)
        self.assertEqual(done["status"], "succeeded", done)
        self.assertEqual(self.placements(self.bob), {})
        self.assertEqual(self.client.get("/catalog", headers=self.headers(self.bob)).json()["mode"], "legacy")


if __name__ == "__main__":
    import unittest
    unittest.main()
