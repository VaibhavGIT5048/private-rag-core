"""The rules the CI/CD pipeline must keep (.github/workflows/, deploy/oracle/deploy.sh):
one branch: a merge to main deploys dev by itself, prod changes only by an explicit "Promote to prod" run that takes a
commit already on main whose release ran on dev, nothing a pull request contains runs on the VM, a secret anywhere
fails the change, and a deploy that is not healthy is rolled back."""
import re
import subprocess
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


BACKEND_DEPLOY_GUARD = (
    "(needs.backend-tests.result == 'success' "
    "|| (needs.backend-tests.result == 'skipped' "
    "&& (needs.changes.outputs.backend == 'false' || needs.changes.outputs.verified == 'true')))"
)


class MergesDeployByThemselves(unittest.TestCase):
    def setUp(self):
        self.ci = workflow("ci.yml")

    def test_ci_runs_for_pull_requests_and_for_merges_to_main_only(self):
        self.assertIn("pull_request", self.ci["on"])
        self.assertEqual(self.ci["on"]["push"]["branches"], ["main"])

    def test_a_merge_to_main_deploys_dev_and_nothing_in_ci_deploys_prod(self):
        jobs = self.ci["jobs"]
        dev = jobs["deploy-dev"]
        self.assertEqual(dev["uses"], "./.github/workflows/deploy-oracle.yml")
        self.assertEqual(dev["with"]["target"], "dev")
        self.assertEqual(dev["with"]["commit"], "${{ github.sha }}")
        condition = flat(dev["if"])
        self.assertIn("github.ref == 'refs/heads/main'", condition)
        self.assertIn("github.event_name == 'push'", condition)
        self.assertIn("needs.changes.outputs.deploy == 'true'", condition)
        self.assertIn("needs.backend-tests.result == 'success'", condition)
        self.assertNotIn("deploy-prod", jobs)                         # prod: only promote.yml
        for name, job in jobs.items():
            self.assertNotEqual((job.get("with") or {}).get("target"), "prod", name)

    def test_nothing_deploys_to_azure_any_more(self):
        for name, job in self.ci["jobs"].items():
            self.assertNotEqual(job.get("uses"), "./.github/workflows/deploy-backend.yml", name)

    def test_the_dev_websites_follow_merges_to_main_and_the_prod_website_never_does(self):
        frontend = workflow("deploy-frontend.yml")
        self.assertEqual(frontend["on"]["push"]["branches"], ["main"])
        text = (WORKFLOWS / "deploy-frontend.yml").read_text()
        self.assertNotIn("upload-pages-artifact", text)               # the prod site is published only by a promotion
        self.assertNotIn("deploy-pages", text)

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
        for job in ("deploy-dev",):
            condition = flat(self.ci["jobs"][job]["if"])
            self.assertIn(BACKEND_DEPLOY_GUARD, condition, job)
            self.assertNotIn("'failure'", condition, job)
            self.assertIn("needs.changes.result == 'success'", condition, job)

    def test_backend_matrix_is_required_only_when_backend_work_is_due(self):
        jobs = self.ci["jobs"]
        shards = jobs["backend-shards"]
        self.assertEqual(shards["strategy"]["matrix"]["shard"], [1, 2, 3, 4])
        self.assertIs(shards["strategy"]["fail-fast"], False)
        self.assertIn("needs.changes.outputs.backend == 'true'", flat(shards["if"]))
        self.assertIn("needs.changes.outputs.verified != 'true'", flat(shards["if"]))
        self.assertIn("backend-shards", jobs["backend-tests"]["needs"])

    def test_backend_gate_rejects_failed_cancelled_and_unexpectedly_skipped_shards(self):
        gate = self.ci["jobs"]["backend-tests"]
        step = next(step for step in gate["steps"] if "SHARD_RESULT" in step.get("env", {}))
        cases = (
            ("success", "true", "false", "success", True),
            ("success", "true", "false", "failure", False),
            ("success", "true", "false", "cancelled", False),
            ("success", "true", "false", "skipped", False),
            ("success", "false", "false", "skipped", True),
            ("success", "true", "true", "skipped", True),
            ("failure", "true", "false", "skipped", False),
        )
        self.assertEqual(step["env"]["SHARD_RESULT"], "${{ needs.backend-shards.result }}")
        for changes, backend, verified, shards, expected in cases:
            env = dict(CHANGES_RESULT=changes, BACKEND=backend, VERIFIED=verified, SHARD_RESULT=shards)
            with self.subTest(env=env):
                result = subprocess.run(["bash", "-e", "-c", step["run"]], env=env, capture_output=True)
                self.assertEqual(result.returncode == 0, expected, result.stdout.decode())
        deploy = self.ci["jobs"]["deploy-dev"]
        self.assertIn("backend-tests", deploy["needs"])
        self.assertIn("needs.backend-tests.result == 'success'", flat(deploy["if"]))
        self.assertIn(BACKEND_DEPLOY_GUARD, flat(deploy["if"]))

    def test_the_frontend_job_restores_the_build_and_browser_caches(self):
        # The browser tests run in four shard jobs (ci.yml); each shard builds the site itself, so each restores the caches.
        jobs = self.ci["jobs"]
        shard = jobs["frontend-shards"]
        steps = shard["steps"]
        paths = [s["with"]["path"] for s in steps if s.get("uses", "").startswith("actions/cache")]
        self.assertIn("Citely-Modernist-Next-Final/.next/cache", paths)
        self.assertIn("~/.cache/ms-playwright", paths)
        names = [s.get("name") or s.get("run", "") for s in steps]
        build = next(i for i, n in enumerate(names) if n == "Build static export")
        restore = next(i for i, n in enumerate(names) if n == "Restore the Next.js build cache")
        self.assertLess(restore, build)
        self.assertEqual(shard["strategy"]["matrix"]["shard"], [1, 2, 3, 4])

    def test_the_websites_rebuild_only_for_changes_to_the_websites(self):
        paths = workflow("deploy-frontend.yml")["on"]["push"]["paths"]
        self.assertIn("Citely-Modernist-Next-Final/**", paths)
        self.assertNotIn("APP/**", paths)


class BackendTestsRunAgainstPostgres(unittest.TestCase):
    """The PostgreSQL tests skip without a server; CI must give them one, or they would pass by skipping."""

    def setUp(self):
        self.job = workflow("ci.yml")["jobs"]["backend-shards"]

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
        self.assertIn("backend-tests.py", step["run"])

    def test_the_tls_tests_run_in_ci(self):
        step = next(s for s in self.job["steps"] if s.get("name") == "Run unit tests")   # tests/test_pg_tls.py fails otherwise
        self.assertEqual(str(step["env"].get("CITELY_TEST_DOCKER")), "1")

    def test_there_is_one_run_on_postgres_and_none_on_any_other_database(self):
        runs = [s for s in self.job["steps"] if "backend-tests.py" in str(s.get("run", ""))]
        self.assertEqual([s["name"] for s in runs], ["Run unit tests"])

    def test_the_service_is_healthy_before_the_tests_start(self):
        self.assertIn("pg_isready", flat(self.job["services"]["postgres"]["options"]))


class BackendTestsRunAgainstRedis(unittest.TestCase):
    """Rate limits and cooldowns run on Redis in every deployed environment (APP/ops/throttle.py); without a
    server in CI the shared-store test would pass by skipping."""

    def setUp(self):
        self.job = workflow("ci.yml")["jobs"]["backend-shards"]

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
        self.assertGreaterEqual(self.node_major("deploy-frontend.yml", "dev-sites"), minimum, engines)

    def test_ci_checks_the_site_on_the_node_that_deploys_it(self):
        self.assertEqual(self.node_major("ci.yml", "frontend-shards"), self.node_major("deploy-frontend.yml", "dev-sites"))
        self.assertEqual(self.node_major("ci.yml", "frontend-unit-admin"), self.node_major("deploy-frontend.yml", "dev-sites"))
        self.assertEqual(self.node_major("prod-site.yml", "build"), self.node_major("deploy-frontend.yml", "dev-sites"))


class TheDevSiteIsPrivate(unittest.TestCase):
    """dev.citelyapp.tech (and its citely-dev.pages.dev address) sit behind a password
    (Citely-Modernist-Next-Final/functions/_middleware.js). Both the folder the Function
    is deployed from and the deploy's own check that dev answers 401 must not drift."""

    def setUp(self):
        self.steps = workflow("deploy-frontend.yml")["jobs"]["dev-sites"]["steps"]

    def test_dev_is_published_from_the_folder_that_holds_the_gate(self):
        publish = next(s for s in self.steps if s.get("name", "").startswith("Publish dev to Cloudflare Pages"))
        folder = publish["working-directory"].split("/", 1)[1]           # dev-src/<folder>
        self.assertTrue((ROOT / folder / "functions" / "_middleware.js").is_file(), folder)

    def test_the_smoke_test_fails_the_deploy_if_dev_is_open(self):
        smoke = next(s for s in self.steps if s.get("name", "").startswith("Smoke test"))["run"]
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
        for job in ("deploy-dev",):
            needs = self.ci["jobs"][job]["needs"]
            for dependency in ("changes", "backend-tests", "frontend-checks", "dependency-audit"):
                self.assertIn(dependency, needs, f"{job} must wait for {dependency}")

    def test_a_failed_or_cancelled_check_stops_the_deploy_and_a_left_out_one_does_not(self):
        for job in ("deploy-dev",):
            condition = flat(self.ci["jobs"][job]["if"])
            self.assertIn(BACKEND_DEPLOY_GUARD, condition, job)
            self.assertIn("(needs.frontend-checks.result == 'success' || needs.frontend-checks.result == 'skipped')", condition, job)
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

    def test_main_is_the_one_branch_and_requires_the_dependency_audit_and_the_three_original_checks(self):
        self.assertEqual(set(self.policy["branches"]), {"main"})
        for branch in ("main",):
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
        self.assertEqual(envs["oracle-dev"]["branches"], ["main"])
        self.assertEqual(envs["github-pages"]["branches"], ["main"])     # the prod website: published from main's runs only

    def test_the_environments_are_the_ones_the_deploy_workflow_uses(self):
        deploy = workflow("deploy-oracle.yml")
        used = flat(deploy["jobs"]["deploy"]["environment"])
        self.assertIn("oracle-${{ inputs.target }}", used)
        self.assertEqual(set(self.policy["environments"]), {"oracle-dev", "oracle-prod", "github-pages"})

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


class ProdChangesOnlyByAPromotion(unittest.TestCase):
    """promote.yml is the only way prod changes: an explicit run, by someone with write access, that takes a commit
    already on main (its CI green; promote.py), deploys its dev-approved signed release (deploy-oracle.yml) and then
    publishes the prod website built from that same commit (prod-site.yml)."""
    def setUp(self):
        self.promote = workflow("promote.yml")
        self.jobs = self.promote["jobs"]

    def test_it_is_started_by_hand_only_and_checks_by_default(self):
        self.assertEqual(set(self.promote["on"]), {"workflow_dispatch"})
        inputs = self.promote["on"]["workflow_dispatch"]["inputs"]
        self.assertIs(inputs["dry_run"]["default"], True)             # a deploy is a deliberate untick
        self.assertIs(inputs["rollback"]["default"], False)
        self.assertEqual(inputs["commit"].get("default", ""), "")    # empty: what dev runs now

    def test_the_commit_is_checked_before_anything_of_it_runs(self):
        verify = self.jobs["verify"]
        runs = flat(verify["steps"])
        self.assertIn(".github/scripts/promote.py verify", runs)
        self.assertIn("github.ref != 'refs/heads/main'", runs)       # started from main only
        self.assertNotIn("ref:", flat([s.get("with", {}) for s in verify["steps"]]))   # main's own scripts, never the commit's

    def test_the_backend_is_the_release_deploy_for_prod_of_exactly_the_checked_commit(self):
        backend = self.jobs["backend"]
        self.assertEqual(backend["uses"], "./.github/workflows/deploy-oracle.yml")
        self.assertEqual(backend["needs"], "verify")
        self.assertEqual(backend["with"]["target"], "prod")
        self.assertEqual(backend["with"]["commit"], "${{ needs.verify.outputs.commit }}")
        self.assertEqual(backend["with"]["dry_run"], "${{ inputs.dry_run }}")
        self.assertEqual(backend["with"]["rollback"], "${{ inputs.rollback }}")

    def test_the_website_follows_only_a_successful_real_backend_deploy_of_the_same_commit(self):
        site = self.jobs["site"]
        self.assertEqual(site["uses"], "./.github/workflows/prod-site.yml")
        self.assertIn("backend", site["needs"])
        self.assertIn("!inputs.dry_run", flat(site["if"]))
        self.assertEqual(site["with"]["commit"], "${{ needs.verify.outputs.commit }}")

    def test_two_promotions_never_run_at_once_and_none_is_cancelled_halfway(self):
        self.assertIs(self.promote["concurrency"]["cancel-in-progress"], False)

    def test_only_promote_yml_calls_the_prod_website_or_targets_prod(self):
        for path in WORKFLOWS.glob("*.yml"):
            text = path.read_text()
            if path.name != "promote.yml":
                self.assertNotIn("prod-site.yml", text, path.name)
                self.assertNotRegex(text, r"target:\s*prod\b", path.name)

    def test_the_deploy_workflow_cannot_be_started_by_hand_any_more(self):
        self.assertEqual(set(workflow("deploy-oracle.yml")["on"]), {"workflow_call"})


class TheDeployTakesTheReleaseCommitNotMainsTip(unittest.TestCase):
    """In a promotion run github.sha is main's tip; what is deployed is the commit being promoted."""
    def setUp(self):
        self.oracle = workflow("deploy-oracle.yml")
        self.inputs = self.oracle["on"]["workflow_call"]["inputs"]
        self.image = self.oracle["jobs"]["image"]["steps"]
        self.deploy = self.oracle["jobs"]["deploy"]

    def test_it_takes_a_commit_and_may_dry_run_or_roll_back(self):
        self.assertTrue(self.inputs["commit"]["required"])
        self.assertIs(self.inputs["dry_run"]["default"], False)
        self.assertIs(self.inputs["rollback"]["default"], False)

    def test_the_image_job_checks_the_commit_is_on_main_before_switching_to_it(self):
        names = [s.get("name", "") for s in self.image]
        on_main = next(i for i, n in enumerate(names) if n.startswith("The commit is on main"))
        switch = next(i for i, n in enumerate(names) if n.startswith("Switch to the commit"))
        tag = next(i for i, s in enumerate(self.image) if s.get("id") == "tag")
        self.assertLess(on_main, switch)
        self.assertLess(switch, tag)                                  # the tag and the release key are the commit's
        step = self.image[on_main]
        self.assertIn("merge-base --is-ancestor", step["run"])
        self.assertIn("refs/heads/main", step["run"])
        checkout = next(s for s in self.image if str(s.get("uses", "")).startswith("actions/checkout"))
        self.assertEqual(checkout["with"]["fetch-depth"], 0)
        for s in self.image + self.deploy["steps"]:
            self.assertNotIn("${{ inputs.commit }}", str(s.get("run", "")), s.get("name"))   # passed in as env, never pasted into a script

    def test_the_deploy_job_runs_the_commits_deploy_files_and_labels_the_commit(self):
        checkout = next(s for s in self.deploy["steps"] if str(s.get("uses", "")).startswith("actions/checkout"))
        self.assertEqual(checkout["with"]["ref"], "${{ inputs.commit }}")
        run = next(s for s in self.deploy["steps"] if "deploy.sh" in str(s.get("run", "")))
        self.assertEqual(run["env"]["DEPLOYED_COMMIT"], "${{ inputs.commit }}")
        self.assertNotIn("github.sha", flat(self.deploy))

    def test_an_older_commit_fails_a_prod_deploy_unless_it_is_a_rollback(self):
        guard = next(s for s in self.deploy["steps"] if s.get("id") == "guard")
        self.assertIn("!inputs.rollback", flat(guard["if"]))
        self.assertEqual(guard["env"]["COMMIT"], "${{ inputs.commit }}")   # passed in, never pasted into the script
        self.assertIn("$LIVE...$COMMIT", guard["run"])
        self.assertIn("exit 1", guard["run"])                         # prod: a stale promotion is a mistake, not a skip

    def test_a_dry_run_stops_after_the_signed_check(self):
        steps = self.deploy["steps"]
        signed = next(i for i, s in enumerate(steps) if "approved --signed" in str(s.get("run", "")))
        for s in steps[signed + 1:]:
            if s.get("name", "").startswith(("Deploy (rolls back", "Point the environment", "Approve or promote")):
                self.assertIn("!inputs.dry_run", flat(s.get("if", "")), s["name"])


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

    def test_runs_on_pull_requests_and_on_main_pushes(self):
        self.assertNotIn("if", self.job)   # always: the gate is cheap and a new advisory needs no code change
        self.assertIn("pull_request", self.ci["on"])
        self.assertEqual(self.ci["on"]["push"]["branches"], ["main"])


class AdminConsolePolicy(unittest.TestCase):
    def test_ci_builds_the_admin_site_and_runs_its_browser_test(self):
        # The admin console build and its browser test run in the unit and admin job (ci.yml).
        steps = workflow("ci.yml")["jobs"]["frontend-unit-admin"]["steps"]
        step = next(s for s in steps if "test:browser:admin" in str(s.get("run", "")))
        self.assertEqual(step["env"]["NEXT_PUBLIC_ADMIN_SITE"], "true")
        self.assertLess(next(i for i, s in enumerate(steps) if s.get("run") == "npm run typecheck"), steps.index(step))   # the admin build runs after the typecheck

    def test_the_deployed_admin_site_is_built_with_npm_run_build_so_it_gets_the_policy(self):
        jobs = workflow("deploy-frontend.yml")["jobs"]
        step = next(s for j in jobs.values() for s in j.get("steps", []) if s.get("name") == "Build the admin console (from main)")
        self.assertEqual(step["env"]["NEXT_PUBLIC_ADMIN_SITE"], "true")
        self.assertIn("npm run build", step["run"])


class TheBackendSuiteRunsEveryTestFile(unittest.TestCase):
    """The pen tests (tests/pentest_*.py) are real tests of the security rules; unittest's default pattern (test*.py) skipped them,
    so a stale one went unnoticed. And Postgres needs more than Docker's default 64 MB of shared memory, or it crashes mid-run."""

    def setUp(self):
        self.job = next(j for j in workflow("ci.yml")["jobs"].values() if "postgres" in (j.get("services") or {}))

    def test_the_pen_tests_run_in_ci(self):
        runs = " ".join(flat(s.get("run", "")) for s in self.job["steps"])
        self.assertIn("backend-tests.py 'pentest_*.py'", runs)

    def test_the_test_postgres_has_enough_shared_memory(self):
        self.assertIn("--shm-size=1g", flat(self.job["services"]["postgres"]["options"]))


class BrowserInstallDoesNotDependOnUnusedPackageSources(unittest.TestCase):
    """CI, 2026-12-13: the runner image lists Microsoft's package repository, which the browser install does not use. When that
    server refused the runner (403, "no longer signed"), apt stopped and the browser was never installed, failing jobs whose
    code was fine. Every job that installs the browser first drops that source; Ubuntu's own sources stay."""
    DROP = "Drop package sources the browser install does not use"

    def jobs_installing_the_browser(self):
        jobs = workflow("ci.yml")["jobs"]
        found = {name: job for name, job in jobs.items()
                 if any("playwright install --with-deps" in flat(s.get("run", "")) for s in job.get("steps", []))}
        self.assertGreaterEqual(len(found), 2)
        return found

    def test_each_job_drops_the_unused_sources_before_installing_the_browser(self):
        for name, job in self.jobs_installing_the_browser().items():
            with self.subTest(job=name):
                names = [s.get("name", "") for s in job["steps"]]
                runs = [flat(s.get("run", "")) for s in job["steps"]]
                install = next(i for i, r in enumerate(runs) if "playwright install --with-deps" in r)
                self.assertIn(self.DROP, names)
                self.assertLess(names.index(self.DROP), install)

    def test_the_step_removes_microsofts_source_and_keeps_ubuntus(self):
        import os, tempfile
        for name, job in self.jobs_installing_the_browser().items():
            step = next(s for s in job["steps"] if s.get("name") == self.DROP)
            with self.subTest(job=name), tempfile.TemporaryDirectory() as tmp:
                sources, bin_dir = Path(tmp, "sources.list.d"), Path(tmp, "bin")
                sources.mkdir(); bin_dir.mkdir()
                for f in ("microsoft-prod.list", "microsoft-prod.sources", "ubuntu.sources", "github_git-lfs.list"):
                    Path(sources, f).write_text("deb x y z\n")
                sudo = Path(bin_dir, "sudo"); sudo.write_text('#!/bin/sh\nexec "$@"\n'); sudo.chmod(0o755)
                env = dict(os.environ, PATH=f"{bin_dir}:{os.environ['PATH']}", APT_SOURCES=str(sources))
                result = subprocess.run(["bash", "-e", "-c", step["run"]], env=env, capture_output=True)
                self.assertEqual(result.returncode, 0, result.stderr.decode())
                self.assertEqual(sorted(p.name for p in sources.iterdir()), ["github_git-lfs.list", "ubuntu.sources"])
