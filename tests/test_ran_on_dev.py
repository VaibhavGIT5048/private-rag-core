"""Prod takes only the image that ran on dev (deploy-oracle.yml, "Record the image's digest").

The dev deploy marks a tested image with a `<tag>-devok` tag made by `docker buildx imagetools create`, which makes a manifest LIST
that WRAPS the image: the marker's own digest is never the image's digest. Comparing the two (the first version of this check) can
never succeed, and it had never run for prod until the 10 November 2026 promotion, which it stopped. The right question is whether
the marker is, or wraps, the digest about to be deployed. Fail closed: an unreadable marker, or one that wraps something else, stops
the deploy."""
import json
import re
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / ".github" / "scripts" / "ran-on-dev.py"
IMAGE = "sha256:" + "6" * 64          # the image about to be deployed
OTHER = "sha256:" + "a" * 64
MARKER = "sha256:" + "b" * 64         # the marker's own digest (a manifest list)


def check(deploy: str, outer: str, raw: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(SCRIPT), deploy, outer], input=raw, capture_output=True, text=True)


def marker_wrapping(*digests: str) -> str:
    return json.dumps({"mediaType": "application/vnd.docker.distribution.manifest.list.v2+json",
                       "manifests": [{"digest": d, "platform": {"architecture": "arm64", "os": "linux"}} for d in digests]})


class RanOnDevTests(unittest.TestCase):
    def test_a_marker_that_wraps_the_image_is_accepted(self):
        # exactly what the registry held on 10 November: the image's digest is inside the -devok list
        self.assertEqual(check(IMAGE, MARKER, marker_wrapping(IMAGE)).returncode, 0)

    def test_a_marker_that_is_the_image_itself_is_still_accepted(self):
        single = json.dumps({"mediaType": "application/vnd.docker.distribution.manifest.v2+json", "layers": []})
        self.assertEqual(check(IMAGE, IMAGE, single).returncode, 0)

    def test_a_marker_that_wraps_a_different_image_is_refused(self):
        r = check(IMAGE, MARKER, marker_wrapping(OTHER))
        self.assertEqual(r.returncode, 1, r.stderr)

    def test_a_marker_that_wraps_several_images_is_accepted_only_if_ours_is_one_of_them(self):
        self.assertEqual(check(IMAGE, MARKER, marker_wrapping(OTHER, IMAGE)).returncode, 0)
        self.assertEqual(check(IMAGE, MARKER, marker_wrapping(OTHER, "sha256:" + "c" * 64)).returncode, 1)

    def test_a_single_manifest_that_is_not_ours_is_refused(self):
        single = json.dumps({"mediaType": "application/vnd.docker.distribution.manifest.v2+json", "layers": []})
        self.assertEqual(check(IMAGE, OTHER, single).returncode, 1)

    def test_an_unreadable_marker_fails_closed(self):
        for raw in ("", "not json", "<html>nope</html>"):
            r = check(IMAGE, MARKER, raw)
            self.assertNotEqual(r.returncode, 0, raw)

    def test_odd_json_shapes_never_count_as_ran_on_dev(self):
        for raw in ("[]", "null", '{"manifests": null}', '{"manifests": ["x", 3]}', '{"manifests": [{"nodigest": 1}]}'):
            self.assertEqual(check(IMAGE, MARKER, raw).returncode, 1, raw)

    def test_the_digest_must_match_exactly_not_by_prefix(self):
        self.assertEqual(check(IMAGE, MARKER, marker_wrapping(IMAGE + "0")).returncode, 1)
        self.assertEqual(check(IMAGE[:20], MARKER, marker_wrapping(IMAGE)).returncode, 1)


class WorkflowUsesItTests(unittest.TestCase):
    text = (ROOT / ".github" / "workflows" / "deploy-oracle.yml").read_text()

    def step(self) -> str:
        start = self.text.index("Record the image's digest")
        return self.text[start:self.text.index("\n  deploy:", start)]

    def test_prod_asks_whether_the_marker_wraps_the_image_and_stops_if_not(self):
        step = self.step()
        self.assertIn("ran-on-dev.py", step)
        self.assertIn('--raw', step)
        self.assertRegex(step, r'if ! docker buildx imagetools inspect "\$IMAGE:\$TAG-devok" --raw \| python3 \.github/scripts/ran-on-dev\.py "\$DIGEST" "\$TESTED"')
        self.assertIn("differs from the one that ran on dev", step)
        self.assertIn("exit 1", step[step.index("ran-on-dev.py"):])

    def test_it_no_longer_compares_the_two_digests_directly(self):
        self.assertNotIn('[ "$TESTED" != "$DIGEST" ]', self.step())

    def test_it_runs_after_the_checkout_so_the_script_exists(self):
        self.assertLess(self.text.index("actions/checkout"), self.text.index("ran-on-dev.py"))

    def test_the_script_is_a_real_file(self):
        self.assertTrue(SCRIPT.is_file())


if __name__ == "__main__":
    unittest.main()
