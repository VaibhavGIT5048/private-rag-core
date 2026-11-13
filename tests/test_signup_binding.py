"""Fixes from the phase 1 security review.

- A code only completes the sign-up of the browser that asked for it (its
  signup_id): nobody else can set that account's password, and nobody else
  can spend its guesses.
- Work that depends on whether an account exists (sign-up, resend, reset)
  runs after the response, so every answer takes the same time.
- Sign-in codes have their own email budget, so anonymous mail to an address
  can never stop its owner signing in; the OAuth-only notice goes at most once
  a day per address.
- The password lockout is kept per address, so an unknown address locks
  exactly like a real one.
- Caps are taken all or none; the background sender is drained on shutdown.
"""

import os
from unittest.mock import patch

from fastapi.testclient import TestClient
from limits import parse
from starlette.background import BackgroundTasks

import APP.main as main_module
from APP import db
from APP.auth import email as mail
from APP.ops import throttle
from tests.test_review_signin import STRONG, Base

ADDRESS = "new.person@example.org"
VICTIM, ATTACKER = "victim-browser-0123456789abcdef", "attacker-browser-0123456789abcdef"


class BindingBase(Base):
    def signup(self, sid, password=STRONG, email=ADDRESS):
        return self.client.post("/auth/signup", json={"email": email, "password": password, "signup_id": sid})

    def verify(self, sid, code, email=ADDRESS):
        return self.client.post("/auth/verify-otp", json={"email": email, "code": code, "signup_id": sid})

    def resend(self, sid, email=ADDRESS):
        return self.client.post("/auth/resend-otp", json={"email": email, "signup_id": sid})

    def code(self):
        return self.last("signup-code")[2]

    def codes_sent(self):
        return len([s for s in self.sent if s[0] == "signup-code"])

    def past_the_cooldowns(self):
        throttle.reset()
        main_module.limiter.reset()


class SignupBindingTest(BindingBase):
    def test_a_stranger_cannot_set_the_password_of_someone_elses_sign_up(self):
        self.signup(VICTIM, "Velvet-Harbor-73x")
        self.past_the_cooldowns()
        self.signup(ATTACKER, "Other-Pasture-58q")              # a new code goes to the victim's inbox
        self.assertEqual(self.verify(VICTIM, self.code()).status_code, 400)
        self.assertIsNone(db.get_user_by_email(ADDRESS))
        self.past_the_cooldowns()
        self.signup(VICTIM, "Velvet-Harbor-73x")               # the victim simply signs up again
        self.assertEqual(self.verify(VICTIM, self.code()).status_code, 200)
        main_module.limiter.reset()
        ok = self.client.post("/auth/login", json={"email": ADDRESS, "password": "Velvet-Harbor-73x"})
        bad = self.client.post("/auth/login", json={"email": ADDRESS, "password": "Other-Pasture-58q"})
        self.assertEqual((ok.status_code, bad.status_code), (200, 401))

    def test_a_stranger_cannot_spend_the_guesses_of_someone_elses_code(self):
        self.signup(VICTIM)
        for _ in range(12):
            main_module.limiter.reset()
            self.verify(ATTACKER, "000000")
        self.assertEqual(self.verify(VICTIM, self.code()).status_code, 200)

    def test_a_resend_needs_the_same_browser(self):
        self.signup(VICTIM)
        self.past_the_cooldowns()
        sent = self.codes_sent()
        self.resend(ATTACKER)
        self.assertEqual(self.codes_sent(), sent)
        self.resend(VICTIM)
        self.assertEqual(self.codes_sent(), sent + 1)

    def test_signup_id_is_required_and_shaped(self):
        for sid in (None, "short", "has spaces in it 0123456789"):
            body = {"email": ADDRESS, "password": STRONG, **({"signup_id": sid} if sid else {})}
            with self.subTest(sid):
                self.assertEqual(self.client.post("/auth/signup", json=body).status_code, 422)


class ExistenceWorkRunsAfterTheResponseTest(BindingBase):
    def _background_work(self, call):
        added = []
        real = BackgroundTasks.add_task
        with patch.object(BackgroundTasks, "add_task", autospec=True,
                          side_effect=lambda tasks, fn, *a, **k: (added.append(fn.__name__), real(tasks, fn, *a, **k))[1]):
            response = call()
        return response, added

    def test_signup_resend_and_reset_do_their_account_dependent_work_after_answering(self):
        r, added = self._background_work(lambda: self.signup(VICTIM))
        self.assertEqual(r.status_code, 201)
        self.assertIn("_signup_work", added)
        self.past_the_cooldowns()
        r, added = self._background_work(lambda: self.resend(VICTIM))
        self.assertIn("_resend_work", added)
        r, added = self._background_work(lambda: self.client.post("/auth/request-password-reset", json={"email": "a@gmail.com"}))
        self.assertIn("_reset_work", added)


class OauthNoticeOncePerDayTest(Base):
    def test_the_use_your_provider_notice_goes_once_a_day(self):
        db.create_user("oauth.only@gmail.com", email_verified=True)
        sent = []
        with patch("APP.main.otp_email.send_oauth_only_reset_notice", side_effect=lambda to: sent.append(to)):
            for _ in range(3):
                # Releases only the 60 s cooldown; the once-a-day budget is what is under test.
                throttle.give_back(main_module._RESET_COOLDOWN, "reset", throttle.private("oauthonly@gmail.com"))
                self.client.post("/auth/request-password-reset", json={"email": "oauth.only@gmail.com"})
        self.assertEqual(sent, ["oauth.only@gmail.com"])


class LockoutPerAddressTest(Base):
    """Each request comes from a different visitor address, like an attacker spreading out to
    stay under the per-IP limit (and so the shared limits store is never reset between attempts)."""

    def setUp(self):
        super().setUp()
        self._n = 0

    def _login(self, email, password="Wrong-Password-99"):
        self._n += 1
        visitor = TestClient(main_module.app, client=(f"203.0.113.{self._n}", 50000))
        return visitor.post("/auth/login", json={"email": email, "password": password})

    def _five_wrong(self, email):
        for _ in range(5):
            self._login(email)

    def test_an_unknown_address_locks_exactly_like_a_real_account(self):
        self.member("existing@example.org")
        self._five_wrong("existing@example.org")
        self._five_wrong("nobody.here@example.org")
        real, fake = self._login("existing@example.org"), self._login("nobody.here@example.org")
        self.assertEqual((real.status_code, fake.status_code), (423, 423))
        self.assertEqual(real.json()["detail"], fake.json()["detail"])

    def test_the_right_password_clears_the_count(self):
        self.member()
        for _ in range(4):
            self._login("judge@example.org")
        self.assertEqual(self._login("judge@example.org", STRONG).status_code, 200)
        for _ in range(4):
            self._login("judge@example.org")
        self.assertEqual(self._login("judge@example.org", STRONG).status_code, 200)


class DrainOnShutdownTest(Base):
    def test_the_background_sender_is_drained_when_the_app_stops(self):
        from fastapi.testclient import TestClient
        with patch.object(main_module.otp_email, "drain") as drained:
            with patch.dict("os.environ", {"CITELY_ENV": "local"}), TestClient(main_module.app):
                pass
        drained.assert_called()
