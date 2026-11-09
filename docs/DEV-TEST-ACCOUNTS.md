# Testing dev without a work mailbox

Written for the owner and for Codex when it runs `docs/DEV-TEST-PHASES-1-4.md`.

## The constraint

- Sign-up with **email and password is for work addresses only**. A personal mailbox (gmail.com, outlook.com and the
  rest of `APP/auth/lists/personal_domains.txt`) must use **Google or GitHub** (`APP/main.py`, `email_policy.is_personal`).
- A work address must also be able to receive mail (the API checks the domain has MX records). `citelyapp.tech` has
  none today, so an address on it cannot sign up either.
- Dev runs in **review mode**: a new account stays pending until an admin approves it.
- Codex cannot do a Google or GitHub sign-in by itself: that needs your browser and your login.
- The signed-in session is an HttpOnly cookie, so a script cannot just copy it from the page.

So there is no password account to give Codex. These are the options, best first.

## Option A (use this now): you sign in once, Codex reuses the saved session

Nothing to build. You do one Google sign-in in a browser that Playwright saves.

1. In a terminal on your Mac:
   ```
   cd Citely-Modernist-Next-Final
   npx playwright open --save-storage="$HOME/.citely-dev-state.json" "https://dev.citelyapp.tech/#unlock=<your dev key>"
   chmod 600 "$HOME/.citely-dev-state.json"   # run this after the browser closes
   ```
   Do not paste the key into chat; type it into the command yourself.
2. In the window that opens: enter the dev site login (user `dev`, the dev password), then **Sign in with Google** with a
   personal account.
   - A second personal account is best: it is a normal, limited account. Approve it in the admin console first
     (https://admin.citelyapp.tech, dev, Accounts, Approve).
   - If you only have one, use `citelyapp.tech@gmail.com` (the admin). It works for the cookie, Origin and logout checks,
     but admin accounts are never limited, so the quota checks do not prove anything for it.
3. Close the window. The file now holds the session cookie for `dev-api.citelyapp.tech` and the unlocked dev key.
4. Give Codex only the path: `export CITELY_DEV_STATE="$HOME/.citely-dev-state.json"` (and `DEV_KEY`, as before).
5. When the testing is done, delete the file: `rm "$HOME/.citely-dev-state.json"`. The session also ends after 7 days.

The file is a credential. Keep it mode 600, outside the repository, and never print its contents.

What Codex can do with it, without a mailbox:
- Read the cookie's attributes from the file (HttpOnly, Secure, SameSite=Lax, path /, host-only).
- `GET /me` with the cookie and no Authorization header; the Origin check (a forged `Origin` gets 403, the allowed one works).
- Sign out with the cookie, then replay the old cookie: it must get 401. (This ends your saved session; run it last,
  then sign in again for another run.)
- Browser checks as that user: workspace opens with no CSP violation, upload, ask a question, the cookie notice, the
  privacy page, the admin console (sign in to the admin console separately).

## Option B (not built): a seeded dev-only password account

A small script run inside the dev API container would create `codex-test@<fake work domain>` with a known password,
approved, plus a trusted-browser token so the emailed sign-in code is skipped. Fully automatable, but it means new code
that creates accounts with a given password. It must refuse to run unless `CITELY_ENV=dev`, read the password from the
environment, and have tests. Only build it if Option A turns out to be too limiting.

## Option C (worth doing anyway): a real inbox on your own domain

Set up email forwarding so `test@citelyapp.tech` (and `hello@citelyapp.tech`) arrive in your personal Gmail:
- Use the registrar's email forwarding (Namify) now, or Cloudflare Email Routing after the DNS move.
- This adds MX records. Copy them when the zone moves to Cloudflare (`docs/CLOUDFLARE-FRONT.md` section 1 has no MX
  today; add them to that list).
- It also fixes a real problem: the suspended-account message and the policy name `hello@citelyapp.tech`, which bounces
  until the domain has MX.

With that, `test@citelyapp.tech` can sign up with a password on dev. The codes arrive in your Gmail, so you paste each
one to Codex (sign-up code, then the sign-in code once, using "trust this browser" so later sign-ins skip it).

## What each checklist item needs

| Checklist area | Needs |
|---|---|
| Phase 2: health and ready, 403 without the dev key, 413, upload without a session is 401 | Nothing (dev key only) |
| Phase 3: `/docs` is 404, CORS from an unlisted origin, no CSP violation on the site | Nothing, or Option A for the workspace |
| Phase 4: cookie notice, privacy page v1.3, no analytics before accepting | Nothing |
| Phase 4: cookie attributes, `/me` with the cookie, Origin check, logout and replay | Option A |
| Phase 4: admin console stores no token | Your admin sign-in (you do it, or Option A with the admin account) |
| Phase 1: sign-up code, sign-in code, resend cooldown, lockout after 10 wrong codes, password reset | A real inbox: Option C, or you do these by hand |
| Phase 1: login ticket is refused as a session; suspended account is signed out | Option A plus the admin console |
| Deploy: workflow succeeded, image by digest, commit on `/health`, no `cf-ray` | Nothing (GitHub CLI and `curl`) |

Do the **Nothing** rows first: they cover most of phases 2 to 4 without any account.
