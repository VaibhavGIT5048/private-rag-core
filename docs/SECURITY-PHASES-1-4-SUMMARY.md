# Citely security work, phases 1 to 4

Plain summary of what each phase changed, what was tested, and what is still open. Written for the owner.
Status as of 4 November 2026.

| Phase | Branch / PR | State |
|---|---|---|
| 1. Accounts, sign-in, email | `security/phase1-signin`, merged via PR #166 | On develop, deployed to dev |
| 2. Abuse limits and hostile files | `security/phase2-abuse-limits`, PR #166 | On develop, deployed to dev |
| 3. Browser, privacy, edge, pipeline | `security/phase3-browser-ci`, draft PR #167 | Not merged; superseded by #168 |
| 4. Cookie session, Cloudflare, privacy notice | `security/phase4`, draft PR #168 | Draft; waiting for dev testing |

## Phase 1: accounts, sign-in and email (PR #166)
- Sign-in tokens are typed. A login ticket cannot be used as a session.
- Sign-up codes: at most 5 sends and 10 wrong guesses per pending sign-up, then the request is deleted. Resend cooldown is 60 seconds, claimed atomically.
- A repeat sign-up inside the cooldown cannot replace the password of the first one.
- Sign-in codes: 10 wrong codes lock that account's codes for 30 minutes. Wrong passwords pause sign-in per address.
- Password reset checks the link first, is rate limited, and gives the same answer for known and unknown addresses.
- Email: every send goes through a queue with per-inbox and global caps. Login codes have their own reserved budget.
- Addresses with `+tags` share one cooldown. Length is capped at 254.

## Phase 2: abuse limits and hostile files (PR #166)
- Every request is size-capped before it is read, at Caddy and in the app. Uploads need a valid session before the body is read.
- Rate limits: 300 a minute and 5,000 an hour per caller, plus named limits on sign-in, codes, uploads (10 an hour), questions (60 an hour), and new accounts (20 a day per address).
- The visitor's address is trusted only from the environment's own Caddy network. Each environment has its own network.
- Office files are checked before they are opened. Parsing runs in a child process with a memory cap and a timeout.
- Per-account caps on saved state, notes and highlights; lists are paged; a document named in a question must belong to the caller (also enforced by a Postgres foreign key).
- Paid work keeps its quota once a paid call has started. The embedding budget is one shared database counter.
- Demo pool: 5 uploads and 10 questions a day across all accounts; 3 uploads and 5 questions per account in total.
- Monitoring: metrics without personal data; 11 alerts written as code; a read-only Docker proxy for the agent.

## Phase 3: browser, privacy, edge, pipeline (PR #167, superseded by #168)
- A Word file with embedded HTML no longer becomes a frame; links are checked by parsing the address.
- The sign-up address is out of the URL. Analytics counts only an allow-list of public pages.
- Prod CORS allows only https origins. API docs are off unless `ENABLE_API_DOCS` is set.
- The dev lock is checked twice: an exact-path rule in Caddy, and a check inside the API (including websockets).
- Workflows: every action pinned to a commit; read-only defaults; deploys by image digest; production built separately from develop's code.
- The workspace page has a Content-Security-Policy that refuses inline script. Cloudflare Pages sites refuse framing.
- Independent review of phase 3 found no serious defect; its findings were fixed.

## Phase 4: cookie session, Cloudflare, privacy notice (PR #168, draft)
- **Session cookie:** `citely_session`, HttpOnly, Secure except on local http, SameSite=Lax, host-only, 7 days.
- **Token out of the page:** the sign-in body carries no token unless the server allows Bearer login and the request asks for it (hack only).
- **Logout revokes the session:** the presented token's digest is stored; a replayed cookie gets 401. Other devices stay signed in.
- **Cross-site changes refused:** a cookie-authenticated change needs an allowed Origin, else 403, before the body is read.
- **Trusted browser in a cookie:** the 30-day device trust is an HttpOnly cookie, not localStorage.
- **One-time move keeps its expiry:** an old stored token is moved once and keeps its original expiry.
- **Admin console:** prod and dev store no token; hack keeps Bearer for its tab. The build fails without a valid prod API.
- **Cloudflare in front of the API:** built and tested, off until the DNS move (`CF=off`). Owner steps are in `docs/CLOUDFLARE-FRONT.md`.
- **Privacy notice:** a first-visit choice (essential or analytics); policy 1.3 names cookies and Cloudflare's proxy. The version is equal in the browser, the API and both environment files.

## Verification (phase 4, HEAD 9744d21)
- Postgres, Redis and TLS: 1,121 passed, 2 skipped.
- Postgres as the limited role: 1,121 passed, 2 skipped.
- SQLite (CI's runner): 1,121 passed, 2 skipped. Full pytest: 1,068 passed.
- Typecheck clean. Frontend unit tests: 150 passed. CI build OK.
- Browser suite (full): 337 passed, 5 skipped, 0 failed.

## Not verified yet
- Live behaviour on dev: `docs/DEV-TEST-PHASES-1-4.md`.
- Independent review of the latest logout and token commits: in progress.
- Cloudflare with real traffic, certificate renewal behind the proxy, and the DNS move.
- Real email delivery under the cookie session.
- The Datadog agent and alerts (the owner installs the key on the VM).

## Still open (not blocking dev)
- Mistral OCR: name it in the privacy policy or turn it off (owner decision).
- Admin console Content-Security-Policy (inline scripts need hashes or nonces).
- Build provenance attestation, so prod can verify an image came from the reviewed build.
- VM runner split per environment (VM setup).
- Prod is still served by GitHub Pages, which cannot send headers, so it can be framed. Fixed only when prod is served through Cloudflare.
- Hack: its backend must be redeployed with `ALLOW_BEARER_LOGIN=true` before its sign-in works again (the owner is doing this).
- Trusted-browser cookie and the logout change should be covered by the dev checklist.
