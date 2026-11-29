"""Epic 03, T3.1.3: every route is either public, about the caller's own account, an admin route, or declares the action it
needs through the one permission service. Adding a route that is none of these fails here, so a new route cannot ship without
a permission. And the declaration is not decorative: when the service says no, the route answers 404 (the same as a missing id)."""
import unittest
from unittest import mock

from fastapi.routing import APIRoute

from APP.accounts import authz
from APP.main import app
from tests.test_isolation import World

# Reachable with no signed-in user at all (sign-in itself, health, the public request forms).
PUBLIC = {
    ("GET", "/health"), ("GET", "/ready"), ("POST", "/warmup"),
    ("POST", "/demo-requests"), ("GET", "/demo-requests/{request_id}/status"),
    ("POST", "/auth/email-link/inspect"), ("POST", "/auth/github/callback"), ("POST", "/auth/google/callback"), ("POST", "/auth/login"),
    ("POST", "/auth/login-code"), ("POST", "/auth/login-code/resend"), ("POST", "/auth/request-password-reset"),
    ("POST", "/auth/reset-password"), ("POST", "/auth/signup"), ("POST", "/auth/signup/complete"),
    ("POST", "/admin/session/logout"),          # clears the admin console's own cookie; touches no data
}
# A document id in the path, but the action is on the caller's own private chat rows (a list that is empty for a stranger, as
# it always was), so it is declared at workspace level rather than against the document.
WORKSPACE_LEVEL_WITH_A_DOCUMENT_ID = {("GET", "/documents/{document_id}/history"), ("DELETE", "/documents/{document_id}/history")}
# Signed in, but about the caller's own account or the shared sample list: no workspace data, so no workspace action.
ACCOUNT = {
    ("GET", "/exports"), ("GET", "/exports/{export_id}/download"),  # export rows belong to the signed-in account
    ("POST", "/auth/accept-privacy-policy"), ("POST", "/auth/logout"), ("POST", "/auth/session"), ("GET", "/me"), ("POST", "/me/presence"),
    ("PUT", "/me/profile"),               # the person's own settings, the same in every workspace
    ("POST", "/me/sign-out-everywhere"), ("GET", "/me/trusted-browsers"), ("DELETE", "/me/trusted-browsers/{browser_id}"),
    ("GET", "/me/usage"), ("PATCH", "/me/name"), ("GET", "/samples"),
    ("POST", "/orgs"), ("GET", "/me/workspaces"), ("GET", "/me/invitations"), ("POST", "/invitations/accept"), ("POST", "/invitations/decline"),     # organizations: the caller's own account
    ("GET", "/me/invitations/{invitation_id}/logo"),                    # the invited person's own invitation, checked against their verified email
}
# The sensitive ones, pinned by hand so a wiring slip (a download guarded as a mere read) is caught.
EXPECTED = {
    ("POST", "/orgs/{org_id}/exports"): "export",
    ("GET", "/orgs/{org_id}/documents/{doc_id}/chat"): "chat_read",
    ("POST", "/orgs/{org_id}/documents/{doc_id}/live-ticket"): "read_document",
    ("POST", "/orgs/{org_id}/documents/{doc_id}/chat/messages"): "chat_post",
    ("GET", "/documents"): "list_documents",
    ("GET", "/documents/{document_id}/pages"): "read_document",
    ("GET", "/documents/{document_id}/file"): "download_original",
    ("DELETE", "/documents/{document_id}"): "delete_document",
    ("GET", "/documents/{document_id}/evidence"): "read_document",
    ("GET", "/documents/{document_id}/evidence/{record_id}/asset"): "read_document",
    ("POST", "/documents/{document_id}/evidence"): "upload",
    ("POST", "/ingest/async"): "upload",
    ("POST", "/samples/{sample_id}/use"): "upload",
    ("GET", "/ingest/jobs/{job_id}"): "upload",
    ("POST", "/query"): "ask",
    ("POST", "/query/stream"): "ask",
    ("GET", "/documents/{document_id}/history"): "use_private_chat",
    ("PUT", "/conversations/{conversation_id}/notes"): "use_private_chat",
    ("GET", "/conversations/{conversation_id}/turns"): "use_private_chat",
    ("PATCH", "/annotations/{annotation_id}"): "use_private_chat",
    ("PUT", "/state/{key:path}"): "use_private_chat",
}


def walk(routes):
    """Every API route, including those of included routers."""
    for route in routes:
        if isinstance(route, APIRoute):
            yield route
        elif hasattr(route, "original_router"):
            yield from walk(route.original_router.routes)
        elif hasattr(route, "routes"):
            yield from walk(route.routes)


def declared(route):
    return [d.call.__authz__ for d in route.dependant.dependencies if hasattr(d.call, "__authz__")]


def is_admin(route):
    return any(getattr(d.call, "__name__", "") == "require_admin" for d in route.dependant.dependencies)


def every_route():
    for route in walk(app.routes):
        for method in sorted(route.methods - {"HEAD", "OPTIONS"}):
            yield method, route.path, route


class RouteCoverage(unittest.TestCase):
    def test_every_route_is_public_account_admin_or_declares_its_action(self):
        unguarded = []
        for method, path, route in every_route():
            if (method, path) in PUBLIC | ACCOUNT or is_admin(route) or declared(route):
                continue
            unguarded.append(f"{method} {path}")
        self.assertEqual(unguarded, [], "give each an action with authorized(...), or list it as public or account-level with the reason")

    def test_no_route_is_both_listed_as_exempt_and_guarded_and_nothing_listed_is_gone(self):
        existing = {(m, p) for m, p, _ in every_route()}
        for entry in PUBLIC | ACCOUNT | set(EXPECTED):
            self.assertIn(entry, existing, f"{entry} is listed here but is not a route any more")
        for method, path, route in every_route():
            if (method, path) in PUBLIC | ACCOUNT:
                self.assertEqual(declared(route), [], f"{method} {path} is exempt but also declares an action")

    def test_a_route_declares_at_most_one_action_and_it_is_a_real_one(self):
        for method, path, route in every_route():
            found = declared(route)
            self.assertLessEqual(len(found), 1, f"{method} {path}")
            for action, kind, param in found:
                self.assertIn(action, authz.ACTIONS, f"{method} {path}")
                self.assertIn(kind, (None, "document", "annotation", "job", "organization"), f"{method} {path}")
                if kind:
                    self.assertIn("{" + param + "}", path, f"{method} {path} names a resource it has no parameter for")

    def test_the_sensitive_routes_ask_for_the_action_they_should(self):
        by_route = {(m, p): declared(r) for m, p, r in every_route()}
        for key, action in EXPECTED.items():
            with self.subTest(route=key):
                self.assertEqual([a for a, _, _ in by_route[key]], [action])

    def test_a_route_that_names_a_document_a_job_or_an_annotation_authorizes_that_resource(self):
        for method, path, route in every_route():
            for action, kind, param in declared(route):
                for segment, expected in (("{document_id}", "document"), ("{job_id}", "job"), ("{annotation_id}", "annotation")):
                    if segment in path and (method, path) not in WORKSPACE_LEVEL_WITH_A_DOCUMENT_ID:
                        self.assertEqual((kind, "{" + str(param) + "}"), (expected, segment), f"{method} {path}")

    def test_every_admin_route_requires_the_admin(self):
        admin = [(m, p) for m, p, r in every_route() if p.startswith("/admin")]
        self.assertGreater(len(admin), 20)
        for method, path, route in every_route():
            if path.startswith("/admin") and path != "/admin/session/logout":
                self.assertTrue(is_admin(route), f"{method} {path}")


class TheDeclarationIsEffective(World):
    """Not decorative: when the permission service says no, every guarded route answers 404, before any handler runs."""

    def concrete(self, path):
        return (path.replace("{document_id}", self.doc).replace("{job_id}", self.job).replace("{annotation_id}", self.annotation)
                .replace("{conversation_id}", self.conv).replace("{key:path}", self.state_key).replace("{record_id}", "r1")
                .replace("{revision}", "1").replace("{sample_id}", "s1"))

    def test_when_the_service_denies_every_guarded_route_answers_404(self):
        deny = authz.Decision(False, "not_a_member")
        checked = 0
        with mock.patch.object(authz, "authorize", return_value=deny):
            for method, path, route in every_route():
                if not declared(route):
                    continue
                with self.subTest(route=f"{method} {path}"):
                    response = getattr(self.client, method.lower())(self.concrete(path), headers=self.headers(self.alice),
                                                                    **({"json": {}} if method in ("POST", "PUT", "PATCH") else {}))
                    self.assertEqual(response.status_code, 404, response.text[:200])
                    checked += 1
        self.assertGreater(checked, 25)

    def test_when_the_service_allows_a_route_it_still_answers_as_before_for_the_owner(self):
        self.assertEqual(self.call(self.alice, "get", f"/documents/{self.doc}/pages").status_code, 200)
        self.assertEqual(self.call(self.alice, "get", "/documents").status_code, 200)
        self.assertEqual(self.call(self.alice, "get", f"/conversations/{self.conv}/annotations").status_code, 200)


if __name__ == "__main__":
    unittest.main()
