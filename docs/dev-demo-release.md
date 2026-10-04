# Dev release: interactive workspace demo and approval-only access

Target: `develop` only. Feature branch: `feat/citely-demo-access`.
Base reviewed: `dcf6a61e18fe097ce641dd48757d175f93edfab9`.
Production source before release: `46a53f51a09cdd34065d095a35602465cee2c72e` (`main`).

## Scope

This release includes the full reviewed preview: the actual workspace demo with bundled original files and a local-only bridge; approval-request form and backend account-creation gate; existing-member signin; the supplied 82-second video with manual sound-on playback and looping; responsive public-page sizing. It is not only the latest demo component.

No workflow, DNS, approved logo or production-branch edits. Existing develop-triggered Pages deployment builds dev from develop and production from main. The backend workflow deploys the access gate to staging only. Production backend deployment remains manual and is not requested.

## Validation before push

- Backend: 259 tests passed using the repository's Python environment. An initial attempt with system Python lacked the repository dependencies; this was an environment issue, resolved by using the existing virtualenv.
- Frontend unit tests: 70 passed.
- Full preview browser suite: 126 passed, 7 skipped (five live integration cases and two delivery cases in no-send preview mode).
- Release-mode build with preview mode disabled: passed.
- Release-mode affected browser checks: all 23 cases passed across the first run and the final form rerun. Four form assertions initially checked a counter too early; they now wait for the asynchronous response. Final form rerun: 7/7 passed.
- TypeScript and diff whitespace checks passed.
- Sample demo tests confirm original DOCX/XLSX/PPTX viewers, precise citations, uploads simulated locally, notes/history/restore, persisted/deleted annotations, back/home navigation, reset isolation, themes and mobile layouts.
- No live API bridge loaded or external requests observed in sample-demo interactions.

## Staging configuration

Owner confirmed the demo-request inbox. `CITELY_DEMO_RECIPIENT` is configured on `rag-api-staging`; no production environment variables were changed. Existing ACS sender/connection settings remain intact. The address is server-side configuration, not a frontend recipient parameter.

An empty `CITELY_APPROVED_EMAILS` allows existing accounts but denies new self-service accounts. To approve a new user, add their exact email to that staging setting and privately provide `/dev/signin/?mode=signin` for verified Google/GitHub sign-in. Removing an allowlist entry does not revoke an existing account.

The interactive demo at `/dev/demo.html` never submits questions or files to the backend. The separate `/dev/try-demo/` form intentionally submits access requests to staging in a release build. No actual test email was sent as part of these checks; inbox delivery remains unverified. The existing privacy policy remains noindex pending content approval before production rollout.

## Delivery tracking

- [x] Review complete develop-relative change set and deployment workflow.
- [x] Confirm request inbox and configure staging recipient.
- [x] Run local release checks.
- [ ] Push feature branch and open PR into develop.
- [ ] Wait for PR CI, merge into develop, and verify automatic deployments.
- [ ] Inspect deployed demo and confirm main did not move.

The PR and GitHub Actions runs are the authoritative records of the final merge/deployment status. No production promotion is authorized by this release.
