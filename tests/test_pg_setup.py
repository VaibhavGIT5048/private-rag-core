"""APP/ops/pg_setup.py runs as the table owner on every deploy: schema, row-level security, and a password for
the API's limited role. The API then logs in as that role and cannot change the schema. Needs CITELY_TEST_PG_URL."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from APP import db, rls

URL = os.getenv("CITELY_TEST_PG_URL")


class SchemaManaged(unittest.TestCase):
    def test_the_api_skips_the_schema_step_only_when_the_deploy_manages_it(self):
        from APP import main
        with patch.object(db, "init_db") as init, patch.dict(os.environ, {"DATABASE_SCHEMA_MANAGED": "1"}):
            main._init_database()
            init.assert_not_called()
        with patch.object(db, "init_db") as init, patch.dict(os.environ, {"DATABASE_SCHEMA_MANAGED": ""}):
            main._init_database()
            init.assert_called_once()


@unittest.skipUnless(URL, "set CITELY_TEST_PG_URL to run the PostgreSQL tests")
class Setup(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        env = {"DATABASE_URL": URL, "CITELY_PG_SCHEMA_PER_DB_PATH": "1", "DATABASE_ADMIN_URL": URL, "APP_ROLE_PASSWORD": "setup-test-only"}
        for p in (patch.object(db, "DB_PATH", Path(temp.name) / "x.db"), patch.dict(os.environ, env)):
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(self._nologin)

    def _nologin(self):
        with db._connect(owner=True) as conn:
            conn.execute(f"ALTER ROLE {rls.ROLE} NOLOGIN")

    def test_it_builds_the_schema_the_policies_and_a_login_for_the_role_and_can_run_twice(self):
        import psycopg
        from APP.ops import pg_setup
        self.assertEqual(pg_setup.main([]), 0)
        self.assertEqual(pg_setup.main([]), 0)
        with db._connect(owner=True) as conn:
            schema = conn.execute("SELECT current_schema()").fetchone()[0]
            self.assertEqual(conn.execute("SELECT rolcanlogin FROM pg_roles WHERE rolname = ?", (rls.ROLE,)).fetchone()[0], True)
        base = psycopg.conninfo.conninfo_to_dict(URL)
        with psycopg.connect(**{**base, "user": rls.ROLE, "password": "setup-test-only", "options": f"-c search_path={schema}"}) as raw:
            self.assertEqual(raw.execute("SELECT count(*) FROM documents").fetchone()[0], 0)
            with self.assertRaises(psycopg.Error):
                raw.execute("CREATE TABLE sneaky (x int)")

    def test_it_refuses_to_run_without_the_owner_url_or_a_password(self):
        from APP.ops import pg_setup
        for missing in ("DATABASE_ADMIN_URL", "APP_ROLE_PASSWORD"):
            with patch.dict(os.environ, {missing: ""}):
                self.assertEqual(pg_setup.main([]), 2, missing)

    def test_a_password_that_could_break_out_of_the_statement_is_refused(self):
        from APP.ops import pg_setup
        with patch.dict(os.environ, {"APP_ROLE_PASSWORD": "x'; DROP TABLE users; --"}):
            self.assertEqual(pg_setup.main([]), 2)


if __name__ == "__main__":
    unittest.main()
