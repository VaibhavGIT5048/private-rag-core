# Security work still open (after phases 1 to 4)

Written 5 November 2026 for the owner and Codex. Each item is a story: what, why, the fix, the test first, and who
does it. Status is from the repo and the handoff, checked today.

## Already done (not stories any more)

- **Admin Capacity Guide.** Built and merged (`lib/capacity.mjs`, `components/Admin.tsx` `CapacityGuide`, unit test,
  browser test). `docs/ORACLE-MIGRATION-HANDOFF-2026-10-25.txt` section 10 still says "NOT BUILT YET": that section is
  out of date and should be updated.
- Phases 1 to 3 on develop; phase 4 on develop, dev deploy in progress (PR #169 merged).

## Stories

### S1. Audit tools in CI (`pip-audit` and `npm audit`) — Codex
- **Why:** dependency vulnerabilities. Plan phase 3 says these are added in phase 3; they are not there yet.
- **Fix:** a CI job that runs `pip-audit -r requirements-api.txt` and `npm audit --omit=dev` in
  `Citely-Modernist-Next-Final`. Fails on high or critical. Known exceptions in a reviewed allowlist file, each with a reason
  and an expiry date.
- **Test first:** a unit test that the workflow contains both commands and that the allowlist entries have a reason and
  an expiry in the future (fixture with an expired entry must fail).
- **Done when:** the job runs green on develop, and the first findings are triaged (fixed or allowlisted with a reason).

### S2. Mistral OCR: policy decision — owner decides, Codex implements
- **Why:** `docs/DATA-FLOWS.md` and the privacy policy: Mistral OCR receives whole PDFs and images, and the policy does not
  name Mistral (plan item 3.6).
- **Options:**
  - **(a) Keep it:** name Mistral in the policy's "Where it goes" section, bump `PRIVACY_POLICY_VERSION` to 1.4 (every
    user is asked to accept again), update `docs/DATA-FLOWS.md`. A test checks every parser vendor is named in the policy.
  - **(b) Turn it off:** set the router to skip Mistral; `.jpg .jpeg .webp` go to Azure Document Intelligence only. Check
    the quality cost on scanned images first.
- **Owner decision needed:** (a) or (b).
- **Test first:** the vendor-named test (a), or the router test that Mistral is never called (b).

### S3. VM runner: one runner user per environment — owner (VM work)
- **Why:** plan item 3.8. One `github-runner` user with the docker group can deploy both dev and prod.
- **Fix:** a second runner user (for example `github-runner-prod`) with its own registration and secrets folder; the prod
  deploy job uses that label only. The workflow lint already stops other workflows using the runner label
  (`tests/test_ci_pipeline.py`).
- **Owner steps:** create the user, register a second runner with label `citely-oracle-prod`, move `/opt/citely/env/prod`
  to that user's ownership. Codex then changes `deploy-oracle.yml` and the lint, test first.

### S4. Build provenance and no PR image pushes — Codex, with an owner check on a real run
- **Why:** plan item 3.10. A pull request's job pushes image tags, and the deploy trusts tags. A repo writer can push
  `content-X-arm64` and `content-X-arm64-devok` together, so prod's check only catches accidental moves.
- **Fix:**
  - Pull request jobs never push to the registry (they build and check only).
  - The image job writes an attestation with `actions/attest-build-provenance` (needs `id-token: write` and
    `attestations: write` on that job only).
  - Prod deploy verifies the attestation (`gh attestation verify`) for the exact digest before deploying.
- **Test first:** workflow lint: no PR-triggered job has `packages: write`; the attestation step exists; prod job runs the
  verify step before deploy.
- **Caveat:** the attestation can only be checked on a real GitHub run. It is proven on dev's first run, not locally.

### S5. Admin console CSP — Codex (plan in `docs/ADMIN-CSP-PLAN.md`)
- **Why:** the admin site has no CSP; it is the most valuable target.
- **Done when:** the plan's definition of done holds.

### S6. Suspended accounts can sign out — Codex (small)
- **Why:** a suspended account gets 403 on `/auth/logout`, so its session is never revoked on the server (review finding,
  accepted until now).
- **Fix:** let `/auth/logout` through the suspension check for the account's own session only, and revoke it.
- **Test first:** suspended account with a valid session calls logout: 200, then the same cookie gets 401.

### S7. Trusted-browser credential: move the rest out of reach — Codex (decide with owner)
- **Why:** legacy JSON `trusted_browser` and `trusted_browsers` are still accepted with no end date (review note).
- **Fix:** a sunset date: accept the body credential until a fixed date, log each use, then remove.
- **Owner decision:** the sunset date.

### S8. Phase 4 to prod — owner go, after the dev checklist
- Codex runs `docs/DEV-TEST-PHASES-1-4.md` (accounts: `docs/DEV-TEST-ACCOUNTS.md`).
- Owner merges the prod promotion; prod deploy uses the `-devok` image.
- Before prod: the privacy policy says Cloudflare sees API traffic. That must be live (policy 1.3 is already in phase 4).

### S9. Cloudflare in front of the API — owner (DNS), then Codex (`CF=on`)
- `docs/CLOUDFLARE-FRONT.md`. Owner moves the zone, copies every record (including MX if email forwarding is added),
  restricts the VM firewall, then Codex sets `CF=on` on dev, then prod.

### S10. Observability and owner-only items — owner
- Datadog key on the VM and alert apply (`deploy/oracle/monitoring.sh`, `scripts/datadog_monitors.py`).
- DMARC: confirm `p=quarantine` is live in public DNS; move to `p=reject` after clean reports.
- Hack's backend redeploy with `ALLOW_BEARER_LOGIN` (done 5 November).

## Not in the security list

- Strix testing: the plan says it comes only after all phases are done. Start it after S1 to S9 are closed.
- Prod framing: GitHub Pages cannot send headers, so prod can be framed. Closes when prod is served through Cloudflare (S9).

## Suggested order

1. S1 (no decision needed), S6 (small, code only)
2. S2 decision, then S2 implementation
3. S4, then S5 (the admin CSP, the largest)
4. S3 and S9 (owner-led)
5. S8 (prod promotion), then Strix testing
