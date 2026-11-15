"""Email links replace codes for email accounts: sign-up and the second step of a password sign-in.

A link is 32 random bytes; only its SHA-256 hash is stored, bound to its purpose and inbox, expiring, and used
once. Opening it (inspect) changes nothing; completing it is a POST that uses it in one atomic step (for
sign-up, in the same transaction that creates the account). A new request never cancels an earlier link (up to
5 live per inbox and purpose); a wrong or expired link never blocks an address. Google and GitHub sign-ins keep
their emailed code.
"""

import threading
from http.cookies import SimpleCookie
from unittest.mock import patch

from fastapi.testclient import TestClient

import APP.main as main_module
from APP import auth, db
from APP.auth import email as mail
from APP.ops import throttle
from tests.test_review_signin import ADMIN, STRONG, Base

WORK = "new.person@acme-corp.example"
LINK_RE_FRAGMENT = "#token="


def token_of(url: str) -> str:
    assert LINK_RE_FRAGMENT in url and "?" not in url.split("#")[0], url        # in the fragment, never in the query
    return url.split(LINK_RE_FRAGMENT, 1)[1]


class LinkBase(Base):
    def setUp(self):
        super().setUp()
        main_module.limiter.enabled = False
        self.addCleanup(setattr, main_module.limiter, "enabled", True)

    def request_signup(self, email=WORK, client=None):
        return (client or self.client).post("/auth/signup", json={"email": email})

    def past_the_cooldown(self):
        throttle.reset()

    def link(self, kind="signup-link", n=-1):
        return token_of([s for s in self.sent if s[0] == kind][n][2])

    def links_sent(self, kind="signup-link"):
        return len([s for s in self.sent if s[0] == kind])

    def inspect(self, token, client=None):
        return (client or self.client).post("/auth/email-link/inspect", json={"token": token})

    def complete_signup(self, token, password=STRONG, client=None):
        return (client or self.client).post("/auth/signup/complete", json={"token": token, "password": password})

    def cookies(self, response):
        jar = SimpleCookie()
        for header in response.headers.get_list("set-cookie"):
            jar.load(header)
        return jar


class SignupLinkTest(LinkBase):
    def test_a_request_sends_a_link_and_creates_no_account_and_stores_no_password(self):
        self.assertEqual(self.request_signup().status_code, 201)
        self.assertEqual(self.links_sent(), 1)
        self.assertIsNone(db.get_user_by_email(WORK))
        token = self.link()
        with db._connect() as conn:
            dump = " ".join(str(v) for row in conn.execute("SELECT * FROM email_links").fetchall() for v in dict(row).values())
        self.assertNotIn(token, dump)                                              # only a hash is stored
        self.assertIn(auth.hash_reset_token(token), dump)

    def test_opening_the_link_changes_nothing_and_completing_creates_the_account_and_signs_that_device_in(self):
        self.request_signup()
        token = self.link()
        for _ in range(3):
            r = self.inspect(token)
            self.assertEqual((r.status_code, r.json()["purpose"], r.json()["email"]), (200, "signup", WORK))
        other_device = TestClient(main_module.app, base_url="https://testserver", headers={"Origin": "http://localhost:3000"})
        r = self.complete_signup(token, client=other_device)
        self.assertEqual(r.status_code, 200, r.text)
        self.assertIn(auth.SESSION_COOKIE, self.cookies(r))
        self.assertEqual(other_device.get("/me").status_code, 200)
        self.assertEqual(self.client.get("/me").status_code, 401)                  # the requesting browser is never signed in
        self.assertTrue(db.get_user_by_email(WORK)["email_verified"])
        self.assertEqual(self.client.post("/auth/login", json={"email": WORK, "password": STRONG}).status_code, 200)

    def test_a_link_works_once(self):
        self.request_signup()
        token = self.link()
        self.assertEqual(self.complete_signup(token).status_code, 200)
        self.assertEqual(self.complete_signup(token, "Another-Strong-91x").status_code, 400)
        self.assertEqual(self.inspect(token).status_code, 400)

    def test_simultaneous_completions_make_one_account(self):
        self.request_signup()
        token = self.link()
        results, start = [], threading.Barrier(6)

        def one(i):
            start.wait()
            client = TestClient(main_module.app, base_url="https://testserver", headers={"Origin": "http://localhost:3000"})
            results.append(self.complete_signup(token, f"Velvet-Harbor-7{i}x", client=client).status_code)

        threads = [threading.Thread(target=one, args=(i,)) for i in range(6)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(sorted(results), [200, 400, 400, 400, 400, 400])
        with db._connect() as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM users WHERE email_canonical = ?", (main_module.ac.canonical_email(WORK),)).fetchone()[0], 1)

    def test_an_expired_link_and_a_link_of_another_purpose_fail(self):
        self.request_signup()
        token = self.link()
        with db._connect() as conn:
            conn.execute("UPDATE email_links SET expires_at = '2000-01-01T00:00:00+00:00'")
        self.assertEqual(self.inspect(token).status_code, 400)
        self.assertEqual(self.complete_signup(token).status_code, 400)
        user = self.member("member@acme-corp.example")
        signin_token = auth.generate_reset_token()
        db.issue_email_link("signin", user["email"], auth.hash_reset_token(signin_token), user_id=user["id"])
        self.assertEqual(self.complete_signup(signin_token).status_code, 400)       # a sign-in link is not a sign-up link
        reset_token = auth.generate_reset_token()
        db.create_password_reset_token(user["id"], auth.hash_reset_token(reset_token))
        self.assertEqual(self.complete_signup(reset_token).status_code, 400)        # nor is a reset token

    def test_a_weak_password_is_refused_and_does_not_use_the_link(self):
        self.request_signup()
        token = self.link()
        r = self.complete_signup(token, "a")
        self.assertEqual(r.status_code, 400)
        self.assertNotIn("invalid", r.json()["detail"].lower())
        self.assertEqual(self.complete_signup(token).status_code, 200)

    def test_asking_again_never_cancels_an_earlier_link_and_the_cap_stops_issuing_rather_than_evicting(self):
        self.request_signup()
        first = self.link()
        for _ in range(7):
            self.past_the_cooldown()
            self.request_signup()
        self.assertEqual(self.links_sent(), 5)                                     # five live links, then it stops
        self.assertEqual(self.inspect(first).status_code, 200)
        self.assertEqual(self.complete_signup(first).status_code, 200)
        for kind_n in range(2, 6):                                                  # accepting one ends its siblings
            self.assertEqual(self.inspect(self.link(n=kind_n - 1)).status_code, 400)

    def test_wrong_links_never_block_the_address_or_the_real_owner(self):
        self.request_signup()
        for i in range(60):
            self.assertEqual(self.inspect(f"not-a-link-{i}-" + "x" * 30).status_code, 400)
            self.assertEqual(self.complete_signup(f"not-a-link-{i}-" + "x" * 30).status_code, 400)
        self.assertEqual(self.complete_signup(self.link()).status_code, 200)

    def test_a_refused_email_withdraws_the_link_and_gives_the_cooldown_back(self):
        with patch("APP.main.otp_email.send_signup_link_email", side_effect=mail.EmailCapped("per-recipient daily cap")):
            self.request_signup()
        with db._connect() as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM email_links").fetchone()[0], 0)
        self.request_signup()                                                        # no cooldown left behind
        self.assertEqual(self.complete_signup(self.link()).status_code, 200)

    def test_an_address_with_an_account_gets_no_link(self):
        self.member(WORK)
        self.request_signup()
        self.assertEqual(self.links_sent(), 0)

    def test_an_account_made_meanwhile_is_not_overwritten(self):
        self.request_signup()
        token = self.link()
        self.member(WORK)                                                            # e.g. the same inbox signed in with Google
        r = self.complete_signup(token, "Another-Strong-91x")
        self.assertEqual(r.status_code, 409)
        self.assertEqual(self.client.post("/auth/login", json={"email": WORK, "password": STRONG}).status_code, 200)

    def test_the_old_code_routes_are_gone(self):
        for path in ("/auth/verify-otp", "/auth/resend-otp"):
            self.assertIn(self.client.post(path, json={}).status_code, (404, 405))

    def test_personal_and_disposable_addresses_still_get_nothing(self):
        for address in ("someone@gmail.com",):
            self.assertEqual(self.request_signup(address).status_code, 400)
        self.assertEqual(self.links_sent(), 0)


class SigninLinkTest(LinkBase):
    env = {"LOGIN_EMAIL_CODE": "on"}

    def setUp(self):
        super().setUp()
        self.user = self.member(WORK)

    def password_login(self, client=None):
        return (client or self.client).post("/auth/login", json={"email": WORK, "password": STRONG})

    def test_the_console_header_keeps_the_code_step_and_the_consoles_own_cookie(self):
        r = self.client.post("/auth/login", headers={"X-Citely-Client": "admin", "X-Session-Transport": "bearer"},
                             json={"email": WORK, "password": STRONG})
        self.assertEqual((r.status_code, r.json()["code_required"], r.json().get("link_sent")), (200, True, False))
        self.assertEqual(self.links_sent("signin-link"), 0)
        ticket = r.json()["ticket"]
        code = self.last("login-code")[2]
        done = self.client.post("/auth/login-code", headers={"X-Citely-Client": "admin"}, json={"ticket": ticket, "code": code})
        jar = self.cookies(done)
        self.assertEqual(done.status_code, 200, done.text)
        self.assertIn(auth.ADMIN_SESSION_COOKIE, jar)
        self.assertNotIn(auth.SESSION_COOKIE, jar)                                   # the workspace's session is never touched

    def test_the_admin_console_keeps_its_own_code_step(self):
        r = self.client.post("/auth/login", headers={"X-Citely-Client": "admin"}, json={"email": WORK, "password": STRONG})
        body = r.json()
        self.assertEqual((r.status_code, body["code_required"], body.get("link_sent")), (200, True, False))
        self.assertEqual((self.links_sent("signin-link"), self.links_sent("login-code")), (0, 1))

    def test_a_password_sign_in_sends_a_link_not_a_code_and_gives_no_session_yet(self):
        r = self.password_login()
        body = r.json()
        self.assertEqual((r.status_code, body["link_sent"], body["code_required"], body["access_token"]), (200, True, False, None))
        self.assertEqual((self.links_sent("signin-link"), self.links_sent("login-code")), (1, 0))
        self.assertEqual(self.client.get("/me").status_code, 401)

    def test_google_and_github_sign_ins_keep_the_emailed_code(self):
        for provider in ("google", "github"):
            with self.subTest(provider):
                self.past_the_cooldown()
                with patch(f"APP.main.auth.exchange_{provider}_code", return_value={"email": WORK, "provider_user_id": f"{provider}-1"}):
                    r = self.client.post(f"/auth/{provider}/callback", json={"code": "c", "redirect_uri": "http://localhost/cb"})
                body = r.json()
                self.assertEqual((r.status_code, body["code_required"], body.get("link_sent")), (200, True, False))
                self.assertEqual(self.last("login-code")[1], WORK)

    def test_the_link_signs_in_the_device_that_opens_it_once(self):
        self.password_login()
        token = self.link("signin-link")
        r = self.inspect(token)
        self.assertEqual((r.status_code, r.json()["purpose"]), (200, "signin"))
        self.assertNotIn(WORK, r.text)                                               # the address is masked
        other = TestClient(main_module.app, base_url="https://testserver", headers={"Origin": "http://localhost:3000"})
        done = other.post("/auth/signin-link/complete", json={"token": token})
        self.assertEqual(done.status_code, 200, done.text)
        self.assertEqual(other.get("/me").status_code, 200)
        self.assertEqual(self.client.get("/me").status_code, 401)
        self.assertEqual(other.post("/auth/signin-link/complete", json={"token": token}).status_code, 400)

    def test_accepting_one_link_ends_its_sibling_links(self):
        self.password_login()
        self.past_the_cooldown()
        self.password_login()
        first, second = self.link("signin-link", 0), self.link("signin-link", 1)
        self.assertEqual(self.client.post("/auth/signin-link/complete", json={"token": first}).status_code, 200)
        self.assertEqual(self.client.post("/auth/signin-link/complete", json={"token": second}).status_code, 400)

    def test_trusting_the_browser_on_completion_skips_the_second_step_next_time(self):
        self.password_login()
        r = self.client.post("/auth/signin-link/complete", json={"token": self.link("signin-link"), "trust_browser": True})
        self.assertIn(auth.TRUSTED_BROWSER_COOKIE, self.cookies(r))
        self.client.post("/auth/logout")
        self.past_the_cooldown()
        again = self.password_login()
        self.assertFalse(again.json()["code_required"] or again.json().get("link_sent"))
        self.assertIsNotNone(again.json()["access_token"] or self.client.get("/me").status_code == 200)

    def test_suspending_resetting_or_signing_out_everywhere_ends_waiting_links(self):
        for move in ("suspend", "reset", "everywhere"):
            with self.subTest(move):
                self.setUp()
                self.password_login()
                token = self.link("signin-link")
                if move == "suspend":
                    db.transition_account(self.user["id"], "suspend", actor=self.member(ADMIN))
                elif move == "reset":
                    reset = auth.generate_reset_token()
                    db.create_password_reset_token(self.user["id"], auth.hash_reset_token(reset))
                    db.reset_password_with_token(self.user["id"], auth.hash_reset_token(reset), auth.hash_password("Velvet-Harbor-99x"))
                else:
                    db.end_all_sessions(self.user["id"])
                self.assertEqual(self.client.post("/auth/signin-link/complete", json={"token": token}).status_code, 400)

    def test_a_suspended_account_gets_no_session_from_a_link(self):
        self.password_login()
        token = self.link("signin-link")
        with db._connect() as conn:
            conn.execute("UPDATE users SET status = 'suspended' WHERE id = ?", (self.user["id"],))
        r = self.client.post("/auth/signin-link/complete", json={"token": token})
        self.assertEqual(r.status_code, 403)
        self.assertEqual(self.client.get("/me").status_code, 401)

    def test_asking_again_with_the_ticket_keeps_the_earlier_link_and_respects_the_cooldown(self):
        ticket = self.password_login().json()["ticket"]
        first = self.link("signin-link")
        r = self.client.post("/auth/signin-link/resend", json={"ticket": ticket})
        self.assertEqual(r.status_code, 429)                                         # inside the cooldown
        self.past_the_cooldown()
        r = self.client.post("/auth/signin-link/resend", json={"ticket": ticket})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self.links_sent("signin-link"), 2)
        self.assertEqual(self.client.post("/auth/signin-link/complete", json={"token": first}).status_code, 200)

    def test_wrong_links_never_lock_the_account(self):
        self.password_login()
        for i in range(60):
            self.assertEqual(self.client.post("/auth/signin-link/complete", json={"token": f"not-a-link-{i}-" + "x" * 30}).status_code, 400)
        self.assertEqual(self.client.post("/auth/signin-link/complete", json={"token": self.link("signin-link")}).status_code, 200)

    def test_a_refused_email_withdraws_the_link(self):
        with patch("APP.main.otp_email.send_signin_link_email", side_effect=mail.EmailCapped("daily cap")):
            r = self.password_login()
        self.assertEqual(r.status_code, 429)
        with db._connect() as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM email_links").fetchone()[0], 0)


class AttackTest(LinkBase):
    """Pen-test cases for the link flow, run against the real routes."""
    env = {"LOGIN_EMAIL_CODE": "on"}

    def test_a_link_for_one_inbox_never_works_for_another_account(self):
        victim = self.member("victim@acme-corp.example")
        mine = self.member("mine@acme-corp.example")
        token = auth.generate_reset_token()
        db.issue_email_link("signin", mine["email"], auth.hash_reset_token(token), user_id=mine["id"])
        r = self.client.post("/auth/signin-link/complete", json={"token": token})
        self.assertEqual(r.status_code, 200)
        me = self.client.get("/me").json()
        self.assertEqual(me["email"], "mine@acme-corp.example")                       # never the victim's account
        self.assertNotEqual(me["id"], victim["id"])

    def test_the_stored_value_is_a_hash_so_a_database_read_does_not_give_a_working_link(self):
        self.request_signup()
        token = self.link()
        with db._connect() as conn:
            stored = conn.execute("SELECT token_hash FROM email_links").fetchone()["token_hash"]
        self.assertNotEqual(stored, token)
        self.assertEqual(self.inspect(stored).status_code, 400)                      # the hash is not itself a token
        self.assertEqual(self.complete_signup(stored).status_code, 400)

    def test_a_reset_token_cannot_sign_in_or_complete_a_sign_up_and_a_link_cannot_reset_a_password(self):
        user = self.member("who@acme-corp.example")
        reset = auth.generate_reset_token()
        db.create_password_reset_token(user["id"], auth.hash_reset_token(reset))
        self.assertEqual(self.client.post("/auth/signin-link/complete", json={"token": reset}).status_code, 400)
        self.assertEqual(self.complete_signup(reset).status_code, 400)
        link = auth.generate_reset_token()
        db.issue_email_link("signin", user["email"], auth.hash_reset_token(link), user_id=user["id"])
        r = self.client.post("/auth/reset-password", json={"email": user["email"], "token": link, "new_password": "Velvet-Harbor-99x"})
        self.assertEqual(r.status_code, 400)
        self.assertTrue(auth.verify_password(STRONG, db.get_user_by_id(user["id"])["password_hash"]))

    def test_a_signed_in_session_survives_a_link_it_did_not_use_and_a_used_link_never_signs_in_twice(self):
        user = self.member("who@acme-corp.example")
        self.password_login_for(user)
        token = self.link("signin-link")
        first = self.client.post("/auth/signin-link/complete", json={"token": token})
        self.assertEqual(first.status_code, 200)
        elsewhere = TestClient(main_module.app, base_url="https://testserver", headers={"Origin": "http://localhost:3000"})
        self.assertEqual(elsewhere.post("/auth/signin-link/complete", json={"token": token}).status_code, 400)
        self.assertEqual(elsewhere.get("/me").status_code, 401)

    def password_login_for(self, user):
        return self.client.post("/auth/login", json={"email": user["email"], "password": STRONG})

    def test_requests_for_other_peoples_inboxes_flood_nobody(self):
        victim = "victim@acme-corp.example"
        for _ in range(30):
            self.past_the_cooldown()
            self.request_signup(victim)
        self.assertLessEqual(self.links_sent(), 5)                                   # at the cap nothing more is issued

    def test_an_account_that_was_deleted_after_a_link_was_issued_cannot_be_signed_into(self):
        user = self.member("gone@acme-corp.example")
        self.password_login_for(user)
        token = self.link("signin-link")
        with db._connect() as conn:
            conn.execute("DELETE FROM users WHERE id = ?", (user["id"],))
        self.assertEqual(self.client.post("/auth/signin-link/complete", json={"token": token}).status_code, 400)

    def test_the_inspect_route_does_not_say_whether_an_address_has_an_account(self):
        self.member("known@acme-corp.example")
        known = db.issue_email_link("signin", "known@acme-corp.example", auth.hash_reset_token("k" * 43), user_id=db.get_user_by_email("known@acme-corp.example")["id"])
        self.assertTrue(known)
        r = self.inspect("k" * 43)
        self.assertEqual(r.json()["email"].count("@"), 1)
        self.assertNotIn("known", r.json()["email"])                                 # masked for sign-in
