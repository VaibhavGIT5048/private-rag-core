"""Epic 03, T3.1.4 (second part, stage 2): the workspace a request acts in is named by the request, checked, and then bound.

`authorized()` runs in the request's own task: it reads the workspace from the resource it names (or from the
`X-Citely-Workspace` header when it names none, defaulting to the caller's personal workspace), asks the permission service,
and only then binds (user, workspace) for the handler and the database rules. A handler that is a plain `def` runs in a
thread with a copy of the context, so the binding must survive that boundary: this is the check, on the real dependency.

A workspace that does not exist and one the user is not in answer identically, so neither can be probed."""
import os
import unittest
from unittest import mock

from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from APP import auth, db
from APP.accounts import authz
from APP.main import PRIVACY_POLICY_VERSION
from tests.test_rls import Rls, needs_server

TEAM = "ws-team"


def probe_app():
    app = FastAPI()

    @app.get("/probe")
    def threaded(_=Depends(authz.authorized("list_documents"))):         # a plain def: runs in a thread with a copied context
        return {"tenant": db._tenant.get(), "user": db._user.get(), "service": db._service.get()}

    @app.get("/probe-async")
    async def in_task(_=Depends(authz.authorized("list_documents"))):
        return {"tenant": db._tenant.get(), "user": db._user.get(), "service": db._service.get()}

    @app.get("/probe-doc/{document_id}")
    def on_a_document(document_id: str, _=Depends(authz.authorized("read_citation_passage", "document", "document_id"))):
        return {"tenant": db._tenant.get(), "user": db._user.get()}

    @app.get("/ping")
    async def ping():
        return {"ok": True}

    @app.get("/probe-upload")
    def needs_a_role(_=Depends(authz.authorized("upload"))):
        return {"tenant": db._tenant.get()}
    return app


@needs_server
class Binding(Rls):
    def setUp(self):
        super().setUp()
        env = mock.patch.dict(os.environ, {"JWT_SECRET_KEY": "citely-tests-only-signing-key-never-for-deployment"}); env.start()
        self.addCleanup(env.stop)
        with db.as_service():
            self.owner, self.member, self.outsider = (db.create_user(f"{n}@example.invalid", email_verified=True) for n in ("owner", "member", "out"))
            for user in (self.owner, self.member, self.outsider, self.a, self.b):
                db.record_privacy_policy_acceptance(user, PRIVACY_POLICY_VERSION)
            with db._connect() as conn:
                conn.execute("INSERT INTO workspaces (id, kind, name, state, created_at) VALUES (?, 'team', 'T', 'active', 'now')", (TEAM,))
                conn.execute("INSERT INTO memberships (workspace_id, user_id, role, state) VALUES (?, ?, 'owner', 'active')", (TEAM, self.owner))
                conn.execute("INSERT INTO memberships (workspace_id, user_id, role, state) VALUES (?, ?, 'member', 'active')", (TEAM, self.member))
        with db._connect(owner=True) as conn:
            conn.execute("INSERT INTO documents (id, owner_id, filename, ingested_at, tenant_id) VALUES ('team-doc', ?, 't.pdf', 'now', ?)", (self.owner, TEAM))
        self.client = TestClient(probe_app())

    def get(self, user, path, workspace=None):
        headers = {"Authorization": "Bearer " + auth.create_access_token(user, db.get_user_by_id(user)["token_version"])}
        if workspace:
            headers["X-Citely-Workspace"] = workspace
        return self.client.get(path, headers=headers)

    def test_with_no_header_the_request_acts_in_the_callers_personal_workspace(self):
        for path in ("/probe", "/probe-async"):
            with self.subTest(path=path):
                self.assertEqual(self.get(self.a, path).json(), {"tenant": self.a, "user": self.a, "service": False})

    def test_a_member_naming_their_workspace_acts_in_it_as_themselves(self):
        for path in ("/probe", "/probe-async"):
            with self.subTest(path=path):
                self.assertEqual(self.get(self.member, path, TEAM).json(), {"tenant": TEAM, "user": self.member, "service": False})

    def test_the_binding_survives_the_thread_a_plain_def_handler_runs_in(self):
        # The failure the suite cannot see in service mode and the VM would: a binding lost on the way into the handler.
        response = self.get(self.member, "/probe", TEAM).json()
        self.assertEqual((response["tenant"], response["user"], response["service"]), (TEAM, self.member, False))

    def test_a_workspace_the_user_is_not_in_and_one_that_does_not_exist_answer_identically(self):
        foreign = self.get(self.outsider, "/probe", TEAM)
        invented = self.get(self.outsider, "/probe", "ws-no-such-thing")
        self.assertEqual(foreign.status_code, 404)
        self.assertEqual((foreign.status_code, foreign.json()["detail"]), (invented.status_code, invented.json()["detail"]))
        self.assertEqual(foreign.json()["detail"], "Workspace not available.")

    def test_a_personal_workspace_of_somebody_else_cannot_be_named(self):
        self.assertEqual(self.get(self.b, "/probe", self.a).status_code, 404)

    def test_a_resource_decides_its_own_workspace_and_a_header_that_disagrees_is_a_404_not_a_switch(self):
        ok = self.get(self.member, "/probe-doc/team-doc")
        self.assertEqual((ok.status_code, ok.json()["tenant"]), (200, TEAM))                 # the resource names the workspace: no header needed
        self.assertEqual(self.get(self.member, "/probe-doc/team-doc", TEAM).status_code, 200)
        self.assertEqual(self.get(self.member, "/probe-doc/team-doc", self.member).status_code, 404)   # names their own, but the thing is the team's

    def test_the_role_in_that_workspace_decides(self):
        self.assertEqual(self.get(self.owner, "/probe-upload", TEAM).status_code, 403)       # allowed by role, refused: not built (story 3.2)
        self.assertEqual(self.get(self.member, "/probe-upload", TEAM).status_code, 404)       # chat-only
        self.assertEqual(self.get(self.member, "/probe-upload").status_code, 200)             # but owner of their own workspace

    def test_a_removed_member_is_refused_on_the_very_next_request(self):
        self.assertEqual(self.get(self.member, "/probe", TEAM).status_code, 200)
        with db.as_service(), db._connect() as conn:
            conn.execute("UPDATE memberships SET state = 'removed' WHERE user_id = ?", (self.member,))
        self.assertEqual(self.get(self.member, "/probe", TEAM).status_code, 404)

    def test_a_suspended_workspace_refuses_its_members(self):
        with db.as_service(), db._connect() as conn:
            conn.execute("UPDATE workspaces SET state = 'suspended' WHERE id = ?", (TEAM,))
        self.assertEqual(self.get(self.owner, "/probe", TEAM).status_code, 404)

    def test_every_refusal_is_logged_without_naming_the_workspace_or_any_content(self):
        self.get(self.outsider, "/probe", TEAM)
        with db._connect(owner=True) as conn:
            rows = [tuple(r) for r in conn.execute("SELECT actor_id, resource_type, action, reason FROM denials").fetchall()]
        self.assertEqual(rows, [(self.outsider, "workspace", "list_documents", "not_a_member")])

    def test_a_slow_permission_check_does_not_stop_the_server_answering_other_requests(self):
        """The check does database work. Run on the event loop it would freeze every other request for as long as it takes."""
        import threading
        import time
        real = authz.authorize

        def slow(*args, **kwargs):
            time.sleep(0.7)
            return real(*args, **kwargs)
        headers = {"Authorization": "Bearer " + auth.create_access_token(self.member, db.get_user_by_id(self.member)["token_version"])}
        with mock.patch.object(authz, "authorize", slow), TestClient(probe_app()) as client:
            worker = threading.Thread(target=lambda: client.get("/probe", headers=headers))
            worker.start()
            time.sleep(0.15)                                    # the slow check is now running
            started = time.perf_counter()
            self.assertEqual(client.get("/ping").status_code, 200)
            answered_in = time.perf_counter() - started
            worker.join(10)
        self.assertLess(answered_in, 0.35, f"another request waited {answered_in:.2f}s behind the permission check")

    def test_the_header_is_allowed_through_cors(self):
        from APP.main import app
        response = TestClient(app).options("/documents", headers={"Origin": os.getenv("TEST_ORIGIN", "http://localhost:3000"),
                                                                  "Access-Control-Request-Method": "GET",
                                                                  "Access-Control-Request-Headers": "x-citely-workspace"})
        self.assertIn("x-citely-workspace", response.headers.get("access-control-allow-headers", "").lower())


if __name__ == "__main__":
    unittest.main()
