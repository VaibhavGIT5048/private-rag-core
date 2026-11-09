"""A service refuses to start in the wrong place: no environment name, a prod file on dev (or the reverse), a
missing secret, a dev leftover in prod. Messages carry variable NAMES, never values."""
import re
import unittest
from pathlib import Path
from unittest.mock import patch

from APP.security import environment as guard

ROOT = Path(__file__).resolve().parent.parent
SETTINGS = ROOT / "deploy" / "oracle" / "settings"
LONG = "k" * 48


def settings_of(name: str) -> dict:
    out = {}
    for line in (SETTINGS / f"{name}.env").read_text().splitlines():
        if line.strip() and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            out[k] = v
    return out


def good(name: str) -> dict:
    """What a real environment holds: the checked-in settings, plus secrets from its app.env."""
    env = {**settings_of(name), "SECRETS_FOR": name, "JWT_SECRET_KEY": LONG, "AZURE_OPENAI_API_KEY": LONG,
           "AZURE_OPENAI_ENDPOINT": "https://example.openai.azure.com/openai/v1", "CLOUDFLARE_API_TOKEN": LONG,
           "CLOUDFLARE_ACCOUNT_ID": "acct", "ACS_PRIMARY_CONNECTION_STRING": "endpoint=https://x;accesskey=" + LONG,
           "ACS_SENDER_ADDRESS": "hello@citelyapp.tech"}
    if name == "dev":
        env["DEV_API_KEY"] = LONG
    return env


class RealSettingsPass(unittest.TestCase):
    def test_the_checked_in_dev_and_prod_settings_pass_with_their_secrets(self):
        for name in ("dev", "prod"):
            self.assertEqual(guard.problems(good(name)), [], name)

    def test_both_settings_files_turn_the_guard_on_and_name_their_environment(self):
        for name in ("dev", "prod"):
            s = settings_of(name)
            self.assertEqual(s.get("CITELY_REQUIRE_ENV"), "1", name)
            self.assertEqual(s.get("CITELY_ENV"), name)


class EnvironmentName(unittest.TestCase):
    def test_a_missing_or_unknown_name_is_refused(self):
        env = good("prod"); del env["CITELY_ENV"]
        self.assertIn("CITELY_ENV is not set", guard.problems(env))
        env["CITELY_ENV"] = "staging"
        self.assertIn("CITELY_ENV must be dev or prod", guard.problems(env))

    def test_a_file_made_for_the_other_environment_is_refused(self):
        env = good("prod"); env["SECRETS_FOR"] = "dev"
        self.assertIn("SECRETS_FOR does not match CITELY_ENV: this app.env belongs to another environment", guard.problems(env))
        del env["SECRETS_FOR"]
        self.assertIn("SECRETS_FOR is not set", guard.problems(env))


class RequiredSecrets(unittest.TestCase):
    def test_each_missing_secret_is_named(self):
        for var in ("JWT_SECRET_KEY", "APP_PUBLIC_URL", "CORS_ALLOWED_ORIGINS"):
            env = good("prod"); del env[var]
            self.assertIn(f"{var} is not set", guard.problems(env), var)

    def test_a_short_signing_secret_is_refused(self):
        env = good("prod"); env["JWT_SECRET_KEY"] = "short"
        self.assertIn("JWT_SECRET_KEY is too short (at least 32 characters)", guard.problems(env))

    def test_some_model_key_must_exist(self):
        env = good("prod"); del env["AZURE_OPENAI_API_KEY"]
        self.assertTrue(any("AZURE_OPENAI_API_KEY" in p or "OPENAI_API_KEY" in p for p in guard.problems(env)))
        env["OPENAI_API_KEY"] = LONG
        self.assertEqual(guard.problems(env), [])

    def test_the_model_address_must_end_in_openai_v1_because_the_app_calls_it_as_is(self):
        for bad in ("https://example.cognitiveservices.azure.com/", "https://example.openai.azure.com", "https://example.openai.azure.com/openai"):
            env = {**good("prod"), "AZURE_OPENAI_ENDPOINT": bad}
            self.assertTrue(any(m.startswith("AZURE_OPENAI_ENDPOINT must end with /openai/v1") for m in guard.problems(env)), bad)
        for fine in ("https://example.cognitiveservices.azure.com/openai/v1", "https://example.openai.azure.com/openai/v1/",
                     "https://example.services.ai.azure.com/api/projects/my-project/openai/v1/responses"):   # the form Foundry shows; the app strips /responses
            env = {**good("prod"), "AZURE_OPENAI_ENDPOINT": fine}
            self.assertFalse(any(m.startswith("AZURE_OPENAI_ENDPOINT must end with /openai/v1") for m in guard.problems(env)), fine)

    def test_what_a_switch_turns_on_must_have_its_credentials(self):
        env = good("prod"); del env["CLOUDFLARE_API_TOKEN"]
        self.assertIn("CLOUDFLARE_API_TOKEN is not set (EMBEDDING_BACKEND=cloudflare)", guard.problems(env))
        env = good("prod"); del env["ACS_PRIMARY_CONNECTION_STRING"]
        self.assertIn("ACS_PRIMARY_CONNECTION_STRING is not set (LOGIN_EMAIL_CODE=on)", guard.problems(env))

    def test_dev_must_be_locked_with_its_key(self):
        env = good("dev"); del env["DEV_API_KEY"]
        self.assertIn("DEV_API_KEY is not set (dev must stay locked)", guard.problems(env))


class ProdRefusesDevLeftovers(unittest.TestCase):
    def test_a_dev_key_a_local_origin_or_a_dev_address_is_refused_in_prod(self):
        cases = {
            "DEV_API_KEY must not exist in prod": {"DEV_API_KEY": LONG},
            "CORS_ALLOWED_ORIGINS lists a dev or local origin": {"CORS_ALLOWED_ORIGINS": "https://citelyapp.tech,http://localhost:3000"},
            "CORS_ALLOWED_ORIGINS lists a dev or local origin ": {"CORS_ALLOWED_ORIGINS": "https://citelyapp.tech,https://dev.citelyapp.tech"},
            "APP_PUBLIC_URL is not the production address": {"APP_PUBLIC_URL": "https://dev.citelyapp.tech/"},
            "DATABASE_URL points at a test database": {"DATABASE_URL": "postgresql://u:p@host:5432/citely_test"},
            "ALLOW_BEARER_LOGIN must be off in prod": {"ALLOW_BEARER_LOGIN": "true"},
        }
        for expected, change in cases.items():
            with self.subTest(expected):
                found = guard.problems({**good("prod"), **change})
                self.assertIn(expected.strip(), found)


class DevRefusesProd(unittest.TestCase):
    def test_dev_pointing_at_the_production_site_is_refused(self):
        env = {**good("dev"), "APP_PUBLIC_URL": "https://citelyapp.tech/"}
        self.assertIn("APP_PUBLIC_URL is the production address", guard.problems(env))
        env = {**good("dev"), "CORS_ALLOWED_ORIGINS": "https://dev.citelyapp.tech,https://citelyapp.tech"}
        self.assertIn("CORS_ALLOWED_ORIGINS lists the production site", guard.problems(env))


class NeverPrintsAValue(unittest.TestCase):
    def test_no_message_contains_any_value(self):
        env = {**good("prod"), "SECRETS_FOR": "dev", "JWT_SECRET_KEY": "s3cretvalue",
               "DEV_API_KEY": "devkeyvalue123", "DATABASE_URL": "postgresql://user:pwvalue@h/citely_test"}
        text = " ".join(guard.problems(env))
        for value in ("s3cretvalue", "devkeyvalue123", "pwvalue", LONG):
            self.assertNotIn(value, text)


class Switch(unittest.TestCase):
    def test_off_unless_asked_for_so_local_runs_and_other_hosts_are_untouched(self):
        self.assertEqual(guard.problems({}), [])
        self.assertEqual(guard.problems({"CITELY_ENV": "prod"}), [])           # no CITELY_REQUIRE_ENV: unmanaged host

    def test_startup_stops_with_every_problem_listed(self):
        with self.assertRaises(guard.ConfigError) as caught:
            guard.check({"CITELY_REQUIRE_ENV": "1"})
        self.assertIn("CITELY_ENV is not set", str(caught.exception))
        self.assertIn("JWT_SECRET_KEY is not set", str(caught.exception))

    def test_the_app_refuses_to_start_through_its_lifespan(self):
        import APP.main as main_module
        from fastapi.testclient import TestClient
        with patch.dict("os.environ", {"CITELY_REQUIRE_ENV": "1"}, clear=False):
            with patch.dict("os.environ", {}, clear=False):
                import os
                os.environ.pop("CITELY_ENV", None)
                with self.assertRaises(guard.ConfigError):
                    with TestClient(main_module.app):
                        pass


class DeployChecksTheMarker(unittest.TestCase):
    def test_deploy_stops_before_changing_anything_if_the_file_is_for_another_environment(self):
        text = (ROOT / "deploy/oracle/deploy.sh").read_text()
        self.assertIn('"^SECRETS_FOR=$TARGET\\$"', text)
        self.assertLess(text.index("SECRETS_FOR"), text.index('echo "Pulling $IMAGE"'))


if __name__ == "__main__":
    unittest.main()
