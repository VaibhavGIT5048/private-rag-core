"""Story A, step 6: the 3.3 safety controls cover organizations. The free-tier match is a declared set (`db.FREE_TIER_PLANS`), so
"all free usage" and the budget pause reach an organization's workspace, not only the Free plan."""
from APP import db
from APP.ai import gateway
from tests.safety_helpers import PAUSE, SafetyBase


class FreeTierCoversOrganizations(SafetyBase):
    def setUp(self):
        super().setUp()
        self.org_id = db.create_org(self.free_user["id"], "Study Group")

    def upload_in_org(self, request="r-org"):
        try:
            with gateway.call(gateway.Context(self.org_id, self.free_user["id"], request), "upload", units=1, points=0):
                pass
            return True
        except gateway.Refused as refused:
            self.refused = refused
            return False

    def test_the_declared_set_is_free_and_organization(self):
        self.assertEqual(db.FREE_TIER_PLANS, ("free", "organization"))

    def test_the_all_free_switch_reaches_the_organization(self):
        self.assertTrue(self.upload_in_org("a"))
        db.switch_set("all_free", "", True, "drill", "admin@citelyapp.tech")
        self.assertFalse(self.upload_in_org("b"))
        self.assertEqual(self.refused.key, "policy")

    def test_a_plan_switch_for_organization_reaches_only_organizations(self):
        db.switch_set("plan", "organization", True, "drill", "admin@citelyapp.tech")
        self.assertFalse(self.upload_in_org("a"))
        with gateway.call(gateway.Context(self.free_user["id"], self.free_user["id"], "personal"), "upload", units=1, points=0):
            pass                                                                               # the person's own Free workspace is untouched

    def test_the_budget_pause_refuses_an_organization_but_not_a_paid_plan(self):
        self.spend(PAUSE)
        from APP.ai import budget
        budget.evaluate()
        self.assertFalse(self.upload_in_org("a"))
        self.assertEqual(self.refused.key, "azure_daily_budget")
        db.assign_plan(self.org_id, "plus", "admin", "test setup")
        self.assertTrue(self.upload_in_org("b"))
