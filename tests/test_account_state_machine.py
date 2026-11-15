"""The account lifecycle is one explicit state machine.

States: pending, approved, declined, suspended. Every status change goes
through db.transition_account, which allows only the declared moves, changes
the status with a compare-and-set, and in the same transaction applies what
the move means: a move that takes access away ends every session (token
version), forgets trusted browsers, retires live sign-in codes and withdraws
the inbox's approval; a move that grants access records the approval. The
audit event is written in that same transaction.

One inbox (canonical email) holds at most one account, enforced by a unique
index, so an address alias ("+tag", Gmail dots) can never become a second,
approved account next to a suspended one.
"""

import re
import threading
from pathlib import Path
from unittest.mock import patch

from APP import auth, db
from APP.accounts import access_control as ac
from tests.account_helpers import force_status
from tests.test_admin import ADMIN, STRONG, Base

ALL = ("pending", "approved", "declined", "suspended")
ALLOWED = {
    "approve": {"pending", "declined"},
    "decline": {"pending"},
    "suspend": {"approved"},
    "unsuspend": {"suspended"},
}
TARGET = {"approve": "approved", "decline": "declined", "suspend": "suspended", "unsuspend": "approved"}


class TransitionTableTest(Base):
    def setUp(self):
        super().setUp()
        self.admin = self.user(ADMIN)

    def test_every_declared_move_lands_in_its_target(self):
        for action, sources in ALLOWED.items():
            for source in sources:
                with self.subTest(action=action, source=source):
                    member = self.user(f"{action}-{source}@example.org")
                    force_status(member["id"], source)
                    db.transition_account(member["id"], action, actor=self.admin)
                    self.assertEqual(db.get_user_by_id(member["id"])["status"], TARGET[action])

    def test_every_other_move_is_refused_and_changes_nothing(self):
        for action, sources in ALLOWED.items():
            for source in set(ALL) - sources:
                with self.subTest(action=action, source=source):
                    member = self.user(f"no-{action}-{source}@example.org")
                    force_status(member["id"], source)
                    before = db.get_user_by_id(member["id"])
                    with self.assertRaises(db.TransitionRefused) as caught:
                        db.transition_account(member["id"], action, actor=self.admin)
                    self.assertEqual(caught.exception.current, source)
                    after = db.get_user_by_id(member["id"])
                    self.assertEqual((after["status"], after["token_version"]), (source, before["token_version"]))
                    self.assertEqual([e for e in self.events() if e["type"] == f"admin.{action}"], [])

    def test_an_unknown_action_or_account_is_refused(self):
        member = self.user("judge@example.org")
        with self.assertRaises(ValueError):
            db.transition_account(member["id"], "delete", actor=self.admin)
        with self.assertRaises(LookupError):
            db.transition_account("no-such-id", "suspend", actor=self.admin)

    def test_only_one_of_two_simultaneous_moves_wins(self):
        member = self.user("judge@example.org")
        results, barrier = [], threading.Barrier(2)

        def suspend():
            barrier.wait()
            try:
                db.transition_account(member["id"], "suspend", actor=self.admin)
                results.append("moved")
            except db.TransitionRefused:
                results.append("refused")

        threads = [threading.Thread(target=suspend) for _ in range(2)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(sorted(results), ["moved", "refused"])
        self.assertEqual(db.get_user_by_id(member["id"])["token_version"], member["token_version"] + 1)
        self.assertEqual(len(self.events("admin.suspend")), 1)

    def test_no_other_code_writes_an_account_status(self):
        writers = []
        for path in Path("APP").rglob("*.py"):
            for n, line in enumerate(path.read_text().splitlines(), 1):
                if re.search(r"UPDATE\s+users\s+SET\s+status\b", line, re.IGNORECASE):
                    writers.append(f"{path}:{n}")
        self.assertEqual(len(writers), 1, writers)
        self.assertFalse(hasattr(db, "set_user_status"))


class MoveEffectsTest(Base):
    def setUp(self):
        super().setUp()
        self.admin = self.user(ADMIN)
        self.member = self.user("judge@example.org", password_hash=auth.hash_password(STRONG))
        db.approve_access(self.member["email"])

    def live_codes(self):
        with db._connect() as conn:
            return conn.execute("SELECT COUNT(*) FROM otp_codes WHERE user_id = ? AND consumed_at IS NULL",
                                (self.member["id"],)).fetchone()[0]

    def test_taking_access_away_ends_sessions_browsers_codes_and_the_approval(self):
        for action, source in (("suspend", "approved"), ("decline", "pending")):
            with self.subTest(action):
                force_status(self.member["id"], source)
                db.approve_access(self.member["email"])
                db.add_trusted_browser(self.member["id"], "h" * 64, "laptop", 30)
                db.create_login_code(self.member["id"], "c" * 64)
                version = db.get_user_by_id(self.member["id"])["token_version"]
                db.transition_account(self.member["id"], action, actor=self.admin, reason="abuse")
                after = db.get_user_by_id(self.member["id"])
                self.assertEqual(after["token_version"], version + 1)
                self.assertEqual(after["status_reason"], "abuse")
                self.assertEqual(db.list_trusted_browsers(self.member["id"]), [])
                self.assertEqual(self.live_codes(), 0)
                self.assertFalse(db.is_access_approved(self.member["email"]))

    def test_granting_access_records_the_approval_and_keeps_sessions(self):
        for action, source in (("unsuspend", "suspended"), ("approve", "declined")):
            with self.subTest(action):
                force_status(self.member["id"], source)
                with db._connect() as conn:
                    conn.execute("DELETE FROM access_approvals")
                version = db.get_user_by_id(self.member["id"])["token_version"]
                db.transition_account(self.member["id"], action, actor=self.admin, reason="ignored")
                after = db.get_user_by_id(self.member["id"])
                self.assertEqual((after["token_version"], after["status_reason"]), (version, None))
                self.assertTrue(db.is_access_approved(self.member["email"]))

    def test_demo_requests_follow_the_account(self):
        force_status(self.member["id"], "pending")
        with db._connect() as conn:           # a pending account's inbox has no approval
            conn.execute("DELETE FROM access_approvals")
        first = db.create_demo_request("Judge", self.member["email"], None, None)
        db.transition_account(self.member["id"], "decline", actor=self.admin)
        self.assertEqual(db.get_demo_request(first)["status"], "declined")
        second = db.create_demo_request("Judge", self.member["email"], None, None)
        db.transition_account(self.member["id"], "approve", actor=self.admin)
        self.assertEqual(db.get_demo_request(second)["status"], "approved")

    def test_the_move_writes_its_audit_event(self):
        db.transition_account(self.member["id"], "suspend", actor=self.admin, reason="abuse", country="IN")
        [event] = self.events("admin.suspend")
        self.assertEqual((event["user_id"], event["email"], event["country"]), (self.admin["id"], ADMIN, "IN"))
        self.assertIn('"target": "judge@example.org"', event["detail"])
        self.assertIn('"reason": "abuse"', event["detail"])

    def test_a_failed_move_writes_nothing_at_all(self):
        db.add_trusted_browser(self.member["id"], "h" * 64, "laptop", 30)
        with patch.object(db, "_record_event_in", side_effect=RuntimeError("disk full")):
            with self.assertRaises(RuntimeError):
                db.transition_account(self.member["id"], "suspend", actor=self.admin)
        after = db.get_user_by_id(self.member["id"])
        self.assertEqual((after["status"], after["token_version"]), ("approved", self.member["token_version"]))
        self.assertEqual(len(db.list_trusted_browsers(self.member["id"])), 1)
        self.assertTrue(db.is_access_approved(self.member["email"]))


class AdminRouteTest(Base):
    def setUp(self):
        super().setUp()
        self.admin = self.user(ADMIN)
        self.member = self.user("judge@example.org", password_hash=auth.hash_password(STRONG))

    def act(self, action, **body):
        return self.client.post(f"/admin/users/{self.member['id']}/status", headers=self.headers(self.admin),
                                json={"action": action, **body})

    def test_an_illegal_move_is_a_conflict_that_says_why(self):
        r = self.act("unsuspend")
        self.assertEqual(r.status_code, 409)
        self.assertIn("approved", r.json()["detail"])
        self.assertEqual(self.act("approve").status_code, 409)
        self.assertEqual(self.act("decline").status_code, 409)

    def test_approving_a_suspended_account_cannot_bypass_unsuspend(self):
        self.assertEqual(self.act("suspend", reason="abuse").status_code, 200)
        self.assertEqual(self.act("approve").status_code, 409)
        self.assertEqual(db.get_user_by_id(self.member["id"])["status"], "suspended")

    def test_a_session_ended_by_suspension_stays_ended_after_unsuspend(self):
        old = self.headers(self.member)
        self.assertEqual(self.client.get("/me", headers=old).status_code, 200)
        self.act("suspend")
        self.assertEqual(self.client.get("/me", headers=old).status_code, 401)
        self.act("unsuspend")
        self.assertEqual(self.client.get("/me", headers=old).status_code, 401)
        fresh = self.headers(db.get_user_by_id(self.member["id"]))
        self.assertEqual(self.client.get("/me", headers=fresh).status_code, 200)

    def test_each_move_is_recorded_once(self):
        self.act("suspend", reason="abuse")
        self.act("unsuspend")
        self.act("unsuspend")      # refused: no second event
        self.assertEqual([e["type"] for e in self.events("admin.")], ["admin.unsuspend", "admin.suspend"])

    def test_approving_a_request_never_reinstates_a_suspended_account(self):
        self.act("suspend")
        request_id = db.create_demo_request("Judge", "judge@example.org", None, None)
        r = self.client.post(f"/admin/demo-requests/{request_id}/approve", headers=self.headers(self.admin))
        self.assertEqual(r.status_code, 409)              # never "approved": nothing was
        self.assertIn("suspended", r.json()["detail"])
        self.assertEqual(db.get_user_by_id(self.member["id"])["status"], "suspended")
        self.assertEqual(db.get_demo_request(request_id)["status"], "pending")
        self.assertEqual(self.events("admin.approve_request"), [])

    def test_approving_a_request_moves_a_pending_account_through_the_machine(self):
        force_status(self.member["id"], "pending")
        request_id = db.create_demo_request("Judge", "judge@example.org", None, None)
        self.client.post(f"/admin/demo-requests/{request_id}/approve", headers=self.headers(self.admin))
        self.assertEqual(db.get_user_by_id(self.member["id"])["status"], "approved")
        self.assertEqual(len(self.events("admin.approve")), 1)


class OneAccountPerInboxTest(Base):
    def test_a_second_account_for_the_same_inbox_is_refused_by_the_database(self):
        self.user("judge@gmail.com")
        with self.assertRaises(db.IntegrityError):
            db.create_user("j.u.d.g.e+alias@gmail.com", email_verified=True)

    def test_startup_refuses_a_database_that_already_breaks_the_rule(self):
        self.user("judge@gmail.com")
        with db._connect(owner=True) as conn:     # dropping an index needs the table owner
            conn.execute("DROP INDEX idx_users_email_canonical_unique")
            conn.execute("INSERT INTO users (id, email, email_verified, created_at, email_canonical, status) "
                         "VALUES ('dup', 'judge+x@gmail.com', 1, '2026-01-01', 'judge@gmail.com', 'approved')")
        with self.assertRaises(RuntimeError) as caught:
            db.init_db()
        self.assertIn("1 inbox", str(caught.exception))
        self.assertNotIn("judge", str(caught.exception))     # a count, never the addresses

    def oauth(self, provider, email, uid):
        target = "exchange_github_code" if provider == "github" else "exchange_google_code"
        body = {"code": "c"} if provider == "github" else {"code": "c", "redirect_uri": "http://localhost/cb"}
        with patch(f"APP.main.auth.{target}", return_value={"email": email, "provider_user_id": uid}):
            return self.client.post(f"/auth/{provider}/callback", json=body)

    def test_two_first_sign_ins_for_one_inbox_at_once_share_one_account(self):
        real_create = db.create_user

        def lose_the_race(email, **kw):
            real_create("judge@gmail.com", email_verified=True)    # the other request got there first
            return real_create(email, **kw)

        with patch.object(db, "create_user", side_effect=lose_the_race):
            user_id = db.get_or_create_user_for_oauth("Judge+x@Gmail.com", "github", "gh-1")
        self.assertEqual(db.get_user_by_id(user_id)["email"], "judge@gmail.com")
        self.assertEqual(db.get_user_by_identity("github", "gh-1")["id"], user_id)

    def test_an_alias_signs_in_to_the_existing_account_not_a_new_one(self):
        member = self.user("judge@gmail.com")
        force_status(member["id"], "suspended")
        for provider in ("github", "google"):
            with self.subTest(provider):
                r = self.oauth(provider, "j.udge+tag@gmail.com", f"{provider}-77")
                self.assertEqual((r.status_code, r.headers.get("X-Citely-Account")), (403, "suspended"))
        with db._connect() as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM users WHERE email_canonical = ?",
                                          (ac.canonical_email("judge@gmail.com"),)).fetchone()[0], 1)
        self.assertEqual(self.events("auth.signup"), [])
