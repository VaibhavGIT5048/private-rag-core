# Data flows: where user data goes

Task T1.1.1. Written from the code on `develop` (31 Oct 2026). `tests/test_data_flows.py` fails if the code
gains an outside host, a secret setting or a database table that is not listed here, so this file cannot
drift quietly. What the code cannot show (a provider's own retention) is marked **not verified**.

## Upload

1. **Browser** sends the file to `POST /ingest/async` on the API (`api.citelyapp.tech`, dev: `dev-api`) with the
   user's login token and selected workspace. Once the API names are proxied (docs/CLOUDFLARE-FRONT.md), the request passes through Cloudflare's
   network first, which decrypts and re-encrypts it in transit: it sees the file bytes, questions, answers, sign-in
   details and the visitor's IP address, and caches no API response. Cloudflare Turnstile and the sign-in providers only see sign-in, never files.
2. **API** (Oracle VM) checks membership and upload permission, then applies the selected workspace's file, storage
   and plan limits. It reserves storage bytes (`storage_reservations`) and an upload unit (`ledger_entries`) before
   accepting the job. When processing succeeds, it commits storage (`storage_ledger`) and records the ready document.
   The original is under `data/documents/<workspace>/<document>/` and the document row holds its name, page and chunk counts.
   An interrupted job releases unused storage. The upload unit is released before any paid work or settled after work starts.
3. **Parsing** picks a parser by extension (`APP/parsers/router.py`):
   - `.txt .md .json .log .csv` never leave the server.
   - `.pdf`, `.pptx`, `.xlsx` are read locally first; the whole file goes to Azure Document Intelligence, then
     Mistral OCR, only when local extraction is too weak.
   - `.docx .tiff .bmp .heif` always go to Azure Document Intelligence. `.jpg .jpeg .webp` go to Mistral OCR first.
4. **Chunking and embedding.** The text is cut into chunks. On prod and dev the chunk text goes to Cloudflare
   Workers AI (bge-m3) to be turned into vectors (`EMBEDDING_BACKEND=cloudflare`). Vectors and chunk text are
   stored in Qdrant on the same VM, with the owner's id on each point.
5. **Page images** found inside a file are saved as evidence assets and sent to Azure Document Intelligence for
   text (`APP/extraction/worker.py`), under per-upload and daily spend caps. Results land in `evidence_*` and are
   cached in `extraction_cache`.
6. **Categorising.** The file name and the first part of the text go to Jev (`api.typesafe.ai`); if Jev is
   unsure or down, the same text goes to the chat model instead.

## Question

1. **Browser** sends the question, chosen document ids and selected workspace to `POST /query` or `/query/stream`.
2. **API** authorizes the workspace and documents and claims the browser's question id. Redis can locate an exact grounded
   repeat for the same actor, conversation and document revisions before paid admission. Redis keeps a turn reference and
   PostgreSQL returns the saved answer and its sources. A hit saves a fresh turn without a
   model call, embedding, or point charge. For a miss, the API reserves points from the workspace allowance. It looks in `answer_cache`, then embeds the question with Cloudflare Workers AI and searches Qdrant
   for that workspace's chunks. A named retry can return the saved answer from `question_requests`.
3. **Chat model.** The question and the retrieved chunks go to Azure OpenAI (gpt-5-mini, UAE North) in prod and
   dev. If no Azure key is set the code falls back to OpenAI directly (`OPENAI_API_KEY`); neither environment
   sets it. With an Azure pilot configured, the gateway reserves estimated spend before each Azure dispatch and
   settles against the provider's reported tokens. The Azure price profile keeps the source rates and the pilot has separate
   daily and calendar-month monetary ceilings. The reports group provider spend with the question or classification that incurred it.
4. The answer and its sources are stored in `chat_turns` (question, answer, sources) and `answer_cache`, and
   streamed back. The activity log (`events`) records the type of event, the user, country and timezone, never the
   question or the file name.
5. The gateway settles the reservation using the measured chat tokens and records measured embedding usage separately. The
   workspace allowance endpoint returns the caller's own usage percentages and resource totals. The admin ledger endpoint
   returns aggregate units, token counts, points and estimated costs to the site admin.

## Organization document chat

An active owner or editor reads and posts chat through HTTP scoped to the organization and ready document. The transaction assigns the document sequence and uses the authenticated author and client message ID
to recognize retries. A committed message is published to a Redis channel scoped to that document. Clients
can read missed messages from PostgreSQL using the last sequence they have seen.

The authorized HTTP route issues a 30-second live ticket. Redis stores its hash, the organization and
document scope, and the issuing session's digest, version and expiry. The WebSocket consumes the ticket once
and checks the current session, account, membership and document before giving access. Redis also stores
short-lived presence IDs and typing limits. Neither signal writes a message or counts as document activity.

## Organization icon, logo and personal avatar

An avatar is settings, not an image: the profile row holds a style, three palette indexes, part names and an initials switch, which the server
accepts only if the picker can produce them (extra keys and image addresses are refused). Only the person who owns the profile can write it, and
no other person's avatar is shown anywhere.

An organization's icon is a short JSON value on the organization's `workspaces` row: a Lucide icon on a colour, initials on a colour, or a
reference to an uploaded logo. Only the owner writes it. A logo is uploaded as a raw PNG, JPEG or WebP body, checked by its bytes (never
SVG), limited in size and pixels before decoding, redrawn onto a new image so no metadata or trailing data survives, and stored as a PNG of at most
256 pixels in the logo folder under the organization id and a random version. Members read it through an authorized route; a person with a live
invitation reads it through their own invitation. Replacing or removing the logo deletes the old file at once; a file no organization points to
and older than ten minutes (a purged organization, a deleted account) is removed by the once-a-minute sweep.

## Organization inactivity warning

`workspaces.org_last_activity_at` holds when the organization last had qualifying activity (chat, upload, file open, highlight, note save; not
sign-in, presence or typing). After 72 quiet hours the once-a-minute job creates one `org_warning_outbox` row for that cycle and emails the
verified owner (the owner's address and the organization's name only). The row records attempts, the next try, the provider's confirmed acceptance
and a terminal failure. Acceptance starts a 24-hour deadline; member activity or the owner's Keep starts a new cycle. The warning is shown to every
member as a deadline; nothing about it is stored beyond that row. At the deadline the existing close and purge path runs.

## Upgrade feedback

The signed-in workspace sends the submission ID and feedback to the server. The server stores an Activity event once per
actor and submission ID. The Admin Activity filter shows Upgrade feedback. The modal confirms after the server saves the
submission.

## Deletion

`DELETE /documents/{id}` (`APP/rag/service.py` `remove_document`) removes, for that owner and document:
the in-memory and Redis copies of the parsed document; the `documents` row; its `chat_turns`, `annotations` and
`answer_cache` rows; the owner's `extraction_cache`; the `evidence_*` rows (cascade); the Qdrant points; and the original and index folder.

Copies already sent to the services below are outside our control: **not verified** per provider (Azure, Mistral, Cloudflare, Jev); check each provider's data
retention terms before promising full erasure.

## Outside services

| Service | Operator and region | Receives | Settings and addresses |
|---|---|---|---|
| Azure OpenAI | Microsoft, UAE North | Questions and retrieved chunks; filenames and text excerpts when Jev falls back | `AZURE_OPENAI_ENDPOINT`, `AZURE_OPENAI_API_KEY` |
| OpenAI | OpenAI | Same as Azure OpenAI, only when no Azure key is set (not used in dev or prod) | `OPENAI_API_KEY` |
| Azure Document Intelligence | Microsoft, Central India | Whole files or page images (OCR fallback) | `AZURE_DOC_INTEL_ENDPOINT`, `AZURE_DOC_INTEL_KEY` |
| Mistral OCR | Mistral AI | Whole PDFs and images (OCR) | `api.mistral.ai`, `MISTRAL_API_KEY` |
| Cloudflare Workers AI | Cloudflare | Chunk text and questions, to make vectors | `api.cloudflare.com`, `CLOUDFLARE_API_TOKEN` |
| Datadog (monitoring) | Datadog, US5 site (`us5.datadoghq.com`); no personal data, so no EU location is needed | Counts and timings only: requests by route template and status, refusals (too large, locked, rate-limited), email failures, budget warnings, dependency up or down; the VM's CPU, memory and disk; container names and memory. Never an email address, IP address, token, question, answer or document content (`tests/test_metrics.py` checks the packets). Logs, traces and process lists are switched off | `us5.datadoghq.com`, `DD_API_KEY` (on the VM only, `/opt/citely/datadog.env`), `STATSD_HOST` |
| Jev (Typesafe) | Typesafe | File name and the first part of each file's text | `api.typesafe.ai`, `JEV_URL`, `TYPESAFE_API_KEY` |
| Azure Communication Services | Microsoft, data location India | Recipient address and message: sign-in codes, reset links, admin notices | `ACS_PRIMARY_CONNECTION_STRING` |
| Google sign-in | Google | Sign-in code exchange; returns the user's email | `accounts.google.com`, `oauth2.googleapis.com`, `www.googleapis.com`, `GOOGLE_CLIENT_SECRET` |
| GitHub sign-in | GitHub | Sign-in code exchange; returns the user's email | `github.com`, `api.github.com`, `GITHUB_CLIENT_SECRET` |
| Cloudflare Turnstile | Cloudflare | Visitor's challenge token and IP address | `challenges.cloudflare.com`, `TURNSTILE_SECRET_KEY` |
| Cloudflare Web Analytics | Cloudflare | Page views from the visitor's browser (no account data), only if the visitor accepted analytics in the cookie notice (`lib/consent.mjs`); we read the counts back | `static.cloudflareinsights.com`, `CLOUDFLARE_ANALYTICS_TOKEN` |
| UptimeRobot | UptimeRobot | Nothing about users; we read uptime numbers | `api.uptimerobot.com`, `UPTIMEROBOT_READONLY_KEY` |
| Google Fonts | Google | The reader's IP, when they open one of our emails | `fonts.googleapis.com` |
| Oracle Cloud VM | Oracle, Frankfurt | Everything stored: API, PostgreSQL, Qdrant, Redis, originals, backups, container logs | `DATABASE_URL`, `DATABASE_ADMIN_URL`, `APP_ROLE_PASSWORD`, `QDRANT_URL`, `QDRANT_API_KEY`, `REDIS_URL`, `REDIS_STATE_URL`, `JWT_SECRET_KEY`, `DEV_API_KEY` (dev only: the API refuses requests without it) |
| Cloudflare Pages | Cloudflare | Dev, hack and admin sites: static files only | `ADMIN_CONSOLE_URL`, `APP_PUBLIC_URL` |
| Cloudflare proxy (API) | Cloudflare | Every request to `api.` / `dev-api.citelyapp.tech`, in the clear inside Cloudflare while in transit: files, questions, answers, sign-in details, IP address. Not cached. Applies once the API records are proxied and `CF=on` (docs/CLOUDFLARE-FRONT.md) | `deploy/oracle/cloudflare-ips.txt` |
| GitHub Pages | GitHub | Prod website: static files only | `vaibhavgit5048.github.io` |
| GitHub (code and CI) | GitHub | Source, build logs, deploy secrets. A runner on the VM calls out to GitHub. No user data | none |

## Stores

PostgreSQL, one database per environment on the VM. Every row below is keyed by `owner_id` or `user_id` unless noted.

| Table | Holds |
|---|---|
| `users` | Email, password hash, lockout state, privacy policy acceptance, the highest workspace revision the owner ever deleted (so revisions never repeat) |
| `auth_identities` | Google and GitHub account ids linked to a user |
| `workspaces` | Each workspace (personal, team or organization): its kind, name and state. A personal workspace has the user's own id. Written only by the server |
| `memberships` | Who belongs to a team or organization workspace, with their role and state (a personal workspace has no row: its user is its owner). A person reads only their own rows; written only by the server |
| `denials` | Each request the permission service refused: when, who, the kind of thing, the action, the reason. Never the thing's id or any document text; at most 30 per person per minute; deleted after 90 days |
| `plans` | The plans a workspace can be on (Free, Plus, Team and the hidden Internal one): name, order, whether it is shown. No personal data. Written only by the server |
| `entitlements` | What each plan allows, and the overrides set on one workspace (a key, a value, who set it, when and why). A workspace's overrides are deleted with its account. Written only by the server |
| `workspace_plans` | Which plan each workspace is on, and when and by whom it last changed. Deleted with the workspace. Written only by the server |
| `model_rates` | What a unit of each paid action costs, per model. No personal data; empty until credits are enforced. Written only by the server |
| `ledger_entries` | One row per reservation of a paid call (a question, an upload, a picture read, an embedding): the workspace billed, the person who made it, the feature, the model, the amounts reserved and charged, the token counts, an estimated cost, and the times. Never a question, an answer or any document text. When an account is deleted the person's id is removed from its rows and the rows stay (the spend is the platform's record). Written and read only by the server |
| `embedding_budget_daily` | How many Cloudflare embedding tokens have been used on each UTC day, to stay inside the free allowance. A number per day, no person and no text. The admin "reset today" does not clear it |
| `catalog_spaces`, `catalog_folders`, `catalog_collections`, `catalog_collection_documents`, `catalog_placements` | The folder catalog of a workspace: its spaces, folders, collections, which documents are in each collection, and where a document sits (space and folder). Names a person typed for folders, collections and spaces, never document text. Organization members read the shared catalog. Editing uses the workspace's arrange permission. Deleting a document removes its placements and collection memberships. Organization purge removes the catalog. A departing member's account deletion removes that member's personal catalog and preserves the shared catalog |
| `catalog_migration` | One row per person: whether their folder catalog has moved from the browser-written record to the tables above (pending, migrating, verified, failed), the revision of the old record that was read, when, and the error if it failed (a field name or a short reason, never document text) |
| `workspaces.org_icon` | (a column, not a table) The owner's choice of organization icon as JSON, or a logo version. Deleted with the organization; the logo file is removed with it |
| `person_profile` | A person's own settings (display name, layout and similar), one row per person, the same in every workspace they belong to. Only what the person typed into their settings, up to 8 KiB, never document text. Removed with the account |
| `otp_codes` | Hashed one-time codes |
| `password_reset_tokens` | Hashed reset tokens |
| `trusted_browsers` | Hashed tokens for remembered browsers |
| `revoked_sessions` | SHA-256 digests of individually signed-out session tokens, retained only until their original expiry |
| `email_links` | A link emailed to an inbox to finish an email-and-password sign-up: only the hash of its random token, its purpose, the address, an expiry and when it was used; kept until it expires. It signs nobody in. |
| `access_approvals` | Approved email addresses |
| `demo_requests` | Name, email, phone and comment from the demo form (not keyed by user) |
| `documents` | File name and counts for each upload, its automatic category and where tagging stands (todo, tagged, uncategorized or failed), with its attempt count and next retry time |
| `sample_documents` | The shared sample workspace files (not keyed by user) |
| `chat_turns` | Questions, answers and sources, with the conversation each belongs to and the question's id: the only copy of chat history (the workspace reads it, never writes it) |
| `answer_cache` | Cached answers and sources |
| `annotations` | Highlights anchored in a document |
| `notes` | Each conversation's notes |
| `note_revisions` | Earlier versions of notes |
| `org_quick_notes` | A member's short status note in one organization (up to 120 characters, who it is for, when it expires, at most 24 hours). One per member; a new one replaces it; deleted with the membership or the organization (keyed by author and organization) |
| `org_quick_note_reactions` | Which of the fixed reactions each member put on a quick note |
| `user_state` | Workspace state: folders, conversations, settings |
| `storage_ledger` | Bytes each owner has stored |
| `storage_reservations` | Bytes held for uploads in progress |
| `ingest_jobs` | Each upload's progress (queued, running, succeeded, failed), its file name, the result or error; kept a day after it ends |
| `question_requests` | Each question the workspace named by id: asked or answered, a fingerprint of what was asked, and the answer kept for a retry; kept a day |
| `usage_totals` | Running usage counts per owner |
| `usage_daily` | Daily usage counts |
| `usage_account_daily` | Daily usage counts per account |
| `api_requests_daily` | Request counts per bucket (no user data) |
| `app_settings` | Admin-set limits and switches (not keyed by user) |
| `events` | Activity: type, user, email, country, timezone |
| `feedback_notices` | The admin email about one Plus-form submission: its state (pending, claimed, sent, failed, skipped) and attempts; no feedback text |
| `platform_budget` | One row: whether AI spend is `open`, at its `warning` line or `paused_free` (free workspaces refused), the day or month window that was decided for, since when and why. Figures about the platform's own spend only; no person, no text. Written only by the server |
| `platform_switches` | The kill switches that are on: which scope (all free usage, a plan, a feature, or one person's id), the admin's reason (never a document or a secret), who set it and when. A person's switch is deleted with the person. Written only by the server |
| `key_rotations` | The date the owner recorded for the last rotation of each provider key, by the key's setting name (for example `AZURE_OPENAI_API_KEY`), and who recorded it. Never a key, never part of one. Written only by the server |
| `alert_marks` | One row per alert email already claimed (the kind, such as `spend_spike`, and the clock hour or budget window), so one email is sent per kind per hour; deleted after 7 days. No person, no address, no text. Written only by the server |
| `org_invitations` | One row per invitation to a personal organization: the organization, the invited email address (as typed and canonical), the role offered, who invited, its state (issued, accepted, expired, revoked) and times. No token: the invited person finds it by their own verified email. Nobody's request reads it; named functions in the server do. Deleted with the organization |
| `document_views` | Who opened which file of a personal organization and when (one row per file and person, moved forward at most once a minute): the owner's "last viewed". No text. Only the owner is sent it. First-page thumbnail requests leave it unchanged. Deleted with the file or the organization |
| `org_messages` | Shared chat text, document, organization, per-message cursor, optional retry key and author reference. Active owners and editors read through the organization scope. Writes require service access. Author references are cleared on account deletion. Rows are deleted with the document or organization. |
| `evidence_files` | One row per document with page images |
| `evidence_regions` | Page regions and their saved image paths |
| `evidence_inventoried` | Which documents had their pictures inventoried (a marker, no content) |
| `evidence_records` | Text read from those regions |
| `evidence_jobs` | The queue of OCR jobs |
| `extraction_charges` | OCR spend ledger |
| `extraction_cache` | OCR results keyed by image hash |

Other stores: Qdrant (chunk text and vectors, per owner), Redis (a cache of parsed documents, no persistence), a second Redis for rate limits and cooldowns and for the hourly count of paid-call attempts per address that raises the safety alert (counters only, the address counter expires two hours after its first use, saved to disk, each key expiring with its window; keys hold a keyed hash, never an email address or IP),
the originals folder `data/documents/`, and container and Caddy logs on the VM.

## Gaps found while tracing

Fixed (31 Oct 2026, PRs #151 and #152):

1. OCR text survived deletion. `extraction_cache` rows are now deleted with the document and with the account,
   and a result that arrives after its document was deleted is not stored.
2. File names reached the logs. The categorizer now logs the file extension; a test fails if any log call
   names a file, address or question.
3. Vector search could fail open. A vector store now refuses to exist without both an owner and a document, and
   every search and delete carries both.

Open:

4. **No tenant column.** Closed on PostgreSQL (T1.1.3), which dev runs now and prod runs from its switch
   (Nov 2026): the API logs in as a role that row-level security confines to the tenant the server sets from the
   verified login (each user is their own tenant; the policies read `owner_id`; see `APP/rls.py`). Admin pages and
   background workers are marked as the system. PostgreSQL is the only database (local runs and the tests too),
   so row-level security applies everywhere. Still open: the identity tables (`users`, sign-in codes, `events`) are read before anyone is
   logged in, so they are guarded by application checks, not by policies.

## Admin console policy

Every page of `admin.citelyapp.tech` carries a Content-Security-Policy meta tag with the SHA-256 hashes of its own inline scripts (`scripts/add-admin-csp.mjs`, run by `npm run build` for the admin site). The page may connect only to itself and the environments' API origins. `frame-ancestors 'none'` is sent as a header by Cloudflare Pages (`public/_headers`). Checked in CI by `npm run test:browser:admin`.
