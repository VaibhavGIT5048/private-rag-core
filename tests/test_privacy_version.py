"""The privacy policy version the browser shows, the one the API asks users to accept, and the one each
deployed environment is configured with must be the same string, or users are re-prompted wrongly or never."""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


class PrivacyVersionTests(unittest.TestCase):
    def versions(self):
        front = re.search(r'privacyVersion:\s*"([^"]+)"', (ROOT / "Citely-Modernist-Next-Final/lib/config.ts").read_text()).group(1)
        backend = re.search(r'PRIVACY_POLICY_VERSION",\s*"([^"]+)"', (ROOT / "APP/auth/service.py").read_text()).group(1)
        envs = {e: re.search(r"^PRIVACY_POLICY_VERSION=(.+)$", (ROOT / f"deploy/oracle/settings/{e}.env").read_text(), re.M).group(1) for e in ("dev", "prod")}
        return front, backend, envs

    def test_all_four_places_agree(self):
        front, backend, envs = self.versions()
        self.assertEqual({front, backend, *envs.values()}, {front}, (front, backend, envs))

    def test_the_version_is_the_one_that_goes_with_this_text(self):
        self.assertEqual(self.versions()[0], "1.4")


class PolicyNamesEveryParserVendor(unittest.TestCase):
    """Uploads are sent whole to paid parser vendors (APP/parsers). The policy must name each one,
    so a new vendor cannot be added without the promise being updated (and the version bumped)."""

    # parser `name` in APP/parsers/adapters.py -> how the policy must name its vendor (None: runs on our server)
    VENDORS = {
        "local-pdf": None, "local-text": None, "local-csv": None,
        "azure-document-intelligence": "Azure AI Document Intelligence",
        "mistral-ocr": "Mistral",
    }

    def parser_names(self):
        return re.findall(r'^\s+name = "([^"]+)"', (ROOT / "APP/parsers/adapters.py").read_text(), re.M)

    def test_every_parser_has_a_known_vendor_entry(self):
        unknown = [n for n in self.parser_names() if n not in self.VENDORS]
        self.assertEqual(unknown, [], "a new parser: name its vendor in the policy and add it to VENDORS here")

    def test_every_remote_vendor_is_named_in_the_policy(self):
        policy = (ROOT / "Citely-Modernist-Next-Final/lib/privacyPolicy.ts").read_text()
        for name in self.parser_names():
            vendor = self.VENDORS.get(name)
            if vendor:
                self.assertIn(vendor, policy, f"{name} receives uploads but the policy never names {vendor}")


if __name__ == "__main__":
    unittest.main()
