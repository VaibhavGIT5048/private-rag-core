"""The schema and migrations, translated by APP/pg.py, build on a real PostgreSQL (repeatably), and the
translated SQL behaves. Needs a server: set CITELY_TEST_PG_URL (CI does;
locally: docker run -e POSTGRES_PASSWORD=test -e POSTGRES_DB=citely_test -p 127.0.0.1:55432:5432 postgres:17)."""
import os
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch

from APP import db, pg
from APP.extraction import store

URL = os.getenv("CITELY_TEST_PG_URL")
needs_server = unittest.skipUnless(URL, "set CITELY_TEST_PG_URL to run the PostgreSQL tests")


class CiHasAServer(unittest.TestCase):
    def test_ci_never_skips_the_postgres_tests(self):
        if os.getenv("CI") and not URL:
            self.fail("CI must set CITELY_TEST_PG_URL (a postgres service on the job), or these tests only skip")


def build(conn):
    conn.executescript(db.SCHEMA)
    conn.executescript(store.SCHEMA)
    for migration in db._MIGRATIONS:
        conn.execute(migration)
    db._require_one_account_per_inbox(conn)      # init_db's index, created once canonical emails are filled in


class PgCase(unittest.TestCase):
    def setUp(self):
        self.conn = pg.connect(URL)
        self.schema = "t_" + uuid.uuid4().hex[:10]
        self.conn.execute(f"CREATE SCHEMA {self.schema}")
        self.conn.execute(f"SET search_path TO {self.schema}")
        # The app binds a tenant on every transaction (APP/db.py _pg_transaction). A content row inserted with none is refused
        # on purpose (tenant_id is NOT NULL, defaulting to the bound tenant), so a bare test connection binds one as well.
        self.conn.execute("SELECT set_config('app.tenant_id', 'u1', false)")
        self.conn.commit()                                # else a rollback in cleanup undoes both
        self.addCleanup(self._drop)

    def _drop(self):
        self.conn.rollback()
        self.conn.execute(f"DROP SCHEMA {self.schema} CASCADE")
        self.conn.commit()
        self.conn.close()


@needs_server
class SchemaApplies(PgCase):
    def test_the_schema_can_be_applied_twice(self):
        build(self.conn)
        build(self.conn)                                  # every deploy runs it again
        tables = {r[0] for r in self.conn.execute(
            "SELECT table_name FROM information_schema.tables WHERE table_schema = current_schema()").fetchall()}
        self.assertTrue({"users", "documents", "events", "evidence_jobs"} <= tables)


@needs_server
class UpgradeFromHeldSignups(PgCase):
    OLD_TABLE = ("""CREATE TABLE pending_signups (email_canonical TEXT PRIMARY KEY, email TEXT NOT NULL, password_hash TEXT NOT NULL,
        code_hash TEXT NOT NULL, attempts INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL, expires_at TEXT NOT NULL,
        sends INTEGER NOT NULL DEFAULT 1, attempts_total INTEGER NOT NULL DEFAULT 0, code_expires_at TEXT, handle_hash TEXT)""")

    def test_a_database_with_held_sign_ups_upgrades_and_none_is_carried_forward(self):
        # What dev and prod hold today: the code flow's table, with a password chosen before the inbox was proven.
        self.conn.execute(self.OLD_TABLE)
        self.conn.execute("INSERT INTO pending_signups (email_canonical, email, password_hash, code_hash, created_at, expires_at) "
                          "VALUES ('a@x.example', 'a@x.example', 'attacker-chosen-hash', 'c', '2026-01-01', '2999-01-01')")
        build(self.conn)                                  # the deploy's schema and migrations run on it
        build(self.conn)                                  # and again on the next deploy
        tables = {r[0] for r in self.conn.execute(
            "SELECT table_name FROM information_schema.tables WHERE table_schema = current_schema()").fetchall()}
        self.assertNotIn("pending_signups", tables)       # gone, with its rows
        self.assertIn("email_links", tables)


@needs_server
class UpgradeCategoryState(PgCase):
    def test_documents_tagged_before_the_state_column_become_tagged_and_the_rest_stay_todo(self):
        build(self.conn)
        self.conn.execute("INSERT INTO users (id, email, created_at) VALUES ('u1', 'a@example.invalid', '2026-01-01')")
        for doc, tagged_at in (("old-tagged", "2026-01-02"), ("old-untagged", None)):
            self.conn.execute("INSERT INTO documents (id, owner_id, filename, ingested_at, categorized_at) VALUES (?, 'u1', 'f', '2026-01-01', ?)",
                              (doc, tagged_at))
        build(self.conn)                                  # the deploy's migrations again: the backfill is repeatable
        build(self.conn)
        states = {r["id"]: r["category_state"] for r in self.conn.execute("SELECT id, category_state FROM documents").fetchall()}
        self.assertEqual(states, {"old-tagged": "tagged", "old-untagged": "todo"})
        with self.assertRaises(Exception):
            self.conn.execute("UPDATE documents SET category_state = 'maybe' WHERE id = 'old-tagged'")


@needs_server
class TranslatedSqlBehaves(PgCase):
    def setUp(self):
        super().setUp()
        build(self.conn)
        self.conn.execute("INSERT INTO users (id, email, created_at) VALUES (?, ?, ?)", ("u1", "a@example.invalid", "2026-01-01"))

    def test_insert_or_ignore_keeps_the_first_row(self):
        for _ in range(2):
            self.conn.execute("INSERT OR IGNORE INTO storage_ledger (owner_id) VALUES (?)", ("u1",))
        self.assertEqual(self.conn.execute("SELECT COUNT(*) AS n FROM storage_ledger").fetchone()["n"], 1)

    def test_rows_read_by_name_and_position(self):
        row = self.conn.execute("SELECT id, email FROM users WHERE id = ?", ("u1",)).fetchone()
        self.assertEqual((row["id"], row[1], dict(row)["email"]), ("u1", "a@example.invalid", "a@example.invalid"))

    def test_the_floor_at_zero_holds(self):
        self.conn.execute("INSERT INTO storage_ledger (owner_id) VALUES (?)", ("u1",))
        self.conn.execute("UPDATE storage_ledger SET reserved = MAX(0, reserved - ?) WHERE owner_id = ?", (500, "u1"))
        self.assertEqual(self.conn.execute("SELECT reserved FROM storage_ledger").fetchone()[0], 0)

    def test_on_conflict_update_with_the_floor(self):
        sql = ("INSERT INTO usage_daily (day, kind, used) VALUES (?, ?, MAX(?, 0)) "
               "ON CONFLICT(day, kind) DO UPDATE SET used = MAX(usage_daily.used + ?, 0)")   # qualified: Postgres cannot tell it from excluded.used
        self.conn.execute(sql, ("2026-01-01", "q", 3, 3))
        self.conn.execute(sql, ("2026-01-01", "q", -10, -10))
        self.assertEqual(self.conn.execute("SELECT used FROM usage_daily").fetchone()[0], 0)

    def test_event_ids_count_up_by_themselves(self):
        for kind in ("a", "b"):
            self.conn.execute("INSERT INTO events (at, type) VALUES (?, ?)", ("2026-01-01", kind))
        self.assertEqual([r[0] for r in self.conn.execute("SELECT id FROM events ORDER BY id").fetchall()], [1, 2])

    def test_a_check_constraint_still_refuses_bad_rows(self):
        with self.assertRaises(Exception):
            self.conn.execute("INSERT INTO extraction_charges (id, owner_id, document_id, cache_key, day, reserved, state, created) "
                              "VALUES ('c','u1','d','k','2026-01-01',0,'reserved',1.0)")

    def test_a_foreign_key_is_enforced(self):
        with self.assertRaises(Exception):
            self.conn.execute("INSERT INTO otp_codes (id, user_id, code_hash, purpose, expires_at) VALUES ('o','nobody','h','p','2026')")

    def test_group_concat_becomes_string_agg(self):
        self.conn.execute("INSERT INTO auth_identities (id, user_id, provider, provider_user_id, created_at) VALUES ('i1','u1','google','g1','2026')")
        self.assertEqual(self.conn.execute("SELECT GROUP_CONCAT(provider) AS p FROM auth_identities").fetchone()["p"], "google")


if __name__ == "__main__":
    unittest.main()


@needs_server
class ConnectionsArePooled(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        for p in (patch.object(db, "DB_PATH", Path(temp.name) / "pool.db"),
                  patch.dict(os.environ, {"DATABASE_URL": URL, "CITELY_PG_SCHEMA_PER_DB_PATH": "1"})):
            p.start()
            self.addCleanup(p.stop)
        db.init_db()

    def test_thirty_queries_never_open_more_connections_than_the_pool_holds(self):
        pids = set()
        for _ in range(30):
            with db._connect() as conn:
                pids.add(conn.execute("SELECT pg_backend_pid()").fetchone()[0])
        self.assertLessEqual(len(pids), int(os.getenv("DATABASE_POOL_SIZE", "10")))   # 30 without a pool

    def test_a_failed_transaction_is_rolled_back_and_leaves_the_next_caller_a_clean_connection(self):
        with self.assertRaises(RuntimeError):
            with db._connect() as conn:
                conn.execute("INSERT INTO app_settings (key, value, updated_at) VALUES ('k', 'v', 'now')")
                raise RuntimeError("boom")
        with self.assertRaises(Exception):
            with db._connect() as conn:
                conn.execute("SELECT * FROM no_such_table")
        with db._connect() as conn:
            self.assertIsNone(conn.execute("SELECT value FROM app_settings WHERE key = 'k'").fetchone())
