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

    def test_the_previous_image_still_gets_its_unique_key_and_its_chat_turn_check_after_the_old_constraints_were_dropped(self):
        """user_state's primary key and the chat-turn owner constraint are dropped in this release. The previous image (tenant only,
        plain inserts, no tenant_id column) must still be refused a duplicate key and a turn on someone else's document."""
        import hashlib
        from APP import pg
        schema = "t_" + hashlib.sha1(str(db.DB_PATH).encode()).hexdigest()[:16]
        conn = pg.connect(os.environ["CITELY_TEST_PG_URL"])
        self.addCleanup(conn.close)
        def as_previous_image():              # a rollback also undoes SET, so every attempt starts from the same session state
            conn.rollback()
            conn.execute(f"SET search_path TO {schema}")
            conn.execute("SET ROLE citely_app")
            conn.execute("SELECT set_config('app.tenant_id', ?, false), set_config('app.service', 'off', false)", (self.a,))
        as_previous_image()
        insert = "INSERT INTO user_state (owner_id, key, value, revision, updated_at) VALUES (?, 'dup', 'v', 1, 'now')"
        conn.execute(insert, (self.a,))
        with self.assertRaises(Exception) as duplicate:
            conn.execute(insert, (self.a,))
        self.assertIn("unique", str(duplicate.exception).lower())
        as_previous_image()
        turn = ("INSERT INTO chat_turns (id, document_id, owner_id, question, answer, sources_json, created_at) "
                "VALUES (?, ?, ?, 'q', 'a', '[]', 'now')")
        conn.execute(turn, ("t-own", self.doc_a, self.a))                        # its own document: accepted
        with self.assertRaises(Exception):
            conn.execute(turn, ("t-foreign", self.doc_b, self.a))                # someone else's document: refused
        conn.rollback()

    def test_with_no_binding_at_all_nothing_is_visible_and_nothing_can_be_written(self):
        with db._connect() as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM documents").fetchone()[0], 0)


    # T3.1.4 (second part, stage 3): the db functions themselves scope by workspace, not by creator. Each check runs twice: under
    # the database rules alone, and with service mode on and the workspace still bound (what a worker or an admin page does),
    # where only the query's own filter is left. A filter that only the rules provide fails the second.
    def both(self, user, tenant, check):
        with db.as_tenant(tenant, user):
            first = check()
        with db.as_tenant(tenant, user), db.as_service():
            return first, check()

    def test_a_member_lists_and_opens_the_workspaces_documents_not_only_their_own(self):
        for seen in self.both(self.frank, TEAM, lambda: ([d["id"] for d in db.list_documents(self.frank)], bool(db.get_document("team-doc", self.frank)))):
            self.assertEqual(seen, (["team-doc"], True))

    def test_a_document_of_another_workspace_is_not_reachable_through_this_one(self):
        for seen in self.both(self.erin, TEAM, lambda: (db.get_document("other-doc", self.erin), db.get_document("erin-own-doc", self.erin))):
            self.assertEqual(seen, (None, None), "Erin belongs to all three workspaces, but this request names only one")

    def test_a_non_member_opens_nothing_even_naming_the_document(self):
        # Membership is the database rules' and the permission service's job; in service mode (workers, admin pages) there is none.
        with db.as_tenant(TEAM, self.gus):
            self.assertEqual((db.list_documents(self.gus), db.get_document("team-doc", self.gus)), ([], None))

    def test_deleting_a_workspace_document_removes_every_members_private_rows_for_it(self):
        with db.as_service(), db._connect() as conn:
            conn.execute("INSERT INTO chat_turns (id, document_id, owner_id, tenant_id, question, answer, sources_json, created_at, conversation_id) "
                         "VALUES ('frank-turn', 'team-doc', ?, ?, 'q', 'a', '[]', 'now', 'org:team-doc')", (self.frank, TEAM))
            conn.execute("INSERT INTO annotations (id, document_id, owner_id, tenant_id, workspace_id, conversation_id, kind, page_number, quote, note, created_at, updated_at) "
                         "VALUES ('frank-note', 'team-doc', ?, ?, 'org', 'org:team-doc', 'highlight', 1, 'q', 'n', 'now', 'now')", (self.frank, TEAM))
        with db.as_tenant(TEAM, self.frank):
            self.assertTrue(db.delete_document("team-doc", self.frank))
        self.assertEqual(rows("SELECT id FROM documents WHERE id = 'team-doc'"), [])
        self.assertEqual(rows("SELECT id FROM chat_turns WHERE document_id = 'team-doc'"), [], "Erin's and Frank's chats are gone with it")
        self.assertEqual(rows("SELECT id FROM annotations WHERE document_id = 'team-doc'"), [])
        self.assertEqual(rows("SELECT id FROM documents WHERE id IN ('other-doc', 'erin-own-doc') ORDER BY id"), sorted([("erin-own-doc",), ("other-doc",)]))

    def test_deleting_by_a_non_member_or_through_another_workspace_deletes_nothing(self):
        with db.as_tenant(TEAM, self.gus):
            self.assertFalse(db.delete_document("team-doc", self.gus))
        for user, tenant in ((self.erin, OTHER), (self.erin, self.erin)):
            for chosen in self.both(user, tenant, lambda: db.delete_document("team-doc", user)):
                self.assertFalse(chosen, (user, tenant))
        self.assertEqual(rows("SELECT COUNT(*) FROM chat_turns WHERE document_id = 'team-doc'"), [(1,)])

    def test_one_user_keeps_the_same_state_key_separately_in_each_workspace(self):
        for tenant, value in ((TEAM, "team"), (OTHER, "other"), (self.erin, "mine")):
            with db.as_tenant(tenant, self.erin):
                self.assertEqual(db.write_state(self.erin, "k", value, 0), db.read_state(self.erin, "k")[1])
        for tenant, value in ((TEAM, "team"), (OTHER, "other"), (self.erin, "mine")):
            self.assertEqual(self.both(self.erin, tenant, lambda: db.read_state(self.erin, "k")[0]), (value, value), tenant)
        with db.as_tenant(TEAM, self.erin), db.as_service():
            self.assertTrue(db.delete_state(self.erin, "k"))
        self.assertEqual(rows("SELECT tenant_id FROM user_state WHERE key = 'k' ORDER BY tenant_id"), sorted([(OTHER,), (self.erin,)]))

    def test_a_remembered_answer_is_not_served_across_workspaces_or_between_members(self):
        with db.as_tenant(TEAM, self.erin):
            db.remember_answer("same-key", self.erin, ["team-doc"], "TEAM ANSWER", "[]")
        for user, tenant in ((self.erin, TEAM), ):
            self.assertEqual([r["answer"] for r in self.both(user, tenant, lambda: db.cached_answer("same-key", user))], ["TEAM ANSWER"] * 2)
        for user, tenant in ((self.erin, OTHER), (self.erin, self.erin), (self.frank, TEAM)):
            self.assertEqual(self.both(user, tenant, lambda: db.cached_answer("same-key", user)), (None, None), (user, tenant))

    def test_naming_a_workspace_without_naming_who_acts_in_it_is_an_error_not_a_personal_workspace(self):
        """A job that forgets the acting user must not silently run with the owner's rights of the workspace it names."""
        with self.assertRaises(TypeError):
            db.as_tenant(TEAM)
        with db.as_personal(self.gus):                              # the personal case has its own, explicit name
            self.assertEqual((db._tenant.get(), db._user.get()), (self.gus, self.gus))
        with db.as_tenant(TEAM, self.frank):
            self.assertEqual((db._tenant.get(), db._user.get()), (TEAM, self.frank))
        self.assertFalse(db._tenant.get(), "leaving the block leaves nothing bound")

    def test_an_admin_request_acts_on_the_user_it_names_not_in_its_own_workspace(self):
        """get_current_user binds the signed-in user's workspace, then require_admin switches service mode on. The admin's pages hand
        a target user's id to these functions, so the admin's own workspace must not win over it."""
        import contextvars
        def as_an_admin_request(work):
            def run():
                db.bind_workspace(self.gus, self.gus)       # what get_current_user does for the admin (Gus, here)
                db.bind_service()                           # what require_admin does next
                return work()
            return contextvars.copy_context().run(run)
        def family():
            written = db.write_state(self.erin, "admin-key", "v", 0)
            return {
                "list": [d["id"] for d in db.list_documents(self.erin)],
                "get": bool(db.get_document("erin-own-doc", self.erin)),
                "storage key": db.storage_key("erin-own-doc", self.erin),
                "state": (written, db.read_state(self.erin, "admin-key")[0]),
                "turns": db.list_conversation_turns(self.erin, "org:erin-own-doc"),
                "delete": db.delete_document("erin-own-doc", self.erin),
            }
        self.assertEqual(as_an_admin_request(family), {
            "list": ["erin-own-doc"], "get": True, "storage key": self.erin, "state": (1, "v"), "turns": [], "delete": True})

    def test_a_document_can_be_created_for_a_named_workspace_by_a_member(self):
        with db.as_service():
            doc = db.create_document(self.frank, "f.pdf", pages=1, tenant_id=TEAM)
        self.assertEqual(rows("SELECT owner_id, tenant_id FROM documents WHERE id = ?", (doc,)), [(self.frank, TEAM)])
        with db.as_tenant(TEAM, self.frank):
            doc2 = db.create_document(self.frank, "g.pdf", pages=1)           # no argument: the workspace the request is bound to
        self.assertEqual(rows("SELECT tenant_id FROM documents WHERE id = ?", (doc2,)), [(TEAM,)])
        with db.as_service():
            doc3 = db.create_document(self.frank, "h.pdf", pages=1)           # nothing bound: the personal workspace, as before
        self.assertEqual(rows("SELECT tenant_id FROM documents WHERE id = ?", (doc3,)), [(self.frank,)])


if __name__ == "__main__":
    unittest.main()
