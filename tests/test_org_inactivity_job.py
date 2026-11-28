"""The inactivity sender (O1, O2, O5): who gets the warning email, what each outcome records, and when an organization expires.

No new state here: the owner is the org_warning_outbox row plus workspaces.org_last_activity_at, and every move goes through
db.org_claim_warning, db.org_record_warning and db.org_expire_if_due. These tests run the sender over real PostgreSQL with a fake
email service."""
import time
from datetime import datetime
from unittest import mock

from azure.core.exceptions import HttpResponseError

from APP import db
from APP.accounts import org_inactivity
from APP.auth import email
from tests.test_org_routes import RouteBase

ACCEPTED = {"id": "m-1", "status": "Succeeded"}


def provider_error(status: int) -> HttpResponseError:
    error = HttpResponseError(message=f"provider said {status}")
    error.status_code = status
    return error


class Sender(RouteBase):
    def setUp(self):
        super().setUp()
        self.org = self.make_org()
        self.editor = self.person(1)
        self.join(self.org, self.editor)
        self.now = time.time()
        with db._connect(owner=True) as conn:
            conn.execute("UPDATE workspaces SET org_last_activity_at = ? WHERE id = ?", (self.now - 73 * 3600, self.org))

    def reset(self):
        """A fresh quiet cycle for the same organization: no outbox row, 73 hours of quiet."""
        with db._connect(owner=True) as conn:
            conn.execute("DELETE FROM org_warning_outbox WHERE org_id = ?", (self.org,))
            conn.execute("UPDATE workspaces SET org_last_activity_at = ? WHERE id = ?", (self.now - 73 * 3600, self.org))

    def outbox(self):
        with db._connect(owner=True) as conn:
            return conn.execute("SELECT * FROM org_warning_outbox WHERE org_id = ?", (self.org,)).fetchone()

    def run_tick(self, now=None, send=None):
        """One maintenance tick with a fake email service and a recorded admin notice."""
        with mock.patch.object(email, "send_message", send or mock.Mock(return_value=ACCEPTED)) as sent, \
                mock.patch.object(org_inactivity.demo_access, "notify_admin", mock.Mock(return_value=None)) as admin:
            org_inactivity.maintain(now or self.now)
        return sent, admin


class Warning(Sender):
    def test_an_accepted_warning_starts_the_clock_and_two_ticks_send_once(self):
        sent, _ = self.run_tick()
        self.assertEqual(sent.call_count, 1)
        self.assertIsNotNone(self.outbox()["accepted_at"])
        sent_again, _ = self.run_tick(self.now + 1)
        self.assertEqual(sent_again.call_count, 0)

    def test_the_email_goes_to_the_verified_owner_with_its_own_budget_and_no_action_in_it(self):
        sent, _ = self.run_tick()
        args, kwargs = sent.call_args
        self.assertEqual(args[0], self.owner["email"])
        self.assertIn("24 hours", args[1])
        self.assertIn("Study Group", args[1])
        self.assertIn("Keep it", args[2])
        self.assertEqual((kwargs["kind"], kwargs["user_facing"], kwargs["budget"]), ("org_inactivity_warning", True, "org-warning"))
        self.assertTrue(kwargs["wait"], "the clock may start only after the provider confirmed acceptance")

    def test_it_expires_only_after_the_acceptance_and_the_full_deadline(self):
        self.run_tick()
        accepted = self.outbox()["accepted_at"]
        self.run_tick(accepted + 86400 - 1)
        self.assertEqual(db.workspace_state(self.org), "active")
        self.run_tick(accepted + 86400)
        self.assertEqual(db.workspace_state(self.org), "closed")

    def test_activity_after_the_warning_keeps_the_organization(self):
        self.run_tick()
        accepted = self.outbox()["accepted_at"]
        doc = db.create_document(self.owner["id"], "Shared.pdf", tenant_id=self.org)
        db.org_post_message(self.org, doc, self.editor["id"], "message-1", "We are still studying")
        self.run_tick(accepted + 86400)
        self.assertEqual(db.workspace_state(self.org), "active")

    def test_a_running_export_delays_the_deletion(self):
        self.run_tick()
        accepted = self.outbox()["accepted_at"]
        export, _ = db.org_create_export(self.org, self.owner["id"], "export-1")
        with db._connect(owner=True) as conn:                      # requested a moment before the deadline, so it is still in progress
            conn.execute("UPDATE org_exports SET created_at = ? WHERE id = ?", (accepted + 86400 - 10, export["id"]))
        self.run_tick(accepted + 86400)
        self.assertEqual(db.workspace_state(self.org), "active")


class Outcomes(Sender):
    def test_a_local_budget_refusal_only_defers_the_send(self):
        self.run_tick(send=mock.Mock(side_effect=email.EmailCapped("per-recipient hourly cap")))
        row = self.outbox()
        self.assertIsNone(row["accepted_at"])
        self.assertIsNone(row["failed_at"])
        self.assertEqual(row["attempts"], 0, "a refusal by our own cap does not use up one of the five sends")
        self.assertGreater(row["next_at"], self.now)

    def test_a_definitive_rejection_ends_the_cycle_tells_the_admin_and_never_deletes(self):
        _, admin = self.run_tick(send=mock.Mock(side_effect=provider_error(400)))
        self.assertIsNotNone(self.outbox()["failed_at"])
        self.assertEqual(admin.call_count, 1)
        self.run_tick(self.now + 80 * 3600, send=mock.Mock(return_value=ACCEPTED))
        self.assertNotEqual(db.workspace_state(self.org), "closed", "failure never deletes the organization")

    def test_an_uncertain_outcome_is_retried_later_with_backoff_not_at_once(self):
        for failure in (provider_error(503), TimeoutError("no answer"), provider_error(429)):
            self.reset()
            sent, admin = self.run_tick(send=mock.Mock(side_effect=failure))
            row = self.outbox()
            self.assertEqual((row["attempts"], row["accepted_at"], row["failed_at"]), (1, None, None), failure)
            self.assertEqual(admin.call_count, 0)
            again, _ = self.run_tick(self.now + 5)
            self.assertEqual(again.call_count, 0, "the backoff has not passed")
            later, _ = self.run_tick(row["next_at"] + 1)
            self.assertEqual(later.call_count, 1)
            self.assertIsNotNone(self.outbox()["accepted_at"])

    def test_a_missing_email_service_is_retried_not_treated_as_a_rejection(self):
        self.run_tick(send=mock.Mock(side_effect=RuntimeError("ACS_SENDER_ADDRESS is not set")))
        row = self.outbox()
        self.assertEqual((row["attempts"], row["failed_at"]), (1, None))

    def test_five_uncertain_sends_end_the_cycle_with_one_admin_notice_and_no_sixth_send(self):
        now, total, admin_calls = self.now, 0, 0
        for _ in range(12):
            sent, admin = self.run_tick(now, send=mock.Mock(side_effect=TimeoutError("no answer")))
            total += sent.call_count
            admin_calls += admin.call_count
            now += 5 * 3600
        self.assertEqual(total, 5)
        self.assertEqual(admin_calls, 1)
        self.assertIsNotNone(self.outbox()["failed_at"])
        self.assertNotEqual(db.workspace_state(self.org), "closed")

    def test_an_owner_without_a_verified_email_cannot_be_warned_so_the_cycle_ends_and_the_admin_hears(self):
        with db._connect(owner=True) as conn:
            conn.execute("UPDATE users SET email_verified = 0 WHERE id = ?", (self.owner["id"],))
        sent, admin = self.run_tick()
        self.assertEqual(sent.call_count, 0)
        self.assertIsNotNone(self.outbox()["failed_at"])
        self.assertEqual(admin.call_count, 1)
        self.assertNotEqual(db.workspace_state(self.org), "closed")

    def test_a_tick_sends_a_bounded_number_so_it_never_outlasts_its_minute(self):
        others = []
        for index in range(org_inactivity.MAX_PER_TICK + 3):
            owner = self.person(10 + index)
            org = self.make_org(owner)
            with db._connect(owner=True) as conn:
                conn.execute("UPDATE workspaces SET org_last_activity_at = ? WHERE id = ?", (self.now - 73 * 3600, org))
            others.append(org)
        sent, _ = self.run_tick()
        self.assertLessEqual(sent.call_count, org_inactivity.MAX_PER_TICK)
        sent_next, _ = self.run_tick(self.now + 1)
        self.assertGreaterEqual(sent.call_count + sent_next.call_count, org_inactivity.MAX_PER_TICK + 1)


class Banner(Sender):
    """What the interface shows: present only after the provider confirmed acceptance, until the deadline, to every member."""

    def test_no_notice_before_the_provider_accepted(self):
        self.assertIsNone(db.org_inactivity_notice(self.org, self.now))
        self.run_tick(send=mock.Mock(side_effect=provider_error(503)))
        self.assertIsNone(db.org_inactivity_notice(self.org, self.now))

    def test_the_notice_carries_the_deadline_and_ends_with_it_or_with_a_keep(self):
        self.run_tick()
        accepted = self.outbox()["accepted_at"]
        self.assertEqual(db.org_inactivity_notice(self.org, accepted + 60), {"deadline": accepted + 86400})
        self.assertIsNone(db.org_inactivity_notice(self.org, accepted + 86400))
        self.assertEqual(self.post(f"/orgs/{self.org}/keep", self.owner).status_code, 200)
        self.assertIsNone(db.org_inactivity_notice(self.org, accepted + 60))

    def test_every_member_sees_the_warning_and_only_the_owner_gets_the_controls(self):
        self.run_tick()
        reader = self.person(2)
        self.join(self.org, reader, role="reader")
        seen = {}
        for name, user in (("owner", self.owner), ("editor", self.editor), ("reader", reader)):
            body = self.get(f"/orgs/{self.org}/library", user).json()
            self.assertIn("inactivity", body, name)
            seen[name] = body["inactivity"]
        accepted = self.outbox()["accepted_at"]
        for name in seen:                                   # a date the page can read, 24 hours after the provider accepted
            self.assertAlmostEqual(datetime.fromisoformat(seen[name]["deadline"]).timestamp(), accepted + 86400, delta=1, msg=name)
        self.assertEqual({name: seen[name]["controls"] for name in seen}, {"owner": True, "editor": False, "reader": False})

    def test_no_warning_no_field(self):
        self.assertNotIn("inactivity", self.get(f"/orgs/{self.org}/library", self.owner).json())
