"""Story B note revision and authorization contract."""
from concurrent.futures import ThreadPoolExecutor

from APP import db
from tests.test_org_routes import RouteBase


class SharedNotes(RouteBase):
    def setUp(self):
        super().setUp()
        self.org = self.make_org()
        self.reader, self.editor, self.outsider = (self.person(i) for i in (1, 2, 3))
        self.join(self.org, self.reader, "reader")
        self.join(self.org, self.editor)
        self.doc = db.create_document(self.owner["id"], "Shared.pdf", tenant_id=self.org)
        self.notes = f"/orgs/{self.org}/documents/{self.doc}/notes"

    def save(self, user, content, expected):
        return self.request("PUT", self.notes + "/mine", user, {"content": content, "expected_revision": expected})

    def test_members_have_distinct_notes_and_revision_history(self):
        editor = self.save(self.editor, "First", 0)
        self.assertEqual(editor.status_code, 200, editor.text)
        self.assertEqual(editor.json()["revision"], 1)
        self.assertEqual(self.save(self.editor, "Second", 1).json()["revision"], 2)
        replay = self.save(self.editor, "Second", 1)
        self.assertEqual((replay.status_code, replay.json()["revision"]), (200, 2))
        stale = self.save(self.editor, "Different from another tab", 1)
        self.assertEqual((stale.status_code, stale.json()["note"]["content"]), (409, "Second"))
        self.assertEqual(self.save(self.owner, "Owner note", 0).json()["revision"], 1)
        self.assertEqual({n["content"] for n in self.get(self.notes, self.owner).json()["notes"]}, {"Second", "Owner note"})
        revisions = self.notes + f"/{editor.json()['id']}/revisions"
        self.assertEqual([r["content"] for r in self.get(revisions, self.owner).json()["revisions"]], ["First", "Second"])

    def test_spectators_and_outsiders_have_no_notes_access(self):
        note = self.save(self.editor, "First", 0).json()
        for person in (self.reader, self.outsider):
            self.assertEqual(self.get(self.notes, person).status_code, 404)
            self.assertEqual(self.get(self.notes + f"/{note['id']}/revisions", person).status_code, 404)
            self.assertEqual(self.save(person, "Mine", 0).status_code, 404)

    def test_account_deletion_clears_note_and_revision_attribution(self):
        note = self.save(self.editor, "First", 0).json()
        db.delete_user_rows(self.editor["id"])
        [stored] = self.get(self.notes, self.owner).json()["notes"]
        [revision] = self.get(self.notes + f"/{note['id']}/revisions", self.owner).json()["revisions"]
        for entry in (stored, revision):
            self.assertEqual((entry["content"], entry["author_name"], entry["author_id"]), ("First", "Former member", None))
        self.assertEqual(self.request("DELETE", self.notes + f"/{note['id']}", self.owner).status_code, 200)
        self.assertEqual(self.get(self.notes, self.owner).json()["notes"], [])

    def test_concurrent_edit_only_updates_one_revision(self):
        self.assertEqual(self.save(self.editor, "Start", 0).status_code, 200)
        with ThreadPoolExecutor(max_workers=2) as workers:
            results = list(workers.map(lambda content: self.save(self.editor, content, 1), ("one", "two")))
        self.assertEqual(sorted(r.status_code for r in results), [200, 409])
