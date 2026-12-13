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


class UploadCollections(UploadDestination):
    """An upload also names the collections it joins (2026-12-11). The server adds the document to them in the same step that makes it
    ready, so closing the tab, or losing the connection, after the upload started can no longer leave it out of its collection."""
    def setUp(self):
        super().setUp()
        for cid, name in (("c-1", "Reading"), ("c-2", "Exam")):
            made = self.send_catalog("post", "/catalog/collections", {"id": cid, "space_id": "org", "name": name, "document_ids": []})
            self.assertEqual(made.status_code, 200, made.text)

    def members(self, collection, user=None):
        with db._connect(owner=True) as conn:
            return [r[0] for r in conn.execute("SELECT document_id FROM catalog_collection_documents WHERE tenant_id = ? AND collection_id = ? "
                                               "ORDER BY sort_order", (user or self.alice, collection)).fetchall()]

    def test_a_document_uploaded_into_collections_joins_every_one_of_them_by_the_time_it_is_ready(self):
        done = self.finish(self.upload(space_id="org", collection_id=["c-1", "c-2"]).json()["job_id"])
        self.assertEqual(done["status"], "succeeded", done)
        new = done["result"]["document_id"]
        self.assertEqual((self.members("c-1"), self.members("c-2")), ([new], [new]))

    def test_it_joins_at_the_end_after_what_is_already_there(self):
        first = self.finish(self.upload(collection_id="c-1").json()["job_id"])["result"]["document_id"]
        second = self.finish(self.upload(collection_id="c-1").json()["job_id"])["result"]["document_id"]
        self.assertEqual(self.members("c-1"), [first, second])

    def test_the_collections_are_stored_on_the_job_and_a_retry_keeps_the_first_ones(self):
        first = self.upload(client_upload_id="row-7", collection_id="c-1").json()["job_id"]
        again = self.upload(client_upload_id="row-7", collection_id="c-2").json()["job_id"]
        self.assertEqual(first, again)
        done = self.finish(first)
        self.assertEqual((self.members("c-1"), self.members("c-2")), ([done["result"]["document_id"]], []))

    def test_a_collection_deleted_meanwhile_does_not_fail_the_upload_and_the_others_still_apply(self):
        job = self.upload(collection_id=["c-1", "c-2"]).json()["job_id"]
        self.client.delete("/catalog/collections/c-1", headers=self.headers(self.alice))
        done = self.finish(job)
        self.assertEqual(done["status"], "succeeded", done)
        self.assertEqual(self.members("c-2"), [done["result"]["document_id"]])

    def test_a_collection_deleted_while_the_document_joins_it_is_skipped_not_a_failed_upload(self):
        """The delete is still uncommitted when the upload finishes, so the join reads the collection, waits on its row and must skip it
        once the delete commits (CI, 2026-12-13: a foreign-key violation failed the upload)."""
        with db.as_personal(self.alice):
            doc = db.create_document(self.alice, "race.docx", status="ingesting", tenant_id=self.alice)
        outcome = {}

        def finish():
            try:
                with db.as_personal(self.alice):
                    outcome["ready"] = db.finish_ingest(doc, self.alice, reservation_id=None, original_path=None, original_bytes=None,
                                                        original_sha256=None, original_extraction_version=None,
                                                        destination=("org", None, ["c-1", "c-2"]))
            except Exception as error:   # reported by the assertion below
                outcome["error"] = error

        worker = threading.Thread(target=finish)
        with db._connect(owner=True) as deleting:
            deleting.execute("DELETE FROM catalog_collections WHERE tenant_id = ? AND collection_id = 'c-1'", (self.alice,))
            deleter = deleting.execute("SELECT pg_backend_pid()").fetchone()[0]
            worker.start()
            with db._connect(owner=True) as watch:
                for _ in range(200):   # until the finishing transaction waits on the delete (the collection row is the only one it holds)
                    if watch.execute("SELECT COUNT(*) FROM pg_stat_activity WHERE ? = ANY(pg_blocking_pids(pid))", (deleter,)).fetchone()[0]:
                        break
                    threading.Event().wait(0.02)
                else:
                    self.fail(f"the finishing transaction never waited on the deleted collection: {outcome}")
        worker.join(10)
        self.assertEqual(outcome, {"ready": True})
        self.assertEqual((self.members("c-1"), self.members("c-2")), ([], [doc]))

    def test_somebody_elses_collection_and_an_unknown_one_are_ignored(self):
        with db.as_personal(self.bob):
            store.migrate(self.bob)
        self.send_catalog("post", "/catalog/collections", {"id": "bob-c", "space_id": "org", "name": "Bobs", "document_ids": []}, user=self.bob)
        done = self.finish(self.upload(collection_id=["bob-c", "nope"]).json()["job_id"])
        self.assertEqual(done["status"], "succeeded", done)
        self.assertEqual(self.members("bob-c", self.bob), [])
        with db._connect(owner=True) as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM catalog_collection_documents WHERE collection_id IN ('bob-c', 'nope')").fetchone()[0], 0)

    def test_a_bad_collection_id_or_too_many_are_refused_before_anything_is_stored(self):
        for fields in ({"collection_id": "a b"}, {"collection_id": "x" * 65}, {"collection_id": [f"c{i}" for i in range(21)]}):
            self.assertEqual(self.upload(**fields).status_code, 422, str(fields)[:60])
        with db._connect(owner=True) as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM ingest_jobs WHERE collection_ids IS NOT NULL").fetchone()[0], 0)

    def test_a_sample_can_join_collections_the_same_way(self):
        from APP import admin as admin_api
        from unittest.mock import patch
        import tempfile, os
        path = tempfile.NamedTemporaryFile(prefix="sample-", delete=False); path.write(b"SAMPLE-BODY " * 200); path.close()
        with patch.object(admin_api, "spool_sample", return_value=(path.name, "sample.txt")):
            job = self.client.post("/samples/s1/use?collection_id=c-1&collection_id=c-2", headers=self.headers(self.alice))
        self.assertEqual(job.status_code, 202, job.text)
        done = self.finish(job.json()["job_id"])
        self.assertEqual(done["status"], "succeeded", done)
        self.assertEqual((self.members("c-1"), self.members("c-2")), ([done["result"]["document_id"]],) * 2)


if __name__ == "__main__":
    import unittest
    unittest.main()
