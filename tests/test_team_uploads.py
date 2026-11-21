"""Epic 03, story 3.2, T3.2.6 part a: uploads work in a shared workspace, against the workspace's storage cap.

The person who uploaded (documents.owner_id) is kept apart from the workspace that owns the document (documents.tenant_id and
the key the files, index and storage are filed under). Storage is counted per workspace; the cap is the workspace's own
storage_mb entitlement; the refusal is a real HTTP 413 BEFORE the 202, with the contract's body (docs/EPIC3-3.2-API.md) and
nothing left behind (no job, no reservation, no spool, the upload count given back).

Runs against a real PostgreSQL. The parser, the embedder and the vector index are stubs (as in tests/test_originals.py); the
ingest, the storage ledger, the job store and the routes are the real ones."""
import glob
import os
import tempfile
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from fastapi.testclient import TestClient
from langchain_core.documents import Document

from APP import db
from APP.accounts import usage
from APP.main import app
from APP.ops import jobs
from APP.rag import originals
from APP.rag.service import RAGService
from tests.test_admin import Base

MB = 1024 * 1024
TEAM = "ws-team-uploads"
LIMITS = {"enabled": True, "uploads": 100, "questions": 100, "period": "total", "daily_uploads": 100,
          "daily_questions": 100, "max_upload_mb": 10, "max_pages": 200}
BODY = "Storage refusals are explained to the person. " * 20


def owner_rows(sql, params=()):
    with db._connect(owner=True) as conn:
        return [tuple(r) for r in conn.execute(sql, params).fetchall()]


class TeamUploadBase(Base):
    def setUp(self):
        super().setUp()
        usage.save_settings(LIMITS)
        self.cwd = os.getcwd()
        os.chdir(self.tmp)                                     # data/documents/... is relative
        self.addCleanup(os.chdir, self.cwd)
        for target, value in (("ORIGINALS_ENABLED", True), ("ORIGINALS_MAX_BYTES_PER_OWNER", 50 * MB)):
            p = mock.patch.object(originals, target, value)
            p.start()
            self.addCleanup(p.stop)
        self.build = mock.patch("APP.rag.service.build_hybrid_indices")
        self.build.start()
        self.addCleanup(self.build.stop)
        gate = mock.patch("APP.rag.service.apply_quality_gate", side_effect=lambda chunks, **kw: [
            c.__class__(page_content=c.page_content, metadata={**c.metadata, "passed_gate": True}) for c in chunks])
        gate.start()
        self.addCleanup(gate.stop)
        self.real = self.make_service()
        self.seen = []                                        # the keyword arguments of every ingest the route started
        self.service.ingest.side_effect = self.spy
        self.cm = self.user("manager@example.org")
        self.cm2 = self.user("manager2@example.org")
        self.member = self.user("plain@example.org")
        with db.as_service(), db._connect() as conn:
            conn.execute("INSERT INTO workspaces (id, kind, name, state, created_at) VALUES (?, 'team', ?, 'active', 'now')", (TEAM, TEAM))
            for user, role in ((self.cm, "content_manager"), (self.cm2, "content_manager"), (self.member, "member")):
                conn.execute("INSERT INTO memberships (workspace_id, user_id, role, state) VALUES (?, ?, ?, 'active')", (TEAM, user["id"], role))
        self.addCleanup(self.drain)
        self.spools = set(glob.glob(os.path.join(tempfile.gettempdir(), "citely-upload-*")))

    def make_service(self):
        s = RAGService.__new__(RAGService)
        s.settings = SimpleNamespace(qdrant_collection="test")
        s.qdrant = mock.Mock()
        s.embedding_provider = mock.Mock()
        s._load_upload_to_docs = lambda filename, raw: ([Document(page_content=BODY, metadata={"page": 1, "source": filename})], "stub")
        s._embed_all = lambda texts: [[0.1, 0.2, 0.3] for _ in texts]
        return s

    def spy(self, **kw):
        self.seen.append(kw)
        return self.real.ingest(**kw)

    # ---- helpers ----
    def upload(self, user, workspace=TEAM, size=len(BODY), key=None, client=None):
        data = {"client_upload_id": key} if key else None
        headers = {**self.headers(user), **({"X-Citely-Workspace": workspace} if workspace else {})}
        return (client or self.client).post("/ingest/async", headers=headers, data=data, files={"file": ("a.txt", b"x" * size, "text/plain")})

    def finish(self, user, response):
        job_id = response.json()["job_id"]
        for _ in range(500):
            body = self.client.get(f"/ingest/jobs/{job_id}", headers=self.headers(user)).json()
            if body["status"] in jobs.TERMINAL:
                return body
            time.sleep(0.02)
        self.fail("the job never finished")

    def drain(self):
        """A job still running when the test ends would touch the next test's schema."""
        for _ in range(500):
            if not owner_rows("SELECT 1 FROM ingest_jobs WHERE status IN ('queued', 'running')"):
                return
            time.sleep(0.02)

    def cap(self, mb):
        db.set_override(TEAM, "storage_mb", mb, "test", "a small cap for the test")

    def storage(self, workspace):
        return db.storage_usage(workspace)

    def reservations(self, workspace=None):
        sql, args = ("SELECT id FROM storage_reservations", ()) if workspace is None else \
            ("SELECT id FROM storage_reservations WHERE tenant_id = ?", (workspace,))
        return owner_rows(sql, args)

    def uploads_used(self, user):
        return int(owner_rows(
            "SELECT COALESCE(SUM(CASE WHEN state = 'reserved' THEN reserved_units "
            "WHEN state = 'settled' THEN charged_units ELSE 0 END), 0) "
            "FROM ledger_entries WHERE user_id = ? AND feature = 'upload'", (user["id"],),
        )[0][0])


class UploadingIntoATeam(TeamUploadBase):
    def test_a_content_manager_uploads_and_the_team_owns_the_document_the_person_created_it(self):
        r = self.upload(self.cm)
        self.assertEqual(r.status_code, 202, r.text)
        self.assertEqual(self.finish(self.cm, r)["status"], "succeeded")
        [(tenant, owner, nbytes)] = owner_rows("SELECT tenant_id, owner_id, original_bytes FROM documents")
        self.assertEqual((tenant, owner, nbytes), (TEAM, self.cm["id"], len(BODY)))
        self.assertEqual((self.seen[0]["owner_id"], self.seen[0]["workspace_id"]), (self.cm["id"], TEAM))
        self.assertIsNotNone(self.seen[0]["reservation_id"], "the route reserved the storage before the job")
        self.assertEqual(glob.glob(f"data/documents/{self.cm['id']}"), [], "files are filed under the workspace, not the uploader")
        self.assertEqual(len(glob.glob(f"data/documents/{TEAM}/*/original*")), 1)

    def test_the_team_storage_is_counted_for_the_team_not_the_uploader(self):
        self.assertEqual(self.finish(self.cm, self.upload(self.cm))["status"], "succeeded")
        self.assertEqual((self.storage(TEAM), self.storage(self.cm["id"])), ((len(BODY), 0), (0, 0)))
        self.assertEqual(self.reservations(), [])

    def test_a_teammate_sees_the_uploaded_document_listed_for_the_workspace(self):
        self.finish(self.cm, self.upload(self.cm))
        with db.as_tenant(TEAM, self.cm2["id"]):
            self.assertEqual(len(db.list_documents(self.cm2["id"])), 1)

    def test_a_plain_member_may_not_upload_and_nothing_is_started(self):
        r = self.upload(self.member)
        self.assertEqual(r.status_code, 404)
        self.assertEqual((owner_rows("SELECT COUNT(*) FROM ingest_jobs"), self.reservations(), self.seen), ([(0,)], [], []))

    def test_the_workspace_comes_from_the_authorized_binding_never_from_the_body(self):
        r = self.client.post("/ingest/async", headers=self.headers(self.cm), data={"workspace_id": TEAM, "tenant_id": TEAM},
                             files={"file": ("a.txt", b"x" * 50, "text/plain")})
        self.assertEqual(r.status_code, 202)
        self.finish(self.cm, r)
        self.assertEqual(self.seen[0]["workspace_id"], self.cm["id"])         # no header: the personal workspace, whatever the body says

    def test_a_personal_upload_counts_against_the_personal_workspace_only(self):
        r = self.upload(self.cm, workspace=None)
        self.assertEqual(r.status_code, 202)
        self.assertEqual(self.finish(self.cm, r)["status"], "succeeded")
        self.assertEqual((self.storage(self.cm["id"]), self.storage(TEAM)), ((len(BODY), 0), (0, 0)))
        [(tenant, owner)] = owner_rows("SELECT tenant_id, owner_id FROM documents")
        self.assertEqual((tenant, owner), (self.cm["id"], self.cm["id"]))

    def test_the_previous_image_still_reads_the_personal_numbers_by_owner(self):
        self.finish(self.cm, self.upload(self.cm, workspace=None))
        self.finish(self.cm, self.upload(self.cm))
        previous_read = owner_rows("SELECT committed, reserved FROM storage_ledger WHERE owner_id = ?", (self.cm["id"],))
        self.assertEqual(previous_read, [(len(BODY), 0)])
        self.assertEqual(owner_rows("SELECT owner_id, tenant_id FROM storage_ledger WHERE tenant_id = ?", (TEAM,)), [(TEAM, TEAM)],
                         "a new row keeps owner_id filled with the workspace id")


class TheStorageCapIsTheWorkspaces(TeamUploadBase):
    def test_two_members_uploading_at_once_cannot_pass_the_cap(self):
        self.cap(1)
        p = mock.patch.object(db, "_reserve_window_hook", lambda: time.sleep(0.05))
        p.start()
        self.addCleanup(p.stop)
        statuses, barrier = [], threading.Barrier(2)

        def go(user):
            client = TestClient(app)
            barrier.wait()
            statuses.append(self.upload(user, size=600_000, client=client).status_code)

        threads = [threading.Thread(target=go, args=(u,)) for u in (self.cm, self.cm2)]
        [t.start() for t in threads]
        [t.join() for t in threads]
        self.assertEqual(sorted(statuses), [202, 413])
        for _ in range(200):
            if not owner_rows("SELECT 1 FROM ingest_jobs WHERE status IN ('queued', 'running')"):
                break
            time.sleep(0.02)
        self.assertEqual(self.storage(TEAM), (600_000, 0))

    def test_the_refusal_is_a_real_413_with_the_contract_body_and_nothing_left_behind(self):
        self.cap(1)
        r = self.upload(self.cm, size=MB + 1)
        self.assertEqual(r.status_code, 413)
        body = r.json()
        self.assertEqual(body["detail"], "This file would take you over your 1 MB storage. Remove a document or ask your workspace owner.")
        self.assertEqual((body["limit_key"], body["retry_after_seconds"], body["resets_at"], body["plan"]), ("storage", 0, None, "free"))
        self.assertEqual(r.headers["X-Citely-Limit"], "storage")
        self.assertNotIn("Retry-After", r.headers)
        self.assertEqual((owner_rows("SELECT COUNT(*) FROM ingest_jobs"), self.reservations(), self.seen), ([(0,)], [], []))
        self.assertEqual(self.storage(TEAM), (0, 0))
        self.assertEqual(self.uploads_used(self.cm), 0, "the upload count is given back")
        self.assertEqual(set(glob.glob(os.path.join(tempfile.gettempdir(), "citely-upload-*"))), self.spools, "the spool is deleted")

    def test_the_cap_is_the_workspaces_own_entitlement_not_the_uploaders_personal_one(self):
        self.cap(1)
        self.assertEqual(self.upload(self.cm, workspace=None, size=MB + 1).status_code, 202, "personal uploads keep the personal limit")
        self.assertEqual(self.upload(self.cm, size=MB + 1).status_code, 413)

    def test_a_retried_upload_with_the_same_client_id_leaves_one_reservation(self):
        gate = threading.Event()
        self.service.ingest.side_effect = lambda **kw: gate.wait(10) and SimpleNamespace(model_dump=lambda: {}, file_type="txt", pages=1)
        self.addCleanup(gate.set)
        first = self.upload(self.cm, key="same-upload-1", size=1000)
        again = self.upload(self.cm, key="same-upload-1", size=1000)
        self.assertEqual((first.status_code, again.status_code), (202, 202))
        self.assertEqual(first.json()["job_id"], again.json()["job_id"])
        self.assertEqual(len(self.reservations(TEAM)), 1)
        self.assertEqual(self.storage(TEAM), (0, 1000))
        self.assertEqual(self.uploads_used(self.cm), 1)

    def test_a_failed_ingest_releases_its_reservation(self):
        self.service.ingest.side_effect = RuntimeError("parse failed")
        r = self.upload(self.cm, size=1000)
        self.assertEqual(self.finish(self.cm, r)["status"], "failed")
        self.assertEqual((self.reservations(), self.storage(TEAM)), ([], (0, 0)))

    def test_the_service_releases_the_reservation_it_was_given_when_ingest_fails_before_any_document_exists(self):
        reservation = db.reserve_storage(TEAM, "", 1000, 10 * MB)
        self.real._load_upload_to_docs = lambda filename, raw: ([], "stub")          # nothing to read: ValueError
        with db.as_tenant(TEAM, self.cm["id"]), self.assertRaises(ValueError):
            self.real.ingest(owner_id=self.cm["id"], workspace_id=TEAM, filename="a.txt", raw_bytes=b"x" * 1000, chunk_size=1000,
                             chunk_overlap=100, quality_threshold=0.0, reservation_id=reservation)
        self.assertEqual((self.reservations(), self.storage(TEAM)), ([], (0, 0)))

    def test_an_exception_while_creating_the_job_gives_back_the_use_and_the_reservation(self):
        with mock.patch("APP.main.job_store.create_once", side_effect=RuntimeError("database went away")):
            self.assertEqual(self.upload(self.cm, size=1000).status_code, 500)       # the app's own error page, not a swallowed error
        self.assertEqual((self.reservations(), self.storage(TEAM), self.uploads_used(self.cm)), ([], (0, 0), 0))
        self.assertEqual(set(glob.glob(os.path.join(tempfile.gettempdir(), "citely-upload-*"))), self.spools)


class EveryReservationHasAnExit(TeamUploadBase):
    def test_a_reservation_whose_job_died_is_released_by_age_when_the_workspace_next_reserves(self):
        old = db.reserve_storage(TEAM, "", 1000, 10 * MB)
        with db._connect(owner=True) as conn:
            conn.execute("UPDATE storage_reservations SET created_at = ? WHERE id = ?", (db._later(-db.STORAGE_RESERVATION_TTL_SECONDS - 60), old))
        fresh = db.reserve_storage(TEAM, "", 500, 10 * MB)
        self.assertEqual([r[0] for r in self.reservations(TEAM)], [fresh])
        self.assertEqual(self.storage(TEAM), (0, 500))

    def test_a_job_the_previous_process_left_gives_its_reservation_back(self):
        reservation = db.reserve_storage(TEAM, "", 1000, 10 * MB)
        job, _ = jobs.job_store.create_once(self.cm["id"], "a.txt", None, reservation_id=reservation)
        jobs.job_store.mark(job.id, jobs.RUNNING)
        with db._connect(owner=True) as conn:
            conn.execute("UPDATE ingest_jobs SET updated_at = updated_at - 100 WHERE id = ?", (job.id,))
        self.assertEqual(jobs.recover_interrupted(time.time()), 1)
        self.assertEqual((self.reservations(), self.storage(TEAM)), ([], (0, 0)))


class DeletingFreesTheTeamsBytes(TeamUploadBase):
    def test_deleting_a_team_document_gives_its_bytes_back_to_the_team(self):
        self.finish(self.cm, self.upload(self.cm))
        self.finish(self.cm, self.upload(self.cm, workspace=None))
        [(doc,)] = owner_rows("SELECT id FROM documents WHERE tenant_id = ?", (TEAM,))
        self.assertEqual(self.storage(TEAM), (len(BODY), 0))
        with db.as_tenant(TEAM, self.cm["id"]):
            self.assertTrue(db.delete_document(doc, self.cm["id"]))
        self.assertEqual((self.storage(TEAM), self.storage(self.cm["id"])), ((0, 0), (len(BODY), 0)))

    def test_removing_a_person_keeps_the_team_documents_they_created_and_deletes_their_personal_ones(self):
        self.finish(self.cm, self.upload(self.cm))
        self.finish(self.cm, self.upload(self.cm, workspace=None))
        with db.as_service():
            db.delete_user_rows(self.cm["id"])
        self.assertEqual(owner_rows("SELECT tenant_id, owner_id FROM documents"), [(TEAM, self.cm["id"])])
        self.assertEqual(owner_rows("SELECT COUNT(*) FROM users WHERE id = ?", (self.cm["id"],)), [(0,)])
        self.assertEqual(self.storage(TEAM), (len(BODY), 0), "the team's storage row is the team's")
