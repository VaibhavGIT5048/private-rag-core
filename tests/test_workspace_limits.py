"""What one account may store in the workspace, and who a question may name.

- Workspace state, note history and highlights grew without a ceiling: one
  account could fill the database. Each now has a per-account cap, and the
  lists that can grow are paged.
- A visit's start was written to the events table on every presence call.
- /query reserved quota and, for crisis wording, saved a chat turn naming any
  document id the caller typed, owned or not. A turn pointing at a victim's
  document also blocked the victim from deleting it (foreign key). Every id is
  now checked as an owned document before anything is reserved or run.
"""

import json
import uuid
from unittest.mock import Mock, patch

import APP.main as main_module
from APP import db
from APP.schemas import QueryResponse
from tests.test_review_signin import Base


class WorkspaceBase(Base):
    def setUp(self):
        super().setUp()
        self.user = self.member()
        self.h = self.headers(self.user)

    def put(self, key, value, revision=0):
        return self.client.put(f"/state/{key}", json={"value": value, "revision": revision}, headers=self.h)


class StateCapsTest(WorkspaceBase):
    def test_a_new_key_over_the_key_cap_is_refused_but_existing_keys_still_save(self):
        with patch.object(db, "MAX_STATE_KEYS", 3):
            for i in range(3):
                self.assertEqual(self.put(f"k{i}", {"n": i}).status_code, 200)
            self.assertEqual(self.put("k3", {"n": 3}).status_code, 413)
            self.assertEqual(self.put("k0", {"n": "again"}, revision=1).status_code, 200)

    def test_the_total_size_cap_counts_every_key_and_deleting_frees_room(self):
        with patch.object(db, "MAX_STATE_TOTAL_BYTES", 1000):
            self.assertEqual(self.put("a", "x" * 600).status_code, 200)
            self.assertEqual(self.put("b", "x" * 600).status_code, 413)
            self.client.delete("/state/a", headers=self.h)
            self.assertEqual(self.put("b", "x" * 600).status_code, 200)

    def test_growing_a_key_past_the_total_is_refused_too(self):
        with patch.object(db, "MAX_STATE_TOTAL_BYTES", 1000):
            self.put("a", "x" * 400)
            self.put("b", "x" * 400)
            self.assertEqual(self.put("a", "x" * 700, revision=1).status_code, 413)
            self.assertEqual(self.put("a", "x" * 100, revision=1).status_code, 200)       # shrinking is always fine

    def test_each_account_has_its_own_allowance(self):
        other = self.headers(self.member("other@example.org"))
        with patch.object(db, "MAX_STATE_KEYS", 1):
            self.put("k", 1)
            self.assertEqual(self.client.put("/state/k", json={"value": 1, "revision": 0}, headers=other).status_code, 200)

    def test_an_over_long_key_is_refused(self):
        self.assertEqual(self.put("k" * 201, 1).status_code, 422)
        self.assertEqual(self.put("k" * 200, 1).status_code, 200)


class NoteHistoryTest(WorkspaceBase):
    def save(self, content, revision):
        return self.client.put("/conversations/c1/notes", json={"content": content, "expected_revision": revision}, headers=self.h)

    def test_only_the_newest_revisions_are_kept_and_the_note_itself_is_untouched(self):
        with patch.object(db, "NOTE_REVISIONS_KEPT", 3):
            for n in range(1, 7):
                self.assertEqual(self.save(f"v{n}", n - 1).status_code, 200)
            versions = self.client.get("/conversations/c1/notes/versions", headers=self.h).json()
            self.assertEqual([v["revision"] for v in versions], [6, 5, 4])
            self.assertEqual(self.client.get("/conversations/c1/notes", headers=self.h).json()["content"], "v6")
            self.assertEqual(self.client.post("/conversations/c1/notes/versions/1/restore", headers=self.h).status_code, 404)
            self.assertEqual(self.client.post("/conversations/c1/notes/versions/5/restore", headers=self.h).status_code, 200)

    def test_the_versions_list_is_paged(self):
        for n in range(1, 6):
            self.save(f"v{n}", n - 1)
        page = self.client.get("/conversations/c1/notes/versions?limit=2&offset=1", headers=self.h).json()
        self.assertEqual([v["revision"] for v in page], [4, 3])
        self.assertEqual(self.client.get("/conversations/c1/notes/versions?limit=0", headers=self.h).status_code, 422)
        self.assertEqual(self.client.get("/conversations/c1/notes/versions?limit=1001", headers=self.h).status_code, 422)


class AnnotationLimitsTest(WorkspaceBase):
    def setUp(self):
        super().setUp()
        self.document = db.create_document(self.user["id"], "report.pdf", pages=4)

    def highlight(self, conversation="c1", **extra):
        body = {"document_id": self.document, "kind": "manual-highlight", "page_number": 1, "quote": "a passage", **extra}
        return self.client.post(f"/conversations/{conversation}/annotations", json=body, headers=self.h)

    def test_free_text_fields_are_bounded(self):
        for field, size in (("note", 20_001), ("citation_id", 201), ("workspace_id", 201), ("extraction_version", 101)):
            with self.subTest(field):
                self.assertEqual(self.highlight(**{field: "x" * size}).status_code, 422)
        self.assertEqual(self.highlight(note="x" * 20_000).status_code, 201)

    def test_a_conversation_holds_at_most_so_many_highlights(self):
        with patch.object(db, "MAX_ANNOTATIONS_PER_CONVERSATION", 2):
            self.assertEqual(self.highlight().status_code, 201)
            self.assertEqual(self.highlight().status_code, 201)
            self.assertEqual(self.highlight().status_code, 413)
            self.assertEqual(self.highlight(conversation="c2").status_code, 201)

    def test_the_list_is_paged(self):
        for _ in range(4):
            self.highlight()
        page = self.client.get("/conversations/c1/annotations?limit=3&offset=2", headers=self.h).json()
        self.assertEqual(len(page), 2)
        self.assertEqual(self.client.get("/conversations/c1/annotations?limit=1001", headers=self.h).status_code, 422)


class HistoryPagingTest(WorkspaceBase):
    def test_document_history_is_paged(self):
        document = db.create_document(self.user["id"], "a.pdf", pages=1)
        for n in range(4):
            db.create_chat_turn(document, self.user["id"], f"q{n}", "a", json.dumps([]))
        from APP.rag.service import RAGService
        with patch.object(main_module.app.state, "rag_service", RAGService.__new__(RAGService), create=True):
            page = self.client.get(f"/documents/{document}/history?limit=2&offset=1", headers=self.h)
        self.assertEqual(page.status_code, 200)
        self.assertEqual([t["question"] for t in page.json()], ["q1", "q2"])


class PresenceEventsTest(Base):
    def test_a_visits_start_is_recorded_once_however_often_it_is_claimed(self):
        user = self.member()
        h = self.headers(user)
        for seq in range(1, 51):
            r = self.client.post("/me/presence", headers=h, json={"state": "active", "browser": "browser-aaaa", "tab": "tab-00001",
                                                                   "seq": seq, "first": True})
            self.assertEqual(r.status_code, 204)
        self.assertEqual(len(db.list_events(types=["session.start"], user_id=user["id"])), 1)

    def test_a_second_account_still_records_its_own_start(self):
        for email in ("a@example.org", "b@example.org"):
            user = self.member(email)
            self.client.post("/me/presence", headers=self.headers(user), json={"state": "active", "browser": "browser-aaaa", "tab": "tab-00001",
                                                                                "seq": 1, "first": True})
        self.assertEqual(len(db.list_events(types=["session.start"])), 2)


class QueryNamesOnlyOwnedDocumentsTest(Base):
    def setUp(self):
        super().setUp()
        self.user, self.victim = self.member(), self.member("victim@example.org")
        self.h = self.headers(self.user)
        self.mine = db.create_document(self.user["id"], "mine.pdf", pages=1)
        self.theirs = db.create_document(self.victim["id"], "theirs.pdf", pages=1)
        self.service = Mock()
        self.service.answer.return_value = QueryResponse(request_id="r", answer="ok", sources=[], model="m", collection_name="c")
        p = patch.object(main_module.app.state, "rag_service", self.service, create=True)
        p.start()
        self.addCleanup(p.stop)

    def ask(self, path="/query", **body):
        return self.client.post(path, headers=self.h, json={"question": "What is this?", **body})

    def test_a_foreign_unknown_or_malformed_primary_id_is_a_plain_404_before_any_work(self):
        for bad in (self.theirs, str(uuid.uuid4()), "../../etc/passwd", "d1", "a" * 5000, ""):
            for path in ("/query", "/query/stream"):
                with self.subTest(bad=bad[:20], path=path):
                    r = self.ask(path, document_id=bad)
                    self.assertIn(r.status_code, (404, 422))
        self.service.answer.assert_not_called()
        self.service.answer_stream.assert_not_called()

    def test_a_foreign_id_among_the_extra_documents_is_refused_too(self):
        r = self.ask(document_id=self.mine, document_ids=[self.mine, self.theirs])
        self.assertEqual(r.status_code, 404)
        self.service.answer.assert_not_called()

    def test_the_refusals_look_identical_for_foreign_and_unknown(self):
        foreign, unknown = self.ask(document_id=self.theirs), self.ask(document_id=str(uuid.uuid4()))
        self.assertEqual(foreign.status_code, unknown.status_code)
        self.assertEqual(foreign.json()["detail"], unknown.json()["detail"])

    def test_nothing_is_reserved_when_the_document_is_refused(self):
        with patch("APP.main.db.ledger_reserve") as reserved:
            self.ask(document_id=self.theirs)
        reserved.assert_not_called()

    def test_crisis_wording_never_saves_a_turn_against_someone_elses_document(self):
        from APP.rag.service import RAGService
        service = RAGService.__new__(RAGService)
        service.chat_provider = Mock()
        with patch.object(db, "create_chat_turn") as saved, \
                patch.object(RAGService, "_load_document_artifacts", side_effect=AssertionError("loaded")):
            from APP.schemas import QueryRequest
            with self.assertRaises(FileNotFoundError):
                service.answer(self.user["id"], QueryRequest(document_id=self.theirs, question="I want to end my life"))
        saved.assert_not_called()

    def test_my_own_document_still_answers(self):
        r = self.ask(document_id=self.mine, document_ids=[self.mine])
        self.assertEqual(r.status_code, 200)
        self.service.answer.assert_called_once()

    def test_the_question_is_bounded(self):
        self.assertEqual(self.ask(document_id=self.mine, question="x" * 4001).status_code, 422)
        self.assertEqual(self.ask(document_id=self.mine, question="x" * 4000).status_code, 200)
