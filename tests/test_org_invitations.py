"""Story A, steps 3 and 4: the `member_only` account state and invitations.

An invitation is for one verified email and holds a place until it is accepted, declined, revoked or expires. It has no token: the
invited person finds it under their own invitations (by their verified, canonical email) and accepts it by id, so a forwarded
message is useless by construction. Accepting moves the membership, the invitation and (for a pending account) the account to
`member_only` in ONE transaction. Runs against a real PostgreSQL."""
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

from APP import db
from APP.accounts import authz
from tests.safety_helpers import owner_rows
from tests.test_orgs import OrgBase


class InviteBase(OrgBase):
    def setUp(self):
        super().setUp()
        self.org_id = self.org()

    def invitee(self, n=1, *, status="approved", verified=True):
        who = self.user(f"invitee{n}@example.org")
        with db._connect(owner=True) as conn:
            conn.execute("UPDATE users SET status = ?, email_verified = ? WHERE id = ?", (status, int(verified), who["id"]))
        return db.get_user_by_id(who["id"])

    def invite(self, email, role="editor"):
        return db.issue_invitation(self.org_id, email, role, actor=self.owner["id"])

    def state_of(self, invitation_id):
        return owner_rows("SELECT state FROM org_invitations WHERE id = ?", (invitation_id,))[0][0]

    def status_of(self, user):
        return owner_rows("SELECT status FROM users WHERE id = ?", (user["id"],))[0][0]


class TheMemberOnlyAccount(InviteBase):
    def test_accepting_moves_a_pending_account_to_member_only_without_ending_its_session_or_approving_it(self):
        who = self.invitee(status="pending")
        before = owner_rows("SELECT token_version FROM users WHERE id = ?", (who["id"],))
        inv = self.invite(who["email"])
        db.accept_invitation(who["id"], inv["id"])
        self.assertEqual(self.status_of(who), "member_only")
        self.assertEqual(owner_rows("SELECT token_version FROM users WHERE id = ?", (who["id"],)), before)
        self.assertEqual(owner_rows("SELECT COUNT(*) FROM access_approvals WHERE email_canonical = ?", (who["email"],)), [(0,)])

    def test_the_platform_owner_approves_or_declines_a_member_only_account_and_cannot_suspend_it(self):
        who = self.invitee(status="pending")
        db.accept_invitation(who["id"], self.invite(who["email"])["id"])
        with self.assertRaises(db.TransitionRefused):                          # unsuspending always approves, so suspend never starts here
            db.transition_account(who["id"], "suspend", actor=self.admin_user, reason="abuse")
        db.transition_account(who["id"], "decline", actor=self.admin_user)     # the block: ends its sessions, withdraws nothing it never had
        self.assertEqual(self.status_of(who), "declined")
        other = self.invitee(2, status="pending")
        db.accept_invitation(other["id"], self.invite(other["email"])["id"])
        db.transition_account(other["id"], "approve", actor=self.admin_user)
        self.assertEqual(self.status_of(other), "approved")

    def test_an_ordinary_suspended_account_is_still_approved_by_unsuspending(self):
        who = self.invitee(status="approved")
        db.transition_account(who["id"], "suspend", actor=self.admin_user, reason="abuse")
        db.transition_account(who["id"], "unsuspend", actor=self.admin_user)
        self.assertEqual(self.status_of(who), "approved")

    def test_a_member_only_account_cannot_create_an_organization_until_approved(self):
        who = self.invitee(status="pending")
        db.accept_invitation(who["id"], self.invite(who["email"])["id"])
        with self.assertRaises(db.OrgError) as caught:
            db.create_org(who["id"], "Mine")
        self.assertEqual(caught.exception.code, "not_approved")
        db.transition_account(who["id"], "approve", actor=self.admin_user)
        self.assertTrue(db.create_org(who["id"], "Mine"))

    def test_pending_review_lists_member_only_accounts_with_the_pending_ones_and_the_overview_counts_them(self):
        who = self.invitee(status="pending")
        db.accept_invitation(who["id"], self.invite(who["email"])["id"])
        waiting = self.invitee(2, status="pending")
        rows, total = db.admin_user_list(status="review")
        self.assertEqual({(r["email"], r["status"]) for r in rows}, {(who["email"], "member_only"), (waiting["email"], "pending")})
        self.assertEqual(total, 2)
        self.assertIn("member_only", db.ACCOUNT_STATUSES)
        self.assertEqual(db.admin_user_list(status="members")[1] >= 1, True)               # a member_only account counts as a member

    def test_a_member_only_account_is_not_blocked_from_using_citely(self):
        from APP.auth import service
        who = self.invitee(status="pending")
        db.accept_invitation(who["id"], self.invite(who["email"])["id"])
        self.assertIsNone(service.account_block(db.get_user_by_id(who["id"]), "/documents"))

    def test_a_declined_or_suspended_account_is_never_moved_by_an_invitation(self):
        for status in ("declined", "suspended"):
            who = self.invitee(1 if status == "declined" else 2, status=status)
            inv = self.invite(who["email"])
            with self.subTest(status=status), self.assertRaises(db.OrgError) as caught:
                db.accept_invitation(who["id"], inv["id"])
            self.assertEqual(caught.exception.code, "not_allowed")
            self.assertEqual(self.status_of(who), status)
            self.assertEqual(self.state_of(inv["id"]), "issued")

    def test_pending_and_member_only_are_refused_everywhere_but_the_invitation_paths(self):
        from APP.auth import service
        self.assertIn("/me/invitations", service.ACCOUNT_OPEN_PATHS)
        self.assertIn("/invitations/accept", service.ACCOUNT_OPEN_PATHS)
        self.assertIn("/invitations/decline", service.ACCOUNT_OPEN_PATHS)
        who = self.invitee(status="pending")
        self.assertIsNotNone(service.account_block(db.get_user_by_id(who["id"]), "/documents"))


class TheUnlockBound(InviteBase):
    """An approved person can bring in at most 5 unapproved accounts (ever, across organizations); the 6th is told at INVITING time,
    not after they have signed up, unless the address already belongs to an approved or member_only account."""

    def unlock_five(self):
        for n in range(1, 6):
            who = self.invitee(n, status="pending")
            db.accept_invitation(who["id"], self.invite(who["email"])["id"])
            db.membership_remove(self.org_id, who["id"], actor=self.owner["id"])           # leaving does not give the unlock back

    def test_the_sixth_new_account_is_refused_when_inviting_and_when_accepting(self):
        self.unlock_five()
        with self.assertRaises(db.OrgError) as caught:
            self.invite("brand-new@example.org")                                             # no account yet: it would be a sixth unlock
        self.assertEqual(caught.exception.code, "unlock_limit")
        late = self.invitee(6, status="pending")
        with db._connect(owner=True) as conn:                                                # an invitation made before the limit was reached
            conn.execute("INSERT INTO org_invitations (id, workspace_id, email, email_canonical, role, state, invited_by, created_at, expires_at) "
                         "VALUES ('late-inv', ?, ?, ?, 'editor', 'issued', ?, now(), now() + interval '1 day')",
                         (self.org_id, late["email"], late["email"], self.owner["id"]))
        with self.assertRaises(db.OrgError) as caught:
            db.accept_invitation(late["id"], "late-inv")
        self.assertEqual(caught.exception.code, "unlock_limit")
        self.assertEqual(self.status_of(late), "pending")

    def test_inviting_an_address_that_already_has_an_approved_account_is_always_allowed(self):
        self.unlock_five()
        approved = self.invitee(7, status="approved")
        self.assertTrue(self.invite(approved["email"])["id"])

    def test_the_bound_follows_the_person_not_the_organization(self):
        self.unlock_five()
        db.transition_org(self.org_id, "close", actor=self.owner["id"])
        second = db.create_org(self.owner["id"], "Second")
        with self.assertRaises(db.OrgError) as caught:
            db.issue_invitation(second, "another-new@example.org", "editor", actor=self.owner["id"])
        self.assertEqual(caught.exception.code, "unlock_limit")


class IssuingAnInvitation(InviteBase):
    def test_an_invitation_holds_a_place_and_expires_after_seven_days(self):
        inv = self.invite("friend@example.org")
        self.assertEqual((inv["email"], inv["role"], self.state_of(inv["id"])), ("friend@example.org", "editor", "issued"))
        self.assertEqual(db.org_seats(self.org_id), {"members": 1, "invitations": 1, "used": 2, "limit": 6})
        days = (datetime.fromisoformat(str(inv["expires_at"])) - datetime.now(timezone.utc)).total_seconds() / 86400
        self.assertTrue(6.9 < days <= 7.0, days)

    def test_the_owner_plus_five_places_count_members_and_live_invitations_together(self):
        for n in range(1, 4):
            db.membership_join(self.org_id, self.person(n)["id"], "reader", actor=self.owner["id"])
        self.invite("a@example.org")
        self.invite("b@example.org")                                   # 1 owner + 3 members + 2 invitations = 6
        with self.assertRaises(db.OrgError) as caught:
            self.invite("c@example.org")
        self.assertEqual(caught.exception.code, "org_full")
        with self.assertRaises(db.OrgError) as caught:
            db.membership_join(self.org_id, self.person(4)["id"], "reader", actor=self.owner["id"])    # a direct join cannot take a held place
        self.assertEqual(caught.exception.code, "org_full")

    def test_refused_invitations(self):
        db.membership_join(self.org_id, self.person(1)["id"], "reader", actor=self.owner["id"])
        self.invite("held@example.org")
        cases = [("not-an-email", "editor", "email_invalid"), ("", "editor", "email_invalid"), (None, "editor", "email_invalid"),
                 ("x@example.org", "owner", "bad_role"), ("x@example.org", "admin", "bad_role"),
                 (self.person(1)["email"], "editor", "already_member"), (self.owner["email"], "editor", "already_member"),
                 ("Held@Example.org", "editor", "already_invited"), ("a" * 300 + "@example.org", "editor", "email_invalid")]
        for email, role, code in cases:
            with self.subTest(email=str(email)[:20], role=role), self.assertRaises(db.OrgError) as caught:
                self.invite(email, role) if role != "x" else None
            self.assertEqual(caught.exception.code, code)

    def test_only_an_approved_owner_invites_and_a_closed_organization_does_not(self):
        with db._connect(owner=True) as conn:
            conn.execute("UPDATE users SET status = 'suspended' WHERE id = ?", (self.owner["id"],))
        with self.assertRaises(db.OrgError) as caught:
            self.invite("friend@example.org")
        self.assertEqual(caught.exception.code, "not_approved")
        with db._connect(owner=True) as conn:
            conn.execute("UPDATE users SET status = 'approved' WHERE id = ?", (self.owner["id"],))
        db.transition_org(self.org_id, "close", actor=self.owner["id"])
        with self.assertRaises(db.OrgError) as caught:
            self.invite("friend@example.org")
        self.assertEqual(caught.exception.code, "closed")

    def test_the_same_address_spelled_another_way_is_the_same_invitation(self):
        self.invite("first.last+tag@gmail.com")
        with self.assertRaises(db.OrgError) as caught:
            self.invite("firstlast@gmail.com")
        self.assertEqual(caught.exception.code, "already_invited")

    def test_closing_the_organization_revokes_every_live_invitation(self):
        inv = self.invite("friend@example.org")
        db.transition_org(self.org_id, "close", actor=self.owner["id"])
        self.assertEqual(self.state_of(inv["id"]), "revoked")


class AcceptingAnInvitation(InviteBase):
    def test_the_invited_person_joins_with_the_role_and_the_invitation_is_used_once(self):
        who = self.invitee()
        inv = self.invite(who["email"], "reader")
        self.assertEqual(db.accept_invitation(who["id"], inv["id"]), self.org_id)
        self.assertEqual(self.role_of(self.org_id, who), ("member", "active"))
        self.assertEqual(self.state_of(inv["id"]), "accepted")
        self.assertEqual(db.org_seats(self.org_id)["used"], 2)                      # the held place became a member, not a second place
        with self.assertRaises(db.OrgError) as caught:
            db.accept_invitation(who["id"], inv["id"])
        self.assertEqual(caught.exception.code, "used")
        db.membership_leave(self.org_id, who["id"])
        with self.assertRaises(db.OrgError) as caught:
            db.accept_invitation(who["id"], inv["id"])                              # leaving does not revive it
        self.assertEqual(caught.exception.code, "used")

    def test_only_the_invited_verified_address_can_accept_and_nothing_changes_otherwise(self):
        invited = self.invitee(1)
        inv = self.invite(invited["email"])
        stranger = self.invitee(2)
        unverified = self.invitee(3, verified=False)
        other = self.invite(unverified["email"])
        for who, invitation, code in ((stranger, inv, "wrong_email"), (unverified, other, "email_unverified")):
            with self.subTest(code=code), self.assertRaises(db.OrgError) as caught:
                db.accept_invitation(who["id"], invitation["id"])
            self.assertEqual(caught.exception.code, code)
            self.assertIsNone(self.role_of(self.org_id, who))
        self.assertEqual(self.state_of(inv["id"]), "issued")
        with self.assertRaises(db.OrgError) as caught:
            db.accept_invitation(invited["id"], "no-such-invitation")
        self.assertEqual(caught.exception.code, "not_found")

    def test_a_gmail_alias_of_the_invited_address_is_the_same_inbox(self):
        who = self.user("pers.on@gmail.com")
        inv = self.invite("person+news@gmail.com")
        self.assertEqual(db.accept_invitation(who["id"], inv["id"]), self.org_id)

    def test_an_expired_or_revoked_invitation_cannot_be_accepted(self):
        who = self.invitee()
        inv = self.invite(who["email"])
        with db._connect(owner=True) as conn:
            conn.execute("UPDATE org_invitations SET expires_at = ? WHERE id = ?", (datetime.now(timezone.utc) - timedelta(minutes=1), inv["id"]))
        with self.assertRaises(db.OrgError) as caught:
            db.accept_invitation(who["id"], inv["id"])
        self.assertEqual(caught.exception.code, "expired")
        self.assertEqual(self.state_of(inv["id"]), "expired")
        self.assertEqual(db.org_seats(self.org_id)["invitations"], 0)                # the place came back
        again = self.invite(who["email"])
        self.assertTrue(db.revoke_invitation(self.org_id, again["id"], actor=self.owner["id"]))
        with self.assertRaises(db.OrgError) as caught:
            db.accept_invitation(who["id"], again["id"])
        self.assertEqual(caught.exception.code, "revoked")

    def test_one_organization_joined_at_a_time_and_a_closed_one_is_refused(self):
        who = self.invitee()
        other_owner = self.person(1)
        other_org = db.create_org(other_owner["id"], "Other")
        db.membership_join(other_org, who["id"], "reader", actor=other_owner["id"])
        inv = self.invite(who["email"])
        with self.assertRaises(db.OrgError) as caught:
            db.accept_invitation(who["id"], inv["id"])
        self.assertEqual(caught.exception.code, "already_member")
        db.membership_leave(other_org, who["id"])
        db.transition_org(self.org_id, "close", actor=self.owner["id"])
        with self.assertRaises(db.OrgError):
            db.accept_invitation(who["id"], inv["id"])                              # it was revoked with the organization

    def test_one_person_accepting_two_invitations_at_once_joins_one_organization(self):
        who = self.invitee()
        second_owner = self.person(1)
        second_org = db.create_org(second_owner["id"], "Second")
        first = self.invite(who["email"])
        second = db.issue_invitation(second_org, who["email"], "editor", actor=second_owner["id"])
        gate = threading.Barrier(2)

        def accept(invitation):
            gate.wait()
            try:
                db.accept_invitation(who["id"], invitation["id"])
                return "joined"
            except db.OrgError as error:
                return error.code
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(accept, (first, second)))
        self.assertEqual(sorted(results), ["already_member", "joined"])

    def test_the_account_move_and_the_membership_are_one_transaction(self):
        who = self.invitee(status="pending")
        inv = self.invite(who["email"])
        with db._connect(owner=True) as conn:
            conn.execute("UPDATE workspaces SET state = 'suspended' WHERE id = ?", (self.org_id,))
        with self.assertRaises(db.OrgError):
            db.accept_invitation(who["id"], inv["id"])                              # refused: nothing moved, the account is still pending
        self.assertEqual(self.status_of(who), "pending")
        self.assertEqual(self.state_of(inv["id"]), "issued")


class RevokingDecliningAndResending(InviteBase):
    def test_revoke_is_guarded_and_listed_invitations_are_the_live_ones(self):
        a, b = self.invite("a@example.org"), self.invite("b@example.org")
        self.assertTrue(db.revoke_invitation(self.org_id, a["id"], actor=self.owner["id"]))
        self.assertFalse(db.revoke_invitation(self.org_id, a["id"], actor=self.owner["id"]))
        self.assertEqual([i["email"] for i in db.org_invitations(self.org_id)], ["b@example.org"])
        self.assertFalse(db.revoke_invitation("another-org", b["id"], actor=self.owner["id"]))      # the id of another organization finds nothing
        self.assertEqual(self.state_of(b["id"]), "issued")

    def test_the_invited_person_can_decline_and_sees_only_their_own_live_invitations(self):
        who, other = self.invitee(1), self.invitee(2)
        inv = self.invite(who["email"])
        self.invite(other["email"])
        mine = db.my_invitations(who["id"])
        self.assertEqual([(i["id"], i["org_name"]) for i in mine], [(inv["id"], "Study Group")])
        self.assertEqual(set(mine[0]), {"id", "org_name", "icon", "invited_by", "invited_by_name", "role", "expires_at"})      # nothing else about the organization: its name, and the icon its owner chose to show on the invitation
        self.assertTrue(db.decline_invitation(who["id"], inv["id"]))
        self.assertEqual(db.my_invitations(who["id"]), [])
        self.assertIsNone(self.role_of(self.org_id, who))
        self.assertFalse(db.decline_invitation(other["id"], inv["id"]))             # not theirs

    def test_resend_refreshes_the_expiry_and_is_limited_to_three_an_hour_per_organization(self):
        inv = self.invite("friend@example.org")
        with db._connect(owner=True) as conn:
            conn.execute("UPDATE org_invitations SET expires_at = ? WHERE id = ?", (datetime.now(timezone.utc) + timedelta(days=1), inv["id"]))
        for _ in range(3):
            self.assertTrue(db.resend_invitation(self.org_id, inv["id"], actor=self.owner["id"]))
        self.assertGreater(owner_rows("SELECT expires_at FROM org_invitations WHERE id = ?", (inv["id"],))[0][0], datetime.now(timezone.utc) + timedelta(days=6))
        with self.assertRaises(db.OrgError) as caught:
            db.resend_invitation(self.org_id, inv["id"], actor=self.owner["id"])
        self.assertEqual(caught.exception.code, "too_many")

    def test_every_move_writes_its_event(self):
        who = self.invitee()
        inv = self.invite(who["email"])
        db.resend_invitation(self.org_id, inv["id"], actor=self.owner["id"])
        db.accept_invitation(who["id"], inv["id"])
        for kind in ("org.invitation_sent", "org.invitation_resent", "org.invitation_accepted"):
            self.assertEqual(len(self.events(kind)), 1, kind)
