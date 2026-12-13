"""Sign up with review, the emailed sign-in code, and trusted browsers.

Real tokens, isolated database, stubbed email (each sent message captured).
"""

import json
import os
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from tests.account_helpers import force_status
import APP.rag  # noqa: F401 — import order the app uses
from APP.accounts import account_access as access
from APP import auth, db
from APP.accounts import presence
from APP.main import app, limiter

STRONG = "Velvet-Harbor-73x"
SECRET = "test-only-secret-key-not-for-production"
ADMIN = "citelyapp.tech@gmail.com"
TRUSTED_COOKIE = "citely_trusted_browser"


class Base(unittest.TestCase):
    env: dict = {}

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.sent = []          # (kind, to, extra)
        for p in (patch.object(db, "DB_PATH", Path(tmp.name) / "data" / "rag.db"),
                  patch.dict(os.environ, {"JWT_SECRET_KEY": SECRET, "CITELY_APPROVED_EMAILS": "", "CITELY_ADMIN_EMAILS": ADMIN,
                                          "TURNSTILE_SECRET_KEY": "", "QUOTA_ENABLED": "false", "CITELY_DEMO_RECIPIENT": ADMIN,
                                          "ACS_SENDER_ADDRESS": "noreply@citely.test", "APP_PUBLIC_URL": "https://citelyapp.tech/dev/",
                                          "ACCESS_MODE": "review", "LOGIN_EMAIL_CODE": "on", "ALLOW_BEARER_LOGIN": "false", **self.env}),
                  patch("APP.accounts.access_control._domain_receives_mail", return_value=True),
                  patch("APP.main.otp_email.send_login_code_email", side_effect=lambda to, code: self.sent.append(("login-code", to, code))),
                  patch("APP.main.otp_email.send_signup_link_email", side_effect=lambda to, url: self.sent.append(("signup-link", to, url))),
                  patch("APP.accounts.demo_access.mail.send_new_account_review_email", side_effect=lambda admin, email, method, url, **kw: self.sent.append(("review", admin, (email, method, url)))),
                  patch("APP.accounts.demo_access.mail.send_account_approved_email", side_effect=lambda to: self.sent.append(("approved", to, None))),
                  patch("APP.accounts.demo_access.mail.send_account_declined_email", side_effect=lambda to: self.sent.append(("declined", to, None))),
                  patch("APP.accounts.demo_access.mail.send_message", side_effect=lambda to, subject, *a, **k: self.sent.append(("invite", to, subject)))):
            p.start()
            self.addCleanup(p.stop)
        db.init_db()
        limiter.reset()
        import APP.main as main_module
        main_module.throttle.reset()
        presence.reset()
        # Like the browser, retain Secure cookies and send an allowed Origin.
        # CSRF tests replace this client so missing-Origin cases stay explicit.
        self.client = TestClient(app, base_url="https://testserver", headers={"Origin": "http://localhost:3000"})

    def last(self, kind):
        found = [s for s in self.sent if s[0] == kind]
        return found[-1] if found else None

    def member(self, email="judge@example.org", status="approved", privacy="current"):
        """An account; by default one that has accepted the current privacy policy, as anyone using the workspace has."""
        user_id = db.create_user(email, password_hash=auth.hash_password(STRONG), email_verified=True, status=status)
        if privacy is not None:
            from APP.main import PRIVACY_POLICY_VERSION
            db.record_privacy_policy_acceptance(user_id, PRIVACY_POLICY_VERSION if privacy == "current" else privacy)
        return db.get_user_by_id(user_id)

    def headers(self, user):
        user = db.get_user_by_id(user["id"])
        return {"Authorization": "Bearer " + auth.create_access_token(user["id"], user["token_version"])}

    def login(self, email="judge@example.org", **extra):
        return self.client.post("/auth/login", json={"email": email, "password": STRONG, **extra})

    def enter(self, ticket, code, **extra):
        return self.client.post("/auth/login-code", json={"ticket": ticket, "code": code, **extra})

    def signup_and_verify(self, email, password=STRONG):
        """Signs up the way a person does: asks for a link, opens it, chooses a password (nobody is signed in by
        that), then signs in the normal way. Returns that sign-in's answer."""
        self.client.post("/auth/signup", json={"email": email})
        token = self.last("signup-link")[2].split("#token=", 1)[1]
        done = self.client.post("/auth/signup/complete", json={"token": token, "password": password})
        assert done.status_code == 200, done.text
        return self.client.post("/auth/login", json={"email": email, "password": password})


class ReviewTest(Base):
    def test_anyone_can_sign_up_and_the_account_waits_for_review(self):
        r = self.signup_and_verify("new.person@example.org")
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertEqual((body["status"], body["code_required"]), ("pending", False))
        self.assertIsNone(body["access_token"])
        self.assertTrue(self.client.cookies.get(auth.SESSION_COOKIE))
        self.assertEqual(self.client.get("/me").json()["status"], "pending")
        blocked = self.client.get("/documents")
        self.assertEqual((blocked.status_code, blocked.headers["X-Citely-Account"]), (403, "pending"))
        kind, to, (email, method, url) = self.last("review")
        self.assertEqual((to, email, method), (ADMIN, "new.person@example.org", "email"))
        self.assertEqual(url, "https://admin.citelyapp.tech/#dev/pending")   # straight to Pending review, this environment

    def test_a_pending_account_signs_in_without_a_code(self):
        self.member(status="pending")
        r = self.login().json()
        self.assertEqual((r["status"], r["code_required"]), ("pending", False))
        self.assertIsNone(self.last("login-code"))

    def test_pre_approved_addresses_and_the_admin_start_approved(self):
        db.approve_access("asked.first@example.org")
        with patch.dict(os.environ, {"CITELY_APPROVED_EMAILS": "listed@example.org"}):
            for email in ("asked.first@example.org", "listed@example.org"):
                with self.subTest(email):
                    self.assertEqual(self.signup_and_verify(email).json()["status"], "approved")
        self.assertEqual(access.initial_status(ADMIN), "approved")
        self.assertIsNone(self.last("review"))

    def test_admin_approve_and_decline_send_their_emails(self):
        admin = self.member(ADMIN)
        a, b = self.member("one@gmail.com", "pending"), self.member("two@gmail.com", "pending")
        h = self.headers(admin)
        self.client.post(f"/admin/users/{a['id']}/status", headers=h, json={"action": "approve"})
        self.client.post(f"/admin/users/{b['id']}/status", headers=h, json={"action": "decline"})
        self.assertEqual(self.last("approved")[1], "one@gmail.com")
        self.assertEqual(self.last("declined")[1], "two@gmail.com")
        declined = self.login("two@gmail.com").json()
        self.assertEqual(declined["status"], "declined")
        self.assertEqual(self.client.get("/documents").headers["X-Citely-Account"], "declined")


class SocialSignInTest(Base):
    """Google and GitHub sign-ins need no review (owner, 2026-12-12); email and password sign-ups still do."""

    def social(self, provider, email, provider_user_id="p-1"):
        with patch(f"APP.main.auth.exchange_{provider}_code", return_value={"email": email, "provider_user_id": provider_user_id}):
            return self.client.post(f"/auth/{provider}/callback", json={"code": "c", "redirect_uri": "http://localhost/cb"})

    def test_a_new_google_or_github_account_starts_approved_and_confirms_with_the_code(self):
        for n, provider in enumerate(["google", "github"]):
            with self.subTest(provider):
                email = f"social{n}@example.org"
                r = self.social(provider, email, f"id-{n}")
                self.assertEqual(r.status_code, 200)
                self.assertEqual((r.json()["status"], r.json()["code_required"]), ("approved", True))
                self.assertEqual(db.get_user_by_email(email)["status"], "approved")
                self.assertEqual(self.last("login-code")[1], email)
        self.assertIsNone(self.last("review"))          # nothing for the admin to review

    def test_a_pending_email_account_is_approved_by_a_social_sign_in_to_the_same_inbox(self):
        user = self.member("waiting@example.org", "pending")
        r = self.social("google", "waiting@example.org")
        self.assertEqual((r.json()["status"], r.json()["code_required"]), ("approved", True))
        self.assertEqual(db.get_user_by_id(user["id"])["status"], "approved")
        self.assertTrue(db.is_access_approved("waiting@example.org"))
        [event] = db.list_events(types=["account.approved_by_social_sign_in"], limit=5)
        self.assertEqual((event["email"], json.loads(event["detail"])["method"]), ("waiting@example.org", "google"))
        self.assertEqual(db.list_events(types=["admin.approve"], limit=5), [])   # not recorded as an admin's decision

    def test_declined_suspended_and_member_only_accounts_keep_their_status(self):
        for status, code in (("declined", 200), ("member_only", 200), ("suspended", 403)):
            with self.subTest(status):
                user = self.member(f"{status}@example.org", "pending")
                force_status(user["id"], status)
                self.assertEqual(self.social("github", f"{status}@example.org", status).status_code, code)
                self.assertEqual(db.get_user_by_id(user["id"])["status"], status)

    def test_the_social_move_starts_only_from_pending_and_only_one_of_two_wins(self):
        user = self.member("race@example.org", "pending")
        db.transition_account(user["id"], "approve_by_social_sign_in", actor=user, detail={"method": "google"})
        with self.assertRaises(db.TransitionRefused):
            db.transition_account(user["id"], "approve_by_social_sign_in", actor=user, detail={"method": "github"})
        self.assertEqual(len(db.list_events(types=["account.approved_by_social_sign_in"], limit=5)), 1)

    def test_a_sign_in_that_loses_the_race_follows_the_status_that_won(self):
        user = self.member("lost@example.org", "pending")
        real = db.transition_account

        def admin_declines_first(user_id, action, **kw):
            force_status(user_id, "declined")
            return real(user_id, action, **kw)
        with patch("APP.main.db.transition_account", side_effect=admin_declines_first):
            r = self.social("google", "lost@example.org")
        self.assertEqual((r.status_code, r.json()["status"], r.json()["code_required"]), (200, "declined", False))
        self.assertEqual(db.get_user_by_id(user["id"])["status"], "declined")

    def test_the_admin_cannot_send_the_social_move(self):
        admin, user = self.member(ADMIN), self.member("someone@example.org", "pending")
        r = self.client.post(f"/admin/users/{user['id']}/status", headers=self.headers(admin), json={"action": "approve_by_social_sign_in"})
        self.assertEqual(r.status_code, 422)
        self.assertEqual(db.get_user_by_id(user["id"])["status"], "pending")

    def test_an_email_sign_up_still_waits_for_review(self):
        self.assertEqual(self.signup_and_verify("by.email@example.org").json()["status"], "pending")


class OpenModeTest(Base):
    env = {"ACCESS_MODE": "open", "LOGIN_EMAIL_CODE": "off"}

    def test_open_mode_approves_everyone_and_asks_for_no_code(self):
        r = self.signup_and_verify("judge.one@example.org").json()
        self.assertEqual(r["status"], "approved")
        self.assertIsNone(self.last("review"))
        r = self.login("judge.one@example.org").json()
        self.assertEqual((r["code_required"], r["access_token"]), (False, None))
        self.assertEqual(self.client.get("/me").status_code, 200)


class LoginCodeTest(Base):
    def setUp(self):
        super().setUp()
        self.user = self.member()

    def test_an_approved_account_confirms_with_a_code(self):
        r = self.login().json()
        self.assertEqual((r["code_required"], r["access_token"], r["sent_to"]), (True, None, "j••••@example.org"))
        code = self.last("login-code")[2]
        done = self.enter(r["ticket"], code)
        self.assertEqual(done.status_code, 200)
        self.assertIsNone(done.json()["access_token"])
        self.assertEqual(self.client.get("/me").status_code, 200)
        self.assertEqual(self.enter(r["ticket"], code).status_code, 400)    # a code works once

    def test_five_wrong_codes_end_the_attempt(self):
        r = self.login().json()
        right = self.last("login-code")[2]
        wrong = "000000" if right != "000000" else "111111"
        for _ in range(4):
            self.assertIn("isn't right", self.enter(r["ticket"], wrong).json()["detail"])
        self.assertIn("Too many wrong codes", self.enter(r["ticket"], wrong).json()["detail"])
        self.assertEqual(self.enter(r["ticket"], right).status_code, 400)

    def test_a_forged_or_expired_ticket_is_refused(self):
        self.assertEqual(self.enter("not-a-real-ticket-at-all", "123456").status_code, 400)

    def test_resend_waits_a_minute_and_replaces_the_code(self):
        r = self.login().json()
        first = self.last("login-code")[2]
        self.assertEqual(self.client.post("/auth/login-code/resend", json={"ticket": r["ticket"]}).status_code, 429)
        import APP.main as main_module
        main_module.throttle.reset()
        again = self.client.post("/auth/login-code/resend", json={"ticket": r["ticket"]}).json()
        second = self.last("login-code")[2]
        if first != second:
            self.assertEqual(self.enter(again["ticket"], first).status_code, 400)
        self.assertEqual(self.enter(again["ticket"], second).status_code, 200)

    def test_a_trusted_browser_skips_the_code_for_this_account_only(self):
        r = self.login().json()
        done = self.enter(r["ticket"], self.last("login-code")[2], trust_browser=True, browser_label="Chrome on Mac").json()
        self.assertIsNone(done["trusted_browser"])
        self.assertTrue(self.client.cookies.get(TRUSTED_COOKIE))
        self.sent.clear()
        again = self.login().json()
        self.assertEqual((again["code_required"], again["access_token"]), (False, None))
        self.assertEqual(self.client.get("/me").status_code, 200)
        self.assertIsNone(self.last("login-code"))
        self.member("other@example.org")
        self.assertTrue(self.login("other@example.org").json()["code_required"])
        listed = self.client.get("/me/trusted-browsers", headers=self.headers(self.user)).json()["items"]
        self.assertEqual((len(listed), listed[0]["label"]), (1, "Chrome on Mac"))
        self.assertNotIn("token_hash", listed[0])

    def test_an_expired_trust_needs_the_code_again(self):
        r = self.login().json()
        self.enter(r["ticket"], self.last("login-code")[2], trust_browser=True)
        with db._connect() as conn:
            conn.execute("UPDATE trusted_browsers SET expires_at = '2000-01-01T00:00:00+00:00'")
        self.assertTrue(self.login().json()["code_required"])

    def _legacy_credential(self):
        """A trust credential as an old browser still holds it (in script-readable storage), not as a cookie."""
        r = self.login().json()
        self.enter(r["ticket"], self.last("login-code")[2], trust_browser=True)
        token = self.client.cookies.get(TRUSTED_COOKIE)
        self.client.cookies.clear()
        self.sent.clear()
        return token

    def _legacy_events(self):
        return [e for e in db.list_events(limit=200) if e["type"] == "auth.legacy_trust_used"]

    def test_the_legacy_body_credential_is_accepted_before_the_sunset_and_logged(self):
        token = self._legacy_credential()
        with patch.object(access, "today", return_value=date(2027, 1, 30)):
            again = self.login(trusted_browser=token).json()
        self.assertEqual((again["code_required"], again["status"]), (False, "approved"))
        self.assertIsNone(self.last("login-code"))
        events = self._legacy_events()
        self.assertEqual(len(events), 1)
        blob = " ".join(str(v) for v in dict(events[0]).values())
        self.assertNotIn(token, blob)
        self.assertNotIn("judge@example.org", blob)       # no personal data in the count

    def test_the_legacy_body_credential_is_ignored_after_the_sunset(self):
        token = self._legacy_credential()
        with patch.object(access, "today", return_value=date(2027, 2, 1)):
            again = self.login(trusted_browser=token).json()
        self.assertTrue(again["code_required"])
        self.assertIsNotNone(self.last("login-code"))
        self.assertEqual(self._legacy_events(), [])

    def test_the_cookie_still_works_after_the_sunset_and_is_not_counted_as_legacy(self):
        r = self.login().json()
        self.enter(r["ticket"], self.last("login-code")[2], trust_browser=True)
        self.sent.clear()
        with patch.object(access, "today", return_value=date(2030, 1, 1)):
            again = self.login().json()
        self.assertFalse(again["code_required"])
        self.assertEqual(self._legacy_events(), [])

    def test_the_sunset_date_defaults_to_31_january_2027_and_can_be_set(self):
        self.assertEqual(access.legacy_trust_sunset(), date(2027, 1, 31))
        with patch.dict(os.environ, {"LEGACY_TRUST_SUNSET": "2026-12-31"}):
            self.assertEqual(access.legacy_trust_sunset(), date(2026, 12, 31))
        with patch.dict(os.environ, {"LEGACY_TRUST_SUNSET": "garbage"}):
            self.assertEqual(access.legacy_trust_sunset(), date(2027, 1, 31))

    def test_trust_is_forgotten_on_reset_suspend_and_sign_out_everywhere(self):
        def trust():
            r = self.login().json()
            return self.enter(r["ticket"], self.last("login-code")[2], trust_browser=True).json()
        # sign out everywhere: old sessions stop, trust is forgotten
        trust()
        session = self.client.cookies.get(auth.SESSION_COOKIE)
        self.assertTrue(session)
        r = self.client.post("/me/sign-out-everywhere")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self.client.get("/me", headers={"Cookie": f"{auth.SESSION_COOKIE}={session}"}).status_code, 401)
        self.assertIsNone(self.client.cookies.get(TRUSTED_COOKIE))
        self.assertTrue(self.login().json()["code_required"])
        # suspension
        trust()
        force_status(self.user["id"], "suspended")
        admin = self.member(ADMIN)
        self.client.post(f"/admin/users/{self.user['id']}/status", headers=self.headers(admin), json={"action": "unsuspend"})
        force_status(self.user["id"], "approved")
        trust()
        self.client.post(f"/admin/users/{self.user['id']}/status", headers=self.headers(admin), json={"action": "suspend"})
        self.assertEqual(db.list_trusted_browsers(self.user["id"]), [])
        self.client.post(f"/admin/users/{self.user['id']}/status", headers=self.headers(admin), json={"action": "unsuspend"})
        self.assertTrue(self.login().json()["code_required"])
        # password reset
        trust()
        token = auth.generate_reset_token()
        db.create_password_reset_token(self.user["id"], auth.hash_reset_token(token))
        self.assertTrue(db.reset_password_with_token(self.user["id"], auth.hash_reset_token(token), auth.hash_password("New-Harbor-Lane-84")))
        self.assertEqual(db.list_trusted_browsers(self.user["id"]), [])

    def test_admin_can_revoke_trusted_browsers(self):
        r = self.login().json()
        self.enter(r["ticket"], self.last("login-code")[2], trust_browser=True)
        admin = self.member(ADMIN)
        detail = self.client.get(f"/admin/users/{self.user['id']}", headers=self.headers(admin)).json()
        self.assertEqual(len(detail["trusted_browsers"]), 1)
        self.assertEqual(self.client.post(f"/admin/users/{self.user['id']}/revoke-browsers", headers=self.headers(admin)).json()["removed"], 1)

    def test_social_sign_in_asks_for_the_code_too_unless_trusted(self):
        db.link_identity(self.user["id"], "google", "g-1")
        with patch("APP.main.auth.exchange_google_code", return_value={"email": "judge@example.org", "provider_user_id": "g-1"}):
            r = self.client.post("/auth/google/callback", json={"code": "c", "redirect_uri": "http://localhost/cb"}).json()
            self.assertTrue(r["code_required"])
            self.enter(r["ticket"], self.last("login-code")[2], trust_browser=True)
            again = self.client.post("/auth/google/callback", json={"code": "c", "redirect_uri": "http://localhost/cb"}).json()
        self.assertEqual((again["code_required"], again["access_token"]), (False, None))
        self.assertEqual(self.client.get("/me").status_code, 200)

    def test_suspended_accounts_get_no_code_and_no_token(self):
        force_status(self.user["id"], "suspended")
        r = self.login()
        self.assertEqual(r.status_code, 403)
        self.assertIsNone(self.last("login-code"))

    def test_with_codes_off_sign_in_is_direct(self):
        with patch.dict(os.environ, {"LOGIN_EMAIL_CODE": "off"}):
            r = self.login().json()
        self.assertEqual((r["code_required"], r["access_token"]), (False, None))
        self.assertEqual(self.client.get("/me").status_code, 200)


class EmailTemplatesTest(unittest.TestCase):
    def test_new_emails_use_the_citely_layout_and_say_the_right_thing(self):
        from APP.auth import email_templates as t
        cases = {
            "login": (t.login_code_html("482913"), "482913", "Confirm it"),
            "review": (t.new_account_html(email="a@b.com", method="Google", review_url="https://admin.citelyapp.tech/#prod/pending"), "Review in admin", "a@b.com"),
            "approved": (t.account_approved_html(email="a@b.com"), "You're in.", "Sign in to Citely"),
            "declined": (t.account_declined_html(email="a@b.com"), "Thank you for your interest.", "Try the demo"),
        }
        for name, (html, *needles) in cases.items():
            with self.subTest(name):
                for needle in needles:
                    self.assertIn(needle.replace("'", "&#x27;") if "'" in needle and needle not in html else needle, html)
                self.assertIn("Dwarka, New Delhi, India", html)               # the shared footer
                self.assertIn("#E52B15", html)                                # Citely red


if __name__ == "__main__":
    unittest.main()
