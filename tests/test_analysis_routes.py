"""Epic 04 T4.1.6 through the real routes: priced and refused before anything is charged, answered in the ordinary question
flow (claim, reservation, settlement), saved with how it was answered. The model is the fake of the pipeline tests."""
import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import Mock, patch

from langchain_core.documents import Document

from APP import db
from APP.ai import credits, meter
from APP.main import app
from APP.rag.service import RAGService
from tests.test_admin import Base
from tests.test_analysis_pipeline import FakeChat, invoices

ASK = "Make a table of all invoices and give the total"


class MeteredChat(FakeChat):
    """The fake model, reporting its token use as the real provider does."""
    def complete_messages(self, messages, **kwargs):
        reply = super().complete_messages(messages, **kwargs)
        meter.current().add(kwargs.get("purpose", "answer"), sum(len(m["content"]) for m in messages) // 4, len(reply) // 4, True)
        return reply


def service_with(pages_by_document, chat):
    service = RAGService.__new__(RAGService)
    service.settings = SimpleNamespace(qdrant_collection="test")
    service.chat_provider = chat
    service._load_document_artifacts = Mock(side_effect=lambda ident, owner: (ident, None, []))
    service._rewrite_query_if_needed = Mock(side_effect=lambda q, history, provider: q)
    service._generate_answer = Mock(return_value=("Thirty days [C1].", False))
    service.get_document_pages = Mock(side_effect=lambda ident, owner: [{"page": i + 1, "text": t, "extraction_version": "v1"}
                                                                        for i, t in enumerate(pages_by_document.get(ident, []))])
    return service


class AnalysisRoutes(Base):
    def setUp(self):
        super().setUp()
        self.member = self.user("calc@example.org")
        for key in ("credits_per_day", "credits_per_week"):      # room for long runs; the refusal has its own test
            db.set_override(self.member["id"], key, 1_000_000, "test", "room for whole-document runs")
        self.doc = db.create_document(self.member["id"], "invoices.pdf", pages=6)
        self.chat = MeteredChat()
        p = patch("APP.accounts.usage.is_limited", return_value=False); p.start(); self.addCleanup(p.stop)   # not the shared live-demo pool
        self.service = service_with({self.doc: invoices(3)}, self.chat)
        app.state.rag_service = self.service                    # Base puts the app's own service back afterwards
        retrieve = lambda **kw: [(Document(page_content="Payment is due in thirty days.", metadata={"source": "invoices.pdf", "page": 1}), 0.5)]
        for target, effect in (("APP.rag.service.hybrid_retrieve", retrieve), ("APP.rag.service.expand_with_neighbors_scored", lambda **kw: kw["results"])):
            p = patch(target, side_effect=effect); p.start(); self.addCleanup(p.stop)

    def ask(self, question=ASK, who=None, **extra):
        body = {"document_id": self.doc, "question": question, "conversation_id": "org:" + self.doc, **extra}
        return self.client.post("/query", json=body, headers=self.headers(who or self.member))

    def ledger(self):
        with db._connect() as conn:
            db._service_in(conn)
            return [dict(r) for r in conn.execute("SELECT feature, state, reserved_credits, charged_credits FROM ledger_entries "
                                                  "WHERE user_id = ? AND feature = 'question' ORDER BY created_at", (self.member["id"],)).fetchall()]

    def test_a_follow_up_with_another_question_answers_both_the_calculation_and_the_other_question(self):
        self.assertEqual(self.ask(client_question_id="calc-first-0001").status_code, 200)
        r = self.ask("And the average of those? What are the payment terms?", client_question_id="calc-second-0002")
        self.assertEqual(r.status_code, 200, r.text)
        body = r.json()
        self.assertEqual(body["strategy"], "combined")
        self.assertIn("**Your other question**", body["answer"])
        self.assertIn("Thirty days", body["answer"])

    def test_a_calculation_is_answered_from_every_page_saved_and_charged_once(self):
        r = self.ask(client_question_id="calc-question-0001")
        self.assertEqual(r.status_code, 200, r.text)
        body = r.json()
        self.assertEqual(body["strategy"], "whole_document")
        self.assertIn("6000.00", body["answer"])
        self.assertEqual(len(body["sources"]), 6)                                      # an invoice number and a total, three times
        [row] = self.ledger()
        self.assertEqual(row["state"], "settled")
        self.assertGreaterEqual(row["reserved_credits"], row["charged_credits"])
        self.assertGreater(row["charged_credits"], 0)
        listed = self.client.get(f"/conversations/org:{self.doc}/turns", headers=self.headers(self.member))
        self.assertEqual(listed.status_code, 200, listed.text)
        turns = listed.json()
        self.assertEqual([t["strategy"] for t in turns], ["whole_document"])
        again = self.ask(client_question_id="calc-question-0001")                      # the same question again: kept, not charged
        self.assertEqual(again.json()["answer"], body["answer"])
        self.assertEqual(len(self.ledger()), 1)

    def test_a_follow_up_to_a_calculation_is_routed_priced_and_planned_with_it(self):
        first = self.ask(client_question_id="calc-question-0002")
        self.assertEqual(first.json()["strategy"], "whole_document")
        follow = self.ask("And what is the average of those?", client_question_id="calc-question-0003")
        self.assertEqual(follow.status_code, 200, follow.text)
        self.assertEqual(follow.json()["strategy"], "whole_document")
        planned = [c for c in self.chat.calls if c.startswith("PLAN REQUEST")]
        self.assertIn("all invoices", planned[-1])
        self.assertIn("average of those", planned[-1])
        turns = self.client.get(f"/conversations/org:{self.doc}/turns", headers=self.headers(self.member)).json()
        self.assertEqual([t["question"] for t in turns], [ASK, "And what is the average of those?"])    # saved as asked
        self.assertEqual(len(self.ledger()), 2)
        self.assertTrue(all(row["state"] == "settled" for row in self.ledger()))

    def test_only_the_askers_own_conversation_is_followed(self):
        other = self.user("other-calc@example.org")
        theirs = db.create_document(other["id"], "invoices.pdf", pages=6)       # their own calculation, in a conversation of the same name
        db.create_chat_turn(theirs, other["id"], ASK, "x", "[]", conversation_id="org:" + self.doc, strategy="whole_document")
        r = self.ask("And what is the average of those?")
        self.assertEqual(r.status_code, 200, r.text)
        self.assertNotEqual(r.json().get("strategy"), "whole_document")
        self.assertFalse([c for c in self.chat.calls if c.startswith("PLAN REQUEST")])

    def test_the_reservation_is_the_runs_own_estimate_not_the_question_ceiling(self):
        big = invoices(40)
        app.state.rag_service = service_with({self.doc: big}, self.chat)
        r = self.ask()
        self.assertEqual(r.status_code, 200, r.text)
        [row] = self.ledger()
        self.assertGreater(row["reserved_credits"], credits.CEILING)

    def test_the_meter_moves_by_exactly_what_a_calculation_cost_on_the_real_free_plan(self):
        for key in ("credits_per_day", "credits_per_week"):                 # Free's own 4,000 / 10,000 (owner, 2026-12-01)
            db.clear_override(self.member["id"], key, "test", "the real plan")
        app.state.rag_service = service_with({self.doc: invoices(10)}, self.chat)
        r = self.ask()
        self.assertEqual(r.status_code, 200, r.text)
        with db._connect() as conn:
            db._service_in(conn)
            charged, created = conn.execute("SELECT charged_credits, created_at FROM ledger_entries WHERE user_id = ? AND feature = 'question'",
                                            (self.member["id"],)).fetchone()
        self.assertGreater(charged, 0)
        meters = self.client.get("/workspace/allowance", headers=self.headers(self.member)).json()["questions"]
        self.assertEqual(meters["five_hour"], {"used_percent": 100 * charged // 4000,
                                               "resets_at": (created + timedelta(hours=5)).strftime("%Y-%m-%dT%H:%M:%SZ")})
        self.assertEqual(meters["week"]["used_percent"], 100 * charged // 10_000)
        self.assertEqual(meters["day"], meters["five_hour"])                # older tabs read the same meter
        self.assertGreater(meters["five_hour"]["used_percent"], 0, "the run moved the meter")

    def test_a_run_bigger_than_the_whole_plan_says_so_and_never_promises_a_reset(self):
        db.set_override(self.member["id"], "credits_per_day", 400, "test", "Free's five hours")
        app.state.rag_service = service_with({self.doc: invoices(20)}, self.chat)            # 40 pages: about 870 points
        r = self.ask()
        self.assertEqual(r.status_code, 413, r.text)
        self.assertIn("more than your whole 5-hour question allowance", r.json()["detail"])
        self.assertRegex(r.json()["detail"], r"pages 1 to \d+")
        self.assertEqual(self.chat.calls, [])
        self.assertEqual(self.ledger(), [])

    def test_a_run_that_fits_the_plan_but_not_what_is_left_waits_for_the_exact_reset(self):
        db.set_override(self.member["id"], "credits_per_day", 400, "test", "Free's five hours")
        spent_at = datetime.now(timezone.utc) - timedelta(hours=1)
        db.ledger_adjust(self.member["id"], feature="question", units=1, credits=300, reason="test spend", key="earlier", now=spent_at)
        r = self.ask()
        self.assertEqual(r.status_code, 429, r.text)
        self.assertEqual(r.json()["resets_at"], (spent_at + timedelta(hours=5)).strftime("%Y-%m-%dT%H:%M:%SZ"))
        self.assertEqual(self.chat.calls, [])

    def test_over_the_page_limit_nothing_is_charged_and_the_reason_is_said(self):
        app.state.rag_service = service_with({self.doc: ["x"] * 101}, self.chat)
        r = self.ask(client_question_id="calc-question-0002")
        self.assertEqual(r.status_code, 413, r.text)
        self.assertIn("100 pages", r.json()["detail"])
        self.assertEqual(self.ledger(), [])
        self.assertEqual(self.chat.calls, [])
        app.state.rag_service = self.service
        self.assertEqual(self.ask(client_question_id="calc-question-0002").status_code, 200)     # the question id is free again

    def test_the_person_can_answer_the_other_way_and_it_is_not_the_kept_answer(self):
        first = self.ask(client_question_id="calc-question-0003").json()
        other = self.ask(client_question_id="calc-question-0003", mode="passages")
        self.assertEqual(other.status_code, 409, other.text)                           # one id, one question: the mode is part of it
        passages = self.ask(client_question_id="calc-question-0004", mode="passages").json()
        self.assertEqual(passages["strategy"], "passages")
        self.assertNotEqual(passages["answer"], first["answer"])
        forced = self.ask("Who is the supplier?", mode="whole_document").json()
        self.assertEqual(forced["strategy"], "whole_document")
        self.assertEqual(self.ask(mode="anything-else").status_code, 422)

    def test_a_calculation_with_another_question_does_both_and_numbers_the_citations_once(self):
        r = self.ask("What is the total of all invoices? What are the payment terms?")
        self.assertEqual(r.status_code, 200, r.text)
        body = r.json()
        self.assertEqual(body["strategy"], "combined")
        self.assertIn("6000.00", body["answer"])
        self.assertIn("Thirty days [7]", body["answer"])
        self.assertEqual(len(body["sources"]), 7)
        self.assertEqual(len(self.ledger()), 1)
        turns = db.list_conversation_turns(self.member["id"], "org:" + self.doc)
        self.assertEqual(len(turns), 1)                                                # one question, one saved turn

    def test_several_questions_search_for_each_one(self):
        from APP.rag import service as module
        r = self.ask("What is the payment term? And who approved the contract?")
        self.assertEqual(r.json()["strategy"], "multi_part")
        self.assertEqual([c.kwargs["query"] for c in module.hybrid_retrieve.call_args_list], ["What is the payment term?", "who approved the contract?"])

    def test_someone_elses_file_is_not_read(self):
        stranger = self.user("stranger-calc@example.org")
        r = self.ask(who=stranger)
        self.assertEqual(r.status_code, 404)
        self.assertEqual(self.chat.calls, [])

    def test_the_stream_reports_progress_then_the_finished_answer(self):
        body = {"document_id": self.doc, "question": ASK, "conversation_id": "org:" + self.doc}
        with self.client.stream("POST", "/query/stream", json=body, headers=self.headers(self.member)) as r:
            lines = [json.loads(line) for line in r.iter_lines() if line]
        self.assertTrue(any("Reading pages" in l.get("text", "") for l in lines if l["type"] == "delta"), lines[:3])
        self.assertEqual(lines[-1]["type"], "done")
        self.assertEqual(lines[-1]["response"]["strategy"], "whole_document")
