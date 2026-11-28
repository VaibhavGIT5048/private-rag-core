"""Story B document highlights through the real route and tenant policies."""
from APP import db
from tests.test_org_routes import RouteBase


class SharedHighlights(RouteBase):
    def setUp(self):
        super().setUp()
        self.org = self.make_org()
        self.reader, self.editor, self.outsider = (self.person(i) for i in (1, 2, 3))
        self.join(self.org, self.reader, "reader")
        self.join(self.org, self.editor)
        self.doc = db.create_document(self.owner["id"], "group.pdf", tenant_id=self.org)
        self.url = f"/orgs/{self.org}/documents/{self.doc}/highlights"
        self.service.get_document_pages.return_value = [
            {"page": 1, "text": "Start 😀 group text", "extraction_version": "current"},
        ]
        self.selection = {"client_id": "highlight-1", "page_number": 1, "quote": "😀 group",
                          "page_char_start": 6, "page_char_end": 14, "extraction_version": "current"}

    def test_reader_can_create_and_replay_a_real_selection(self):
        db.set_display_name(self.reader["id"], "Reader")
        posted = self.post(self.url, self.reader, self.selection)
        self.assertEqual(posted.status_code, 201, posted.text)
        self.assertEqual(posted.json()["author_name"], "Reader")
        replay = self.post(self.url, self.reader, self.selection)
        self.assertEqual((replay.status_code, replay.json()), (200, posted.json()))
        self.assertEqual(self.get(self.url, self.editor).json()["highlights"], [posted.json()])
        self.assertEqual(self.get(self.url, self.outsider).status_code, 404)
        item = f"/orgs/{self.org}/highlights/{posted.json()['id']}"
        self.assertEqual(self.request("DELETE", item, self.editor).status_code, 404)
        self.assertEqual(self.request("DELETE", item, self.reader).status_code, 200)
        self.assertEqual(self.get(self.url, self.reader).json()["highlights"], [])

    def test_foreign_document_and_invalid_range_are_refused(self):
        private = db.create_document(self.outsider["id"], "private.pdf")
        denied = self.post(self.url.replace(self.doc, private), self.reader, self.selection)
        self.assertEqual(denied.status_code, 404)
        self.service.get_document_pages.assert_not_called()
        for change, status in (({"extraction_version": "old"}, 409), ({"page_char_end": 7}, 422),
                               ({"quote": "Somebody said it"}, 422)):
            bad = self.post(self.url, self.reader, self.selection | change)
            self.assertEqual(bad.status_code, status, bad.text)

    def test_member_account_deletion_clears_the_reference_and_owner_can_remove(self):
        posted = self.post(self.url, self.reader, self.selection).json()
        db.delete_user_rows(self.reader["id"])
        [highlight] = self.get(self.url, self.owner).json()["highlights"]
        self.assertEqual((highlight["author_name"], highlight["author_id"]), ("Former member", None))
        item = f"/orgs/{self.org}/highlights/{posted['id']}"
        self.assertEqual(self.request("DELETE", item, self.owner).status_code, 200)
