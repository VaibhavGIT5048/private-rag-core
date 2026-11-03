"""A held sign-up has a fixed lifetime and lifetime totals nothing resets.

Every resend used to give a fresh code with a fresh 5-guess budget and a
fresh 10-minute expiry, five wrong codes deleted the sign-up (so signing up
again started from zero), and neither /auth/verify-otp nor /auth/resend-otp
had a rate limit: a stranger could keep guessing a work address's code, and
keep mailing it, indefinitely. A repeat sign-up inside the resend cooldown
also replaced the stored password while the emailed code stayed valid.
"""

from datetime import datetime, timedelta, timezone

import APP.main as main_module
from APP import db
from APP.accounts.access_control import canonical_email
from tests.test_review_signin import STRONG, Base
from tests.signup_helpers import SIGNUP_ID

ADDRESS = "new.person@example.org"


class PendingSignupBase(Base):
    def signup(self, password=STRONG, email=ADDRESS):
        return self.client.post("/auth/signup", json={"signup_id": SIGNUP_ID, "email": email, "password": password})

    def verify(self, code, email=ADDRESS):
        return self.client.post("/auth/verify-otp", json={"signup_id": SIGNUP_ID, "email": email, "code": code})

    def resend(self, email=ADDRESS):
        return self.client.post("/auth/resend-otp", json={"signup_id": SIGNUP_ID, "email": email})

    def code(self):
        return self.last("signup-code")[2]

    def codes_sent(self):
        return len([s for s in self.sent if s[0] == "signup-code"])

    def wrong(self):
        return "000000" if self.code() != "000000" else "111111"

    def past_the_cooldowns(self):
        main_module.throttle.reset()
        main_module.limiter.reset()


class GuessBudgetTest(PendingSignupBase):
    def test_wrong_guesses_are_capped_across_resends(self):
        self.signup()
        guesses = 0
        for _ in range(3):
            for _ in range(4):
                self.verify(self.wrong())
                guesses += 1
            self.past_the_cooldowns()
            self.resend()
        self.assertGreaterEqual(guesses, 10)
        self.assertEqual(self.verify(self.code()).status_code, 400)       # the right code no longer works
        self.assertIsNone(db.get_user_by_email(ADDRESS))

    def test_five_wrong_codes_do_not_let_a_new_sign_up_start_over(self):
        self.signup()
        for _ in range(5):
            self.verify(self.wrong())
        self.past_the_cooldowns()
        self.signup()                                                     # a new code, but the count goes on
        for _ in range(5):
            self.verify(self.wrong())
        self.past_the_cooldowns()
        sent = self.codes_sent()
        self.signup()
        self.assertEqual(self.codes_sent(), sent)                         # no new code: the budget is spent
        self.assertEqual(self.verify(self.code()).status_code, 400)

    def test_the_right_code_still_works_within_the_budget(self):
        self.signup()
        for _ in range(3):
            self.verify(self.wrong())
        self.assertEqual(self.verify(self.code()).status_code, 200)


class SendBudgetTest(PendingSignupBase):
    def test_a_held_sign_up_gets_at_most_five_codes(self):
        self.signup()
        for _ in range(8):
            self.past_the_cooldowns()
            self.resend()
        self.assertEqual(self.codes_sent(), 5)

    def test_resends_never_push_the_expiry_past_the_sign_ups_lifetime(self):
        self.signup()
        old = (datetime.now(timezone.utc) - timedelta(minutes=29)).isoformat()
        with db._connect() as conn:
            conn.execute("UPDATE pending_signups SET created_at = ? WHERE email_canonical = ?", (old, canonical_email(ADDRESS)))
        self.past_the_cooldowns()
        self.resend()
        row = db.get_pending_signup(ADDRESS)
        deadline = datetime.fromisoformat(old) + timedelta(minutes=main_module.PENDING_SIGNUP_MINUTES)
        self.assertLessEqual(datetime.fromisoformat(row["expires_at"]), deadline)


class PasswordStaysWithItsCodeTest(PendingSignupBase):
    def test_a_repeat_sign_up_in_the_cooldown_does_not_replace_the_password(self):
        self.signup("Velvet-Harbor-73x")
        self.signup("Other-Pasture-58q")                                  # inside the cooldown: no new code
        self.assertEqual(self.codes_sent(), 1)
        self.assertEqual(self.verify(self.code()).status_code, 200)
        first = self.client.post("/auth/login", json={"email": ADDRESS, "password": "Velvet-Harbor-73x"})
        second = self.client.post("/auth/login", json={"email": ADDRESS, "password": "Other-Pasture-58q"})
        self.assertEqual((first.status_code, second.status_code), (200, 401))


class RateLimitTest(PendingSignupBase):
    def test_verify_otp_is_rate_limited(self):
        codes = [self.verify("123456").status_code for _ in range(12)]
        self.assertIn(429, codes)

    def test_resend_otp_is_rate_limited(self):
        codes = [self.resend("someone.else@example.org").status_code for _ in range(12)]
        self.assertIn(429, codes)
