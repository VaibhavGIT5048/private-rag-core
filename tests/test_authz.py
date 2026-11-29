"""Epic 03, T3.1.3: one permission service (docs/EPIC3-3.1-DESIGN.md, section 5).

`authorize(user, action, resource)` decides role x action for the workspace that owns the resource. It denies by default,
looks the answer up on every call (nothing is cached or put in a token), logs every denial without document text, and a
denied resource looks exactly like one that does not exist (the routes answer 404). No state machine: a function of rows
that other machines own (membership, workspace state). `denials` is an append-only log with an age-based exit."""
import unittest
from datetime import datetime, timedelta, timezone

from APP import db, rls
from APP.accounts import authz
from tests.test_rls import Rls, needs_server


def rows(sql, params=()):
    with db._connect(owner=True) as conn:
        return [tuple(r) for r in conn.execute(sql, params).fetchall()]


class CapabilityTable(unittest.TestCase):
    def test_every_role_and_action_is_declared_and_nothing_is_undeclared(self):
        self.assertEqual(set(authz.CAPABILITIES), set(authz.ROLES))
        for role, actions in authz.CAPABILITIES.items():
            self.assertTrue(actions <= set(authz.ACTIONS), f"{role} has an undeclared action: {actions - set(authz.ACTIONS)}")

    def test_the_owner_can_do_everything_and_nobody_can_do_more_than_the_owner(self):
        self.assertEqual(authz.CAPABILITIES["owner"], set(authz.ACTIONS) - {"leave_organization", "chat_read", "chat_post"})        # leaving belongs to organizations
        for actions in authz.CAPABILITIES.values():
            self.assertTrue(actions <= authz.CAPABILITIES["owner"])

    def test_the_default_member_is_chat_only(self):
        member = authz.CAPABILITIES["member"]
        self.assertEqual(member, {"list_documents", "ask", "read_citation_passage", "use_private_chat"})
        for forbidden in ("upload", "delete_document", "download_original", "export", "manage_members", "manage_workspace", "read_document", "organize"):
            self.assertNotIn(forbidden, member)

    def test_roles_only_ever_grow_from_member_to_owner(self):
        c = authz.CAPABILITIES
        self.assertTrue(c["member"] <= c["content_manager"] <= c["admin"] <= c["owner"])

    def test_only_the_owner_manages_the_workspace_itself_and_only_owner_and_admin_manage_members(self):
        for role, actions in authz.CAPABILITIES.items():
            self.assertEqual("manage_workspace" in actions, role == "owner", role)
            self.assertEqual("manage_members" in actions, role in ("owner", "admin"), role)

    def test_a_content_manager_manages_content_but_not_people(self):
        cm = authz.CAPABILITIES["content_manager"]
        self.assertTrue({"upload", "delete_document", "read_document", "download_original", "organize"} <= cm)
        self.assertFalse({"manage_members", "manage_workspace"} & cm)


@needs_server
class Authorize(Rls):
    TEAM = "ws-team-1"

    def setUp(self):
        super().setUp()
        with db.as_service():
            self.member = db.create_user("member@example.invalid", email_verified=True)
            self.admin = db.create_user("admin@example.invalid", email_verified=True)
            self.manager = db.create_user("manager@example.invalid", email_verified=True)
            self.removed = db.create_user("removed@example.invalid", email_verified=True)
            self.invited = db.create_user("invited@example.invalid", email_verified=True)
            with db._connect() as conn:
                conn.execute("INSERT INTO workspaces (id, kind, name, state, created_at) VALUES (?, 'team', 'T', 'active', 'now')", (self.TEAM,))
                for user, role, state in ((self.a, "owner", "active"), (self.member, "member", "active"), (self.admin, "admin", "active"),
                                          (self.manager, "content_manager", "active"), (self.removed, "member", "removed"),
                                          (self.invited, "member", "invited")):
                    conn.execute("INSERT INTO memberships (workspace_id, user_id, role, state) VALUES (?, ?, ?, ?)", (self.TEAM, user, role, state))
        with db._connect(owner=True) as conn:           # a team document, owned by the workspace, created by A
            conn.execute("INSERT INTO documents (id, owner_id, filename, ingested_at, tenant_id) VALUES ('team-doc', ?, 'team.pdf', 'now', ?)", (self.a, self.TEAM))

    def allowed(self, user, action, **kw):
        return authz.authorize(user, action, **kw).allowed

    def test_a_user_owns_their_personal_workspace_and_can_do_everything_there(self):
        for action in set(authz.ACTIONS) - {"leave_organization", "chat_read", "chat_post"}:        # leaving belongs to organizations
            with self.subTest(action=action):
                self.assertTrue(self.allowed(self.b, action, resource=authz.Resource("document", self.doc_b)))
                self.assertTrue(self.allowed(self.b, action, tenant_id=self.b))

    def test_a_resource_is_authorized_against_the_workspace_that_owns_it(self):
        self.assertFalse(self.allowed(self.b, "read_document", resource=authz.Resource("document", self.doc_a)))     # Alice's, not Bob's
        self.assertTrue(self.allowed(self.a, "read_document", resource=authz.Resource("document", self.doc_a)))

    def test_a_team_document_follows_the_role_in_the_team(self):
        team_doc = authz.Resource("document", "team-doc")
        expect = {"member": {"list_documents": True, "ask": True, "read_document": False, "upload": False, "delete_document": False,
                             "download_original": False, "read_citation_passage": True},
                  "manager": {"upload": True, "delete_document": True, "read_document": True, "manage_members": False},
                  "admin": {"manage_members": True, "manage_workspace": False, "delete_document": True}}
        for user, role in ((self.member, "member"), (self.manager, "manager"), (self.admin, "admin")):
            for action, want in expect[role].items():
                with self.subTest(role=role, action=action):
                    self.assertEqual(self.allowed(user, action, resource=team_doc), want)
        self.assertTrue(self.allowed(self.a, "manage_workspace", resource=team_doc))      # the owner

    def test_the_role_that_counts_is_the_one_in_the_workspace_that_owns_the_resource(self):
        # Dave-like user: owner of their own personal workspace, plain member of the team. The team's rules apply to the team's document.
        with db.as_service(), db._connect() as conn:
            conn.execute("UPDATE memberships SET role = 'member' WHERE user_id = ?", (self.a,))
        team_doc = authz.Resource("document", "team-doc")
        self.assertFalse(self.allowed(self.a, "delete_document", resource=team_doc))
        self.assertTrue(self.allowed(self.a, "delete_document", resource=authz.Resource("document", self.doc_a)))     # their own workspace

    def test_outsiders_and_non_active_members_are_refused(self):
        team_doc = authz.Resource("document", "team-doc")
        for user in (self.b, self.removed, self.invited):
            with self.subTest(user=user):
                d = authz.authorize(user, "list_documents", resource=team_doc)
                self.assertFalse(d.allowed)
                self.assertEqual(d.reason, "not_a_member")

    def test_a_removed_member_is_refused_on_the_next_call_with_nothing_cached(self):
        team_doc = authz.Resource("document", "team-doc")
        self.assertTrue(self.allowed(self.member, "ask", resource=team_doc))
        with db.as_service(), db._connect() as conn:
            conn.execute("UPDATE memberships SET state = 'removed' WHERE user_id = ?", (self.member,))
        self.assertFalse(self.allowed(self.member, "ask", resource=team_doc))

    def test_a_suspended_or_closed_workspace_refuses_everyone_including_its_owner(self):
        team_doc = authz.Resource("document", "team-doc")
        for state in ("suspended", "closed", "provisioning"):
            with db.as_service(), db._connect() as conn:
                conn.execute("UPDATE workspaces SET state = ? WHERE id = ?", (state, self.TEAM))
            for user in (self.a, self.member):
                with self.subTest(state=state):
                    d = authz.authorize(user, "ask", resource=team_doc)
                    self.assertEqual((d.allowed, d.reason), (False, "workspace_unavailable"))

    def test_an_unknown_resource_is_denied_the_same_as_a_forbidden_one_from_the_callers_side(self):
        missing = authz.authorize(self.b, "read_document", resource=authz.Resource("document", "no-such"))
        forbidden = authz.authorize(self.b, "read_document", resource=authz.Resource("document", self.doc_a))
        self.assertFalse(missing.allowed or forbidden.allowed)
        self.assertEqual(missing.http_status, forbidden.http_status)
        self.assertEqual(missing.http_status, 404)

    def test_an_unknown_action_or_resource_kind_is_denied(self):
        self.assertFalse(authz.authorize(self.a, "launch_missiles", tenant_id=self.a).allowed)
        self.assertFalse(authz.authorize(self.a, "read_document", resource=authz.Resource("spaceship", "x")).allowed)

    def test_a_resource_that_belongs_to_nobody_the_user_is_in_is_denied_even_to_a_member_elsewhere(self):
        self.assertFalse(self.allowed(self.member, "read_document", resource=authz.Resource("document", self.doc_a)))

    def test_annotations_and_jobs_resolve_to_their_workspace_too(self):
        with db.as_personal(self.a):
            annotation = db.create_annotation(self.a, workspace_id="org", conversation_id="org:" + self.doc_a, document_id=self.doc_a,
                                              kind="citation", page_number=1, quote="q")["id"]
        self.assertTrue(self.allowed(self.a, "use_private_chat", resource=authz.Resource("annotation", annotation)))
        self.assertFalse(self.allowed(self.b, "use_private_chat", resource=authz.Resource("annotation", annotation)))

    def test_the_lookup_of_a_resources_workspace_reveals_nothing_but_the_workspace(self):
        self.assertEqual(db.resource_tenant("document", self.doc_a), self.a)
        self.assertIsNone(db.resource_tenant("document", "no-such"))
        self.assertIsNone(db.resource_tenant("spaceship", self.doc_a))


@needs_server
class Denials(Rls):
    def denial_rows(self):
        return rows("SELECT actor_id, resource_type, action, reason FROM denials ORDER BY at")

    def test_every_denial_is_logged_with_actor_resource_type_action_and_reason_and_no_document_text(self):
        authz.authorize(self.b, "read_document", resource=authz.Resource("document", self.doc_a))
        self.assertEqual(self.denial_rows(), [(self.b, "document", "read_document", "not_a_member")])
        columns = {r[0] for r in rows("SELECT column_name FROM information_schema.columns WHERE table_schema = current_schema() AND table_name = 'denials'")}
        self.assertEqual(columns, {"id", "at", "actor_id", "resource_type", "action", "reason"})      # no field could hold content or the resource id

    def test_an_allowed_call_writes_nothing(self):
        authz.authorize(self.a, "read_document", resource=authz.Resource("document", self.doc_a))
        self.assertEqual(self.denial_rows(), [])

    def test_a_guessing_flood_is_bounded_per_actor_per_minute(self):
        for _ in range(db.DENIALS_PER_ACTOR_MINUTE + 25):
            authz.authorize(self.b, "read_document", resource=authz.Resource("document", self.doc_a))
        self.assertEqual(len(self.denial_rows()), db.DENIALS_PER_ACTOR_MINUTE)
        authz.authorize(self.a, "read_document", resource=authz.Resource("document", self.doc_b))        # another actor is not starved
        self.assertEqual(len(self.denial_rows()), db.DENIALS_PER_ACTOR_MINUTE + 1)

    def test_the_log_is_written_outside_the_refused_requests_own_transaction(self):
        try:
            with db._connect() as conn:                                       # a request transaction that ends in a rollback
                authz.authorize(self.b, "read_document", resource=authz.Resource("document", self.doc_a))
                raise RuntimeError("the request failed")
        except RuntimeError:
            pass
        self.assertEqual(len(self.denial_rows()), 1)

    def test_a_request_cannot_read_write_or_delete_the_log(self):
        authz.authorize(self.b, "read_document", resource=authz.Resource("document", self.doc_a))
        with db.as_personal(self.b), db._connect() as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM denials").fetchone()[0], 0)
            with self.assertRaises(Exception):
                conn.execute("INSERT INTO denials (id, at, actor_id, resource_type, action, reason) VALUES ('x', 'now', 'b', 'document', 'a', 'r')")
        with db.as_personal(self.b), db._connect() as conn:
            self.assertEqual(conn.execute("DELETE FROM denials").rowcount, 0)
        self.assertEqual(len(self.denial_rows()), 1)

    def test_old_entries_leave_on_the_next_start_and_recent_ones_stay(self):
        old = (datetime.now(timezone.utc) - timedelta(days=db.DENIALS_KEEP_DAYS + 1)).isoformat()
        with db._connect(owner=True) as conn:
            conn.execute("INSERT INTO denials (id, at, actor_id, resource_type, action, reason) VALUES ('old', ?, 'x', 'document', 'read_document', 'not_a_member')", (old,))
            conn.execute("INSERT INTO denials (id, at, actor_id, resource_type, action, reason) VALUES ('new', ?, 'x', 'document', 'read_document', 'not_a_member')", (db._now(),))
        db.init_db()
        self.assertEqual({r[0] for r in rows("SELECT id FROM denials")}, {"new"})


@needs_server
class WorkspaceVisibility(Rls):
    """T3.1.1 follow-up found while building the lookup: a member must be able to read their team's workspace row (for its
    state), and nobody another team's."""

    def test_a_member_reads_their_teams_workspace_row_and_not_another_teams(self):
        with db.as_service(), db._connect() as conn:
            for ws in ("ws-1", "ws-2"):
                conn.execute("INSERT INTO workspaces (id, kind, name, state, created_at) VALUES (?, 'team', ?, 'active', 'now')", (ws, ws))
            conn.execute("INSERT INTO memberships (workspace_id, user_id, role, state) VALUES ('ws-1', ?, 'member', 'active')", (self.a,))
            conn.execute("INSERT INTO memberships (workspace_id, user_id, role, state) VALUES ('ws-2', ?, 'member', 'removed')", (self.a,))
        with db.as_personal(self.a), db._connect() as conn:
            seen = sorted(r[0] for r in conn.execute("SELECT id FROM workspaces").fetchall())
        self.assertEqual(seen, sorted([self.a, "ws-1"]))          # own personal workspace, the team they are active in; not the one they were removed from


if __name__ == "__main__":
    unittest.main()
