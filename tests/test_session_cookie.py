"""The session lives in an HttpOnly cookie, not in storage a script can read.

- Every sign-in sets it: HttpOnly, Secure, SameSite=Lax, Path=/, no Domain, for the session lifetime.
- The API accepts it as well as the Bearer header (the header wins).
- A cookie is sent by the browser on its own, so a state-changing request authenticated by cookie
  must come from an allowed Origin (sibling subdomains are same-site, SameSite alone is not enough).
"""

import asyncio
import os
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import jwt
from fastapi.testclient import TestClient
from starlette.requests import Request

from tests.account_helpers import force_status
import APP.main as main_module
from APP import auth, db
from APP.main import app
from APP.ops import request_guard
from tests.test_review_signin import ADMIN, SECRET, STRONG, Base

COOKIE = "citely_session"
GOOD = {"Origin": "http://localhost:3000"}
FOREIGN = {"Origin": "https://hack.citelyapp.tech"}


def cookie_of(response) -> dict:
    """The session cookie's Set-Cookie, as {"value":..., "attr-lowercase": value-or-True}."""
    found = [h for h in response.headers.get_list("set-cookie") if h.startswith(COOKIE + "=")]
    assert len(found) == 1, response.headers.get_list("set-cookie")
    parts = [p.strip() for p in found[0].split(";")]
    out = {"value": parts[0].split("=", 1)[1]}
    for part in parts[1:]:
        key, _, value = part.partition("=")
        out[key.lower()] = value or True
    return out


def with_cookie(token: str, **extra) -> dict:
    return {"Cookie": f"{COOKIE}={token}", **extra}


class CookieBase(Base):
    env = {"ACCESS_MODE": "open", "LOGIN_EMAIL_CODE": "off"}

    def setUp(self):
        super().setUp()
        self.client = TestClient(app, base_url="https://testserver")
        self.user = self.member()

    def token(self, user=None) -> str:
        return self.headers(user or self.user)["Authorization"].removeprefix("Bearer ")


class SetOnSignInTest(CookieBase):
    def assertSessionCookie(self, response):
        c = cookie_of(response)
        self.assertIsNone(response.json()["access_token"])
        self.assertTrue(c["httponly"])
        self.assertTrue(c["secure"])
        self.assertEqual(c["samesite"].lower(), "lax")
        self.assertEqual(c["path"], "/")
        self.assertEqual(c["max-age"], str(auth.JWT_EXPIRY_DAYS * 86400))
        self.assertNotIn("domain", c)

    def test_password_login(self):
        self.assertSessionCookie(self.login())

    def test_sign_up_verification(self):
        self.assertSessionCookie(self.signup_and_verify("new.person@example.org"))

    def test_emailed_code(self):
        with patch.dict(os.environ, {"LOGIN_EMAIL_CODE": "on"}):
            first = self.login()
            self.assertEqual([h for h in first.headers.get_list("set-cookie") if COOKIE in h], [])   # no session yet
            done = self.enter(first.json()["ticket"], self.last("login-code")[2])
        self.assertSessionCookie(done)

    def test_oauth(self):
        result = {"email": "judge@example.org", "provider_user_id": "42"}
        for name in ("github", "google"):
            self.client.cookies.clear()
            with self.subTest(name), patch.object(main_module.auth, f"exchange_{name}_code", return_value=result):
                body = {"code": "abc", **({"redirect_uri": "https://citelyapp.tech/x"} if name == "google" else {})}
                self.assertSessionCookie(self.client.post(f"/auth/{name}/callback", json=body))

    def test_a_refused_sign_in_sets_no_cookie(self):
        r = self.client.post("/auth/login", json={"email": "judge@example.org", "password": "wrong-Password-1"})
        self.assertEqual(r.status_code, 401)
        self.assertEqual(r.headers.get_list("set-cookie"), [])

    def test_bearer_login_requires_both_server_permission_and_an_explicit_request(self):
        with patch.dict(os.environ, {"ALLOW_BEARER_LOGIN": "true"}):
            requested = self.client.post("/auth/login", json={"email": "judge@example.org", "password": STRONG},
                                         headers={"X-Session-Transport": "bearer"})
        self.assertTrue(requested.json()["access_token"])
        self.assertEqual(self.client.get("/me", headers={"Authorization": "Bearer " + requested.json()["access_token"]}).status_code, 200)
        self.client.cookies.clear()
        with patch.dict(os.environ, {"ALLOW_BEARER_LOGIN": "true"}):
            ordinary = self.login()
        self.assertSessionCookie(ordinary)
        self.client.cookies.clear()
        with patch.dict(os.environ, {"ALLOW_BEARER_LOGIN": "false"}):
            refused = self.client.post("/auth/login", json={"email": "judge@example.org", "password": STRONG},
                                       headers={"X-Session-Transport": "bearer"})
        self.assertIsNone(refused.json()["access_token"])

    def test_secure_stays_on_for_every_deployed_host_and_off_only_for_local_http(self):
        def secure(base_url, **env):
            with patch.dict(os.environ, env):
                client = TestClient(app, base_url=base_url)
                return cookie_of(client.post("/auth/login", json={"email": "judge@example.org", "password": STRONG})).get("secure", False)
        self.assertIs(secure("https://api.citelyapp.tech"), True)
        self.assertIs(secure("http://api.citelyapp.tech"), True)       # an unknown host over http stays Secure
        self.assertIs(secure("http://localhost:8000"), False)          # local development
        self.assertIs(secure("http://127.0.0.1:8000"), False)
        self.assertIs(secure("http://localhost:8000", SESSION_COOKIE_SECURE="true"), True)


class CookieSessionTest(CookieBase):
    def test_the_cookie_reaches_the_api(self):
        r = self.client.get("/me", headers=with_cookie(self.token()))
        self.assertEqual((r.status_code, r.json()["email"]), (200, "judge@example.org"))

    def test_the_browsers_own_cookie_jar_works_end_to_end(self):
        self.login()
        self.assertEqual(self.client.get("/me").status_code, 200)

    def test_the_header_beats_the_cookie(self):
        other = self.member("other@example.org")
        r = self.client.get("/me", headers={**with_cookie(self.token()), **self.headers(other)})
        self.assertEqual(r.json()["email"], "other@example.org")
        bad = self.client.get("/me", headers={**with_cookie(self.token()), "Authorization": "Bearer nonsense"})
        self.assertEqual(bad.status_code, 401)

    def test_unusable_cookies_are_refused(self):
        now = datetime.now(timezone.utc)

        def made(**claims):
            return jwt.encode({"iat": now, "exp": now + timedelta(minutes=10), **claims}, SECRET, algorithm="HS256")
        stale = self.token()
        self.client.post("/me/sign-out-everywhere", headers=self.headers(self.user))
        cases = {
            "expired": made(sub=self.user["id"], typ="session", tv=0, exp=now - timedelta(minutes=1)),
            "tv-stale": stale,
            "ticket": made(sub=self.user["id"], typ="login-ticket", cid="x"),
            "garbage": "not-a-token",
        }
        for name, token in cases.items():
            with self.subTest(name):
                self.assertEqual(self.client.get("/me", headers=with_cookie(token)).status_code, 401)

    def test_suspending_the_account_stops_its_cookie(self):
        token = self.token()
        force_status(self.user["id"], "suspended")
        self.assertIn(self.client.get("/me", headers=with_cookie(token)).status_code, (401, 403))

    def test_the_rate_limit_key_is_the_same_for_cookie_and_bearer(self):
        def request(header):
            return Request({"type": "http", "headers": [(k.lower().encode(), v.encode()) for k, v in header.items()],
                            "client": ("203.0.113.9", 4000)})
        token = self.token()
        self.assertEqual(main_module._rate_limit_key(request(with_cookie(token))), self.user["id"])
        self.assertEqual(main_module._rate_limit_key(request({"Authorization": "Bearer " + token})), self.user["id"])

    def test_logout_clears_the_cookie_with_the_same_attributes(self):
        token = self.token()
        r = self.client.post("/auth/logout", headers={**with_cookie(token), **GOOD})
        self.assertEqual(r.status_code, 200)
        c = cookie_of(r)
        self.assertEqual((c["value"], c["max-age"], c["path"]), ('""', "0", "/"))
        self.assertTrue(c["httponly"] and c["secure"])
        self.assertEqual(c["samesite"].lower(), "lax")
        self.assertEqual(self.client.get("/me", headers=with_cookie(token)).status_code, 401)

    def test_a_suspended_account_can_still_sign_out_and_its_session_ends(self):
        token = self.token()
        other = self.token()
        force_status(self.user["id"], "suspended")
        r = self.client.post("/auth/logout", headers={**with_cookie(token), **GOOD})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(cookie_of(r)["max-age"], "0")
        # the presented session is revoked on the server (401, not the suspension's 403) ...
        self.assertEqual(self.client.get("/me", headers=with_cookie(token)).status_code, 401)
        # ... and only that one: the other still meets the suspension
        self.assertEqual(self.client.get("/me", headers=with_cookie(other)).status_code, 403)

    def test_a_suspended_account_can_do_nothing_else(self):
        token = self.token()
        force_status(self.user["id"], "suspended")
        for method, path in (("get", "/documents"), ("get", "/me"), ("get", "/me/usage"),
                             ("post", "/me/sign-out-everywhere"), ("post", "/auth/session")):
            with self.subTest(path):
                r = getattr(self.client, method)(path, headers={**with_cookie(token), **GOOD})
                self.assertEqual(r.status_code, 403)
                self.assertEqual(r.headers.get("X-Citely-Account"), "suspended")

    def test_logout_without_a_valid_token_is_still_refused_for_everyone(self):
        force_status(self.user["id"], "suspended")
        self.assertEqual(self.client.post("/auth/logout", headers={**with_cookie("garbage"), **GOOD}).status_code, 401)

    def test_logout_ends_only_the_presented_session(self):
        first, second = self.token(), self.token()
        self.client.post("/auth/logout", headers={**with_cookie(first), **GOOD})
        self.assertEqual(self.client.get("/me", headers=with_cookie(first)).status_code, 401)
        self.assertEqual(self.client.get("/me", headers=with_cookie(second)).status_code, 200)

    def test_logout_without_a_session_is_refused(self):
        self.assertEqual(self.client.post("/auth/logout", headers=GOOD).status_code, 401)

    def test_sign_out_everywhere_clears_the_cookie_and_ends_the_old_one(self):
        token = self.token()
        r = self.client.post("/me/sign-out-everywhere", headers={**with_cookie(token), **GOOD})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(cookie_of(r)["max-age"], "0")
        self.assertEqual(self.client.get("/me", headers=with_cookie(token)).status_code, 401)

    def test_the_stream_route_takes_the_cookie(self):
        r = self.client.post("/query/stream", json={"question": "hi"}, headers=with_cookie(self.token(), **GOOD))
        self.assertNotIn(r.status_code, (401, 403))


class CsrfTest(CookieBase):
    def test_matrix(self):
        cookie = with_cookie(self.token())
        bearer = self.headers(self.user)

        def post(headers):
            return self.client.post("/me/presence", json={"state": "idle", "browser": "b" * 8}, headers=headers)
        self.assertNotIn(post({**cookie, **GOOD}).status_code, (401, 403))
        self.assertEqual(post({**cookie, **FOREIGN}).status_code, 403)
        self.assertEqual(post(cookie).status_code, 403)
        self.assertEqual(post({**cookie, "Origin": "null"}).status_code, 403)
        self.assertNotIn(post(bearer).status_code, (401, 403))                       # a Bearer request needs no Origin
        self.assertNotIn(post({**bearer, **FOREIGN}).status_code, (401, 403))
        self.assertEqual(self.client.get("/me", headers={**cookie, **FOREIGN}).status_code, 200)   # a read changes nothing
        self.assertEqual(self.client.get("/me", headers=cookie).status_code, 200)

    def test_every_changing_method_is_checked(self):
        cookie = with_cookie(self.token())
        for method in ("POST", "PUT", "PATCH", "DELETE"):
            with self.subTest(method):
                self.assertEqual(self.client.request(method, "/state/x", headers={**cookie, **FOREIGN}).status_code, 403)

    def test_a_refusal_runs_nothing_and_is_not_readable_by_the_foreign_origin(self):
        r = self.client.post("/me/sign-out-everywhere", headers={**with_cookie(self.token()), **FOREIGN})
        self.assertEqual(r.status_code, 403)
        self.assertNotIn("access-control-allow-origin", r.headers)
        self.assertEqual(db.get_user_by_id(self.user["id"])["token_version"], self.user["token_version"])

    def test_uploads_from_a_foreign_origin_are_refused_before_the_body_is_read(self):
        admin = self.member(ADMIN)
        for path, who in (("/ingest/async", with_cookie(self.token())), ("/admin/samples", with_cookie(self.token(admin)))):
            with self.subTest(path), patch("APP.rag.service.RAGService.ingest") as ingest:
                for origin in (FOREIGN, {}):
                    r = self.client.post(path, files={"file": ("a.txt", b"hello", "text/plain")}, headers={**who, **origin})
                    self.assertEqual(r.status_code, 403)
                ingest.assert_not_called()

    def test_the_guard_never_reads_the_body_when_it_refuses(self):
        async def run():
            reads, sent = [], []

            async def inner(scope, receive, send):
                raise AssertionError("reached the app")

            async def receive():
                reads.append(1)
                return {"type": "http.request", "body": b"x"}

            async def send(message):
                sent.append(message)
            guard = request_guard.CookieCsrf(inner, origins=lambda: ["http://localhost:3000"], by_cookie=lambda scope: True)
            scope = {"type": "http", "method": "POST", "path": "/ingest/async",
                     "headers": [(b"cookie", b"citely_session=t"), (b"origin", b"https://evil.example")]}
            await guard(scope, receive, send)
            return reads, sent
        reads, sent = asyncio.run(run())
        self.assertEqual((reads, sent[0]["status"]), ([], 403))

    def test_a_visitor_without_a_cookie_is_unaffected(self):
        r = self.client.post("/auth/login", json={"email": "x@example.org", "password": "nope"}, headers=FOREIGN)
        self.assertNotEqual(r.status_code, 403)


class CorsCredentialsTest(CookieBase):
    def test_credentials_only_for_allowed_origins(self):
        ok = self.client.get("/me", headers={**with_cookie(self.token()), **GOOD})
        self.assertEqual(ok.headers["access-control-allow-credentials"], "true")
        self.assertEqual(ok.headers["access-control-allow-origin"], "http://localhost:3000")
        no = self.client.get("/me", headers={**with_cookie(self.token()), **FOREIGN})
        self.assertNotIn("access-control-allow-origin", no.headers)

    def test_preflight_keeps_the_dev_key_and_allows_patch(self):
        r = self.client.options("/documents", headers={**GOOD, "Access-Control-Request-Method": "PATCH",
                                                       "Access-Control-Request-Headers": "x-dev-key,content-type"})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertIn("x-dev-key", r.headers["access-control-allow-headers"].lower())
        self.assertIn("PATCH", r.headers["access-control-allow-methods"])
        self.assertEqual(r.headers["access-control-allow-credentials"], "true")


class MigrationTest(CookieBase):
    def test_a_stored_token_is_traded_once_for_the_cookie(self):
        token = self.token()
        r = self.client.post("/auth/session", headers={"Authorization": "Bearer " + token})
        self.assertEqual(r.status_code, 200)
        c = cookie_of(r)
        self.assertTrue(c["httponly"] and c["secure"])
        self.assertEqual(c["value"], token)
        self.assertEqual(self.client.get("/me", headers=with_cookie(c["value"])).status_code, 200)

    def test_it_needs_a_valid_bearer_token_not_a_cookie_or_nothing(self):
        for headers in ({}, with_cookie(self.token(), **GOOD), {"Authorization": "Bearer nonsense"}):
            with self.subTest(headers):
                r = self.client.post("/auth/session", headers=headers)
                self.assertEqual(r.status_code, 401)
                self.assertEqual([h for h in r.headers.get_list("set-cookie") if COOKIE in h], [])

    def test_a_pending_account_can_still_move(self):
        pending = self.member("wait@example.org", status="pending")
        self.assertEqual(self.client.post("/auth/session", headers=self.headers(pending)).status_code, 200)
