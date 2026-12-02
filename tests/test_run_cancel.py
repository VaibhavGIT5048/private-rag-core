"""Stopping a whole-document run: the person's Stop reaches the server, the run ends before its next model call, the points for the
work already done are charged and the rest of the reservation is released.

Decisions (owner, 2026-12-02): a stopped run is charged for the work done. The signal is a key in the shared state store, read between
the run's steps; the ledger entry stays the one owner of what was charged.
"""
import json
from unittest.mock import patch

from APP import db
from APP.ops import cancel, paid, throttle
from tests.test_analysis_routes import ASK, AnalysisRoutes, MeteredChat

QID = "calc-question-0001"


class StopAfter(MeteredChat):
    """The fake model that asks to stop the run once it has answered `calls` times, as a person pressing Stop would."""
    def __init__(self, user_id, calls):
        super().__init__()
        self.user_id, self.limit = user_id, calls

    def complete_messages(self, messages, **kwargs):
        paid.mark()                                  # a real provider marks the request paid before its call goes out
        reply = super().complete_messages(messages, **kwargs)
        if len(self.calls) >= self.limit:
            cancel.request(self.user_id, QID)
        return reply


class RunCancel(AnalysisRoutes):
    def stream(self, who=None, qid=QID, question=ASK):
        body = {"document_id": self.doc, "question": question, "conversation_id": "org:" + self.doc, "client_question_id": qid}
        with self.client.stream("POST", "/query/stream", json=body, headers=self.headers(who or self.member)) as r:
            self.assertEqual(r.status_code, 200, r.read())
            return [json.loads(line) for line in r.iter_lines() if line]

    def stop(self, who=None, qid=QID):
        return self.client.post("/query/cancel", json={"client_question_id": qid}, headers=self.headers(who or self.member))

    def test_the_stream_says_when_a_run_can_be_stopped(self):
        self.assertEqual(self.stream()[0], {"type": "started", "stoppable": True})
        self.assertEqual(self.stream(qid="plain-question-0001", question="What are the payment terms?")[0], {"type": "started", "stoppable": False})

    def test_a_stop_before_the_first_model_call_ends_the_run_and_charges_nothing(self):
        self.assertEqual(self.stop().status_code, 202)
        lines = self.stream()
        self.assertEqual(lines[-1], {"type": "cancelled"})
        self.assertEqual(self.chat.calls, [])
        [row] = self.ledger()
        self.assertEqual((row["state"] != "reserved", row["charged_credits"]), (True, 0))

    def test_a_stop_in_the_middle_charges_the_work_done_and_releases_the_rest(self):
        chat = StopAfter(self.member["id"], 4)            # the plan and some reading are done when the stop is asked for
        from APP.main import app
        from tests.test_analysis_routes import service_with
        from tests.test_analysis_pipeline import invoices
        app.state.rag_service = service_with({self.doc: invoices(30)}, chat)       # many waves: the stop lands between two of them
        lines = self.stream()
        self.assertEqual(lines[-1], {"type": "cancelled"})
        self.assertGreaterEqual(len(chat.calls), 1)
        [row] = self.ledger()
        self.assertNotEqual(row["state"], "reserved")
        self.assertGreater(row["charged_credits"], 0)
        self.assertLess(row["charged_credits"], row["reserved_credits"])
        # the person can ask the same question again: the stop is forgotten, not carried into the new run
        chat.limit = 10**9
        again = self.stream()
        self.assertEqual(again[-1]["type"], "done")

    def test_a_stop_after_the_answer_changes_nothing(self):
        done = self.stream()
        self.assertEqual(done[-1]["type"], "done")
        before = self.ledger()
        self.assertEqual(self.stop().status_code, 202)
        self.assertEqual(self.ledger(), before)
        self.assertEqual(self.stream()[-1]["type"], "done")                            # the kept answer, as before

    def test_stopping_twice_is_the_same_as_once(self):
        self.assertEqual([self.stop().status_code, self.stop().status_code], [202, 202])
        self.assertEqual(self.stream()[-1], {"type": "cancelled"})

    def test_someone_elses_stop_never_stops_my_run(self):
        stranger = self.user("stranger-stop@example.org")
        self.assertEqual(self.stop(who=stranger).status_code, 202)                     # same question id, other account
        self.assertEqual(self.stream()[-1]["type"], "done")

    def test_a_bad_body_and_a_missing_sign_in_are_refused(self):
        self.assertEqual(self.client.post("/query/cancel", json={"client_question_id": "x"}, headers=self.headers(self.member)).status_code, 422)
        self.assertEqual(self.client.post("/query/cancel", json={}, headers=self.headers(self.member)).status_code, 422)
        self.assertEqual(self.client.post("/query/cancel", json={"client_question_id": QID}).status_code, 401)

    def test_when_the_state_store_is_down_stopping_says_so_and_a_run_is_not_harmed(self):
        with patch.object(throttle, "_storage") as store:
            store.incr.side_effect = ConnectionError("down")
            self.assertEqual(self.stop().status_code, 503)
        with patch.object(throttle, "_storage") as store:
            store.get.side_effect = ConnectionError("down")
            self.assertEqual(self.stream()[-1]["type"], "done")                          # the check cannot read: the run goes on

    def test_the_store_never_holds_the_question_id_or_the_account(self):
        cancel.request(self.member["id"], QID)
        self.assertNotIn(QID, cancel._key(self.member["id"], QID))
        self.assertNotIn(self.member["id"], cancel._key(self.member["id"], QID))
