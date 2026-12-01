"""Owner's decision, 2026-12-01: Free (and the hidden Organization plan, which uses Free's question limits) is 4,000 points per five
hours and 10,000 per week, on every environment; the shared live-demo pool is 20,000 points a day, at most 10,000 for one person.
A plan value is written once and an admin's edit is never overwritten, so the move from the old system values happens at startup
only for a value the system itself set."""
import json
import unittest
from unittest.mock import patch

from APP import db
from APP.accounts import allowance, entitlements
from tests.test_rls import Rls, needs_server


def owner_rows(sql, params=()):
    with db._connect(owner=True) as conn:
        return [tuple(r) for r in conn.execute(sql, params).fetchall()]


def plan_value(plan, key):
    return json.loads(owner_rows("SELECT value FROM entitlements WHERE scope_kind = 'plan' AND scope_id = ? AND key = ?", (plan, key))[0][0])


def set_plan_value(plan, key, value, by):
    with db._connect(owner=True) as conn:
        conn.execute("UPDATE entitlements SET value = ?, set_by = ? WHERE scope_kind = 'plan' AND scope_id = ? AND key = ?",
                     (json.dumps(value), by, plan, key))


class ThePoolAndThePlans(unittest.TestCase):
    def test_the_shared_pool_is_20000_a_day_and_10000_for_one_person_with_or_without_azure(self):
        for configured in (None, object()):
            with self.subTest(azure=bool(configured)), patch("APP.ai.azure_cost.configured", return_value=configured):
                self.assertEqual(allowance.pool_limits("question"), (20_000, 10_000))

    def test_free_and_organization_are_4000_and_10000_in_the_seed(self):
        plans = {p[0]: p[4] for p in entitlements.PLANS}
        for plan in ("free", "organization"):
            self.assertEqual((plans[plan]["credits_per_day"], plans[plan]["credits_per_week"]), (4000, 10_000), plan)


@needs_server
class TheStartupMove(Rls):
    def test_an_existing_database_moves_the_system_values_and_keeps_an_admins_edit(self):
        set_plan_value("free", "credits_per_day", 800, "system:azure-pilot")          # Dev's old pilot value
        set_plan_value("free", "credits_per_week", 800, "system:seed")                # an old seed value
        set_plan_value("organization", "credits_per_day", 400, "system:seed")
        set_plan_value("organization", "credits_per_week", 1234, "admin@example.org")  # an admin chose this: it stays
        db.init_db()
        self.assertEqual((plan_value("free", "credits_per_day"), plan_value("free", "credits_per_week")), (4000, 10_000))
        self.assertEqual((plan_value("organization", "credits_per_day"), plan_value("organization", "credits_per_week")), (4000, 1234))

    def test_a_free_workspace_sees_the_new_limits_at_once(self):
        db.init_db()
        values = entitlements.effective(self.a)
        self.assertEqual((values["credits_per_day"], values["credits_per_week"]), (4000, 10_000))
