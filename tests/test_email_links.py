"""Email-and-password sign-up is finished by an emailed link; nothing else about signing in changes.

A work address asks for a link. The link carries 32 random bytes; only their SHA-256 hash is stored, bound to the
purpose and the inbox, expiring and used once. Opening it (inspect) changes nothing and signs nobody in. Choosing a
password uses it, atomically with creating the ordinary account, and signs nobody in either: the person goes back to
the normal sign-in (password, then the emailed code). A new request never cancels an earlier link (up to 5 live per
inbox; at the cap nothing more is issued), a wrong or expired link never limits an address, and a finished sign-up
ends the other links for that inbox. An existing account is never given a new password or merged by sign-up.
Google and GitHub sign-up and sign-in, and the emailed sign-in code, are unchanged.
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
FRAGMENT = "#token="


def token_of(url: str) -> str:
    assert FRAGMENT in url and "?" not in url.split("#")[0], url                  # in the fragment, never in the query
    return url.split(FRAGMENT, 1)[1]


def another_device():
    return TestClient(main_module.app, base_url="https://testserver", headers={"Origin": "http://localhost:3000"})


class LinkBase(Base):
    env = {"LOGIN_EMAIL_CODE": "on"}

    def setUp(self):
        super().setUp()
        main_module.limiter.enabled = False
        self.addCleanup(setattr, main_module.limiter, "enabled", True)

    def request_signup(self, email=WORK, client=None):
        return (client or self.client).post("/auth/signup", json={"email": email})

    def past_the_cooldown(self):
        throttle.reset()

    def link(self, n=-1):
        return token_of([s for s in self.sent if s[0] == "signup-link"][n][2])

    def links_sent(self):
        return len([s for s in self.sent if s[0] == "signup-link"])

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

    def test_the_token_is_32_random_bytes_and_different_every_time(self):
        for _ in range(3):
            self.past_the_cooldown()
            self.request_signup()
        tokens = {self.link(n) for n in range(3)}
        self.assertEqual(len(tokens), 3)
        for t in tokens:
            self.assertEqual(len(t), 43)                                           # 32 bytes, url-safe base64 without padding

    def test_opening_the_link_changes_nothing_and_signs_nobody_in(self):
        self.request_signup()
        token = self.link()
        for _ in range(3):
            r = self.inspect(token)
            self.assertEqual((r.status_code, r.json()["purpose"], r.json()["email"]), (200, "signup", WORK))
        self.assertEqual(self.client.get("/me").status_code, 401)
        self.assertIsNone(db.get_user_by_email(WORK))
        self.assertEqual(self.complete_signup(token).status_code, 200)             # still usable after looking

    def test_completing_creates_the_ordinary_account_and_signs_nobody_in(self):
        self.request_signup()
        token = self.link()
        device = another_device()
        r = self.complete_signup(token, client=device)
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(set(self.cookies(r)), set())                                # no session cookie of any kind
        self.assertNotIn("access_token", r.json())
        self.assertEqual(device.get("/me").status_code, 401)                       # the device that completed it
        self.assertEqual(self.client.get("/me").status_code, 401)                  # and the browser that asked
        user = db.get_user_by_email(WORK)
        self.assertTrue(user["email_verified"])
        self.assertEqual(user["status"], "pending")                                  # the standard review rules, no special rights
        self.assertFalse(main_module.ac.is_admin_email(WORK))

    def test_then_the_normal_sign_in_applies_with_its_second_factor(self):
        self.request_signup()
        self.complete_signup(self.link())
        db.transition_account(db.get_user_by_email(WORK)["id"], "approve", actor=self.member(ADMIN))
        r = self.client.post("/auth/login", json={"email": WORK, "password": STRONG})
        body = r.json()
        self.assertEqual((r.status_code, body["code_required"], body["access_token"]), (200, True, None))
        self.assertEqual(self.last("login-code")[1], WORK)                          # the emailed code, as for any account
        self.assertEqual(self.client.get("/me").status_code, 401)

    def test_a_link_works_once(self):
        self.request_signup()
        token = self.link()
        self.assertEqual(self.complete_signup(token).status_code, 200)
        self.assertEqual(self.complete_signup(token, "Another-Strong-91x").status_code, 400)
        self.assertEqual(self.inspect(token).status_code, 400)
        self.assertTrue(auth.verify_password(STRONG, db.get_user_by_email(WORK)["password_hash"]))   # the first password stands

    def test_simultaneous_completions_make_one_account(self):
        self.request_signup()
        token = self.link()
        results, start = [], threading.Barrier(6)

        def one(i):
            start.wait()
            results.append(self.complete_signup(token, f"Velvet-Harbor-7{i}x", client=another_device()).status_code)

        threads = [threading.Thread(target=one, args=(i,)) for i in range(6)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(sorted(results), [200, 400, 400, 400, 400, 400])
        with db._connect() as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM users WHERE email_canonical = ?", (main_module.ac.canonical_email(WORK),)).fetchone()[0], 1)

    def test_an_expired_link_and_a_link_of_another_kind_fail(self):
        self.request_signup()
        token = self.link()
        with db._connect() as conn:
            conn.execute("UPDATE email_links SET expires_at = '2000-01-01T00:00:00+00:00'")
        self.assertEqual(self.inspect(token).status_code, 400)
        self.assertEqual(self.complete_signup(token).status_code, 400)
        user = self.member("member@acme-corp.example")
        reset_token = auth.generate_reset_token()
        db.create_password_reset_token(user["id"], auth.hash_reset_token(reset_token))
        self.assertEqual(self.complete_signup(reset_token).status_code, 400)        # a reset token is not a sign-up link
        self.assertEqual(self.inspect(reset_token).status_code, 400)

    def test_a_signup_link_cannot_reset_a_password(self):
        self.request_signup()
        link = self.link()
        victim = self.member("victim@acme-corp.example")
        r = self.client.post("/auth/reset-password", json={"email": victim["email"], "token": link, "new_password": "Velvet-Harbor-99x"})
        self.assertEqual(r.status_code, 400)
        self.assertTrue(auth.verify_password(STRONG, db.get_user_by_id(victim["id"])["password_hash"]))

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
        for n in range(5):
            self.assertEqual(self.inspect(self.link(n)).status_code, 200, n)       # none was evicted
        self.assertEqual(self.complete_signup(first).status_code, 200)

    def test_a_finished_sign_up_ends_the_other_links_for_that_inbox_only(self):
        self.request_signup()
        self.past_the_cooldown()
        self.request_signup()
        self.past_the_cooldown()
        self.request_signup("someone.else@acme-corp.example")
        first, second, other = self.link(0), self.link(1), self.link(2)
        self.assertEqual(self.complete_signup(first).status_code, 200)
        self.assertEqual(self.inspect(second).status_code, 400)                    # same inbox: ended
        self.assertEqual(self.inspect(other).status_code, 200)                     # another inbox: untouched

    def test_wrong_links_never_block_the_address_or_the_real_owner(self):
        self.request_signup()
        for i in range(60):
            self.assertEqual(self.inspect(f"not-a-link-{i}-" + "x" * 30).status_code, 400)
            self.assertEqual(self.complete_signup(f"not-a-link-{i}-" + "x" * 30).status_code, 400)
        self.assertEqual(self.complete_signup(self.link()).status_code, 200)

    def test_sending_is_throttled_separately_from_redeeming(self):
        self.request_signup()
        self.request_signup()                                                       # inside the cooldown: nothing more is sent
        self.assertEqual(self.links_sent(), 1)
        self.assertEqual(self.complete_signup(self.link()).status_code, 200)        # redeeming never needed a send budget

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

    def test_an_account_made_meanwhile_is_never_overwritten_and_the_link_is_not_used(self):
        self.request_signup()
        token = self.link()
        existing = self.member(WORK)
        r = self.complete_signup(token, "Another-Strong-91x")
        self.assertEqual(r.status_code, 409)
        self.assertTrue(auth.verify_password(STRONG, db.get_user_by_id(existing["id"])["password_hash"]))
        self.assertEqual(self.client.post("/auth/login", json={"email": WORK, "password": "Another-Strong-91x"}).status_code, 401)

    def test_an_account_made_with_google_is_not_given_a_password_or_merged_by_a_link(self):
        self.request_signup()
        token = self.link()
        with patch("APP.main.auth.exchange_google_code", return_value={"email": WORK, "provider_user_id": "g-1"}):
            self.client.post("/auth/google/callback", json={"code": "c", "redirect_uri": "http://localhost/cb"})
        oauth_user = db.get_user_by_email(WORK)
        self.assertIsNone(oauth_user["password_hash"])
        self.assertEqual(self.complete_signup(token).status_code, 409)
        self.assertIsNone(db.get_user_by_id(oauth_user["id"])["password_hash"])      # still no password
        with db._connect() as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM users WHERE email_canonical = ?", (main_module.ac.canonical_email(WORK),)).fetchone()[0], 1)

    def test_a_different_spelling_of_an_existing_inbox_is_the_same_account(self):
        self.member("new.person@acme-corp.example")
        self.request_signup("New.Person+tag@acme-corp.example")
        self.assertEqual(self.links_sent(), 0)

    def test_the_old_code_routes_and_any_sign_in_link_are_gone(self):
        for path in ("/auth/verify-otp", "/auth/resend-otp", "/auth/signin-link/complete", "/auth/signin-link/resend"):
            self.assertIn(self.client.post(path, json={}).status_code, (404, 405), path)

    def test_personal_addresses_still_get_nothing(self):
        self.assertEqual(self.request_signup("someone@gmail.com").status_code, 400)
        self.assertEqual(self.links_sent(), 0)


class SignInIsUnchangedTest(LinkBase):
    """Signing in with a password still confirms with the emailed code; Google and GitHub too; the console too."""

    def setUp(self):
        super().setUp()
        self.user = self.member(WORK)

    def test_a_password_sign_in_sends_a_code_not_a_link(self):
        r = self.client.post("/auth/login", json={"email": WORK, "password": STRONG})
        body = r.json()
        self.assertEqual((r.status_code, body["code_required"], body["access_token"]), (200, True, None))
        self.assertEqual((self.links_sent(), len([s for s in self.sent if s[0] == "login-code"])), (0, 1))

    def test_google_and_github_sign_ins_keep_the_emailed_code(self):
        for provider in ("google", "github"):
            with self.subTest(provider):
                self.past_the_cooldown()
                with patch(f"APP.main.auth.exchange_{provider}_code", return_value={"email": WORK, "provider_user_id": f"{provider}-1"}):
                    r = self.client.post(f"/auth/{provider}/callback", json={"code": "c", "redirect_uri": "http://localhost/cb"})
                self.assertEqual((r.status_code, r.json()["code_required"]), (200, True))

    def test_the_admin_console_keeps_its_own_code_step_and_cookie(self):
        r = self.client.post("/auth/login", headers={"X-Citely-Client": "admin"}, json={"email": WORK, "password": STRONG})
        self.assertEqual((r.status_code, r.json()["code_required"]), (200, True))
        done = self.client.post("/auth/login-code", headers={"X-Citely-Client": "admin"},
                                json={"ticket": r.json()["ticket"], "code": self.last("login-code")[2]})
        jar = self.cookies(done)
        self.assertEqual(done.status_code, 200, done.text)
        self.assertIn(auth.ADMIN_SESSION_COOKIE, jar)
        self.assertNotIn(auth.SESSION_COOKIE, jar)


class AttackTest(LinkBase):
    """Pen-test cases for sign-up links, run against the real routes."""

    def test_the_stored_value_is_a_hash_so_a_database_read_does_not_give_a_working_link(self):
        self.request_signup()
        with db._connect() as conn:
            stored = conn.execute("SELECT token_hash FROM email_links").fetchone()["token_hash"]
        self.assertNotEqual(stored, self.link())
        self.assertEqual(self.inspect(stored).status_code, 400)                      # the hash is not itself a token
        self.assertEqual(self.complete_signup(stored).status_code, 400)

    def test_requests_for_other_peoples_inboxes_flood_nobody(self):
        for _ in range(30):
            self.past_the_cooldown()
            self.request_signup("victim@acme-corp.example")
        self.assertLessEqual(self.links_sent(), 5)                                   # at the cap nothing more is issued

    def test_the_response_to_a_request_is_the_same_for_every_address(self):
        self.member("known@acme-corp.example")
        known = self.request_signup("known@acme-corp.example")
        unknown = self.request_signup("unknown@acme-corp.example")
        self.assertEqual((known.status_code, known.json()), (unknown.status_code, unknown.json()))

    def test_inspecting_a_link_reveals_only_the_address_it_was_sent_to(self):
        self.request_signup()
        r = self.inspect(self.link())
        self.assertEqual(set(r.json()), {"purpose", "email"})
