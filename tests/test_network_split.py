"""Who can reach whom on the VM's Docker networks.

The API trusts X-Forwarded-For only from the network it shares with Caddy. When dev, prod and the
metrics agent all shared that network, any of them could send a made-up address to the prod API and
get a fresh rate-limit allowance. Now each environment has a network of its own with only Caddy and
that environment's API on it, and metrics travel on a separate network that carries no trust.
"""

import unittest
from pathlib import Path

import yaml

ORACLE = Path(__file__).resolve().parent.parent / "deploy" / "oracle"


def load(name):
    return yaml.safe_load((ORACLE / name).read_text())


class NetworkSplitTest(unittest.TestCase):
    def setUp(self):
        self.app, self.edge, self.monitoring = load("compose.app.yml"), load("compose.edge.yml"), load("compose.monitoring.yml")

    def test_the_api_joins_its_own_environments_edge_network_not_a_shared_one(self):
        self.assertEqual(self.app["networks"]["edge"]["name"], "${EDGE_NETWORK:?}")
        self.assertEqual(self.app["services"]["api"]["networks"]["edge"]["aliases"], ["${API_ALIAS:?}"])

    def test_caddy_joins_both_environments_networks(self):
        names = {n["name"] for key, n in self.edge["networks"].items()}
        self.assertTrue({"citely-edge-dev", "citely-edge-prod"} <= names)
        self.assertTrue({"edge_dev", "edge_prod"} <= set(self.edge["services"]["caddy"]["networks"]))

    def test_the_old_shared_network_stays_only_so_a_half_migrated_vm_keeps_serving(self):
        self.assertIn("citely-edge", {n["name"] for n in self.edge["networks"].values()})
        text = (ORACLE / "compose.edge.yml").read_text()
        self.assertIn("legacy", text.lower())                       # the reason is written next to it

    def test_nothing_but_caddy_and_one_api_shares_an_environments_edge_network(self):
        for service_file in (self.app, self.monitoring):
            for name, service in service_file["services"].items():
                nets = service.get("networks", {})
                nets = set(nets if isinstance(nets, list) else nets)
                self.assertFalse({"edge_dev", "edge_prod"} & nets, name)
        self.assertNotIn("edge", self.monitoring["services"]["datadog"]["networks"])

    def test_the_agent_and_the_apis_meet_on_a_network_that_carries_no_trust(self):
        self.assertEqual(self.app["networks"]["metrics"]["name"], "citely-metrics")
        self.assertIn("metrics", self.app["services"]["api"]["networks"])
        agent = self.monitoring["services"]["datadog"]["networks"]
        self.assertEqual(agent["metrics"]["aliases"], ["datadog-agent"])
        self.assertEqual(self.monitoring["networks"]["metrics"]["name"], "citely-metrics")

    def test_the_deploy_creates_every_network_before_compose_needs_it(self):
        script = (ORACLE / "deploy.sh").read_text()
        for network in ("citely-edge-dev", "citely-edge-prod", "citely-metrics", "citely-edge"):
            self.assertIn(network, script, network)
        self.assertLess(script.index("docker network create"), script.index("start() {"))
        monitoring = (ORACLE / "monitoring.sh").read_text()
        self.assertIn("citely-metrics", monitoring)


if __name__ == "__main__":
    unittest.main()
