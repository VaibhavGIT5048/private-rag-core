"""The promotion gate (.github/scripts/promote.py): which commit a "Promote to prod" run may take.

Prod takes a commit only if it is already on main, its CI run on main finished green, and (checked later, in the deploy
job, with the signing key) its release is dev-approved and signed. These tests prove the refusals; the release
states themselves are tested in tests/test_release_promotion.py."""
import importlib.util
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("promote", ROOT / ".github" / "scripts" / "promote.py")
promote = importlib.util.module_from_spec(spec)
spec.loader.exec_module(promote)

SHA = "a" * 40
OTHER = "b" * 40


def runs(*items):
    """A fake GitHub API answer for workflow runs of one commit."""
    return lambda commit: [dict(name=n, event=e, head_branch=b, head_sha=commit, status=s, conclusion=c, created_at=t)
                           for (n, e, b, s, c, t) in items]


GREEN = runs(("CI", "push", "main", "completed", "success", "2026-11-15T10:00:00Z"))


class VerifyTests(unittest.TestCase):
    def verify(self, commit=SHA, *, on_main=True, ci=GREEN, tip=SHA):
        return promote.verify(commit, main_tip=tip, is_on_main=lambda c: on_main, ci_runs=ci)

    def test_a_commit_on_main_whose_ci_run_is_green_is_accepted(self):
        self.assertEqual(self.verify(), SHA)

    def test_without_a_commit_it_takes_mains_newest_commit(self):
        # Not dev's /health: that only moves when the dev backend redeploys, so after a frontend-only merge it names an
        # older commit, and promoting it would leave out frontend changes already on the dev site.
        self.assertEqual(self.verify("", tip=OTHER), OTHER)

    def test_mains_newest_commit_still_needs_its_ci_run_green(self):
        running = runs(("CI", "push", "main", "in_progress", None, "2026-11-15T10:00:00Z"))
        with self.assertRaises(promote.Refused):
            self.verify("", tip=OTHER, ci=running)

    def test_anything_but_a_full_commit_id_is_refused(self):
        for bad in ("main", "HEAD", "a" * 39, "a" * 41, "g" * 40, SHA + "\n", "-" + "a" * 39, "a" * 40 + " --x"):
            with self.subTest(bad=bad), self.assertRaises(promote.Refused):
                self.verify(bad)

    def test_a_commit_that_is_not_on_main_is_refused_before_anything_else(self):
        asked = []
        with self.assertRaises(promote.Refused) as refused:
            promote.verify(SHA, main_tip=SHA, is_on_main=lambda c: False, ci_runs=lambda c: asked.append(c) or [])
        self.assertIn("not on main", str(refused.exception))
        self.assertEqual(asked, [])                      # its CI is not even looked at: nothing of it runs

    def test_a_commit_whose_ci_failed_or_is_still_running_or_never_ran_is_refused(self):
        for label, ci in (
            ("failed", runs(("CI", "push", "main", "completed", "failure", "2026-11-15T10:00:00Z"))),
            ("cancelled", runs(("CI", "push", "main", "completed", "cancelled", "2026-11-15T10:00:00Z"))),
            ("running", runs(("CI", "push", "main", "in_progress", None, "2026-11-15T10:00:00Z"))),
            ("never ran", runs()),
            ("only a pull request run", runs(("CI", "pull_request", "feature", "completed", "success", "2026-11-15T10:00:00Z"))),
            ("another workflow", runs(("Deploy frontend to GitHub Pages", "push", "main", "completed", "success", "2026-11-15T10:00:00Z"))),
        ):
            with self.subTest(label), self.assertRaises(promote.Refused):
                self.verify(ci=ci)

    def test_a_failed_dev_website_publish_for_that_commit_also_refuses_it(self):
        site_failed = runs(("CI", "push", "main", "completed", "success", "2026-11-15T10:00:00Z"),
                           ("Deploy dev websites", "push", "main", "completed", "failure", "2026-11-15T10:01:00Z"))
        with self.assertRaises(promote.Refused):
            self.verify(ci=site_failed)
        site_running = runs(("CI", "push", "main", "completed", "success", "2026-11-15T10:00:00Z"),
                            ("Deploy dev websites", "push", "main", "in_progress", None, "2026-11-15T10:01:00Z"))
        with self.assertRaises(promote.Refused):
            self.verify(ci=site_running)
        site_green = runs(("CI", "push", "main", "completed", "success", "2026-11-15T10:00:00Z"),
                          ("Deploy dev websites", "push", "main", "completed", "success", "2026-11-15T10:01:00Z"))
        self.assertEqual(self.verify(ci=site_green), SHA)      # (and none at all is fine: it runs only for frontend changes)

    def test_the_newest_ci_run_decides(self):
        rerun_green = runs(("CI", "push", "main", "completed", "failure", "2026-11-15T10:00:00Z"),
                           ("CI", "push", "main", "completed", "success", "2026-11-15T11:00:00Z"))
        self.assertEqual(self.verify(ci=rerun_green), SHA)
        rerun_red = runs(("CI", "push", "main", "completed", "success", "2026-11-15T10:00:00Z"),
                         ("CI", "push", "main", "completed", "failure", "2026-11-15T11:00:00Z"))
        with self.assertRaises(promote.Refused):
            self.verify(ci=rerun_red)


class OnMainTests(unittest.TestCase):
    """The real ancestry check, against a real repository."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.repo = Path(self.tmp.name)
        def git(*args):
            return subprocess.run(["git", "-C", str(self.repo), *args], check=True, capture_output=True, text=True).stdout.strip()
        self.git = git
        git("init", "-q", "-b", "main")
        git("config", "user.email", "t@example.invalid"); git("config", "user.name", "t")
        git("commit", "-q", "--allow-empty", "-m", "one"); self.first = git("rev-parse", "HEAD")
        git("commit", "-q", "--allow-empty", "-m", "two"); self.second = git("rev-parse", "HEAD")
        git("checkout", "-q", "-b", "side", self.first)
        git("commit", "-q", "--allow-empty", "-m", "side"); self.side = git("rev-parse", "HEAD")
        git("checkout", "-q", "main")

    def test_main_and_its_history_are_on_main_a_side_branch_and_an_unknown_commit_are_not(self):
        on_main = lambda c: promote.is_on_main(c, ref="main", cwd=self.repo)
        self.assertTrue(on_main(self.second))
        self.assertTrue(on_main(self.first))
        self.assertFalse(on_main(self.side))
        self.assertFalse(on_main("c" * 40))


if __name__ == "__main__":
    unittest.main()
