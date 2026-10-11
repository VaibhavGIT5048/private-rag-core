"""Admin feedback batch: editable usage limits (total or per day), admin-sent
password resets, real online status, members-only user list, temporary
addresses refused on every way in, and admin emails that don't hold up the
request."""

import json
import os
import time
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from APP import auth, db, usage
from tests.test_admin import ADMIN, STRONG, Base

LIMITS = {"enabled": True, "uploads": 2, "questions": 4, "period": "daily", "daily_uploads": 100,
          "daily_questions": 100, "max_upload_mb": 10, "max_pages": 200}


class LimitsTest(Base):
    def setUp(self):
        super().setUp()
        self.admin = self.user(ADMIN)
        self.member = self.user("member@example.org")

    def test_admin_reads_defaults_then_saves_limits_that_apply_at_once(self):
        h = self.headers(self.admin)
        body = self.client.get("/admin/limits", headers=h).json()
        self.assertFalse(body["saved"])
        self.assertEqual(body["limits"]["period"], "total")
        saved = self.client.put("/admin/limits", headers=h, json=LIMITS).json()
        self.assertEqual(saved["limits"], LIMITS)
        self.assertTrue(self.client.get("/admin/limits", headers=h).json()["saved"])
        self.assertEqual(usage.limits()[usage.UPLOAD]["account"], 2)          # no restart needed
        change = json.loads(self.events("admin.limits_changed")[0]["detail"])
        self.assertEqual(change["period"], "total → daily")

    def test_bad_values_are_refused(self):
        h = self.headers(self.admin)
        for bad in ({**LIMITS, "period": "weekly"}, {**LIMITS, "uploads": -1}, {**LIMITS, "max_upload_mb": 0}):
            self.assertEqual(self.client.put("/admin/limits", headers=h, json=bad).status_code, 422)

    def test_a_daily_account_limit_resets_the_next_day(self):
        usage.save_settings(LIMITS)
        with patch.object(usage, "today", return_value="2026-10-11"):
            usage.reserve(self.member, usage.UPLOAD)
            usage.reserve(self.member, usage.UPLOAD)
            with self.assertRaises(db.UsageLimitReached):
                usage.reserve(self.member, usage.UPLOAD)
            snap = usage.snapshot(self.member)
            self.assertEqual((snap["period"], snap["uploads"]["remaining"]), ("daily", 0))
            self.assertIn("reset tomorrow", usage.message(usage.UPLOAD, "account"))
        with patch.object(usage, "today", return_value="2026-10-12"):
            self.assertEqual(usage.reserve(self.member, usage.UPLOAD), "2026-10-12")
            self.assertEqual(usage.snapshot(self.member)["uploads"]["remaining"], 1)

    def test_a_total_account_limit_never_resets(self):
        usage.save_settings({**LIMITS, "period": "total"})
        with patch.object(usage, "today", return_value="2026-10-11"):
            usage.reserve(self.member, usage.UPLOAD)
            usage.reserve(self.member, usage.UPLOAD)
        with patch.object(usage, "today", return_value="2026-10-12"), self.assertRaises(db.UsageLimitReached):
            usage.reserve(self.member, usage.UPLOAD)

    def test_members_cannot_change_limits(self):
        self.assertEqual(self.client.put("/admin/limits", headers=self.headers(self.member), json=LIMITS).status_code, 403)


class AdminPasswordResetTest(Base):
    def test_the_admin_sends_a_reset_link_and_never_sees_the_password(self):
        admin = self.user(ADMIN)
        member = db.get_user_by_id(db.create_user("member@acme-corp.example", password_hash=auth.hash_password(STRONG), email_verified=True))
        with patch("APP.admin.mail.send_password_reset_email") as send:
            r = self.client.post(f"/admin/users/{member['id']}/password-reset", headers=self.headers(admin))
        self.assertEqual(r.json(), {"id": member["id"], "sent_to": "member@acme-corp.example"})
        to, token = send.call_args.args
        self.assertEqual(to, "member@acme-corp.example")
        new = "Another-Harbor-81y"
        done = self.client.post("/auth/reset-password", json={"email": to, "token": token, "new_password": new})
        self.assertEqual(done.status_code, 200)
        self.assertEqual(self.events("admin.password_reset")[0]["detail"], '{"target": "member@acme-corp.example"}')

    def test_accounts_without_a_password_have_nothing_to_reset(self):
        admin, oauth = self.user(ADMIN), self.user("someone@acme-corp.example")
        r = self.client.post(f"/admin/users/{oauth['id']}/password-reset", headers=self.headers(admin))
        self.assertEqual(r.status_code, 400)
        self.assertIn("Google or GitHub", r.json()["detail"])


class PresenceTest(Base):
    def test_closing_the_tab_or_signing_out_shows_offline_at_once(self):
        admin, member = self.user(ADMIN), self.user("member@example.org")
        h, ah = self.headers(member), self.headers(self.user_by(member))
        self.client.post("/me/heartbeat", headers=h, json={"first": True})
        online = lambda: {u["email"]: u["online"] for u in self.client.get("/admin/users", headers=self.headers(admin)).json()["items"]}
        self.assertTrue(online()["member@example.org"])
        self.assertEqual(self.client.post("/me/away", headers=h).status_code, 204)
        self.assertFalse(online()["member@example.org"])
        time.sleep(0.01)
        self.client.post("/me/heartbeat", headers=h, json={})                  # back on the tab
        self.assertTrue(online()["member@example.org"])
        # The member, and the admin using the console.
        self.assertEqual(self.client.get("/admin/overview", headers=self.headers(admin)).json()["users"]["online_now"], 2)
        self.client.post("/me/sign-out-everywhere", headers=ah)
        self.assertFalse(online()["member@example.org"])

    def user_by(self, user):
        return db.get_user_by_id(user["id"])

    def test_pending_and_declined_accounts_are_never_shown_online(self):
        admin = self.user(ADMIN)
        pending = db.get_user_by_id(db.create_user("waiting@example.org", email_verified=True, status="pending"))
        self.client.post("/me/heartbeat", headers=self.headers(pending), json={})
        item = self.client.get("/admin/users?status=pending", headers=self.headers(admin)).json()["items"][0]
        self.assertFalse(item["online"])


class MembersListTest(Base):
    def test_the_members_list_leaves_out_pending_and_declined(self):
        admin = self.user(ADMIN)
        self.user("member@example.org")
        db.create_user("waiting@example.org", email_verified=True, status="pending")
        db.create_user("no@example.org", email_verified=True, status="declined")
        h = self.headers(admin)
        members = {u["email"] for u in self.client.get("/admin/users?status=members", headers=h).json()["items"]}
        self.assertEqual(members, {ADMIN, "member@example.org"})
        declined = [u["email"] for u in self.client.get("/admin/users?status=declined", headers=h).json()["items"]]
        self.assertEqual(declined, ["no@example.org"])
        self.assertEqual(self.client.get("/admin/overview", headers=h).json()["users"]["members"], 2)


class TemporaryAddressTest(Base):
    def test_google_cannot_create_an_account_for_a_temporary_address(self):
        with patch("APP.main.auth.exchange_google_code", return_value={"email": "x@calirona.com", "provider_user_id": "g1"}):
            r = self.client.post("/auth/google/callback", json={"code": "c", "redirect_uri": "https://citelyapp.tech/auth/callback/"})
        self.assertEqual(r.status_code, 400)
        self.assertIn("Temporary or disposable", r.json()["detail"])
        self.assertIsNone(db.get_user_by_email("x@calirona.com"))
        self.assertEqual(self.events("auth.signup_refused")[0]["email"], "x@calirona.com")


class AdminEmailSpeedTest(Base):
    def test_declining_does_not_wait_for_the_email_service(self):
        admin = self.user(ADMIN)
        pending = db.get_user_by_id(db.create_user("waiting@example.org", email_verified=True, status="pending"))
        with patch("APP.auth.email.send_message") as send:
            r = self.client.post(f"/admin/users/{pending['id']}/status", headers=self.headers(admin), json={"action": "decline"})
        self.assertEqual(r.json()["status"], "declined")
        self.assertIs(send.call_args.kwargs["wait"], False)


if __name__ == "__main__":
    unittest.main()
