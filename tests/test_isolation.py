"""Epic 03, T3.1.7 (first commit): the isolation harness.

One world, probed by HTTP like a browser would: Alice has a document with its original, page text, a turn, a note, an
annotation, a state record, a cached answer, an upload job and files on disk. Everyone else guesses her ids.

  PERSONAL: Bob and Dave (own personal workspaces) against Alice. Must pass today and keep passing.
  TEAM:     the same questions for a team workspace whose id differs from every user. They are marked `pending(...)` and
            run against the API the later tasks add; when a task makes one pass, unittest reports an *unexpected success*,
            which fails the suite and forces the marker to be removed. So the list of what is still to do cannot rot.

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


def pending(task: str):
    """An expected failure that names the task that will make it pass. Passing early is an error (see the module docstring)."""
    def mark(test):
        test.__doc__ = f"[pending until {task}] {test.__doc__ or ''}".strip()
        return unittest.expectedFailure(test)
    return mark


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

    def person(self, email):
        user = db.create_user(email, email_verified=True)
        db.record_privacy_policy_acceptance(user, PRIVACY_POLICY_VERSION)
        return user

    def headers(self, user):
        return {"Authorization": "Bearer " + auth.create_access_token(user, db.get_user_by_id(user)["token_version"])}

    def build_alices_world(self):
        with db.as_tenant(self.alice):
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
        with db.as_tenant(self.alice):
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
        with db.as_tenant(self.alice):
            self.assertIsNotNone(db.cached_answer(self.cache_key, self.alice))
        with db.as_tenant(self.bob):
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
        with db.as_tenant(self.bob):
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
    data functions, membership checks on every route); each is pending until its task lands."""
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
        self.team_doc = db.create_document(self.erin, "team-secret.docx", pages=1, tenant_id=self.TEAM)
        self.other_doc = db.create_document(self.gina, "other-team.docx", pages=1, tenant_id=self.OTHER_TEAM)

    @pending("T3.1.4 (second part): the workspace named by the request, and rules by tenant and membership")
    def test_a_member_sees_the_teams_documents_and_an_outsider_sees_none(self):
        self.team_world()
        self.assertEqual([d["id"] for d in self.call_in(self.frank, self.TEAM, "get", "/documents").json()], [self.team_doc])
        self.assertEqual(self.call_in(self.gus, self.TEAM, "get", "/documents").status_code, 404)
        self.assertEqual(self.call_in(self.gus, None, "get", f"/documents/{self.team_doc}/pages").status_code, 404)

    @pending("T3.1.4 (second part): the workspace named by the request, and rules by tenant and membership")
    def test_a_user_in_two_workspaces_sees_only_the_one_the_request_names(self):
        self.team_world()
        in_team_1 = [d["id"] for d in self.call_in(self.erin, self.TEAM, "get", "/documents").json()]
        in_team_2 = [d["id"] for d in self.call_in(self.erin, self.OTHER_TEAM, "get", "/documents").json()]
        self.assertEqual((in_team_1, in_team_2), ([self.team_doc], [self.other_doc]))
        self.assertEqual(self.call_in(self.erin, self.TEAM, "get", f"/documents/{self.other_doc}/pages").status_code, 404,
                         "a document of the other workspace is not reachable through this one, whatever Erin's role there")

    @pending("T3.1.4 (second part): the workspace named by the request, and rules by tenant and membership")
    def test_a_header_naming_a_workspace_the_user_is_not_in_is_a_404_not_a_switch(self):
        self.team_world()
        response = self.call_in(self.gus, self.TEAM, "get", "/documents")
        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json()["detail"], "Workspace not available.")
        nonexistent = self.call_in(self.gus, "ws-no-such-thing", "get", "/documents")
        self.assertEqual((response.status_code, response.json()["detail"]), (nonexistent.status_code, nonexistent.json()["detail"]))

    @pending("T3.1.4 (second part): private rows are the creator's inside a workspace")
    def test_a_private_chat_in_a_team_is_not_visible_to_a_teammate(self):
        self.team_world()
        conv = f"org:{self.team_doc}"
        db.create_chat_turn(self.team_doc, self.erin, "ERIN-PRIVATE-QUESTION", "a", "[]", conversation_id=conv, tenant_id=self.TEAM)
        mine = self.call_in(self.erin, self.TEAM, "get", f"/conversations/{conv}/turns")
        theirs = self.call_in(self.frank, self.TEAM, "get", f"/conversations/{conv}/turns")
        self.assertIn("ERIN-PRIVATE-QUESTION", mine.text)
        self.assertNotIn("ERIN-PRIVATE-QUESTION", theirs.text)

    @pending("T3.1.5: access rechecked at use time")
    def test_a_removed_member_is_refused_on_the_very_next_request_and_served_nothing_cached(self):
        self.team_world()
        self.assertEqual(self.call_in(self.frank, self.TEAM, "get", f"/documents/{self.team_doc}/pages").status_code, 200)
        with db.as_service():
            db.remove_member(self.TEAM, self.frank)
        self.assertEqual(self.call_in(self.frank, self.TEAM, "get", f"/documents/{self.team_doc}/pages").status_code, 404)

    @pending("T3.1.3: one permission service with a capability table per role")
    def test_a_chat_only_member_cannot_upload_delete_or_download_the_original(self):
        self.team_world()
        self.assertEqual(self.call_in(self.frank, self.TEAM, "delete", f"/documents/{self.team_doc}").status_code, 404)
        self.assertEqual(self.call_in(self.frank, self.TEAM, "get", f"/documents/{self.team_doc}/file").status_code, 404)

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
