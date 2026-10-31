"""Text read from a user's page images is cached by image hash (extraction_cache). Deleting the
document, or the whole account, must delete that text too; other people's cache stays."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from APP import db
from APP.extraction import store


class OcrCacheDeletionTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        p = patch.object(db, "DB_PATH", Path(temp.name) / "test.db")
        p.start()
        self.addCleanup(p.stop)
        db.init_db()
        self.alice = db.create_user("alice@example.invalid")
        self.bob = db.create_user("bob@example.invalid")
        self.doc = db.create_document(self.alice, "Scan.pdf", pages=1)
        store.cache(self.alice, self.doc, "k1", {"text": "alice's private scan"})
        self.bob_doc = db.create_document(self.bob, "Bob.pdf", pages=1)
        store.cache(self.bob, self.bob_doc, "k2", {"text": "bob's private scan"})

    def test_deleting_a_document_removes_its_owners_ocr_text(self):
        self.assertTrue(db.delete_document(self.doc, self.alice))
        self.assertIsNone(store.cached(self.alice, "k1"))

    def test_deleting_a_document_leaves_other_owners_cache_alone(self):
        db.delete_document(self.doc, self.alice)
        self.assertEqual(store.cached(self.bob, "k2"), {"text": "bob's private scan"})

    def test_a_failed_delete_removes_nothing(self):
        self.assertFalse(db.delete_document(self.doc, self.bob))             # not bob's document
        self.assertFalse(db.delete_document("no-such-document", self.alice))
        self.assertEqual(store.cached(self.alice, "k1"), {"text": "alice's private scan"})

    def test_deleting_an_account_removes_its_ocr_text_only(self):
        db.delete_user_rows(self.alice)
        self.assertIsNone(store.cached(self.alice, "k1"))
        self.assertEqual(store.cached(self.bob, "k2"), {"text": "bob's private scan"})

    def test_a_result_that_arrives_after_its_document_was_deleted_is_not_kept(self):
        db.delete_document(self.doc, self.alice)                          # the user deleted it mid-OCR
        store.cache(self.alice, self.doc, "late", {"text": "arrived too late"})
        self.assertIsNone(store.cached(self.alice, "late"))

    def test_a_result_for_a_live_document_is_kept(self):
        store.cache(self.alice, self.doc, "live", {"text": "kept"})
        self.assertEqual(store.cached(self.alice, "live"), {"text": "kept"})


if __name__ == "__main__":
    unittest.main()
