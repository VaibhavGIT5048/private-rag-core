"""The monitoring agent and the alerts, as files that can be checked.

- The agent runs beside the apps on the VM, reports to the Datadog site named in the compose file (US5: us5.datadoghq.com), publishes no
  port, and reads Docker only through a read-only socket proxy (a raw docker.sock mount is
  root on the host).
- The alerts live in the repository (deploy/datadog/monitors.json), so they are reviewed,
  versioned and re-applied the same way every time. Every metric an alert reads is one the
  code really sends.
"""

import json
import os
import re
import subprocess
import unittest
from pathlib import Path
from unittest.mock import patch

import yaml

ROOT = Path(__file__).resolve().parent.parent
ORACLE = ROOT / "deploy" / "oracle"
MONITORS = ROOT / "deploy" / "datadog" / "monitors.json"


def compose():
    return yaml.safe_load((ORACLE / "compose.monitoring.yml").read_text())


class AgentComposeTest(unittest.TestCase):
    def test_nothing_is_published_to_the_internet(self):
        for name, service in compose()["services"].items():
            self.assertNotIn("ports", service, name)

    def test_the_agent_reports_to_the_us5_site_the_account_is_on_with_a_key_read_from_the_vm_not_the_repository(self):
        agent = compose()["services"]["datadog"]
        env = agent["environment"]
        self.assertEqual(env["DD_SITE"], "us5.datadoghq.com")
        self.assertNotIn("DD_API_KEY", env)                          # never a literal in this file
        self.assertIn("/opt/citely/datadog.env", json.dumps(agent["env_file"]))

    def test_the_agent_never_mounts_the_docker_socket(self):
        agent = compose()["services"]["datadog"]
        self.assertNotIn("docker.sock", json.dumps(agent.get("volumes", [])))
        self.assertEqual(agent["environment"]["DOCKER_HOST"], "tcp://docker-proxy:2375")

    def test_the_socket_proxy_is_read_only_and_allows_only_what_the_agent_reads(self):
        proxy = compose()["services"]["docker-proxy"]
        self.assertEqual([v for v in proxy["volumes"] if "docker.sock" in v], ["/var/run/docker.sock:/var/run/docker.sock:ro"])
        allowed = {k for k, v in proxy["environment"].items() if str(v) == "1"}
        self.assertEqual(allowed, {"CONTAINERS", "EVENTS", "INFO", "PING", "VERSION"})
        self.assertEqual(str(proxy["environment"]["POST"]), "0")      # no write call, whatever else is on

    def test_the_proxy_is_reachable_only_from_the_agent(self):
        services, networks = compose()["services"], compose()["networks"]
        self.assertEqual(services["docker-proxy"]["networks"], ["monitoring"])
        self.assertTrue(networks["monitoring"].get("internal"))

    def test_only_metrics_are_collected_not_logs_traces_or_processes(self):
        env = compose()["services"]["datadog"]["environment"]
        for flag in ("DD_LOGS_ENABLED", "DD_APM_ENABLED", "DD_PROCESS_AGENT_ENABLED"):
            self.assertEqual(str(env[flag]).lower(), "false", flag)
        self.assertEqual(str(env["DD_DOGSTATSD_NON_LOCAL_TRAFFIC"]).lower(), "true")

    def test_the_agent_is_pinned_and_capped_and_the_apps_can_reach_it_by_name(self):
        agent = compose()["services"]["datadog"]
        self.assertRegex(agent["image"], r":\d+\.\d+\.\d+$")
        self.assertIn("mem_limit", agent)
        self.assertEqual(agent["networks"]["metrics"]["aliases"], ["datadog-agent"])

    def test_each_environment_sends_its_metrics_to_that_agent_tagged_with_its_name(self):
        for env in ("dev", "prod"):
            lines = dict(l.split("=", 1) for l in (ORACLE / "settings" / f"{env}.env").read_text().splitlines()
                         if l and not l.startswith("#"))
            self.assertEqual(lines["STATSD_HOST"], "datadog-agent")
            self.assertEqual(lines["CITELY_ENV"], env)


class MonitoringScriptTest(unittest.TestCase):
    script = ORACLE / "monitoring.sh"

    def run_script(self, *args, key_file="/nonexistent/datadog.env"):
        return subprocess.run(["bash", str(self.script), *args], capture_output=True, text=True,
                              env={"PATH": "/usr/bin:/bin", "DATADOG_ENV_FILE": key_file})

    def test_it_parses(self):
        self.assertEqual(subprocess.run(["bash", "-n", str(self.script)]).returncode, 0)

    def test_it_refuses_without_the_key_file_and_says_what_to_create(self):
        r = self.run_script("up")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("DD_API_KEY", r.stderr)

    def test_it_refuses_a_key_file_other_users_can_read(self):
        import os
        import tempfile
        with tempfile.NamedTemporaryFile("w", suffix=".env", delete=False) as f:
            f.write("DD_API_KEY=abc\n")
        os.chmod(f.name, 0o644)
        self.addCleanup(os.unlink, f.name)
        r = self.run_script("up", key_file=f.name)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("600", r.stderr)


class MonitorsFileTest(unittest.TestCase):
    def monitors(self):
        return json.loads(MONITORS.read_text())["monitors"]

    def test_every_alert_has_what_datadog_needs_and_a_way_to_notify(self):
        for m in self.monitors():
            with self.subTest(m["name"]):
                self.assertTrue(m["name"].startswith("[citely] "))
                self.assertIn(m["type"], ("metric alert", "query alert"))
                self.assertTrue(m["query"].strip())
                self.assertIn("{{notify}}", m["message"])            # filled from CITELY_ALERT_HANDLE when applied
                self.assertIn("critical", m["options"]["thresholds"])

    def test_the_planned_alerts_are_all_there(self):
        names = " ".join(m["name"] for m in self.monitors()).lower()
        for topic in ("5xx", "latency", "413", "429", "locked", "budget", "email", "limits store", "disk", "not reporting"):
            self.assertIn(topic, names, topic)

    def test_every_alert_reads_a_metric_the_code_sends_or_the_agent_provides(self):
        code = "".join(p.read_text() for p in (ROOT / "APP").rglob("*.py"))
        sent = set(re.findall(r'metrics\.(?:incr|gauge|timing)\(\s*"([a-z_.]+)"', code))
        self.assertGreaterEqual(len(sent), 6)
        agent_provided = ("system.", "docker.", "datadog.")
        for m in self.monitors():
            for metric in re.findall(r"\b((?:citely|system|docker|datadog)\.[a-z0-9_.]+)", m["query"]):
                if metric.startswith("citely."):
                    base = metric[len("citely."):]
                    self.assertTrue(any(base == s or base.startswith(s + ".") for s in sent), f"{m['name']}: {metric}")
                else:
                    self.assertTrue(metric.startswith(agent_provided), metric)

    def test_every_alert_is_scoped_to_the_production_environment_or_names_its_scope(self):
        for m in self.monitors():
            self.assertTrue(any(scope in m["query"] for scope in ("env:prod", "host:citely-oracle-vm", "project:citely")), m["name"])

    def test_no_alert_groups_or_filters_by_anything_personal(self):
        for m in self.monitors():
            tag_keys = set(re.findall(r"[{,]\s*!?([a-z_]+):", m["query"])) | set(re.findall(r"by \{([a-z_,]+)\}", m["query"]))
            self.assertLessEqual(tag_keys, {"env", "status_class", "status", "name", "host", "device", "project", "route", "kind"}, m["name"])
        text = MONITORS.read_text().lower()
        for word in ("email address", "token="):
            self.assertNotIn(word, text)


class ApplyScriptTest(unittest.TestCase):
    def setUp(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("datadog_monitors", ROOT / "scripts" / "datadog_monitors.py")
        self.mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.mod)

    def test_check_passes_for_the_shipped_file(self):
        self.assertEqual(self.mod.main(["--check"]), 0)

    def test_it_uses_the_api_of_the_site_the_agent_reports_to(self):
        with patch.dict("os.environ", {}, clear=False):
            os.environ.pop("DD_SITE", None)
            self.assertEqual(self.mod.api_base(), "https://api.us5.datadoghq.com")
        agent_site = compose()["services"]["datadog"]["environment"]["DD_SITE"]
        self.assertEqual(self.mod.api_base({"DD_SITE": agent_site}), f"https://api.{agent_site}")

    def test_the_site_can_be_set_to_another_datadog_region(self):
        self.assertEqual(self.mod.api_base({"DD_SITE": "datadoghq.eu"}), "https://api.datadoghq.eu")
        self.assertEqual(self.mod.api_base({"DD_SITE": "us5.datadoghq.com"}), "https://api.us5.datadoghq.com")

    def test_a_key_is_never_sent_to_a_host_that_is_not_datadog(self):
        for bad in ("evil.example", "datadoghq.com.evil.example", "evil.example/datadoghq.com", "datadoghq.com@evil.example", "http://datadoghq.com", ""):
            if bad == "":
                continue
            with self.assertRaises(SystemExit, msg=bad):
                self.mod.api_base({"DD_SITE": bad})

    def test_apply_creates_missing_alerts_updates_existing_and_leaves_others_alone(self):
        calls = []

        def fake(method, path, keys, body=None):
            calls.append((method, path, (body or {}).get("name")))
            if method == "GET":
                return [{"id": 7, "name": self.mod.load()[0]["name"]}, {"id": 9, "name": "someone else's monitor"}]
            return {"id": 1}

        env = {"DD_API_KEY": "k", "DD_APP_KEY": "a", "CITELY_ALERT_HANDLE": "@team@example.org"}
        with patch.dict("os.environ", env), patch.object(self.mod, "call", side_effect=fake):
            self.assertEqual(self.mod.main(["--apply"]), 0)
        methods = [c[0] for c in calls]
        self.assertEqual(methods.count("PUT"), 1)
        self.assertEqual(methods.count("POST"), len(self.mod.load()) - 1)
        self.assertNotIn(("DELETE", "/api/v1/monitor/9", None), calls)
        self.assertNotIn("someone else's monitor", [c[2] for c in calls])

    def test_apply_refuses_without_keys_or_a_notification_handle(self):
        with patch.dict("os.environ", {}, clear=True):
            self.assertNotEqual(self.mod.main(["--apply"]), 0)


if __name__ == "__main__":
    unittest.main()
