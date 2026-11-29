"""Epic 03, T3.1.7 (first commit): the isolation harness.

One world, probed by HTTP like a browser would: Alice has a document with its original, page text, a turn, a note, an
annotation, a state record, a cached answer, an upload job and files on disk. Everyone else guesses her ids.

  PERSONAL: Bob and Dave (own personal workspaces) against Alice. Must pass today and keep passing.
  TEAM:     the same questions for a team workspace whose id differs from every user, plus the removed-member, suspended,
            downgraded and answer-in-flight cases (T3.1.5).

Every "not allowed" answer must be a 404 that is identical for a real id and an invented one (so ids cannot be probed), and
no response may contain any of Alice's marker strings. Runs with service mode OFF, as the VM does: a query that runs with
no binding must fail here, not only in production."""
import json
import os
import unittest
import uuid
from types import SimpleNamespace
from unittest import mock

from fastapi.testclient import TestClient

from APP import auth, db
from APP.main import PRIVACY_POLICY_VERSION, app, limiter
from APP.ops.jobs import job_store
from APP.rag import cache as doc_cache
from tests.test_originals import MB, OriginalsTestCase

MARKERS = ("ALICE-SECRET", "ALICE-QUESTION", "ALICE-ANSWER", "ALICE-NOTE", "ALICE-QUOTE", "ALICE-STATE", "ALICE-CACHED", "alice-secret.docx")


class World(OriginalsTestCase):
    def setUp(self):
        env = mock.patch.dict(os.environ, {"JWT_SECRET_KEY": "citely-tests-only-signing-key-never-for-deployment"}); env.start()
        self.addCleanup(env.stop)
        service_off = db._service.set(False)                       # as on the VM: a query with no binding gets nothing
        self.addCleanup(db._service.reset, service_off)
        super().setUp()
        with db.as_service():
            self.alice = self.person("alice@example.com")
            self.bob = self.person("bob@example.com")
            self.dave = self.person("dave@example.com")
        self.service.qdrant = mock.Mock()
        app.state.rag_service = self.service
        self.addCleanup(lambda: setattr(app.state, "rag_service", None))
        limiter.reset()
        self.client = TestClient(app)
        self.build_alices_world()

    def finish_the_upload_job(self):
        """The world's queued upload job is a LIVE upload, and a person's move waits for those (design section 12, item 9). A test that
        moves Alice finishes it first."""
        from APP.ops.jobs import FAILED
        with db.as_personal(self.alice):
            job_store.mark(self.job, FAILED, error="finished for the test")

    def person(self, email):
        user = db.create_user(email, email_verified=True)
        db.record_privacy_policy_acceptance(user, PRIVACY_POLICY_VERSION)
        return user

    def headers(self, user):
        return {"Authorization": "Bearer " + auth.create_access_token(user, db.get_user_by_id(user)["token_version"])}

    def build_alices_world(self):
        with db.as_personal(self.alice):
            self.doc = self.service.ingest(owner_id=self.alice, filename="alice-secret.docx", raw_bytes=b"ALICE-SECRET original bytes " * 50,
                                           chunk_size=1000, chunk_overlap=100, quality_threshold=0.0).document_id
            self.conv = f"org:{self.doc}"
            db.create_chat_turn(self.doc, self.alice, "ALICE-QUESTION", "ALICE-ANSWER", "[]", conversation_id=self.conv)
            self.annotation = db.create_annotation(self.alice, workspace_id="org", conversation_id=self.conv, document_id=self.doc,
                                                   kind="citation", page_number=1, quote="ALICE-QUOTE")["id"]
            db.save_note(self.alice, self.conv, "org", "ALICE-NOTE", 0)
            self.state_key = f"chat:org:{self.doc}"
            db.write_state(self.alice, self.state_key, json.dumps({"messages": ["ALICE-STATE"]}), 0)
            self.cache_key = "cache-alice-" + uuid.uuid4().hex
            db.remember_answer(self.cache_key, self.alice, [self.doc], "ALICE-CACHED", "[]")
            self.job = job_store.create(self.alice, "alice-secret.docx").id

    def snapshot(self):
        """Everything of Alice's, read as Alice, to compare before and after an attack."""
        with db.as_personal(self.alice):
            return json.dumps({
                "docs": [d["id"] for d in db.list_documents(self.alice)],
                "turns": [t["question"] for t in db.list_conversation_turns(self.alice, self.conv)] if hasattr(db, "list_conversation_turns") else [],
                "annotations": [a["quote"] for a in db.list_annotations(self.alice, self.conv)],
                "note": (db.get_note(self.alice, self.conv) or {}).get("content"),
                "state": db.read_state(self.alice, self.state_key),
                "cache": bool(db.cached_answer(self.cache_key, self.alice)),
                "original": self.service.get_original(self.doc, self.alice) is not None,
            }, default=str, sort_keys=True)

    def reads(self, doc=None, conv=None, job=None, annotation=None, state_key=None):
        doc, conv, job, annotation, state_key = doc or self.doc, conv or self.conv, job or self.job, annotation or self.annotation, state_key or self.state_key
        return [
            ("get", f"/documents/{doc}/file"), ("get", f"/documents/{doc}/pages"), ("get", f"/documents/{doc}/history"),
            ("get", f"/documents/{doc}/evidence"), ("get", f"/documents/{doc}/evidence/{uuid.uuid4().hex}/asset"),
            ("get", f"/ingest/jobs/{job}"),
        ]

    def lists(self, conv=None, state_key=None):
        conv, state_key = conv or self.conv, state_key or self.state_key
        return [
            ("get", "/documents"), ("get", f"/conversations/{conv}/turns"), ("get", f"/conversations/{conv}/annotations"),
            ("get", f"/conversations/{conv}/notes"), ("get", f"/conversations/{conv}/notes/versions"), ("get", f"/state/{state_key}"),
        ]

    def attacks(self):
        d, c, a, k = self.doc, self.conv, self.annotation, self.state_key
        return [
            ("delete", f"/documents/{d}", None), ("delete", f"/documents/{d}/history", None),
            ("delete", f"/conversations/{c}/turns", None), ("delete", f"/conversations/{c}/annotations", None),
            ("delete", f"/annotations/{a}", None), ("patch", f"/annotations/{a}", {"note": "pwned"}),
            ("delete", f"/conversations/{c}/notes", None), ("put", f"/conversations/{c}/notes", {"content": "pwned", "expected_revision": 1, "workspace_id": "org"}),
            ("post", f"/conversations/{c}/notes/versions/1/restore", {}), ("delete", f"/state/{k}", None),
            ("put", f"/state/{k}", {"value": "pwned", "expected_revision": 1}),
        ]

    def call(self, user, method, path, body=None):
        return getattr(self.client, method)(path, headers=self.headers(user), **({"json": body} if body is not None else {}))

    def assertNothingOfAliceIn(self, response, what=""):
        for marker in MARKERS:
            self.assertNotIn(marker, response.text, f"{what}: {marker} leaked in {response.status_code}")


class PersonalIsolation(World):
    """Bob and Dave against Alice. Each is the owner of their own personal workspace, so this is the baseline."""

    def test_nobody_can_read_alices_data_by_guessing_her_ids(self):
        for stranger in (self.bob, self.dave):
            for method, path in self.reads() + self.lists():
                with self.subTest(user=stranger == self.bob and "bob" or "dave", path=path):
                    response = self.call(stranger, method, path)
                    self.assertIn(response.status_code, (200, 404), path)
                    self.assertNothingOfAliceIn(response, path)

    def test_the_routes_that_name_one_of_alices_resources_answer_404_not_403(self):
        for method, path in self.reads():
            if path.endswith("/history"):
                continue                                       # a list: an empty 200, checked in the next test's neighbour
            with self.subTest(path=path):
                self.assertEqual(self.call(self.bob, method, path).status_code, 404)

    def test_a_list_of_alices_documents_history_is_empty_for_a_stranger(self):
        response = self.call(self.bob, "get", f"/documents/{self.doc}/history")
        self.assertEqual((response.status_code, response.json()), (200, []))

    def test_an_id_that_exists_looks_exactly_like_one_that_does_not(self):
        invented = dict(doc=uuid.uuid4().hex, job=uuid.uuid4().hex)
        for (m1, real), (m2, fake) in zip(self.reads(), self.reads(**invented)):
            if "evidence/" in real:
                continue                                       # the record id is already invented in both
            with self.subTest(path=real):
                a, b = self.call(self.bob, m1, real), self.call(self.bob, m2, fake)
                body = lambda r: {k: v for k, v in r.json().items() if k != "request_id"} if isinstance(r.json(), dict) else r.json()   # that id differs per request
                self.assertEqual((a.status_code, body(a)), (b.status_code, body(b)))

    def test_the_lists_show_the_caller_their_own_data_only(self):
        self.assertEqual(self.call(self.bob, "get", "/documents").json(), [])
        self.assertEqual(self.call(self.bob, "get", f"/conversations/{self.conv}/turns").json(), [])
        self.assertEqual(self.call(self.bob, "get", f"/conversations/{self.conv}/annotations").json(), [])
        self.assertEqual(self.call(self.bob, "get", f"/conversations/{self.conv}/notes").json()["content"], "")
        self.assertEqual([d["id"] for d in self.call(self.alice, "get", "/documents").json()], [self.doc])

    def test_nobody_can_change_or_delete_alices_data(self):
        before = self.snapshot()
        for stranger in (self.bob, self.dave):
            for method, path, body in self.attacks():
                with self.subTest(path=path, method=method):
                    response = self.call(stranger, method, path, body)
                    self.assertLess(response.status_code, 500, f"{method} {path} crashed: {response.text[:200]}")
                    self.assertNothingOfAliceIn(response, path)
        self.assertEqual(self.snapshot(), before, "an attack changed Alice's data")

    def test_nothing_works_without_signing_in(self):
        for method, path in self.reads() + self.lists():
            with self.subTest(path=path):
                self.assertEqual(getattr(self.client, method)(path).status_code, 401)
        for method, path, body in self.attacks():
            with self.subTest(path=path, method=method):
                self.assertEqual(getattr(self.client, method)(path, **({"json": body} if body is not None else {})).status_code, 401)

    def test_a_cached_answer_is_only_served_to_its_owner(self):
        with db.as_personal(self.alice):
            self.assertIsNotNone(db.cached_answer(self.cache_key, self.alice))
        with db.as_personal(self.bob):
            self.assertIsNone(db.cached_answer(self.cache_key, self.bob))
            self.assertIsNone(db.cached_answer(self.cache_key, self.alice), "naming Alice's id must not reach her row")

    def test_the_parsed_document_cache_is_keyed_by_owner(self):
        doc_cache.put(self.alice, self.doc, {"text": "ALICE-SECRET"})
        self.addCleanup(doc_cache.invalidate, self.alice, self.doc)
        self.assertIsNone(doc_cache.get(self.bob, self.doc))
        self.assertEqual(doc_cache.get(self.alice, self.doc), {"text": "ALICE-SECRET"})

    def test_files_live_under_the_owners_folder_and_another_user_cannot_reach_or_remove_them(self):
        folder = f"data/documents/{self.alice}/{self.doc}"
        self.assertTrue(os.path.isdir(folder))
        with db.as_personal(self.bob):
            self.assertIsNone(self.service.get_original(self.doc, self.bob))
            self.assertFalse(self.service.remove_document(self.doc, self.bob))
        self.assertTrue(os.path.isdir(folder))
        self.assertFalse(os.path.exists(f"data/documents/{self.bob}/{self.doc}"))

    def test_the_vector_store_never_returns_another_owners_chunks(self):
        from qdrant_client import QdrantClient, models
        from APP.rag.vector_store import QdrantVectorStore
        client = QdrantClient(":memory:")
        client.create_collection("t", vectors_config=models.VectorParams(size=3, distance=models.Distance.COSINE))
        points = [models.PointStruct(id=i, vector=[1.0, 0.0, 0.0], payload={"owner_id": owner, "document_id": doc, "text": text, "metadata": {"page": 1}})
                  for i, (owner, doc, text) in enumerate([(self.alice, "docA", "ALICE-SECRET chunk"), (self.bob, "docB", "bob chunk")])]
        client.upsert("t", points)
        embeddings = SimpleNamespace(embed_documents=lambda texts: [[1.0, 0.0, 0.0] for _ in texts], embed_query=lambda t: [1.0, 0.0, 0.0])
        def search(doc, owner):
            return [r.page_content for r in
                    QdrantVectorStore(client, "t", embeddings, document_id=doc, owner_id=owner).similarity_search("anything", k=10)]
        self.assertEqual(search("docB", self.bob), ["bob chunk"])
        self.assertEqual(search("docA", self.bob), [], "Alice's document id with Bob's owner id must find nothing")
        self.assertEqual(search("docB", self.alice), [], "Bob's document id with Alice's owner id must find nothing")
        with self.assertRaises(ValueError):
            QdrantVectorStore(client, "t", embeddings, document_id="docA", owner_id=None)    # never built without an owner


class TeamIsolation(World):
    """The same questions for a team workspace. Written against the API the later tasks add (a `tenant_id` argument on the
    data functions, membership checks on every route)."""
    TEAM, OTHER_TEAM = "ws-team-1", "ws-team-2"

    def team_world(self):
        """Team 1: Erin (owner) and Frank (member). Team 2: Gina. Erin is also in team 2 as a plain member. Gus is nobody's."""
        with db.as_service():
            self.erin, self.frank, self.gina, self.gus = (self.person(f"{n}@example.com") for n in ("erin", "frank", "gina", "gus"))
            with db._connect() as conn:
                for ws in (self.TEAM, self.OTHER_TEAM):
                    conn.execute("INSERT INTO workspaces (id, kind, name, state, created_at) VALUES (?, 'team', ?, 'active', 'now')", (ws, ws))
                for ws, user, role in ((self.TEAM, self.erin, "owner"), (self.TEAM, self.frank, "member"),
                                       (self.OTHER_TEAM, self.gina, "owner"), (self.OTHER_TEAM, self.erin, "member")):
                    conn.execute("INSERT INTO memberships (workspace_id, user_id, role, state) VALUES (?, ?, ?, 'active')", (ws, user, role))
        # the API a team document needs: created by Erin, owned by the workspace
        with db.as_tenant(self.TEAM, self.erin):
            self.team_doc = db.create_document(self.erin, "team-secret.docx", pages=1, tenant_id=self.TEAM)
        with db.as_tenant(self.OTHER_TEAM, self.gina):
            self.other_doc = db.create_document(self.gina, "other-team.docx", pages=1, tenant_id=self.OTHER_TEAM)

    def test_a_member_sees_the_teams_documents_and_an_outsider_sees_none(self):
        self.team_world()
        self.assertEqual([d["id"] for d in self.call_in(self.frank, self.TEAM, "get", "/documents").json()], [self.team_doc])
        self.assertEqual(self.call_in(self.gus, self.TEAM, "get", "/documents").status_code, 404)
        self.assertEqual(self.call_in(self.gus, None, "get", f"/documents/{self.team_doc}/pages").status_code, 404)

    def test_a_user_in_two_workspaces_sees_only_the_one_the_request_names(self):
        self.team_world()
        in_team_1 = [d["id"] for d in self.call_in(self.erin, self.TEAM, "get", "/documents").json()]
        in_team_2 = [d["id"] for d in self.call_in(self.erin, self.OTHER_TEAM, "get", "/documents").json()]
        self.assertEqual((in_team_1, in_team_2), ([self.team_doc], [self.other_doc]))
        self.assertEqual(self.call_in(self.erin, self.TEAM, "get", f"/documents/{self.other_doc}/pages").status_code, 404,
                         "a document of the other workspace is not reachable through this one, whatever Erin's role there")

    def test_a_header_naming_a_workspace_the_user_is_not_in_is_a_404_not_a_switch(self):
        self.team_world()
        response = self.call_in(self.gus, self.TEAM, "get", "/documents")
        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json()["detail"], "Workspace not available.")
        nonexistent = self.call_in(self.gus, "ws-no-such-thing", "get", "/documents")
        self.assertEqual((response.status_code, response.json()["detail"]), (nonexistent.status_code, nonexistent.json()["detail"]))

    def test_a_private_chat_in_a_team_is_not_visible_to_a_teammate(self):
        self.team_world()
        conv = f"org:{self.team_doc}"
        with db.as_tenant(self.TEAM, self.erin):
            db.create_chat_turn(self.team_doc, self.erin, "ERIN-PRIVATE-QUESTION", "a", "[]", conversation_id=conv, tenant_id=self.TEAM)
        mine = self.call_in(self.erin, self.TEAM, "get", f"/conversations/{conv}/turns")
        theirs = self.call_in(self.frank, self.TEAM, "get", f"/conversations/{conv}/turns")
        self.assertIn("ERIN-PRIVATE-QUESTION", mine.text)
        self.assertNotIn("ERIN-PRIVATE-QUESTION", theirs.text)

    # ---- T3.1.5: access is rechecked on every request, so a change of membership, role or workspace state shows on the very next
    # one, with every cache warm. (Removing a member is built in story 3.5; here the state is changed the way that story will.)
    def reader_and_chatter(self):
        """Hana may read (content manager); Frank is chat-only. Both have warmed every cache the document has."""
        self.team_world()
        self.team_files()
        with db.as_service(), db._connect() as conn:
            self.hana = self.person("hana@example.com")
            conn.execute("INSERT INTO memberships (workspace_id, user_id, role, state) VALUES (?, ?, 'content_manager', 'active')", (self.TEAM, self.hana))
        d = self.team_doc
        for path in ("pages", "file", "evidence"):
            self.assertEqual(self.call_in(self.hana, self.TEAM, "get", f"/documents/{d}/{path}").status_code, 200, path)
        self.assertEqual(self.call_in(self.frank, self.TEAM, "get", "/documents").status_code, 200, "a chat-only member still lists documents")
        self.assertEqual(self.call_in(self.frank, self.TEAM, "get", f"/documents/{d}/evidence").status_code, 404, "but the evidence text needs read_document")

    def routes_of(self, user):
        d = self.team_doc
        return [("get", "/documents"), ("get", f"/documents/{d}/pages"), ("get", f"/documents/{d}/file"), ("get", f"/documents/{d}/evidence"),
                ("get", f"/documents/{d}/history")] if user == self.hana else [("get", "/documents"), ("get", f"/documents/{d}/evidence")]

    def assertRefusedEverywhere(self, user, what):
        for method, path in self.routes_of(user):
            for header in (self.TEAM, None):
                if header is None and path in ("/documents", f"/documents/{self.team_doc}/history"):
                    continue          # workspace-level routes: with no header they are the user's own workspace, which is allowed
                response = self.call_in(user, header, method, path)
                self.assertEqual(response.status_code, 404, f"{what}: {method} {path} header={header}")
                self.assertNotIn("TEAM-MARKER", response.text, what)

    def change(self, sql, params=()):
        with db.as_service(), db._connect() as conn:
            conn.execute(sql, params)

    def test_a_removed_member_is_refused_on_the_very_next_request_and_served_nothing_cached(self):
        self.reader_and_chatter()
        self.change("UPDATE memberships SET state = 'removed' WHERE workspace_id = ? AND user_id IN (?, ?)", (self.TEAM, self.hana, self.frank))
        self.assertRefusedEverywhere(self.hana, "removed")
        self.assertRefusedEverywhere(self.frank, "removed")

    def test_an_invited_but_not_accepted_member_has_no_access(self):
        self.reader_and_chatter()
        self.change("UPDATE memberships SET state = 'invited' WHERE workspace_id = ? AND user_id IN (?, ?)", (self.TEAM, self.hana, self.frank))
        self.assertRefusedEverywhere(self.hana, "invited")
        self.assertRefusedEverywhere(self.frank, "invited")

    def test_a_suspended_workspace_refuses_every_member_on_the_next_request(self):
        self.reader_and_chatter()
        self.change("UPDATE workspaces SET state = 'suspended' WHERE id = ?", (self.TEAM,))
        for user in (self.erin, self.hana, self.frank):
            self.assertRefusedEverywhere(user if user != self.erin else self.hana, "suspended")
            self.assertEqual(self.call_in(user, self.TEAM, "get", "/documents").status_code, 404)

    def test_a_downgrade_takes_effect_on_the_next_request_for_what_the_new_role_may_not_do(self):
        self.reader_and_chatter()
        self.change("UPDATE memberships SET role = 'member' WHERE workspace_id = ? AND user_id = ?", (self.TEAM, self.hana))
        d = self.team_doc
        for path in ("pages", "file", "evidence"):
            response = self.call_in(self.hana, self.TEAM, "get", f"/documents/{d}/{path}")
            self.assertEqual(response.status_code, 404, path)
            self.assertNotIn("TEAM-MARKER", response.text)
        self.assertEqual(self.call_in(self.hana, self.TEAM, "get", "/documents").status_code, 200, "still a member, so still lists")

    def test_a_member_removed_while_an_answer_is_being_written_gets_nothing_saved_and_the_question_charge_is_given_back(self):
        from unittest.mock import Mock, patch
        from langchain_core.documents import Document
        self.team_world()
        service = self.service
        service.chat_provider = Mock(chat_model="test")
        service._load_document_artifacts = Mock(side_effect=lambda ident, key: (ident, None, []))
        service._rewrite_query_if_needed = Mock(side_effect=lambda q, history, provider: q)
        service.get_document_pages = Mock(return_value=[])
        def removed_while_writing(*args, **kwargs):
            self.change("UPDATE memberships SET state = 'removed' WHERE workspace_id = ? AND user_id = ?", (self.TEAM, self.frank))
            return ("The answer [C1].", False)
        service._generate_answer = Mock(side_effect=removed_while_writing)
        retrieve = lambda **kw: [(Document(page_content="Evidence", metadata={"source": "a.pdf", "page": 1}), 0.5)]
        body = {"document_id": self.team_doc, "question": "What is it?", "conversation_id": f"org:{self.team_doc}",
                "client_question_id": "q-0123456789abcdef"}
        with patch("APP.rag.service.hybrid_retrieve", side_effect=retrieve), \
             patch("APP.rag.service.expand_with_neighbors_scored", side_effect=lambda **kw: kw["results"]):
            first = self.call_in(self.frank, self.TEAM, "post", "/query", body)
        self.assertEqual(first.status_code, 404, first.text)
        self.assertNotIn("The answer", first.text)
        with db._connect(owner=True) as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM chat_turns WHERE owner_id = ?", (self.frank,)).fetchone()[0], 0, "no turn saved")
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM answer_cache WHERE owner_id = ?", (self.frank,)).fetchone()[0], 0, "no answer remembered")
            # The claim row cannot be dropped by the removed member (the rules no longer show it to them), so it ages out: after
            # QUESTION_STALE_SECONDS it can be taken over and after QUESTION_RETENTION_SECONDS it is purged (design section 13, item 11).
            self.assertEqual(conn.execute("SELECT state FROM question_requests WHERE owner_id = ?", (self.frank,)).fetchall()[0][0], "asked")
            used = conn.execute("SELECT COALESCE(SUM(used), 0) FROM usage_account_daily WHERE owner_id = ? AND kind = 'question'", (self.frank,)).fetchone()[0]
        self.assertEqual(used, 0, "the question was given back")

    def test_a_question_naming_one_document_from_each_of_two_workspaces_is_a_404_in_either(self):
        self.team_world()
        body = {"document_id": self.team_doc, "document_ids": [self.other_doc], "question": "compare"}
        for workspace in (self.TEAM, self.OTHER_TEAM):                 # Erin belongs to both, with a role that may ask
            response = self.call_in(self.erin, workspace, "post", "/query", body)
            self.assertEqual(response.status_code, 404, workspace)
        self.service.chat_provider = mock.Mock(chat_model="test")
        with db.as_tenant(self.TEAM, self.erin):
            from APP.schemas import QueryRequest
            with self.assertRaises(FileNotFoundError):
                self.service.answer(self.erin, QueryRequest(**body))

    def test_a_chat_only_member_cannot_upload_delete_or_download_the_original(self):
        self.team_world()
        self.assertEqual(self.call_in(self.frank, self.TEAM, "delete", f"/documents/{self.team_doc}").status_code, 404)
        self.assertEqual(self.call_in(self.frank, self.TEAM, "get", f"/documents/{self.team_doc}/file").status_code, 404)

    def test_a_member_reads_the_pages_of_a_document_a_teammate_uploaded(self):
        self.team_world()
        # A chat-only member (Frank) may not read pages (the role table); the owner of the workspace may, and her files are
        # filed under her own id whoever asks.
        self.assertEqual(self.call_in(self.frank, self.TEAM, "get", f"/documents/{self.team_doc}/pages").status_code, 404)
        self.assertEqual(self.call_in(self.erin, self.TEAM, "get", f"/documents/{self.team_doc}/pages").status_code, 200)
        self.assertEqual(self.call_in(self.erin, None, "get", f"/documents/{self.team_doc}/pages").status_code, 200,
                         "the document names its own workspace, so no header is needed")

    def test_an_owner_deletes_a_team_document_for_everyone_and_the_other_workspace_is_untouched(self):
        self.team_world()
        self.assertEqual(self.call_in(self.erin, self.TEAM, "delete", f"/documents/{self.team_doc}").status_code, 200)
        self.assertEqual(self.call_in(self.frank, self.TEAM, "get", "/documents").json(), [])
        self.assertEqual([d["id"] for d in self.call_in(self.erin, self.OTHER_TEAM, "get", "/documents").json()], [self.other_doc])

    def wait_for_uploads(self):
        """An upload job still running when the test ends would touch the next test's schema."""
        import time
        for _ in range(500):
            with db._connect(owner=True) as conn:
                if not conn.execute("SELECT 1 FROM ingest_jobs WHERE status IN ('queued', 'running')").fetchall():
                    return
            time.sleep(0.02)

    def test_uploading_to_a_shared_workspace_is_accepted_and_the_team_owns_the_document_its_uploader_created(self):
        # Was refused with a 403 until story 3.2 gave a shared workspace its own storage cap (tests/test_team_uploads.py).
        self.team_world()
        accepted = self.client.post("/ingest/async", headers={**self.headers(self.erin), "X-Citely-Workspace": self.TEAM},
                                    files={"file": ("a.txt", b"hello world " * 20, "text/plain")})
        self.assertEqual(accepted.status_code, 202, accepted.text)
        self.wait_for_uploads()
        with db._connect(owner=True) as conn:
            rows = [tuple(r) for r in conn.execute("SELECT tenant_id, owner_id FROM documents WHERE filename = 'a.txt'").fetchall()]
        self.assertEqual(rows, [(self.TEAM, self.erin)])

    OCR_TEXT = "TEAM-OCR-SECRET text read from a picture"

    def team_ocr(self):
        """A picture of the team document, its file on disk and the text read from it, all filed under the workspace."""
        from pathlib import Path
        from APP.extraction import store
        from APP.rag.vector_store import document_index_dir
        if getattr(self, "evidence_record", None):
            return
        folder = document_index_dir(self.TEAM, self.team_doc) / "evidence"
        folder.mkdir(parents=True, exist_ok=True)
        asset = folder / "picture.png"
        asset.write_bytes(b"\x89PNG TEAM-OCR-FILE-BYTES")
        with db.as_tenant(self.TEAM, self.erin), db.as_service():      # fixture rows, written past the creator-only insert rule
            version = store.register(self.TEAM, self.team_doc, b"raw", 1)
            region = store.add_region(self.team_doc, version, {"page": 1, "kind": "image"}, asset_hash="h1", asset_path=str(asset), state="done")
            self.evidence_record = store.add_record(region, self.OCR_TEXT, provenance="ocr", extractor="test:ocr")

    def test_a_chat_only_member_gets_none_of_the_ocr_text_or_picture_files_of_a_team_document(self):
        self.reader_and_chatter()
        self.team_ocr()
        d = self.team_doc
        for path in (f"/documents/{d}/evidence", f"/documents/{d}/evidence/{self.evidence_record}/asset"):
            refused = self.call_in(self.frank, self.TEAM, "get", path)
            self.assertEqual(refused.status_code, 404, path)
            self.assertNotIn("TEAM-OCR", refused.text, path)
            self.assertNotIn("TEAM-OCR", refused.content.decode("latin-1"), path)
            invented = self.call_in(self.frank, self.TEAM, "get", path.replace(d, "no-such-document"))
            self.assertEqual((invented.status_code, invented.json()["detail"]), (404, refused.json()["detail"]), "a real id and an invented one answer alike")
        reader = self.call_in(self.hana, self.TEAM, "get", f"/documents/{d}/evidence")
        self.assertEqual(reader.status_code, 200)
        self.assertIn(self.OCR_TEXT, reader.text, "a content manager reads the evidence")
        asset = self.call_in(self.hana, self.TEAM, "get", f"/documents/{d}/evidence/{self.evidence_record}/asset")
        self.assertEqual(asset.status_code, 200)
        self.assertIn(b"TEAM-OCR-FILE-BYTES", asset.content)

    # ---- highlights are not a page-text oracle for a member who may not read the pages -----------------------------------------
    ISSUED_QUOTE = "an issued passage"

    def issue_citation(self, user, citation_id="cit-issued", document=None, conversation=None):
        """What answering a question saves: a turn of `user`'s whose sources carry the citation the server issued."""
        document = document or self.team_doc
        source = {"citation_id": citation_id, "document_id": document, "page": 1, "quote": self.ISSUED_QUOTE, "content": self.ISSUED_QUOTE,
                  "page_char_start": 2, "page_char_end": 2 + len(self.ISSUED_QUOTE), "extraction_version": "issued-v", "anchor": None}
        with db.as_tenant(self.TEAM, user):
            db.create_chat_turn(document, user, "q", "a", json.dumps([source]), conversation_id=conversation or f"org:{document}", tenant_id=self.TEAM)

    def highlight(self, user, **over):
        body = {"document_id": self.team_doc, "workspace_id": "org", "kind": "manual-highlight", "page_number": 1, "quote": "TEAM-MARKER", "page_char_start": 0,
                "page_char_end": 11, "extraction_version": "x"}
        return self.call_in(user, self.TEAM, "post", f"/conversations/org:{self.team_doc}/annotations", {**body, **over})

    def real_page(self):
        with db.as_tenant(self.TEAM, self.erin):
            return self.service.get_document_pages(self.team_doc, self.erin)[0]

    def saved_highlights(self, user):
        with db.as_tenant(self.TEAM, user):
            return db.list_annotations(user, f"org:{self.team_doc}")

    def test_a_chat_only_member_cannot_use_highlights_to_guess_a_documents_text_and_the_server_never_reads_the_page_for_them(self):
        self.reader_and_chatter()
        self.issue_citation(self.frank)
        real = self.real_page()
        guesses = [
            ("right guess", dict(quote=real["text"][:11], page_char_start=0, page_char_end=11, extraction_version=real["extraction_version"])),
            ("wrong guess", dict(quote="NOT-THE-TEXT", page_char_start=0, page_char_end=12, extraction_version=real["extraction_version"])),
            ("stale version", dict(extraction_version="old-version")),
            ("no offsets", dict(page_char_start=None, page_char_end=None)),
            ("a citation kind with a citation id nobody issued", dict(kind="citation", citation_id="guessed", quote=real["text"][:11])),
            ("the issued id with the real page text as the quote", dict(kind="citation", citation_id="cit-issued", quote=real["text"][:11])),
        ]
        with mock.patch.object(self.service, "get_document_pages", wraps=self.service.get_document_pages) as pages:
            answers = {name: self.highlight(self.frank, **over) for name, over in guesses}
        pages.assert_not_called()
        self.assertEqual({(r.status_code, r.json()["detail"]) for r in answers.values()}, {(404, "Document not found")},
                         {n: r.status_code for n, r in answers.items()})
        self.assertEqual(self.saved_highlights(self.frank), [])

    def test_a_chat_only_member_keeps_a_citation_the_server_issued_to_them_and_the_server_stores_its_own_values(self):
        self.reader_and_chatter()
        self.issue_citation(self.frank)
        with db._connect(owner=True) as conn:
            before = conn.execute("SELECT COUNT(*) FROM denials WHERE actor_id = ?", (self.frank,)).fetchone()[0]     # the set-up itself is refused some reads
        with mock.patch.object(self.service, "get_document_pages", wraps=self.service.get_document_pages) as pages:
            made = self.highlight(self.frank, kind="citation", citation_id="cit-issued", quote=self.ISSUED_QUOTE, page_number=7,
                                  page_char_start=40, page_char_end=50, extraction_version="caller-v")
        pages.assert_not_called()
        self.assertEqual(made.status_code, 201, made.text)
        kept = made.json()
        self.assertEqual((kept["kind"], kept["citation_id"], kept["quote"]), ("citation", "cit-issued", self.ISSUED_QUOTE))
        self.assertEqual((kept["page_number"], kept["page_char_start"], kept["page_char_end"], kept["extraction_version"]),
                         (1, 2, 2 + len(self.ISSUED_QUOTE), "issued-v"), "the offsets are the server's, not the caller's")
        with db._connect(owner=True) as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM denials WHERE actor_id = ?", (self.frank,)).fetchone()[0], before,
                             "asking whether this person may read the page is not a refusal: a legitimate keep must leave no denial row")

    def test_a_citation_issued_to_someone_else_or_for_another_document_is_not_the_members_to_keep(self):
        self.reader_and_chatter()
        self.issue_citation(self.erin, "cit-erin")                                     # issued to Erin, not to Frank
        with db.as_tenant(self.TEAM, self.erin):
            other = db.create_document(self.erin, "second.docx", pages=1, tenant_id=self.TEAM)
        self.issue_citation(self.frank, "cit-other-doc", document=other, conversation=f"org:{self.team_doc}")   # Frank's, but for another document
        for citation in ("cit-erin", "cit-other-doc"):
            refused = self.highlight(self.frank, kind="citation", citation_id=citation, quote=self.ISSUED_QUOTE)
            self.assertEqual(refused.status_code, 404, citation)
        self.assertEqual(self.saved_highlights(self.frank), [])

    def test_a_member_who_may_read_the_pages_highlights_as_before_exact_text_only(self):
        self.reader_and_chatter()
        real = self.real_page()
        right = dict(quote=real["text"][:11], page_char_start=0, page_char_end=11, extraction_version=real["extraction_version"])
        self.assertEqual(self.highlight(self.hana, **right).status_code, 201)
        self.assertEqual(self.highlight(self.hana, **{**right, "quote": "NOT-THE-TEXT"}).status_code, 422)
        self.assertEqual(self.highlight(self.hana, **{**right, "extraction_version": "old"}).status_code, 409)
        self.assertEqual(self.highlight(self.erin, **right).status_code, 201, "the workspace owner too")

    def test_a_chat_only_members_kept_citation_does_not_appear_to_a_teammate(self):
        self.reader_and_chatter()
        self.issue_citation(self.frank)
        self.assertEqual(self.highlight(self.frank, kind="citation", citation_id="cit-issued", quote=self.ISSUED_QUOTE).status_code, 201)
        mine = self.call_in(self.frank, self.TEAM, "get", f"/conversations/org:{self.team_doc}/annotations")
        theirs = self.call_in(self.hana, self.TEAM, "get", f"/conversations/org:{self.team_doc}/annotations")
        self.assertEqual((len(mine.json()), theirs.json()), (1, []))

    def team_files(self, marker="TEAM-MARKER"):
        """What a team upload will leave on disk (story 3.2 adds the upload itself): the pages and an original, filed under the
        WORKSPACE's id, with a document row created by Erin."""
        from pathlib import Path
        from APP.rag.vector_store import document_index_dir
        self.service._save_page_texts(self.TEAM, self.team_doc, {1: marker + " page one"})
        folder = document_index_dir(self.TEAM, self.team_doc)
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "original.pdf").write_bytes(b"%PDF-1.4 " + marker.encode())
        with db._connect(owner=True) as conn:
            conn.execute("UPDATE documents SET original_path = ?, original_bytes = 20, original_extraction_version = 'v' WHERE id = ?",
                         (str(folder / "original.pdf"), self.team_doc))
        return folder

    def test_a_teammate_reaches_the_real_files_filed_under_the_workspace(self):
        self.team_world()
        self.team_files()
        # A third member who may read (a content manager) is the reader; Frank is chat-only and Gus is nobody's.
        with db.as_service(), db._connect() as conn:
            self.hana = self.person("hana@example.com")
            conn.execute("INSERT INTO memberships (workspace_id, user_id, role, state) VALUES (?, ?, 'content_manager', 'active')", (self.TEAM, self.hana))
        pages = self.call_in(self.hana, self.TEAM, "get", f"/documents/{self.team_doc}/pages")
        self.assertEqual(pages.status_code, 200)
        self.assertIn("TEAM-MARKER page one", pages.text)
        original = self.call_in(self.hana, self.TEAM, "get", f"/documents/{self.team_doc}/file")
        self.assertEqual(original.status_code, 200)
        self.assertIn(b"TEAM-MARKER", original.content)
        self.assertEqual(self.call_in(self.hana, self.TEAM, "get", f"/documents/{self.team_doc}/evidence").status_code, 200)
        for outsider in (self.gus, self.frank):                    # nobody's, and chat-only
            for path in ("pages", "file"):
                response = self.call_in(outsider, self.TEAM, "get", f"/documents/{self.team_doc}/{path}")
                self.assertEqual(response.status_code, 404, (outsider, path))
                self.assertNotIn("TEAM-MARKER", response.text)

    def test_a_chat_only_member_asks_about_a_team_document_and_the_index_is_read_from_the_workspaces_files(self):
        from types import SimpleNamespace
        from unittest.mock import Mock, patch
        from langchain_core.documents import Document
        from APP.schemas import QueryRequest
        self.team_world()
        asked = []
        service = self.service
        service.chat_provider = Mock(chat_model="test")
        service._load_document_artifacts = Mock(side_effect=lambda ident, key: asked.append(key) or (ident, None, []))
        service._rewrite_query_if_needed = Mock(side_effect=lambda q, history, provider: q)
        service._generate_answer = Mock(return_value=("The answer [C1].", False))
        service.get_document_pages = Mock(return_value=[])
        retrieve = lambda **kw: [(Document(page_content="Evidence", metadata={"source": "a.pdf", "page": 1}), 0.5)]
        with db.as_tenant(self.TEAM, self.frank), \
             patch("APP.rag.service.hybrid_retrieve", side_effect=retrieve), \
             patch("APP.rag.service.expand_with_neighbors_scored", side_effect=lambda **kw: kw["results"]):
            service.answer(self.frank, QueryRequest(document_id=self.team_doc, question="What is it?", conversation_id=f"org:{self.team_doc}"))
        self.assertEqual(asked, [self.TEAM], "the index key is the workspace's id, not Frank's and not the uploader's")
        with db.as_tenant(self.TEAM, self.frank):
            self.assertEqual(len(db.list_conversation_turns(self.frank, f"org:{self.team_doc}")), 1)
        with db.as_tenant(self.TEAM, self.erin):
            self.assertEqual(db.list_conversation_turns(self.erin, f"org:{self.team_doc}"), [], "Frank's chat is his alone")
        with db.as_tenant(self.gus, self.gus):
            with self.assertRaises(FileNotFoundError):
                service.answer(self.gus, QueryRequest(document_id=self.team_doc, question="x"))

    def test_deleting_a_team_document_removes_its_files_and_leaves_the_other_workspaces_files(self):
        self.team_world()
        folder = self.team_files()
        mine = self.service._page_texts_path(self.alice, self.doc)
        self.assertTrue(mine.exists())
        self.assertEqual(self.call_in(self.erin, self.TEAM, "delete", f"/documents/{self.team_doc}").status_code, 200)
        self.assertFalse(folder.exists())
        self.assertTrue(mine.exists())

    # ---- T3.1.7 (completed): the role x action matrix over HTTP, and a teammate's private rows beyond chat turns.
    def everyone(self):
        """One person per role in the team, and an outsider. Erin is the owner, Frank is the chat-only member."""
        self.team_world()
        with db.as_service(), db._connect() as conn:
            self.adam, self.hana = self.person("adam@example.com"), self.person("hana@example.com")
            for user, role in ((self.adam, "admin"), (self.hana, "content_manager")):
                conn.execute("INSERT INTO memberships (workspace_id, user_id, role, state) VALUES (?, ?, ?, 'active')", (self.TEAM, user, role))
        return {"owner": self.erin, "admin": self.adam, "content_manager": self.hana, "member": self.frank, "outsider": self.gus}

    def attempt(self, user, action):
        """The request that exercises one action, made by `user` in the team. Returns the status code."""
        from unittest.mock import Mock
        team_doc = self.team_doc
        self.team_ocr()
        if action == "delete_document":                       # a fresh document each time: a delete is permanent
            with db.as_tenant(self.TEAM, self.erin):
                team_doc = db.create_document(self.erin, "to-delete.pdf", pages=1, tenant_id=self.TEAM)
        if action == "ask":
            self.service.answer = Mock(side_effect=RuntimeError("stop after the permission check"))
        requests = {
            "list_documents": ("get", "/documents", None),
            "read_document": ("get", f"/documents/{team_doc}/pages", None),
            "download_original": ("get", f"/documents/{team_doc}/file", None),
            "evidence": ("get", f"/documents/{team_doc}/evidence", None),                                      # needs read_document
            "evidence_asset": ("get", f"/documents/{team_doc}/evidence/{self.evidence_record}/asset", None),   # needs read_document
            "use_private_chat": ("get", f"/conversations/org:{team_doc}/turns", None),
            "ask": ("post", "/query", {"document_id": team_doc, "question": "q"}),
            "delete_document": ("delete", f"/documents/{team_doc}", None),
            "organize": ("post", "/catalog/folders", {"id": uuid.uuid4().hex[:12], "space_id": "org", "name": "f-" + uuid.uuid4().hex[:8]}),
        }
        method, path, body = requests[action]
        return self.call_in(user, self.TEAM, method, path, body).status_code

    def test_every_role_gets_exactly_what_the_capability_table_gives_it_on_every_route(self):
        from APP.accounts import authz
        people = self.everyone()
        self.team_files()
        # (request, the capability the table must hold for it). The evidence text and its files are the document's content, so
        # they need read_document, not the citation-passage right a chat-only member has.
        actions = [(a, a) for a in ("list_documents", "read_document", "download_original", "use_private_chat", "ask", "delete_document", "organize")]
        actions += [("evidence", "read_document"), ("evidence_asset", "read_document")]
        for role, user in people.items():
            for action, capability in actions:
                allowed = capability in authz.CAPABILITIES.get(role, set())
                status = self.attempt(user, action)
                with self.subTest(role=role, action=action):
                    self.assertEqual(status != 404, allowed, f"{role} {action}: status {status}, table says {'allowed' if allowed else 'refused'}")

    def test_uploading_is_checked_by_role_for_shared_workspaces(self):
        from APP.accounts import authz
        for role, user in self.everyone().items():
            status = self.client.post("/ingest/async", headers={**self.headers(user), "X-Citely-Workspace": self.TEAM},
                                      files={"file": ("a.txt", b"hello world " * 20, "text/plain")}).status_code
            with self.subTest(role=role):
                self.assertEqual(status, 202 if "upload" in authz.CAPABILITIES.get(role, set()) else 404, role)
        self.wait_for_uploads()

    def test_every_action_a_route_declares_is_covered_by_the_matrix_so_a_new_one_cannot_slip_by(self):
        from tests.test_authz_routes import declared, every_route
        covered = {"list_documents", "read_document", "download_original", "read_citation_passage", "use_private_chat", "ask", "delete_document", "upload", "organize",
                   "manage_members", "manage_workspace", "view_activity", "leave_organization", "chat_read", "chat_post",
                   "export"}       # owner-only organization export: exercised by tests/test_org_exports.py (an editor gets 404 on the request and on the download)
        used = {action for _, _, route in every_route() for action, _, _ in declared(route)}
        self.assertEqual(used - covered, set(), "a route declares an action the role matrix does not exercise yet: add it above")

    def test_a_teammate_never_reads_anothers_notes_highlights_saved_state_or_remembered_answers(self):
        self.team_world()
        conv, key = f"org:{self.team_doc}", f"chat:org:{self.team_doc}"
        with db.as_tenant(self.TEAM, self.erin):
            db.save_note(self.erin, conv, "org", "ERIN-NOTE-TEXT", 0)
            db.create_annotation(self.erin, workspace_id="org", conversation_id=conv, document_id=self.team_doc, kind="citation",
                                 page_number=1, quote="ERIN-QUOTE-TEXT")
            db.write_state(self.erin, key, json.dumps({"messages": ["ERIN-STATE-TEXT"]}), 0)
            db.remember_answer("erin-cache-key", self.erin, [self.team_doc], "ERIN-CACHED-TEXT", "[]")
        mine = [self.call_in(self.erin, self.TEAM, "get", p).text for p in (f"/conversations/{conv}/notes", f"/conversations/{conv}/annotations", f"/state/{key}")]
        for marker, text in zip(("ERIN-NOTE-TEXT", "ERIN-QUOTE-TEXT", "ERIN-STATE-TEXT"), mine):
            self.assertIn(marker, text, "the owner of the private rows sees them")
        for path in (f"/conversations/{conv}/notes", f"/conversations/{conv}/notes/versions", f"/conversations/{conv}/annotations", f"/state/{key}"):
            theirs = self.call_in(self.frank, self.TEAM, "get", path)
            for marker in ("ERIN-NOTE-TEXT", "ERIN-QUOTE-TEXT", "ERIN-STATE-TEXT"):
                self.assertNotIn(marker, theirs.text, path)
        with db.as_tenant(self.TEAM, self.frank):
            self.assertIsNone(db.cached_answer("erin-cache-key", self.frank), "a remembered answer is only served to the one who asked")

    def test_story_acceptance_another_workspace_gets_nothing_of_a_teams_files_chats_citations_or_search_results_even_by_guessing_ids(self):
        """The story's own test (design section 1): Gina belongs to another team, Gus to none; both know the team's ids exactly."""
        from qdrant_client import QdrantClient, models
        from APP.rag.vector_store import QdrantVectorStore
        self.team_world()
        self.team_files()
        conv = f"org:{self.team_doc}"
        with db.as_tenant(self.TEAM, self.erin):
            db.create_chat_turn(self.team_doc, self.erin, "ERIN-PRIVATE-QUESTION", "ERIN-PRIVATE-ANSWER", "[]", conversation_id=conv, tenant_id=self.TEAM)
        d = self.team_doc
        reads = [("get", f"/documents/{d}/pages"), ("get", f"/documents/{d}/file"), ("get", f"/documents/{d}/evidence"),
                 ("get", f"/documents/{d}/evidence/{uuid.uuid4().hex}/asset"), ("get", f"/documents/{d}/history"),
                 ("get", f"/conversations/{conv}/turns"), ("get", "/documents")]
        for who, user in (("Gina", self.gina), ("Gus", self.gus)):
            for header in (self.TEAM, self.OTHER_TEAM, None):
                for method, path in reads:
                    if header != self.TEAM and path in ("/documents", f"/documents/{d}/history", f"/conversations/{conv}/turns"):
                        continue                # workspace-level lists: in their own workspace they are legitimately empty or their own
                    with self.subTest(who=who, header=header, path=path):
                        response = self.call_in(user, header, method, path)
                        self.assertIn(response.status_code, (200, 404), response.text[:120])
                        for marker in ("TEAM-MARKER", "ERIN-PRIVATE", "team-secret.docx"):
                            self.assertNotIn(marker, response.text)
                        if response.status_code == 200:
                            self.assertIn(response.json(), ([], {}), "a 200 here may only be an empty list")
            with self.subTest(who=who, path="/query"):
                for header in (self.TEAM, self.OTHER_TEAM, None):
                    self.assertEqual(self.call_in(user, header, "post", "/query", {"document_id": d, "question": "ERIN-PRIVATE-QUESTION"}).status_code, 404)
        # Search results: the vector store is built for one workspace's key and one document, and finds nothing for any other key.
        client = QdrantClient(":memory:")
        client.create_collection("t", vectors_config=models.VectorParams(size=3, distance=models.Distance.COSINE))
        client.upsert("t", [models.PointStruct(id=1, vector=[1.0, 0.0, 0.0], payload={"owner_id": self.TEAM, "document_id": d, "text": "TEAM-MARKER chunk", "metadata": {"page": 1}})])
        embeddings = SimpleNamespace(embed_documents=lambda texts: [[1.0, 0.0, 0.0] for _ in texts], embed_query=lambda t: [1.0, 0.0, 0.0])
        found = lambda key: [r.page_content for r in QdrantVectorStore(client, "t", embeddings, document_id=d, owner_id=key).similarity_search("x", k=10)]
        self.assertEqual(found(self.TEAM), ["TEAM-MARKER chunk"])
        for other in (self.OTHER_TEAM, self.gina, self.gus, self.frank):
            self.assertEqual(found(other), [], other)

    def call_in(self, user, workspace, method, path, body=None):
        headers = {**self.headers(user), **({"X-Citely-Workspace": workspace} if workspace else {})}
        return getattr(self.client, method)(path, headers=headers, **({"json": body} if body is not None else {}))


class TheHarnessRunsWithoutAServiceBinding(World):
    def test_a_query_with_neither_a_tenant_nor_service_mode_sees_nothing(self):
        with db._connect() as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM documents").fetchone()[0], 0)
        self.assertIs(db._service.get(), False)


if __name__ == "__main__":
    unittest.main()
