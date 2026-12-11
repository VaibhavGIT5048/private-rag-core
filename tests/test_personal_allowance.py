"""T3.2.7.1b: personal workspaces use the same live allowance as teams."""
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from io import BytesIO
from unittest.mock import patch

from pypdf import PdfWriter

from APP import db
from APP import main as main_module
from APP.accounts import allowance
from APP.rag import originals
from tests.test_query_metering import Metering
from tests.test_rate_limits import rows


class PersonalAllowance(Metering):
    def setUp(self):
        super().setUp()
        self.service.ingest.return_value.model_dump.return_value = {"document_id": "uploaded", "pages": 1}

    def upload(self, raw=b"A document to be added. " * 30, filename="document.txt"):
        return self.client.post(
            "/ingest/async", headers=self.headers(self.member),
            files={"file": (filename, raw, "application/octet-stream")},
        )

    def assert_refused(self, response, status, key):
        self.assertEqual(response.status_code, status, response.text)
        body = response.json()
        self.assertEqual(set(body), {"detail", "limit_key", "retry_after_seconds", "resets_at", "plan"})
        self.assertEqual((response.headers["X-Citely-Limit"], body["limit_key"], body["plan"]), (key, key, "free"))
        self.assertTrue(body["detail"])

    def test_the_eleventh_personal_document_is_refused_before_enqueue(self):
        for number in range(9):
            db.create_document(self.member["id"], f"existing-{number}.txt", pages=1)
        self.assert_refused(self.upload(), 429, "documents")
        self.service.ingest.assert_not_called()

    def test_a_personal_workspace_holding_300_pages_cannot_add_another_page(self):
        db.create_document(self.member["id"], "existing.pdf", pages=300)
        pdf = PdfWriter()
        pdf.add_blank_page(width=100, height=100)
        raw = BytesIO()
        pdf.write(raw)
        self.assert_refused(self.upload(raw.getvalue(), "one.pdf"), 429, "pages_held")
        self.service.ingest.assert_not_called()

    def test_personal_storage_at_100_mb_refuses_the_next_upload(self):
        workspace = self.member["id"]
        db.reserve_storage(workspace, "", 100 * 1024 * 1024, 100 * 1024 * 1024)
        with patch.object(originals, "ORIGINALS_ENABLED", True):
            self.assert_refused(self.upload(), 413, "storage")
        self.service.ingest.assert_not_called()

    def test_the_personal_question_cannot_reserve_a_401st_point(self):
        self.spend(400)
        self.assert_refused(self.ask(), 429, "credits_per_5_hours")
        self.service.answer.assert_not_called()
        self.assertEqual(self.reserved(), [])

    def test_a_personal_workspace_refuses_the_twenty_first_question_in_an_hour(self):
        workspace = self.member["id"]
        recent = datetime.now(timezone.utc) - timedelta(minutes=1)
        for number in range(20):
            entry = db.ledger_reserve(workspace, workspace, "question", f"historic-{number}", 0, 1, 0, 600, now=recent)
            db.ledger_settle(entry["id"], 1, 0, 0, 0, 0, False)
        self.assert_refused(self.ask(), 429, "questions_per_hour")
        self.service.answer.assert_not_called()

    def test_a_question_and_upload_use_only_the_ledger(self):
        before = [rows(f"SELECT * FROM {table}") for table in ("usage_totals", "usage_daily", "usage_account_daily")]
        with patch.object(main_module._ingest_pool, "submit", side_effect=lambda run: run()):
            self.assertEqual(self.ask().status_code, 200)
            self.assertEqual(self.upload().status_code, 202)
        after = [rows(f"SELECT * FROM {table}") for table in ("usage_totals", "usage_daily", "usage_account_daily")]
        self.assertEqual(after, before)
        self.assertEqual([entry["state"] for entry in self.entries(self.member["id"], "upload")], ["settled"])

    def test_two_personal_uploads_with_one_slot_have_one_winner(self):
        for number in range(8):
            db.create_document(self.member["id"], f"existing-{number}.txt", pages=1)
        barrier = threading.Barrier(2, timeout=10)
        queued = []

        def upload(number):
            barrier.wait()
            return self.upload(filename=f"new-{number}.txt")

        with patch.object(main_module._ingest_pool, "submit", side_effect=queued.append):
            try:
                with ThreadPoolExecutor(max_workers=2) as workers:
                    replies = list(workers.map(upload, range(2)))
                self.assertEqual(sorted(response.status_code for response in replies), [202, 429])
                self.assert_refused(next(response for response in replies if response.status_code == 429), 429, "documents")
            finally:
                for run in queued:
                    run()

    def test_the_old_usage_endpoint_keeps_the_legacy_fields(self):
        self.assertEqual(self.ask().status_code, 200)
        result = self.client.get("/me/usage", headers=self.headers(self.member)).json()
        self.assertEqual(
            set(result), {"limited", "storage", "period", "max_upload_mb", "max_pages", "questions", "uploads"}
        )
        self.assertEqual(set(result["questions"]), {"used", "limit", "remaining", "daily_exhausted"})
        self.assertEqual(set(result["uploads"]), set(result["questions"]))
        self.assertEqual((result["uploads"]["limit"], result["max_upload_mb"], result["max_pages"]), (10, 10, 30))

    def test_the_site_refuses_when_the_daily_question_pool_is_full(self):
        self.records = [("answer", 9000, 1000, True)]
        for index in range(4):
            user = self.user(f"pool-member-{index}@example.org")
            document = db.create_document(user["id"], "pool.pdf", pages=1)
            response = self.ask(user=user, body=self.body(document_id=document))
            self.assertEqual(response.status_code, 200, response.text)
        self.assert_refused(self.ask(), 429, "credits_per_day")
        self.assertEqual(len(self.questions()), 0)

    def test_reset_requires_a_reason_and_preserves_charged_entries(self):
        admin = self.user("citelyapp.tech@gmail.com")
        self.assertEqual(self.ask().status_code, 200)
        endpoint = f"/admin/users/{self.member['id']}/reset-usage"
        self.assertEqual(self.client.post(endpoint, headers=self.headers(admin)).status_code, 422)
        reply = self.client.post(endpoint, headers=self.headers(admin), json={"reason": "Correct a support case"})
        self.assertEqual(reply.status_code, 200, reply.text)
        self.assertEqual(len(self.questions()), 1)
        self.assertEqual(db.ledger_balance(self.member["id"], allowance.windows()["day_start"])["credits"], 0)
        self.assertIn("Correct a support case", [
            row[0] for row in rows("SELECT adjust_reason FROM ledger_entries WHERE workspace_id = ?", (self.member["id"],))
        ])
        self.assertEqual(rows("SELECT COUNT(*) FROM events WHERE type = 'allowance.adjusted'"), [(1,)])

    def test_workspace_reset_adjusts_the_personal_share_and_global_pool_once(self):
        admin = self.user("citelyapp.tech@gmail.com")
        workspace = self.member["id"]
        self.assertEqual(self.ask().status_code, 200)
        endpoint = f"/admin/users/{workspace}/reset-usage"
        request = {"reason": "Correct a support case", "operation_id": "73ad2cae-cd45-47d1-aac6-13d172507e10"}
        reply = self.client.post(endpoint, headers=self.headers(admin), json=request)
        self.assertEqual(reply.status_code, 200, reply.text)
        self.assertEqual(reply.json()["shared"]["question"]["used"], 0)
        since = allowance.windows()["day_start"]
        self.assertEqual(db.ledger_pool_usage(since, user_id=workspace)["account"]["question"], 0)
        self.assertEqual(self.ask().status_code, 200)
        retry = self.client.post(endpoint, headers=self.headers(admin), json=request)
        self.assertEqual(retry.status_code, 200, retry.text)
        self.assertEqual(retry.json()["shared"]["question"]["used"], 87)
        self.assertEqual(rows("SELECT COUNT(*) FROM events WHERE type = 'allowance.adjusted'"), [(1,)])

    def test_admin_usage_view_reads_current_ledger(self):
        admin = self.user("citelyapp.tech@gmail.com")
        self.assertEqual(self.ask().status_code, 200)
        endpoint = f"/admin/users/{self.member['id']}"
        user = self.client.get(endpoint, headers=self.headers(admin))
        self.assertEqual((user.status_code, user.json()["usage"]["today"]["question"]), (200, 1))

    def test_reset_today_leaves_the_embedding_budget_intact(self):
        admin = self.user("citelyapp.tech@gmail.com")
        now = datetime.now(timezone.utc)
        self.assertTrue(db.embedding_budget_add(now.date().isoformat(), 20, cap=100))
        self.assertEqual(self.ask().status_code, 200)
        endpoint = "/admin/limits/reset-today"
        self.assertEqual(self.client.post(endpoint, headers=self.headers(admin)).status_code, 422)
        reply = self.client.post(endpoint, headers=self.headers(admin), json={"reason": "Reset the demo pool"})
        self.assertEqual(reply.status_code, 200, reply.text)
        self.assertEqual(db.embedding_budget_used(now.date().isoformat()), 20)
        self.assertEqual(db.ledger_balance(self.member["id"], allowance.windows()["day_start"])["credits"], 87)
        self.assertEqual(rows("SELECT COUNT(*) FROM events WHERE type = 'allowance.adjusted'"), [(1,)])

    def test_backfill_keeps_today_and_the_rest_of_the_week_in_their_own_windows(self):
        class Saturday(datetime):
            @classmethod
            def now(cls, tz=None):
                return datetime(2026, 11, 21, 12, tzinfo=timezone.utc).astimezone(tz)

        workspace = self.member["id"]
        windows = allowance.windows(Saturday.now(timezone.utc))
        with db._connect(owner=True) as conn:
            for date, used in (("2026-11-21", 2), ("2026-11-20", 1), ("2026-11-13", 10)):
                conn.execute(
                    "INSERT INTO usage_account_daily (owner_id, day, kind, used) VALUES (?, ?, 'question', ?)",
                    (workspace, date, used),
                )
        with patch.object(db, "datetime", Saturday):
            db.init_db()
            first = self.entries(workspace, "question")
            db.init_db()
        self.assertEqual(db.ledger_balance(workspace, windows["day_start"])["credits"], 200)
        self.assertEqual(db.ledger_balance(workspace, windows["week_start"])["credits"], 300)
        self.assertEqual(first, self.entries(workspace, "question"))


class TheResetsAndTheMeterTheAccountSees(PersonalAllowance):
    """What the Limits page does, checked on the meter the person sees (GET /workspace/allowance): the one-account reset brings
    Today and This week back to 0%; the shared-count clear leaves an account's own meter alone."""

    def percent(self, points, per="day"):
        from APP.accounts import entitlements
        return points * 100 // entitlements.effective(self.member["id"])["credits_per_" + per]

    def meter(self):
        r = self.client.get("/workspace/allowance", headers=self.headers(self.member))
        self.assertEqual(r.status_code, 200, r.text)
        q = r.json()["questions"]
        return q["day"]["used_percent"], q["week"]["used_percent"]

    def reset_one(self, reason="start of test"):
        self.admin_user = getattr(self, "admin_user", None) or self.user("citelyapp.tech@gmail.com")
        admin = self.admin_user
        r = self.client.post(f"/admin/users/{self.member['id']}/reset-usage", headers=self.headers(admin),
                             json={"reason": reason, "operation_id": str(__import__("uuid").uuid4())})
        self.assertEqual(r.status_code, 200, r.text)
        return r

    def test_the_one_account_reset_brings_today_and_this_week_back_to_zero_and_it_can_be_used_again(self):
        self.spend(388)
        self.assertEqual(self.meter(), (self.percent(388), self.percent(388, "week")))
        self.reset_one()
        self.assertEqual(self.meter(), (0, 0))
        self.spend(100)
        self.assertEqual(self.meter(), (self.percent(100), self.percent(100, "week")))      # it counts again from zero
        self.reset_one()
        self.assertEqual(self.meter(), (0, 0))

    def test_clearing_the_shared_count_does_not_move_an_accounts_own_meter(self):
        self.spend(388)
        admin = self.user("citelyapp.tech@gmail.com")
        r = self.client.post("/admin/limits/reset-today", headers=self.headers(admin),
                             json={"reason": "test", "operation_id": str(__import__("uuid").uuid4())})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(self.meter(), (self.percent(388), self.percent(388, "week")))

    def test_a_reset_reaches_questions_from_earlier_this_week_too(self):
        # "Earlier this week" only exists after Monday: run on any Monday, "yesterday" was last week and the test failed. The
        # clock the ledger writes with and the clock the meter reads with are both held at a Wednesday, so the result never
        # depends on the day the suite runs.
        class Wednesday(datetime):
            @classmethod
            def now(cls, tz=None):
                return datetime(2026, 11, 25, 12, tzinfo=timezone.utc).astimezone(tz)

        with patch.object(db, "datetime", Wednesday), patch.object(allowance, "datetime", Wednesday):
            yesterday = allowance.windows()["day_start"] - timedelta(hours=3)
            self.assertGreaterEqual(yesterday, allowance.windows()["week_start"])     # truly earlier this week
            db.ledger_adjust(self.member["id"], feature="question", units=1, credits=300, reason="earlier this week", key="older:1", now=yesterday)
            self.spend(100)
            day, week = self.meter()
            self.assertEqual((day, week), (self.percent(100), self.percent(400, "week")))
            self.reset_one()
            self.assertEqual(self.meter(), (0, 0))

    def test_a_reset_of_one_account_leaves_another_accounts_meter_alone(self):
        other = self.user("vwork@example.org")
        self.spend(200)
        self.spend(300, workspace=other["id"], key="other")
        self.reset_one()
        r = self.client.get("/workspace/allowance", headers=self.headers(other))
        self.assertEqual(r.json()["questions"]["day"]["used_percent"], self.percent(300))

    def test_the_admin_account_is_told_it_has_nothing_to_reset_by_the_limits_page_not_here(self):
        admin = self.user("citelyapp.tech@gmail.com")
        users = self.client.get("/admin/users?query=citelyapp", headers=self.headers(admin)).json()["items"]
        self.assertTrue(next(u for u in users if u["email"] == "citelyapp.tech@gmail.com")["is_admin"])


class TheAdminAccountCanBeUnrestricted(PersonalAllowance):
    """You keep the admin account unrestricted by moving its workspace to the hidden Internal plan in the console."""

    def test_an_admin_account_moved_to_internal_has_no_limit_even_after_a_huge_day(self):
        admin = self.user("citelyapp.tech@gmail.com")
        db.assign_plan(admin["id"], "free", "someone", "the walkthrough")            # a person chose Free: a restart never undoes it
        db.init_db()
        self.assertEqual(db.workspace_plan_id(admin["id"]), "free")
        r = self.client.put(f"/admin/workspaces/{admin['id']}/plan", headers=self.headers(admin),
                            json={"plan_id": "internal", "reason": "the admin account is unrestricted"})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(db.workspace_plan_id(admin["id"]), "internal")
        meter = self.client.get("/workspace/allowance", headers=self.headers(admin)).json()["questions"]
        self.assertEqual((meter["day"]["used_percent"], meter["week"]["used_percent"]), (None, None))
        self.spend(5000, workspace=admin["id"], key="admin-big")           # far past Free's day and week
        meter = self.client.get("/workspace/allowance", headers=self.headers(admin)).json()["questions"]
        self.assertEqual((meter["day"]["used_percent"], meter["week"]["used_percent"]), (None, None))
        from APP.accounts import entitlements
        self.assertGreater(entitlements.effective(admin["id"])["credits_per_day"], 5000)
