"""Which CI checks a set of changed files needs (.github/scripts/classify-changes.sh).
The rule that matters: a file may only skip a check when nothing that check runs reads it,
and a merge may only skip a deploy when nothing the Oracle VM runs changed."""
import subprocess
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / ".github" / "scripts" / "classify-changes.sh"
NONE = {"backend": False, "frontend": False, "image": False, "deploy": False}
ALL = {"backend": True, "frontend": True, "image": True, "deploy": True}


def classify(*paths: str) -> dict[str, bool]:
    out = subprocess.run(["bash", str(SCRIPT)], input="\n".join(paths) + "\n", capture_output=True, text=True, check=True)
    return {k: v == "true" for k, v in (line.split("=") for line in out.stdout.splitlines() if "=" in line)}


def needs(**checks: bool) -> dict[str, bool]:
    return {**NONE, **checks}


class ClassifyChangesTests(unittest.TestCase):
    def test_documentation_only_needs_no_check(self):
        self.assertEqual(classify("README.md", "docs/deployment.md", "PROJECT_DOCUMENTATION.txt"), NONE)

    def test_backend_code_needs_tests_the_image_and_a_deploy(self):
        self.assertEqual(classify("APP/main.py"), needs(backend=True, image=True, deploy=True))

    def test_a_backend_test_alone_changes_nothing_the_vm_runs(self):
        self.assertEqual(classify("tests/test_health.py"), needs(backend=True))

    def test_the_dockerfile_needs_the_image_and_a_deploy(self):
        self.assertEqual(classify("docker/Dockerfile.api"), needs(image=True, deploy=True))

    def test_a_frontend_source_change_needs_only_the_frontend(self):
        self.assertEqual(classify("Citely-Modernist-Next-Final/components/Auth.tsx"), needs(frontend=True))

    def test_frontend_fixtures_are_read_by_the_backend_tests_too(self):
        # tests/test_access_and_limits.py and tests/test_pptx_native.py open these files.
        self.assertEqual(classify("Citely-Modernist-Next-Final/tests/fixtures/pptx/sample.pptx"), needs(backend=True, frontend=True))

    def test_the_backend_deploy_workflow_is_read_by_the_frontend_unit_tests(self):
        # Citely-Modernist-Next-Final/tests/deployment-viewers.test.mjs checks the viewer switches in it.
        self.assertEqual(classify(".github/workflows/deploy-backend.yml"), needs(frontend=True, image=True))

    def test_the_frontend_deploy_workflow_needs_the_frontend_check(self):
        self.assertTrue(classify(".github/workflows/deploy-frontend.yml")["frontend"])

    def test_an_unknown_file_runs_every_check_and_deploys(self):
        self.assertEqual(classify("something/new.xyz"), ALL)

    def test_the_ci_workflow_and_its_scripts_run_every_check(self):
        for path in (".github/workflows/ci.yml", ".github/scripts/classify-changes.sh",
                     ".github/scripts/install-gitleaks.sh"):
            checks = classify(path)
            self.assertTrue(all(checks[name] for name in ("backend", "frontend", "image")), path)

    def test_the_backend_ci_workflow_and_runner_do_not_trigger_deploys(self):
        self.assertEqual(classify(".github/workflows/ci.yml"), needs(backend=True, frontend=True, image=True))
        for path in (".github/scripts/backend-tests.py", ".github/scripts/backend-test-seconds.json"):
            self.assertEqual(classify(path), needs(backend=True), path)

    def test_the_classifier_itself_runs_all_checks_without_deploying(self):
        self.assertEqual(classify(".github/scripts/classify-changes.sh"),
                         needs(backend=True, frontend=True, image=True))

    def test_scheduled_housekeeping_does_not_build_anything(self):
        for path in (".github/workflows/ghcr-cleanup.yml", ".github/workflows/secret-scan.yml"):
            self.assertEqual(classify(path), NONE, path)

    def test_the_oracle_deploy_files_need_their_backend_test_and_a_deploy(self):
        # tests/test_oracle_deploy.py reads deploy/oracle/; a change there must reach the VM.
        self.assertEqual(classify("deploy/oracle/settings/dev.env", "deploy/oracle/deploy.sh"), needs(backend=True, deploy=True))

    def test_the_oracle_deploy_workflow_builds_the_image_and_deploys(self):
        self.assertEqual(classify(".github/workflows/deploy-oracle.yml"), needs(image=True, deploy=True))

    def test_checks_add_up_across_files(self):
        self.assertEqual(classify("APP/db.py", "Citely-Modernist-Next-Final/config.ts"), ALL)


if __name__ == "__main__":
    unittest.main()
