"""APP/ops/sqlite_to_pg.py copies a SQLite database into an empty PostgreSQL, keeps every id, and proves
the copy row by row; the SQLite file is never written (it is the rollback). Needs CITELY_TEST_PG_URL."""
import hashlib
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from APP import db
from APP.ops import sqlite_to_pg

URL = os.getenv("CITELY_TEST_PG_URL")


@unittest.skipUnless(URL, "set CITELY_TEST_PG_URL to run the PostgreSQL tests")
class CopyAndProve(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.lite = Path(temp.name) / "rag.db"
        with patch.object(db, "DB_PATH", self.lite), patch.dict(os.environ, {"DATABASE_URL": ""}):
            db.init_db()
            self.alice = db.create_user("alice@example.invalid", email_verified=True)
            self.doc = db.create_document(self.alice, "Report.pdf", pages=3)
        with sqlite3.connect(self.lite) as c:              # gaps in the event ids must survive
            c.execute("INSERT INTO events (id, at, type, user_id) VALUES (5, '2026-01-01', 'a', ?)", (self.alice,))
            c.execute("INSERT INTO events (id, at, type, user_id) VALUES (9, '2026-01-02', 'b', ?)", (self.alice,))
            c.execute("INSERT INTO chat_turns (id, document_id, owner_id, question, answer, created_at) VALUES ('t1', ?, ?, 'q', 'a', 'now')", (self.doc, self.alice))
        # The PostgreSQL side: its own schema, reached the way the app reaches it.
        for p in (patch.object(db, "DB_PATH", Path(temp.name) / "target"),
                  patch.dict(os.environ, {"DATABASE_URL": URL, "CITELY_PG_SCHEMA_PER_DB_PATH": "1"})):
            p.start()
            self.addCleanup(p.stop)

    def fingerprint(self):
        return hashlib.sha256(self.lite.read_bytes()).hexdigest()

    def test_every_table_arrives_with_the_same_rows_and_ids(self):
        before = self.fingerprint()
        report = sqlite_to_pg.migrate(self.lite)
        self.assertTrue(report["ok"], report)
        self.assertEqual(report["tables"]["users"], 1)
        self.assertEqual(report["tables"]["events"], 2)
        with db._connect() as conn:
            self.assertEqual(conn.execute("SELECT filename FROM documents WHERE id = ?", (self.doc,)).fetchone()[0], "Report.pdf")
            self.assertEqual([r[0] for r in conn.execute("SELECT id FROM events ORDER BY id")], [5, 9])
        self.assertEqual(self.fingerprint(), before, "the SQLite file must not change")

    def test_new_events_continue_after_the_copied_ids(self):
        sqlite_to_pg.migrate(self.lite)
        db.record_event("after")
        with db._connect() as conn:
            self.assertGreater(conn.execute("SELECT MAX(id) FROM events").fetchone()[0], 9)

    def test_a_second_run_only_checks_and_copies_nothing_twice(self):
        sqlite_to_pg.migrate(self.lite)
        report = sqlite_to_pg.migrate(self.lite)
        self.assertTrue(report["ok"])
        self.assertEqual(report["copied"], False)
        with db._connect() as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM users").fetchone()[0], 1)

    def test_a_target_that_differs_from_the_file_is_reported_not_trusted(self):
        sqlite_to_pg.migrate(self.lite)
        with db._connect() as conn:
            conn.execute("UPDATE documents SET filename = 'tampered.pdf'")
        report = sqlite_to_pg.migrate(self.lite)
        self.assertFalse(report["ok"])
        self.assertIn("documents", report["mismatched"])

    def test_the_command_exits_non_zero_on_a_mismatch(self):
        sqlite_to_pg.migrate(self.lite)
        with db._connect() as conn:
            conn.execute("DELETE FROM chat_turns")
        self.assertEqual(sqlite_to_pg.main([str(self.lite)]), 1)

    def test_it_refuses_to_run_without_a_postgres_url(self):
        with patch.dict(os.environ, {"DATABASE_URL": ""}):
            self.assertEqual(sqlite_to_pg.main([str(self.lite)]), 2)


if __name__ == "__main__":
    unittest.main()
