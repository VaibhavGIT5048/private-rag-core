"""The privacy policy version the browser shows, the one the API asks users to accept, and the one each
deployed environment is configured with must be the same string, or users are re-prompted wrongly or never."""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


class PrivacyVersionTests(unittest.TestCase):
    def versions(self):
        front = re.search(r'privacyVersion:\s*"([^"]+)"', (ROOT / "Citely-Modernist-Next-Final/lib/config.ts").read_text()).group(1)
        backend = re.search(r'PRIVACY_POLICY_VERSION",\s*"([^"]+)"', (ROOT / "APP/main.py").read_text()).group(1)
        envs = {e: re.search(r"^PRIVACY_POLICY_VERSION=(.+)$", (ROOT / f"deploy/oracle/settings/{e}.env").read_text(), re.M).group(1) for e in ("dev", "prod")}
        return front, backend, envs

    def test_all_four_places_agree(self):
        front, backend, envs = self.versions()
        self.assertEqual({front, backend, *envs.values()}, {front}, (front, backend, envs))

    def test_the_version_is_the_one_that_goes_with_this_text(self):
        self.assertEqual(self.versions()[0], "1.3")


if __name__ == "__main__":
    unittest.main()
