"""Inactivity acceptance, quiet activity and export guards with real PostgreSQL."""
import time

from APP import db
from tests.test_org_routes import RouteBase


class OrgInactivity(RouteBase):
    def setUp(self):
        super().setUp()
        self.org = self.make_org()
        self.editor = self.person(1)
        self.join(self.org, self.editor)
        self.doc = db.create_document(self.owner["id"], "Shared.pdf", tenant_id=self.org)
        self.now = time.time()
        with db._connect(owner=True) as conn:
            conn.execute("UPDATE workspaces SET org_last_activity_at = ? WHERE id = ?", (self.now - 73 * 3600, self.org))

    def test_warning_only_expires_after_current_provider_acceptance(self):
        claimed = db.org_claim_warning(self.org, self.now)
        self.assertIsNotNone(claimed)
        self.assertIsNone(db.org_claim_warning(self.org, self.now))
        self.assertFalse(db.org_expire_if_due(self.org, self.now + 25 * 3600))
        db.org_record_warning(self.org, claimed["cycle"], claimed["attempt"], "accepted", self.now)
        self.assertFalse(db.org_expire_if_due(self.org, self.now + 86400 - 1))
        self.assertTrue(db.org_expire_if_due(self.org, self.now + 86400))
        self.assertEqual(db.workspace_state(self.org), "closed")

    def test_message_or_keep_invalidates_the_current_cycle(self):
        first = db.org_claim_warning(self.org, self.now)
        db.org_record_warning(self.org, first["cycle"], first["attempt"], "accepted", self.now)
        db.org_post_message(self.org, self.doc, self.editor["id"], "message-1", "We are studying")
        self.assertFalse(db.org_expire_if_due(self.org, self.now + 86400))
        keep = f"/orgs/{self.org}/keep"
        self.assertEqual(self.post(keep, self.editor).status_code, 404)
        self.assertEqual(self.post(keep, self.owner).status_code, 200)

    def test_budget_deferral_and_terminal_failure_do_not_delete(self):
        claim = db.org_claim_warning(self.org, self.now)
        db.org_record_warning(self.org, claim["cycle"], claim["attempt"], "capped", self.now)
        later = self.now + 3600
        claim = db.org_claim_warning(self.org, later)
        self.assertEqual(claim["attempt"], 1)
        db.org_record_warning(self.org, claim["cycle"], claim["attempt"], "definitive", later)
        self.assertFalse(db.org_expire_if_due(self.org, later + 72 * 3600))
        self.assertIsNone(db.org_claim_warning(self.org, later + 72 * 3600 - 1))
        self.assertIsNotNone(db.org_claim_warning(self.org, later + 72 * 3600))
