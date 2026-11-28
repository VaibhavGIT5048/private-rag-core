"""The backend CI runner must keep unittest discovery and count what ran."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


RUNNER = Path(__file__).resolve().parents[1] / ".github/scripts/backend-tests.py"


class BackendShardTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        (self.root / "tests").mkdir()

    def write(self, module, source):
        (self.root / "tests" / f"{module}.py").write_text(source)

    def run_ci(self, pattern, *args):
        return subprocess.run(
            [sys.executable, str(RUNNER), pattern, *args],
            cwd=self.root, capture_output=True, text=True,
        )

    def test_four_shards_execute_the_same_ids_as_both_original_discovery_passes(self):
        for prefix in ("test", "pentest_"):
            for i in range(1, 7):
                extra = "    def test_extra(self): pass\n" if i == 1 else ""
                self.write(f"{prefix}case{i}", "import unittest\nclass Test(unittest.TestCase):\n"
                           "    def test_one(self): pass\n" + extra)
        for pattern in ("test*.py", "pentest_*.py"):
            baseline = self.run_ci(pattern, "--list")
            self.assertEqual(baseline.returncode, 0, baseline.stderr)
            expected = baseline.stdout.splitlines()
            self.assertEqual(len(expected), 7)
            executed = []
            for shard in range(1, 5):
                run = self.run_ci(pattern, "--shard", str(shard))
                self.assertEqual(run.returncode, 0, run.stderr)
                rows = [json.loads(line.removeprefix("BACKEND_MODULE ")) for line in run.stdout.splitlines()
                        if line.startswith("BACKEND_MODULE ")]
                self.assertTrue(rows)
                executed.extend(test_id for row in rows for test_id in row["executed"])
            self.assertCountEqual(executed, expected)

    def test_discovery_errors_fail_even_when_running_a_different_module(self):
        self.write("test_broken", "import nonexistent_ci_fixture\n")
        run = self.run_ci("test*.py", "--shard", "1")
        self.assertNotEqual(run.returncode, 0)
        self.assertIn("nonexistent_ci_fixture", run.stderr)

    def test_a_skipped_class_is_reported(self):
        self.write("test_skipped", "import unittest\n@unittest.skip('missing service')\n"
                   "class Test(unittest.TestCase):\n    def test_one(self): pass\n")
        run = self.run_ci("test*.py")
        # unittest calls startTest for decorated methods and classes. CI must
        # explicitly report the skip in the execution evidence.
        self.assertEqual(run.returncode, 0, run.stderr)
        row = json.loads(run.stdout.splitlines()[0].removeprefix("BACKEND_MODULE "))
        self.assertEqual(row["skipped"], ["test_skipped.Test.test_one"])

    def test_a_failed_test_returns_failure(self):
        self.write("test_failure", "import unittest\nclass Test(unittest.TestCase):\n"
                   "    def test_one(self): self.fail('intentional CI fixture failure')\n")
        run = self.run_ci("test*.py")
        self.assertNotEqual(run.returncode, 0)
        self.assertIn("intentional CI fixture failure", run.stderr)
