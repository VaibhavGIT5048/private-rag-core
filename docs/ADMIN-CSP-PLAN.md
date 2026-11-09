# Admin console: Content-Security-Policy

For Codex to plan and build. Written 5 November 2026 from a build of `develop` (admin variant, `NEXT_PUBLIC_ADMIN_SITE=true`).

## Why

The admin console is the most valuable target in the product: it can approve accounts, read users and change limits
on prod. Phase 3 put a Content-Security-Policy on the workspace (`studio.html`), but **the admin site has none**. If
script ever ran on the admin page (a bad dependency, or a future unsafe render), it would act as the admin.

## What we measured (the starting point)

Built admin site, `out/index.html` (the console's home page):

| Item | Count | Meaning |
|---|---|---|
| Inline `<script>` blocks | 8 (about 7.8 KB) | Next.js bootstrap and the page's data payload (`self.__next_f.push(...)`), plus one theme script |
| External `<script src>` | 13 | Our own chunks under `/_next/`, all same-origin |
| Inline event handlers (`onclick=` in HTML) | 0 | React attaches handlers in JavaScript |
| `javascript:` URLs | 0 | |
| `style=""` attributes | 35 | React's inline styles |
| Inline `<style>` blocks | 1 | |
| Existing CSP | none | |

Across 40 built pages there are 132 distinct inline scripts, so each page's scripts differ. They are fixed at build
time (a static export), which makes a hash per script possible.

## The problem to solve

A strict policy (`script-src 'self'`, no inline) would block the 8 inline scripts, so the console would not start. The
usual answer is a **nonce**, but this site has no server to write a fresh nonce into each response (it is static on
Cloudflare Pages). So the approach is **hashes, computed after the build**.

## Approach

1. **After `next build`, for each admin HTML file**: find every inline `<script>` (no `src`), compute its SHA-256, and
   write a `<meta http-equiv="Content-Security-Policy">` into that file's `<head>`, first thing (the same pattern
   `scripts/add-csp.mjs` uses for `studio.html`). Each file gets exactly the hashes it contains.
2. **The policy** (one string, same for every page):
   - `default-src 'self'`
   - `script-src 'self' 'sha256-…' …` (the page's own hashes, no `unsafe-inline`, no `unsafe-eval`)
   - `style-src 'self' 'unsafe-inline'` (the 35 React inline styles; see "Accepted" below)
   - `connect-src 'self'` plus the exact API origins for the environments in `NEXT_PUBLIC_ADMIN_ENVS` (prod and dev),
     and the Google sign-in origins only if Google sign-in is enabled on the admin site
   - `img-src 'self' data: blob:`, `font-src 'self' data:`, `media-src 'self' blob:`
   - `object-src 'none'`, `base-uri 'self'`, `form-action 'self'`
   - `frame-ancestors 'none'` (a meta tag ignores this; it must be in the HTTP header, see step 4)
3. **Build fails if any inline script is not hashed**: the post-build script re-reads each file and checks every inline
   script is covered, so a new inline script cannot slip in unnoticed.
4. **Frame protection as a header.** The admin site is on Cloudflare Pages, which reads `public/_headers`, so
   `frame-ancestors 'none'` and `X-Frame-Options: DENY` go there (the workspace already gets the same from
   `public/_headers`). Check that the admin site's `_headers` is the one deployed, since the admin is a separate
   Pages project (`citely-admin`).
5. **Tests first** (per the owner's rules):
   - Unit: the hash function, the "every inline script is covered" check, and the policy string (no `unsafe-inline`
     in `script-src`).
   - Build test: the admin build fails when a page has an uncovered inline script (fixture).
   - Browser: the admin console opens and every section loads with **no** CSP violation in the console (the same
     check `tests/browser/csp.spec.ts` does for the workspace), for the admin variant build.

## Risks and things to check first

- **Hydration payload changes with the data.** If Next writes data into an inline script at runtime (not build time),
  the hash breaks. Check in the browser test that no new inline script appears after navigation. The measurement above
  is from a static build, so this must be confirmed in the running console.
- **Google sign-in** (`accounts.google.com`) loads a script on the admin page if the button is shown. Either allow that
  exact origin in `script-src`, or confirm it is not loaded.
- **Turnstile** is not on the admin site (only sign-up uses it). Confirm before writing the policy.
- **Dev builds.** `next dev` injects scripts and needs `unsafe-eval`. The CSP must apply to production builds only, so
  local development is not blocked.

## Accepted (say so in the PR)

- `style-src 'unsafe-inline'` remains: React sets inline `style` attributes at runtime and hashing them is not practical.
  Inline styles cannot run script, so the risk is much smaller than for scripts.
- A script that runs on the admin page is still able to use the admin's session. The CSP stops injected script from
  running; it does not stop a compromised first-party file.

## Out of scope

- A server-side nonce (no server; would need Cloudflare Workers).
- Trusted Types (a later hardening step, after this lands).

## Definition of done

- Admin production build has a CSP meta on every page, with hashes for that page's inline scripts, and no
  `unsafe-inline` or `unsafe-eval` in `script-src`.
- `frame-ancestors 'none'` is served as a header by Cloudflare Pages for the admin site.
- Browser test: no CSP violation on any admin section, in the admin build.
- The build fails when an inline script is not covered.
- `docs/DATA-FLOWS.md` and the dev checklist mention the admin CSP check.
