"""The Oracle VM's deploy files (deploy/oracle/): every environment keeps the
switches the document readers depend on, talks to its own Qdrant, and its
compose file and script stay well-formed."""
import subprocess
import unittest
from pathlib import Path

import yaml

ORACLE = Path(__file__).resolve().parent.parent / "deploy" / "oracle"


def settings(env: str) -> dict[str, str]:
    lines = (ORACLE / "settings" / f"{env}.env").read_text().splitlines()
    return dict(line.split("=", 1) for line in lines if line and not line.startswith("#"))


class OracleSettingsTests(unittest.TestCase):
    def test_every_environment_keeps_originals_and_native_anchors(self):
        # The same switches deployment-viewers.test.mjs requires of the Azure deploy.
        for env in ("dev", "prod"):
            values = settings(env)
            for name in ("ORIGINALS_ENABLED", "NATIVE_CHUNKS_XLSX", "NATIVE_CHUNKS_PPTX", "QUOTA_ENABLED"):
                self.assertEqual(values.get(name), "true", f"{env}: {name}")

    def test_every_environment_uses_its_own_qdrant_and_reviewed_access(self):
        for env in ("dev", "prod"):
            values = settings(env)
            self.assertEqual(values["QDRANT_URL"], "http://qdrant:6333", env)
            self.assertNotIn("QDRANT_API_KEY", values, env)
            self.assertEqual(values["ACCESS_MODE"], "review", env)
            self.assertEqual(values["EMBEDDING_BACKEND"], "cloudflare", env)

    def test_each_environment_admits_its_own_site_and_the_admin_console(self):
        expected = {"dev": "https://dev.citelyapp.tech", "prod": "https://citelyapp.tech"}
        for env, site in expected.items():
            origins = settings(env)["CORS_ALLOWED_ORIGINS"].split(",")
            self.assertIn(site, origins, env)
            self.assertIn("https://admin.citelyapp.tech", origins, env)
            self.assertTrue(settings(env)["APP_PUBLIC_URL"].startswith(site), env)


class OracleFilesTests(unittest.TestCase):
    def test_the_api_port_is_never_published(self):
        compose = yaml.safe_load((ORACLE / "compose.app.yml").read_text())
        for name, service in compose["services"].items():
            self.assertNotIn("ports", service, f"{name} must be reached through Caddy only")

    def test_qdrant_matches_the_cloud_cluster_it_is_copied_from(self):
        compose = yaml.safe_load((ORACLE / "compose.app.yml").read_text())
        self.assertEqual(compose["services"]["qdrant"]["image"], "qdrant/qdrant:v1.19.0")

    def test_the_deploy_script_parses(self):
        subprocess.run(["bash", "-n", str(ORACLE / "deploy.sh")], check=True)


if __name__ == "__main__":
    unittest.main()
