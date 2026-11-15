"""A question carries its own id, so a retry is answered once and charged once.

The workspace used to show a failed save after a good answer like a failed
question; asking again charged a second question and saved it twice. Now the
browser sends a client_question_id. The first request claims it (asked), the
answer moves it to answered with the response kept, and a retry with the same id
gets that response back with no new charge and no new chat turn. A failed answer
frees the id so it can be asked again; a claim abandoned by a crash is taken
over once it is stale; a second request while the first is still being answered
is refused.
"""

import json
from unittest.mock import patch

from APP import db
from APP.accounts import usage
from APP.schemas import QueryResponse
from tests.test_admin import Base

LIMITS = {"enabled": True, "uploads": 3, "questions": 5, "period": "total", "daily_uploads": 100,
          "daily_questions": 100, "max_upload_mb": 10, "max_pages": 200}
KEY = "q-0123456789abcdef"


def answer(text="The price is 10 [1]"):
    return QueryResponse(request_id="r", answer=text, sources=[], model="m", collection_name="c")


class QuestionOnceTest(Base):
    def setUp(self):
        super().setUp()
        usage.save_settings(LIMITS)
        self.member = self.user("member@example.org")
        self.body = {"document_id": db.create_document(self.member["id"], "a.pdf"), "question": "what is the price",
                     "client_question_id": KEY}
        self.service.answer.return_value = answer()

    def ask(self, path="/query", **extra):
        return self.client.post(path, headers=self.headers(self.member), json={**self.body, **extra})

    def fingerprint(self):
        from APP.main import question_fingerprint
        from APP.schemas import QueryRequest
        return question_fingerprint(QueryRequest(**self.body))

    def used(self):
        return usage.snapshot(self.member)["questions"]["used"]

    def test_a_retry_gets_the_same_answer_without_a_second_charge_or_turn(self):
        first = self.ask()
        self.assertEqual(first.status_code, 200)
        second = self.ask()
        self.assertEqual(second.status_code, 200)
        self.assertEqual(second.json()["answer"], first.json()["answer"])
        self.assertEqual(self.service.answer.call_count, 1)
        self.assertEqual(self.used(), 1)
        self.assertEqual(len(self.events("question")), 1)

    def test_the_streamed_route_honours_the_same_id(self):
        self.assertEqual(self.ask().status_code, 200)
        r = self.ask("/query/stream")
        lines = [json.loads(line) for line in r.text.splitlines() if line]
        self.assertEqual([e["type"] for e in lines], ["done"])
        self.assertEqual(lines[0]["response"]["answer"], "The price is 10 [1]")
        self.assertEqual((self.service.answer.call_count, self.used()), (1, 1))

    def test_a_failed_answer_frees_the_id_and_gives_the_question_back(self):
        self.service.answer.side_effect = RuntimeError("model unavailable")
        self.assertEqual(self.ask().status_code, 422)
        self.assertEqual(self.used(), 0)
        self.service.answer.side_effect = None
        self.assertEqual(self.ask().status_code, 200)
        self.assertEqual((self.service.answer.call_count, self.used()), (2, 1))

    def test_a_question_still_being_answered_is_not_answered_twice(self):
        self.assertEqual(db.claim_question(self.member["id"], KEY, self.fingerprint()), ("new", None))
        r = self.ask()
        self.assertEqual(r.status_code, 409)
        self.assertEqual((self.service.answer.call_count, self.used()), (0, 0))

    def test_a_claim_left_by_a_crash_is_taken_over_once_stale(self):
        self.assertEqual(db.claim_question(self.member["id"], KEY, self.fingerprint()), ("new", None))
        with patch.object(db, "QUESTION_STALE_SECONDS", -1):
            self.assertEqual(self.ask().status_code, 200)
        self.assertEqual(self.service.answer.call_count, 1)

    def test_ids_are_per_account(self):
        other = self.user("other@example.org")
        self.assertEqual(db.claim_question(other["id"], KEY, "x"), ("new", None))
        self.assertEqual(self.ask().status_code, 200)

    def test_without_an_id_every_request_is_a_new_question(self):
        body = {k: v for k, v in self.body.items() if k != "client_question_id"}
        for _ in range(2):
            self.assertEqual(self.client.post("/query", headers=self.headers(self.member), json=body).status_code, 200)
        self.assertEqual(self.used(), 2)

    def test_an_id_reused_for_a_different_question_is_refused_not_answered_with_the_old_one(self):
        self.assertEqual(self.ask().status_code, 200)
        r = self.ask(question="what is the discount")
        self.assertEqual(r.status_code, 409)
        other = db.create_document(self.member["id"], "b.pdf")
        self.assertEqual(self.ask(document_id=other).status_code, 409)
        self.assertEqual(self.service.answer.call_count, 1)

    def test_a_malformed_id_is_refused(self):
        self.assertEqual(self.ask(client_question_id="bad id!").status_code, 422)
