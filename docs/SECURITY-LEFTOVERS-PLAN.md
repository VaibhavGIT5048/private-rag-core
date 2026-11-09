# Security work still open (after phases 1 to 4)

Written 5 November 2026 for the owner and Codex. Each story is a self-contained brief: why it matters, the files to
read first, the steps, the test to write first, and what "done" means. Status checked against the repo today.

## Ground rules for every story

- Failing test first (unit and, where it applies, browser or integration). Watch it fail for the right reason, then fix.
- Commit locally on a branch from `develop`. **Do not push, open a PR, merge or deploy** until the owner says go.
- Never add Claude, Codex or Co-Authored-By lines to commits or PRs. Stage explicit paths only.
- Never commit `PROJECT_DOCUMENTATION.txt` or `docs/ORACLE-MIGRATION-HANDOFF-2026-10-25.txt` (the owner's files).
- The hack environment is out of scope.
- Run the full backend suite (`.venv/bin/python -m pytest tests -q -p no:cacheprovider`) and the full browser suite
  once when the story is complete, not per commit.

## Already done (do not redo)

- **Admin Capacity Guide** is built and merged (`lib/capacity.mjs`, `components/Admin.tsx` `CapacityGuide`, its unit
  test and browser test). The handoff's section 10 still says "not built": update that section, nothing else.
- Phases 1 to 3 are on develop. Phase 4 is on develop; its dev deploy (PR #169) succeeded and hack's backend was
  redeployed.

---

## S1. Audit tools in CI (`pip-audit` and `npm audit`)

**Owner decision:** none. **Owner work:** none. **Codex:** all of it.

**Why.** Phase 3 of the plan says dependency audits are added to CI. They are not there. A known-vulnerable package is
the easiest way in.

**Read first.** `.github/workflows/ci.yml` (the jobs `backend-tests` and `frontend-checks`), `requirements-api.txt`,
`Citely-Modernist-Next-Final/package.json` and `package-lock.json`.

**Steps.**
1. Add a job `dependency-audit` to `ci.yml` that runs on pull requests and on pushes to `develop` and `main`.
   - Python: `pip install pip-audit` then `pip-audit -r requirements-api.txt --strict`.
   - Node: in `Citely-Modernist-Next-Final`, `npm audit --omit=dev --audit-level=high`.
2. Allowlist for known exceptions: `security/audit-allowlist.json`, one entry per accepted finding, with `id`, `reason`,
   `expires` (a date). A short script reads it and removes the allowlisted ids from the audit output; an entry past its
   `expires` date fails the job.
3. The job needs no secrets and only `contents: read`.

**Tests first.**
- `tests/test_ci_pipeline.py`: the workflow contains both audit commands, and the job has `permissions: contents: read`.
- A unit test for the allowlist reader: an expired entry fails; an entry without a reason fails; a valid one passes.

**Done when.** The job runs green on a branch, every current high or critical finding is either fixed or allowlisted
with a reason and an expiry, and the list is written in the PR description.

---

## S2. Mistral OCR: keep it or turn it off

**Owner decision needed:** choose (a) or (b) below before Codex starts. **Codex:** the implementation for the choice.

**Why.** Mistral OCR receives whole PDFs and images that users upload. `docs/DATA-FLOWS.md` lists it, but the privacy
policy (`Citely-Modernist-Next-Final/lib/privacyPolicy.ts`, "Where it goes") does not name Mistral. Plan item 3.6. That
is a promise we currently break.

**Read first.** `APP/parsers/router.py` and `APP/parsers/adapters.py` (where Mistral is called), `docs/DATA-FLOWS.md`
(the Mistral rows), `lib/privacyPolicy.ts`, `APP/main.py` (`PRIVACY_POLICY_VERSION`).

**Option (a): keep Mistral.**
1. Name Mistral OCR in the policy's "Where it goes" section: what it receives (whole files), why (scanned and image text),
   and that it is only used when local extraction is too weak.
2. Bump `PRIVACY_POLICY_VERSION` from `1.3` to `1.4` in `APP/main.py` and `deploy/oracle/settings/dev.env`,
   `prod.env`. Every signed-in user is asked to accept again: tell the owner before the deploy.
3. Update the bump test (`tests/test_privacy_version.py` checks the four places agree).
4. Add a test: every parser vendor in `router.py` / `adapters.py` is named in the policy text.

**Option (b): turn Mistral off.**
1. In `router.py`, `.jpg .jpeg .webp` go to Azure Document Intelligence only, with Mistral never called.
2. Test first: with `MISTRAL_API_KEY` set, a jpg upload never calls the Mistral adapter (mock it and assert it is not
   called).
3. Measure the quality cost on a small set of scanned images before merging (say so in the PR).
4. Update `docs/DATA-FLOWS.md` to remove the Mistral rows. The policy can stay as it is, since Mistral is then gone.

**Done when.** The chosen option is in code, the policy test (a) or the router test (b) is green, and DATA-FLOWS matches.

---

## S3. Runner split: one runner user per environment

**Owner work (VM, you run these):**
1. Create a second Linux user, for example `github-runner-prod`, with the docker group and no sudo.
2. Register a second GitHub Actions runner for the same repository under that user, with the label `citely-oracle-prod`.
3. Move `/opt/citely/env/prod` and the prod secrets to that user (`sudo chown -R github-runner-prod:github-runner-prod`).
4. Install the second runner as a service (`sudo ./svc.sh install github-runner-prod`).

**Codex work (after step 4 is confirmed by the owner):**
1. In `.github/workflows/deploy-oracle.yml`, the `deploy` job uses `runs-on` with the label `citely-oracle-prod` when
   the target is prod, and `citely-oracle` for dev. The dev and prod jobs can then never share a runner.
2. `deploy/oracle/deploy.sh` must not read or write `/opt/citely/env/prod` from the dev runner.
3. Update the workflow lint in `tests/test_ci_pipeline.py`: the runner label appears only in `deploy-oracle.yml`, and
   the prod deploy names the prod label. The existing test `test_only_the_deploy_workflow_names_the_runner` needs the
   new label added to its rule.

**Read first.** `deploy/oracle/README.md` (the runner setup section), `deploy-oracle.yml`, `deploy.sh`.

**Done when.** A dev deploy runs on the dev runner, a prod deploy on the prod runner, and the lint covers both labels.

**Caveat.** The owner must confirm the VM steps before Codex changes the workflow, or the prod deploy will wait for a
runner that does not exist.

---

## S4. Build provenance, and no image pushes from pull requests

**Owner check:** one real GitHub run (the attestation can't be proven locally). **Codex:** the code.

**Why.** Plan item 3.10. A pull request's job can push image tags to the registry, and the deploy trusts the tag. Someone
with write access could push `content-X-arm64` and `content-X-arm64-devok` together, so prod's check (the `-devok` tag
matches) only catches accidental tag moves. Deploys already use the digest; the attestation proves the digest came from
our build.

**Read first.** `.github/workflows/ci.yml` (the `image` job, and its `cache-to` and `docker push` steps; these run for
pull requests too), `.github/workflows/deploy-oracle.yml` (the `image` job, the `Record the image's digest` step and the
prod checks), `deploy/oracle/deploy.sh`.

**Steps.**
1. In `ci.yml`, a pull request builds and checks the image but **never pushes it** and never writes the registry cache.
   Gate the `docker push` and the `cache-to` on `github.event_name == 'push'` (only develop and main push).
2. In `deploy-oracle.yml`'s image job, after the push, add `actions/attest-build-provenance` for the pushed digest. Give
   that job `id-token: write` and `attestations: write` only (every other job keeps `contents: read`).
3. In the prod path, before `deploy.sh`, run `gh attestation verify oci://$IMAGE@$DIGEST --owner VaibhavGIT5048` and fail
   the deploy if it does not verify. The dev path can stay as it is for now; say so in the PR.

**Tests first.**
- `tests/test_workflow_trust.py`: no job triggered by `pull_request` has `packages: write`, and the `docker push` line
  sits behind a `push` condition.
- The attestation step exists in the image job, with exactly the two extra permissions.
- The prod deploy has the verify step before the `deploy.sh` step.

**Done when.** The workflow lint passes, and the owner has seen one green develop run that attests the image and one
prod dry run that verifies it (the prod run can be a dispatch with a verified existing digest).

---

**Outcome (9 November 2026).** Steps 1 (pull requests never push) is built. Steps 2 and 3 (build attestation, and prod verifying it) could not
work: on the first real run GitHub answered "Feature not available for user-owned private repositories. To enable this feature, please
make this repository public." So no job asks for `id-token` or `attestations`, and the dev deploy always builds the image it ships (it no
longer reuses an existing tag, since nothing could prove who pushed it). The remaining controls are: pull requests cannot push, only
develop and main workflows hold `packages: write`, deploys use the digest, and prod refuses a digest that is not the one that ran on dev.
Revisit if the repository moves to an organisation on a plan that offers attestations (or `cosign` with a repository key could be added).

---

## S5. Admin console Content-Security-Policy

**Owner decision:** none. **Codex:** the whole plan in `docs/ADMIN-CSP-PLAN.md`.

**Why.** The admin site (`admin.citelyapp.tech`) can approve accounts and change limits on prod, and it has no CSP at
all. The workspace has one (phase 3). The plan has the measurements (8 inline scripts on the home page, 0 inline event
handlers) and the approach: SHA-256 hashes written into each page after the build, by a script like
`scripts/add-csp.mjs`, plus `frame-ancestors` as a Cloudflare Pages header.

**Read first.** `docs/ADMIN-CSP-PLAN.md` in full, `scripts/add-csp.mjs`, `lib/csp.mjs`, `public/_headers`,
`tests/browser/csp.spec.ts` (the workspace version to copy from), `app/layout.tsx` and `app/page.tsx` (the admin variant).

**Steps (from the plan).**
1. Post-build script: for each admin HTML file, hash each inline `<script>` and write a CSP meta with those hashes.
2. Fail the build if any inline script is not covered.
3. Serve `frame-ancestors 'none'` and `X-Frame-Options: DENY` as headers for the admin Pages project.
4. Check the risks in the plan before writing the policy: runtime inline scripts (hash drift), Google sign-in's script,
   Turnstile (not on the admin site), dev-only `unsafe-eval` (production builds only).

**Tests first.** Unit tests for the hash function and the coverage check; a build test with a fixture page that has an
uncovered inline script (the build must fail); a browser test that every admin section loads with no CSP violation in
the console, on the admin variant build.

**Done when.** The definition of done in `docs/ADMIN-CSP-PLAN.md` holds, and the PR lists what is accepted
(`style-src 'unsafe-inline'`, and that a compromised first-party file still has the admin's session).

---

## S6. Suspended accounts can sign out

**Owner decision:** none. **Codex:** small, code only.

**Why.** A suspended account gets 403 on `/auth/logout`, so its session is never revoked on the server. Its cookie stays
valid until it expires. The account is blocked anyway, but if it is reinstated, the old session comes back.

**Read first.** `APP/auth/service.py` (`account_block`, `ACCOUNT_OPEN_PATHS`, `_authenticate`, `revoke_session`),
`APP/main.py` (the `/auth/logout` route).

**Steps.**
1. Let `/auth/logout` pass the suspension check for the presented session only: the route must still require a valid
   token and must revoke exactly that token. It must not let a suspended account do anything else.
2. Keep every other route blocked for suspended accounts.

**Tests first.** `tests/test_session_cookie.py`: a suspended account with a valid cookie calls `/auth/logout` and gets 200;
the same cookie then gets 401 on `/me`; a suspended account calling `/documents` still gets 403.

**Done when.** The test passes, and the full backend suite is green.

---

## S7. Sunset date for the legacy trusted-browser body credential

**Owner decision needed:** the sunset date (for example 31 January 2027). **Codex:** the implementation.

**Why.** The trusted-browser credential moved to an HttpOnly cookie in phase 4. The server still accepts an old copy sent
in the sign-in body (`trusted_browser` and `trusted_browsers` in `APP/main.py`) with no end date. A stolen copy from an
old browser still skips the emailed code for 30 days.

**Read first.** `APP/main.py` (`_sign_in`, `trusted_browser_token`, the login code route), `APP/accounts/access_control.py`
(`trusted_browser_token`, `browser_is_trusted`), `APP/schemas.py` (`AuthTokenResponse.trusted_browser`).

**Steps.**
1. Add a constant `LEGACY_TRUST_SUNSET` (a date) in `APP/accounts/access_control.py`, read from an environment variable
   with that default.
2. Before the sunset, accept the body credential and log each use as an event (`auth.legacy_trust_used`) with no personal
   data; after the sunset, ignore the body credential.
3. Count the events in the admin console or the logs before the sunset, so the owner knows whether anyone still uses it.

**Tests first.** A body credential is accepted before the sunset and logged; after the sunset (use a patched date) it is
ignored and the user is asked for the emailed code.

**Done when.** The test passes, the sunset date is written into the PR, and the owner has set it.

---

## S8. Phase 4 to prod

**Owner decision:** the go to promote. **Codex:** the dev checklist first.

**Steps.**
1. Codex runs `docs/DEV-TEST-PHASES-1-4.md` against dev. Accounts and access: `docs/DEV-TEST-ACCOUNTS.md`.
2. Record the results in `docs/DEV-TEST-RESULTS-PHASE-1-4.md` (a table: check, result, evidence; never record secrets).
3. Any failure: a fix goes through the normal test-first flow on a branch, then a new dev deploy, then the checklist again
   for the affected rows.
4. The owner says go. The prod promotion uses the image already tested on dev (the `-devok` tag, and the digest once S4
   is in).
5. The privacy policy (version 1.3) must be live on prod before Cloudflare is in front of prod (S9).

**Done when.** The checklist has no FAIL rows (NOT RUN rows listed with reasons), and prod runs the commit the owner
approved, with `/health` reporting it.

---

## S9. Cloudflare in front of the API

**Owner work first, then Codex.** `docs/CLOUDFLARE-FRONT.md` has the full steps.

**Owner (DNS and firewall):**
1. Copy every record from the registrar to Cloudflare before the nameserver change (the table in section 1 of the guide),
   including any MX records if email forwarding is added (`docs/DEV-TEST-ACCOUNTS.md`, Option C).
2. Move the nameservers; check the GitHub Pages site, the Cloudflare Pages sites, and a sign-in email (DMARC must pass).
3. Proxy only the API names (`api.` and `dev-api.`), with SSL "Full (strict)".
4. Restrict the Oracle VM's ports 80 and 443 to Cloudflare's ranges (`deploy/oracle/cloudflare-ips.txt`).

**Codex (after step 4 is confirmed):**
1. Set `CF=on` for `dev` in `deploy/oracle/deploy.sh`, on a branch, with the existing edge tests passing
   (`CITELY_TEST_DOCKER=1 .venv/bin/python -m pytest tests/test_cloudflare_edge.py`).
2. After the dev deploy, check: a request straight to the VM address is refused with 403; the same request through
   Cloudflare works; sign-in works and the rate limits see separate visitors.
3. Repeat for prod only after S8 and the owner's go.

**Done when.** Both API names are proxied, the VM refuses direct traffic, and the checks pass on dev and then prod.

---

## S10. Owner-only items

These are not code. Codex does not touch them.

- **Datadog:** install the API key on the VM as `/opt/citely/datadog.env` (mode 600, line `DD_API_KEY=...`), run
  `deploy/oracle/monitoring.sh up`, then apply the alerts from a machine with the keys:
  `DD_API_KEY=... DD_APP_KEY=... CITELY_ALERT_HANDLE=... python scripts/datadog_monitors.py --apply`. The account is on the US5 site (`us5.datadoghq.com`), which is what the repo uses.
- **DMARC:** confirm `_dmarc.citelyapp.tech` is `p=quarantine` in public DNS (`dig +short TXT _dmarc.citelyapp.tech`).
  Move to `p=reject` after two weeks of clean reports.
- **Hack:** redeployed on 5 November with `ALLOW_BEARER_LOGIN`. Nothing further unless hack's sign-in breaks.

---

## Not in this list

- **Strix testing.** The plan says it comes only after phases 1 to 4 and the stories above are closed. Start it then.
- **Prod framing.** GitHub Pages cannot send headers, so the prod site can be framed. It closes when prod is served
  through Cloudflare (S9).

## Suggested order

1. S1 and S6 (code only, no decision)
2. The S2 decision, then S2
3. S4, then S5 (the admin CSP, the largest)
4. S3 and S9 (owner-led, Codex follows)
5. S8 (prod promotion), then Strix testing
