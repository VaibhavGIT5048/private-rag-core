"""Cloudflare in front of Caddy: browser -> Cloudflare -> Caddy (on the VM) -> API.

Caddy takes the visitor's address from CF-Connecting-IP only when the connection really comes from one of
Cloudflare's ranges, hands the API ONE address in X-Forwarded-For (the API trusts that header only from
Caddy's own network), and, once an environment is switched to Cloudflare (CF=on in deploy.sh), refuses any
connection that did not come through Cloudflare. Until then nothing changes for direct traffic.
"""
import ipaddress
import os
import re
import socket
import subprocess
import tempfile
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ORACLE = ROOT / "deploy" / "oracle"
HELPER = ORACLE / "site-block.sh"
IPS = ORACLE / "cloudflare-ips.txt"
KEY = "k3Y9" + "aB" * 14
needs_docker = unittest.skipUnless(os.getenv("CITELY_TEST_DOCKER"), "set CITELY_TEST_DOCKER=1 (needs Docker) to run the Caddy behaviour tests")


def listed(path: Path = IPS) -> list[str]:
    return [line.strip() for line in path.read_text().splitlines() if line.strip() and not line.startswith("#")]


def bash(script: str, *args: str, ips: Path | None = None) -> subprocess.CompletedProcess:
    env = {**os.environ, **({"CF_IPS_FILE": str(ips)} if ips else {})}
    return subprocess.run(["bash", "-c", f'source "{HELPER}"; {script}', "x", *args], capture_output=True, text=True, env=env)


def block(target: str = "prod", key: str = "", cf: str = "", host: str = "api.citelyapp.tech", ips: Path | None = None):
    return bash('site_block "$1" "$2" "$3" "$4" "$5"', host, f"api-{target}", target, key, cf, ips=ips)


class RangesFileTests(unittest.TestCase):
    def test_every_line_is_a_network_and_none_is_broad_enough_to_let_anyone_claim_to_be_cloudflare(self):
        nets = [ipaddress.ip_network(line, strict=True) for line in listed()]
        self.assertGreaterEqual(len(nets), 15)
        self.assertIn(ipaddress.ip_network("173.245.48.0/20"), nets)
        self.assertTrue(any(n.version == 6 for n in nets))
        for n in nets:
            self.assertGreaterEqual(n.prefixlen, 12 if n.version == 4 else 29, str(n))


class GlobalConfigTests(unittest.TestCase):
    def rendered(self, ips: Path | None = None) -> str:
        r = bash("caddyfile", ips=ips)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout

    def test_caddy_trusts_the_cloudflare_header_from_exactly_those_ranges(self):
        text = self.rendered()
        line = next(l for l in text.splitlines() if l.strip().startswith("trusted_proxies static"))
        self.assertEqual(line.split()[2:], listed())
        self.assertIn("client_ip_headers CF-Connecting-IP", text)
        self.assertNotIn("__CLOUDFLARE_RANGES__", text)

    def test_the_timeouts_and_site_import_are_kept(self):
        text = self.rendered()
        for part in ("read_header 10s", "read_body 5m", "idle 2m", "import /etc/caddy/sites/*.caddy"):
            self.assertIn(part, text)
        self.assertNotRegex(text, re.compile(r"^\s*write\s", re.M))

    def test_a_missing_ranges_file_stops_the_deploy_instead_of_trusting_nothing_or_everything(self):
        r = bash("caddyfile", ips=Path("/nonexistent/ips.txt"))
        self.assertNotEqual(r.returncode, 0)
        self.assertEqual(r.stdout, "")

    def test_a_ranges_file_with_something_that_is_not_a_network_is_refused(self):
        with tempfile.TemporaryDirectory() as d:
            bad = Path(d) / "ips.txt"
            bad.write_text("173.245.48.0/20\nnot-a-network; respond 200\n")
            r = bash("caddyfile", ips=bad)
            self.assertNotEqual(r.returncode, 0)
            self.assertEqual(r.stdout, "")


class SiteBlockTests(unittest.TestCase):
    def test_without_cloudflare_the_block_is_exactly_what_it_was(self):
        self.assertEqual(block("prod").stdout, block("prod", cf="").stdout)
        for text in (block("prod").stdout, block("dev", KEY, host="dev-api.citelyapp.tech").stdout):
            self.assertNotIn("remote_ip", text)                           # nothing is refused
            self.assertEqual(text.count("header_up"), 1)                  # only the one address is passed on

    def test_with_cloudflare_only_cloudflare_connections_are_served(self):
        text = block("prod", cf="on").stdout
        self.assertIn("@notcloudflare not remote_ip " + " ".join(listed()), text)
        self.assertIn('respond @notcloudflare "Forbidden" 403', text)
        self.assertLess(text.index("respond @notcloudflare"), text.index("reverse_proxy"))

    def test_with_cloudflare_the_api_gets_one_address_not_a_list_a_visitor_could_extend(self):
        text = block("prod", cf="on").stdout
        self.assertIn("header_up X-Forwarded-For {client_ip}", text)
        self.assertEqual(text.count("X-Forwarded-For"), 1)

    def test_the_dev_lock_and_cloudflare_work_together(self):
        text = block("dev", KEY, cf="on", host="dev-api.citelyapp.tech").stdout
        self.assertIn("respond @locked", text)
        self.assertIn("respond @notcloudflare", text)
        self.assertEqual(text.count(KEY), 1)

    def test_only_off_or_on_is_accepted(self):
        for bad in ("yes", "true", "1", "on; respond 200", "ON"):
            r = block("prod", cf=bad)
            self.assertNotEqual(r.returncode, 0, bad)
            self.assertEqual(r.stdout, "", bad)


class DeployUsesThemTests(unittest.TestCase):
    def setUp(self):
        self.script = (ORACLE / "deploy.sh").read_text()

    def test_the_global_config_is_rendered_not_copied_as_is(self):
        self.assertIn('caddyfile > "$CADDY_CONF/Caddyfile', self.script)
        self.assertNotRegex(self.script, r'install -m 644 "\$HERE/Caddyfile"')

    def test_both_environments_are_behind_cloudflare(self):
        """Dev went first (9 November 2026); prod followed on 10 November, once its website carried the policy that
        names Cloudflare and its API record was proxied. Caddy then refuses any connection to either API that did
        not come through Cloudflare."""
        dev = re.search(r"^\s*dev\)\s.*$", self.script, re.M).group(0)
        prod = re.search(r"^\s*prod\)\s.*$", self.script, re.M).group(0)
        self.assertIn("CF=on", dev)
        self.assertIn("CF=on", prod)

    def test_the_switch_reaches_the_site_block(self):
        self.assertRegex(self.script, r'site_block "\$HOST" "\$API_ALIAS" "\$TARGET" "\$DEV_API_KEY" "\$CF"')


@needs_docker
class RealCaddyTests(unittest.TestCase):
    """The rendered config in a real Caddy. The test's own address is the peer Caddy sees, so the ranges file
    decides whether that peer counts as Cloudflare: everything (0.0.0.0/0) or nothing (192.0.2.0/24)."""

    PEER = {"all": "0.0.0.0/0\n::/0\n", "none": "192.0.2.0/24\n"}

    def serve(self, cf: str, peer: str):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        root = Path(d.name)
        (root / "sites").mkdir()
        ips = root / "ips.txt"
        ips.write_text(self.PEER[peer])
        main = bash("caddyfile", ips=ips).stdout.replace("{\n", "{\n\tauto_https off\n\tadmin off\n", 1)
        (root / "Caddyfile").write_text(main)
        (root / "sites" / "api.caddy").write_text(block("prod", cf=cf, host="http://:8080", ips=ips).stdout)
        # Stands in for the API: answers with the X-Forwarded-For it received.
        (root / "sites" / "upstream.caddy").write_text('http://:8000 {\n\trespond "{http.request.header.X-Forwarded-For}"\n}\n')
        name = f"citely-caddy-test-{os.getpid()}-{cf or 'off'}-{peer}"
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        subprocess.run(["docker", "run", "-d", "--rm", "--name", name, "--add-host", "api-prod:127.0.0.1", "-p", f"127.0.0.1:{port}:8080",
                        "-v", f"{root}:/etc/caddy:ro", "caddy:2"], check=True, capture_output=True)
        self.addCleanup(lambda: subprocess.run(["docker", "stop", name], capture_output=True))
        for _ in range(40):
            try:
                urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{port}/"), timeout=1)
                break
            except urllib.error.HTTPError:
                break
            except Exception:
                time.sleep(0.25)
        else:
            self.fail(subprocess.run(["docker", "logs", name], capture_output=True, text=True).stderr[-800:])
        return port

    @staticmethod
    def get(port: int, headers: dict):
        try:
            with urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{port}/x", headers=headers), timeout=5) as r:
                return r.status, r.read().decode()
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode()

    def test_a_cloudflare_connection_is_known_by_the_address_cloudflare_reports_and_a_forged_list_is_dropped(self):
        port = self.serve("on", "all")
        status, body = self.get(port, {"CF-Connecting-IP": "198.51.100.7", "X-Forwarded-For": "6.6.6.6, 7.7.7.7"})
        self.assertEqual((status, body), (200, "198.51.100.7"))

    def test_a_connection_that_did_not_come_through_cloudflare_is_refused_whatever_it_claims(self):
        port = self.serve("on", "none")
        self.assertEqual(self.get(port, {"CF-Connecting-IP": "198.51.100.7"})[0], 403)
        self.assertEqual(self.get(port, {})[0], 403)

    def test_before_the_switch_a_forged_cloudflare_header_changes_nothing(self):
        port = self.serve("", "none")
        status, body = self.get(port, {"CF-Connecting-IP": "198.51.100.7", "X-Forwarded-For": "6.6.6.6"})
        self.assertEqual(status, 200)
        ipaddress.ip_address(body)                                       # one real address: the connection's own
        self.assertNotIn(body, ("198.51.100.7", "6.6.6.6"))

    def test_cloudflare_without_its_header_falls_back_to_the_connection(self):
        port = self.serve("on", "all")
        status, body = self.get(port, {})
        self.assertEqual(status, 200)
        ipaddress.ip_address(body)

    def test_a_cloudflare_peer_with_the_switch_off_still_reports_one_address(self):
        port = self.serve("", "all")                   # a Cloudflare peer, but this host is not switched to Cloudflare yet
        status, body = self.get(port, {"X-Forwarded-For": "6.6.6.6"})
        self.assertEqual(status, 200)
        self.assertNotIn("6.6.6.6", body)
        self.assertEqual(body.count(","), 0)


if __name__ == "__main__":
    unittest.main()


class ReviewFixTests(unittest.TestCase):
    """Found by the independent review of 741cf84."""

    def bad_ranges(self, line: str) -> subprocess.CompletedProcess:
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "ips.txt"
            f.write_text(line + "\n")
            return bash("caddyfile", ips=f)

    def test_a_range_that_is_not_a_real_network_is_refused_before_it_reaches_caddy(self):
        for bad in ("999.1.1.1/20", "1.2.3.4/99", ":::/0", "2400:cb00::/200", "1.2.3/24"):
            r = self.bad_ranges(bad)
            self.assertNotEqual(r.returncode, 0, bad)
            self.assertEqual(r.stdout, "", bad)

    def test_the_api_always_gets_the_visitors_address_not_only_behind_cloudflare(self):
        for cf in ("", "on"):
            self.assertIn("header_up X-Forwarded-For {client_ip}", block("prod", cf=cf).stdout, repr(cf))


class ReviewFixDeployTests(unittest.TestCase):
    def setUp(self):
        self.script = (ORACLE / "deploy.sh").read_text()

    def test_the_caddyfile_is_checked_before_anything_changes(self):
        self.assertLess(self.script.index("caddyfile >/dev/null"), self.script.index('echo "Pulling $IMAGE"'))
        self.assertLess(self.script.index("caddyfile >/dev/null"), self.script.index("compose up -d"))

    def test_a_refused_reload_puts_the_old_caddyfile_back_too_not_only_the_site_block(self):
        self.assertIn('"$CADDY_CONF/Caddyfile.prev"', self.script)
        restore = self.script.split("restore_edge() {", 1)[1].split("\n}\n", 1)[0]
        self.assertIn("Caddyfile.prev", restore)                    # the old Caddyfile and the old site block, together
        self.assertIn("$SITE.prev", restore)
        refused = self.script[self.script.index("Caddy refused the site block") - 60:self.script.index("Caddy refused the site block")]
        self.assertIn("rollback_and_fail", refused)                 # which restores them (restore_edge) first


class SwitchValuesTests(unittest.TestCase):
    """deploy.sh sets CF=off or CF=on for each environment and passes it to site_block. Both must be accepted; a
    refused value stops the deploy after the new API is already running (found when dev's deploy failed)."""

    def test_off_gives_exactly_the_block_without_cloudflare(self):
        self.assertEqual(block("dev", KEY, host="dev-api.citelyapp.tech", cf="off").stdout,
                         block("dev", KEY, host="dev-api.citelyapp.tech", cf="").stdout)

    def test_every_value_deploy_sh_sets_is_accepted(self):
        script = (ORACLE / "deploy.sh").read_text()
        values = set(re.findall(r"\bCF=(\w+)", script))
        self.assertTrue(values and values <= {"off", "on"}, values)
        for value in values:
            self.assertEqual(block("prod", cf=value).returncode, 0, value)
