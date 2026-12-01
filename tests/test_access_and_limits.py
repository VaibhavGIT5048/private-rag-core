"""Account protection, one-click approvals, the admin, and demo usage limits.

Isolated database, stubbed email, no real DNS or Cloudflare calls.
"""

import os
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from fastapi.testclient import TestClient

import APP.rag  # noqa: F401 — import order the app uses
from tests.test_rls import small_limits
from APP.accounts import access_control as ac
from APP import db
from APP.accounts import allowance, usage
from APP.auth import get_current_user
from APP.main import app, limiter
from tests.auth_helpers import signed_in_headers

STRONG = "Velvet-Harbor-73x"
SECRET = "test-only-secret-key-not-for-production"


class Isolated(unittest.TestCase):
    env: dict = {}

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        for p in (patch.object(db, "DB_PATH", Path(tmp.name) / "test.db"),
                  patch.dict(os.environ, {"JWT_SECRET_KEY": SECRET, "CITELY_APPROVED_EMAILS": "", "CITELY_ADMIN_EMAILS": "",
                                          "TURNSTILE_SECRET_KEY": "", "QUOTA_ENABLED": "false",
                                          "CITELY_DEMO_RECIPIENT": "citelyapp.tech@gmail.com",
                                          "ACS_SENDER_ADDRESS": "noreply@citely.test", **self.env}),
                  patch("APP.accounts.access_control._domain_receives_mail", return_value=True)):
            p.start()
            self.addCleanup(p.stop)
        db.init_db()
        limiter.reset()
        import APP.main as main_module
        main_module.throttle.reset()           # the resend cooldown is process-wide

        # Delivery callbacks write notification outcomes to this test's database.
        # Join them before restoring DB_PATH or removing its temporary directory.
        from APP.auth import email as email_module
        confirm = email_module._confirm_in_background
        deliveries = []

        def tracked_confirmation(*args, **kwargs):
            thread = confirm(*args, **kwargs)
            deliveries.append(thread)
            return thread

        confirmation_patch = patch.object(email_module, "_confirm_in_background", side_effect=tracked_confirmation)
        confirmation_patch.start()
        self.addCleanup(confirmation_patch.stop)

        def finish_deliveries():
            for thread in deliveries:
                thread.join(timeout=email_module.CONFIRM_TIMEOUT_SECONDS + 5)
                self.assertFalse(thread.is_alive(), "Email confirmation outlived the test database")

        self.addCleanup(finish_deliveries)


# --------------------------------------------------------------------------- #
# Rules
# --------------------------------------------------------------------------- #

class PasswordRulesTest(unittest.TestCase):
    def test_weak_passwords_are_refused_with_a_reason(self):
        cases = {
            "Short-1a": "at least 12",
            "alllowercaseletters": "Mix at least three",
            "Password2024!": "too common",
            "P@ssword12345": "too common",
            "Qwerty-Lane-88": "sequences",
            "Moon-aaaa-Field-7": "sequences",
            "Dragon-Fly-1234x": "sequences",
            "Jane.Doe-River-9": "email address",
        }
        for password, reason in cases.items():
            with self.subTest(password):
                problem = ac.password_problem(password, "jane.doe@gmail.com" if "Doe" in password else "x@y.com")
                self.assertIsNotNone(problem)
                self.assertIn(reason, problem)

    def test_strong_passwords_pass(self):
        for password in (STRONG, "Copper-Lantern-58q", "correct HORSE battery 9"):
            with self.subTest(password):
                self.assertIsNone(ac.password_problem(password, "someone@gmail.com"))


class EmailRulesTest(unittest.TestCase):
    def setUp(self):
        p = patch("APP.accounts.access_control._domain_receives_mail", return_value=True)
        p.start()
        self.addCleanup(p.stop)

    def test_malformed_addresses_are_refused(self):
        for bad in ("plainaddress", "a@b", "a..b@gmail.com", ".a@gmail.com", "a@-gmail.com", "a b@gmail.com", "x" * 65 + "@gmail.com"):
            with self.subTest(bad), self.assertRaises(ac.EmailRejected):
                ac.check_signup_email(bad)

    def test_disposable_domains_and_their_subdomains_are_refused(self):
        for bad in ("someone@mailinator.com", "x@yopmail.com", "y@10minutemail.com", "z@inbox.mailinator.com"):
            with self.subTest(bad), self.assertRaisesRegex(ac.EmailRejected, "Temporary or disposable"):
                ac.check_signup_email(bad)

    def test_real_providers_pass_and_are_normalized(self):
        self.assertEqual(ac.check_signup_email("  Person@Gmail.com "), "person@gmail.com")
        for ok in ("a@outlook.com", "b@proton.me", "c.d@solarion.ai"):
            self.assertEqual(ac.check_signup_email(ok), ok)

    def test_a_domain_that_receives_no_mail_is_refused(self):
        with patch("APP.accounts.access_control._domain_receives_mail", return_value=False):
            with self.assertRaisesRegex(ac.EmailRejected, "doesn't receive mail"):
                ac.check_signup_email("x@made-up-domain.com")

    def test_aliases_of_one_inbox_share_a_canonical_address(self):
        same = ["john.doe@gmail.com", "JohnDoe@gmail.com", "j.o.h.n.d.o.e+hackathon@gmail.com", "johndoe@googlemail.com"]
        self.assertEqual({ac.canonical_email(e) for e in same}, {"johndoe@gmail.com"})
        self.assertEqual(ac.canonical_email("first.last+x@outlook.com"), "first.last@outlook.com")   # dots matter outside Gmail


class TurnstileTest(unittest.TestCase):
    def test_off_unless_configured_and_fails_closed(self):
        with patch.dict(os.environ, {"TURNSTILE_SECRET_KEY": ""}):
            self.assertTrue(ac.turnstile_passed(None, None))
        with patch.dict(os.environ, {"TURNSTILE_SECRET_KEY": "s"}):
            self.assertFalse(ac.turnstile_passed(None, "1.2.3.4"))
            with patch("APP.accounts.access_control.httpx.post", return_value=Mock(json=lambda: {"success": True})) as post:
                self.assertTrue(ac.turnstile_passed("tok", "1.2.3.4"))
                self.assertEqual(post.call_args.kwargs["data"]["remoteip"], "1.2.3.4")
            with patch("APP.accounts.access_control.httpx.post", return_value=Mock(json=lambda: {"success": False})):
                self.assertFalse(ac.turnstile_passed("tok", None))
            with patch("APP.accounts.access_control.httpx.post", side_effect=OSError("unreachable")):
                self.assertFalse(ac.turnstile_passed("tok", None))


# --------------------------------------------------------------------------- #
# Sign-up, approvals and the admin over HTTP
# --------------------------------------------------------------------------- #

def _mail_client():
    client = Mock()
    client.begin_send.return_value.result.return_value = {"status": "Succeeded"}
    return client


class SignupApiTest(Isolated):
    env = {"CITELY_ADMIN_EMAILS": "citelyapp.tech@gmail.com"}

    def setUp(self):
        super().setUp()
        self.client = TestClient(app)
        p = patch("APP.main.otp_email.send_signup_link_email")
        self.sent = p.start()
        self.addCleanup(p.stop)

    def signup(self, email, **extra):
        return self.client.post("/auth/signup", json={"email": email, **extra})

    def last_token(self):
        return self.sent.call_args.args[1].split("#token=", 1)[1]

    def complete(self, password=STRONG):
        return self.client.post("/auth/signup/complete", json={"token": self.last_token(), "password": password})

    def test_unapproved_people_can_sign_up_and_no_account_exists_before_the_link(self):
        # Review mode: anyone may sign up; the account will start pending.
        self.assertEqual(self.signup("judge@example.org").status_code, 201)
        self.assertIsNone(db.get_user_by_email("judge@example.org"))

    def test_a_bad_email_is_refused_before_anything_else_and_a_weak_password_when_the_link_is_used(self):
        db.approve_access("judge@example.org")
        r = self.signup("judge@mailinator.com")
        self.assertEqual((r.status_code, "disposable" in r.json()["detail"]), (400, True))
        self.sent.assert_not_called()
        self.assertEqual(self.signup("judge@example.org").status_code, 201)
        r = self.complete("password123")
        self.assertEqual(r.status_code, 400)
        self.assertIn("characters", r.json()["detail"])
        self.assertIsNone(db.get_user_by_email("judge@example.org"))

    def test_the_admin_needs_no_approval(self):
        with patch.dict(os.environ, {"CITELY_ADMIN_EMAILS": "admin@citely-test.org"}):
            self.assertEqual(self.signup("admin@citely-test.org").status_code, 201)
        self.sent.assert_called_once()

    def test_personal_addresses_sign_up_with_google_or_github(self):
        r = self.signup("john.doe@gmail.com")
        self.assertEqual(r.status_code, 400)
        self.assertIn("Google or GitHub", r.json()["detail"])
        self.sent.assert_not_called()
        with db._connect() as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM email_links").fetchone()[0], 0)

    def test_temporary_addresses_are_refused_before_any_link(self):
        r = self.signup("sociro8819@calirona.com")
        self.assertEqual(r.status_code, 400)
        self.assertIn("Temporary or disposable", r.json()["detail"])
        self.sent.assert_not_called()

    def test_one_inbox_cannot_hold_two_accounts(self):
        db.approve_access("john.doe@example.org")
        self.assertEqual(self.signup("john.doe@example.org").status_code, 201)
        self.assertEqual(self.complete().status_code, 200)
        self.sent.reset_mock()
        r = self.signup("john.doe+again@example.org")
        self.assertEqual(r.status_code, 201)               # same answer, so it can't probe which inboxes exist
        self.sent.assert_not_called()                      # but no link, and no second account
        with db._connect() as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM users").fetchone()[0], 1)

    def test_pressing_sign_up_twice_at_once_sends_one_link(self):
        db.approve_access("judge@example.org")
        results = []
        threads = [threading.Thread(target=lambda: results.append(self.signup("judge@example.org").status_code)) for _ in range(4)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(results, [201] * 4)
        with db._connect() as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM users").fetchone()[0], 0)            # none until the link is used
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM email_links").fetchone()[0], 1)
        self.assertEqual(self.sent.call_count, 1)

    def test_the_bot_check_is_required_when_configured(self):
        db.approve_access("judge@example.org")
        with patch.dict(os.environ, {"TURNSTILE_SECRET_KEY": "s"}):
            self.assertEqual(self.signup("judge@example.org").status_code, 400)
            with patch("APP.accounts.access_control.httpx.post", return_value=Mock(json=lambda: {"success": True})):
                self.assertEqual(self.signup("judge@example.org", turnstile_token="ok").status_code, 201)

    def test_the_link_and_sign_in_work_however_the_address_is_spelled(self):
        db.approve_access("john.doe@example.org")
        self.signup("John.Doe@Example.org")
        r = self.complete()
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["email"], "john.doe@example.org")
        r = self.client.post("/auth/login", json={"email": "john.doe+work@example.org", "password": STRONG})
        self.assertEqual(r.status_code, 200)

    def test_resetting_to_a_weak_password_is_refused(self):
        # With a valid link: before the link checks out, every failure answers the
        # same (tests/test_reset_password_route.py), so this says nothing about an address.
        from APP import auth
        uid = db.create_user("member@example.org", email_verified=True)
        token = auth.generate_reset_token()
        db.create_password_reset_token(uid, auth.hash_reset_token(token))
        r = self.client.post("/auth/reset-password", json={"email": "member@example.org", "token": token, "new_password": "short"})
        self.assertEqual(r.status_code, 400)
        self.assertIn("characters", r.json()["detail"])


class DemoRequestEmailTest(Isolated):
    def setUp(self):
        super().setUp()
        self.client = TestClient(app)
        self.mail = _mail_client()
        for target in ("APP.accounts.demo_access.mail._get_client", "APP.main.otp_email._get_client"):
            p = patch(target, return_value=self.mail)
            p.start()
            self.addCleanup(p.stop)
        p = patch("APP.main.otp_email.send_signup_link_email")
        p.start()
        self.addCleanup(p.stop)

    def request_access(self):
        """Sends a demo request and checks the admin was emailed."""
        r = self.client.post("/demo-requests", json={"name": "Judge", "email": "judge@example.org", "phone": "+91 9876543210", "comment": "Hackathon judging"})
        self.assertEqual(r.status_code, 202)
        message = self.mail.begin_send.call_args.args[0]
        self.assertEqual(message["recipients"]["to"], [{"address": "citelyapp.tech@gmail.com"}])

    def test_the_request_email_links_straight_to_the_admin_console(self):
        with patch.dict(os.environ, {"APP_PUBLIC_URL": "https://dev.citelyapp.tech/"}):
            self.request_access()
        message = self.mail.begin_send.call_args.args[0]
        self.assertIn("https://admin.citelyapp.tech/#dev/requests", message["content"]["plainText"])
        self.assertIn("https://admin.citelyapp.tech/#dev/requests", message["content"]["html"])
        self.assertNotIn("/approve/?token=", message["content"]["plainText"])
        self.assertNotIn("azurecontainerapps", message["content"]["html"])

    def test_temporary_addresses_cannot_request_a_demo(self):
        r = self.client.post("/demo-requests", json={"name": "X", "email": "sociro8819@calirona.com", "phone": "+91 9876543210", "comment": "hi"})
        self.assertEqual(r.status_code, 400)
        self.assertIn("Temporary or disposable", r.json()["detail"])
        self.mail.begin_send.assert_not_called()
        self.assertEqual(db.list_demo_requests(None), [])

# --------------------------------------------------------------------------- #
# Usage limits
# --------------------------------------------------------------------------- #

class UsageLimitsTest(Isolated):
    env = {"QUOTA_ENABLED": "true", "CITELY_ADMIN_EMAILS": "citelyapp.tech@gmail.com"}

    def setUp(self):
        super().setUp()
        small_limits(self)                                # counted against the small test plan (tests/test_rls.py)
        self.user = db.get_user_by_id(db.create_user("judge@example.org", email_verified=True))

    def spend(self, user=None, feature="question", *, now=None):
        from uuid import uuid4
        from APP.ai import gateway

        user = user or self.user
        user_id = user["id"]
        points = 100 if feature == "question" else 0
        with gateway.call(gateway.Context(user_id, user_id, str(uuid4())), feature, points=points,
                          now=now, site_limited=usage.is_limited(user)) as call:
            call.settle(charged_points=points)

    def test_the_personal_day_budget_refuses_the_next_question(self):
        from APP.ai import gateway

        # Case A replaced the five lifetime requests with 400 points daily.
        for _ in range(4):
            self.spend()
        with self.assertRaises(gateway.Refused) as caught:
            self.spend()
        self.assertEqual(caught.exception.key, "credits_per_5_hours")

    def test_daily_limit_across_everyone(self):
        from datetime import datetime, timedelta, timezone
        from APP.ai import gateway

        now = datetime.now(timezone.utc)
        others = [db.get_user_by_id(db.create_user(f"p{i}@example.org", email_verified=True)) for i in range(10)]
        for user in others:
            self.spend(user, "upload", now=now)
        with self.assertRaises(gateway.Refused) as caught:
            self.spend(feature="upload", now=now)
        self.assertEqual(caught.exception.key, "uploads_per_day")
        self.spend(feature="upload", now=now + timedelta(days=1))

    def test_simultaneous_requests_never_exceed_a_limit(self):
        from APP.ai import gateway

        db.set_override(self.user["id"], "max_concurrent_ai", 20, "tests", "isolate the points budget")
        granted = []

        def ask():
            try:
                self.spend()
                granted.append(1)
            except gateway.Refused:
                pass
        threads = [threading.Thread(target=ask) for _ in range(20)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(len(granted), 4)

    def test_released_uses_come_back(self):
        from APP.ai import gateway

        user_id = self.user["id"]
        with self.assertRaisesRegex(RuntimeError, "before the call"), gateway.call(
            gateway.Context(user_id, user_id, "no-call"), "question", points=100, site_limited=True
        ):
            raise RuntimeError("before the call")
        self.assertEqual(db.ledger_balance(user_id, allowance.windows()["day_start"])["units"], 0)

    def test_internal_is_unlimited_and_site_caps_can_be_disabled_independently(self):
        admin = db.get_user_by_id(db.create_user("citelyapp.tech@gmail.com", email_verified=True))
        for _ in range(22):
            self.spend(admin)
        self.assertFalse(usage.snapshot(admin)["limited"])
        self.assertEqual(usage.snapshot(admin)["storage"]["used_bytes"], 0)
        with patch.dict(os.environ, {"QUOTA_ENABLED": "false"}):
            self.spend(feature="upload")
        self.assertEqual(db.ledger_pool_usage(allowance.windows()["day_start"])["site"]["upload"], 0)
        self.assertTrue(usage.snapshot(self.user)["limited"])

    def test_page_counts_come_from_the_file_without_parsing(self):
        from io import BytesIO
        from pypdf import PdfWriter
        writer = PdfWriter()
        for _ in range(31):
            writer.add_blank_page(width=200, height=200)
        buffer = BytesIO()
        writer.write(buffer)
        self.assertEqual(usage.page_count(buffer.getvalue(), "big.pdf"), 31)
        fixtures = Path(__file__).resolve().parents[1] / "Citely-Modernist-Next-Final" / "tests" / "fixtures"
        self.assertEqual(usage.page_count((fixtures / "pptx" / "atlas_board_update.pptx").read_bytes(), "a.pptx"), 8)
        self.assertEqual(usage.page_count((fixtures / "xlsx" / "northwind_operations.xlsx").read_bytes(), "n.xlsx"), 5)
        self.assertIsNone(usage.page_count(b"not a zip", "x.docx"))


class UsageApiTest(Isolated):
    env = {"QUOTA_ENABLED": "true", "CITELY_ADMIN_EMAILS": "citelyapp.tech@gmail.com"}

    def setUp(self):
        super().setUp()
        small_limits(self)                                # counted against the small test plan (tests/test_rls.py)
        self.user = db.get_user_by_id(db.create_user("judge@example.org", email_verified=True))
        from APP.schemas import QueryResponse
        self.service = Mock()
        def answer(*args):
            from APP.ai import meter

            usage.paid()
            meter.current().add("answer", 4000, 350, True)
            return QueryResponse(request_id="r", answer="ok", sources=[], model="m", collection_name="c")

        self.service.answer.side_effect = answer
        p = patch.object(app.state, "rag_service", self.service, create=True)
        p.start()
        self.addCleanup(p.stop)
        app.dependency_overrides[get_current_user] = lambda: self.user
        self.addCleanup(app.dependency_overrides.clear)
        self.client = TestClient(app, headers=signed_in_headers(self, self.user["id"]))
        self.document = db.create_document(self.user["id"], "report.pdf", pages=1)

    def ask(self):
        return self.client.post("/query", json={"document_id": self.document, "question": "What?"})

    def test_four_median_questions_then_the_daily_reset_message(self):
        for _ in range(4):
            self.assertEqual(self.ask().status_code, 200)
        response = self.ask()
        self.assertEqual(response.status_code, 429)
        self.assertIn("your 5-hour question limit", response.json()["detail"])
        self.assertEqual(response.headers["X-Citely-Limit"], "credits_per_5_hours")
        self.assertEqual(self.service.answer.call_count, 4)

    def test_a_question_that_fails_does_not_count(self):
        self.service.answer.side_effect = RuntimeError("model unavailable")
        self.assertEqual(self.ask().status_code, 422)
        self.assertEqual(self.client.get("/me/usage").json()["questions"]["used"], 0)

    def test_usage_endpoint(self):
        self.ask()
        body = self.client.get("/me/usage").json()
        self.assertEqual(body["questions"], {"used": 1, "limit": 4, "remaining": 3, "daily_exhausted": False})
        self.assertEqual((body["uploads"]["remaining"], body["max_upload_mb"], body["max_pages"]), (5, 10, 30))

    def test_uploads_count_once_and_failed_ones_come_back(self):
        from APP import main as main_module

        self.service.ingest.return_value = SimpleNamespace(
            file_type="txt", pages=1, model_dump=lambda: {"document_id": "doc", "pages": 1}
        )
        workspace = self.user["id"]
        def used():
            return db.ledger_balance(workspace, allowance.windows()["day_start"], feature="upload")["units"]

        def send(key):
            return self.client.post("/ingest/async", data={"client_upload_id": key},
                                    files={"file": ("a.txt", b"hello world " * 20, "text/plain")})

        with patch.object(main_module._ingest_pool, "submit", side_effect=lambda run: run()):
            self.assertEqual(send("row-1").status_code, 202)
            self.assertEqual(send("row-1").status_code, 202)
            self.assertEqual((used(), self.service.ingest.call_count), (1, 1))
            self.service.ingest.side_effect = RuntimeError("parse failed")
            self.assertEqual(send("row-2").status_code, 202)
        self.assertEqual(used(), 1)

    def test_oversized_files_and_documents_are_refused_before_any_work(self):
        r = self.client.post("/ingest/async", files={"file": ("big.txt", b"x" * (11 * 1024 * 1024), "text/plain")})
        self.assertEqual(r.status_code, 413)
        self.assertIn("up to 10 MB", r.json()["detail"])
        from io import BytesIO
        from pypdf import PdfWriter
        writer = PdfWriter()
        for _ in range(31):
            writer.add_blank_page(width=200, height=200)
        buffer = BytesIO()
        writer.write(buffer)
        r = self.client.post("/ingest/async", files={"file": ("long.pdf", buffer.getvalue(), "application/pdf")})
        self.assertEqual(r.status_code, 413)
        self.assertIn("up to 30 pages", r.json()["detail"])
        self.service.ingest.assert_not_called()
        self.assertEqual(db.ledger_balance(self.user["id"], allowance.windows()["day_start"], feature="upload")["units"], 0)

    def test_the_admin_is_never_limited(self):
        self.user = db.get_user_by_id(db.create_user("citelyapp.tech@gmail.com", email_verified=True))
        self.document = db.create_document(self.user["id"], "report.pdf", pages=1)      # the admin's own
        for _ in range(8):
            self.assertEqual(self.ask().status_code, 200)
        snapshot = self.client.get("/me/usage").json()
        self.assertFalse(snapshot["limited"])
        self.assertEqual(snapshot["storage"]["remaining_bytes"], snapshot["storage"]["limit_bytes"])


if __name__ == "__main__":
    unittest.main()
