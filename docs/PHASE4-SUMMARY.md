# Security phase 4: summary

Branch `security/phase4` (phase 3 plus Cloudflare, privacy notice and cookie session). Nothing here is deployed
to production. Dev test steps: `docs/DEV-TEST-PHASES-1-4.md`.

## What changed

**1. The login session is an HttpOnly cookie.**
- Before: a JWT stored in the browser's localStorage. Any script on the page could read it and keep it.
- Now: the API sets `citely_session` (HttpOnly, Secure except on plain http localhost, SameSite=Lax, host-only,
  path /, valid 7 days). Script cannot read it.
- A request can still send a Bearer header instead; the header wins if both are present.
- Normal prod/dev sign-in responses no longer return the JWT to script. Bearer issuance requires both the
  server's `ALLOW_BEARER_LOGIN=true` setting and the client's `X-Session-Transport: bearer` header; only hack
  enables it.
- A browser that still holds an old token sends that exact token to `POST /auth/session`. The API puts it in the
  cookie without extending its original expiry, and the stored token is deleted.
- Sign-out revokes the presented session in `revoked_sessions`, then clears the cookie. Replaying a copied token
  fails, while other devices stay signed in. "Sign out everywhere", password reset and suspension retain their
  broader invalidation behaviour.
- A trusted-browser credential is now a host-only HttpOnly cookie scoped to `/auth`, not localStorage or JSON.

**2. Forged cross-site changes are refused.**
- A cookie-authenticated POST, PUT, PATCH or DELETE must carry an allowed `Origin`. Otherwise 403, before the body
  is read.
- Example: `hack.citelyapp.tech` is compromised and hosts a form that posts to `api.citelyapp.tech`. The browser
  attaches the cookie, but the Origin is not on the list, so the change is refused and nothing happens.
- Bearer-authenticated requests are not checked, since a foreign page cannot add that header.

**3. The admin console uses the cookie for prod and dev.**
- Prod and dev: the console sends credentials, and no token is stored in the page. A non-secret flag records that a
  sign-in finished. An expired cookie answers 401 and the console asks for sign-in again.
- Hack keeps a Bearer token in `sessionStorage` (this tab only). Its API is on another domain, where a cookie would
  be blocked as third-party.
- Side effect: signing out of the admin console on prod or dev also ends that account's workspace session there,
  because they share the cookie.
- Once after this change, a signed-in admin is asked to sign in again on prod and dev (the old token is removed).

**4. Cloudflare in front of the API (off until the DNS move).** Caddy trusts `CF-Connecting-IP` only from
Cloudflare's published ranges. With `CF=on` for an environment, connections that did not come through Cloudflare
are refused. The API always receives one visitor address. Details and owner steps: `docs/CLOUDFLARE-FRONT.md`.

**5. Privacy notice and policy 1.3.**
- A first visit shows a notice with two equal choices: "Essential only" and "Accept analytics". Analytics loads only
  after the second choice. "Cookie settings" in the footer reopens it.
- Policy 1.3 (dated 4 November 2026) adds a "Cookies and similar storage" section and says that API traffic passes
  through Cloudflare. The version is the same in the browser, the API, and both environment files.
- `docs/DATA-FLOWS.md` lists Cloudflare as a processor of API traffic.

## Verified

| Check | Result |
|---|---|
| Regression coverage | Added for token-free responses, explicit Bearer opt-in, logout replay, one-session-only logout, unchanged migration expiry, HttpOnly trusted-device state, failed logout retry, admin prod/dev storage, and fail-closed admin config |
| Static diff check | `git diff --check` clean |
| Test execution after these review fixes | Not run: the security-audit isolation rules require a networkless, empty-environment, read-only target sandbox; this machine cannot create that sandbox |

## Not verified

- Real Cloudflare traffic, certificate renewal behind the proxy, and the dev switch-on. These need the DNS move.
- The cookie over a real browser session against the live dev API. The owner explicitly deferred that probe.
- The new backend, frontend and browser regression tests have been written but not executed in this session.
- Real email delivery for sign-up and sign-in codes under the new cookie session.

## Open risks

- A script running on our own pages can still act as the signed-in user while the user is there. The cookie stops
  token theft, not misuse. The CSP and the Word-file fix reduce the chance of script running.
- The admin console page has no Content-Security-Policy yet. It is a separate, larger item.
- The normal hack site keeps a Bearer token in localStorage; the hack admin session keeps one in sessionStorage.
  Hack needs Bearer transport because its API is cross-site.

## Not done (next items)

- Admin console Content-Security-Policy.
- Hack: move to the cookie when hack's API is on the same site.
- Build provenance attestation and stopping PR jobs from pushing image tags.
- The VM runner split per environment (VM setup).
- Mistral OCR: decide whether to name it in the privacy policy or turn it off.
- Prod is still served by GitHub Pages, which cannot send headers, so it can still be framed. Fixed only when prod is
  served through Cloudflare.
