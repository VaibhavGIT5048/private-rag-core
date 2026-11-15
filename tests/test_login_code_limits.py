"""Guesses at the emailed sign-in code are bounded per account.

The 5-guess limit belonged to one code, and every correct password issued a
new code (and cleared the password lockout), so someone holding a password
could guess codes without end. The code is the second factor: its guess
budget has to belong to the account, and a correct password must not reset it.
"""

import os
import threading
import time
from unittest.mock import patch

import APP.main as main_module
from APP import db
from tests.test_review_signin import Base


class LoginCodeBase(Base):
    def setUp(self):
        super().setUp()
        self.user = self.member()
        caps = patch.dict(os.environ, {"EMAIL_PER_RECIPIENT_HOURLY": "100", "EMAIL_PER_RECIPIENT_DAILY": "100"})
        caps.start()
        self.addCleanup(caps.stop)
        # The per-visitor route limits share the store with the account's code lock, so they are switched off here
        # rather than cleared (clearing would wipe the lock under test). They have their own tests.
        main_module.limiter.enabled = False
        self.addCleanup(setattr, main_module.limiter, "enabled", True)

    def fresh_code(self):
        # Past the resend cooldown only: the account's code lock lives in the same store and must survive this.
        main_module.throttle.give_back(main_module._CODE_COOLDOWN, "login-code", self.user["id"])
        r = self.login()
        return r, (r.json().get("ticket") if r.status_code == 200 else None), self.last("login-code")[2]

    @staticmethod
    def wrong_for(code):
        return "000000" if code != "000000" else "111111"

    def lock_codes(self):
        """Uses up the account's code budget in the shared store, as ten wrong codes would."""
        for _ in range(main_module.CODE_LOCK_THRESHOLD):
            main_module.throttle.take(main_module.CODE_FAILURE_RULE, "code-fail", self.user["id"])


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
        self.lock_codes()
        self.assertEqual(self.enter(ticket, code).status_code, 423)

    def test_the_right_code_clears_the_count(self):
        _r, ticket, code = self.fresh_code()
        for _ in range(4):
            self.enter(ticket, self.wrong_for(code))
        _r, ticket, code = self.fresh_code()
        self.assertEqual(self.enter(ticket, code).status_code, 200)
        self.assertTrue(main_module.throttle.allowed(f"{main_module.CODE_LOCK_THRESHOLD} per {main_module.CODE_LOCK_MINUTES} minutes",
                                                     "code-fail", self.user["id"]))

    def test_old_mistakes_age_out_so_the_lock_never_waits_for_a_reset(self):
        self.lock_codes()
        later = time.time() + (main_module.CODE_LOCK_MINUTES + 1) * 60
        with patch("time.time", return_value=later):
            r, ticket, code = self.fresh_code()
            self.assertEqual(r.status_code, 200)
            self.assertEqual(self.enter(ticket, self.wrong_for(code)).status_code, 400)   # one mistake: no instant re-lock

    def test_the_lock_lives_in_the_shared_store_and_the_old_columns_are_gone(self):
        with db._connect() as conn:
            columns = {r["column_name"] for r in conn.execute(
                "SELECT column_name FROM information_schema.columns WHERE table_schema = current_schema() AND table_name = 'users'")}
        for gone in ("failed_login_attempts", "locked_until", "failed_code_attempts", "code_locked_until"):
            self.assertNotIn(gone, columns)
        for gone in ("code_locked", "record_failed_code", "reset_failed_codes"):
            self.assertFalse(hasattr(db, gone), gone)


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
        main_module.throttle.give_back(main_module._CODE_COOLDOWN, "login-code", self.user["id"])
        self.lock_codes()
        self.assertEqual(self.client.post("/auth/login-code/resend", json={"ticket": ticket}).status_code, 423)

    def test_resend_is_rate_limited(self):
        main_module.limiter.enabled = True               # this one is about the route limit itself
        main_module.limiter.reset()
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


class PasswordLockRaceTest(LoginCodeBase):
    env = {"LOGIN_EMAIL_CODE": "off"}

    def test_a_burst_of_wrong_passwords_at_once_gets_no_more_guesses_than_the_lock_allows(self):
        checked, barrier = [], threading.Barrier(8)
        real_verify = main_module.auth.verify_password

        def slow_verify(password, stored):
            checked.append(password)
            time.sleep(0.2)                     # every request is past any check before the first failure counts
            return real_verify(password, stored)

        def guess(i):
            barrier.wait()
            self.client.post("/auth/login", json={"email": "judge@example.org", "password": f"Wrong-guess-{i}"})

        with patch.object(main_module.auth, "verify_password", side_effect=slow_verify):
            threads = [threading.Thread(target=guess, args=(i,)) for i in range(8)]
            for th in threads:
                th.start()
            for th in threads:
                th.join()
        guesses = [p for p in checked if p.startswith("Wrong-guess-")]
        self.assertLessEqual(len(guesses), 5)

    def test_signing_in_with_the_emailed_sign_up_code_is_recorded_as_a_sign_in(self):
        self.signup_and_verify("new.person@example.org")
        logins = [dict(e) for e in db.list_events(types=["auth.login"])]
        self.assertEqual([e["email"] for e in logins], ["new.person@example.org"])

