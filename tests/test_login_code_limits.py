"""Guesses at the emailed sign-in code are bounded per account.

The 5-guess limit belonged to one code, and every correct password issued a
new code (and cleared the password lockout), so someone holding a password
could guess codes without end. The code is the second factor: its guess
budget has to belong to the account, and a correct password must not reset it.
"""

import os
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import APP.main as main_module
from APP import db
from tests.test_review_signin import Base


class LoginCodeBase(Base):
    def setUp(self):
        super().setUp()
        self.user = self.member()

    def fresh_code(self):
        main_module.throttle.reset()                  # past the resend cooldown and email caps
        main_module.limiter.reset()
        r = self.login()
        return r, (r.json().get("ticket") if r.status_code == 200 else None), self.last("login-code")[2]

    @staticmethod
    def wrong_for(code):
        return "000000" if code != "000000" else "111111"


class AccountBudgetTest(LoginCodeBase):
    def test_wrong_codes_across_new_sign_ins_lock_the_account(self):
        wrong = 0
        for _ in range(3):
            r, ticket, code = self.fresh_code()
            if r.status_code == 423:
                break
            for _ in range(4):
                if self.enter(ticket, self.wrong_for(code)).status_code == 423:
                    break
                wrong += 1
        self.assertLessEqual(wrong, main_module.CODE_LOCK_THRESHOLD)
        r, _ticket, _code = self.fresh_code()
        self.assertEqual(r.status_code, 423)                  # no new code while locked
        self.assertIn("Too many wrong codes", r.json()["detail"])

    def test_a_locked_account_cannot_use_even_the_right_code(self):
        _r, ticket, code = self.fresh_code()
        db.record_failed_code(self.user["id"], threshold=1, minutes=30)
        self.assertEqual(self.enter(ticket, code).status_code, 423)

    def test_the_right_code_clears_the_count(self):
        for _ in range(2):
            _r, ticket, code = self.fresh_code()
            for _ in range(4):
                self.enter(ticket, self.wrong_for(code))
        _r, ticket, code = self.fresh_code()
        self.assertEqual(self.enter(ticket, code).status_code, 200)
        self.assertEqual(db.get_user_by_id(self.user["id"])["failed_code_attempts"], 0)

    def test_an_expired_lock_starts_a_fresh_count(self):
        db.record_failed_code(self.user["id"], threshold=1, minutes=30)
        past = (datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat()
        with db._connect() as conn:
            conn.execute("UPDATE users SET code_locked_until = ? WHERE id = ?", (past, self.user["id"]))
        r, ticket, code = self.fresh_code()
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self.enter(ticket, self.wrong_for(code)).status_code, 400)   # one mistake: no instant re-lock


class PerCodeClaimTest(LoginCodeBase):
    def test_a_code_allows_exactly_its_attempts_however_they_arrive(self):
        _r, _ticket, _code = self.fresh_code()
        with db._connect() as conn:
            code_id = conn.execute("SELECT id FROM otp_codes WHERE user_id = ? AND consumed_at IS NULL",
                                   (self.user["id"],)).fetchone()["id"]
        claims = [db.claim_code_attempt(code_id, self.user["id"], max_attempts=5) for _ in range(7)]
        self.assertEqual(claims, [True] * 5 + [False] * 2)


class ResendTest(LoginCodeBase):
    def test_resend_is_refused_while_locked(self):
        _r, ticket, _code = self.fresh_code()
        db.record_failed_code(self.user["id"], threshold=1, minutes=30)
        main_module.throttle.reset()
        self.assertEqual(self.client.post("/auth/login-code/resend", json={"ticket": ticket}).status_code, 423)

    def test_resend_is_rate_limited(self):
        _r, ticket, _code = self.fresh_code()
        answers = []
        with patch.dict(os.environ, {"EMAIL_PER_RECIPIENT_HOURLY": "100", "EMAIL_PER_RECIPIENT_DAILY": "100"}):
            for _ in range(12):
                # Releases only the 60 s cooldown: the route's rate limit (same store, as deployed) keeps counting.
                main_module.throttle.give_back(main_module._CODE_COOLDOWN, "login-code", self.user["id"])
                r = self.client.post("/auth/login-code/resend", json={"ticket": ticket})
                answers.append(r)
                if r.status_code == 200:
                    ticket = r.json()["ticket"]
        self.assertEqual(answers[0].status_code, 200)
        limited = [r for r in answers if r.status_code == 429]
        self.assertTrue(limited, [r.status_code for r in answers])
        self.assertIn("Rate limit exceeded", limited[0].text)
