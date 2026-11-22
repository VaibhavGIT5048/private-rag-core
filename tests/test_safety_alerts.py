"""Story 3.3, T3.3.5: hourly alerts (site spend, one person's spend, sign-ups, one address's paid-call attempts) and the alert email.

State design: docs/STATE-REGISTER-3.3.md section 3. Real PostgreSQL schema; the email service is a stub (self.mail)."""
import gc
import json
import logging
import threading
import time
from pathlib import Path
from datetime import datetime, timedelta, timezone
from unittest import mock
from unittest.mock import patch

import APP.main as main_module
from APP import db
from APP.ai import gateway
from APP.auth import email_templates as t
from APP.ops import alerts, throttle
from tests.safety_helpers import SafetyBase, owner_rows

# 1 INR = 10,000 micro-USD in the test pilot
SITE_LINE = 400_000          # 40 INR
USER_LINE = 250_000          # 25 INR
HOUR = datetime(2026, 11, 22, 14, 20, tzinfo=timezone.utc)


class SiteSpendPerHour(SafetyBase):
    def test_under_the_line_is_quiet_and_the_line_alerts_once_per_hour(self):
        self.spend(SITE_LINE - 1, when=HOUR - timedelta(minutes=5), anonymous=True)
        self.assertFalse(alerts.check_site_spend(HOUR))
        self.spend(1, when=HOUR - timedelta(minutes=4), anonymous=True)
        self.assertTrue(alerts.check_site_spend(HOUR))
        self.assertFalse(alerts.check_site_spend(HOUR + timedelta(minutes=10)))          # the same clock hour: already told
        self.assertEqual(self.subjects(), ["Citely alert: spend spike"])
        self.assertEqual(self.marks("spend_spike"), [("spend_spike", "2026-11-22T14")])

    def test_spend_in_earlier_hours_does_not_count_and_the_next_hour_alerts_again(self):
        self.spend(SITE_LINE, when=HOUR - timedelta(hours=1, minutes=1), anonymous=True)
        self.assertFalse(alerts.check_site_spend(HOUR))
        self.spend(SITE_LINE, when=HOUR, anonymous=True)
        self.assertTrue(alerts.check_site_spend(HOUR))
        self.spend(SITE_LINE, when=HOUR + timedelta(hours=1), anonymous=True)
        self.assertTrue(alerts.check_site_spend(HOUR + timedelta(hours=1, minutes=5)))
        self.assertEqual(self.mail.call_count, 2)

    def test_released_spend_is_not_spend(self):
        self.spend(SITE_LINE * 3, when=HOUR, state="released")
        self.assertFalse(alerts.check_site_spend(HOUR))

    def test_two_evaluators_at_once_send_one_email(self):
        self.spend(SITE_LINE, when=HOUR)
        gate, results = threading.Barrier(6), []

        def run():
            gate.wait(timeout=10)
            results.append(alerts.check_site_spend(HOUR))

        threads = [threading.Thread(target=run) for _ in range(6)]
        [x.start() for x in threads]
        [x.join(timeout=30) for x in threads]
        self.assertEqual(results.count(True), 1)
        self.assertEqual(self.mail.call_count, 1)

    def test_the_line_comes_from_a_setting(self):
        self.spend(SITE_LINE // 4, when=HOUR)
        with patch.dict("os.environ", {"CITELY_ALERT_SPEND_HOUR_INR": "10"}):
            self.assertTrue(alerts.check_site_spend(HOUR))

    def test_without_an_exchange_rate_there_is_nothing_to_compare_and_it_says_so_in_the_log(self):
        self.spend(SITE_LINE * 5, when=HOUR)
        with patch.dict("os.environ", {"CITELY_AZURE_PILOT_INR_PER_USD": ""}), self.assertLogs(level=logging.WARNING) as logs:
            self.assertFalse(alerts.check_site_spend(HOUR))
        self.assertTrue(any("exchange" in r.getMessage() for r in logs.records))


class OnePersonsSpendPerHour(SafetyBase):
    def test_one_person_over_the_line_alerts_once_and_names_them(self):
        self.spend(USER_LINE - 1, user=self.free_user, when=HOUR)
        other = self.user("second@example.org")
        self.spend(USER_LINE - 1, user=other, when=HOUR)                  # two people each under the line: together over, not an alert
        self.assertFalse(alerts.check_user_spend(HOUR))
        self.spend(1, user=self.free_user, when=HOUR)
        self.assertTrue(alerts.check_user_spend(HOUR))
        self.assertFalse(alerts.check_user_spend(HOUR))
        self.assertEqual(self.subjects(), ["Citely alert: user spend spike"])
        self.assertIn(self.free_user["email"], self.mail.call_args.args[2])
        self.assertNotIn("second@example.org", self.mail.call_args.args[2])

    def test_spend_with_no_person_on_it_is_not_one_persons_spend(self):
        self.spend(USER_LINE * 4, anonymous=True, when=HOUR)
        self.assertFalse(alerts.check_user_spend(HOUR))


class SignUpsPerHour(SafetyBase):
    made = 0

    def make(self, n):
        for _ in range(n):
            type(self).made += 1
            db.create_user(f"burst{self.made}@example.org", email_verified=True)

    def test_a_spike_alerts_once_per_hour(self):
        have = owner_rows("SELECT COUNT(*) FROM users")[0][0]
        self.make(19 - have)
        now = datetime.now(timezone.utc)
        self.assertFalse(alerts.check_signups(now))
        self.make(1)
        self.assertTrue(alerts.check_signups(now))
        self.make(5)
        self.assertFalse(alerts.check_signups(now))
        self.assertEqual(self.subjects(), ["Citely alert: sign-up spike"])
        self.assertTrue(alerts.check_signups(now + timedelta(hours=1)) is False)       # the new hour has none yet

    def test_the_sign_up_itself_triggers_the_check(self):
        """Over the real route: the 20th account made in the hour sends the alert, the 21st sends nothing more."""
        have = owner_rows("SELECT COUNT(*) FROM users")[0][0]
        self.make(19 - have)
        self.assertEqual(self.mail.call_count, 0)
        for n in (1, 2):
            address = f"route{n}@example.org"
            db.approve_access(address)
            with patch("APP.main.otp_email.send_signup_link_email", side_effect=lambda to, url: self.sent_links.append(("signup", url))):
                self.assertEqual(self.client.post("/auth/signup", json={"email": address}).status_code, 201)
            token = self.sent_links[-1][1].split("#token=", 1)[1]
            self.assertEqual(self.client.post("/auth/signup/complete", json={"token": token, "password": "Velvet-Harbor-73x"}).status_code, 200)
        self.assertEqual([s for s in self.subjects() if s == "Citely alert: sign-up spike"], ["Citely alert: sign-up spike"])


class PaidCallAttemptsFromOneAddress(SafetyBase):
    def setUp(self):
        super().setUp()
        throttle.reset()
        self.addCleanup(throttle.reset)

    def attempt(self, address="203.0.113.7", n=1):
        token = alerts.CLIENT.set(throttle.private(address))
        try:
            for _ in range(n):
                alerts.count_ip_call()
        finally:
            alerts.CLIENT.reset(token)

    def test_the_line_alerts_exactly_once_and_more_calls_do_not_repeat_it(self):
        self.attempt(n=199)
        self.assertEqual(self.mail.call_count, 0)
        self.attempt(n=1)
        self.assertEqual(self.subjects(), ["Citely alert: one address, many requests"])
        self.attempt(n=50)
        self.assertEqual(self.mail.call_count, 1)

    def test_another_address_has_its_own_count_but_the_hour_has_one_email(self):
        self.attempt("203.0.113.7", 200)
        self.attempt("198.51.100.9", 199)
        self.assertEqual(self.mail.call_count, 1)
        self.attempt("198.51.100.9", 1)
        self.assertEqual(self.mail.call_count, 1)                           # one email per alert kind per hour

    def test_no_raw_address_is_stored_or_logged_and_the_count_expires_after_two_hours(self):
        with self.assertLogs(level=logging.DEBUG) as logs:
            logging.getLogger().debug("keep the capture open")
            self.attempt("203.0.113.7", 3)
        inner = getattr(throttle._storage, "storage", None)
        keys = [k.decode() if isinstance(k, bytes) else k for k in (inner.keys("*") if hasattr(inner, "lock") else list(inner.keys()))]
        ours = [k for k in keys if "ipcalls" in k]
        self.assertEqual(len(ours), 1)
        self.assertNotIn("203.0.113.7", " ".join(keys) + " ".join(r.getMessage() for r in logs.records))
        self.assertNotIn("203.0.113.7", json.dumps(owner_rows("SELECT * FROM events")))
        remaining = throttle._storage.get_expiry(ours[0].removeprefix("LIMITS:")) - time.time()
        self.assertTrue(7000 < remaining <= 7200, remaining)

    def test_a_request_with_no_address_is_not_counted_and_a_store_failure_is_logged_not_raised(self):
        alerts.count_ip_call()                                              # no address bound: background work
        with patch.object(throttle, "count", side_effect=ConnectionError("redis down")), patch("APP.ops.metrics.incr") as counter, \
                self.assertLogs(level=logging.ERROR):
            token = alerts.CLIENT.set(throttle.private("203.0.113.7"))
            try:
                alerts.count_ip_call()                                      # must not fail the paid call
            finally:
                alerts.CLIENT.reset(token)
        counter.assert_any_call("safety.evaluate_failed", where="ip_counter")

    def test_the_gateway_counts_every_admission_attempt_including_refused_ones(self):
        db.update_plan("free", {"credits_per_day": 10}, "admin", "tight")
        token = alerts.CLIENT.set(throttle.private("203.0.113.7"))
        try:
            with patch.object(alerts, "count_ip_call", wraps=alerts.count_ip_call) as counted:
                for i in range(3):
                    try:
                        with gateway.call(self.ctx(request=f"g{i}"), "question", points=10) as handle:
                            handle.paid()
                            handle.settle(charged_points=10)
                    except gateway.Refused:
                        pass
        finally:
            alerts.CLIENT.reset(token)
        self.assertEqual(counted.call_count, 3)

    def test_large_document_hammering_is_stopped_by_the_existing_caps_and_counted_by_the_address_alert(self):
        """Over the real route, one address: the document cap refuses the later uploads, and the address alert fires once."""
        from APP.accounts import entitlements
        self.assertEqual(entitlements.effective(self.free_user["id"])["uploads"], 10)
        big = b"A large document line. " * 40_000           # about 900 KB, under the 10 MB size cap
        statuses = []
        with patch.dict("os.environ", {"CITELY_ALERT_IP_CALLS_HOUR": "6"}), patch.object(main_module._ingest_pool, "submit", return_value=None):
            for i in range(14):
                r = self.client.post("/ingest/async", headers=self.headers(self.free_user), data={"client_upload_id": f"big-{i}-{'x' * 8}"},
                                     files={"file": (f"big{i}.txt", big, "text/plain")})
                statuses.append(r.status_code)
        gc.collect()        # the uploads were never run: let their abandoned admissions release now, while the database still exists
        self.assertIn(202, statuses)
        self.assertIn(429, statuses, "the document cap never stopped the hammering")
        self.assertLessEqual(statuses.count(202), 10)
        self.assertEqual(self.subjects().count("Citely alert: one address, many requests"), 1)


class ThePeriodicTick(SafetyBase):
    def test_the_tick_runs_every_evaluator_and_one_failing_never_stops_the_others(self):
        self.spend(190_000, user=self.admin_user)                         # puts the budget over the free-pause line
        with patch.object(alerts, "check_site_spend", side_effect=RuntimeError("boom")), patch("APP.ops.metrics.incr") as counter, \
                self.assertLogs(level=logging.ERROR):
            alerts.tick(datetime.now(timezone.utc))
        counter.assert_any_call("safety.evaluate_failed", where="site_spend")
        self.assertEqual(db.budget_row()["state"], "paused_free")         # the budget evaluator after the failing one still ran

    def test_the_request_counter_thread_runs_the_tick(self):
        from APP.ops import activity
        ran = threading.Event()
        counter = activity.RequestCounter()
        counter.start(0.05, on_tick=ran.set)
        try:
            self.assertTrue(ran.wait(5))
        finally:
            counter.stop()

    def test_the_app_starts_the_counter_with_the_alert_tick(self):
        source = (Path(__file__).resolve().parent.parent / "APP" / "main.py").read_text()
        self.assertRegex(source, r"requests_counter\.start\(.*on_tick=alerts\.tick")


class TheAlertEmail(SafetyBase):
    FACTS = [("Spend this hour", "42 INR"), ("Line", "40 INR")]

    def test_every_alert_has_a_fixed_subject_a_plain_and_an_html_part(self):
        self.assertEqual(sorted(t.SAFETY_ALERT_SUBJECTS), ["budget_paused", "budget_warning", "ip_calls", "signup_spike", "spend_spike",
                                                          "test", "user_spend_spike"])
        self.assertEqual(sorted(t.SAFETY_ALERT_SUBJECTS.values()), sorted([
            "Citely alert: budget warning", "Citely alert: budget paused for free users", "Citely alert: spend spike",
            "Citely alert: user spend spike", "Citely alert: sign-up spike", "Citely alert: one address, many requests",
            "Test: Citely alert"]))
        for kind in t.SAFETY_ALERT_SUBJECTS:
            plain = t.safety_alert_plaintext(kind, self.FACTS, admin_url="https://admin.citelyapp.tech/#dev/safety")
            html = t.safety_alert_html(kind, self.FACTS, admin_url="https://admin.citelyapp.tech/#dev/safety")
            self.assertIn("42 INR", plain)
            self.assertIn("42 INR", html)
            self.assertIn("admin.citelyapp.tech", html)
            self.assertIn("<html", html.lower())

    def test_everything_typed_is_escaped_and_cannot_reach_the_subject(self):
        evil = '<script>alert(1)</script>"><img src=x onerror=1>‮evil'
        facts = [("Person", evil), ("<b>label</b>", "x")]
        html = t.safety_alert_html("user_spend_spike", facts, admin_url='https://x.example/"><script>1</script>')
        self.assertNotIn("<script>", html)
        self.assertNotIn("<img src=x", html)
        self.assertNotIn("<b>label</b>", html)
        self.assertIn("&lt;script&gt;", html)
        plain = t.safety_alert_plaintext("user_spend_spike", facts, admin_url="https://x.example/")
        self.assertNotIn("‮", plain)
        self.assertEqual(self.mail.call_count, 0)

    def test_it_goes_through_the_admin_notice_path_with_its_cap_and_delivery_record(self):
        self.spend(SITE_LINE, when=HOUR)
        alerts.check_site_spend(HOUR)
        call = self.mail.call_args
        self.assertEqual(call.args[0], self.admin_user["email"])
        self.assertTrue(call.kwargs["admin_notice"])
        call.kwargs["on_outcome"](True, None, "msg-1")
        self.assertEqual([json.loads(d)["kind"] for (d,) in owner_rows("SELECT detail FROM events WHERE type = 'admin.notified'")], ["safety alert"])

    def test_with_no_admin_address_the_failure_is_recorded_not_silent(self):
        self.spend(SITE_LINE, when=HOUR)
        with patch.dict("os.environ", {"CITELY_DEMO_RECIPIENT": ""}):
            alerts.check_site_spend(HOUR)
        failed = [json.loads(d) for (d,) in owner_rows("SELECT detail FROM events WHERE type = 'admin.notified'")]
        self.assertEqual([f["outcome"] for f in failed], ["failed"])


class MarksAreKeptAWeek(SafetyBase):
    def test_marks_older_than_seven_days_are_deleted_by_the_next_claim(self):
        with db._connect(owner=True) as conn:
            conn.execute("INSERT INTO alert_marks (kind, bucket, created_at) VALUES ('old', 'b', now() - interval '8 days'), "
                         "('recent', 'b', now() - interval '6 days')")
        self.assertTrue(db.alert_mark("fresh", "bucket"))
        self.assertEqual(sorted(k for k, _ in self.marks()), ["fresh", "recent"])

    def test_a_second_claim_of_the_same_kind_and_bucket_is_refused(self):
        self.assertTrue(db.alert_mark("k", "b"))
        self.assertFalse(db.alert_mark("k", "b"))
        self.assertTrue(db.alert_mark("k", "b2"))
