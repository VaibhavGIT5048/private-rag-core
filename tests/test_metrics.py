"""Metrics leave the app as StatsD packets (UDP, fire and forget) for the monitoring agent.

Nothing in a packet identifies a person or a document: names and tags are fixed words, route
templates (never the real path, which holds ids), status classes and counts.
"""

import socket
import unittest
import uuid
from unittest.mock import patch

import APP.main as main_module
from APP.ops import metrics
from tests.test_review_signin import Base


class Listener:
    """A local UDP socket standing in for the agent."""

    def __init__(self, test):
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind(("127.0.0.1", 0))
        self.sock.settimeout(1.0)
        test.addCleanup(self.sock.close)
        self.port = self.sock.getsockname()[1]

    def packets(self):
        found = []
        try:
            while True:
                found.append(self.sock.recv(4096).decode())
                self.sock.settimeout(0.05)
        except socket.timeout:
            pass
        return found


class EmitterTest(unittest.TestCase):
    def setUp(self):
        self.listener = Listener(self)
        metrics.reset()
        env = {"STATSD_HOST": "127.0.0.1", "STATSD_PORT": str(self.listener.port), "CITELY_ENV": "test"}
        p = patch.dict("os.environ", env)
        p.start()
        self.addCleanup(p.stop)
        self.addCleanup(metrics.reset)

    def test_a_counter_is_a_statsd_line_with_its_tags(self):
        metrics.incr("api.requests", route="/me", status_class="2xx")
        self.assertEqual(self.listener.packets(), ["citely.api.requests:1|c|#env:test,route:/me,status_class:2xx"])

    def test_a_timing_and_a_gauge(self):
        metrics.timing("api.request_ms", 12.5, route="/me")
        metrics.gauge("dependency.up", 1, name="qdrant")
        self.assertEqual(self.listener.packets(), ["citely.api.request_ms:12.5|ms|#env:test,route:/me",
                                                   "citely.dependency.up:1|g|#env:test,name:qdrant"])

    def test_tag_values_cannot_carry_anything_but_plain_characters(self):
        metrics.incr("x", route="/a b,c|d#e:f@g.org\n")
        [packet] = self.listener.packets()
        self.assertNotIn("@", packet)
        self.assertEqual(packet.count("|"), 2)                  # type and tags only: nothing smuggled in
        self.assertEqual(packet.count("\n"), 0)

    def test_nothing_is_sent_when_no_agent_is_configured(self):
        with patch.dict("os.environ", {"STATSD_HOST": ""}):
            metrics.reset()
            metrics.incr("api.requests")
        self.assertEqual(self.listener.packets(), [])

    def test_an_unreachable_agent_never_breaks_the_caller_and_resolves_once(self):
        with patch.dict("os.environ", {"STATSD_HOST": "no-such-agent.invalid"}), \
                patch("socket.getaddrinfo", side_effect=socket.gaierror("nope")) as lookup:
            metrics.reset()
            for _ in range(5):
                metrics.incr("api.requests")                    # no exception
        self.assertEqual(lookup.call_count, 1)                   # not a blocking lookup per request


class RequestMetricsTest(Base):
    def setUp(self):
        super().setUp()
        self.sent = []
        p = patch.object(metrics, "_send", side_effect=lambda line: self.sent.append(line))
        p.start()
        self.addCleanup(p.stop)

    def requests(self):
        return [s for s in self.sent if s.startswith("api.requests:")]

    def test_a_request_is_counted_under_its_route_template_not_its_real_path(self):
        user = self.member()
        self.client.get(f"/documents/{uuid.uuid4()}/history", headers=self.headers(user))
        [line] = self.requests()
        self.assertIn("route:/documents/document_id/history", line)      # the template's name, never the id
        self.assertNotRegex(line, r"[0-9a-f]{8}-[0-9a-f]{4}")

    def test_an_unknown_path_is_one_bucket_not_one_series_per_probe(self):
        for path in ("/wp-admin/a", "/.env", "/x/y/z"):
            self.client.get(path)
        self.assertEqual({line.split("route:")[1].split(",")[0] for line in self.requests()}, {"unmatched"})

    def test_refused_requests_are_counted_by_status(self):
        self.client.post("/auth/login", content=b"x" * (1024 * 1024 + 1), headers={"Content-Type": "application/json"})
        refused = [s for s in self.sent if s.startswith("api.refused:")]
        self.assertEqual(len(refused), 1)
        self.assertIn("status:413", refused[0])

    def test_a_timing_is_sent_for_each_request(self):
        self.client.get("/health")
        self.assertTrue([s for s in self.sent if s.startswith("api.request_ms:")])

    def test_the_metric_line_holds_no_email_ip_or_token(self):
        user = self.member()
        self.client.get("/me", headers=self.headers(user))
        for line in self.sent:
            for secret in ("judge", "example.org", "testclient", "Bearer", "eyJ"):
                self.assertNotIn(secret, line)


class EventMetricsTest(Base):
    def setUp(self):
        super().setUp()
        self.sent = []
        p = patch.object(metrics, "_send", side_effect=lambda line: self.sent.append(line))
        p.start()
        self.addCleanup(p.stop)

    def names(self):
        return {s.split(":")[0] for s in self.sent}

    def test_a_failed_email_is_counted_by_kind(self):
        from unittest.mock import Mock
        from APP.auth import email as mail
        poller = Mock()
        poller.result.side_effect = RuntimeError("provider refused")
        with patch("APP.ops.activity.record"):
            mail._confirm_in_background(poller, "someone@example.org", "signup-code").join(5)
        failed = [s for s in self.sent if s.startswith("email.failed:")]
        self.assertEqual(len(failed), 1)
        self.assertIn("kind:signup-code", failed[0])
        self.assertNotIn("someone", failed[0])

    def test_a_dependency_probe_reports_its_state_as_a_gauge(self):
        from APP.ops.health import DependencyMonitor
        monitor = DependencyMonitor(5, probes={"qdrant": lambda s: True, "limits_store": lambda s: False})
        monitor.check_once(object())
        gauges = sorted(s for s in self.sent if s.startswith("dependency.up:"))
        self.assertEqual(len(gauges), 2)
        self.assertTrue(any("1|g" in g and "name:qdrant" in g for g in gauges))
        self.assertTrue(any("0|g" in g and "name:limits_store" in g for g in gauges))

    def test_the_limits_store_is_a_readiness_dependency(self):
        from APP.ops import health
        self.assertIn("limits_store", health._PROBES)

    def test_a_down_limits_store_makes_the_service_not_ready(self):
        from APP.ops import health
        from APP.ops.health import DependencyMonitor
        monitor = DependencyMonitor(5, probes={"qdrant": lambda s: True, "limits_store": lambda s: False})
        monitor.check_once(object())
        self.assertEqual(monitor.snapshot()["readiness"], "degraded")

    def test_the_budget_warning_is_counted(self):
        from APP.accounts import usage
        from APP import db
        usage.save_settings({"enabled": True, "uploads": 50, "questions": 50, "period": "total", "daily_uploads": 20,
                             "daily_questions": 20, "max_upload_mb": 10, "max_pages": 200})
        with patch.dict("os.environ", {"QUOTA_ENABLED": "true"}):
            users = [self.member(f"u{n}@example.org") for n in range(2)]
            for n in range(16):
                usage.reserve(users[n // 8], usage.QUESTION)
        self.assertTrue([s for s in self.sent if s.startswith("budget.warning:") and "kind:question" in s])


if __name__ == "__main__":
    unittest.main()


class LimitsStoreHealthTest(unittest.TestCase):
    def test_a_memory_store_is_healthy(self):
        from APP.ops import throttle
        self.assertTrue(throttle.healthy())

    def test_an_unreachable_redis_is_reported_unhealthy_not_hidden(self):
        from limits.storage import storage_from_string
        from APP.ops import throttle
        with patch.object(throttle, "_storage", storage_from_string("redis://127.0.0.1:1")):
            self.assertFalse(throttle.healthy())
