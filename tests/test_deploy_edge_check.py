"""deploy.sh's final health check, for a host that is behind Cloudflare (CF=on).

Caddy refuses a direct connection when CF=on, so the check must reach the host THROUGH Cloudflare. For a while after a record
is proxied, the VM's own resolver (Oracle's, which cannot be flushed) can still hold the old direct address, and the check would
be refused and the deploy rolled back. So with CF=on the check asks Cloudflare's DNS (over HTTPS) for the address and connects
to that. With CF=off, or if the lookup gives nothing usable, nothing changes."""
import re
import subprocess
import unittest
from pathlib import Path

SCRIPT = (Path(__file__).resolve().parent.parent / "deploy" / "oracle" / "deploy.sh").read_text()


def function_text(name: str) -> str:
    match = re.search(rf"^{name}\(\) \{{\n.*?^\}}\n", SCRIPT, re.M | re.S)
    assert match, f"{name} is not in deploy.sh"
    return match.group(0)


def run(cf: str, curl_body: str) -> subprocess.CompletedProcess:
    """edge_resolve under the same strictness as deploy.sh, with curl replaced by a stand-in."""
    script = f"""set -euo pipefail
HOST=dev-api.example.test; CF={cf}
edge_args=()
curl() {{ echo "curl $*" >> "$CALLS"; {curl_body}; }}
{function_text("edge_resolve")}
edge_resolve
printf 'ARG:%s\\n' "${{edge_args[@]+"${{edge_args[@]}}"}}"
echo done
"""
    import os, tempfile
    with tempfile.TemporaryDirectory() as d:
        calls = Path(d) / "calls"
        result = subprocess.run(["bash", "-c", script], capture_output=True, text=True, env={**os.environ, "CALLS": str(calls)})
        return result, (calls.read_text() if calls.exists() else None)    # read before the folder is removed


def args_of(result) -> list[str]:
    return [l[4:] for l in result.stdout.splitlines() if l.startswith("ARG:") and l[4:]]


DOH = """echo '{"Status":0,"Answer":[{"type":5,"data":"x.example."},{"type":1,"data":"104.21.96.44"},{"type":1,"data":"172.67.173.1"}]}'"""


class EdgeResolveTests(unittest.TestCase):
    def test_with_cloudflare_on_it_connects_to_the_address_cloudflare_reports(self):
        (result, calls) = run("on", DOH)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(args_of(result), ["--resolve", "dev-api.example.test:443:104.21.96.44"])
        self.assertIn("cloudflare-dns.com/dns-query?name=dev-api.example.test&type=A", calls)

    def test_with_cloudflare_off_nothing_changes_and_nothing_is_asked(self):
        (result, calls) = run("off", DOH)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(args_of(result), [])
        self.assertIsNone(calls, "no lookup may be made when CF=off")

    def test_a_lookup_that_fails_falls_back_to_normal_resolution_without_stopping_the_deploy(self):
        (result, _) = run("on", "return 22")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("done", result.stdout)
        self.assertEqual(args_of(result), [])

    def test_an_answer_that_is_not_json_is_ignored(self):
        (result, _) = run("on", "echo '<html>not dns</html>'")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(args_of(result), [])

    def test_an_answer_that_is_not_an_address_is_never_used(self):
        for bad in ("1.2.3.4;reboot", "evil.example", "999", "1.2.3"):
            (result, _) = run("on", f"""echo '{{"Answer":[{{"type":1,"data":"{bad}"}}]}}'""")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(args_of(result), [], bad)

    def test_a_lookup_that_has_no_answer_section_changes_nothing(self):
        (result, _) = run("on", """echo '{"Status":3}'""")
        self.assertEqual(args_of(result), [])


class PublicCheckUsesItTests(unittest.TestCase):
    def test_both_requests_of_the_final_check_go_through_the_chosen_address(self):
        body = function_text("public_check")
        self.assertIn("edge_resolve", body)
        for url in ('"https://$HOST/health"', '"https://$HOST/ready"'):
            line = next(l for l in body.splitlines() if url in l and "curl" in l)
            self.assertIn("edge_args", line, line)

    def test_the_check_is_defined_before_it_is_used(self):
        self.assertLess(SCRIPT.index("edge_resolve() {"), SCRIPT.index("public_check() {"))


if __name__ == "__main__":
    unittest.main()
