"""The server is the only writer of chat history.

The workspace used to keep each conversation's messages in its own record (/state)
beside the server's chat turns, so the two could drift (a failed save lost an
answer the server had kept and charged). Now every answer is saved by the server
as a turn of its conversation (conversation_id, with the question's
client_question_id), the answer names its turn, and the workspace reads a
conversation's messages from GET /conversations/{id}/turns and never writes them.
"""

import json
from types import SimpleNamespace
from unittest.mock import Mock, patch

from APP import db
from APP.rag.service import RAGService
from APP.schemas import QueryRequest
from tests.test_admin import Base

CONV = "org:folder-1"


def fake_service():
    service = RAGService.__new__(RAGService)
    service.settings = SimpleNamespace(qdrant_collection="test")
    service.chat_provider = Mock(chat_model="test")
    service._load_document_artifacts = Mock(side_effect=lambda ident, owner: (ident, None, []))
    service._rewrite_query_if_needed = Mock(side_effect=lambda q, history, provider: q)
    service._generate_answer = Mock(return_value=("The answer [C1].", False))
    service.get_document_pages = Mock(return_value=[])
    return service


class ConversationTurnsTest(Base):
    def setUp(self):
        super().setUp()
        self.member = self.user("member@example.org")
        self.doc = db.create_document(self.member["id"], "a.pdf")

    def ask(self, service, **extra):
        from langchain_core.documents import Document
        retrieve = lambda **kw: [(Document(page_content="Evidence", metadata={"source": "a.pdf", "page": 1}), 0.5)]
        with patch("APP.rag.service.hybrid_retrieve", side_effect=retrieve), \
             patch("APP.rag.service.expand_with_neighbors_scored", side_effect=lambda **kw: kw["results"]):
            return service.answer(self.member["id"], QueryRequest(document_id=self.doc, question="What is it?", **extra))

    def test_an_answer_is_saved_as_a_turn_of_its_conversation_and_names_it(self):
        result = self.ask(fake_service(), conversation_id=CONV, client_question_id="q-0123456789abcdef")
        [turn] = [dict(t) for t in db.list_conversation_turns(self.member["id"], CONV)]
        self.assertEqual((turn["id"], turn["conversation_id"], turn["client_question_id"]), (result.turn_id, CONV, "q-0123456789abcdef"))

    def test_the_question_is_read_in_the_context_of_its_own_conversation_only(self):
        db.create_chat_turn(self.doc, self.member["id"], "legacy", "a", "[]")                              # before conversations had ids
        db.create_chat_turn(self.doc, self.member["id"], "mine", "a", "[]", conversation_id=CONV)
        db.create_chat_turn(self.doc, self.member["id"], "another conversation", "a", "[]", conversation_id="org:" + self.doc)
        service = fake_service()
        self.ask(service, conversation_id=CONV)
        history = service._rewrite_query_if_needed.call_args.args[1]
        self.assertEqual([t["question"] for t in history], ["legacy", "mine"])

    def test_the_route_lists_a_conversations_turns_oldest_first_for_its_owner_only(self):
        first = db.create_chat_turn(self.doc, self.member["id"], "one", "a1", json.dumps([]), conversation_id=CONV)
        second = db.create_chat_turn(self.doc, self.member["id"], "two", "a2", json.dumps([]), conversation_id=CONV)
        db.create_chat_turn(self.doc, self.member["id"], "elsewhere", "a", "[]", conversation_id="org:other")
        body = self.client.get(f"/conversations/{CONV}/turns", headers=self.headers(self.member)).json()
        self.assertEqual([t["id"] for t in body], [first, second])
        self.assertEqual(body[0]["question"], "one")
        stranger = self.user("stranger@example.org")
        self.assertEqual(self.client.get(f"/conversations/{CONV}/turns", headers=self.headers(stranger)).json(), [])

    def test_deleting_a_conversation_deletes_its_turns_only(self):
        db.create_chat_turn(self.doc, self.member["id"], "one", "a", "[]", conversation_id=CONV)
        keep = db.create_chat_turn(self.doc, self.member["id"], "other", "a", "[]", conversation_id="org:other")
        r = self.client.delete(f"/conversations/{CONV}/turns", headers=self.headers(self.member))
        self.assertEqual(r.json(), {"deleted": 1})
        self.assertEqual(list(db.list_conversation_turns(self.member["id"], CONV)), [])
        self.assertEqual([t["id"] for t in db.list_conversation_turns(self.member["id"], "org:other")], [keep])

    def test_a_documents_old_history_holds_only_turns_from_before_conversations_were_named(self):
        legacy = db.create_chat_turn(self.doc, self.member["id"], "legacy", "a", "[]")
        db.create_chat_turn(self.doc, self.member["id"], "named", "a", "[]", conversation_id=CONV)
        self.app_service()
        body = self.client.get(f"/documents/{self.doc}/history", headers=self.headers(self.member)).json()
        self.assertEqual([t["id"] for t in body], [legacy])

    def test_deleting_a_documents_old_history_never_touches_a_named_conversation(self):
        db.create_chat_turn(self.doc, self.member["id"], "legacy", "a", "[]")
        named = db.create_chat_turn(self.doc, self.member["id"], "folder question", "a", "[]", conversation_id=CONV)
        r = self.client.delete(f"/documents/{self.doc}/history", headers=self.headers(self.member))
        self.assertEqual(r.json(), {"deleted": 1})
        self.assertEqual([t["id"] for t in db.list_conversation_turns(self.member["id"], CONV)], [named])

    def app_service(self):
        from APP.main import app
        real = fake_service()
        app.state.rag_service = real

    def test_a_malformed_conversation_id_is_refused(self):
        self.assertEqual(self.client.get("/conversations/bad%20id!/turns", headers=self.headers(self.member)).status_code, 422)
        self.assertEqual(self.client.post("/query", headers=self.headers(self.member),
                                          json={"document_id": self.doc, "question": "q", "conversation_id": "bad id!"}).status_code, 422)
