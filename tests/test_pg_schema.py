"""The schema and migrations, translated by APP/pg.py, build the same tables on a real PostgreSQL as
SQLite builds today, and the translated SQL behaves. Needs a server: set CITELY_TEST_PG_URL (CI does;
locally: docker run -e POSTGRES_PASSWORD=test -e POSTGRES_DB=citely_test -p 127.0.0.1:55432:5432 postgres:17)."""
import os
import re
import sqlite3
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
        self.conn.commit()                                # else a rollback in cleanup undoes both
        self.addCleanup(self._drop)

    def _drop(self):
        self.conn.rollback()
        self.conn.execute(f"DROP SCHEMA {self.schema} CASCADE")
        self.conn.commit()
        self.conn.close()


@needs_server
class SchemaMatchesSqlite(PgCase):
    def setUp(self):
        super().setUp()
        build(self.conn)
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        with patch.object(db, "DB_PATH", Path(temp.name) / "s.db"), patch.dict(os.environ, {"DATABASE_URL": ""}):
            db.init_db()
            self.lite = sqlite3.connect(db.DB_PATH)

    def q(self, sql, *params):
        return self.conn.execute(sql, params).fetchall()

    def lite_tables(self):
        return {r[0] for r in self.lite.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")}

    def test_the_same_tables(self):
        pg_tables = {r[0] for r in self.q("SELECT table_name FROM information_schema.tables WHERE table_schema = ?", self.schema)}
        self.assertEqual(pg_tables, self.lite_tables())
        self.assertGreaterEqual(len(pg_tables), 29)

    def test_the_same_columns_and_not_null_flags(self):
        pg_cols = {(r[0], r[1]) for r in self.q("SELECT table_name, column_name FROM information_schema.columns WHERE table_schema = ?", self.schema)}
        lite_cols = {(t, c[1]) for t in self.lite_tables() for c in self.lite.execute(f"PRAGMA table_info({t})")}
        self.assertEqual(pg_cols, lite_cols)
        pk = {(r[0], r[1]) for r in self.q("""SELECT tc.table_name, k.column_name FROM information_schema.table_constraints tc
            JOIN information_schema.key_column_usage k USING (constraint_name, table_schema, table_name)
            WHERE tc.constraint_type = 'PRIMARY KEY' AND tc.table_schema = ?""", self.schema)}
        pg_notnull = {(r[0], r[1]) for r in self.q("SELECT table_name, column_name FROM information_schema.columns WHERE table_schema = ? AND is_nullable = 'NO'", self.schema)} - pk
        lite_notnull = {(t, c[1]) for t in self.lite_tables() for c in self.lite.execute(f"PRAGMA table_info({t})") if c[3] and not c[5]}
        self.assertEqual(pg_notnull, lite_notnull)

    def test_the_same_primary_keys(self):
        pg_pk = {(r[0], r[1]) for r in self.q("""SELECT tc.table_name, k.column_name FROM information_schema.table_constraints tc
            JOIN information_schema.key_column_usage k USING (constraint_name, table_schema, table_name)
            WHERE tc.constraint_type = 'PRIMARY KEY' AND tc.table_schema = ?""", self.schema)}
        lite_pk = {(t, c[1]) for t in self.lite_tables() for c in self.lite.execute(f"PRAGMA table_info({t})") if c[5]}
        self.assertEqual(pg_pk, lite_pk)

    def test_the_same_foreign_keys_and_cascades(self):
        found = set()
        for table, definition in self.q("""SELECT conrelid::regclass::text, pg_get_constraintdef(oid) FROM pg_constraint
                WHERE contype = 'f' AND connamespace = ?::regnamespace""", self.schema):
            m = re.match(r"FOREIGN KEY \((\w+)\) REFERENCES (?:\w+\.)?(\w+)\((\w+)\)(.*)", definition)
            found.add((table.split(".")[-1], m[1], m[2], m[3], "CASCADE" in m[4]))
        lite = {(t, f[3], f[2], f[4], f[6] == "CASCADE") for t in self.lite_tables() for f in self.lite.execute(f"PRAGMA foreign_key_list({t})")}
        self.assertEqual(found, lite)
        self.assertGreater(len(found), 10)

    def test_the_same_named_indexes(self):
        pg_idx = {r[0] for r in self.q("SELECT indexname FROM pg_indexes WHERE schemaname = ? AND indexname LIKE 'idx\\_%'", self.schema)}
        lite_idx = {r[0] for r in self.lite.execute("SELECT name FROM sqlite_master WHERE type='index' AND name LIKE 'idx\\_%' ESCAPE '\\'")}
        self.assertEqual(pg_idx, lite_idx)
        self.assertGreater(len(pg_idx), 5)

    def test_the_schema_can_be_applied_twice(self):
        build(self.conn)                                  # every deploy runs it again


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
