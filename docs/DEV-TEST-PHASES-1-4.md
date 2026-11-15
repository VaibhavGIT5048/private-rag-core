# Dev test checklist: phases 1 to 4

Run after the phase 4 PR is merged to `develop` and dev has deployed. Dev is at https://dev.citelyapp.tech (site,
password gate) and https://dev-api.citelyapp.tech (API, needs the `X-Dev-Key` header). Use only the owner's test
accounts. Never record secrets. Each line: PASS, FAIL (with evidence), or NOT RUN (with reason).

## Before you start
- Dev key, test sign-in, and dev site password: from the owner's environment, never typed into chat or files.
- Dev is in review mode. A new account waits for approval in the admin console.
- Do not touch hack.citelyapp.tech or production.

## Phase 1: sign-in and email
- [ ] Sign up with a test work address: a link arrives by email; opening it asks for a password and then says to sign in (it signs nobody in). Sign in the normal way: password, then the emailed code. The account is pending until approved.
- [ ] Ten wrong sign-in codes lock the account for 30 minutes (use a second test account).
- [ ] A second sign-in code request within 60 seconds is refused with a cooldown message.
- [ ] Password reset for an unknown address and for a test address gives the same text and status.
- [ ] A login ticket used as a Bearer token on /me gets 401.
- [ ] A suspended account is signed out on its next request.

## Phase 2: limits and request guard
- [ ] /health and /ready return 200 without X-Dev-Key.
- [ ] Any other route without X-Dev-Key returns 403.
- [ ] A body over 4 MB to a state route returns 413.
- [ ] An upload without a session returns 401 before the file is read.
- [ ] The saved daily pool in the admin console matches the owner's numbers (defaults: 5 uploads, 10 questions a day across all accounts).

## Phase 3: browser safety
- [ ] The workspace shows no "Content Security Policy" violation in the console.
- [ ] /docs, /redoc and /openapi.json on dev-api return 404.
- [ ] A request from an unlisted origin gets no Access-Control-Allow-Origin header.
- [ ] After sign-up, the verify page URL does not contain the address.
- [ ] A Word file with embedded HTML shows no frame in the document view.
- [ ] Before accepting analytics, no request to static.cloudflareinsights.com is made.

## Phase 4: cookie session, Origin check, notice, admin
- [ ] Sign-in response sets `citely_session` with HttpOnly, Secure, SameSite=Lax, Path=/ and no Domain.
- [ ] After sign-in, no JWT (text starting "eyJ") is in localStorage or sessionStorage.
- [ ] With the cookie and no Authorization header, GET /me returns 200.
- [ ] Ordinary sign-in JSON contains `"access_token": null`; no session token is readable by page script.
- [ ] POST /me/sign-out-everywhere with the cookie and Origin https://example.org returns 403, and the session still works afterwards.
- [ ] The same forged POST from Origin https://hack.citelyapp.tech returns 403.
- [ ] The same POST with no Origin header returns 403.
- [ ] The same POST with Origin https://dev.citelyapp.tech goes through (then sign in again, since it ends the session).
- [ ] A valid legacy Bearer token with no cookie still works; dev sign-in itself does not issue a Bearer token.
- [ ] Sign-out clears the cookie (Set-Cookie with Max-Age=0), and replaying the copied pre-logout cookie on /me returns 401.
- [ ] Trusting the browser creates an HttpOnly `citely_trusted_browser` cookie and creates no `citely.trusted-browsers.v1` localStorage entry.
- [ ] The cookie notice appears on the first visit. "Essential only" hides it and it stays hidden after reload; analytics does not load.
- [ ] "Accept analytics" on a later visit loads analytics on public pages only.
- [ ] "Cookie settings" in the footer reopens the notice.
- [ ] The privacy page shows version 1.3, effective November 4, 2026, and a "Cookies and similar storage" section.
- [ ] Admin console (dev): signing in stores no token in localStorage or sessionStorage; admin calls succeed.
- [ ] Signing out of the admin console also ends the workspace session on dev (expected; note it).

## Deploy and infrastructure
- [ ] The latest "Deploy backend to Oracle" run on develop succeeded.
- [ ] The deploy log shows the image as IMAGE@sha256:... (deployed by digest).
- [ ] `curl -s https://dev-api.citelyapp.tech/health` (with X-Dev-Key) reports the merge commit on develop.
- [ ] dev-api responses show no cf-ray header (Cloudflare is still off on dev).

## Not testable by Codex
- Datadog key and alerts (owner installs the key on the VM).
- The Cloudflare DNS move and the dev switch-on.
- Production (api.citelyapp.tech, citelyapp.tech).

## Admin console policy (added with S5)

- [ ] `curl -s https://admin.citelyapp.tech/ | grep -o 'Content-Security-Policy" content="[^"]*'` shows `script-src 'self' 'sha256-...'` with no `unsafe-inline` or `unsafe-eval`.
- [ ] `curl -sI https://admin.citelyapp.tech/ | grep -i -E 'x-frame-options|frame-ancestors'` shows DENY and `frame-ancestors 'none'`.
- [ ] Signed in as admin, every section opens and the browser console shows no Content-Security-Policy error.
