"""Quota is kept once paid work has started, and no account can use a day's shared budget alone.

- A failed upload or question used to hand its use back whatever had happened, so
  "make it fail after the paid OCR or model call" was free use of the service. A use
  is now given back only if nothing paid had started.
- One account could use the whole of a day's shared uploads or questions. Each account
  now has a share, so a second account can still use the service.
- The Cloudflare embedding budget was counted in one process's memory (saved later),
  so a restart or a second worker could overshoot it. It is now one atomic counter in
  the database.
"""

import threading
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import structlog

import APP.main as main_module
from APP import db
from APP.accounts import usage
from APP.providers import embedding as emb
from APP.rag.service import RAGService
from APP.schemas import QueryResponse
from tests.test_review_signin import Base

LIMITS = {"enabled": True, "uploads": 50, "questions": 50, "period": "total", "daily_uploads": 20,
          "daily_questions": 20, "max_upload_mb": 10, "max_pages": 200}


class UsageBase(Base):
    env = {"QUOTA_ENABLED": "true"}

    def setUp(self):
        super().setUp()
        usage.save_settings(LIMITS)
        self.user = self.member()
        self.h = self.headers(self.user)
        self.document = db.create_document(self.user["id"], "a.pdf", pages=1)

    def used(self, kind="questions", user=None):
        return usage.snapshot(user or self.user)[kind]["used"]


class QuestionRefundTest(UsageBase):
    def ask(self, answer):
        service = Mock()
        service.answer.side_effect = answer
        with patch.object(main_module.app.state, "rag_service", service, create=True):
            return self.client.post("/query", headers=self.h, json={"document_id": self.document, "question": "What?"})

    def test_a_failure_before_any_paid_call_gives_the_question_back(self):
        def fails_early(*args):
            raise FileNotFoundError("No index")
        self.assertEqual(self.ask(fails_early).status_code, 404)
        self.assertEqual(self.used(), 0)

    def test_a_failure_after_the_model_call_started_keeps_the_question_used(self):
        def fails_late(*args):
            usage.paid()
            raise RuntimeError("the provider timed out")
        self.assertEqual(self.ask(fails_late).status_code, 422)         # a RuntimeError maps to 422
        self.assertEqual(self.used(), 1)

    def test_an_answer_still_counts_once(self):
        def answers(*args):
            usage.paid()
            return QueryResponse(request_id="r", answer="ok", sources=[], model="m", collection_name="c")
        self.assertEqual(self.ask(answers).status_code, 200)
        self.assertEqual(self.used(), 1)

    def test_one_request_never_marks_the_next_as_paid(self):
        def fails_late(*args):
            usage.paid()
            raise RuntimeError("late")
        def fails_early(*args):
            raise FileNotFoundError("early")
        self.ask(fails_late)
        self.ask(fails_early)
        self.assertEqual(self.used(), 1)                  # only the first stayed counted


class UploadRefundTest(UsageBase):
    def upload(self, ingest):
        service = SimpleNamespace(ingest=ingest)
        with patch.object(main_module.app.state, "rag_service", service, create=True), \
                patch.object(main_module._ingest_pool, "submit", side_effect=lambda fn: fn()):
            return self.client.post("/ingest/async", headers=self.h, files={"file": ("a.txt", b"hello world " * 20, "text/plain")})

    def test_a_failure_before_any_paid_call_gives_the_upload_back(self):
        def fails_early(**kwargs):
            raise ValueError("No text could be extracted")
        self.assertEqual(self.upload(fails_early).status_code, 202)
        self.assertEqual(self.used("uploads"), 0)

    def test_a_failure_after_paid_work_started_keeps_the_upload_used(self):
        def fails_late(**kwargs):
            usage.paid()
            raise RuntimeError("OCR failed halfway")
        self.assertEqual(self.upload(fails_late).status_code, 202)
        self.assertEqual(self.used("uploads"), 1)


class ParseMarksPaidWorkTest(UsageBase):
    """The real service says a parse is paid unless the format is read in this process."""

    def paid_after(self, filename):
        service = RAGService.__new__(RAGService)
        service.settings = SimpleNamespace(qdrant_collection="t")
        service._load_upload_to_docs = Mock(side_effect=RuntimeError("stop here"))
        box = usage.track()
        with patch("APP.rag.service.ooxml_guard.preflight"), patch("APP.rag.service.originals.ORIGINALS_ENABLED", False), \
                patch("APP.rag.service.enrichment_enabled", return_value=False):
            with self.assertRaises(RuntimeError):
                service.ingest(owner_id="o", filename=filename, raw_bytes=b"x", chunk_size=1000, chunk_overlap=150, quality_threshold=4.0)
        return box["paid"]

    def test_text_formats_are_free_and_ocr_formats_are_paid(self):
        for name in ("notes.txt", "data.csv", "readme.md"):
            self.assertFalse(self.paid_after(name), name)
        for name in ("scan.pdf", "report.docx", "photo.jpg", "slides.pptx"):
            self.assertTrue(self.paid_after(name), name)


class AccountShareTest(UsageBase):
    def reserve(self, user):
        return usage.reserve(user, usage.QUESTION)

    def test_one_account_cannot_use_more_than_its_share_of_the_day(self):
        self.assertEqual(usage.day_share(usage.QUESTION), 10)         # 50% of 20
        for _ in range(10):
            self.reserve(self.user)
        with self.assertRaises(db.UsageLimitReached) as caught:
            self.reserve(self.user)
        self.assertEqual(caught.exception.scope, "share")

    def test_a_second_account_can_still_use_the_service(self):
        other = self.member("other@example.org")
        for _ in range(10):
            self.reserve(self.user)
        for _ in range(10):
            self.reserve(other)
        with self.assertRaises(db.UsageLimitReached) as caught:        # now the day itself is used up
            self.reserve(self.member("third@example.org"))
        self.assertEqual(caught.exception.scope, "daily")

    def test_a_pool_too_small_to_split_is_not_split(self):
        usage.save_settings({**LIMITS, "daily_questions": 10})
        self.assertIsNone(usage.day_share(usage.QUESTION))
        for _ in range(10):
            self.reserve(self.user)                                    # one account may still use its own allowance

    def test_the_share_has_a_message_of_its_own(self):
        self.assertIn("share", usage.message(usage.QUESTION, "share"))

    def test_the_route_answers_429_with_that_message(self):
        service = Mock()
        service.answer.return_value = QueryResponse(request_id="r", answer="ok", sources=[], model="m", collection_name="c")
        with patch.object(main_module.app.state, "rag_service", service, create=True):
            codes = [self.client.post("/query", headers=self.h, json={"document_id": self.document, "question": "What?"})
                     for _ in range(11)]
        self.assertEqual([r.status_code for r in codes], [200] * 10 + [429])
        self.assertEqual(codes[-1].headers["X-Citely-Limit"], "question-share")

    def test_admins_are_not_limited(self):
        admin = self.member("citelyapp.tech@gmail.com")
        for _ in range(12):
            self.assertIsNone(self.reserve(admin))

    def test_a_warning_is_logged_once_when_a_day_reaches_80_percent(self):
        users = [self.user, self.member("b@example.org")]
        with structlog.testing.capture_logs() as logs:
            for n in range(16):
                self.reserve(users[n // 8])
        warnings = [entry for entry in logs if entry["event"] == "daily_budget_warning"]
        self.assertEqual(len(warnings), 1)
        self.assertEqual((warnings[0]["used"], warnings[0]["limit"]), (16, 20))


class SharedEmbeddingLedgerTest(Base):
    def setUp(self):
        super().setUp()
        self.day = "2026-11-03"

    def test_two_processes_see_one_count_with_nothing_buffered(self):
        first, second = emb._DailyTokenLedger(), emb._DailyTokenLedger()
        self.assertTrue(first.reserve(self.day, 60, 100))
        self.assertFalse(second.reserve(self.day, 60, 100))           # a second worker cannot overshoot
        self.assertTrue(second.reserve(self.day, 40, 100))
        self.assertEqual(first.used(self.day), 100)

    def test_a_correction_changes_the_shared_count(self):
        first, second = emb._DailyTokenLedger(), emb._DailyTokenLedger()
        first.reserve(self.day, 100, 1000)
        second.adjust(self.day, -30)
        self.assertEqual(first.used(self.day), 70)
        second.adjust(self.day, -500)
        self.assertEqual(first.used(self.day), 0)                      # never below zero

    def test_simultaneous_reservations_from_many_ledgers_never_overshoot(self):
        granted = []
        threads = [threading.Thread(target=lambda: granted.append(emb._DailyTokenLedger().reserve(self.day, 10, 100)))
                   for _ in range(25)]
        [t.start() for t in threads]
        [t.join() for t in threads]
        self.assertEqual(granted.count(True), 10)

    def test_a_database_failure_refuses_the_reservation_instead_of_passing_it(self):
        with patch.object(db, "add_daily_amount", side_effect=RuntimeError("database down")):
            with self.assertRaises(RuntimeError):
                emb._DailyTokenLedger().reserve(self.day, 10, 100)
