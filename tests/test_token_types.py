"""A sign-in ticket and a session token are different credentials.

The ticket is what the browser holds between "password right" and "emailed
code right". It must never work as a session, or the emailed code is not a
second factor at all. The reverse must not work either.
"""

from datetime import datetime, timedelta, timezone

import jwt
from starlette.requests import Request

import APP.main as main_module
from tests.test_review_signin import ADMIN, SECRET, Base


def _bearer(token: str) -> dict:
    return {"Authorization": "Bearer " + token}


def _hand_made(claims: dict, key: str = SECRET) -> str:
    now = datetime.now(timezone.utc)
    return jwt.encode({"iat": now, "exp": now + timedelta(minutes=10), **claims}, key, algorithm="HS256")


class TicketIsNotASessionTest(Base):
    def test_a_login_ticket_does_not_open_the_api(self):
        self.member()
        ticket = self.login().json()["ticket"]
        self.assertTrue(ticket)
        for path in ("/me", "/documents", "/me/usage"):
            with self.subTest(path):
                self.assertEqual(self.client.get(path, headers=_bearer(ticket)).status_code, 401)

    def test_an_admin_login_ticket_does_not_open_the_admin_console(self):
        self.member(ADMIN)
        ticket = self.login(ADMIN).json()["ticket"]
        self.assertTrue(ticket)
        self.assertEqual(self.client.get("/admin/overview", headers=_bearer(ticket)).status_code, 401)

    def test_the_session_after_the_code_still_works(self):
        self.member()
        ticket = self.login().json()["ticket"]
        done = self.enter(ticket, self.last("login-code")[2])
        self.assertEqual(done.status_code, 200)
        self.assertIsNone(done.json()["access_token"])
        self.assertEqual(self.client.get("/me").status_code, 200)

    def test_a_ticket_is_not_counted_as_the_user_for_rate_limits(self):
        user = self.member()
        ticket = self.login().json()["ticket"]
        request = Request({"type": "http", "headers": [(b"authorization", b"Bearer " + ticket.encode())],
                           "client": ("203.0.113.9", 4000)})
        self.assertNotEqual(main_module._rate_limit_key(request), user["id"])


class SessionIsNotATicketTest(Base):
    def test_a_session_token_cannot_be_entered_as_a_ticket(self):
        user = self.member()
        r = self.enter(self.headers(user)["Authorization"].removeprefix("Bearer "), "123456")
        self.assertEqual(r.status_code, 400)

    def test_an_old_style_ticket_signed_with_the_session_key_is_refused_everywhere(self):
        user = self.member()
        old = _hand_made({"purpose": "citely-login-code", "sub": user["id"], "cid": "x"})
        self.assertEqual(self.enter(old, "123456").status_code, 400)
        self.assertEqual(self.client.get("/me", headers=_bearer(old)).status_code, 401)


class SessionClaimsAreRequiredTest(Base):
    def test_a_token_without_a_session_type_is_refused(self):
        user = self.member()
        untyped = _hand_made({"sub": user["id"], "tv": user["token_version"]})
        self.assertEqual(self.client.get("/me", headers=_bearer(untyped)).status_code, 401)

    def test_a_session_without_a_token_version_is_refused(self):
        user = self.member()
        no_tv = _hand_made({"sub": user["id"], "typ": "session"})
        self.assertEqual(self.client.get("/me", headers=_bearer(no_tv)).status_code, 401)

    def test_a_session_without_an_expiry_is_refused(self):
        user = self.member()
        forever = jwt.encode({"sub": user["id"], "typ": "session", "tv": user["token_version"],
                              "iat": datetime.now(timezone.utc)}, SECRET, algorithm="HS256")
        self.assertEqual(self.client.get("/me", headers=_bearer(forever)).status_code, 401)
