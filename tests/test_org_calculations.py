"""Whole-document calculations in an organization's shared chat (2026-12-11), the same ones the personal chat has: @citely reads every
page of the file, sums in code, and answers with the results first. The answer is a shared message; it costs what a run costs
(reserved to its estimate, settled to what was used) and never writes private chat turns inside the organization.
The model is the fake of the pipeline tests."""
import json
from types import SimpleNamespace
from unittest.mock import Mock, patch

from langchain_core.documents import Document

from APP import db
from APP.analysis import pipeline as analysis_pipeline
from APP.main import app
from tests.safety_helpers import owner_rows
from tests.test_analysis_pipeline import invoices
from tests.test_analysis_routes import MeteredChat, service_with
from tests.test_org_routes import RouteBase

ASK = "@citely Make a table of all invoices and give the total"


class OrgBase(RouteBase):
    def setUp(self):
        super().setUp()
        self.org = self.make_org()
        self.editor, self.other = self.person(1), self.person(2)
        self.join(self.org, self.editor)
        self.join(self.org, self.other)
        self.doc = db.create_document(self.owner["id"], "invoices.pdf", pages=6, tenant_id=self.org)
        self.chat_model = MeteredChat()
        self.service = service_with({self.doc: invoices(3)}, self.chat_model)
        app.state.rag_service = self.service
        self.enterContext(patch("APP.extraction.store.revision", return_value=1))
        self.enterContext(patch("APP.accounts.usage.is_limited", return_value=False))
        retrieve = lambda **kw: [(Document(page_content="Payment is due in thirty days.", metadata={"source": "invoices.pdf", "page": 1, "document_id": self.doc}), 0.5)]
        for target, effect in (("APP.rag.service.hybrid_retrieve", retrieve), ("APP.rag.service.expand_with_neighbors_scored", lambda **kw: kw["results"])):
            self.enterContext(patch(target, side_effect=effect))
        self.path = f"/orgs/{self.org}/documents/{self.doc}/chat"

    def room(self, points=1_000_000):
        for key in ("credits_per_day", "credits_per_week"):
            db.set_override(self.org, key, points, "test", "room for whole-document runs")

    def send(self, person, key, body):
        return self.post(self.path + "/messages", person, {"client_message_id": key, "body": body})

    def replies(self, person=None):
        return [m for m in self.get(self.path, person or self.owner).json()["messages"] if m.get("kind") == "citely"]

    def ledger(self):
        return owner_rows("SELECT workspace_id, user_id, state, reserved_credits, charged_credits FROM ledger_entries "
                          "WHERE feature = 'question' AND workspace_id = ? ORDER BY created_at", (self.org,))


class OrgCalculations(OrgBase):
    def test_a_calculation_reads_every_page_and_is_answered_in_the_chat(self):
        self.room()
        self.assertEqual(self.send(self.editor, "calc-0001", ASK).status_code, 201)
        [reply] = self.replies()
        self.assertIn("6000.00", reply["body"])
        self.assertFalse(reply.get("error_code"))
        self.assertEqual(len(reply["sources"]), 6)                                 # an invoice number and a total, three times
        self.assertTrue(all(s["document_id"] == self.doc for s in reply["sources"]))
        [(workspace, user, state, reserved, charged)] = self.ledger()
        self.assertEqual((workspace, user, state), (self.org, self.editor["id"], "settled"))
        self.assertGreater(charged, 0)

    def test_it_reserves_what_the_run_is_estimated_to_cost_not_the_ordinary_ceiling(self):
        self.room()
        docs = self.service.analysis_docs(self.editor["id"], [self.doc]) if False else None
        with db.as_tenant(self.org, self.editor["id"]):
            docs = self.service.analysis_docs(self.editor["id"], [self.doc])
        expected = analysis_pipeline.estimate(docs, ASK.replace("@citely ", ""))
        self.send(self.editor, "calc-0002", ASK)
        [(_, _, _, reserved, _)] = self.ledger()
        self.assertEqual(reserved, expected)

    def test_a_calculation_writes_no_private_chat_turns_inside_the_organization(self):
        self.room()
        self.send(self.editor, "calc-0003", ASK)
        self.assertEqual(owner_rows("SELECT COUNT(*) FROM chat_turns WHERE tenant_id = ?", (self.org,)), [(0,)])

    def test_the_same_calculation_asked_again_runs_again_and_is_charged_again(self):
        self.room()
        self.send(self.editor, "calc-0004", ASK)
        self.send(self.other, "calc-0005", ASK)
        self.assertEqual([r["cache_hit"] for r in self.replies()], [False, False])
        self.assertEqual(len(self.ledger()), 2)

    def test_a_run_bigger_than_the_organizations_allowance_is_refused_with_a_message_and_costs_nothing(self):
        self.room(points=5)
        self.assertEqual(self.send(self.editor, "calc-0006", ASK).status_code, 201)
        [reply] = self.replies()
        self.assertEqual(reply["error_code"], "run_too_large")
        self.assertIn("cannot run on your plan", reply["body"])
        self.assertEqual(self.ledger(), [])
        self.assertEqual(self.chat_model.calls, [])                                # no model was asked

    def test_a_follow_up_carries_the_askers_own_last_calculation_and_never_another_persons(self):
        self.room()
        self.send(self.editor, "calc-0007", ASK)
        seen = []
        real = analysis_pipeline.run
        self.enterContext(patch("APP.analysis.pipeline.run", side_effect=lambda q, *a, **k: (seen.append(q), real(q, *a, **k))[1]))
        self.send(self.editor, "calc-0008", "@citely And the average for those?")
        self.send(self.other, "calc-0009", "@citely And the average for those?")
        self.assertEqual(len(seen), 1)                                             # the other member's follow-up carries nothing of the editor's:
        self.assertIn("invoices", seen[0].lower())                                 # it is not a calculation, and only the editor's own question was carried
        self.assertEqual(self.replies(self.owner)[-1]["body"], "Thirty days [1].")

    def test_another_question_in_the_same_message_is_answered_from_passages_below(self):
        self.room()
        self.send(self.editor, "calc-0010", "@citely What is the total of all invoices? What are the payment terms?")
        [reply] = self.replies()
        self.assertIn("6000.00", reply["body"])
        self.assertIn("Your other question", reply["body"])
        self.assertIn("Thirty days", reply["body"])

    def test_an_answer_longer_than_a_chat_message_may_be_is_cut_with_a_note_not_lost(self):
        from APP.schemas import QueryResponse
        huge = "| Invoice | Total |\n| --- | --- |\n" + "| LMT-001 | INR 1.00 |\n" * 20000
        self.service.answer = Mock(return_value=QueryResponse(request_id="r", answer=huge, sources=[], model="m", collection_name="c"))
        self.room()
        self.assertEqual(self.send(self.editor, "calc-0012", ASK).status_code, 201)
        [reply] = self.replies()
        self.assertFalse(reply.get("error_code"))
        self.assertLessEqual(len(reply["body"]), 262144)
        self.assertIn("too long for the chat", reply["body"])

    def test_a_reader_cannot_start_a_calculation(self):
        reader = self.person(3)
        self.join(self.org, reader, "reader")
        self.assertEqual(self.send(reader, "calc-0011", ASK).status_code, 404)
        self.assertEqual(self.ledger(), [])


class EverySliceReachesTheSharedChat(OrgBase):
    """The later slices of the calculation plan run through the same pipeline, so an organization's @citely does them too: one case per
    family, each answered as a shared message, charged as a run, and writing no private turn."""
    FIELDS = [{"name": "invoice_number", "label": "Invoice", "type": "text"}, {"name": "vendor", "label": "Vendor", "type": "text"},
              {"name": "total", "label": "Total", "type": "money"}]
    CASES = (
        ("statistics", "What is the median of all invoice totals?", {"op": "median", "field": "total"}, "INR 2,000.00"),
        ("financial", "What is the total of all invoices with 18% tax added?", {"op": "add_tax", "field": "total", "rate": 18}, "INR 7,080.00"),
        ("interest", "Calculate the compound interest on the total of all invoices at 10% for 2 years",
         {"op": "compound_interest", "field": "total", "rate": 10, "term": 2, "unit": "years"}, "INR 1,260.00"),
        ("probability", "What is the probability that an invoice is from Lucerne Office Services?",
         {"op": "probability", "event": {"field": "vendor", "equals": "Lucerne Office Services"}}, "100.00%"),
        ("estimation", "What would all the invoices total if costs rise by 10%?", {"op": "what_if", "field": "total", "change": 10}, "INR 6,600.00"),
    )

    def ask_with(self, question, operation):
        plan = {"record_type": "invoice", "key_fields": ["invoice_number"], "fields": self.FIELDS, "operations": [operation], "filters": []}
        self.chat_model = MeteredChat(plan)
        app.state.rag_service = service_with({self.doc: invoices(3)}, self.chat_model)
        self.room()
        self.assertEqual(self.send(self.editor, f"slice-{abs(hash(question)) % 10**8:08d}", "@citely " + question).status_code, 201)
        return self.replies()[-1]

    def test_each_family_is_answered_in_the_shared_chat(self):
        for family, question, operation, expected in self.CASES:
            with self.subTest(family=family):
                reply = self.ask_with(question, operation)
                self.assertFalse(reply.get("error_code"), reply["body"])
                self.assertIn(expected, reply["body"])
        self.assertEqual(owner_rows("SELECT COUNT(*) FROM chat_turns WHERE tenant_id = ?", (self.org,)), [(0,)])
        self.assertEqual(len(self.ledger()), len(self.CASES))

    def test_a_calculation_of_numbers_alone_reads_no_page_in_the_shared_chat_either(self):
        reply = self.ask_with("What is (120 * 1.18) / 4?", {"op": "expression", "expression": "(120 * 1.18) / 4"})
        self.assertIn("**35.4**", reply["body"])
        self.assertIn("No pages were read", reply["body"])
        self.assertEqual(len(self.chat_model.calls), 1)

    def test_a_missing_number_is_asked_for_in_the_chat_and_nothing_is_guessed(self):
        reply = self.ask_with("What is the total of all invoices with tax added?", {"op": "add_tax", "field": "total", "rate": 18})
        self.assertIn("I need a number from you", reply["body"])
        self.assertNotIn("7,080", reply["body"])
