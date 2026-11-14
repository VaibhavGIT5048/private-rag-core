"""A held sign-up as one machine whose budget belongs to the inbox.

Before: another browser's sign-up deleted the held row and started a fresh
budget, so asking from a new browser every minute gave five new guesses each
time; a code was stored (and counted) even when the email cap stopped it going
out; a new row every 30 minutes gave fresh guesses all day; and the email caps
were checked all, then taken all, so requests together could pass them.

Now another browser rebinds the held sign-up and keeps every counter, a code
whose email is refused is withdrawn (not left live, not counted), guesses are
also capped per inbox per day in the shared store, and the caps are taken one
by one with the taken ones given back when one is full.
"""

import threading
from unittest.mock import patch

import APP.main as main_module
from APP import db
from APP.auth import email as mail
from APP.ops import throttle
from tests.test_signup_binding import ADDRESS, BindingBase

BROWSERS = [f"browser-{i:02d}-0123456789abcdef" for i in range(12)]


class SignupBudgetBelongsToTheInboxTest(BindingBase):
    def row(self):
        return db.get_pending_signup(ADDRESS)

    def test_another_browser_rebinds_the_sign_up_and_keeps_its_counters(self):
        self.signup(BROWSERS[0])
        self.verify(BROWSERS[0], "000000")                                     # one wrong guess
        self.past_the_cooldowns()
        self.signup(BROWSERS[1])
        row = self.row()
        self.assertEqual((row["sends"], row["attempts_total"]), (2, 1))       # nothing started over
        self.assertEqual(row["handle_hash"], main_module._signup_handle(BROWSERS[1]))
        self.assertEqual(self.verify(BROWSERS[0], self.code()).status_code, 400)   # the earlier browser's code no longer works

    def test_new_browsers_every_minute_never_get_more_guesses(self):
        for sid in BROWSERS:
            self.past_the_cooldowns()
            self.signup(sid)
            for _ in range(5):
                main_module.limiter.reset()
                self.verify(sid, "000000")
        row = self.row()
        self.assertEqual(row["attempts_total"], main_module.MAX_PENDING_ATTEMPTS)   # every guess, from every browser, counted once
        self.assertEqual(row["sends"], self.codes_sent())                          # once the guesses are spent, no browser gets a code
        self.assertLessEqual(self.codes_sent(), main_module.MAX_PENDING_SENDS)

    def test_guesses_are_capped_per_inbox_per_day_even_across_new_sign_ups(self):
        # The per-visitor route limits share the store with the daily count, so they are switched off here
        # rather than cleared (clearing would wipe the count under test). They have their own tests.
        main_module.limiter.enabled = False
        self.addCleanup(setattr, main_module.limiter, "enabled", True)
        wrong = 0
        for round_ in range(4):                                                  # each round a new held sign-up (the old one expired)
            throttle.give_back(main_module._CODE_COOLDOWN, "signup-code", throttle.private(main_module.ac.canonical_email(ADDRESS)))
            db.delete_pending_signup(ADDRESS)
            self.signup(BROWSERS[round_])
            for _ in range(10):
                if self.verify(BROWSERS[round_], "000000").json()["detail"] in ("Invalid or expired code", "Too many wrong codes. Ask for a new code."):
                    wrong += 1
        self.assertLessEqual(wrong, main_module.SIGNUP_GUESSES_PER_DAY)
        # A fifth held sign-up, with a live code: the day is used, so its guess is refused and not counted on it.
        throttle.give_back(main_module._CODE_COOLDOWN, "signup-code", throttle.private(main_module.ac.canonical_email(ADDRESS)))
        db.delete_pending_signup(ADDRESS)
        self.signup(BROWSERS[4])
        r = self.verify(BROWSERS[4], self.code())
        self.assertEqual((r.status_code, r.json()["detail"]), (429, main_module.SIGNUP_GUESSES_DETAIL))
        self.assertEqual(self.row()["attempts_total"], 0)

    def test_a_code_whose_email_is_refused_is_withdrawn_not_left_live(self):
        with patch("APP.main.otp_email.send_otp_email", side_effect=mail.EmailCapped("per-recipient daily cap")):
            self.signup(BROWSERS[0])
        row = self.row()
        self.assertEqual(row["code_hash"], "")                                   # no code exists that never went out
        self.assertEqual(row["sends"], 0)                                        # and it was not counted
        self.assertTrue(throttle.allowed(main_module._CODE_COOLDOWN, "signup-code",
                                         throttle.private(main_module.ac.canonical_email(ADDRESS))))
        self.signup(BROWSERS[0])                                                  # the cap lifted: a code goes out
        self.assertEqual(self.verify(BROWSERS[0], self.code()).status_code, 200)

    def test_the_dead_signup_otp_writer_is_gone(self):
        self.assertFalse(hasattr(db, "create_otp"))


class EmailCapsAreTakenAtomicallyTest(BindingBase):
    def test_a_full_cap_uses_none_of_the_others(self):
        with patch.dict("os.environ", {"EMAIL_PER_RECIPIENT_HOURLY": "1"}):
            self.assertIsNone(mail._take_caps("a@example.org", "x", user_facing=True, anonymous=True, admin_notice=False))
            self.assertEqual(mail._take_caps("a@example.org", "x", user_facing=True, anonymous=True, admin_notice=False),
                             "per-recipient hourly cap")
            # The daily per-recipient cap was not used by the refused send: 19 more fit in the day.
            with patch.dict("os.environ", {"EMAIL_PER_RECIPIENT_HOURLY": "100"}):
                taken = sum(mail._take_caps("a@example.org", "x", user_facing=True, anonymous=True, admin_notice=False) is None
                            for _ in range(25))
            self.assertEqual(taken, 19)

    def test_sends_together_never_pass_a_cap(self):
        results, start = [], threading.Barrier(12)

        def one():
            start.wait()
            results.append(mail._take_caps("b@example.org", "x", user_facing=True, anonymous=True, admin_notice=False))

        with patch.dict("os.environ", {"EMAIL_PER_RECIPIENT_HOURLY": "5"}):
            threads = [threading.Thread(target=one) for _ in range(12)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
        self.assertEqual(results.count(None), 5)
