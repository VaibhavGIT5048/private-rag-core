# Deployment: dev and prod environments

| | dev (review) | prod (live) |
|---|---|---|
| **Frontend** | `https://dev.citelyapp.tech/` (Cloudflare Pages) | `https://citelyapp.tech/` (GitHub Pages) |
| **Backend** | `https://dev-api.citelyapp.tech` | `https://api.citelyapp.tech` |
| **Built from** | `develop` | `main` |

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

## How the frontends are published

GitHub Pages publishes exactly **one artifact per repository**, so a single
workflow run (`deploy-frontend.yml`) checks out `main` and `develop`
separately and builds each from its own source: prod from `main` for GitHub
Pages, dev (and the admin console) from `develop` for Cloudflare Pages. Old
`citelyapp.tech/dev/` links forward to the same page on `dev.citelyapp.tech`.

The consequence to understand: a push to `develop` *does* republish prod — but
it rebuilds prod **from `main`**, so live content only changes when `main`
changes. **Merging to `main` is the promotion step.** Nothing reaches prod
merely because dev moved.

The backend follows the same merges (`deploy-oracle.yml`): a merge to
`develop` deploys dev, and a merge to `main` deploys prod, using only a release
(the image together with the deploy files) whose dev deploy came up healthy
(`deploy/oracle/README.md`, "How changes reach the VM").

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
