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
from uuid import uuid4
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import structlog

import APP.main as main_module
from tests.test_rls import small_limits
from APP import db
from APP.accounts import allowance, usage
from APP.ai import gateway, meter
from APP.providers import embedding as emb
from APP.rag.service import RAGService
from APP.schemas import QueryResponse
from tests.test_review_signin import Base

def spend(user, feature="question", *, points=100):
    user_id = user["id"]
    with gateway.call(gateway.Context(user_id, user_id, str(uuid4())), feature, points=points,
                      site_limited=usage.is_limited(user)) as call:
        call.settle(charged_points=points if feature == "question" else 0)


class UsageBase(Base):
    env = {"QUOTA_ENABLED": "true"}

    def setUp(self):
        super().setUp()
        small_limits(self)
        self.user = self.member()
        self.h = self.headers(self.user)
        self.document = db.create_document(self.user["id"], "a.pdf", pages=1)

    def used(self, feature="question", user=None):
        user = user or self.user
        return db.ledger_balance(user["id"], allowance.windows()["day_start"], feature=feature)["units"]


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
        self.assertEqual(self.used("upload"), 0)

    def test_a_failure_after_paid_work_started_keeps_the_upload_used(self):
        def fails_late(**kwargs):
            usage.paid()
            raise RuntimeError("OCR failed halfway")
        self.assertEqual(self.upload(fails_late).status_code, 202)
        self.assertEqual(self.used("upload"), 1)


class AccountShareTest(UsageBase):
    def grant_plan_room(self, user):
        db.set_override(user["id"], "credits_per_day", 2000, "test", "isolate the site pool")
        db.set_override(user["id"], "credits_per_week", 2000, "test", "isolate the site pool")

    def test_one_account_cannot_use_more_than_its_share_of_the_day(self):
        self.grant_plan_room(self.user)
        self.assertEqual(allowance.pool_limits("question"), (1000, 500))
        for _ in range(5):
            spend(self.user)
        with self.assertRaises(gateway.Refused) as caught:
            spend(self.user)
        self.assertIn("your share", caught.exception.public_detail)

    def test_a_second_account_can_still_use_the_service(self):
        other = self.member("other@example.org")
        for user in (self.user, other):
            self.grant_plan_room(user)
            for _ in range(5):
                spend(user)
        with self.assertRaises(gateway.Refused) as caught:
            spend(self.member("third@example.org"))
        self.assertIn("live demo has reached", caught.exception.public_detail)
        self.assertNotIn("tomorrow", caught.exception.public_detail)          # the demo's day ends at midnight in India, not the reader's

    def test_the_site_share_leaves_room_for_every_free_question_in_a_day(self):
        # Case A replaces the old small-pool exemption with a Free limit lower than the share.
        for _ in range(4):
            spend(self.user)
        with self.assertRaises(gateway.Refused) as caught:
            spend(self.user)
        self.assertIsNone(caught.exception.public_detail)

    def test_the_share_has_a_message_of_its_own(self):
        self.grant_plan_room(self.user)
        for _ in range(5):
            spend(self.user)
        with self.assertRaisesRegex(gateway.Refused, "credits_per_day") as refusal:
            spend(self.user)
        self.assertIn("your share", refusal.exception.public_detail)

    def test_the_route_answers_429_with_that_message(self):
        self.grant_plan_room(self.user)
        service = Mock()
        def answer(*args):
            usage.paid()
            meter.current().add("answer", 4000, 350, True)
            return QueryResponse(request_id="r", answer="ok", sources=[], model="m", collection_name="c")

        service.answer.side_effect = answer
        with patch.object(main_module.app.state, "rag_service", service, create=True):
            replies = [self.client.post("/query", headers=self.h, json={"document_id": self.document, "question": "What?"})
                       for _ in range(6)]
        self.assertEqual([response.status_code for response in replies], [200] * 5 + [429])
        self.assertEqual(replies[-1].headers["X-Citely-Limit"], "credits_per_day")
        self.assertIn("your share", replies[-1].json()["detail"])

    def test_admins_are_not_limited(self):
        admin = self.member("citelyapp.tech@gmail.com")
        for _ in range(12):
            spend(admin)
        self.assertEqual(db.ledger_pool_usage(allowance.windows()["day_start"])["site"]["question"], 0)

    def test_a_warning_is_logged_once_when_a_day_reaches_80_percent(self):
        users = [self.user, self.member("b@example.org")]
        with structlog.testing.capture_logs() as logs:
            for user in users:
                for _ in range(4):
                    spend(user)
        warnings = [entry for entry in logs if entry["event"] == "daily_budget_warning"]
        self.assertEqual(len(warnings), 1)
        self.assertEqual((warnings[0]["used"], warnings[0]["limit"]), (800, 1000))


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
        with patch.object(db, "embedding_budget_add", side_effect=RuntimeError("database down")):
            with self.assertRaises(RuntimeError):
                emb._DailyTokenLedger().reserve(self.day, 10, 100)


class DemoPoolDefaultsTest(Base):
    def test_the_global_pool_uses_the_owner_approved_caps(self):
        self.assertEqual(allowance.SITE_DAILY_LIMITS, {"upload": 10, "question": 20_000})        # owner, 2026-12-01

    def test_one_account_cannot_use_the_whole_default_pool(self):
        for feature in ("upload", "question"):
            cap, share = allowance.pool_limits(feature)
            self.assertLess(share, cap)
