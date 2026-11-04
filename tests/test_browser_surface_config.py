"""What the browser is told about the API: no API docs unless asked for, and CORS only for https sites
(plus localhost, for a developer's own machine)."""
import os
import subprocess
import sys
import unittest
from pathlib import Path
from urllib.parse import urlparse

import APP.main as main_module
from tests.test_oracle_deploy import settings

ROOT = Path(__file__).resolve().parent.parent


class ApiDocsTests(unittest.TestCase):
    """Each answer comes from a fresh process: building the app twice in one process would register every
    route's rate limit twice in the shared limiter."""

    def doc_urls(self, **env):
        clean = {k: v for k, v in os.environ.items() if k != "ENABLE_API_DOCS"}
        out = subprocess.run([sys.executable, "-c", "import APP.main as m; print(m.app.docs_url, m.app.redoc_url, m.app.openapi_url)"],
                             capture_output=True, text=True, env={**clean, **env}, cwd=ROOT, check=True).stdout.split()[-3:]
        return out

    def test_the_docs_are_off_by_default(self):
        self.assertEqual(self.doc_urls(), ["None", "None", "None"])

    def test_they_come_back_only_when_asked_for(self):
        self.assertEqual(self.doc_urls(ENABLE_API_DOCS="true"), ["/docs", "/redoc", "/openapi.json"])

    def test_no_deployed_environment_asks_for_them(self):
        for env in ("dev", "prod"):
            self.assertNotIn("ENABLE_API_DOCS", settings(env), env)


class CorsOriginTests(unittest.TestCase):
    def test_only_https_sites_and_localhost_are_allowed(self):
        for env in ("dev", "prod"):
            for origin in settings(env)["CORS_ALLOWED_ORIGINS"].split(","):
                parts = urlparse(origin)
                self.assertTrue(parts.scheme == "https" or parts.hostname == "localhost", f"{env}: {origin}")

    def test_prod_allows_no_localhost_and_no_old_github_pages_site(self):
        origins = settings("prod")["CORS_ALLOWED_ORIGINS"].split(",")
        self.assertEqual(sorted(origins), ["https://admin.citelyapp.tech", "https://citelyapp.tech"])

    def test_dev_does_not_accept_the_production_site(self):
        self.assertNotIn("https://citelyapp.tech", settings("dev")["CORS_ALLOWED_ORIGINS"].split(","))

    def test_the_code_default_is_not_the_old_pages_site(self):
        self.assertNotIn("github.io", main_module.DEFAULT_CORS_ORIGINS)


if __name__ == "__main__":
    unittest.main()
