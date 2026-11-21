"""Picture-text (OCR) jobs as one declared machine.

Before: an uncertain request left the job 'pending', a dead end nobody could
retry; an error after the text came back (outside the worker's try) left the job
'running' until a restart, and the restart then marked every running job
'pending', including another replica's live work; job and region state were
written separately. Now every move goes through store.move_job (declared moves,
compare-and-set, the region's state written from the job's in the same
transaction); every failure ends in 'failed', which the person can queue again
(an uncertain charge still blocks a second paid call); and interrupted work is
found by age, which is safe with any number of replicas.
"""

import time
from unittest.mock import patch

from APP import db
from APP.extraction import store, worker
from tests.test_evidence_records import FakeOcr, WorkerFixture


class EvidenceJobMachineTest(WorkerFixture):
    def job(self):
        with db._connect() as conn:
            return dict(conn.execute("SELECT j.id, j.state, j.error, r.state AS region_state, j.updated FROM evidence_jobs j "
                                     "JOIN evidence_regions r ON r.id = j.region_id WHERE r.asset_hash IS NOT NULL").fetchone())

    def test_an_uncertain_request_ends_failed_and_visible_never_retried_by_itself(self):
        self.queue()
        provider = FakeOcr(fail=True)
        self.run_all(provider)
        job = self.job()
        self.assertEqual((job["state"], job["region_state"]), ("failed", "failed"))
        self.assertIn("charge", job["error"])
        self.assertIsNone(store.claim())
        self.assertEqual(provider.calls, 1)

    def test_an_error_after_the_text_came_back_still_ends_the_job(self):
        self.queue()
        with patch.object(store, "add_record", side_effect=RuntimeError("database went away")):
            self.run_all(FakeOcr())
        job = self.job()
        self.assertEqual((job["state"], job["region_state"]), ("failed", "failed"))
        self.assertEqual([c["state"] for c in self.charges()], ["reconciled"])     # the paid result is kept (cached)

    def test_a_failed_job_can_be_queued_again_and_its_cached_text_costs_nothing_more(self):
        self.queue()
        provider = FakeOcr()
        with patch.object(store, "add_record", side_effect=RuntimeError("database went away")):
            self.run_all(provider)
        self.assertEqual(store.requeue(self.document, "read"), 1)
        self.run_all(provider)
        self.assertEqual(self.job()["state"], "indexed_pending")
        self.assertEqual(provider.calls, 1)

    def test_queuing_again_while_a_charge_is_uncertain_never_sends_a_second_paid_request(self):
        self.queue()
        provider = FakeOcr(fail=True)
        self.run_all(provider)
        store.requeue(self.document, "read")
        self.run_all(provider)
        self.assertEqual(provider.calls, 1)
        self.assertEqual(self.job()["state"], "blocked")

    def test_only_declared_moves_happen(self):
        self.queue()
        job_id = self.job()["id"]
        with db._immediate() as conn:
            self.assertFalse(store.move_job(conn, job_id, "done"))                    # queued -> done is not a move
            self.assertFalse(store.move_job(conn, job_id, "indexed_pending"))
            self.assertTrue(store.move_job(conn, job_id, "running"))
            self.assertFalse(store.move_job(conn, job_id, "running"))                 # a second claim loses
        self.assertEqual(self.job()["region_state"], "running")
        with self.assertRaises(ValueError):
            with db._immediate() as conn:
                store.move_job(conn, job_id, "pending")

    def test_interrupted_work_is_found_by_age_and_live_work_is_left_alone(self):
        self.queue()
        job = store.claim()
        store.reconcile()
        self.assertEqual(self.job()["state"], "running")                             # another replica may be on it
        store.reconcile(now=time.time() + store.JOB_STALE_SECONDS + 5)
        stale = self.job()
        self.assertEqual((stale["state"], stale["region_state"]), ("failed", "failed"))
        self.assertFalse(store.finish(job, "indexed_pending"))                       # the late worker cannot undo it

    def test_a_charge_reserved_but_never_sent_is_released_once_old(self):
        unsent = store.reserve(self.owner, self.document, "k", 100, 10_000, 10_000)
        store.reconcile()
        with db._connect() as conn:
            state = lambda: conn.execute("SELECT state FROM extraction_charges WHERE id = ?", (unsent,)).fetchone()[0]
            self.assertEqual(state(), "reserved")
        store.reconcile(now=time.time() + store.RESERVED_STALE_SECONDS + 5)
        with db._connect() as conn:
            self.assertEqual(conn.execute("SELECT state FROM extraction_charges WHERE id = ?", (unsent,)).fetchone()[0], "released")

    def test_the_worker_no_longer_sweeps_every_running_job_at_start(self):
        self.assertFalse(hasattr(store, "recover"))
        self.assertTrue(callable(worker.Worker(None).start))
