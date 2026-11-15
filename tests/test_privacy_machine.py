"""Privacy policy acceptance is enforced by the server, per version.

Only the browser used to enforce it: /me said accepted-or-not, no route
refused an account that had not accepted, a stored "accepted" was read as the
browser's current version (so a version bump could pass unnoticed), and the
acceptance left no event. Now an approved account reaches only its own account
routes until the version it accepted is the current one; /me names both
versions; accepting names the version the person read, is refused when that is
not the current one, and is recorded together with its event.
"""

from unittest.mock import patch

import APP.main as main_module
from APP import db
from tests.test_review_signin import ADMIN, Base

CURRENT = main_module.PRIVACY_POLICY_VERSION


class PrivacyGateTest(Base):
    def accept(self, user, version=CURRENT):
        return self.client.post("/auth/accept-privacy-policy", headers=self.headers(user), json={"version": version})

    def test_an_account_that_has_not_accepted_reaches_only_its_own_account_routes(self):
        user = self.member(privacy=None)
        r = self.client.get("/documents", headers=self.headers(user))
        self.assertEqual(r.status_code, 403)
        self.assertEqual(r.headers["X-Citely-Account"], "privacy")
        self.assertEqual(self.client.get("/me", headers=self.headers(user)).status_code, 200)
        self.assertEqual(self.client.get("/me/usage", headers=self.headers(user)).status_code, 200)

    def test_accepting_the_current_version_opens_the_workspace(self):
        user = self.member(privacy=None)
        self.assertEqual(self.accept(user).status_code, 200)
        self.assertEqual(self.client.get("/documents", headers=self.headers(user)).status_code, 200)

    def test_an_older_accepted_version_is_asked_again(self):
        user = self.member(privacy="0.9")
        self.assertEqual(self.client.get("/documents", headers=self.headers(user)).status_code, 403)
        body = self.client.get("/me", headers=self.headers(user)).json()
        self.assertEqual((body["accepted_privacy_policy_version"], body["privacy_policy_version"], body["privacy_policy_accepted"]),
                         ("0.9", CURRENT, False))

    def test_accepting_a_version_that_is_not_current_is_refused_and_records_nothing(self):
        user = self.member(privacy=None)
        r = self.accept(user, version="0.9")
        self.assertEqual(r.status_code, 409)
        self.assertIsNone(db.get_user_by_id(user["id"])["privacy_policy_version"])
        self.assertEqual(list(db.list_events(types=["account.privacy_accepted"])), [])

    def test_the_acceptance_and_its_event_are_written_together(self):
        user = self.member(privacy=None)
        self.accept(user)
        [event] = [dict(e) for e in db.list_events(types=["account.privacy_accepted"])]
        self.assertEqual((event["user_id"], event["detail"]), (user["id"], '{"version": "%s"}' % CURRENT))
        other = self.member("other@example.org", privacy=None)
        with patch.object(db, "_record_event_in", side_effect=RuntimeError("events table unavailable")):
            with self.assertRaises(RuntimeError):
                db.record_privacy_policy_acceptance(other["id"], CURRENT)
        self.assertIsNone(db.get_user_by_id(other["id"])["privacy_policy_version"])

    def test_accepting_without_naming_the_version_shown_is_refused(self):
        user = self.member(privacy=None)
        r = self.client.post("/auth/accept-privacy-policy", headers=self.headers(user))
        self.assertEqual(r.status_code, 409)
        self.assertIn("Reload", r.json()["detail"])
        self.assertIsNone(db.get_user_by_id(user["id"])["privacy_policy_version"])

    def test_the_admin_console_is_not_behind_the_workspace_policy(self):
        admin = self.member(ADMIN, privacy=None)
        headers = {**self.headers(admin), "X-Citely-Client": "admin"}
        self.assertEqual(self.client.get("/admin/overview", headers=headers).status_code, 200)
