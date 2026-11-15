"""Giving back an unanswered question is capped per account per day, atomically.

The cap used to be checked by counting today's events and then giving the
question back: two answers finishing together both saw room and both were
given back, past the cap. And "today" for the cap was the UTC day while the
quota's day is QUOTA_TIMEZONE's. Now the give-back is one guarded update of the
same counter row the question was charged to, on the same day.
"""

import threading
from unittest.mock import patch

from APP import db
from APP.accounts import usage
from tests.test_admin import Base

DAY = "2030-01-02"
LIMITS = {"enabled": True, "uploads": 3, "questions": 50, "period": "total", "daily_uploads": 100,
          "daily_questions": 100, "max_upload_mb": 10, "max_pages": 200}


class RefundCapTest(Base):
    def setUp(self):
        super().setUp()
        usage.save_settings(LIMITS)
        self.member = self.user("member@example.org")

    def charge(self, times):
        with patch.object(usage, "today", return_value=DAY):
            for _ in range(times):
                usage.reserve(self.member, usage.QUESTION)

    def used(self):
        return db.usage_counts(self.member["id"], DAY)

    def test_the_cap_is_kept_and_only_a_granted_refund_gives_the_question_back(self):
        self.charge(4)
        granted = [db.refund_usage(self.member["id"], usage.QUESTION, day=DAY, cap=2) for _ in range(4)]
        self.assertEqual(granted, [True, True, False, False])
        counts = self.used()
        self.assertEqual((counts["account"]["question"], counts["account_today"]["question"], counts["daily"]["question"]), (2, 2, 2))

    def test_simultaneous_refunds_never_pass_the_cap(self):
        self.charge(10)
        results, start = [], threading.Barrier(10)

        def one():
            start.wait()
            results.append(db.refund_usage(self.member["id"], usage.QUESTION, day=DAY, cap=3))

        threads = [threading.Thread(target=one) for _ in range(10)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(results.count(True), 3)
        self.assertEqual(self.used()["account"]["question"], 7)

    def test_a_refund_for_a_day_nothing_was_charged_on_is_refused(self):
        self.charge(1)
        self.assertFalse(db.refund_usage(self.member["id"], usage.QUESTION, day="2030-01-03", cap=5))
        self.assertEqual(self.used()["account"]["question"], 1)

    def test_the_route_refunds_on_the_day_the_question_was_charged(self):
        from APP.rag.evidence import LIMITED_CONTEXT
        from APP.schemas import QueryResponse
        self.service.answer.return_value = QueryResponse(request_id="r", answer=LIMITED_CONTEXT, sources=[], model="m", collection_name="c")
        body = {"document_id": db.create_document(self.member["id"], "a.pdf"), "question": "what is the price"}
        with patch.object(usage, "today", return_value=DAY):
            self.assertEqual(self.client.post("/query", headers=self.headers(self.member), json=body).status_code, 200)
        counts = self.used()
        self.assertEqual(counts["account_today"].get("question"), 0)
        self.assertIn('"refunded": true', self.events("question.unanswered")[0]["detail"])
