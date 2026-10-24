"""Which CI checks a set of changed files needs (.github/scripts/classify-changes.sh).
The rule that matters: a file may only skip a check when nothing that check runs reads it."""
import subprocess
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / ".github" / "scripts" / "classify-changes.sh"


def classify(*paths: str) -> dict[str, bool]:
    out = subprocess.run(["bash", str(SCRIPT)], input="\n".join(paths) + "\n", capture_output=True, text=True, check=True)
    return {k: v == "true" for k, v in (line.split("=") for line in out.stdout.splitlines() if "=" in line)}


class ClassifyChangesTests(unittest.TestCase):
    def test_documentation_only_needs_no_check(self):
        self.assertEqual(classify("README.md", "docs/deployment.md", "PROJECT_DOCUMENTATION.txt"), {"backend": False, "frontend": False, "image": False})

    def test_backend_code_needs_tests_and_the_image(self):
        self.assertEqual(classify("APP/main.py"), {"backend": True, "frontend": False, "image": True})

    def test_a_frontend_source_change_needs_only_the_frontend(self):
        self.assertEqual(classify("Citely-Modernist-Next-Final/components/Auth.tsx"), {"backend": False, "frontend": True, "image": False})

    def test_frontend_fixtures_are_read_by_the_backend_tests_too(self):
        # tests/test_access_and_limits.py and tests/test_pptx_native.py open these files.
        self.assertEqual(classify("Citely-Modernist-Next-Final/tests/fixtures/pptx/sample.pptx"), {"backend": True, "frontend": True, "image": False})

    def test_the_backend_deploy_workflow_is_read_by_the_frontend_unit_tests(self):
        # Citely-Modernist-Next-Final/tests/deployment-viewers.test.mjs checks the viewer switches in it.
        self.assertEqual(classify(".github/workflows/deploy-backend.yml"), {"backend": False, "frontend": True, "image": True})

    def test_the_frontend_deploy_workflow_needs_the_frontend_check(self):
        self.assertTrue(classify(".github/workflows/deploy-frontend.yml")["frontend"])

    def test_an_unknown_file_runs_every_check(self):
        self.assertEqual(classify("something/new.xyz"), {"backend": True, "frontend": True, "image": True})

    def test_the_ci_workflow_and_this_script_run_every_check(self):
        for path in (".github/workflows/ci.yml", ".github/scripts/classify-changes.sh"):
            self.assertEqual(classify(path), {"backend": True, "frontend": True, "image": True}, path)

    def test_the_cleanup_workflow_and_deploy_tooling_do_not_build_anything(self):
        self.assertEqual(classify(".github/workflows/ghcr-cleanup.yml"), {"backend": False, "frontend": False, "image": False})

    def test_the_oracle_deploy_files_need_only_their_backend_test(self):
        # tests/test_oracle_deploy.py reads deploy/oracle/; nothing is built from it.
        self.assertEqual(classify("deploy/oracle/settings/dev.env", "deploy/oracle/deploy.sh"), {"backend": True, "frontend": False, "image": False})

    def test_the_oracle_deploy_workflow_builds_the_image(self):
        self.assertEqual(classify(".github/workflows/deploy-oracle.yml"), {"backend": False, "frontend": False, "image": True})

    def test_checks_add_up_across_files(self):
        self.assertEqual(classify("APP/db.py", "Citely-Modernist-Next-Final/config.ts"), {"backend": True, "frontend": True, "image": True})


if __name__ == "__main__":
    unittest.main()
