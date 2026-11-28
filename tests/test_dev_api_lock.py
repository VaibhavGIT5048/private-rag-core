"""The dev API refuses anyone without the secret X-Dev-Key header (the dev site and the admin
console send it once a device is unlocked). The lock lives in the shared Caddy's site block for
dev-api; prod's block must stay exactly as it was. deploy/oracle/site-block.sh builds the block, so
these tests run it for real."""
import os
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HELPER = ROOT / "deploy" / "oracle" / "site-block.sh"
KEY = "k3Y9" + "aB" * 14                    # 32 characters, A-Z a-z 0-9 only


def block(target: str, key: str = "", host: str = "dev-api.citelyapp.tech") -> subprocess.CompletedProcess:
    return subprocess.run(["bash", "-c", f'source "{HELPER}"; site_block "$1" "$2" "$3" "$4"', "x", host, f"api-{target}", target, key],
                          capture_output=True, text=True)


class DevLockTests(unittest.TestCase):
    def test_dev_with_a_key_refuses_requests_without_it(self):
        out = block("dev", KEY).stdout
        self.assertIn(f"not header X-Dev-Key {KEY}", out)
        self.assertIn("respond @locked", out)
        self.assertLess(out.index("respond @locked"), out.index("reverse_proxy"))     # refused before the API is reached

    def test_a_refused_request_says_it_is_the_lock_and_a_page_can_read_that(self):
        out = block("dev", KEY).stdout
        lock = out[out.index("header @locked"):out.index("respond @locked")]
        self.assertIn("X-Citely-Lock dev", lock)
        self.assertIn("Access-Control-Expose-Headers X-Citely-Lock", lock)
        self.assertIn("Access-Control-Allow-Origin {http.request.header.Origin}", lock)
        self.assertIn("Access-Control-Allow-Credentials true", lock)       # the page's calls carry the cookie: without this it reads nothing
        self.assertNotIn("Access-Control-Allow-Origin *", lock)            # never a wildcard next to credentials
        self.assertIn("Vary Origin", lock)

    def test_health_ready_and_browser_preflight_stay_open(self):
        out = block("dev", KEY).stdout
        self.assertIn("not path_regexp ^/(health|ready)$", out)      # the deploy check and monitors
        self.assertIn("not method OPTIONS", out)           # a preflight cannot carry the header

    def test_the_only_unkeyed_upgrade_matches_method_path_and_headers(self):
        out = block("dev", KEY).stdout
        self.assertIn("not {\n\t\t\tmethod GET", out)
        self.assertIn("vars {http.request.uri} /ws/orgs", out)
        self.assertIn("header_regexp live_upgrade Upgrade", out)
        self.assertIn("header_regexp live_connection Connection", out)
        self.assertNotIn("/ws/orgs", block("prod").stdout)

    def test_the_key_appears_once_and_the_block_still_proxies_with_streaming(self):
        out = block("dev", KEY).stdout
        self.assertEqual(out.count(KEY), 1)
        self.assertIn("reverse_proxy api-dev:8000", out)
        self.assertIn("flush_interval -1", out)

    def test_prod_is_never_locked_even_if_a_key_is_passed(self):
        self.assertEqual(block("prod", KEY, "api.citelyapp.tech").stdout, block("prod", "", "api.citelyapp.tech").stdout)
        self.assertNotIn("X-Dev-Key", block("prod", KEY, "api.citelyapp.tech").stdout)

    def test_prod_block_is_unchanged(self):
        self.assertEqual(block("prod", "", "api.citelyapp.tech").stdout,
                         "api.citelyapp.tech {\n"
                         "\t@upload path /ingest/async /admin/samples\n\trequest_body @upload {\n\t\tmax_size 60MiB\n\t}\n"
                         "\t@other not path /ingest/async /admin/samples\n\trequest_body @other {\n\t\tmax_size 4MiB\n\t}\n\n"
                         "\treverse_proxy api-prod:8000 {\n\t\t# Answers stream line by line (/query/stream): pass each line on at once.\n\t\tflush_interval -1\n\t\theader_up X-Forwarded-For {client_ip}\n\t}\n}\n")

    def test_dev_without_a_key_is_the_plain_block(self):
        out = block("dev", "").stdout
        self.assertNotIn("X-Dev-Key", out)
        self.assertEqual(out, block("prod", "", "dev-api.citelyapp.tech").stdout.replace("api-prod", "api-dev"))

    def test_a_key_that_could_alter_the_caddyfile_is_refused(self):
        for bad in ["short", "a" * 23, "a" * 129, KEY + " }", KEY + "\n}", "{env.SECRET}" + "a" * 20, KEY[:-1] + '"', KEY[:-1] + "$", "k e y" * 8]:
            r = block("dev", bad)
            self.assertNotEqual(r.returncode, 0, repr(bad))
            self.assertEqual(r.stdout, "", repr(bad))


class DeployScriptTests(unittest.TestCase):
    def setUp(self):
        self.script = (ROOT / "deploy" / "oracle" / "deploy.sh").read_text()

    def test_the_deploy_script_uses_the_helper_and_reads_the_key_from_the_environments_settings(self):
        self.assertIn('site-block.sh', self.script)
        self.assertIn('site_block "$HOST" "$API_ALIAS" "$TARGET"', self.script)
        self.assertIn('DEV_API_KEY', self.script)

    def test_a_locked_site_file_is_readable_only_by_its_owner(self):
        self.assertRegex(self.script, r'if \[ -n "\$DEV_API_KEY" \]; then chmod 600 "\$SITE.tmp"; else chmod 644 "\$SITE.tmp"; fi')

    def test_a_bad_caddy_reload_puts_the_previous_site_back(self):
        # One Caddy serves dev and prod: a rejected config must not stay on disk for the next restart.
        self.assertIn('.prev', self.script)

    def test_a_dev_deploy_without_a_key_fails_loudly_after_the_api_is_up(self):
        self.assertRegex(self.script, r'DEV_API_KEY is not set')

    def test_the_script_and_helper_parse(self):
        for f in ("deploy.sh", "site-block.sh"):
            self.assertEqual(subprocess.run(["bash", "-n", str(ROOT / "deploy" / "oracle" / f)], capture_output=True).returncode, 0, f)


if __name__ == "__main__":
    unittest.main()


class ExactHealthPathTests(unittest.TestCase):
    """Caddy cleans and case-folds a path before a plain `path` match, so /x/../health and /HEALTH
    were treated as the open health check. The exemption is now an exact match on the path."""

    def test_the_open_paths_are_matched_exactly_not_by_the_cleaned_path(self):
        out = block("dev", KEY).stdout
        self.assertIn("not path_regexp ^/(health|ready)$", out)
        self.assertNotIn("not path /health /ready", out)
