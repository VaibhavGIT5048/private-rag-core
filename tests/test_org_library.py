"""Story A, step 7: the shared library (uploader on each file, last viewed for the owner only) and the guard against an upload that
finishes after the organization was closed."""
from datetime import datetime, timedelta, timezone

from APP import db
from tests.safety_helpers import owner_rows
from tests.test_orgs import OrgBase


class LibraryBase(OrgBase):
    def setUp(self):
        super().setUp()
        self.org_id = self.org()
        self.editor, self.reader = self.person(1), self.person(2)
        db.membership_join(self.org_id, self.editor["id"], "editor", actor=self.owner["id"])
        db.membership_join(self.org_id, self.reader["id"], "reader", actor=self.owner["id"])
        self.doc = db.create_document(self.editor["id"], "report.pdf", pages=3, tenant_id=self.org_id)


class TheLibrary(LibraryBase):
    def save_avatar(self, person, avatar):
        from APP.accounts import catalog_store
        _, revision = catalog_store.read_profile(person["id"])
        self.assertIsNotNone(catalog_store.write_profile(person["id"], {"avatar": avatar}, revision))

    def test_each_file_names_who_uploaded_it_and_nothing_about_other_workspaces(self):
        db.create_document(self.owner["id"], "personal.pdf", pages=1)                            # the owner's own workspace
        rows = db.org_library(self.org_id)
        self.assertEqual([r["filename"] for r in rows], ["report.pdf"])
        self.assertEqual(rows[0]["uploaded_by"], {"id": self.editor["id"], "email": self.editor["email"], "name": None, "former": False, "avatar": None})
        self.assertNotIn("last_viewed_at", rows[0])                                                # members never get view times

    def test_each_file_carries_its_uploaders_avatar_as_they_saved_it_and_a_changed_avatar_shows_at_the_next_read(self):
        from tests.test_avatar_settings import GOOD as PICK
        self.save_avatar(self.editor, PICK)
        self.assertEqual(db.org_library(self.org_id)[0]["uploaded_by"]["avatar"], PICK)
        newer = {**PICK, "bg": 5}
        self.save_avatar(self.editor, newer)
        self.assertEqual(db.org_library(self.org_id)[0]["uploaded_by"]["avatar"], newer)

    def test_a_stored_avatar_the_picker_could_not_make_is_never_sent(self):
        with db._connect(owner=True) as conn:
            conn.execute("INSERT INTO person_profile (owner_id, value, revision, updated_at) VALUES (?, ?, 1, 0)",
                         (self.editor["id"], '{"avatar": {"theme": "<script>"}}'))
        self.assertIsNone(db.org_library(self.org_id)[0]["uploaded_by"]["avatar"])

    def test_the_owners_view_adds_when_and_by_whom_it_was_last_opened(self):
        db.record_document_view(self.doc, self.reader["id"])
        [row] = db.org_library(self.org_id, with_activity=True)
        self.assertEqual(row["last_viewer"], self.reader["email"])
        self.assertIsNotNone(row["last_viewed_at"])
        self.assertEqual(db.org_library(self.org_id, with_activity=True)[0]["last_viewer"], self.reader["email"])

    def test_a_file_never_opened_has_no_view(self):
        [row] = db.org_library(self.org_id, with_activity=True)
        self.assertEqual((row["last_viewed_at"], row["last_viewer"]), (None, None))

    def test_views_are_recorded_for_organizations_only_and_a_burst_writes_once(self):
        personal = db.create_document(self.owner["id"], "mine.pdf", pages=1)
        db.record_document_view(personal, self.owner["id"])
        self.assertEqual(owner_rows("SELECT COUNT(*) FROM document_views WHERE document_id = ?", (personal,)), [(0,)])
        db.record_document_view(self.doc, self.reader["id"])
        first = owner_rows("SELECT viewed_at FROM document_views WHERE document_id = ?", (self.doc,))[0][0]
        db.record_document_view(self.doc, self.reader["id"])                                      # inside a minute: the row is not rewritten
        self.assertEqual(owner_rows("SELECT viewed_at FROM document_views WHERE document_id = ?", (self.doc,))[0][0], first)
        with db._connect(owner=True) as conn:
            conn.execute("UPDATE document_views SET viewed_at = ? WHERE document_id = ?", (datetime.now(timezone.utc) - timedelta(minutes=5), self.doc))
        db.record_document_view(self.doc, self.reader["id"])
        self.assertGreater(owner_rows("SELECT viewed_at FROM document_views WHERE document_id = ?", (self.doc,))[0][0], first - timedelta(minutes=1))

    def test_a_person_who_is_not_a_member_leaves_no_view(self):
        db.record_document_view(self.doc, self.person(3)["id"])
        self.assertEqual(owner_rows("SELECT COUNT(*) FROM document_views"), [(0,)])

    def test_a_file_uploaded_after_the_organization_closed_is_refused_at_the_write(self):
        db.transition_org(self.org_id, "close", actor=self.owner["id"])
        with self.assertRaises(db.OrgError) as caught:
            db.create_document(self.editor["id"], "late.pdf", pages=1, tenant_id=self.org_id)
        self.assertEqual(caught.exception.code, "closed")
        self.assertEqual(owner_rows("SELECT COUNT(*) FROM documents WHERE filename = 'late.pdf'"), [(0,)])
        self.assertTrue(db.create_document(self.editor["id"], "mine.pdf", pages=1))             # a personal workspace is never affected


class AMemberWhoseAccountIsDeleted(LibraryBase):
    def test_their_uploads_stay_with_the_organization_as_a_former_members(self):
        db.delete_user_rows(self.editor["id"])
        [row] = db.org_library(self.org_id)
        self.assertEqual(row["filename"], "report.pdf")
        self.assertEqual(row["uploaded_by"], {"id": None, "email": None, "name": None, "former": True, "avatar": None})
        self.assertEqual(owner_rows("SELECT owner_id FROM documents WHERE id = ?", (self.doc,)), [(self.owner["id"],)])     # the owner holds them now
        self.assertIsNone(self.role_of(self.org_id, self.editor))
        self.assertEqual(db.org_seats(self.org_id)["members"], 2)


class UploadsInProgress(LibraryBase):
    """Every member sees the uploads still being read, by whom, so a file another member is adding shows before it is ready
    (the jobs themselves stay private: only these fields, of live jobs, of this organization, are read)."""

    def start(self, user, filename, tenant=None):
        from APP.ops.jobs import job_store
        with db.as_tenant(tenant or self.org_id, user["id"]):
            return job_store.create(user["id"], filename)

    def test_a_queued_or_running_upload_is_listed_with_its_uploader_for_every_member(self):
        from APP.ops.jobs import job_store
        queued = self.start(self.editor, "chapter-1.pdf")
        running = self.start(self.owner, "chapter-2.pdf")
        job_store.mark(running.id, "running")
        rows = db.org_uploads_in_progress(self.org_id)
        self.assertEqual([(r["filename"], r["status"]) for r in rows], [("chapter-1.pdf", "queued"), ("chapter-2.pdf", "running")])
        self.assertEqual(rows[0]["uploaded_by"], {"id": self.editor["id"], "email": self.editor["email"], "name": None, "avatar": None})
        self.assertEqual(set(rows[0]), {"id", "filename", "status", "started_at", "uploaded_by"})   # never the result, error or key

    def test_finished_failed_stale_and_other_workspaces_uploads_are_not_listed(self):
        from APP.ops.jobs import job_store, JOB_STALE_SECONDS
        done = self.start(self.editor, "done.pdf"); job_store.mark(done.id, "running"); job_store.mark(done.id, "succeeded", result={})
        failed = self.start(self.editor, "failed.pdf"); job_store.mark(failed.id, "failed", error="x")
        old = self.start(self.editor, "old.pdf")
        with db._connect(owner=True) as conn:
            conn.execute("UPDATE ingest_jobs SET updated_at = updated_at - ? WHERE id = ?", (JOB_STALE_SECONDS + 60, old.id))
        self.start(self.owner, "personal.pdf", tenant=self.owner["id"])                           # the owner's own workspace
        other = self.org("Another Group", owner=self.reader)
        self.start(self.reader, "elsewhere.pdf", tenant=other)
        self.assertEqual(db.org_uploads_in_progress(self.org_id), [])
