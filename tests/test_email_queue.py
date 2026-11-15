"""Email triggered by anonymous requests is sent in the background, and every
send is capped.

Anonymous sends (sign-up code, password reset, the "use your provider"
notice) must not change how a request answers: a slow or refused send there
would tell a stranger whether an account exists. So they are handed to a
background sender, and a failure is recorded for the admin instead.

Every send is capped through the shared limits store, so no visitor can turn
Citely's sender into a mail cannon or use up its quota: a cap per recipient,
one on all anonymous mail, and one on admin notices. Sign-in codes are not
under the anonymous cap, so a flood of anonymous mail cannot stop people
signing in.
"""

import os
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from APP import db
from APP.auth import email as mail
from APP.ops import throttle


def accepted(address: str) -> bool:
    """Whether a sign-up link email was accepted: a refusal (a cap, a full queue) is raised to the caller,
    which withdraws the link it prepared, and is recorded."""
    try:
        mail.send_signup_link_email(address, "https://citelyapp.tech/complete-signup/#token=abc")
        return True
    except mail.EmailCapped:
        return False


class Poller:
    def __init__(self, status="Succeeded"):
        self.status = status
        self.waited = False

    def result(self, timeout=None):
        self.waited = True
        return {"status": self.status, "id": "msg-1"}


class QueueBase(unittest.TestCase):
    env: dict = {}

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        for p in (patch.object(db, "DB_PATH", Path(tmp.name) / "rag.db"),
                  patch.dict(os.environ, {"ACS_SENDER_ADDRESS": "noreply@citely.test", **self.env})):
            p.start()
            self.addCleanup(p.stop)
        db.init_db()
        throttle.reset()
        self.addCleanup(throttle.reset)
        self.service = Mock()
        self.service.begin_send.side_effect = lambda message: Poller()
        p = patch.object(mail, "_get_client", return_value=self.service)
        p.start()
        self.addCleanup(p.stop)
        self.addCleanup(mail.drain)

    def events(self, kind):
        return [dict(e) for e in db.list_events(types=[kind], limit=50)]

    def sent_to(self):
        return [c.args[0]["recipients"]["to"][0]["address"] for c in self.service.begin_send.call_args_list]


class BackgroundSendTest(QueueBase):
    def test_an_anonymous_send_returns_before_the_service_is_called(self):
        gate = threading.Event()
        self.service.begin_send.side_effect = lambda message: (gate.wait(5), Poller())[1]
        done = threading.Event()
        threading.Thread(target=lambda: (mail.send_signup_link_email("a@example.org", "https://x.test/#token=abc"), done.set()), daemon=True).start()
        self.assertTrue(done.wait(2), "the request waited for the email service")
        gate.set()
        mail.drain()
        self.assertEqual(self.sent_to(), ["a@example.org"])

    def test_a_refused_anonymous_send_does_not_fail_the_request_and_is_recorded(self):
        self.service.begin_send.side_effect = RuntimeError("sender not verified")
        mail.send_password_reset_email("a@example.org", "t" * 43)        # no exception
        mail.drain()
        [event] = self.events("email.failed")
        self.assertEqual(event["email"], "a@example.org")
        self.assertIn("sender not verified", event["detail"])

    def test_the_oauth_only_notice_never_waits_for_confirmation_on_the_request(self):
        poller = Poller()
        self.service.begin_send.side_effect = lambda message: poller
        mail.send_oauth_only_reset_notice("a@gmail.com")
        mail.drain()
        self.assertEqual(self.sent_to(), ["a@gmail.com"])

    def test_missing_configuration_still_fails_the_request(self):
        with patch.dict(os.environ, {"ACS_SENDER_ADDRESS": ""}):
            with self.assertRaises(RuntimeError):
                mail.send_signup_link_email("a@example.org", "https://x.test/#token=abc")

    def test_a_sign_in_code_is_still_handed_over_on_the_request(self):
        self.service.begin_send.side_effect = RuntimeError("sender not verified")
        with self.assertRaises(RuntimeError):
            mail.send_login_code_email("a@example.org", "123456")


class PerRecipientCapTest(QueueBase):
    env = {"EMAIL_PER_RECIPIENT_HOURLY": "3"}

    def test_one_inbox_gets_at_most_the_hourly_cap_however_it_is_spelled(self):
        refused = sum(not accepted(address) for address in ("a.b@gmail.com", "ab@gmail.com", "a.b+x@gmail.com", "A.B@gmail.com"))
        self.assertEqual(refused, 1)                                # said to the caller, so it withdraws the code
        mail.drain()
        self.assertEqual(len(self.sent_to()), 3)
        [event] = self.events("email.suppressed")
        self.assertIn("recipient", event["detail"])

    def test_sign_in_codes_over_the_cap_are_refused_so_the_caller_can_say_so(self):
        for _ in range(3):
            mail.send_login_code_email("a@example.org", "123456")
        with self.assertRaises(mail.EmailCapped):
            mail.send_login_code_email("a@example.org", "123456")


class AnonymousCapTest(QueueBase):
    env = {"EMAIL_ANONYMOUS_HOURLY": "2"}

    def test_anonymous_mail_stops_at_the_global_cap_but_sign_in_codes_still_go(self):
        self.assertEqual([accepted(f"person{i}@example.org") for i in range(4)], [True, True, False, False])
        mail.send_login_code_email("member@example.org", "654321")
        mail.drain()
        sent = self.sent_to()
        self.assertEqual(len([a for a in sent if a.startswith("person")]), 2)
        self.assertIn("member@example.org", sent)
        self.assertEqual(len(self.events("email.suppressed")), 2)


class AdminNoticeCapTest(QueueBase):
    env = {"EMAIL_ADMIN_NOTICES_HOURLY": "1"}

    def test_admin_notices_past_the_cap_are_skipped_and_reported_not_raised(self):
        outcomes = []
        for i in range(2):
            mail.send_new_account_review_email("owner@example.com", f"p{i}@example.org", "email", "https://x/",
                                               on_outcome=lambda sent, reason, mid: outcomes.append((sent, reason)))
        self.assertEqual(len(self.service.begin_send.call_args_list), 1)
        self.assertIn((False, mail.CAPPED_REASON), outcomes)


class QueueFullTest(QueueBase):
    env = {"EMAIL_QUEUE_MAX": "1"}

    def test_a_full_queue_drops_the_message_and_records_it(self):
        gate = threading.Event()
        self.addCleanup(gate.set)
        self.service.begin_send.side_effect = lambda message: (gate.wait(5), Poller())[1]
        results = [accepted(f"person{i}@example.org") for i in range(4)]
        self.assertIn(False, results)                               # a message that does not fit is refused, not lost silently
        gate.set()
        mail.drain()
        self.assertGreaterEqual(len([e for e in self.events("email.suppressed") if "queue" in e["detail"]]), 1)


from tests.test_review_signin import Base as SignInBase  # noqa: E402


class SignInCodeCapRouteTest(SignInBase):
    def test_a_capped_sign_in_code_is_a_clear_429_not_a_server_error(self):
        self.member()
        with patch("APP.main.otp_email.send_login_code_email", side_effect=mail.EmailCapped("per-recipient hourly cap")):
            r = self.login()
        self.assertEqual(r.status_code, 429)
        self.assertNotIn("Traceback", r.text)

    def test_a_capped_resend_is_a_429_and_does_not_hold_the_cooldown(self):
        self.member()
        ticket = self.login().json()["ticket"]
        throttle.reset()
        with patch("APP.main.otp_email.send_login_code_email", side_effect=mail.EmailCapped("per-recipient hourly cap")):
            self.assertEqual(self.client.post("/auth/login-code/resend", json={"ticket": ticket}).status_code, 429)
        self.assertEqual(self.client.post("/auth/login-code/resend", json={"ticket": ticket}).status_code, 200)


class SignInCodeBudgetTest(QueueBase):
    """Anonymous mail to an address, however much, never uses its sign-in code budget."""
    env = {"EMAIL_PER_RECIPIENT_HOURLY": "3"}

    def test_anonymous_mail_to_an_address_never_uses_its_sign_in_code_budget(self):
        for _ in range(5):                                         # a stranger keeps asking for resets
            mail.send_password_reset_email("judge@gmail.com", "t" * 43)
        mail.drain()
        self.assertEqual(len(self.sent_to()), 3)                   # the anonymous cap held
        mail.send_login_code_email("judge@gmail.com", "123456")     # the owner still gets a code
        self.assertEqual(len(self.sent_to()), 4)

    def test_the_caps_for_codes_and_anonymous_mail_are_separate_buckets(self):
        anonymous = mail._cap_rules("a@example.org", user_facing=True, anonymous=True, admin_notice=False)
        codes = mail._cap_rules("a@example.org", user_facing=True, anonymous=False, admin_notice=False)
        self.assertFalse({r[1] for r in anonymous} & {r[1] for r in codes})

    def test_a_refused_send_uses_no_cap_at_all(self):
        with patch.dict(os.environ, {"EMAIL_ANONYMOUS_HOURLY": "1", "EMAIL_PER_RECIPIENT_HOURLY": "10"}):
            self.assertTrue(accepted("first@example.org"))
            self.assertFalse(accepted("second@example.org"))        # over the anonymous cap: refused
            mail.drain()
            from limits import parse
            rule, key, _label = mail._cap_rules("second@example.org", user_facing=True, anonymous=True, admin_notice=False)[0]
            remaining = throttle._window.get_window_stats(parse(rule), throttle._NAMESPACE, *key).remaining
        self.assertEqual(remaining, 10)                            # its own per-recipient cap was not used
