# Deployment: dev and prod environments

| | dev (review) | prod (live) |
|---|---|---|
| **Frontend** | `https://dev.citelyapp.tech/` (Cloudflare Pages) | `https://citelyapp.tech/` (GitHub Pages) |
| **Backend** | `https://dev-api.citelyapp.tech` | `https://api.citelyapp.tech` |
| **Built from** | every merge to `main` | a commit on `main`, by a **Promote to prod** run |

Both backends run side by side on one **Oracle Cloud Infrastructure** Always
Free VM in **eu-frankfurt-1 (Frankfurt, Germany)**, each with its own data
volume (PostgreSQL data, uploaded originals, extracted text and BM25 indexes),
its own self-hosted Qdrant and its own in-memory Redis cache, behind one Caddy
for HTTPS. How the VM is set up and deployed is in
[`deploy/oracle/README.md`](../deploy/oracle/README.md).

Azure Container Apps, Azure Files, Qdrant Cloud and Upstash Redis no longer
hold dev or prod data and are being retired. The hackathon environment
(`hack.citelyapp.tech`, created by `scripts/hack_env.sh`) still runs on Azure
Container Apps with Azure Files and a Qdrant Cloud collection until it is
deleted.

External services the backend still calls: Azure OpenAI (answers),
Azure Communication Services (email), Azure AI Document Intelligence and, if
`MISTRAL_API_KEY` is set, Mistral OCR (text from scans and images), and
Cloudflare Workers AI (bge-m3 embeddings).

The prod frontend is on **GitHub Pages**, served from the custom domain
`citelyapp.tech` (repo Settings → Pages → Custom domain); dev and the admin
console (`admin.citelyapp.tech`) are on **Cloudflare Pages**. DNS lives at
Name.com — 4 apex A-records to GitHub's Pages IPs, plus a `www` CNAME to
`<owner>.github.io.` (kept for anyone who types `www.`; GitHub redirects it to
the apex).

## How a change reaches dev and prod (one branch: `main`)

1. **Pull request into `main`.** The required checks run (backend, frontend, image, dependency audit), plus the secret
   scan and workflow lint. Nothing deploys.
2. **Merge.** Dev updates itself: the backend (`deploy-oracle.yml`, target `dev`) when the image or deploy files
   changed, and the dev, admin and hack websites (`deploy-frontend.yml`, Cloudflare Pages). A healthy dev marks the
   release (image by digest plus deploy files) `dev-approved`. Prod does not change.
3. **Promote.** Actions → **Promote to prod** → Run workflow (on `main`). Leave *commit* empty to promote `main`'s newest
   commit (once its CI run, which includes the dev deploy, is green: that is what dev runs), or give a full commit id
   from `main`. *Dry run* is ticked by default: it checks everything up to the signed
   release on the prod runner and deploys nothing. Untick it to deploy. The run:
   - refuses a commit that is not on `main`, whose CI run on `main` is not green, whose release is not `dev-approved`
     and signed, or that is older than what prod runs (unless *rollback* is ticked);
   - deploys the backend from that release (`deploy.sh` puts the previous version back by itself if prod does not
     come up healthy);
   - then builds the prod website from the same commit and publishes it (`prod-site.yml`, GitHub Pages), so the site
     and the API always come from one commit.
4. **Roll back.** Run **Promote to prod** with the older commit and *rollback* ticked. Running a promotion again for the
   same commit is safe.

GitHub Pages publishes one artifact per repository, so the prod website build also carries the old
`citelyapp.tech/dev/` links, which forward to the same page on `dev.citelyapp.tech`.

---

## 1. GitHub repo variables

Settings → Secrets and variables → Actions → **Variables**. Include the
scheme, no trailing slash:

| Variable | Value |
|---|---|
| `DEV_API_BASE_URL` | `https://dev-api.citelyapp.tech` |
| `PROD_API_BASE_URL` | `https://api.citelyapp.tech` |

Pages must be set to **GitHub Actions** as its source (Settings → Pages →
Build and deployment → Source), not "Deploy from a branch".

## 2. Backend CORS — do this before testing sign-in

The browser calls the API from the site's origin, so each backend allows its
own site's origin. `CORS_ALLOWED_ORIGINS` is set in
`deploy/oracle/settings/<env>.env`, which every deploy applies:

```
dev   https://dev.citelyapp.tech,https://citelyapp.tech,https://admin.citelyapp.tech,http://localhost:3000
prod  https://vaibhavgit5048.github.io,https://citelyapp.tech,http://citelyapp.tech,https://admin.citelyapp.tech
```

The admin console calls each environment's API, so both allow
`https://admin.citelyapp.tech`. `localhost:3000` stays on dev only, so local
work talks to the dev backend.

Note that CORS alone cannot keep a site off the wrong API — the separation
comes from each build being compiled with its own `NEXT_PUBLIC_API_BASE_URL`.

## 3. OAuth — sign-in breaks the moment a redirect URL is wrong

Providers only redirect to **registered** URLs. Because dev and prod are
different hosts, they need different callback URLs:

```
prod  https://citelyapp.tech/auth/callback/
dev   https://dev.citelyapp.tech/auth/callback/
```

A mismatch fails at the provider's consent screen with
`redirect_uri_mismatch`, before any of our code runs.

**GitHub** — one callback URL per OAuth App, which is why there are two apps
(<https://github.com/settings/developers>):

| App | Homepage | Authorization callback URL |
|---|---|---|
| prod | `https://citelyapp.tech/` | `https://citelyapp.tech/auth/callback/` |
| dev | `https://dev.citelyapp.tech/` | `https://dev.citelyapp.tech/auth/callback/` |

Local development also uses the **dev** app, and GitHub permits only one
callback per app — so swap in `http://localhost:3000/auth/callback/` while
working locally, or register a third app for it.

**Google** — one client takes several redirect URIs
(<https://console.cloud.google.com/apis/credentials> → OAuth client →
Authorised redirect URIs):

```
https://citelyapp.tech/auth/callback/
https://dev.citelyapp.tech/auth/callback/
http://localhost:3000/auth/callback/
```

Each backend needs the credentials matching its own frontend — dev uses the
dev GitHub app's pair, prod uses the prod app's: `GITHUB_CLIENT_ID`,
`GITHUB_CLIENT_SECRET`, `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`.

## 4. Remaining backend secrets

Secrets live only on the VM, in `/opt/citely/env/<env>/app.env` (owned by
`github-runner`, mode 600, never committed); `settings/<env>.env` is applied
over it on every deploy. Among them:

```
JWT_SECRET_KEY=...
ACS_PRIMARY_CONNECTION_STRING=...
ACS_SENDER_ADDRESS=...
AZURE_OPENAI_API_KEY=...
AZURE_OPENAI_ENDPOINT=...
AZURE_OPENAI_MODEL=gpt-5-mini
CLOUDFLARE_ACCOUNT_ID=...
CLOUDFLARE_API_TOKEN=...
```

Without the `AZURE_OPENAI_*` trio, `/health` reports `degraded`.

Use a **different `JWT_SECRET_KEY` for prod than dev** — sharing it means a
token minted on dev is accepted by production.

## 5. Verify

```bash
curl -s https://dev-api.citelyapp.tech/health      # expect "status":"ok"
curl -s -o /dev/null -w "%{http_code}\n" https://dev.citelyapp.tech/
curl -s -o /dev/null -w "%{http_code}\n" https://citelyapp.tech/
```

Then sign in on the **dev** site with GitHub, Google, and email/OTP. Sign-in
is the most likely thing to be misconfigured, since it needs CORS, the
callback registrations, and the backend secrets to all agree.

## Notes

- **Ingest**: `POST /ingest` is synchronous. Use `POST /ingest/async` +
  `GET /ingest/jobs/{id}` for larger documents.
- **Email** is sent by Azure Communication Services from
  `hello@citelyapp.tech`.

## Pipeline gates (what stops a bad change, and what to run to check)

| Step | What must hold | Enforced by |
|---|---|---|
| Local, before a pull request | the full backend and browser suites; the secret scan with CI's gitleaks (`scripts/local-secret-scan.sh`) | you (nothing can force this) |
| Pull request into `main` | `Backend tests`, `Frontend typecheck + build`, `Docker image builds` **and `Dependency audit`** pass; the branch is up to date; conversations resolved; no force push; admins included | branch protection (`.github/repo-policy.json`) |
| Merge to `main` | the same checks, unless the push is exactly a merged pull request that already passed them; then the dev deploy builds and pushes the image and writes the signed release record | `ci.yml` (`deploy-dev` waits for the tests, the frontend checks and the audit; a failed one stops it, one left out because the pull request passed it does not) |
| Promote to prod | the commit is on `main` and its CI run there is green (`.github/scripts/promote.py`); its release is `dev-approved` and signed (checked again on the prod runner right before deploying); not older than live unless *rollback*; prod rolls back by itself if unhealthy; the website follows only a successful backend deploy of the same commit | `promote.yml`, `deploy-oracle.yml`, `.github/scripts/release.py`, `prod-site.yml` |

There is no second long-lived branch, so there is no promotion pull request, no sync pull request, and `main` is never
"ahead" of anything. Prod changes only when someone with write access runs **Promote to prod**.

Two things no workflow can enforce are written in `.github/repo-policy.json` and compared with the live repository by
one read-only command:

    python3 .github/scripts/check_repo_policy.py     # exit 0: matches; 1: lists each difference

Run it after changing any repository setting, and now and then. A setting changed on purpose is changed in that file in
the same pull request (a test keeps the file consistent with the job names in `ci.yml`).

**Known limits, on purpose and written down:**
- The human gate on prod is starting the **Promote to prod** run. GitHub refuses a required reviewer for the
  `oracle-prod` environment on this plan (HTTP 422), and a second reviewer would be the same person anyway. The checks,
  the dev-approved signed release and the automatic rollback stand behind that click. If the plan changes, add the
  reviewer and set `required_reviewers` to 1 in the policy.
- The workflow file that runs a promotion is `main`'s current one (that is how GitHub runs workflows); the deploy files
  and scripts it deploys with are the promoted commit's, which its release key covers.
- The promotion gate reads the `CI` run and, when the frontend changed, the `Deploy dev websites` run of the commit;
  both must be green.
- Promoting an older commit (a rollback) rewrites that release's record, which makes it the newest promotion; a newer
  release still waiting then counts as passed over for the registry cleanup (after 14 days and beyond the newest five).
  That fails safe: promoting it later is refused because its record is gone, and a newer merge makes a new one.
- The registry keeps a `dev-approved` release only while it is newer than the newest promotion; one passed over is
  cleaned up after 14 days like any other (`release.py cleanup-plan`). Promoting a release that old fails safely: its
  record is gone, so prod refuses it.
- The policy check needs someone who administers the repository (`gh` signed in); a scheduled run would need a token with
  the Administration (read) permission, which is an owner step (`docs/OWNER-STEPS.md`).
