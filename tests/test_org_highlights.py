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


class SharedCellHighlights(RouteBase):
    """A highlight made on spreadsheet cells or a slide: it is kept with its anchor, not with page offsets."""

    def setUp(self):
        super().setUp()
        self.org = self.make_org()
        self.reader, self.editor, self.outsider = (self.person(i) for i in (1, 2, 3))
        self.join(self.org, self.reader, "reader")
        self.join(self.org, self.editor)
        self.doc = db.create_document(self.owner["id"], "plan.xlsx", tenant_id=self.org)
        self.url = f"/orgs/{self.org}/documents/{self.doc}/highlights"
        self.service.get_document_pages.return_value = [
            {"page": 1, "text": "Plan\nA1 Budget", "extraction_version": "current"},
            {"page": 2, "text": "Test Results\nB5 Passed: 463", "extraction_version": "current"},
        ]
        self.cell = {"client_id": "cell-highlight-1", "page_number": 2, "quote": "Passed: 463", "extraction_version": "current",
                     "anchor": {"format": "xlsx", "sheet_name": "Test Results", "sheet_index": 1, "range": "B5"}}

    def test_a_cell_highlight_is_kept_with_its_anchor_and_replayed(self):
        posted = self.post(self.url, self.reader, self.cell)
        self.assertEqual(posted.status_code, 201, posted.text)
        self.assertEqual(posted.json()["anchor"], self.cell["anchor"])
        self.assertNotIn("page_char_start", posted.json())
        replay = self.post(self.url, self.reader, self.cell)
        self.assertEqual((replay.status_code, replay.json()), (200, posted.json()))
        self.assertEqual(self.get(self.url, self.editor).json()["highlights"], [posted.json()])

    def test_a_slide_highlight_is_kept_too(self):
        slide = {"client_id": "slide-highlight-1", "page_number": 1, "quote": "Budget", "extraction_version": "current",
                 "anchor": {"format": "pptx", "slide_index": 0, "shape_id": 4, "quote": "Budget", "occurrence": 0}}
        posted = self.post(self.url, self.reader, slide)
        self.assertEqual(posted.status_code, 201, posted.text)
        self.assertEqual(posted.json()["anchor"], slide["anchor"])

    def test_an_anchor_that_does_not_fit_the_page_is_refused(self):
        refused = (
            ({"page_number": 1}, 422),                                                    # anchor says sheet 2
            ({"extraction_version": "old"}, 409),
            ({"anchor": {"format": "xlsx", "sheet_name": "x", "sheet_index": 1, "range": "ZZZZ5"}}, 422),
            ({"anchor": {"format": "xlsx", "sheet_name": "x", "sheet_index": 1, "range": "B5", "extra": 1}}, 422),
            ({"anchor": {"format": "pptx", "slide_index": 1, "shape_id": 1, "row": 0, "quote": "x"}}, 422),   # row without col
            ({"anchor": {"format": "csv", "sheet_name": "x", "sheet_index": 1, "range": "B5"}}, 422),
            ({"page_char_start": 1, "page_char_end": 5}, 422),                           # offsets and an anchor together
            ({"quote": ""}, 422),
            ({"page_number": 9, "anchor": {"format": "xlsx", "sheet_name": "x", "sheet_index": 8, "range": "B5"}}, 409),
        )
        for change, status in refused:
            bad = self.post(self.url, self.reader, self.cell | change)
            self.assertEqual(bad.status_code, status, (change, bad.text))
        self.assertEqual(self.get(self.url, self.reader).json()["highlights"], [])

    def test_a_highlight_with_neither_offsets_nor_anchor_is_refused(self):
        bare = {k: v for k, v in self.cell.items() if k != "anchor"}
        self.assertEqual(self.post(self.url, self.reader, bare).status_code, 422)
        self.assertEqual(self.post(self.url, self.reader, bare | {"quote": "x", "page_char_start": 0, "page_char_end": 1}).status_code, 422)

    def test_the_same_id_for_another_cell_is_refused_and_a_stranger_cannot_use_it(self):
        self.assertEqual(self.post(self.url, self.reader, self.cell).status_code, 201)
        other = self.cell | {"anchor": self.cell["anchor"] | {"range": "C5"}}
        self.assertEqual(self.post(self.url, self.reader, other).status_code, 409)
        self.assertEqual(self.post(self.url, self.outsider, self.cell).status_code, 404)
