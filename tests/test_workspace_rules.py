"""Epic 03, T3.1.4 (second part): the database rules by workspace and membership (docs/EPIC3-3.1-DESIGN.md, sections 2 and 5).

A row is visible when the workspace it belongs to is the one this request named (`app.tenant_id`) AND the acting user
(`app.user_id`) is that workspace's personal owner or an active member; private rows also need the acting user to be their
creator; account tables follow the acting user whatever workspace is named. The previous image binds only the tenant (the
user's own id), so the acting user defaults to the tenant and it keeps working during a deploy and after a rollback.
Runs with service mode off, as the VM does."""
import os
import unittest

from APP import db
from tests.test_rls import Rls, needs_server

TEAM, OTHER = "ws-team", "ws-other"


def rows(sql, params=()):
    with db._connect(owner=True) as conn:
        return [tuple(r) for r in conn.execute(sql, params).fetchall()]


@needs_server
class Rules(Rls):
    def setUp(self):
        super().setUp()
        with db.as_service():
            self.erin, self.frank, self.gus = (db.create_user(f"{n}@example.invalid", email_verified=True) for n in ("erin", "frank", "gus"))
            with db._connect() as conn:
                for ws in (TEAM, OTHER):
                    conn.execute("INSERT INTO workspaces (id, kind, name, state, created_at) VALUES (?, 'team', ?, 'active', 'now')", (ws, ws))
                for ws, user, role, state in ((TEAM, self.erin, "owner", "active"), (TEAM, self.frank, "member", "active"),
                                              (OTHER, self.erin, "member", "active")):
                    conn.execute("INSERT INTO memberships (workspace_id, user_id, role, state) VALUES (?, ?, ?, ?)", (ws, user, role, state))
        with db._connect(owner=True) as conn:
            conn.execute("INSERT INTO documents (id, owner_id, filename, ingested_at, tenant_id) VALUES ('team-doc', ?, 'team.pdf', 'now', ?)", (self.erin, TEAM))
            conn.execute("INSERT INTO documents (id, owner_id, filename, ingested_at, tenant_id) VALUES ('other-doc', ?, 'other.pdf', 'now', ?)", (self.erin, OTHER))
            conn.execute("INSERT INTO documents (id, owner_id, filename, ingested_at, tenant_id) VALUES ('erin-own-doc', ?, 'own.pdf', 'now', ?)", (self.erin, self.erin))
            conn.execute("INSERT INTO chat_turns (id, document_id, owner_id, tenant_id, question, answer, sources_json, created_at, conversation_id) "
                         "VALUES ('erin-turn', 'team-doc', ?, ?, 'ERIN-PRIVATE', 'a', '[]', 'now', 'org:team-doc')", (self.erin, TEAM))

    def see(self, user, tenant, sql="SELECT id FROM documents"):
        with db.as_tenant(tenant, user), db._connect() as conn:
            return sorted(r[0] for r in conn.execute(sql).fetchall())

    def test_members_of_a_workspace_see_its_documents_and_an_outsider_sees_none(self):
        self.assertEqual(self.see(self.erin, TEAM), ["team-doc"])
        self.assertEqual(self.see(self.frank, TEAM), ["team-doc"])
        self.assertEqual(self.see(self.gus, TEAM), [])                      # names the team, is not in it
        self.assertEqual(self.see(self.gus, self.gus), [])

    def test_a_user_in_several_workspaces_sees_only_the_one_the_request_names(self):
        self.assertEqual(self.see(self.erin, TEAM), ["team-doc"])
        self.assertEqual(self.see(self.erin, OTHER), ["other-doc"])
        self.assertEqual(self.see(self.erin, self.erin), ["erin-own-doc"])    # her personal workspace

    def test_a_workspace_that_is_not_a_users_own_or_one_they_belong_to_is_empty_for_them(self):
        self.assertEqual(self.see(self.frank, OTHER), [])
        self.assertEqual(self.see(self.frank, self.erin), [])                # someone else's personal workspace

    def test_a_removed_or_invited_member_sees_nothing_on_the_very_next_query(self):
        self.assertEqual(self.see(self.frank, TEAM), ["team-doc"])
        for state in ("removed", "invited"):
            with db.as_service(), db._connect() as conn:
                conn.execute("UPDATE memberships SET state = ? WHERE user_id = ?", (state, self.frank))
            self.assertEqual(self.see(self.frank, TEAM), [], state)

    def test_private_rows_are_the_creators_even_inside_a_shared_workspace(self):
        turns = "SELECT id FROM chat_turns"
        self.assertEqual(self.see(self.erin, TEAM, turns), ["erin-turn"])
        self.assertEqual(self.see(self.frank, TEAM, turns), [], "a teammate must not read Erin's private chat")

    def test_a_request_cannot_write_into_a_workspace_it_is_not_in(self):
        with db.as_tenant(TEAM, self.gus):
            with self.assertRaises(Exception):
                with db._connect() as conn:
                    conn.execute("INSERT INTO documents (id, owner_id, filename, ingested_at, tenant_id) VALUES ('x', ?, 'x', 'now', ?)", (self.gus, TEAM))
        with db.as_tenant(self.gus, self.gus):                               # and not into one it merely names as the row's tenant
            with self.assertRaises(Exception):
                with db._connect() as conn:
                    conn.execute("INSERT INTO documents (id, owner_id, filename, ingested_at, tenant_id) VALUES ('y', ?, 'y', 'now', ?)", (self.gus, TEAM))
        self.assertEqual(rows("SELECT COUNT(*) FROM documents WHERE id IN ('x', 'y')"), [(0,)])

    def test_a_member_can_write_into_their_workspace_and_cannot_change_or_delete_a_row_of_another(self):
        with db.as_tenant(TEAM, self.frank), db._connect() as conn:
            conn.execute("INSERT INTO documents (id, owner_id, filename, ingested_at, tenant_id) VALUES ('frank-doc', ?, 'f', 'now', ?)", (self.frank, TEAM))
        with db.as_tenant(OTHER, self.frank), db._connect() as conn:
            self.assertEqual(conn.execute("UPDATE documents SET filename = 'pwned' WHERE id = 'other-doc'").rowcount, 0)
            self.assertEqual(conn.execute("DELETE FROM documents WHERE id = 'other-doc'").rowcount, 0)
        self.assertEqual(rows("SELECT filename FROM documents WHERE id = 'other-doc'"), [("other.pdf",)])

    def test_a_teammate_may_update_a_team_row_but_nobody_inserts_a_row_in_someone_elses_name(self):
        with db.as_tenant(TEAM, self.frank), db._connect() as conn:
            self.assertEqual(conn.execute("UPDATE documents SET filename = 'renamed.pdf' WHERE id = 'team-doc'").rowcount, 1)   # Erin's, in a shared workspace
        self.assertEqual(rows("SELECT filename FROM documents WHERE id = 'team-doc'"), [("renamed.pdf",)])
        with db.as_tenant(TEAM, self.frank):
            with self.assertRaises(Exception):                         # a caller that names Erin as the creator while acting as Frank
                with db._connect() as conn:
                    conn.execute("INSERT INTO documents (id, owner_id, filename, ingested_at, tenant_id) VALUES ('forged', ?, 'f', 'now', ?)", (self.erin, TEAM))

    def test_account_tables_follow_the_acting_user_whatever_workspace_is_named(self):
        with db.as_tenant(TEAM, self.frank), db._connect() as conn:
            conn.execute("INSERT INTO usage_totals (owner_id, kind, used) VALUES (?, 'question', 3)", (self.frank,))
        with db.as_tenant(TEAM, self.frank), db._connect() as conn:
            self.assertEqual(conn.execute("SELECT used FROM usage_totals").fetchone()[0], 3)     # a team request still counts against the member
        with db.as_tenant(TEAM, self.erin), db._connect() as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM usage_totals").fetchone()[0], 0)  # and is not another member's

    def test_the_previous_images_binding_works_against_the_new_rules(self):
        """The old image sets only app.tenant_id (never app.user_id, not even to an empty value) and inserts without tenant_id."""
        import hashlib
        from APP import pg
        schema = "t_" + hashlib.sha1(str(db.DB_PATH).encode()).hexdigest()[:16]      # this test's own schema (CITELY_PG_SCHEMA_PER_DB_PATH)
        conn = pg.connect(os.environ["CITELY_TEST_PG_URL"])
        self.addCleanup(conn.close)
        conn.execute(f"SET search_path TO {schema}")
        conn.execute("SET ROLE citely_app")
        conn.execute("SELECT set_config('app.tenant_id', ?, false), set_config('app.service', 'off', false)", (self.a,))
        seen = sorted(r[0] for r in conn.execute("SELECT id FROM documents").fetchall())
        conn.execute("INSERT INTO user_state (owner_id, key, value, revision, updated_at) VALUES (?, 'old-image', 'v', 1, 'now')", (self.a,))
        wrote = conn.execute("SELECT tenant_id FROM user_state WHERE key = 'old-image'").fetchone()[0]
        other = conn.execute("SELECT COUNT(*) FROM documents WHERE id = ?", (self.doc_b,)).fetchone()[0]
        conn.rollback()
        self.assertEqual(seen, [self.doc_a])
        self.assertEqual(wrote, self.a)
        self.assertEqual(other, 0)

    def test_with_no_binding_at_all_nothing_is_visible_and_nothing_can_be_written(self):
        with db._connect() as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM documents").fetchone()[0], 0)


if __name__ == "__main__":
    unittest.main()
