"""Story A (personal organizations), steps 1 and 2: the organization's life (create, rename, close) and its memberships.

State design: docs/EPIC3-ORG-STORY-A-DESIGN.md. One owner of each fact: `workspaces.state` moves only through `db.transition_org`,
a person's membership only through `membership_join / leave / remove / set_role`, and the seat count is derived (never stored).
Runs against a real PostgreSQL (tests/test_admin.py Base)."""
import threading
from concurrent.futures import ThreadPoolExecutor

from APP import db
from APP.accounts import authz, entitlements
from tests import test_admin
from tests.safety_helpers import owner_rows


class OrgBase(test_admin.Base):
    def setUp(self):
        super().setUp()
        self.owner = self.user("owner@example.org")
        self.admin_user = self.user(test_admin.ADMIN)

    def person(self, n):
        self._people = getattr(self, "_people", {})
        if n not in self._people:
            self._people[n] = self.user(f"person{n}@example.org")
        return self._people[n]

    def org(self, name="Study Group", owner=None):
        return db.create_org((owner or self.owner)["id"], name)

    def role_of(self, org_id, user):
        rows = owner_rows("SELECT role, state FROM memberships WHERE workspace_id = ? AND user_id = ?", (org_id, user["id"]))
        return rows[0] if rows else None

    def events(self, type):
        return owner_rows("SELECT user_id, detail FROM events WHERE type = ? ORDER BY id", (type,))


class CreatingAnOrganization(OrgBase):
    def test_an_approved_person_becomes_the_owner_of_a_new_active_organization(self):
        org = self.org("  Study Group  ")
        [(kind, name, state, created_by)] = owner_rows("SELECT kind, name, state, created_by FROM workspaces WHERE id = ?", (org,))
        self.assertEqual((kind, name, state, created_by), ("org", "Study Group", "active", self.owner["id"]))
        self.assertEqual(self.role_of(org, self.owner), ("owner", "active"))
        self.assertEqual(owner_rows("SELECT plan_id FROM workspace_plans WHERE workspace_id = ?", (org,)), [("organization",)])
        self.assertEqual(entitlements.effective(org)["members"], 6)                   # the owner plus 5
        self.assertEqual(entitlements.effective(org)["uploads"], 10)
        self.assertEqual(len(self.events("org.created")), 1)
        self.assertTrue(authz.authorize(self.owner["id"], "upload", tenant_id=org).allowed)

    def test_the_name_is_trimmed_text_of_one_to_forty_characters(self):
        for bad in ("", "   ", "x" * 41, "a\nb", "a\x00b", "‮evil", None, 5):
            with self.subTest(name=bad), self.assertRaises(db.OrgError) as caught:
                self.org(bad)
            self.assertEqual(caught.exception.code, "name_invalid")
        self.assertEqual(owner_rows("SELECT COUNT(*) FROM workspaces WHERE kind = 'org'"), [(0,)])

    def test_only_an_approved_account_may_create_one(self):
        for status in ("pending", "declined", "suspended"):
            who = self.user(f"{status}@example.org")
            with db._connect(owner=True) as conn:
                conn.execute("UPDATE users SET status = ? WHERE id = ?", (status, who["id"]))
            with self.subTest(status=status), self.assertRaises(db.OrgError) as caught:
                self.org(owner=who)
            self.assertEqual(caught.exception.code, "not_approved")

    def test_one_organization_per_person_until_it_is_closed(self):
        first = self.org()
        with self.assertRaises(db.OrgError) as caught:
            self.org("Second")
        self.assertEqual(caught.exception.code, "already_owner")
        db.transition_org(first, "close", actor=self.owner["id"])
        self.assertTrue(self.org("Second"))

    def test_two_creates_at_once_make_one_organization(self):
        gate = threading.Barrier(2)

        def create(n):
            gate.wait()
            try:
                return self.org(f"Race {n}")
            except db.OrgError as error:
                return error.code
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(create, (1, 2)))
        self.assertEqual(owner_rows("SELECT COUNT(*) FROM workspaces WHERE kind = 'org' AND created_by = ?", (self.owner["id"],)), [(1,)])
        self.assertEqual(sum(1 for r in results if r == "already_owner"), 1)


class RenamingAndClosing(OrgBase):
    def test_rename_changes_the_name_and_writes_one_event(self):
        org = self.org()
        self.assertTrue(db.rename_org(org, " Study Circle ", actor=self.owner["id"]))
        self.assertEqual(owner_rows("SELECT name FROM workspaces WHERE id = ?", (org,)), [("Study Circle",)])
        self.assertEqual(len(self.events("org.renamed")), 1)
        with self.assertRaises(db.OrgError):
            db.rename_org(org, "", actor=self.owner["id"])

    def test_rename_refuses_a_closed_organization_and_a_personal_workspace(self):
        org = self.org()
        db.transition_org(org, "close", actor=self.owner["id"])
        with self.assertRaises(db.OrgError) as caught:
            db.rename_org(org, "New", actor=self.owner["id"])
        self.assertEqual(caught.exception.code, "closed")
        with self.assertRaises(db.OrgError) as caught:
            db.rename_org(self.owner["id"], "New", actor=self.owner["id"])          # a personal workspace is not an organization
        self.assertEqual(caught.exception.code, "not_found")

    def test_every_allowed_move_and_every_refused_move(self):
        org = self.org()
        self.assertTrue(db.transition_org(org, "suspend", actor=self.admin_user["id"], reason="abuse"))
        self.assertEqual(db.workspace_state(org), "suspended")
        self.assertFalse(db.transition_org(org, "suspend", actor=self.admin_user["id"]))       # already suspended: nothing moves
        self.assertTrue(db.transition_org(org, "resume", actor=self.admin_user["id"]))
        self.assertTrue(db.transition_org(org, "close", actor=self.owner["id"]))
        for action in ("resume", "suspend", "close"):
            with self.subTest(action=action):
                self.assertFalse(db.transition_org(org, action, actor=self.owner["id"]))      # closed is final
        self.assertEqual(db.workspace_state(org), "closed")
        with self.assertRaises(db.OrgError):
            db.transition_org(org, "reopen", actor=self.owner["id"])                           # no such move
        with self.assertRaises(db.OrgError) as caught:
            db.transition_org(self.owner["id"], "close", actor=self.owner["id"])                # never a personal workspace
        self.assertEqual(caught.exception.code, "not_found")

    def test_every_move_writes_one_event_in_its_own_transaction(self):
        org = self.org()
        db.transition_org(org, "suspend", actor=self.admin_user["id"], reason="abuse")
        db.transition_org(org, "suspend", actor=self.admin_user["id"])                          # a refused move writes nothing
        self.assertEqual(len(self.events("org.suspend")), 1)

    def test_a_closed_or_suspended_organization_is_refused_on_the_next_request(self):
        org = self.org()
        self.assertTrue(authz.authorize(self.owner["id"], "list_documents", tenant_id=org).allowed)
        db.transition_org(org, "suspend", actor=self.admin_user["id"])
        self.assertEqual(authz.authorize(self.owner["id"], "list_documents", tenant_id=org, record=False).reason, "workspace_unavailable")
        db.transition_org(org, "resume", actor=self.admin_user["id"])
        db.transition_org(org, "close", actor=self.owner["id"])
        self.assertEqual(authz.authorize(self.owner["id"], "list_documents", tenant_id=org, record=False).reason, "workspace_unavailable")

    def test_two_closes_at_once_move_it_once(self):
        org = self.org()
        gate = threading.Barrier(2)

        def close(_):
            gate.wait()
            return db.transition_org(org, "close", actor=self.owner["id"])
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(close, (1, 2)))
        self.assertEqual(sorted(results), [False, True])
        self.assertEqual(len(self.events("org.close")), 1)


class Memberships(OrgBase):
    def test_the_owner_plus_five_fit_and_the_seventh_place_is_refused(self):
        org = self.org()
        for n in range(1, 6):
            db.membership_join(org, self.person(n)["id"], "reader", actor=self.owner["id"])
        self.assertEqual(db.org_seats(org), {"members": 6, "invitations": 0, "used": 6, "limit": 6})
        with self.assertRaises(db.OrgError) as caught:
            db.membership_join(org, self.person(6)["id"], "reader", actor=self.owner["id"])
        self.assertEqual(caught.exception.code, "org_full")
        self.assertIsNone(self.role_of(org, self.person(6)))

    def test_roles_are_the_existing_ones_editor_is_content_manager_and_read_only_is_member(self):
        org = self.org()
        db.membership_join(org, self.person(1)["id"], "editor", actor=self.owner["id"])
        db.membership_join(org, self.person(2)["id"], "reader", actor=self.owner["id"])
        self.assertEqual(self.role_of(org, self.person(1)), ("content_manager", "active"))
        self.assertEqual(self.role_of(org, self.person(2)), ("member", "active"))
        for bad in ("owner", "admin", "content_manager", "member", "", None):
            with self.subTest(role=bad), self.assertRaises(db.OrgError) as caught:
                db.membership_join(org, self.person(3)["id"], bad, actor=self.owner["id"])
            self.assertEqual(caught.exception.code, "bad_role")

    def test_one_organization_joined_per_person_and_an_owner_may_also_join_one(self):
        a, b = self.org("A"), self.org("B", owner=self.person(1))
        joiner = self.person(2)
        db.membership_join(a, joiner["id"], "reader", actor=self.owner["id"])
        with self.assertRaises(db.OrgError) as caught:
            db.membership_join(b, joiner["id"], "reader", actor=self.owner["id"])
        self.assertEqual(caught.exception.code, "already_member")
        db.membership_join(b, self.owner["id"], "reader", actor=self.person(1)["id"])           # owns A, joins B: allowed
        with self.assertRaises(db.OrgError):
            db.membership_join(a, self.owner["id"], "reader", actor=self.owner["id"])           # never the organization they own
        with self.assertRaises(db.OrgError) as caught:
            db.membership_join(a, joiner["id"], "editor", actor=self.owner["id"])               # not twice
        self.assertEqual(caught.exception.code, "already_member")

    def test_two_people_racing_for_the_last_place_one_wins(self):
        org = self.org()
        for n in range(1, 5):
            db.membership_join(org, self.person(n)["id"], "reader", actor=self.owner["id"])
        gate = threading.Barrier(2)

        def join(n):
            gate.wait()
            try:
                db.membership_join(org, self.person(n)["id"], "reader", actor=self.owner["id"])
                return "joined"
            except db.OrgError as error:
                return error.code
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(join, (5, 6)))
        self.assertEqual(sorted(results), ["joined", "org_full"])
        self.assertEqual(db.org_seats(org)["used"], 6)

    def test_one_person_joining_two_organizations_at_once_joins_one(self):
        a, b = self.org("A"), self.org("B", owner=self.person(1))
        joiner = self.person(2)
        gate = threading.Barrier(2)

        def join(org):
            gate.wait()
            try:
                db.membership_join(org, joiner["id"], "reader", actor=joiner["id"])
                return "joined"
            except db.OrgError as error:
                return error.code
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(join, (a, b)))
        self.assertEqual(sorted(results), ["already_member", "joined"])

    def test_leave_and_remove_end_access_on_the_next_request_and_the_owner_cannot_go(self):
        org = self.org()
        p1, p2 = self.person(1), self.person(2)
        db.membership_join(org, p1["id"], "editor", actor=self.owner["id"])
        db.membership_join(org, p2["id"], "reader", actor=self.owner["id"])
        self.assertTrue(authz.authorize(p1["id"], "upload", tenant_id=org).allowed)
        self.assertTrue(db.membership_leave(org, p1["id"]))
        self.assertEqual(authz.authorize(p1["id"], "upload", tenant_id=org, record=False).reason, "not_a_member")
        self.assertTrue(db.membership_remove(org, p2["id"], actor=self.owner["id"]))
        self.assertEqual(authz.authorize(p2["id"], "list_documents", tenant_id=org, record=False).reason, "not_a_member")
        self.assertFalse(db.membership_remove(org, p2["id"], actor=self.owner["id"]))             # already removed: nothing moves
        for call in (lambda: db.membership_leave(org, self.owner["id"]), lambda: db.membership_remove(org, self.owner["id"], actor=self.owner["id"]),
                     lambda: db.membership_set_role(org, self.owner["id"], "reader", actor=self.owner["id"])):
            with self.subTest(), self.assertRaises(db.OrgError) as caught:
                call()
            self.assertEqual(caught.exception.code, "last_owner")
        self.assertEqual(db.org_seats(org)["used"], 1)                                            # the places came back
        self.assertEqual(authz.authorize(self.owner["id"], "upload", tenant_id=org).reason, "ok")

    def test_a_removed_person_can_join_again_and_set_role_changes_the_role(self):
        org = self.org()
        p = self.person(1)
        db.membership_join(org, p["id"], "reader", actor=self.owner["id"])
        db.membership_remove(org, p["id"], actor=self.owner["id"])
        db.membership_join(org, p["id"], "editor", actor=self.owner["id"])
        self.assertEqual(self.role_of(org, p), ("content_manager", "active"))
        self.assertTrue(db.membership_set_role(org, p["id"], "reader", actor=self.owner["id"]))
        self.assertEqual(self.role_of(org, p), ("member", "active"))
        self.assertFalse(db.membership_set_role(org, p["id"], "reader", actor=self.owner["id"]))   # already that role: nothing moves
        with self.assertRaises(db.OrgError) as caught:
            db.membership_set_role(org, self.person(2)["id"], "reader", actor=self.owner["id"])    # not a member
        self.assertEqual(caught.exception.code, "not_found")

    def test_nothing_joins_a_closed_or_personal_workspace(self):
        org = self.org()
        db.transition_org(org, "close", actor=self.owner["id"])
        with self.assertRaises(db.OrgError) as caught:
            db.membership_join(org, self.person(1)["id"], "reader", actor=self.owner["id"])
        self.assertEqual(caught.exception.code, "closed")
        with self.assertRaises(db.OrgError) as caught:
            db.membership_join(self.owner["id"], self.person(1)["id"], "reader", actor=self.owner["id"])
        self.assertEqual(caught.exception.code, "not_found")

    def test_every_move_writes_its_event(self):
        org = self.org()
        p = self.person(1)
        db.membership_join(org, p["id"], "reader", actor=self.owner["id"])
        db.membership_set_role(org, p["id"], "editor", actor=self.owner["id"])
        db.membership_remove(org, p["id"], actor=self.owner["id"])
        for kind in ("org.member_joined", "org.member_role", "org.member_removed"):
            self.assertEqual(len(self.events(kind)), 1, kind)
        q = self.person(2)
        db.membership_join(org, q["id"], "reader", actor=self.owner["id"])
        db.membership_leave(org, q["id"])
        self.assertEqual(len(self.events("org.member_left")), 1)
