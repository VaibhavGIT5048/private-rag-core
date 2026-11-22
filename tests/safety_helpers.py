"""Shared set-up for the story 3.3 (platform safety) tests. No tests live here.

`SafetyBase` is the admin test harness (tests/test_admin.py Base: real PostgreSQL schema, real sign-in tokens, stubbed email service)
plus an Azure pilot whose numbers are easy to read: 100 INR per USD, so 1 INR = 10,000 micro-USD, a daily cap of 20 INR
(200,000 micro-USD) and a monthly cap of 400 INR (4,000,000 micro-USD). The warning line is therefore 160,000 micro-USD a day and the
free-pause line 190,000."""
import json
import os
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from APP import db
from APP.accounts import allowance, demo_access
from APP.ai import budget
from tests import test_admin
from tests.test_admin import ADMIN

DAY_CAP = 200_000
MONTH_CAP = 4_000_000
WARNING = 160_000        # 80 % of the day
PAUSE = 190_000          # 95 % of the day


def owner_rows(sql, params=()):
    """Reads as the table owner, so a test sees what is really stored whatever the row rules say."""
    with db._connect(owner=True) as conn:
        return [tuple(r) for r in conn.execute(sql, params).fetchall()]


class SafetyBase(test_admin.Base):
    def setUp(self):
        super().setUp()
        env = patch.dict(os.environ, {
            "CITELY_AZURE_PILOT_START": "2026-01-01",
            "CITELY_AZURE_PILOT_INR_PER_USD": "100", "CITELY_AZURE_RATE_PROFILE": "azure/gpt-5-mini",
            "CITELY_AZURE_DAILY_BUDGET_INR": "20", "CITELY_AZURE_MONTHLY_BUDGET_INR": "400",
            "CITELY_ALERT_SPEND_HOUR_INR": "40", "CITELY_ALERT_USER_SPEND_HOUR_INR": "25",
            "CITELY_ALERT_SIGNUPS_HOUR": "20", "CITELY_ALERT_IP_CALLS_HOUR": "200"})
        env.start()
        self.addCleanup(env.stop)
        self.mail = demo_access.mail.send_message         # the stub Base installed: every email the app tries to send lands here
        self.admin_user = self.user(ADMIN)
        self.admin_headers = self.headers(self.admin_user)
        self.free_user = self.user("free.person@example.org")

    # ---- the ledger, written straight so a test controls the numbers ----
    def spend(self, micro_usd, *, user=None, when=None, azure=True, state="settled", anonymous=False):
        """One Azure ledger line of `micro_usd` (what budget.evaluate reads). Returns its id."""
        when, user = when or datetime.now(timezone.utc), user or self.free_user
        entry = db._new_id()
        with db._connect(owner=True) as conn:
            conn.execute(
                "INSERT INTO ledger_entries (id, workspace_id, user_id, feature, state, request_id, call_seq, estimated_micro_usd, "
                "azure_feature, expires_at, created_at, settled_at) VALUES (?, ?, ?, 'system', ?, ?, 0, ?, ?, ?, ?, ?)",
                (entry, user["id"], None if anonymous else user["id"], state,
                 f"t-{entry}", micro_usd, "question" if azure else None, when + timedelta(hours=1) if state == "reserved" else None,
                 when, when if state == "settled" else None))
        return entry

    def clear_spend(self):
        with db._connect(owner=True) as conn:
            conn.execute("DELETE FROM ledger_entries")

    # ---- reading back ----
    def budget_events(self):
        return [json.loads(d) for (d,) in owner_rows("SELECT detail FROM events WHERE type = 'budget.moved' ORDER BY id")]

    def marks(self, kind=None):
        sql = "SELECT kind, bucket FROM alert_marks" + (" WHERE kind = ?" if kind else "") + " ORDER BY kind, bucket"
        return owner_rows(sql, (kind,) if kind else ())

    def subjects(self):
        return [c.args[1] for c in self.mail.call_args_list]

    def set_budget_state(self, state, window="2026-11-22/day"):
        """Puts the budget row in a state directly, for setting up a test (app code only moves it through db.budget_move)."""
        with db._connect(owner=True) as conn:
            conn.execute("UPDATE platform_budget SET state = ?, budget_window = ?, state_since = now()", (state, window))

    def ctx(self, user=None, request="r1"):
        from APP.ai import gateway
        user = user or self.free_user
        return gateway.Context(user["id"], user["id"], request)

    def plan_of(self, user, plan_id):
        db.assign_plan(user["id"], plan_id, "admin", "test setup")
