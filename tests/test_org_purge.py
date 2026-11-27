"""Story A, step 8: deleting an organization (closed, then purged by a resumable job an hour later) and deleting an account that
owns or belongs to one. The purge removes everything of the organization and keeps the spend history."""
from datetime import datetime, timedelta, timezone

from APP import db
from tests.safety_helpers import owner_rows
from tests.test_orgs import OrgBase


class PurgeBase(OrgBase):
    def setUp(self):
        super().setUp()
        self.org_id = self.org()
        self.member = self.person(1)
        db.membership_join(self.org_id, self.member["id"], "editor", actor=self.owner["id"])
        self.docs = [db.create_document(self.member["id"], f"d{i}.pdf", pages=1, tenant_id=self.org_id) for i in range(3)]
        db.issue_invitation(self.org_id, "later@example.org", "reader", actor=self.owner["id"])
        db.record_document_view(self.docs[0], self.owner["id"])
        with db._connect(owner=True) as conn:
            conn.execute("INSERT INTO notes (id, owner_id, workspace_id, tenant_id, conversation_id, current_revision, updated_at) VALUES ('n1', ?, ?, ?, 'c1', 0, 'now')",
                         (self.member["id"], self.org_id, self.org_id))
            conn.execute("INSERT INTO ledger_entries (id, workspace_id, user_id, feature, state, request_id, call_seq, reserved_units, reserved_credits, "
                         "created_at, settled_at) VALUES ('l1', ?, ?, 'upload', 'settled', 'r1', 0, 1, 0, now(), now())", (self.org_id, self.member["id"]))
        self.removed = []

    def remover(self, doc_id):
        self.removed.append(doc_id)

    def close(self, age_minutes=61):
        db.transition_org(self.org_id, "close", actor=self.owner["id"])
        with db._connect(owner=True) as conn:
            conn.execute("UPDATE workspaces SET state_changed_at = ? WHERE id = ?", (datetime.now(timezone.utc) - timedelta(minutes=age_minutes), self.org_id))

    def count(self, table, column="workspace_id"):
        return owner_rows(f"SELECT COUNT(*) FROM {table} WHERE {column} = ?", (self.org_id,))[0][0]


class ThePurge(PurgeBase):
    def test_only_a_closed_organization_is_purged_and_only_after_the_hour(self):
        with self.assertRaises(db.OrgError) as caught:
            db.purge_org(self.org_id, self.remover)
        self.assertEqual(caught.exception.code, "not_closed")
        self.close(age_minutes=5)
        self.assertEqual(db.orgs_due_for_purge(), [])
        with db._connect(owner=True) as conn:
            conn.execute("UPDATE workspaces SET state_changed_at = ? WHERE id = ?", (datetime.now(timezone.utc) - timedelta(minutes=61), self.org_id))
        self.assertEqual(db.orgs_due_for_purge(), [self.org_id])

    def test_everything_of_the_organization_goes_and_the_spend_history_stays(self):
        self.close()
        self.assertTrue(db.purge_org(self.org_id, self.remover))
        self.assertEqual(sorted(self.removed), sorted(self.docs))                                  # each document's files and vectors, by the caller
        self.assertEqual(owner_rows("SELECT COUNT(*) FROM workspaces WHERE id = ?", (self.org_id,)), [(0,)])
        self.assertEqual(self.count("memberships"), 0)
        self.assertEqual(self.count("org_invitations"), 0)
        self.assertEqual(self.count("workspace_plans"), 0)
        self.assertEqual(self.count("documents", "tenant_id"), 0)
        self.assertEqual(self.count("notes", "tenant_id"), 0)
        self.assertEqual(self.count("document_views", "workspace_id"), 0)
        self.assertEqual(owner_rows("SELECT COUNT(*) FROM ledger_entries WHERE workspace_id = ?", (self.org_id,)), [(1,)])      # the money spent stays
        self.assertEqual(owner_rows("SELECT COUNT(*) FROM users WHERE id IN (?, ?)", (self.owner["id"], self.member["id"])), [(2,)])
        self.assertEqual(len(self.events("org.purged")), 1)

    def test_an_interrupted_purge_resumes_and_a_finished_one_is_a_no_op(self):
        self.close()

        def failing(doc_id):
            if len(self.removed) == 1:
                raise RuntimeError("the vector store is down")
            self.removed.append(doc_id)
        with self.assertRaises(RuntimeError):
            db.purge_org(self.org_id, failing)
        self.assertEqual(owner_rows("SELECT COUNT(*) FROM workspaces WHERE id = ?", (self.org_id,)), [(1,)])      # nothing half-deleted that matters
        self.assertTrue(db.purge_org(self.org_id, self.remover))
        self.assertFalse(db.purge_org(self.org_id, self.remover))                                  # already gone

    def test_two_purges_at_once_run_the_work_once(self):
        import threading
        from concurrent.futures import ThreadPoolExecutor
        self.close()
        gate = threading.Barrier(2)

        def run(_):
            gate.wait()
            return db.purge_org(self.org_id, self.remover)
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(run, (1, 2)))
        self.assertEqual(sorted(results), [False, True])
        self.assertEqual(len(self.events("org.purged")), 1)


class ThePurgeLockOrder(PurgeBase):
    def test_the_purge_takes_the_organizations_row_before_any_invitation_row_so_it_cannot_deadlock_with_an_accept(self):
        """accept_invitation locks the organization's row, then the invitation's; the purge must take them in the same order."""
        from unittest import mock
        from APP import pg
        self.close()
        seen = []
        original = pg.Conn.execute

        def spy(conn, sql, params=None):
            seen.append(" ".join(str(sql).split()))
            return original(conn, sql, params)
        with mock.patch.object(pg.Conn, "execute", spy):
            self.assertTrue(db.purge_org(self.org_id, self.remover))
        lock = next(i for i, q in enumerate(seen) if "FROM workspaces WHERE id = ? AND kind = 'org' FOR UPDATE" in q)
        delete = next(i for i, q in enumerate(seen) if q.startswith("DELETE FROM org_invitations"))
        self.assertLess(lock, delete)


class DeletingAnAccount(PurgeBase):
    def test_an_owner_cannot_be_deleted_while_their_organization_exists(self):
        with self.assertRaises(db.OrgError) as caught:
            db.delete_user_rows(self.owner["id"])
        self.assertEqual(caught.exception.code, "owns_organization")
        self.assertEqual(owner_rows("SELECT COUNT(*) FROM users WHERE id = ?", (self.owner["id"],)), [(1,)])

    def test_purging_what_an_account_owns_then_deleting_the_account_works(self):
        db.purge_owned_orgs(self.owner["id"], self.remover, actor=self.admin_user["id"])
        self.assertEqual(sorted(self.removed), sorted(self.docs))
        db.delete_user_rows(self.owner["id"])
        self.assertEqual(owner_rows("SELECT COUNT(*) FROM workspaces WHERE id = ?", (self.org_id,)), [(0,)])
        self.assertIsNone(self.role_of(self.org_id, self.member))                                  # the member lost it with the organization
        self.assertEqual(owner_rows("SELECT COUNT(*) FROM users WHERE id = ?", (self.member["id"],)), [(1,)])

    def test_an_owner_who_already_closed_theirs_can_be_deleted_after_the_purge(self):
        self.close()
        db.purge_owned_orgs(self.owner["id"], self.remover, actor=self.owner["id"])
        db.delete_user_rows(self.owner["id"])
        self.assertEqual(owner_rows("SELECT COUNT(*) FROM users WHERE id = ?", (self.owner["id"],)), [(0,)])
