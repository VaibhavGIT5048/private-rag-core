"""The capped refund belongs to the workspace and the day the work was charged."""

import threading
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from APP import db
from APP.accounts import allowance, usage
from APP.ai import meter
from tests.test_admin import Base

NOW = datetime(2030, 1, 2, 12, tzinfo=timezone.utc)
DAY = allowance.windows(NOW)["day_start"]


class RefundCapTest(Base):
    def setUp(self):
        super().setUp()
        self.member = self.user("member@example.org")
        self.workspace = self.member["id"]

    def charge(self, times):
        for index in range(times):
            entry = db.ledger_reserve(self.workspace, self.workspace, "question", str(index), 0, 1, 100, 600, now=NOW)
            db.ledger_settle(entry["id"], 1, 100, 12, 10, 0, True)

    def refund(self, index, cap, day=DAY):
        return db.ledger_refund(self.workspace, str(index), reason="unanswered", day_start=day, cap=cap, now=NOW)

    def used(self):
        return db.ledger_balance(self.workspace, DAY, feature="question")

    def test_the_cap_is_kept_and_only_a_granted_refund_gives_the_question_back(self):
        self.charge(4)
        self.assertEqual([self.refund(index, 2) for index in range(4)], [True, True, False, False])
        self.assertEqual(self.used(), {"units": 2, "credits": 200})

    def test_simultaneous_refunds_never_pass_the_cap(self):
        self.charge(10)
        results, start = [], threading.Barrier(10)

        def one(index):
            start.wait(timeout=10)
            results.append(self.refund(index, 3))

        threads = [threading.Thread(target=one, args=(index,)) for index in range(10)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(results.count(True), 3)
        self.assertEqual(self.used(), {"units": 7, "credits": 700})

    def test_a_refund_for_a_day_nothing_was_charged_on_is_refused(self):
        self.charge(1)
        self.assertFalse(self.refund(0, 5, DAY + timedelta(days=1)))
        self.assertEqual(self.used(), {"units": 1, "credits": 100})

    def test_the_route_refunds_on_the_day_the_question_was_charged(self):
        from APP import main
        from APP.rag.evidence import LIMITED_CONTEXT
        from APP.schemas import QueryResponse

        workspace = self.workspace
        moments = allowance.windows(NOW)
        opened_at = moments["day_reset"] - timedelta(seconds=30)

        class BeforeReset(datetime):
            @classmethod
            def now(cls, tz=None):
                return opened_at.astimezone(tz)

        def answer(*args):
            usage.paid()
            meter.current().add("answer", 4000, 350, True)
            return QueryResponse(request_id="r", answer=LIMITED_CONTEXT, sources=[], model="m", collection_name="c")

        self.service.answer.side_effect = answer
        body = {"document_id": db.create_document(workspace, "a.pdf"), "question": "what is the price"}
        original = allowance.windows
        with patch("APP.ai.gateway.datetime", BeforeReset), patch.object(
            main.allowance, "windows", side_effect=lambda now=None: original(now or moments["day_reset"])
        ):
            response = self.client.post("/query", headers=self.headers(self.member), json=body)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(db.ledger_balance(workspace, DAY, until=moments["day_reset"], feature="question")["credits"], 0)
        self.assertIn('"refunded": true', self.events("question.unanswered")[0]["detail"])
