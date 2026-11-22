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


class OraclePostgresTests(unittest.TestCase):
    """PostgreSQL on the VM (T1.1.2): TLS only, never published, started only where deploy.sh asks for it,
    and the first switch copies and proves the data before the API moves."""

    def setUp(self):
        self.compose = yaml.safe_load((ORACLE / "compose.app.yml").read_text())
        self.pg = self.compose["services"]["postgres"]
        self.script = (ORACLE / "deploy.sh").read_text()

    def test_postgres_starts_only_under_its_profile(self):
        self.assertEqual(self.pg["profiles"], ["postgres"])

    def test_postgres_is_never_published_and_lives_on_the_internal_network(self):
        self.assertNotIn("ports", self.pg)
        self.assertEqual(self.pg["networks"], ["internal"])

    def test_postgres_starts_through_the_tls_script_with_its_certificates_read_only(self):
        self.assertEqual(self.pg["entrypoint"], ["bash", "/etc/citely/start.sh"])
        self.assertIn("${CONFIG_ROOT:?}/pg:/certs:ro", self.pg["volumes"])
        self.assertIn("./postgres:/etc/citely:ro", self.pg["volumes"])
        self.assertIn("${DATA_ROOT:?}/postgres:/var/lib/postgresql/data", self.pg["volumes"])

    def test_the_image_is_pinned_to_the_major_version_ci_tests(self):
        self.assertRegex(self.pg["image"], r"^postgres:17\.\d+$")

    def test_the_api_sees_only_the_ca_certificate_never_the_keys(self):
        api = self.compose["services"]["api"]
        self.assertIn("${CONFIG_ROOT:?}/pg-public:/run/citely-pg:ro", api["volumes"])
        self.assertNotIn("${CONFIG_ROOT:?}/pg:/certs:ro", api["volumes"])
        self.assertEqual(api["depends_on"]["postgres"], {"condition": "service_healthy", "required": False})

    def test_both_environments_run_postgres_with_the_caps_the_decision_record_proposes(self):
        self.assertRegex(self.script, r"dev\)[^\n]*PG_MEM=384m")
        self.assertRegex(self.script, r"prod\)[^\n]*PG_MEM=1g")
        self.assertIn("384 MB for dev and 1 GB for prod", " ".join((ORACLE.parent.parent / "docs" / "DECISION-POSTGRES.md").read_text().split()))

    def test_the_decision_record_states_that_prod_switches_without_an_off_vm_backup(self):
        record = " ".join((ORACLE.parent.parent / "docs" / "DECISION-POSTGRES.md").read_text().split())
        self.assertIn("no off-VM backup", record)
        self.assertIn("rag.db", record)         # the SQLite file that stays as the rollback

    def test_the_url_verifies_the_server_and_uses_the_generated_password(self):
        self.assertIn("sslmode=verify-full", self.script)
        self.assertIn("sslrootcert=/run/citely-pg/ca.crt", self.script)
        self.assertIn('pg-certs.sh" "$CONFIG_ROOT/pg" postgres', self.script)
        self.assertIn("openssl rand -hex 32", self.script)

    def test_the_password_reaches_postgres_only_through_a_private_copy(self):
        start = (ORACLE / "postgres" / "start.sh").read_text()
        self.assertIn("install -o postgres -g postgres -m 600 /certs/password", start)
        self.assertIn("POSTGRES_PASSWORD_FILE", start)


class OracleRlsDeployTests(unittest.TestCase):
    """The API logs in as the limited role (APP/rls.py), never as the owner; the schema, the policies and the
    role's password are made by a one-shot step before the API starts, on every deploy."""

    def setUp(self):
        self.script = (ORACLE / "deploy.sh").read_text()
        self.compose = (ORACLE / "compose.app.yml").read_text()

    def test_the_api_url_names_the_limited_role_and_not_the_owner(self):
        self.assertIn("postgresql://citely_app:", self.script)
        self.assertNotRegex(self.script, r'DATABASE_URL="postgresql://postgres:')

    def test_the_owner_url_never_reaches_the_api(self):
        names = self.script.split("for name in", 1)[1].split("; do", 1)[0]
        self.assertIn("DATABASE_URL", names)
        self.assertNotIn("DATABASE_ADMIN_URL", names)
        self.assertNotIn("DATABASE_ADMIN_URL", self.compose)

    def test_the_setup_step_runs_on_every_deploy_before_the_api_starts(self):
        setup = self.script.index("APP.ops.pg_setup")
        self.assertLess(setup, self.script.index('start "$IMAGE"'))
        self.assertRegex(self.script, r'(?m)^pg_owner python -m APP\.ops\.pg_setup')   # unconditional, every deploy

    def test_the_owner_credentials_go_in_a_private_env_file_that_is_removed(self):
        self.assertIn("admin.env", self.script)
        self.assertRegex(self.script, r"rm -f \"\$CONFIG_ROOT/pg/admin\.env\"")

    def test_the_schema_step_knows_who_the_admins_are_so_their_workspaces_move_to_the_internal_plan(self):
        """init_db's admin sync (db._sync_admin_plans) reads CITELY_ADMIN_EMAILS. The API skips init_db when the deploy manages the
        schema, so this one-shot container is the only place it runs: without the variable it moved nobody, on every deploy."""
        owner = self.script.split("pg_owner() {", 1)[1].split("\n}\n", 1)[0]
        self.assertRegex(owner, r"-e CITELY_ADMIN_EMAILS(?![=\w])")        # inherited from the deploy's environment, never written on the command line

    def test_the_api_does_not_change_the_schema_when_the_deploy_manages_it(self):
        self.assertIn("DATABASE_SCHEMA_MANAGED=1", self.script)

    def test_test_only_switches_are_never_deployed(self):
        every = self.script + self.compose + "".join(p.read_text() for p in (ORACLE / "settings").glob("*.env"))
        for name in ("CITELY_PG_SET_ROLE", "CITELY_PG_SERVICE_BY_DEFAULT", "CITELY_PG_SCHEMA_PER_DB_PATH"):
            self.assertNotIn(name, every, name)


class RunnerOwnershipTests(unittest.TestCase):
    """Dev and prod deploy as different Linux users (docs/VM-RUNNER-SPLIT.md). A deploy that finds the
    environment's config folder owned by someone else stops before it reads or changes anything."""

    def setUp(self):
        self.text = (ORACLE / "deploy.sh").read_text()

    def test_deploy_refuses_a_config_folder_owned_by_another_user(self):
        self.assertIn('stat -c %U "$CONFIG_ROOT"', self.text)
        self.assertIn('$(id -un)', self.text)
        self.assertLess(self.text.index('stat -c %U "$CONFIG_ROOT"'), self.text.index('[ -r "$CONFIG_ROOT/app.env" ]'))

    def test_the_message_names_the_runner_to_use(self):
        self.assertIn("deploys on its own runner", self.text)


class ReleaseIsRestoredWhole(unittest.TestCase):
    """A rollback brings back everything the previous release ran with, together: image, runtime values, the
    settings file, this environment's Caddy site block and the Caddyfile. Dev and prod never deploy at once."""

    def setUp(self):
        self.script = (ORACLE / "deploy.sh").read_text()
        self.compose = (ORACLE / "compose.app.yml").read_text()
        self.rollback = self.script.split("rollback_and_fail() {", 1)[1].split("\n}\n", 1)[0]

    def test_one_deploy_at_a_time_on_the_vm(self):
        self.assertIn('DEPLOY_LOCK="$CADDY_CONF/.deploy.lock"', self.script)       # the folder both runner users write
        self.assertRegex(self.script, r"flock -w \d+ 9")
        self.assertLess(self.script.index("flock -w"), self.script.index('PREVIOUS_IMAGE="$(docker inspect'))

    def test_dev_without_its_key_stops_before_anything_changes(self):
        missing = self.script.index("DEV_API_KEY is not set in")
        self.assertLess(missing, self.script.index('echo "Pulling $IMAGE"'))
        self.assertNotIn("deployed but OPEN", self.script)

    def test_the_settings_a_release_ran_with_come_back_with_it(self):
        self.assertIn("${CONFIG_ROOT:?}/settings.env", self.compose)
        self.assertNotIn("settings/${CITELY_ENV:?}.env", self.compose)
        self.assertIn('"$CONFIG_ROOT/settings.env.previous"', self.script)
        self.assertIn("settings.env.previous", self.rollback)
        self.assertIn("runtime.env.previous", self.rollback)

    def test_a_failed_public_check_puts_the_old_site_back(self):
        self.assertIn("restore_edge", self.rollback)
        cleanup = self.script.index('rm -f "$SITE.prev" "$CADDY_CONF/Caddyfile.prev"')
        self.assertGreater(cleanup, self.script.index('public_check "${DEPLOYED_COMMIT:-}"'))

