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



class OracleRedisCacheTests(unittest.TestCase):
    """Each environment's document cache (APP/rag/cache.py) is its own Redis: reachable only
    from its API (values are pickled), capped in memory, and never written to disk."""

    def setUp(self):
        self.compose = yaml.safe_load((ORACLE / "compose.app.yml").read_text())
        self.redis = self.compose["services"]["redis"]

    def test_every_environment_points_at_its_own_redis(self):
        for env in ("dev", "prod"):
            self.assertEqual(settings(env)["REDIS_URL"], "redis://redis:6379/0", env)

    def test_redis_is_reachable_only_inside_the_environment(self):
        self.assertNotIn("ports", self.redis)
        self.assertEqual(self.redis["networks"], ["internal"])

    def test_redis_is_a_capped_cache_that_is_never_saved(self):
        command = self.redis["command"]
        self.assertIn("--maxmemory", command)
        self.assertEqual(command[command.index("--maxmemory-policy") + 1], "allkeys-lru")
        self.assertEqual(command[command.index("--save") + 1], "")
        self.assertEqual(command[command.index("--appendonly") + 1], "no")
        self.assertIn("mem_limit", self.redis)

    def test_the_api_waits_for_a_healthy_redis(self):
        self.assertEqual(self.compose["services"]["api"]["depends_on"]["redis"], {"condition": "service_healthy"})

    def test_deploy_sets_a_redis_size_for_every_environment(self):
        script = (ORACLE / "deploy.sh").read_text()
        for env in ("dev", "prod"):
            line = next(l for l in script.splitlines() if l.strip().startswith(f"{env})"))
            self.assertIn("REDIS_MAX=", line, env)
            self.assertIn("REDIS_MEM=", line, env)


if __name__ == "__main__":
    unittest.main()
