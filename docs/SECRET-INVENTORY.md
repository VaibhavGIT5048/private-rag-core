# Secret inventory: dev and prod

Two environments only: **dev** and **prod**, both on the one Oracle VM. Rule: **no secret value is the same in dev and prod.**
A leaked dev key must never reach prod or its budget.

Built from the code and workflows on 9 November 2026 (every `os.getenv` in `APP/`, every `secrets.*` and `vars.*` in
`.github/workflows/`, `deploy/oracle/`). The repo cannot see the VM or the provider dashboards, so the **Shared today**
column says what is proved by the repo and what you must check. Check the VM with
`sudo scripts/compare-env-secrets.sh` (prints names and SAME / DIFFERENT, never values).

Never write a value in this file, in chat, or in a screenshot.

## A. App secrets (in `/opt/citely/env/<env>/app.env`, mode 600, injected at start by `env_file`)

| Secret | Used by | What a leak allows | Shared today | Needed |
|---|---|---|---|---|
| `JWT_SECRET_KEY` | `APP/auth/service.py` (signs sessions), `account_access.py` (login tickets), `ops/throttle.py` | Forging a session for any account, **including the admin** | **Check** (copied from Azure) | **Different. First priority.** Rotating it signs everyone out of that environment |
| `AZURE_OPENAI_API_KEY`, `AZURE_OPENAI_ENDPOINT` | answer generation, auto-category fallback | Spending the AI budget | Probably shared | Separate deployment or key per env, own quota and budget alert |
| `AZURE_DOC_INTEL_KEY`, `AZURE_DOC_INTEL_ENDPOINT` | PDF/office OCR (`APP/parsers`) | Spend, reading uploads in transit | Probably shared | Separate key per env |
| `MISTRAL_API_KEY` | OCR for images (`APP/parsers`) | Spend | Probably shared | Separate key per env (two API keys in one Mistral workspace is enough) |
| `CLOUDFLARE_API_TOKEN`, `CLOUDFLARE_ACCOUNT_ID` | Workers AI embeddings | Spend of the free allowance | Probably shared | Separate token per env, limited to Workers AI |
| `TYPESAFE_API_KEY`, `JEV_URL` | upload categories | Sees file names and the first 8,000 characters | Probably shared | Separate key per env |
| `ACS_PRIMARY_CONNECTION_STRING`, `ACS_SENDER_ADDRESS` | sign-in and notice emails | Sending mail as `hello@citelyapp.tech` | Probably shared | Separate Communication Services resource or key per env; dev may send to allowlisted addresses only |
| `TURNSTILE_SECRET_KEY` (site key: GitHub var `TURNSTILE_SITE_KEY`) | sign-up spam check | Bypassing the check | Probably shared | One Turnstile widget per env |
| `GOOGLE_CLIENT_SECRET` (id: GitHub var `GOOGLE_CLIENT_ID`, **one var for every build**) | Google sign-in | Impersonating the sign-in app | **Shared (proved: one `GOOGLE_CLIENT_ID` variable feeds dev, prod and admin builds)** | One OAuth client per env, with its own redirect URIs |
| `GITHUB_CLIENT_SECRET` (ids: `DEV_GITHUB_CLIENT_ID`, `PROD_GITHUB_CLIENT_ID`) | GitHub sign-in | same | Ids are separate already; **check the secrets** | Separate OAuth app per env |
| `OPENAI_API_KEY` | only if set; users can bring their own key | Spend | Check (probably unset) | Unset on prod unless needed; separate if set |
| `DEV_API_KEY` | dev only: the `X-Dev-Key` header (`site-block.sh`) | Opens the dev API | Dev only (deploy refuses to leave dev open without it) | Must not exist in prod's file |
| `DATABASE_URL` (password) | Postgres, built by `deploy.sh` from `$CONFIG_ROOT/pg/app-password` | The environment's database | **Separate (proved: random per environment, made on the VM)** | Already good |
| `QDRANT_API_KEY`, `QDRANT_URL` | vectors | The environment's vectors | **Separate (proved: each env has its own Qdrant on an internal network, no key)** | Already good; no key leaves the network |
| `REDIS_URL`, `REDIS_STATE_URL` | cache, rate limits | Rate limits, cached text | **Separate (proved: per-environment Redis, internal network)** | Already good |

## B. Pipeline secrets (GitHub)

| Secret | Used by | Shared today | Needed |
|---|---|---|---|
| `CLOUDFLARE_ANALYTICS_TOKEN` | deploy: admin Traffic page, both dev and prod | **Shared (proved: one repository secret feeds both deploys)** | Environment secrets `oracle-dev` and `oracle-prod` with different tokens. No code change: the deploy job already names its environment |
| `UPTIMEROBOT_READONLY_KEY` | prod deploy only | Prod only (proved) | Keep prod only |
| `CLOUDFLARE_PAGES_TOKEN` | publishes dev, hack and admin sites | One token | Keep one, but limit it to the Pages projects; it runs in a job that executes develop's code |
| `AZURE_CREDENTIALS` | the old Azure deploy and hack | Not part of dev or prod on Oracle | Delete when Azure is retired |
| `GITHUB_TOKEN` | automatic per run | Per run | Nothing to do |
| Runner registration tokens | one-time, when registering a runner | Expire in an hour | Never keep them |

## C. On the VM and on your laptop (not in the repo)

| Secret | Where | Rule |
|---|---|---|
| `/opt/citely/env/<env>/pg/{password,app-password}` and certificates | VM, per env | Each environment's own runner user only |
| `/opt/citely/datadog.env` (`DD_API_KEY`) | VM, shared monitoring agent | One agent for both: fine. Mode 600 |
| Datadog application key | your laptop | Used only to apply alerts. Never on the VM |
| `~/.citely-dev.env` (dev key), `~/.citely-dev-state.json` (a saved session) | your laptop | Mode 600. Delete the saved session after each test run |
| SSH keys for the VM | your laptop | Key login only; no shared password |
| Cloudflare and registrar logins | you | Two-factor on |

## D. Plan to separate everything

Decision (9 November 2026): **the keys in use today become the dev keys. New keys are made for prod.**

1. **Make a new key for prod** at each provider (list in part A), named `citely-prod`. Put the new values in `/opt/citely/env/prod/app.env`.
   A container reads its settings only when it is created, so prod keeps using the old (now dev) keys **until the next prod deploy**: the
   promotion, or a manual run of the prod deploy. Do the swap in one go, check prod works, and only then (never before) consider the old key dev-only.
2. **Order** (most dangerous first): `JWT_SECRET_KEY` > Azure OpenAI > Doc Intelligence > Mistral > Workers AI token > TypeSafe >
   Communication Services > Turnstile > OAuth clients.
3. **`JWT_SECRET_KEY` exception:** a new prod secret signs every prod user out once. If you would rather not do that, keep prod's and give
   **dev** the new one instead (dev users signing in again is harmless). Either way the two must differ.
4. **GitHub:** environment secrets for `oracle-dev` and `oracle-prod` (Settings, Environments); delete the repository-level copy once both are set.
5. **Prove it:** run `scripts/compare-env-secrets.sh` on the VM after the prod deploy: zero `SAME SECRET` lines. Then revoke a dev key at a provider
   and confirm prod still works.
6. **Keep it true:** the startup check (`APP/security/environment.py`) refuses to start with the wrong environment's file or a missing secret;
   the compare script is part of the release checklist.

## E. Where a new secret goes

Add the name (no value) to `.env.example`, add a row here, set it in each environment's `app.env` on the VM, redeploy.
No code edit is needed to rotate one: change the file, redeploy that environment.

## F. Accepted shared secrets (decision 9 November 2026)

The owner chose to share these between dev and prod for now. Moving them later costs minutes. Revisit before inviting a team.

| Secret | Why it is accepted | Known downsides | How to split later |
|---|---|---|---|
| `GOOGLE_CLIENT_SECRET` (and the public client id) | One Google OAuth client with only our own redirect addresses. It also keeps the admin console's Google button working on both environments | A leak of the secret would let someone pose as the sign-in app, within the registered redirects | Add a second client for prod, set `PROD_GOOGLE_CLIENT_ID`, and have the admin console choose the client per environment (code change) |
| `ACS_PRIMARY_CONNECTION_STRING` | One Azure Communication Services key for sign-in emails | Cannot revoke dev without breaking prod's sign-in codes; dev test traffic counts against the same sending limits; a leak can send mail as `hello@citelyapp.tech` | Use the secondary connection string for one environment (no new resource) |

`scripts/compare-env-secrets.sh` lists these in `ACCEPTED` and shows them as `SAME ... (accepted)` without failing. Every other shared secret still fails it.

**GitHub sign-in is not shared.** Checked 9 November 2026: prod's `app.env` holds the prod website's OAuth app id and dev's holds the dev app's id. Each app has its own secret, so the two files must hold different `GITHUB_CLIENT_SECRET` values (a shared one would break sign-in on one site). The compare script therefore does not accept it as shared.
