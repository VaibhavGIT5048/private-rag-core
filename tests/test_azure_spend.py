"""Azure spend uses provider usage and refuses unaffordable work before dispatch."""
import os
from datetime import datetime, timezone
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from types import SimpleNamespace
from unittest.mock import Mock, patch

from APP import db
from APP.accounts import allowance, entitlements
from APP.ai import azure_cost, gateway
from APP.ops import health
from APP.providers.chat import AzureOpenAIChatProvider, structured_completion
from tests import test_admin


class AzureSpendTest(test_admin.Base):
    def setUp(self):
        super().setUp()
        self.provider = AzureOpenAIChatProvider("test-key", "https://unused.example.com/openai/v1", "gpt-5-mini")
        usage = SimpleNamespace(prompt_tokens=1000, completion_tokens=500)
        response = SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content="answer"))], usage=usage)
        self.create = Mock(return_value=response)
        self.provider._client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=self.create)))
        today = datetime.now(timezone.utc).astimezone(allowance.zone()).date()
        settings = patch.dict(os.environ, {
            "CITELY_AZURE_PILOT_START": today.isoformat(),
            "CITELY_AZURE_PILOT_INR_PER_USD": "90",
            "CITELY_AZURE_RATE_PROFILE": "azure/gpt-5-mini",
        })
        settings.start()
        self.addCleanup(settings.stop)

    def test_chat_cost_is_visible_in_the_existing_ledger(self):
        self.assertEqual(self.provider.complete("A short question", max_tokens=500), "answer")
        admin = self.user(test_admin.ADMIN)
        report = self.client.get("/admin/ledger", headers=self.headers(admin)).json()
        self.assertEqual(report["today"]["estimated_micro_usd"], 1250)

    def test_a_too_expensive_request_never_reaches_azure(self):
        with patch.dict(os.environ, {"CITELY_AZURE_DAILY_BUDGET_INR": "0.01"}):
            with self.assertRaises(gateway.Refused):
                self.provider.complete("A short question", max_tokens=1000)
        self.create.assert_not_called()

    def test_structured_completion_cannot_bypass_the_budget(self):
        with patch.dict(os.environ, {"CITELY_AZURE_DAILY_BUDGET_INR": "0.01"}):
            with self.assertRaises(gateway.Refused):
                structured_completion(self.provider, {"model": "gpt-5-mini", "messages": [
                    {"role": "user", "content": "Tag a document"}
                ], "max_completion_tokens": 200}, "categorize")
        self.create.assert_not_called()

    def test_startup_sets_the_seeded_free_plan_and_keeps_admin_edits(self):
        user = self.user("pilot@example.org")
        db.update_plan("free", {"credits_per_week": 1700}, "admin", "custom ceiling")
        db.init_db()
        values = entitlements.effective(user["id"])
        self.assertEqual((values["credits_per_day"], values["credits_per_week"]), (4000, 1700))     # 4,000 everywhere (2026-12-01); the admin's 1,700 stays
        self.assertEqual(allowance.pool_limits("question"), (20_000, 10_000))
        self.assertEqual(allowance.pool_limits("upload"), (10, 5))

    def test_intentional_spend_pause_preserves_service_readiness(self):
        with patch.dict(os.environ, {"CITELY_AZURE_DAILY_BUDGET_INR": "0.001"}):
            state = health._probe_openai(SimpleNamespace(chat_provider=self.provider))
        self.assertEqual(state, "paused")
        self.assertEqual(health.readiness_of([state, "up"]), "ready")
        self.create.assert_not_called()

    def test_two_requests_cannot_reserve_the_same_money(self):
        arrivals = Barrier(2)
        now = datetime.now(timezone.utc)
        pilot = azure_cost.configured()

        def reserve():
            arrivals.wait(timeout=10)
            try:
                return db.ledger_reserve_azure(
                    "system", None, "system", "gpt-5-mini", 800,
                    now=now, day_start=allowance.windows(now)["day_start"], daily=1000,
                    month_start=pilot.starts, monthly=pilot.monthly
                )
            except db.LedgerLimitReached as refused:
                return refused.key

        with ThreadPoolExecutor(2) as pool:
            first = pool.submit(reserve)
            second = pool.submit(reserve)
            outcomes = [first.result(timeout=15), second.result(timeout=15)]
        self.assertEqual(outcomes.count("azure_daily_budget"), 1)
        self.assertTrue(next(outcome for outcome in outcomes if outcome != "azure_daily_budget"))

    def test_unmeasured_spend_keeps_the_quote(self):
        self.create.return_value.usage = None
        self.provider.complete("A short question", max_tokens=500)
        with db._connect(owner=True) as connection:
            row = connection.execute("SELECT state, measured, estimated_micro_usd FROM ledger_entries WHERE azure_feature IS NOT NULL").fetchone()
        self.assertEqual((row["state"], row["measured"]), ("settled", False))
        self.assertGreater(row["estimated_micro_usd"], 1000)

    def test_monthly_budget_uses_ist_month_boundaries_including_year_rollover(self):
        local_december = datetime(2026, 12, 12, tzinfo=timezone.utc)
        start, reset = azure_cost.month_window(local_december)
        self.assertEqual(start, datetime(2026, 11, 30, 18, 30, tzinfo=timezone.utc))
        self.assertEqual(reset, datetime(2026, 12, 31, 18, 30, tzinfo=timezone.utc))
        following_start, _ = azure_cost.month_window(reset)
        self.assertEqual(following_start, reset)
