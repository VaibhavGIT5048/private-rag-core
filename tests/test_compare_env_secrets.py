"""scripts/compare-env-secrets.sh: which secrets do dev and prod share? Prints names and verdicts, never values.
A shared secret the owner has accepted on purpose (see ACCEPTED in the script and docs/SECRET-INVENTORY.md) is shown
as accepted and does not fail the check; any other shared secret does."""
import subprocess
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "compare-env-secrets.sh"


def run(dev: str, prod: str):
    with tempfile.TemporaryDirectory() as d:
        (Path(d) / "dev").write_text(dev)
        (Path(d) / "prod").write_text(prod)
        return subprocess.run(["bash", str(SCRIPT), str(Path(d) / "dev"), str(Path(d) / "prod")], capture_output=True, text=True)


class CompareTests(unittest.TestCase):
    def test_a_shared_secret_fails_the_check(self):
        r = run("MISTRAL_API_KEY=same-value-1\n", "MISTRAL_API_KEY=same-value-1\n")
        self.assertEqual(r.returncode, 1)
        self.assertIn("SAME", r.stdout)
        self.assertIn("MISTRAL_API_KEY", r.stdout)

    def test_different_secrets_pass(self):
        r = run("JWT_SECRET_KEY=aaaa\n", "JWT_SECRET_KEY=bbbb\n")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_the_accepted_shared_secrets_pass_and_are_labelled_accepted(self):
        both = "GOOGLE_CLIENT_SECRET=g-secret-value\nACS_PRIMARY_CONNECTION_STRING=endpoint=https://x;accesskey=acs-value\n"
        r = run(both, both)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("accepted", r.stdout)
        self.assertIn("GOOGLE_CLIENT_SECRET", r.stdout)

    def test_a_shared_github_secret_is_not_accepted_because_each_environment_has_its_own_app(self):
        both = "GITHUB_CLIENT_SECRET=gh-secret-value\n"
        r = run(both, both)
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertNotIn("(accepted)", r.stdout)       # the per-line label, not the summary sentence

    def test_acceptance_does_not_cover_other_secrets_in_the_same_run(self):
        both = "GOOGLE_CLIENT_SECRET=g-secret-value\nJWT_SECRET_KEY=same-jwt\n"
        r = run(both, both)
        self.assertEqual(r.returncode, 1)

    def test_no_value_is_ever_printed(self):
        both = "MISTRAL_API_KEY=value-that-must-not-leak\nGOOGLE_CLIENT_SECRET=another-secret-value\n"
        r = run(both, both)
        self.assertNotIn("must-not-leak", r.stdout + r.stderr)
        self.assertNotIn("another-secret-value", r.stdout + r.stderr)


if __name__ == "__main__":
    unittest.main()
