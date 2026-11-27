"""Ending an account's sessions is one move, the same everywhere.

Suspend and decline (db.transition_account), a password reset and "sign out
everywhere" all end every session the same way, in one transaction: the token
version moves on, trusted browsers are forgotten, and every live sign-in code
(with the ticket that points at it) stops working. A sign-in started before the
move can never be finished after it. Logout is recorded.
"""

from APP import auth, db
from tests.test_review_signin import ADMIN, Base

NEW_PASSWORD = "Another-Harbor-81y"


class EveryPathEndsEverything(Base):
    def setUp(self):
        super().setUp()
        self.user = self.member()
        self.admin = self.member(ADMIN)

    def started_sign_in(self):
        """A sign-in waiting for its emailed code, plus a trusted browser."""
        db.add_trusted_browser(self.user["id"], "t" * 64, "laptop", 30)
        r = self.login().json()
        self.assertTrue(r["code_required"])
        return r["ticket"], self.last("login-code")[2]

    def reset_password(self):
        token = auth.generate_reset_token()
        db.create_password_reset_token(self.user["id"], auth.hash_reset_token(token))
        r = self.client.post("/auth/reset-password", json={"email": self.user["email"], "token": token, "new_password": NEW_PASSWORD})
        self.assertEqual(r.status_code, 200, r.text)

    def sign_out_everywhere(self):
        r = self.client.post("/me/sign-out-everywhere", headers=self.headers(self.user))
        self.assertEqual(r.status_code, 200, r.text)

    def suspend(self):
        db.transition_account(self.user["id"], "suspend", actor=self.admin)

    def test_a_sign_in_started_before_the_move_cannot_be_finished_after_it(self):
        for name, move in (("password reset", self.reset_password), ("sign out everywhere", self.sign_out_everywhere),
                           ("suspend", self.suspend)):
            with self.subTest(name):
                self.setUp()
                ticket, code = self.started_sign_in()
                version = db.get_user_by_id(self.user["id"])["token_version"]
                move()
                after = db.get_user_by_id(self.user["id"])
                self.assertEqual(after["token_version"], version + 1)
                self.assertEqual(db.list_trusted_browsers(self.user["id"]), [])
                r = self.enter(ticket, code)
                self.assertNotEqual(r.status_code, 200, r.text)
                self.assertFalse(self.client.cookies.get(auth.SESSION_COOKIE))

    def test_one_shared_step_ends_the_sessions(self):
        # Every path goes through the same helper, so they can never drift apart again.
        import inspect
        for fn in (db._transition_account_in, db.reset_password_with_token, db.end_all_sessions):      # transition_account is a thin wrapper around the shared body
            with self.subTest(fn.__name__):
                source = inspect.getsource(fn)
                self.assertIn("_end_sessions_in(conn", source)
                self.assertNotIn("DELETE FROM trusted_browsers", source)

    def test_a_failed_reset_ends_nothing(self):
        ticket, code = self.started_sign_in()
        version = db.get_user_by_id(self.user["id"])["token_version"]
        self.assertFalse(db.reset_password_with_token(self.user["id"], "wrong-hash", auth.hash_password(NEW_PASSWORD)))
        self.assertEqual(db.get_user_by_id(self.user["id"])["token_version"], version)
        self.assertEqual(len(db.list_trusted_browsers(self.user["id"])), 1)
        self.assertEqual(self.enter(ticket, code).status_code, 200)


class LogoutIsRecorded(Base):
    def test_logout_writes_an_event(self):
        user = self.member()
        r = self.client.post("/auth/logout", headers=self.headers(user))
        self.assertEqual(r.status_code, 200)
        events = [dict(e) for e in db.list_events(types=["auth.logout"])]
        self.assertEqual([(e["user_id"], e["email"]) for e in events], [(user["id"], user["email"])])
