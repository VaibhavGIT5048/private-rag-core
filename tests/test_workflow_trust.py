"""Who can do what in the GitHub workflows (lint, since the workflows themselves only run on GitHub).

- Every third-party action is pinned to a commit, not a tag someone can move.
- Every workflow starts read-only; a job that needs more asks for it itself.
- The runner on the VM (it can deploy dev and prod) is named by the deploy workflow only, and only runs for
  the branch that environment is built from.
- A job that runs develop's code never holds the right to publish production (Pages, OIDC) and never builds
  the artifact production serves.
"""
import re
import unittest
from pathlib import Path

import yaml

WORKFLOWS = Path(__file__).resolve().parent.parent / ".github" / "workflows"
RUNNER_LABEL = "citely-oracle"
PROD_RUNNER_LABEL = "citely-oracle-prod"


def load(path: Path) -> dict:
    return yaml.safe_load(path.read_text())


def every() -> list[tuple[Path, dict]]:
    return [(p, load(p)) for p in sorted(WORKFLOWS.glob("*.yml"))]


def steps_of(job: dict) -> list[dict]:
    return job.get("steps") or []


def checks_out(job: dict, ref: str) -> bool:
    return any(str(s.get("uses", "")).startswith("actions/checkout") and (s.get("with") or {}).get("ref") == ref for s in steps_of(job))


class PinnedActionsTests(unittest.TestCase):
    def test_every_action_is_pinned_to_a_commit(self):
        for path, workflow in every():
            for name, job in workflow["jobs"].items():
                for use in [job.get("uses", "")] + [str(s.get("uses", "")) for s in steps_of(job)]:
                    if not use or use.startswith("./"):
                        continue
                    self.assertRegex(use, r"^[\w.-]+/[\w./-]+@[0-9a-f]{40}$", f"{path.name} / {name}: {use}")


class ReadOnlyByDefaultTests(unittest.TestCase):
    def test_every_workflow_grants_nothing_but_reading_at_the_top(self):
        for path, workflow in every():
            granted = workflow.get("permissions")
            self.assertIsNotNone(granted, f"{path.name} has no top-level permissions block (GitHub's default may be wider)")
            writes = {k: v for k, v in (granted or {}).items() if v != "read"}
            allowed = {}
            self.assertEqual(writes, allowed, path.name)


class RunnerTests(unittest.TestCase):
    def test_only_the_deploy_workflow_names_the_runner(self):
        for path, _ in every():
            if path.name != "deploy-oracle.yml":
                self.assertNotIn(RUNNER_LABEL, path.read_text(), path.name)      # also covers the prod label (it starts with this one)
                self.assertNotIn(PROD_RUNNER_LABEL, path.read_text(), path.name)

    def test_dev_and_prod_deploy_on_different_runners_that_can_never_be_swapped(self):
        job = load(WORKFLOWS / "deploy-oracle.yml")["jobs"]["deploy"]
        runs_on = " ".join(str(job["runs-on"]).split())
        self.assertIn("inputs.target == 'prod'", runs_on)
        prod_part, dev_part = runs_on.split("||")
        self.assertIn(PROD_RUNNER_LABEL, prod_part)
        self.assertNotIn(f"'{RUNNER_LABEL}'", prod_part.replace(PROD_RUNNER_LABEL, ""))   # prod never names the dev label
        self.assertIn(RUNNER_LABEL, dev_part)
        self.assertNotIn(PROD_RUNNER_LABEL, dev_part)

    def test_the_deploy_job_runs_only_for_the_branch_its_environment_is_built_from(self):
        job = load(WORKFLOWS / "deploy-oracle.yml")["jobs"]["deploy"]
        self.assertIn(RUNNER_LABEL, str(job["runs-on"]))
        self.assertIn(PROD_RUNNER_LABEL, str(job["runs-on"]))
        condition = " ".join(str(job["if"]).split())
        self.assertIn("(inputs.target == 'dev' && github.ref == 'refs/heads/develop')", condition)     # dev only from develop
        self.assertIn("(inputs.target == 'prod' && github.ref == 'refs/heads/main')", condition)       # prod only from main
        self.assertTrue(condition.startswith("github.event_name != 'pull_request' &&"), condition)
        self.assertEqual(condition.count("github.ref"), 2)                                              # no other way in


class DeployByDigestTests(unittest.TestCase):
    def setUp(self):
        self.workflow = load(WORKFLOWS / "deploy-oracle.yml")

    def test_the_image_job_records_the_digest_of_what_it_found_or_built(self):
        self.assertIn("digest", self.workflow["jobs"]["image"]["outputs"])

    def test_the_deploy_uses_that_digest_not_the_movable_tag(self):
        deploy = next(s for s in steps_of(self.workflow["jobs"]["deploy"]) if "deploy.sh" in str(s.get("run", "")))
        self.assertIn("@", deploy["run"])
        self.assertIn("DIGEST", deploy["run"])
        self.assertNotRegex(deploy["run"], r'IMAGE:\$TAG"')

    def test_prod_refuses_an_image_whose_tag_no_longer_points_at_what_ran_on_dev(self):
        text = (WORKFLOWS / "deploy-oracle.yml").read_text()
        self.assertIn("-devok", text)
        self.assertRegex(text, r"differs from the one that ran on dev")


class FrontendTrustTests(unittest.TestCase):
    def setUp(self):
        self.jobs = load(WORKFLOWS / "deploy-frontend.yml")["jobs"]

    def publish_rights(self, job: dict) -> set[str]:
        return {k for k, v in (job.get("permissions") or {}).items() if k in ("pages", "id-token") and v == "write"}

    def test_a_job_that_runs_develops_code_cannot_publish_production(self):
        for name, job in self.jobs.items():
            if checks_out(job, "develop"):
                self.assertEqual(self.publish_rights(job), set(), name)

    def test_the_job_that_builds_what_production_serves_never_runs_develops_code(self):
        for name, job in self.jobs.items():
            if any(str(s.get("uses", "")).startswith("actions/upload-pages-artifact") for s in steps_of(job)):
                self.assertFalse(checks_out(job, "develop"), name)
                self.assertTrue(checks_out(job, "main"), name)

    def test_the_cloudflare_publish_token_is_not_in_the_job_that_builds_production(self):
        for name, job in self.jobs.items():
            if checks_out(job, "main"):
                self.assertFalse("CLOUDFLARE_PAGES_TOKEN" in yaml.safe_dump(job), f"{name} holds the Cloudflare token")

    def test_only_the_job_that_publishes_pages_may_write_pages(self):
        writers = [n for n, j in self.jobs.items() if self.publish_rights(j)]
        self.assertEqual(len(writers), 1)
        self.assertTrue(any("deploy-pages" in str(s.get("uses", "")) for s in steps_of(self.jobs[writers[0]])))
        self.assertFalse(any(str(s.get("uses", "")).startswith("actions/checkout") for s in steps_of(self.jobs[writers[0]])))

    def test_admin_build_fails_when_the_production_api_is_missing(self):
        step = next(s for job in self.jobs.values() for s in steps_of(job) if s.get("name") == "Build the admin console (from develop)")
        self.assertIn('x.id==="prod"', step["run"])
        self.assertIn('^https:', step["run"])
        self.assertIn("process.exit(1)", step["run"])

    def test_hack_is_the_only_frontend_build_asking_for_bearer_sessions(self):
        text = (WORKFLOWS / "deploy-frontend.yml").read_text()
        self.assertEqual(text.count("NEXT_PUBLIC_SESSION_TRANSPORT: bearer"), 1)


class ProvenanceTests(unittest.TestCase):
    """Pull requests never publish an image; the image a deploy runs carries a signed statement that our
    build made it, and prod checks that statement before anything is deployed."""

    def pull_request_jobs(self):
        return {n: j for n, j in load(WORKFLOWS / "ci.yml")["jobs"].items() if "uses" not in j}

    def test_no_pull_request_job_can_write_packages(self):
        ci = load(WORKFLOWS / "ci.yml")
        self.assertIn("pull_request", ci.get("on", ci.get(True)))
        for name, job in ci["jobs"].items():
            if name.startswith("deploy-"):
                continue       # reusable-workflow calls: gated to pushes on develop and main
            self.assertNotEqual((job.get("permissions") or {}).get("packages"), "write", name)

    def test_the_ci_image_job_never_pushes_and_never_writes_the_registry_cache(self):
        job = load(WORKFLOWS / "ci.yml")["jobs"]["image"]
        text = yaml.safe_dump(job)
        self.assertNotIn("docker push", text)
        for step in steps_of(job):
            self.assertNotIn("cache-to", step.get("with") or {}, step.get("name"))
            self.assertNotEqual((step.get("with") or {}).get("push"), True)

    def test_the_deploy_jobs_that_call_the_workflow_only_run_for_pushes(self):
        for name in ("deploy-dev", "deploy-prod"):
            self.assertIn("github.event_name == 'push'", " ".join(str(load(WORKFLOWS / "ci.yml")["jobs"][name]["if"]).split()))

    def image_job(self):
        return load(WORKFLOWS / "deploy-oracle.yml")["jobs"]["image"]

    def test_the_image_job_attests_the_digest_with_exactly_the_two_extra_permissions(self):
        job = self.image_job()
        self.assertEqual(job["permissions"], {"contents": "read", "packages": "write", "id-token": "write", "attestations": "write"})
        attest = next(s for s in steps_of(job) if str(s.get("uses", "")).startswith("actions/attest-build-provenance@"))
        self.assertIn("digest", attest["with"]["subject-digest"])
        self.assertTrue(attest["with"]["push-to-registry"])
        self.assertEqual(attest.get("if"), "inputs.target == 'dev'")

    CALLERS = {("ci.yml", "deploy-dev"), ("ci.yml", "deploy-prod")}   # reusable-workflow calls: they must grant what the callee asks

    def test_the_deploy_callers_grant_what_the_image_job_asks_for_and_only_run_on_pushes(self):
        """A called workflow cannot ask for more than its caller allows, or the whole run fails to start."""
        jobs = load(WORKFLOWS / "ci.yml")["jobs"]
        asked = self.image_job()["permissions"]
        for name in ("deploy-dev", "deploy-prod"):
            granted = jobs[name]["permissions"]
            for permission, level in asked.items():
                self.assertEqual(granted.get(permission), level, f"{name} must grant {permission}: {level}")
            self.assertIn("github.event_name == 'push'", " ".join(str(jobs[name]["if"]).split()))

    def test_only_the_image_job_may_write_attestations(self):
        for path, workflow in every():
            for name, job in workflow["jobs"].items():
                if (path.name, name) == ("deploy-oracle.yml", "image") or (path.name, name) in self.CALLERS:
                    continue
                perms = job.get("permissions") or {}
                self.assertNotIn(perms.get("attestations"), ("write",), f"{path.name}/{name}")
                if path.name in ("ci.yml", "deploy-oracle.yml"):
                    self.assertNotEqual(perms.get("id-token"), "write", f"{path.name}/{name}")

    def test_prod_verifies_the_attestation_before_the_deploy_job_can_start(self):
        workflow = load(WORKFLOWS / "deploy-oracle.yml")
        job = workflow["jobs"]["image"]
        names = [s.get("name", "") for s in steps_of(job)]
        verify = next(s for s in steps_of(job) if "gh attestation verify" in str(s.get("run", "")) and s.get("if") == "inputs.target == 'prod'")
        self.assertIn("--owner VaibhavGIT5048", verify["run"])
        self.assertIn("oci://$IMAGE@$DIGEST", verify["run"])
        self.assertLess(steps_of(job).index(verify), len(names))
        self.assertIn("image", workflow["jobs"]["deploy"]["needs"] if isinstance(workflow["jobs"]["deploy"]["needs"], list) else [workflow["jobs"]["deploy"]["needs"]])
        digest_at = next(i for i, s in enumerate(steps_of(job)) if s.get("id") == "digest")
        self.assertGreater(steps_of(job).index(verify), digest_at)

    def test_dev_reuses_an_existing_image_only_if_its_attestation_verifies(self):
        step = next(s for s in steps_of(self.image_job()) if s.get("id") == "exists")
        self.assertIn("gh attestation verify", step["run"])


if __name__ == "__main__":
    unittest.main()


class ProductionCorsTests(unittest.TestCase):
    """The old Azure backend deploy (deploy-backend.yml) still names the production origins: no plain http and no
    retired GitHub Pages address may be allowed for production."""

    def test_the_azure_production_origins_are_https_citelyapp_only(self):
        text = (WORKFLOWS / "deploy-backend.yml").read_text()
        line = next(l for l in text.splitlines() if "CORS_ALLOWED_ORIGINS=" in l and "'production'" in l)
        self.assertNotIn("github.io", line)
        self.assertNotIn("http://citelyapp.tech", line)
        self.assertIn("https://citelyapp.tech", line)


class EachSiteHasItsOwnSignInKeys(unittest.TestCase):
    """Today's shared settings (GOOGLE_CLIENT_ID, TURNSTILE_SITE_KEY) are the DEV values. The prod website build reads its
    own (PROD_GOOGLE_CLIENT_ID, PROD_TURNSTILE_SITE_KEY) when they are set and falls back to the shared ones until then;
    the dev build reads the shared ones (or its own DEV_ ones)."""

    def build_env(self, client_var):
        for job in load(WORKFLOWS / "deploy-frontend.yml")["jobs"].values():
            for step in steps_of(job):
                env = step.get("env") or {}
                if env.get("NEXT_PUBLIC_GITHUB_CLIENT_ID") == "${{ vars.%s }}" % client_var:
                    return env
        self.fail(f"build step for {client_var} not found")

    def test_prod_prefers_its_own_google_client_and_turnstile_widget(self):
        env = self.build_env("PROD_GITHUB_CLIENT_ID")
        self.assertEqual(env["NEXT_PUBLIC_GOOGLE_CLIENT_ID"], "${{ vars.PROD_GOOGLE_CLIENT_ID || vars.GOOGLE_CLIENT_ID }}")
        self.assertEqual(env["NEXT_PUBLIC_TURNSTILE_SITE_KEY"], "${{ vars.PROD_TURNSTILE_SITE_KEY || vars.TURNSTILE_SITE_KEY }}")

    def test_dev_prefers_its_own_google_client_and_turnstile_widget(self):
        env = self.build_env("DEV_GITHUB_CLIENT_ID")
        self.assertEqual(env["NEXT_PUBLIC_GOOGLE_CLIENT_ID"], "${{ vars.DEV_GOOGLE_CLIENT_ID || vars.GOOGLE_CLIENT_ID }}")
        self.assertEqual(env["NEXT_PUBLIC_TURNSTILE_SITE_KEY"], "${{ vars.DEV_TURNSTILE_SITE_KEY || vars.TURNSTILE_SITE_KEY }}")
