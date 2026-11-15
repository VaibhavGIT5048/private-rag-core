"""#20: a revision number is never reused. Delete and re-create used to restart a key or note at 1, so a stale tab
holding revision 1 could overwrite the new data (an ABA case). The owner's floor keeps new revisions above every
revision that owner has ever deleted."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from APP import db


class RevisionsNeverReturnTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        p = patch.object(db, "DB_PATH", Path(tmp.name) / "t.db"); p.start(); self.addCleanup(p.stop)
        db.init_db()
        self.owner = db.create_user("owner@example.com")
        self.other = db.create_user("other@example.com")

    def test_a_recreated_state_key_never_starts_at_a_revision_it_had_before(self):
        self.assertEqual(db.write_state(self.owner, "chat:a", "v1", 0), 1)
        self.assertEqual(db.write_state(self.owner, "chat:a", "v2", 1), 2)       # tab A holds revision 2 ... and 1 earlier
        self.assertTrue(db.delete_state(self.owner, "chat:a"))
        again = db.write_state(self.owner, "chat:a", "new", 0)
        self.assertGreater(again, 2)
        self.assertIsNone(db.write_state(self.owner, "chat:a", "stale tab", 1))   # the ABA write is refused
        self.assertIsNone(db.write_state(self.owner, "chat:a", "stale tab", 2))
        self.assertEqual(db.read_state(self.owner, "chat:a"), ("new", again))

    def test_the_floor_covers_every_key_of_the_owner_and_only_that_owner(self):
        db.write_state(self.owner, "a", "x", 0); db.write_state(self.owner, "a", "x", 1)
        db.delete_state(self.owner, "a")
        self.assertEqual(db.write_state(self.owner, "b", "x", 0), 3)             # above everything deleted
        self.assertEqual(db.write_state(self.other, "a", "x", 0), 1)             # another owner is untouched

    def test_deleting_something_that_is_not_there_changes_nothing(self):
        self.assertFalse(db.delete_state(self.owner, "none"))
        self.assertEqual(db.write_state(self.owner, "a", "x", 0), 1)

    def test_a_recreated_note_never_restarts_at_revision_one(self):
        first = db.save_note(self.owner, "c1", "w", "one", 0)
        second = db.save_note(self.owner, "c1", "w", "two", first["revision"])
        self.assertEqual(second["revision"], 2)
        self.assertTrue(db.delete_note(self.owner, "c1"))
        again = db.save_note(self.owner, "c1", "w", "fresh", 0)
        self.assertGreater(again["revision"], 2)
        self.assertIsNone(db.save_note(self.owner, "c1", "w", "stale tab", 2))
        self.assertIsNone(db.save_note(self.owner, "c1", "w", "stale tab", 1))
        self.assertEqual(db.get_note(self.owner, "c1")["content"], "fresh")

    def test_two_creations_at_once_still_yield_one_winner(self):
        db.write_state(self.owner, "k", "x", 0); db.delete_state(self.owner, "k")
        results = [db.write_state(self.owner, "k", f"w{i}", 0) for i in range(2)]
        self.assertEqual(sum(r is not None for r in results), 1)


if __name__ == "__main__":
    unittest.main()
