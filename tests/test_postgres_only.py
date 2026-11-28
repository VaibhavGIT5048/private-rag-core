"""Citely runs on PostgreSQL only. SQLite was a local fallback and the source of a one-time copy; both
environments have been on PostgreSQL since the switch, so the second engine is gone: no SQLite path in
the app, no copy step in the deploy, no SQLite run in CI. Without DATABASE_URL the app refuses to start
instead of quietly writing to a local file."""

import os
import re
import unittest
from pathlib import Path
from unittest.mock import patch

from APP import db

ROOT = Path(__file__).resolve().parent.parent


class NoSqliteLeft(unittest.TestCase):
    def test_the_app_has_no_sqlite_code(self):
        found = [f"{p}:{n}" for p in (ROOT / "APP").rglob("*.py")
                 for n, line in enumerate(p.read_text().splitlines(), 1) if re.search(r"\bsqlite3\b|sqlite_master", line)]
        self.assertEqual(found, [])
        self.assertFalse((ROOT / "APP" / "ops" / "sqlite_to_pg.py").exists())

    def test_without_postgres_the_database_refuses_instead_of_using_a_file(self):
        with patch.dict(os.environ, {"DATABASE_URL": ""}):
            with self.assertRaises(RuntimeError) as caught:
                with db._connect():
                    pass
        self.assertIn("DATABASE_URL is not set", str(caught.exception))

    def test_the_deploy_has_no_sqlite_switch_and_both_environments_run_postgres(self):
        script = (ROOT / "deploy" / "oracle" / "deploy.sh").read_text()
        for gone in ("sqlite", "SQLite", "sqlite_to_pg", "pg/migrated", "back_to_sqlite"):
            self.assertNotIn(gone, script, gone)
        self.assertRegex(script, r"dev\)[^\n]*PG_MEM=\S")
        self.assertRegex(script, r"prod\)[^\n]*PG_MEM=\S")

    def test_ci_runs_the_suite_on_postgres_only(self):
        ci = (ROOT / ".github" / "workflows" / "ci.yml").read_text()
        steps = re.split(r"\n      - name: ", ci)
        runs = [s for s in steps if "unittest discover" in s or "backend-tests.py" in s]
        self.assertTrue(runs)
        for step in runs:
            self.assertIn("DATABASE_URL:", step, step.splitlines()[0])

    def test_the_image_check_starts_the_api_on_postgres_like_prod(self):
        check = (ROOT / ".github" / "scripts" / "image-check.sh").read_text()
        compose = (ROOT / "deploy" / "oracle" / "compose.app.yml").read_text()
        prod_image = re.search(r"image: (postgres:\S+)", compose).group(1)
        self.assertIn(prod_image, check)                                  # the version prod runs
        self.assertIn("-e DATABASE_URL=postgresql://", check)

