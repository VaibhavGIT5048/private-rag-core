"""Epic 03, story 3.2, T3.2.6 part b1: an upload is checked against the workspace's document, page and per-day upload limits
before it is accepted, and every embedding call is recorded in the ledger with its real billed tokens (charged 0 points).

Shared (team) workspaces are governed by their entitlements now; a personal workspace keeps today's limits until the cut-over
(T3.2.7), so a personal upload is never refused by the new limits. The refusal is the contract's body (docs/EPIC3-3.2-API.md)
with nothing left behind: no job, no storage reservation, no ledger entry, no spool, the old upload count given back.

Runs against a real PostgreSQL. The parser and the vector index are stubs; the embedding provider is the REAL Cloudflare
provider (batching, thread pool, budget) with only its HTTP request replaced by a fake that reports billed tokens per batch."""
import glob
import io
import os
import tempfile
import threading
import time
from types import SimpleNamespace
from unittest import mock

from fastapi.testclient import TestClient
from langchain_core.documents import Document
from pypdf import PdfWriter

from APP import db
from APP.main import app
from APP.ops import jobs, paid
from APP.providers import embedding as embedding_module
from APP.providers.embedding import CloudflareEmbeddingProvider, EmbeddingProvider
from APP.rag.service import RAGService
from tests import test_team_uploads as team
from tests.test_team_uploads import MB, TEAM, owner_rows

PAGE = "A held page is counted by the tokens it really cost to embed. " * 14


def pdf_with(pages: int) -> bytes:
    writer = PdfWriter()
    for _ in range(pages):
        writer.add_blank_page(width=72, height=72)
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


class LimitBase(team.TeamUploadBase):
    def setUp(self):
        self.lock = threading.Lock()
        self.calls, self.batches, self.fail_on, self.unmeasured_on = 0, [], None, None
        super().setUp()
        p = mock.patch.object(embedding_module, "CLOUDFLARE_BATCH_SIZE", 1)      # one request per chunk: several, on pool threads
        p.start()
        self.addCleanup(p.stop)
        p = mock.patch.object(CloudflareEmbeddingProvider, "_run", self.fake_run)
        p.start()
        self.addCleanup(p.stop)

    def fake_run(self, texts):
        """What the real _run returns: the vectors and the billed amount Cloudflare reports for the request (None: not reported)."""
        with self.lock:
            self.calls += 1
            n = self.calls
            if n == self.fail_on:
                raise RuntimeError("the request failed")
            billed = None if n == self.unmeasured_on else 100 * len(texts) + 7
            if billed is not None:
                self.batches.append(billed)
        return [[0.1, 0.2, 0.3] for _ in texts], billed

    def make_service(self):
        s = RAGService.__new__(RAGService)
        s.settings = SimpleNamespace(qdrant_collection="test")
        s.qdrant = mock.Mock()
        s.embedding_provider = CloudflareEmbeddingProvider("account", "token")
        s._load_upload_to_docs = lambda filename, raw: (
            [Document(page_content=f"Page {i}. {PAGE}", metadata={"page": i, "source": filename}) for i in range(1, 4)], "stub")
        return s

    # ---- helpers ----
    def up(self, user, name="a.txt", data=None, workspace=TEAM, key=None, client=None):
        form = {"client_upload_id": key} if key else None
        headers = {**self.headers(user), **({"X-Citely-Workspace": workspace} if workspace else {})}
        return (client or self.client).post("/ingest/async", headers=headers, data=form,
                                            files={"file": (name, data if data is not None else b"x" * 500, "application/octet-stream")})

    def hold(self, n, pages=1, embedded_tokens=None, workspace=TEAM):
        """n finished documents the workspace already holds."""
        ids = []
        with db.as_tenant(workspace, self.cm["id"]):
            for i in range(n):
                ids.append(db.create_document(self.cm["id"], f"held{i}.txt", pages=pages, tenant_id=workspace))
        if embedded_tokens is not None:
            with db._connect(owner=True) as conn:
                conn.execute("UPDATE documents SET embedded_tokens = ? WHERE tenant_id = ?", (embedded_tokens, workspace))
        return ids

    def entries(self, feature=None, workspace=TEAM):
        sql = ("SELECT feature, state, request_id, call_seq, reserved_units, charged_units, charged_credits, input_tokens, measured "
               "FROM ledger_entries WHERE workspace_id = ?")
        rows = owner_rows(sql + (" AND feature = ?" if feature else "") + " ORDER BY feature, call_seq", (workspace, feature) if feature else (workspace,))
        return [dict(zip(("feature", "state", "request_id", "call_seq", "reserved_units", "charged_units", "charged_credits",
                          "input_tokens", "measured"), r)) for r in rows]

    def assert_left_nothing(self, user=None):
        self.assertEqual(owner_rows("SELECT COUNT(*) FROM ingest_jobs"), [(0,)], "no job")
        self.assertEqual(self.reservations(), [], "no storage reservation")
        self.assertEqual(self.entries(), [], "no ledger entry")
        self.assertEqual(self.seen, [], "no ingest started")
        self.assertEqual(self.uploads_used(user or self.cm), 0, "the old upload count is given back")
        self.assertEqual(set(glob.glob(os.path.join(tempfile.gettempdir(), "citely-upload-*"))), self.spools, "the spool is deleted")

    def refused(self, r, status, key, detail=None):
        self.assertEqual(r.status_code, status, r.text)
        body = r.json()
        self.assertEqual(body["limit_key"], key)
        self.assertEqual(r.headers["X-Citely-Limit"], key)
        self.assertEqual(set(body), {"detail", "limit_key", "retry_after_seconds", "resets_at", "plan"})
        if detail:
            self.assertEqual(body["detail"], detail)
        return body


class TheDocumentLimit(LimitBase):
    def test_a_team_at_its_document_limit_is_refused_429_with_the_contract_body_and_nothing_is_left(self):
        db.set_override(TEAM, "uploads", 2, "test", "a small limit")
        self.hold(2)
        r = self.up(self.cm)
        body = self.refused(r, 429, "documents", "You have 2 documents. Delete one to add another, or see Plus (coming soon).")
        self.assertEqual((body["retry_after_seconds"], body["resets_at"], body["plan"]), (0, None, "free"))
        self.assertNotIn("Retry-After", r.headers)
        self.assert_left_nothing()

    def test_a_team_under_its_limit_is_accepted(self):
        db.set_override(TEAM, "uploads", 3, "test", "a small limit")
        self.hold(2)
        self.assertEqual(self.finish(self.cm, self.up(self.cm))["status"], "succeeded")

    def test_queued_and_running_uploads_count_as_held(self):
        db.set_override(TEAM, "uploads", 1, "test", "a small limit")
        gate = threading.Event()
        self.service.ingest.side_effect = lambda **kw: gate.wait(10) and SimpleNamespace(model_dump=lambda: {}, file_type="txt", pages=1)
        self.addCleanup(gate.set)
        self.assertEqual(self.up(self.cm).status_code, 202)
        self.refused(self.up(self.cm2), 429, "documents", "You have 1 documents. Delete one to add another, or see Plus (coming soon).")
        self.assertEqual(owner_rows("SELECT COUNT(*) FROM ingest_jobs"), [(1,)])

    def test_deleting_a_document_frees_its_place(self):
        db.set_override(TEAM, "uploads", 2, "test", "a small limit")
        ids = self.hold(2)
        self.refused(self.up(self.cm), 429, "documents")
        with db.as_tenant(TEAM, self.cm["id"]):
            self.assertTrue(db.delete_document(ids[0], self.cm["id"]))
        self.assertEqual(self.finish(self.cm, self.up(self.cm))["status"], "succeeded")

    def test_a_retry_of_an_accepted_upload_at_the_limit_returns_its_job_and_adds_nothing(self):
        db.set_override(TEAM, "uploads", 1, "test", "a small limit")
        gate = threading.Event()
        self.service.ingest.side_effect = lambda **kw: gate.wait(10) and SimpleNamespace(model_dump=lambda: {}, file_type="txt", pages=1)
        self.addCleanup(gate.set)
        first, again = self.up(self.cm, key="retry-1"), self.up(self.cm, key="retry-1")
        self.assertEqual((first.status_code, again.status_code), (202, 202))
        self.assertEqual(first.json()["job_id"], again.json()["job_id"])
        self.assertEqual(len(self.entries("upload")), 1)
        self.assertEqual(len(self.reservations(TEAM)), 1)

    def test_two_uploads_arriving_together_cannot_both_take_the_last_place(self):
        db.set_override(TEAM, "uploads", 1, "test", "a small limit")
        statuses, barrier = [], threading.Barrier(2)
        from APP.ai import gateway
        reserve = gateway.call

        def slow(*args, **kwargs):                       # both requests pass the early check before either has a job
            time.sleep(0.2)
            return reserve(*args, **kwargs)

        def go(user):
            client = TestClient(app)
            barrier.wait()
            statuses.append(self.up(user, client=client).status_code)

        with mock.patch.object(gateway, "call", slow):
            threads = [threading.Thread(target=go, args=(u,)) for u in (self.cm, self.cm2)]
            [t.start() for t in threads]
            [t.join() for t in threads]
        self.assertEqual(sorted(statuses), [202, 429])


class ThePagesHeld(LimitBase):
    def test_page_equivalents_come_from_billed_tokens_and_fall_back_to_pages_for_older_documents(self):
        with db.as_tenant(TEAM, self.cm["id"]):
            ids = [db.create_document(self.cm["id"], f"d{i}.txt", pages=pages, tenant_id=TEAM) for i, pages in enumerate((4, 1, 1, 1, 7))]
        for doc, tokens in zip(ids, (None, 2500, 1000, 1001, 0)):
            with db._connect(owner=True) as conn:
                conn.execute("UPDATE documents SET embedded_tokens = ? WHERE id = ?", (tokens, doc))
        # 4 (older: its pages) + 3 (2,500 tokens) + 1 (1,000) + 2 (1,001) + 0 (nothing embedded)
        self.assertEqual(db.workspace_holdings(TEAM), {"documents": 5, "pages": 10})

    def test_a_document_still_ingesting_is_not_held_yet(self):
        with db.as_tenant(TEAM, self.cm["id"]):
            db.create_document(self.cm["id"], "half.txt", pages=50, status="ingesting", tenant_id=TEAM)
        self.assertEqual(db.workspace_holdings(TEAM), {"documents": 0, "pages": 0})

    def test_a_team_over_its_pages_held_is_refused_with_this_files_pages_added(self):
        db.set_override(TEAM, "pages_held", 3, "test", "a small limit")
        self.hold(1, pages=3)
        self.refused(self.up(self.cm, "scan.png"), 429, "pages_held")        # a picture is one page: 3 + 1 > 3
        self.assert_left_nothing()

    def test_the_pages_held_follow_billed_tokens_when_a_document_has_them(self):
        db.set_override(TEAM, "pages_held", 3, "test", "a small limit")
        self.hold(1, pages=1, embedded_tokens=3000)                            # 3 page-equivalents though it has 1 page
        self.refused(self.up(self.cm, "scan.png"), 429, "pages_held")

    def test_measured_pages_are_checked_before_an_admitted_upload_becomes_ready(self):
        db.set_override(TEAM, "pages_held", 3, "test", "a small limit")
        self.hold(1, pages=2)
        self.assertEqual(self.finish(self.cm, self.up(self.cm, "scan.png"))["status"], "succeeded")
        accepted = self.up(self.cm, "notes.txt")
        self.assertEqual(accepted.status_code, 202, accepted.text)
        job = self.finish(self.cm, accepted)
        self.assertEqual(job["status"], "failed")
        self.assertIn("over your 3 pages", job["error"])
        self.assertEqual(db.workspace_holdings(TEAM), {"documents": 2, "pages": 3})
        self.assertEqual(self.reservations(TEAM), [])
        self.assertEqual([row["state"] for row in self.entries("upload")], ["settled", "settled"])

    def test_deleting_a_document_frees_its_pages(self):
        db.set_override(TEAM, "pages_held", 3, "test", "a small limit")
        [doc] = self.hold(1, pages=3)
        self.refused(self.up(self.cm, "scan.png"), 429, "pages_held")
        with db.as_tenant(TEAM, self.cm["id"]):
            db.delete_document(doc, self.cm["id"])
        self.assertEqual(self.finish(self.cm, self.up(self.cm, "scan.png"))["status"], "succeeded")


class TheUploadsPerDay(LimitBase):
    def setUp(self):
        super().setUp()
        db.assign_plan(TEAM, "plus", "test", "a plan with a per-day upload limit")
        db.set_override(TEAM, "uploads_per_day", 2, "test", "a small limit")

    def test_plus_uploads_per_day_is_enforced_and_a_refused_upload_leaves_nothing(self):
        for _ in range(2):
            self.assertEqual(self.finish(self.cm, self.up(self.cm))["status"], "succeeded")
        before = self.entries("upload")
        r = self.up(self.cm)
        body = self.refused(r, 429, "uploads_per_day")
        self.assertRegex(body["detail"], r"^You've reached today's upload limit\. It resets in( \d+ days?)?( \d+ h)?( \d+ min)?\.$")
        self.assertGreater(body["retry_after_seconds"], 0)
        self.assertIsNotNone(body["resets_at"])
        self.assertEqual(body["plan"], "plus")
        self.assertEqual(r.headers["Retry-After"], str(body["retry_after_seconds"]))
        self.assertEqual(self.entries("upload"), before, "the refused upload wrote no ledger entry")
        self.assertEqual(owner_rows("SELECT COUNT(*) FROM ingest_jobs"), [(2,)])
        self.assertEqual(self.reservations(), [])
        self.assertEqual(self.storage(TEAM), (500 * 2, 0), "only the two accepted uploads hold storage")

    def test_an_upload_that_failed_before_any_paid_work_does_not_count(self):
        db.set_override(TEAM, "uploads_per_day", 1, "test", "one a day")
        self.real._load_upload_to_docs = lambda filename, raw: ([], "stub")       # nothing to read: fails before any paid call
        self.assertEqual(self.finish(self.cm, self.up(self.cm))["status"], "failed")
        self.assertEqual([e["state"] for e in self.entries("upload")], ["released"])
        self.real._load_upload_to_docs = self.make_service()._load_upload_to_docs
        self.assertEqual(self.finish(self.cm, self.up(self.cm))["status"], "succeeded")


class TheFileLimits(LimitBase):
    def test_a_file_over_max_upload_mb_is_refused_413_with_nothing_left(self):
        db.set_override(TEAM, "max_upload_mb", 1, "test", "a small limit")
        r = self.up(self.cm, data=b"x" * (MB + 1))
        body = self.refused(r, 413, "max_upload_mb", "Files can be up to 1 MB on your plan. This one is bigger.")
        self.assertEqual((body["retry_after_seconds"], body["resets_at"]), (0, None))
        self.assert_left_nothing()

    def test_a_file_of_exactly_max_upload_mb_is_accepted(self):
        db.set_override(TEAM, "max_upload_mb", 1, "test", "a small limit")
        self.assertEqual(self.finish(self.cm, self.up(self.cm, data=b"x" * MB))["status"], "succeeded")

    def test_a_document_over_max_pages_per_document_is_refused_413_with_nothing_left(self):
        db.set_override(TEAM, "max_pages_per_document", 2, "test", "a small limit")
        r = self.up(self.cm, "big.pdf", pdf_with(3))
        self.refused(r, 413, "max_pages_per_document", "Documents can have up to 2 pages on your plan. This one has 3.")
        self.assert_left_nothing()

    def test_the_page_limit_is_applied_to_both_known_and_parsed_page_counts(self):
        db.set_override(TEAM, "max_pages_per_document", 2, "test", "a small limit")
        parsed = self.real._load_upload_to_docs
        self.real._load_upload_to_docs = lambda filename, raw: (parsed(filename, raw)[0][:2], "stub")
        self.assertEqual(self.finish(self.cm, self.up(self.cm, "ok.pdf", pdf_with(2)))["status"], "succeeded")
        self.real._load_upload_to_docs = parsed
        unknown = self.up(self.cm, "unknown.txt")
        self.assertEqual(unknown.status_code, 202)
        self.assertEqual(self.finish(self.cm, unknown)["status"], "failed")
        self.assertIn("up to 2 pages", self.finish(self.cm, unknown)["error"])

    def test_an_unsafe_archive_is_still_a_400_for_a_team(self):
        from APP.parsers import ooxml_guard
        with mock.patch.object(ooxml_guard, "preflight", side_effect=ooxml_guard.UnsafeDocument("too many parts")):
            r = self.up(self.cm, "bomb.docx", b"PK\x03\x04 not really")
        self.assertEqual(r.status_code, 400)
        self.assert_left_nothing()


class PersonalWorkspaceLimits(LimitBase):
    def test_the_personal_plan_refuses_before_a_job_or_ledger_charge(self):
        me = self.cm["id"]
        db.set_override(me, "max_upload_mb", 1, "test", "personal limit after cut-over")
        response = self.up(self.cm, "p.pdf", pdf_with(3) + b" " * MB, workspace=None)
        self.assertEqual(response.status_code, 413, response.text)
        self.assertEqual(response.json()["limit_key"], "max_upload_mb")
        self.assertEqual(self.entries("upload", me), [])

    def test_a_personal_upload_still_records_its_embeddings_in_the_ledger(self):
        job = self.finish(self.cm, self.up(self.cm, workspace=None))
        lines = self.entries("embedding", self.cm["id"])
        self.assertEqual(len(lines), 1)
        self.assertEqual((lines[0]["input_tokens"], lines[0]["charged_credits"], lines[0]["measured"]), (sum(self.batches), 0, True))
        self.assertEqual(job["status"], "succeeded")


class TheLedgerOfAnAcceptedUpload(LimitBase):
    def test_one_upload_entry_settled_and_one_embedding_line_with_the_real_billed_tokens_at_zero_points(self):
        job = self.finish(self.cm, self.up(self.cm))
        self.assertEqual(job["status"], "succeeded")
        self.assertGreaterEqual(len(self.batches), 2, "the real provider split the work into several requests on pool threads")
        [upload] = self.entries("upload")
        self.assertEqual((upload["state"], upload["request_id"], upload["call_seq"]), ("settled", job["job_id"], 0))
        self.assertEqual((upload["reserved_units"], upload["charged_units"], upload["charged_credits"]), (1, 1, 0))
        [line] = self.entries("embedding")
        self.assertEqual((line["state"], line["request_id"]), ("settled", job["job_id"]))
        self.assertGreater(line["call_seq"], 0, "its own sequence number, apart from the upload entry's 0")
        self.assertEqual((line["input_tokens"], line["charged_credits"], line["measured"]), (sum(self.batches), 0, True))

    def test_the_document_stores_its_billed_tokens(self):
        self.finish(self.cm, self.up(self.cm))
        [(tokens,)] = owner_rows("SELECT embedded_tokens FROM documents WHERE tenant_id = ?", (TEAM,))
        self.assertEqual(tokens, sum(self.batches))
        self.assertEqual(db.workspace_holdings(TEAM)["pages"], -(-sum(self.batches) // 1000))

    def test_a_batch_that_did_not_report_its_billed_amount_makes_the_line_not_measured(self):
        self.unmeasured_on = 2
        self.finish(self.cm, self.up(self.cm))
        [line] = self.entries("embedding")
        self.assertFalse(line["measured"])
        self.assertGreaterEqual(line["input_tokens"], sum(self.batches), "the unreported batch is counted at its estimate, never at nothing")

    def test_an_embedding_that_fails_part_way_still_records_what_was_billed(self):
        self.fail_on = 2
        self.assertEqual(self.finish(self.cm, self.up(self.cm))["status"], "failed")
        [line] = self.entries("embedding")
        self.assertEqual(line["input_tokens"], sum(self.batches))
        self.assertGreater(line["input_tokens"], 0)
        self.assertEqual([e["state"] for e in self.entries("upload")], ["settled"], "paid work started: the upload stays counted")

    def test_a_provider_that_reports_no_billed_tokens_leaves_the_document_to_its_pages(self):
        class Local(EmbeddingProvider):
            def embed_documents(self, texts):
                return [[0.1, 0.2, 0.3] for _ in texts]
        self.real.embedding_provider = Local()
        self.finish(self.cm, self.up(self.cm))
        self.assertEqual(owner_rows("SELECT embedded_tokens, pages FROM documents WHERE tenant_id = ?", (TEAM,)), [(None, 3)])
        self.assertEqual(self.entries("embedding"), [])
        self.assertEqual([e["state"] for e in self.entries("upload")], ["settled"])


class AFailedIngestAndTheUploadEntry(LimitBase):
    def test_a_failure_before_any_paid_work_releases_the_entry(self):
        self.real._load_upload_to_docs = lambda filename, raw: ([], "stub")
        self.assertEqual(self.finish(self.cm, self.up(self.cm))["status"], "failed")
        self.assertEqual([e["state"] for e in self.entries("upload")], ["released"])
        self.assertEqual(self.entries("embedding"), [])

    def test_an_embedding_capacity_refusal_releases_an_unpaid_upload(self):
        with mock.patch.object(embedding_module, "daily_token_budget", return_value=0):
            job = self.finish(self.cm, self.up(self.cm))
        self.assertEqual(job["status"], "failed")
        self.assertEqual([row["state"] for row in self.entries("upload")], ["released"])
        self.assertEqual(self.entries("embedding"), [])
        self.assertEqual(self.reservations(TEAM), [])

    def test_a_failure_after_the_parse_reached_paid_ocr_keeps_the_entry_settled(self):
        def parse_then_fail(filename, raw):
            paid.mark()                                 # what the OCR adapter does just before the paid call
            raise RuntimeError("the OCR service failed")
        self.real._load_upload_to_docs = parse_then_fail
        self.assertEqual(self.finish(self.cm, self.up(self.cm))["status"], "failed")
        [upload] = self.entries("upload")
        self.assertEqual(upload["state"], "settled")
        self.assertIsNotNone(owner_rows("SELECT paid_started_at FROM ledger_entries WHERE feature = 'upload'")[0][0])

    def test_a_failure_after_the_first_embedding_call_keeps_the_entry_settled(self):
        with mock.patch("APP.rag.service.build_hybrid_indices", side_effect=RuntimeError("index down")):
            self.assertEqual(self.finish(self.cm, self.up(self.cm))["status"], "failed")
        self.assertEqual([e["state"] for e in self.entries("upload")], ["settled"])
        self.assertEqual(len(self.entries("embedding")), 1)

    def test_a_storage_refusal_after_the_early_checks_leaves_no_ledger_entry(self):
        self.cap(1)
        self.refused(self.up(self.cm, data=b"x" * (MB + 1)), 413, "storage")
        self.assertEqual(self.entries(), [])


class TheEmbeddingMeter(LimitBase):
    def test_a_report_outside_any_watch_does_nothing(self):
        from APP.ai import embedding_meter
        embedding_meter.starting()
        embedding_meter.report(10, True)

    def test_a_nested_watch_reports_to_the_one_outside_it(self):
        from APP.ai import embedding_meter
        seen = []
        with embedding_meter.watch(on_call=lambda tokens, measured: seen.append((tokens, measured))):
            with embedding_meter.watch() as inner:
                embedding_meter.report(40, True)
                embedding_meter.report(60, False)
            self.assertEqual((inner.calls, inner.billed, inner.measured), (2, 100, False))
        self.assertEqual(seen, [(40, True), (60, False)])
