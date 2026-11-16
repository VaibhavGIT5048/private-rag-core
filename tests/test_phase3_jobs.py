"""Upload jobs are an explicit state machine kept in PostgreSQL.

queued -> running -> succeeded | failed, and queued -> failed. Each move is a compare-and-set, so a job can never go
backwards or leave a terminal state. Jobs survive a restart (a client polling one never gets a 404 for a job that
existed), and every non-terminal state has an exit: a job the previous process left behind is failed at startup and
its upload given back, and one that stays unfinished for JOB_STALE_SECONDS is failed when it is next read.
"""

import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from APP import db
from APP.ops import jobs
from APP.ops.jobs import JobStore

DAY = "2026-11-14"


class DbCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        p = patch.object(db, "DB_PATH", Path(tmp.name) / "rag.db")
        p.start()
        self.addCleanup(p.stop)
        db.init_db()
        self.store = JobStore()

    def age(self, job_id, seconds):
        with db._connect() as conn:
            conn.execute("UPDATE ingest_jobs SET updated_at = updated_at - ? WHERE id = ?", (seconds, job_id))


class JobStoreTests(DbCase):
    def test_new_job_starts_queued(self):
        job = self.store.create("owner-1", "a.pdf")
        self.assertEqual(job.status, jobs.QUEUED)
        self.assertIsNone(job.result)
        self.assertIsNone(job.error)

    def test_owner_can_read_own_job(self):
        job = self.store.create("owner-1", "a.pdf")
        self.assertIsNotNone(self.store.get(job.id, "owner-1"))

    def test_other_owner_cannot_read_job(self):
        # A job id must not act as a bearer capability that exposes another user's filenames or results.
        job = self.store.create("owner-1", "secret-contract.pdf")
        self.assertIsNone(self.store.get(job.id, "owner-2"))

    def test_unknown_job_is_none(self):
        self.assertIsNone(self.store.get("no-such-id", "owner-1"))

    def test_a_job_survives_a_restart(self):
        job = self.store.create("owner-1", "a.pdf")
        self.store.mark(job.id, jobs.RUNNING)
        self.assertEqual(JobStore().get(job.id, "owner-1").status, jobs.RUNNING)     # a new process sees it

    def test_mark_records_result_and_status(self):
        job = self.store.create("owner-1", "a.pdf")
        self.assertTrue(self.store.mark(job.id, jobs.RUNNING))
        self.assertTrue(self.store.mark(job.id, jobs.SUCCEEDED, result={"chunks": 190}))
        stored = self.store.get(job.id, "owner-1")
        self.assertEqual((stored.status, stored.result), (jobs.SUCCEEDED, {"chunks": 190}))

    def test_mark_records_failure_reason(self):
        job = self.store.create("owner-1", "a.pdf")
        self.store.mark(job.id, jobs.FAILED, error="no text could be extracted")
        stored = self.store.get(job.id, "owner-1")
        self.assertEqual(stored.status, jobs.FAILED)
        self.assertIn("no text", stored.error)

    def test_mark_unknown_job_is_refused_quietly(self):
        self.assertFalse(self.store.mark("no-such-id", jobs.SUCCEEDED))

    def test_only_the_declared_moves_happen(self):
        allowed = {(jobs.QUEUED, jobs.RUNNING), (jobs.QUEUED, jobs.FAILED), (jobs.RUNNING, jobs.SUCCEEDED), (jobs.RUNNING, jobs.FAILED)}
        states = (jobs.QUEUED, jobs.RUNNING, jobs.SUCCEEDED, jobs.FAILED)
        path = {jobs.QUEUED: [], jobs.RUNNING: [jobs.RUNNING], jobs.SUCCEEDED: [jobs.RUNNING, jobs.SUCCEEDED],
                jobs.FAILED: [jobs.FAILED]}
        for source in states:
            for target in states:
                with self.subTest(source=source, target=target):
                    job = self.store.create("owner-1", "a.pdf")
                    for step in path[source]:
                        self.store.mark(job.id, step)
                    moved = self.store.mark(job.id, target, result={"x": 1} if target == jobs.SUCCEEDED else None)
                    self.assertEqual(moved, (source, target) in allowed)
                    self.assertEqual(self.store.get(job.id, "owner-1").status, target if moved else source)

    def test_finished_jobs_are_dropped_after_retention_and_running_ones_never(self):
        old = self.store.create("owner-1", "old.pdf")
        self.store.mark(old.id, jobs.FAILED, error="x")
        running = self.store.create("owner-1", "slow.pdf")
        self.store.mark(running.id, jobs.RUNNING)
        self.age(old.id, jobs.RETENTION_SECONDS + 60)
        self.store.create("owner-1", "new.pdf")                        # creating sweeps finished jobs
        self.assertIsNone(self.store.get(old.id, "owner-1"))
        self.assertIsNotNone(self.store.get(running.id, "owner-1"))

    def test_client_key_returns_the_same_job_until_it_fails(self):
        first, created = self.store.create_once("owner-1", "a.pdf", "row-1")
        again, created_again = self.store.create_once("owner-1", "a.pdf", "row-1")
        self.assertTrue(created)
        self.assertFalse(created_again)
        self.assertEqual(again.id, first.id)
        self.store.mark(first.id, jobs.FAILED, error="boom")
        retry, created_retry = self.store.create_once("owner-1", "a.pdf", "row-1")
        self.assertTrue(created_retry)                                  # a failed job is retried for real
        self.assertNotEqual(retry.id, first.id)

    def test_two_requests_with_one_client_key_at_once_make_one_job(self):
        made, barrier = [], threading.Barrier(2)

        def create():
            barrier.wait()
            made.append(self.store.create_once("owner-1", "a.pdf", "row-7"))

        threads = [threading.Thread(target=create) for _ in range(2)]
        for th in threads:
            th.start()
        for th in threads:
            th.join()
        self.assertEqual(len({job.id for job, _ in made}), 1)
        self.assertEqual(sorted(created for _, created in made), [False, True])

    def test_client_keys_are_scoped_to_their_owner(self):
        mine, _ = self.store.create_once("owner-1", "a.pdf", "row-1")
        theirs, created = self.store.create_once("owner-2", "a.pdf", "row-1")
        self.assertTrue(created)
        self.assertNotEqual(mine.id, theirs.id)


class EveryJobHasAnExit(DbCase):
    def setUp(self):
        super().setUp()
        self.user = db.get_user_by_id(db.create_user("judge@example.org", email_verified=True))

    def used_uploads(self):
        with db._connect() as conn:
            row = conn.execute("SELECT used FROM usage_totals WHERE owner_id = ? AND kind = 'upload'", (self.user["id"],)).fetchone()
        return row["used"] if row else 0

    def test_jobs_left_by_the_previous_process_fail_and_give_the_upload_back(self):
        db.reserve_usage(self.user["id"], "upload", per_account=3, daily=100, day=DAY)
        left, _ = self.store.create_once(self.user["id"], "a.pdf", None, usage_day=DAY)
        self.store.mark(left.id, jobs.RUNNING)
        self.assertEqual(self.used_uploads(), 1)
        self.age(left.id, 5)
        started = time.time()
        fresh = self.store.create(self.user["id"], "b.pdf")             # this process's own job
        self.assertEqual(jobs.recover_interrupted(started), 1)
        stored = self.store.get(left.id, self.user["id"])
        self.assertEqual(stored.status, jobs.FAILED)
        self.assertIn("upload it again", stored.error)
        self.assertEqual(self.used_uploads(), 0)
        self.assertEqual(self.store.get(fresh.id, self.user["id"]).status, jobs.QUEUED)
        self.assertEqual(jobs.recover_interrupted(started), 0)           # a second run changes nothing

    def test_a_job_unfinished_for_too_long_fails_when_it_is_read(self):
        job = self.store.create(self.user["id"], "a.pdf")
        self.store.mark(job.id, jobs.RUNNING)
        self.age(job.id, jobs.JOB_STALE_SECONDS + 60)
        stored = self.store.get(job.id, self.user["id"])
        self.assertEqual(stored.status, jobs.FAILED)
        self.assertIn("upload it again", stored.error)


class IngestingDocumentsHaveAnExit(DbCase):
    def setUp(self):
        super().setUp()
        self.user = db.get_user_by_id(db.create_user("judge@example.org", email_verified=True))

    def ingesting(self, document_id, *, backdate=True):
        with db._connect() as conn:
            conn.execute("INSERT INTO documents (id, owner_id, filename, ingested_at, status) VALUES (?, ?, 'a.pdf', ?, 'ingesting')",
                         (document_id, self.user["id"], "2026-01-01T00:00:00+00:00" if backdate else db._now()))
        return db.reserve_storage(self.user["id"], document_id, 1000, 10**9)

    def test_a_document_still_ingesting_when_the_process_stopped_is_found_with_its_reservation(self):
        reservation = self.ingesting("doc-left")
        self.ingesting("doc-now", backdate=False)
        found = db.interrupted_ingests(time.time() - 60)
        self.assertEqual([(r["id"], r["tenant_id"], r["reservation_id"]) for r in found], [("doc-left", self.user["id"], reservation)])

    def test_a_document_still_ingesting_is_never_served(self):
        self.ingesting("doc-left")
        self.assertIsNone(db.get_document("doc-left", self.user["id"]))



class StartupRecoversWhatThePreviousProcessLeft(DbCase):
    def test_the_app_cleans_up_interrupted_uploads_when_it_starts(self):
        import os
        from unittest import mock
        from fastapi.testclient import TestClient
        import APP.main as main_module
        user = db.get_user_by_id(db.create_user("judge@example.org", email_verified=True))
        with db._connect() as conn:
            conn.execute("INSERT INTO documents (id, owner_id, filename, ingested_at, status) VALUES "
                         "('doc-left', ?, 'a.pdf', '2026-01-01T00:00:00+00:00', 'ingesting')", (user["id"],))
        reservation = db.reserve_storage(user["id"], "doc-left", 1000, 10**9)
        job = self.store.create(user["id"], "a.pdf")
        self.store.mark(job.id, jobs.RUNNING)
        self.age(job.id, 10**6)                                          # long before this process started
        state = main_module.app.state._state
        before = dict(state)
        self.addCleanup(lambda: (state.clear(), state.update(before)))
        with mock.patch.object(main_module, "RAGService") as service_class, \
                mock.patch.object(main_module, "DependencyMonitor"), \
                mock.patch.dict(os.environ, {"CITELY_ENV": "local", "JWT_SECRET_KEY": "k" * 48}):
            with TestClient(main_module.app):
                pass
        service_class.return_value._discard_failed_ingest.assert_called_once_with("doc-left", user["id"], reservation)
        self.assertEqual(self.store.get(job.id, user["id"]).status, jobs.FAILED)


if __name__ == "__main__":
    unittest.main()
