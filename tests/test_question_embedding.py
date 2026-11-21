"""Epic 03, story 3.2, T3.2.5 task 3b: what a question's own embedding really billed is recorded in the ledger as one 0-point
`embedding` line under the question's request id, beside (never instead of) the question's single reservation. Points are unchanged.

The embedding provider reports through APP/ai/embedding_meter.py (embed_documents does, on the calling thread); the fake answer here
reports as it does, and the ledger rows are read back from PostgreSQL."""
import json
from unittest import mock

from APP import db
from APP.ai import embedding_meter
from APP.rag.evidence import UNVERIFIED_ANSWER
from tests import test_query_metering as metering

LINE = "feature, state, request_id, call_seq, reserved_units, charged_units, charged_credits, input_tokens, measured, adjust_reason"


class QuestionEmbedding(metering.Metering):
    def setUp(self):
        super().setUp()
        self.embeds = [(37, True)]           # what the embedding provider reports for the question: (billed tokens, reported by the provider)
        self.fail_after_embedding = False

    def fake_answer(self, owner_id, payload, key=None, on_event=None):
        for tokens, measured in self.embeds:
            embedding_meter.report(tokens, measured)
        if self.fail_after_embedding:
            raise RuntimeError("the model is down")
        return super().fake_answer(owner_id, payload, key, on_event)

    def lines(self, feature, workspace=None):
        with db._connect(owner=True) as conn:
            rows = conn.execute(f"SELECT {LINE} FROM ledger_entries WHERE workspace_id = ? AND feature = ? ORDER BY call_seq",
                                (workspace or self.member["id"], feature)).fetchall()
        return [dict(zip(LINE.split(", "), r)) for r in rows]


class TheQuestionEmbeddingIsRecorded(QuestionEmbedding):
    def test_one_embedding_line_with_the_billed_tokens_under_the_questions_request_id_charged_nothing(self):
        body = self.body()
        self.assertEqual(self.ask(body=body).status_code, 200)
        [line] = self.lines("embedding")
        [question] = self.lines("question")
        self.assertEqual((line["state"], line["request_id"], line["charged_credits"], line["charged_units"]),
                         ("settled", question["request_id"], 0, 0))
        self.assertEqual((line["input_tokens"], line["measured"]), (37, True))
        self.assertGreater(line["call_seq"], 0, "its own sequence number, apart from the question entry's")

    def test_the_question_still_has_exactly_one_reservation_and_its_points_do_not_change(self):
        self.assertEqual(self.ask().status_code, 200)
        [question] = self.lines("question")
        self.assertEqual((question["state"], question["charged_credits"], question["reserved_units"]), ("settled", 87, 1))
        self.assertEqual(self.charged(), 87)

    def test_several_reports_become_one_line_and_one_unreported_makes_it_not_measured(self):
        self.embeds = [(30, True), (12, False)]
        self.assertEqual(self.ask().status_code, 200)
        [line] = self.lines("embedding")
        self.assertEqual((line["input_tokens"], line["measured"]), (42, False))

    def test_a_question_that_embedded_nothing_has_no_line(self):
        self.embeds = []                                  # an answer from the cache
        self.assertEqual(self.ask().status_code, 200)
        self.assertEqual(self.lines("embedding"), [])

    def test_the_stream_route_records_it_too(self):
        r = self.ask("/query/stream")
        self.assertEqual(json.loads(r.text.splitlines()[-1])["type"], "done")
        [line] = self.lines("embedding")
        self.assertEqual(line["input_tokens"], 37)

    def test_a_question_with_the_users_own_key_still_pays_for_its_embedding_because_that_is_ours(self):
        self.assertEqual(self.ask(headers={"X-OpenAI-Api-Key": "sk-test-not-a-real-key"}).status_code, 200)
        [line] = self.lines("embedding")
        self.assertEqual(line["input_tokens"], 37)

    def test_an_answer_that_fails_after_the_embedding_still_records_what_was_billed(self):
        self.fail_after_embedding = True
        self.assertEqual(self.ask().status_code, 422)
        [line] = self.lines("embedding")
        self.assertEqual(line["input_tokens"], 37)

    def test_a_retry_after_a_failure_gets_its_own_sequence_numbers(self):
        body = self.body()
        self.fail_after_embedding = True
        self.assertEqual(self.ask(body=body).status_code, 422)
        self.fail_after_embedding = False
        self.assertEqual(self.ask(body=body).status_code, 200)
        seqs = [e["call_seq"] for f in ("question", "embedding") for e in self.lines(f)]
        self.assertEqual(len(seqs), 4)
        self.assertEqual(len(set(seqs)), 4, "no two entries of the request share a sequence number")

    def test_a_ledger_failure_while_recording_never_fails_the_answer_and_is_logged(self):
        real = metering.gateway.call

        def refuse_embedding(ctx, feature, **kw):
            if feature == "embedding":
                raise RuntimeError("ledger down")
            return real(ctx, feature, **kw)
        with mock.patch("APP.main.gateway.call", side_effect=refuse_embedding), mock.patch("APP.main.logger.exception") as logged:
            self.assertEqual(self.ask().status_code, 200)
        logged.assert_called_once()
        self.assertEqual(self.lines("embedding"), [])


class TheRefundIgnoresTheMeasurementLine(QuestionEmbedding):
    def test_an_unanswered_question_is_still_refunded_as_a_question_adjustment(self):
        self.text = UNVERIFIED_ANSWER
        self.assertEqual(self.ask().status_code, 200)
        refunds = [r for r in self.lines("question") if r["adjust_reason"]]
        self.assertEqual([(r["adjust_reason"], r["charged_credits"]) for r in refunds], [("unverified", -87)])
        self.assertEqual(self.charged(), 0)
        self.assertEqual([r["adjust_reason"] for r in self.lines("embedding")], [None], "the measurement line is not refunded")
