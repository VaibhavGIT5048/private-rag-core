"""The rules the CI/CD pipeline must keep (.github/workflows/, deploy/oracle/deploy.sh):
merges deploy by themselves (develop → dev, main → prod), prod only takes an image that
already ran on dev, nothing a pull request contains runs on the VM, a secret anywhere
fails the change, and a deploy that is not healthy is rolled back."""
import re
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
WORKFLOWS = ROOT / ".github" / "workflows"


def workflow(name: str) -> dict:
    data = yaml.safe_load((WORKFLOWS / name).read_text())
    data["on"] = data.pop(True, data.get("on"))   # YAML reads a bare `on:` key as True
    return data


def flat(value) -> str:
    return " ".join(str(value).split())


class MergesDeployByThemselves(unittest.TestCase):
    def setUp(self):
        self.ci = workflow("ci.yml")

    def test_ci_runs_for_pull_requests_and_for_merges_to_develop_and_main(self):
        self.assertIn("pull_request", self.ci["on"])
        self.assertEqual(sorted(self.ci["on"]["push"]["branches"]), ["develop", "main"])

    def test_develop_deploys_dev_and_main_deploys_prod_on_oracle(self):
        jobs = self.ci["jobs"]
        for job, branch, target in (("deploy-dev", "develop", "dev"), ("deploy-prod", "main", "prod")):
            self.assertEqual(jobs[job]["uses"], "./.github/workflows/deploy-oracle.yml", job)
            self.assertEqual(jobs[job]["with"]["target"], target, job)
            condition = flat(jobs[job]["if"])
            self.assertIn(f"github.ref == 'refs/heads/{branch}'", condition, job)
            self.assertIn("github.event_name == 'push'", condition, job)
            self.assertIn("needs.changes.outputs.deploy == 'true'", condition, job)
            self.assertIn("needs.backend-tests.result == 'success'", condition, job)

    def test_nothing_deploys_to_azure_any_more(self):
        for name, job in self.ci["jobs"].items():
            self.assertNotEqual(job.get("uses"), "./.github/workflows/deploy-backend.yml", name)

    def test_the_websites_follow_merges_to_develop_and_main(self):
        self.assertEqual(sorted(workflow("deploy-frontend.yml")["on"]["push"]["branches"]), ["develop", "main"])

    def test_the_required_checks_keep_their_names(self):
        # Branch protection on main requires these three by name.
        names = {job.get("name") for job in self.ci["jobs"].values()}
        self.assertTrue({"Backend tests", "Frontend typecheck + build", "Docker image builds"} <= names)

    def test_the_required_image_is_the_arm64_one_the_vm_runs(self):
        image = self.ci["jobs"]["image"]
        self.assertEqual(image["runs-on"], "ubuntu-24.04-arm")
        build = next(s for s in image["steps"] if s.get("uses", "").startswith("docker/build-push-action"))
        self.assertEqual(build["with"]["platforms"], "linux/arm64")


class ActionsMinutesAreNotWasted(unittest.TestCase):
    """Billed per job, a job with nothing to do still costs a minute. On a merge the three
    checks are therefore left out when there is nothing for them to do; a pull request must
    always run them, because branch protection requires them by name."""

    def setUp(self):
        self.ci = workflow("ci.yml")

    def test_a_pull_request_always_runs_the_three_required_checks(self):
        for job in ("backend-tests", "frontend-checks", "image"):
            condition = flat(self.ci["jobs"][job]["if"])
            self.assertIn("github.event_name != 'push'", condition, job)

    def test_a_failed_change_detection_still_fails_the_checks_on_a_merge(self):
        # Leaving a job out must never hide that change detection or the secret scan failed.
        for job in ("backend-tests", "frontend-checks", "image"):
            self.assertIn("needs.changes.result != 'success'", flat(self.ci["jobs"][job]["if"]), job)

    def test_a_merge_runs_a_check_only_when_it_has_work(self):
        backend = flat(self.ci["jobs"]["backend-tests"]["if"])
        self.assertIn("needs.changes.outputs.backend == 'true' && needs.changes.outputs.verified != 'true'", backend)
        frontend = flat(self.ci["jobs"]["frontend-checks"]["if"])
        self.assertIn("needs.changes.outputs.frontend == 'true' && needs.changes.outputs.verified != 'true'", frontend)

    def test_a_deploy_accepts_tests_that_were_left_out_but_never_failed_ones(self):
        for job in ("deploy-dev", "deploy-prod"):
            condition = flat(self.ci["jobs"][job]["if"])
            self.assertIn("(needs.backend-tests.result == 'success' || needs.backend-tests.result == 'skipped')", condition, job)
            self.assertNotIn("'failure'", condition, job)
            self.assertIn("needs.changes.result == 'success'", condition, job)

    def test_the_frontend_job_restores_the_build_and_browser_caches(self):
        steps = self.ci["jobs"]["frontend-checks"]["steps"]
        paths = [s["with"]["path"] for s in steps if s.get("uses", "").startswith("actions/cache")]
        self.assertIn("Citely-Modernist-Next-Final/.next/cache", paths)
        self.assertIn("~/.cache/ms-playwright", paths)
        names = [s.get("name") or s.get("run", "") for s in steps]
        build = next(i for i, n in enumerate(names) if n == "Build static export")
        restore = next(i for i, n in enumerate(names) if n == "Restore the Next.js build cache")
        self.assertLess(restore, build)

    def test_the_websites_rebuild_only_for_changes_to_the_websites(self):
        paths = workflow("deploy-frontend.yml")["on"]["push"]["paths"]
        self.assertIn("Citely-Modernist-Next-Final/**", paths)
        self.assertNotIn("APP/**", paths)


class BackendTestsRunAgainstPostgres(unittest.TestCase):
    """The PostgreSQL tests skip without a server; CI must give them one, or they would pass by skipping."""

    def setUp(self):
        self.job = workflow("ci.yml")["jobs"]["backend-tests"]

    def test_the_backend_job_has_a_postgres_service_on_the_major_version_production_runs(self):
        self.assertTrue(str(self.job["services"]["postgres"]["image"]).startswith("postgres:17"))

    def test_the_test_step_is_told_where_the_server_is(self):
        step = next(s for s in self.job["steps"] if s.get("name") == "Run unit tests")
        self.assertIn("CITELY_TEST_PG_URL", step["env"])

    def test_the_whole_suite_runs_with_postgres_as_the_database(self):
        step = next(s for s in self.job["steps"] if s.get("name") == "Run unit tests")
        self.assertTrue(step["env"]["DATABASE_URL"].startswith("postgresql://"))
        self.assertEqual(str(step["env"]["CITELY_PG_SCHEMA_PER_DB_PATH"]), "1")
        # As the API's limited role, with every request strict: row-level security is exercised by the whole suite.
        self.assertEqual(step["env"]["CITELY_PG_SET_ROLE"], "citely_app")
        self.assertEqual(str(step["env"]["CITELY_PG_SERVICE_BY_DEFAULT"]), "1")
        self.assertIn("unittest discover -s tests", step["run"])

    def test_the_tls_tests_run_in_ci(self):
        step = next(s for s in self.job["steps"] if s.get("name") == "Run unit tests")   # tests/test_pg_tls.py fails otherwise
        self.assertEqual(str(step["env"].get("CITELY_TEST_DOCKER")), "1")

    def test_there_is_one_run_on_postgres_and_none_on_any_other_database(self):
        runs = [s for s in self.job["steps"] if "unittest discover" in str(s.get("run", ""))]
        self.assertEqual([s["name"] for s in runs], ["Run unit tests"])

    def test_the_service_is_healthy_before_the_tests_start(self):
        self.assertIn("pg_isready", flat(self.job["services"]["postgres"]["options"]))


class BackendTestsRunAgainstRedis(unittest.TestCase):
    """Rate limits and cooldowns run on Redis in every deployed environment (APP/ops/throttle.py); without a
    server in CI the shared-store test would pass by skipping."""

    def setUp(self):
        self.job = workflow("ci.yml")["jobs"]["backend-tests"]

    def test_the_backend_job_has_a_healthy_redis(self):
        redis = self.job["services"]["redis"]
        self.assertTrue(str(redis["image"]).startswith("redis:7"))
        self.assertIn("redis-cli ping", flat(redis["options"]))

    def test_the_run_checks_the_shared_store_and_runs_the_suite_on_redis(self):
        step = next(s for s in self.job["steps"] if s.get("name") == "Run unit tests")
        self.assertTrue(step["env"]["CITELY_TEST_REDIS_URL"].startswith("redis://"))
        self.assertTrue(step["env"]["REDIS_STATE_URL"].startswith("redis://"))


class DeployToolsRunOnTheirNode(unittest.TestCase):
    """The deploy workflow runs the pinned wrangler; a Node older than wrangler's
    minimum makes every publish fail at once (it did with wrangler 4 on Node 20)."""

    @staticmethod
    def node_major(workflow_name: str, job: str) -> int:
        steps = workflow(workflow_name)["jobs"][job]["steps"]
        return int(next(s for s in steps if s.get("uses", "").startswith("actions/setup-node"))["with"]["node-version"])

    def test_the_deploy_node_satisfies_the_pinned_wranglers_minimum(self):
        import json
        lock = json.loads((ROOT / ".github" / "tools" / "wrangler" / "package-lock.json").read_text())
        engines = lock["packages"]["node_modules/wrangler"]["engines"]["node"]          # e.g. ">=22.0.0"
        minimum = int(re.match(r">=\s*(\d+)", engines).group(1))
        self.assertGreaterEqual(self.node_major("deploy-frontend.yml", "develop-sites"), minimum, engines)

    def test_ci_checks_the_site_on_the_node_that_deploys_it(self):
        self.assertEqual(self.node_major("ci.yml", "frontend-checks"), self.node_major("deploy-frontend.yml", "develop-sites"))
        self.assertEqual(self.node_major("deploy-frontend.yml", "prod-site"), self.node_major("deploy-frontend.yml", "develop-sites"))


class TheDevSiteIsPrivate(unittest.TestCase):
    """dev.citelyapp.tech (and its citely-dev.pages.dev address) sit behind a password
    (Citely-Modernist-Next-Final/functions/_middleware.js). Both the folder the Function
    is deployed from and the deploy's own check that dev answers 401 must not drift."""

    def setUp(self):
        self.steps = workflow("deploy-frontend.yml")["jobs"]["develop-sites"]["steps"]

    def test_dev_is_published_from_the_folder_that_holds_the_gate(self):
        publish = next(s for s in self.steps if s.get("name", "").startswith("Publish dev to Cloudflare Pages"))
        folder = publish["working-directory"].split("/", 1)[1]           # dev-src/<folder>
        self.assertTrue((ROOT / folder / "functions" / "_middleware.js").is_file(), folder)

    def test_the_smoke_test_fails_the_deploy_if_dev_is_open(self):
        smoke = next(s for s in workflow("deploy-frontend.yml")["jobs"]["deploy"]["steps"] if s.get("name", "").startswith("Smoke test"))["run"]
        self.assertIn("https://dev.citelyapp.tech/", smoke)
        self.assertIn("https://citely-dev.pages.dev/", smoke)             # the second public address
        self.assertRegex(smoke, r"want=401")
        self.assertIn("never returned", smoke)


class ProdTakesOnlyWhatRanOnDev(unittest.TestCase):
    def setUp(self):
        self.oracle = workflow("deploy-oracle.yml")
        self.image_steps = self.oracle["jobs"]["image"]["steps"]

    def test_prod_requires_a_release_approved_on_dev(self):
        # The release states and moves: tests/test_release_promotion.py.
        guard = next(s for s in self.image_steps if s.get("name", "").startswith("Prod: the digest dev approved"))
        self.assertEqual(guard["if"], "inputs.target == 'prod'")
        self.assertIn("release.py approved", guard["run"])

    def test_prod_never_builds(self):
        for step in self.image_steps:
            if "build-push-action" in step.get("uses", "") or step.get("name", "").startswith(("Prove", "Push")):
                self.assertIn("inputs.target == 'dev'", flat(step.get("if", "")), step.get("name") or step.get("uses"))

    def test_only_a_healthy_deploy_approves_or_promotes_the_release(self):
        steps = [s.get("name") for s in self.oracle["jobs"]["deploy"]["steps"]]
        self.assertLess(steps.index("Deploy (rolls back by itself if the new version is not healthy)"), steps.index("Approve or promote the release"))

    def test_deploys_are_never_cancelled_halfway(self):
        self.assertIs(self.oracle["concurrency"]["cancel-in-progress"], False)


class TheVmRunsNoPullRequestCode(unittest.TestCase):
    def test_the_self_hosted_job_never_runs_for_a_pull_request(self):
        deploy = workflow("deploy-oracle.yml")["jobs"]["deploy"]
        self.assertIn("self-hosted", deploy["runs-on"])
        self.assertTrue(" ".join(str(deploy["if"]).split()).startswith("github.event_name != 'pull_request' &&"))   # and the branch guard (tests/test_workflow_trust.py)

    def test_no_other_workflow_uses_the_self_hosted_runner(self):
        for path in WORKFLOWS.glob("*.yml"):
            if path.name == "deploy-oracle.yml":
                continue
            self.assertNotIn("self-hosted", path.read_text(), path.name)


class SecretsFailTheChange(unittest.TestCase):
    def test_every_change_is_scanned_with_a_checksum_verified_gitleaks(self):
        steps = workflow("ci.yml")["jobs"]["changes"]["steps"]
        runs = [s.get("run", "") for s in steps]
        self.assertTrue(any(".github/scripts/install-gitleaks.sh" in r for r in runs))
        self.assertTrue(any("./gitleaks detect" in r and "-c .gitleaks.toml" in r for r in runs))

    def test_the_whole_history_is_scanned_weekly(self):
        scan = workflow("secret-scan.yml")
        self.assertIn("schedule", scan["on"])
        self.assertIn("--all", flat(scan["jobs"]["scan"]["steps"]))

    def test_the_installer_refuses_a_download_that_does_not_match(self):
        script = (ROOT / ".github" / "scripts" / "install-gitleaks.sh").read_text()
        self.assertRegex(script, r"SHA256=[0-9a-f]{64}")
        self.assertIn("sha256sum -c -", script)
        self.assertIn("set -euo pipefail", script)


class NoDeployWithoutEveryCheck(unittest.TestCase):
    """A deploy waits for every check its commit runs, and a failed one stops it. A check left out because the pull
    request already passed it ('skipped') is fine; a failed or missing one is not. Found on 2026-11-15: a failing
    frontend job and a failing audit did not stop a deploy."""
    def setUp(self):
        self.ci = workflow("ci.yml")

    def test_a_deploy_needs_the_tests_the_frontend_checks_and_the_audit(self):
        for job in ("deploy-dev", "deploy-prod"):
            needs = self.ci["jobs"][job]["needs"]
            for dependency in ("changes", "backend-tests", "frontend-checks", "dependency-audit"):
                self.assertIn(dependency, needs, f"{job} must wait for {dependency}")

    def test_a_failed_or_cancelled_check_stops_the_deploy_and_a_left_out_one_does_not(self):
        for job in ("deploy-dev", "deploy-prod"):
            condition = flat(self.ci["jobs"][job]["if"])
            for check in ("backend-tests", "frontend-checks"):
                self.assertIn(f"(needs.{check}.result == 'success' || needs.{check}.result == 'skipped')", condition, f"{job} {check}")
            self.assertIn("needs.dependency-audit.result == 'success'", condition, job)    # the audit always runs: never skipped
            self.assertNotIn("'failure'", condition, job)

    def test_the_audit_always_runs_on_every_pull_request_and_merge(self):
        audit = self.ci["jobs"]["dependency-audit"]
        self.assertNotIn("if", audit)                       # a new advisory needs no code change to start failing
        self.assertNotIn("needs", audit)
        self.assertEqual(audit["name"], "Dependency audit")


class RepositoryPolicyIsWrittenDown(unittest.TestCase):
    """The settings no workflow can enforce (branch protection, environment approval) are written in
    .github/repo-policy.json and compared with the live repository by .github/scripts/check_repo_policy.py,
    so a setting that drifts is found by running one command."""
    def setUp(self):
        import json
        self.policy = json.loads((ROOT / ".github" / "repo-policy.json").read_text())
        self.ci = workflow("ci.yml")
        self.names = {job.get("name") for job in self.ci["jobs"].values()}

    def test_every_required_check_is_a_job_that_exists_and_always_reports(self):
        for branch, rules in self.policy["branches"].items():
            for check in rules["required_checks"]:
                self.assertIn(check, self.names, f"{branch}: {check} is not a CI job name")

    def test_both_branches_require_the_dependency_audit_and_the_three_original_checks(self):
        for branch in ("develop", "main"):
            required = set(self.policy["branches"][branch]["required_checks"])
            self.assertEqual(required, {"Backend tests", "Frontend typecheck + build", "Docker image builds", "Dependency audit"}, branch)

    def test_both_branches_keep_the_strict_rules(self):
        for branch, rules in self.policy["branches"].items():
            self.assertTrue(rules["strict"] and rules["enforce_admins"] and rules["conversation_resolution"], branch)
            self.assertFalse(rules["force_push"] or rules["deletions"], branch)

    def test_production_waits_for_a_person_and_each_environment_takes_only_its_own_branch(self):
        envs = self.policy["environments"]
        # A reviewer is wanted; where the plan refuses it (private repository, free plan) the policy must say so in
        # words, so that "no second person" is a recorded decision and not a forgotten setting.
        prod = envs["oracle-prod"]
        self.assertTrue(prod["required_reviewers"] >= 1 or "refused" in prod.get("required_reviewers_note", ""))
        self.assertEqual(envs["oracle-prod"]["branches"], ["main"])
        self.assertEqual(envs["oracle-dev"]["branches"], ["develop"])

    def test_the_environments_are_the_ones_the_deploy_workflow_uses(self):
        deploy = workflow("deploy-oracle.yml")
        used = flat(deploy["jobs"]["deploy"]["environment"])
        self.assertIn("oracle-${{ inputs.target }}", used)
        self.assertEqual(set(self.policy["environments"]), {"oracle-dev", "oracle-prod"})

    def test_nothing_merges_by_itself(self):
        self.assertFalse(self.policy["auto_merge"])

    def test_the_policy_checker_is_read_only_and_exits_non_zero_on_drift(self):
        script = (ROOT / ".github" / "scripts" / "check_repo_policy.py").read_text()
        self.assertNotIn("-X", script)                      # it only reads settings; changing one is a deliberate command
        self.assertNotRegex(script, r"\b(PUT|PATCH|DELETE|POST)\b")
        self.assertIn("sys.exit(1)", script)


class TheLocalSecretScanIsTheOneCiRuns(unittest.TestCase):
    def test_it_uses_the_pinned_version_and_verifies_the_download(self):
        local = (ROOT / "scripts" / "local-secret-scan.sh").read_text()
        ci = (ROOT / ".github" / "scripts" / "install-gitleaks.sh").read_text()
        version = re.search(r"^VERSION=(\S+)", ci, re.M).group(1)
        self.assertIn("install-gitleaks.sh", local)         # reads the version from the one place it is pinned
        self.assertIn("sha256", local.lower())              # and checks the download
        self.assertIn("-c .gitleaks.toml", local)
        self.assertNotIn(version, local)                    # never a second copy of the version to forget
        self.assertIn("set -euo pipefail", local)


class EveryJobHasATimeout(unittest.TestCase):
    def test_no_job_can_hold_a_runner_for_hours(self):
        for path in WORKFLOWS.glob("*.yml"):
            data = workflow(path.name)
            for name, job in data["jobs"].items():
                if "uses" in job:       # a reusable workflow: its own jobs carry the timeout
                    continue
                self.assertIn("timeout-minutes", job, f"{path.name}: {name}")


class AnUnhealthyDeployIsRolledBack(unittest.TestCase):
    def setUp(self):
        self.script = (ROOT / "deploy" / "oracle" / "deploy.sh").read_text()

    def test_both_failures_roll_back(self):
        self.assertIn('start "$IMAGE" || rollback_and_fail', self.script)
        self.assertIn('public_check "${DEPLOYED_COMMIT:-}" "$(image_version "$IMAGE")" || rollback_and_fail', self.script)

    def test_the_check_proves_the_new_image_runs_not_just_the_new_commit_setting(self):
        # The app reports whatever DEPLOYED_COMMIT it is given, so the commit alone proves
        # little; the image's baked-in IMAGE_VERSION on /health proves the image itself.
        self.assertIn('"version\\":\\"$version\\""', self.script)
        self.assertIn('public_check "$previous_commit" "$(image_version "$PREVIOUS_IMAGE")"', self.script)

    def test_the_previous_image_and_its_values_are_remembered_before_anything_changes(self):
        remember = self.script.index('PREVIOUS_IMAGE="$(docker inspect')
        self.assertLess(remember, self.script.index('docker pull'))
        self.assertLess(self.script.index("runtime.env.previous"), self.script.index('mv "$runtime" "$CONFIG_ROOT/runtime.env"'))

    def test_a_deploy_counts_only_once_ready(self):
        self.assertRegex(self.script, re.compile(r'https://\$HOST/ready'))


if __name__ == "__main__":
    unittest.main()


class DependencyAudit(unittest.TestCase):
    def setUp(self):
        self.ci = workflow("ci.yml")
        self.job = self.ci["jobs"]["dependency-audit"]
        self.steps = flat([s.get("run", "") for s in self.job["steps"]])

    def test_runs_pip_audit_and_npm_audit(self):
        self.assertIn("pip-audit -r requirements-api.txt --strict", self.steps)
        self.assertIn("npm audit --omit=dev --audit-level=high", self.steps)
        self.assertIn("scripts/audit_gate.py", self.steps)

    def test_needs_no_secrets_and_only_reads_contents(self):
        self.assertEqual(self.job["permissions"], {"contents": "read"})
        self.assertNotIn("secrets.", flat(self.job))

    def test_runs_on_pull_requests_and_on_develop_and_main_pushes(self):
        self.assertNotIn("if", self.job)   # always: the gate is cheap and a new advisory needs no code change
        self.assertIn("pull_request", self.ci["on"])
        self.assertEqual(sorted(self.ci["on"]["push"]["branches"]), ["develop", "main"])


class AdminConsolePolicy(unittest.TestCase):
    def test_ci_builds_the_admin_site_and_runs_its_browser_test(self):
        steps = workflow("ci.yml")["jobs"]["frontend-checks"]["steps"]
        step = next(s for s in steps if "test:browser:admin" in str(s.get("run", "")))
        self.assertEqual(step["env"]["NEXT_PUBLIC_ADMIN_SITE"], "true")
        self.assertLess(next(i for i, s in enumerate(steps) if s.get("run") == "npm run test:browser"), steps.index(step))

    def test_the_deployed_admin_site_is_built_with_npm_run_build_so_it_gets_the_policy(self):
        jobs = workflow("deploy-frontend.yml")["jobs"]
        step = next(s for j in jobs.values() for s in j.get("steps", []) if s.get("name") == "Build the admin console (from develop)")
        self.assertEqual(step["env"]["NEXT_PUBLIC_ADMIN_SITE"], "true")
        self.assertIn("npm run build", step["run"])
