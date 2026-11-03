"""The edge (Caddy) and the deploy enforce the outer layer of the request limits.

Caddy caps every body before it reaches the single API worker (uploads get their
own, larger cap), and drops connections that send their headers too slowly. The
API trusts X-Forwarded-For only from the Caddy network, which the deploy reads
from Docker on every run rather than guessing.
"""

import re
import subprocess
import unittest
from pathlib import Path

import yaml

ORACLE = Path(__file__).resolve().parent.parent / "deploy" / "oracle"
HELPER = ORACLE / "site-block.sh"


def block(target: str, key: str = "", host: str = "api.citelyapp.tech") -> str:
    r = subprocess.run(["bash", "-c", f'source "{HELPER}"; site_block "$1" "$2" "$3" "$4"', "x", host, f"api-{target}", target, key],
                       capture_output=True, text=True, check=True)
    return r.stdout


class CaddyBodyCapTests(unittest.TestCase):
    def test_every_site_caps_bodies_with_a_larger_cap_only_for_uploads(self):
        for target in ("dev", "prod"):
            out = block(target)
            with self.subTest(target):
                self.assertIn("@upload path /ingest/async /admin/samples", out)
                self.assertRegex(out, r"request_body @upload \{\s*max_size 60MiB\s*\}")
                self.assertIn("@other not path /ingest/async /admin/samples", out)
                self.assertRegex(out, r"request_body @other \{\s*max_size 4MiB\s*\}")
                self.assertLess(out.index("request_body"), out.index("reverse_proxy"))

    def test_the_caddy_upload_cap_is_above_the_apps_own(self):
        import APP.main as main_module
        self.assertGreater(60 * 1024 * 1024, main_module.MAX_UPLOAD_BYTES)
        self.assertGreater(4 * 1024 * 1024, main_module.request_guard_caps("PUT", "/state/x"))


class CaddyTimeoutTests(unittest.TestCase):
    def test_slow_headers_and_idle_connections_are_dropped(self):
        caddyfile = (ORACLE / "Caddyfile").read_text()
        self.assertRegex(caddyfile, re.compile(r"servers \{.*?timeouts \{", re.S))
        self.assertRegex(caddyfile, r"read_header 10s")
        self.assertRegex(caddyfile, r"idle 2m")
        self.assertNotRegex(caddyfile, re.compile(r"^\s*write\s", re.M))          # streamed answers must never be cut off


class TrustedProxyTests(unittest.TestCase):
    def setUp(self):
        self.compose = yaml.safe_load((ORACLE / "compose.app.yml").read_text())
        self.script = (ORACLE / "deploy.sh").read_text()

    def test_the_api_trusts_forwarded_headers_only_from_the_edge_network(self):
        env = self.compose["services"]["api"]["environment"]
        self.assertEqual(env["FORWARDED_ALLOW_IPS"], "${EDGE_SUBNET:?}")

    def test_the_deploy_reads_the_subnet_of_this_environments_own_network_after_creating_it(self):
        create = self.script.index("docker network create")
        read = self.script.index("EDGE_SUBNET=")
        start = self.script.index("start() {")
        self.assertLess(create, read)
        self.assertLess(read, start)
        self.assertIn("export EDGE_SUBNET EDGE_NETWORK", self.script)
        self.assertIn('docker network inspect "$EDGE_NETWORK"', self.script[read - 200:read + 300])
        self.assertIn('EDGE_NETWORK="citely-edge-$TARGET"', self.script)

    def test_the_deploy_refuses_a_subnet_that_is_not_a_private_ipv4_range(self):
        line = next(l for l in self.script.splitlines() if "EDGE_SUBNET" in l and "=~" in l)
        pattern = re.search(r"=~ (\S+) \]\]", line).group(1)
        check = lambda value: subprocess.run(["bash", "-c", f'[[ "$1" =~ {pattern} ]]', "x", value]).returncode == 0
        self.assertTrue(check("172.18.0.0/16"))
        self.assertTrue(check("10.0.3.0/24"))
        for bad in ("", "*", "0.0.0.0/0", "172.18.0.0/16 0.0.0.0/0", "8.8.8.0/24", "172.18.0.0"):
            self.assertFalse(check(bad), bad)


if __name__ == "__main__":
    unittest.main()
