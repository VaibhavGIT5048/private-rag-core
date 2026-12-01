"""#44 (owner, 2026-12-01): spreadsheet edits are saved privately in Citely. The uploaded file never changes. One row per person,
workspace, document and original-file version; a save only lands on the revision the page read."""
from concurrent.futures import ThreadPoolExecutor

from APP import db
from tests.test_org_live import LiveBase

SHA_A, SHA_B = "a" * 64, "b" * 64


class SheetEdits(LiveBase):
    def setUp(self):
        super().setUp()
        self.set_original(SHA_A)
        self.url = f"/documents/{self.doc}/sheet-edits"

    def set_original(self, sha):
        with db._connect() as conn:
            db._service_in(conn)
            conn.execute("UPDATE documents SET status = 'ready', original_sha256 = ? WHERE id = ?", (sha, self.doc))

    def load(self, who):
        return self.get(self.url, who, org=self.org)

    def save(self, who, cells, revision=0, version=SHA_A):
        headers = {**self.headers(who), "X-Citely-Workspace": self.org}
        return self.client.put(self.url, headers=headers, json={"cells": cells, "expected_revision": revision, "version": version})

    @staticmethod
    def cell(value="42", sheet=0, row=1, col=2):
        return {"sheet": sheet, "row": row, "col": col, "value": value}

    def test_save_then_load_and_each_save_needs_the_current_revision(self):
        self.assertEqual(self.load(self.owner).json(), {"version": SHA_A, "revision": 0, "cells": [], "older_versions": 0})
        first = self.save(self.owner, [self.cell("=1+1")])
        self.assertEqual(first.status_code, 200, first.text)
        self.assertEqual(first.json()["revision"], 1)
        self.assertEqual(self.load(self.owner).json()["cells"], [self.cell("=1+1")])           # text as typed, never evaluated
        stale = self.save(self.owner, [self.cell("7")], revision=0)
        self.assertEqual((stale.status_code, stale.json()["code"], stale.json()["current"]["revision"]), (409, "revision_conflict", 1))
        self.assertEqual(self.load(self.owner).json()["cells"], [self.cell("=1+1")])
        self.assertEqual(self.save(self.owner, [], revision=1).json()["revision"], 2)           # removing every edit is a save too
        self.assertEqual(self.load(self.owner).json()["cells"], [])

    def test_a_retry_of_a_save_that_landed_succeeds_without_another_revision(self):
        self.save(self.owner, [self.cell()])
        again = self.save(self.owner, [self.cell()])
        self.assertEqual((again.status_code, again.json()["revision"]), (200, 1))

    def test_two_saves_at_once_only_one_wins(self):
        with ThreadPoolExecutor(2) as pool:
            codes = sorted(r.status_code for r in pool.map(lambda v: self.save(self.owner, [self.cell(v)]), ("one", "two")))
        self.assertEqual(codes, [200, 409])

    def test_edits_are_private_even_in_an_organization(self):
        self.save(self.owner, [self.cell("owner only")])
        self.assertEqual(self.load(self.editor).json()["cells"], [])
        self.assertEqual(self.save(self.reader, [self.cell("mine")]).status_code, 200)        # a reader may keep their own
        self.assertEqual(self.load(self.owner).json()["cells"], [self.cell("owner only")])

    def test_who_cannot_reach_them(self):
        self.save(self.owner, [self.cell()])
        self.assertEqual(self.load(self.outsider).status_code, 404)
        self.assertEqual(self.save(self.outsider, [self.cell()]).status_code, 404)
        db.membership_remove(self.org, self.editor["id"], actor=self.owner["id"])
        self.assertEqual(self.load(self.editor).status_code, 404)

    def test_edits_of_another_original_version_are_never_applied(self):
        self.save(self.owner, [self.cell("old")])
        self.set_original(SHA_B)
        self.assertEqual(self.load(self.owner).json(), {"version": SHA_B, "revision": 0, "cells": [], "older_versions": 1})
        late = self.save(self.owner, [self.cell("late")], revision=1, version=SHA_A)
        self.assertEqual((late.status_code, late.json()["code"]), (409, "version_changed"))

    def test_hostile_and_oversized_input_is_refused(self):
        bad = {"not a list": "x", "extra key": [{**self.cell(), "style": "x"}], "negative row": [self.cell(row=-1)],
               "row past excel": [self.cell(row=1_048_576)], "col past excel": [self.cell(col=16_384)],
               "number value": [{**self.cell(), "value": 5}], "nul": [self.cell("a\x00b")], "too long": [self.cell("x" * 32_768)],
               "same cell twice": [self.cell("a"), self.cell("b")], "too many": [self.cell(row=i) for i in range(5001)],
               "too big": [self.cell("x" * 30_000, row=i) for i in range(40)]}
        for label, cells in bad.items():
            with self.subTest(label):
                self.assertIn(self.save(self.owner, cells).status_code, (413, 422))
        self.assertEqual(self.load(self.owner).json()["revision"], 0)

    def test_deleting_the_document_or_the_account_removes_the_edits(self):
        self.save(self.reader, [self.cell("reader")])
        db.delete_user_rows(self.reader["id"])
        with db._connect() as conn:
            db._service_in(conn)
            self.assertEqual(conn.execute("SELECT COUNT(*) AS n FROM sheet_edits WHERE owner_id = ?", (self.reader["id"],)).fetchone()["n"], 0)
        self.save(self.owner, [self.cell()])
        with db._connect() as conn:
            db._service_in(conn)
            conn.execute("DELETE FROM documents WHERE id = ?", (self.doc,))
            self.assertEqual(conn.execute("SELECT COUNT(*) AS n FROM sheet_edits WHERE document_id = ?", (self.doc,)).fetchone()["n"], 0)
