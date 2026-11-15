# Implicit state machines in Citely

Written for the owner and for whoever fixes these, human or agent. Found on 2026-11-13 by reading the whole system
(backend `APP/`, frontend `Citely-Modernist-Next-Final/`, `deploy/oracle/`, `.github/`), then re-checked against
`main` (`153805e`) for the most serious ones. Status as of 2026-11-15: Phase A done (both halves of each machine), not yet deployed.

## What an implicit state machine is

Something that moves through states (an account, a session, a job, an upload, a sign-in, a deploy, a screen) without
those states and the moves between them being declared in one place. The states hide in a status column, booleans,
nullable timestamps, counters, Redis keys, JWT claims, cookies, `localStorage` keys, marker files or image tags, and the
moves are scattered `UPDATE`s and `if`s. Stateful or stateless is a different question: it only says where the state
lives. Almost every machine is stateful by nature; being stateful is fine, being implicit is the bug.

The rule from now on (the `tdd-pentest` skill, section 1): no new implicit state machine, and every fix below turns one
into an explicit one. Frontend and backend halves of a machine are fixed together, in the same piece of work.

## Why they keep appearing: three root causes

1. **No single owner.** The same fact lives in two to four places (database, Redis, `localStorage`, memory) and the
   copies drift. Typical case: the server knows an account is suspended, the browser still shows it as signed in.
2. **Scattered, unguarded moves.** Plain `UPDATE`s with no check of the current state, check-then-act instead of an
   atomic compare-and-set, side effects and audit written separately or not at all.
3. **No exit from non-terminal states.** Nothing times out a crashed job, an `ingesting` row or a stuck `running`
   region; a crash, restart or closed tab leaves them forever.

## The permanent fix, the same pattern every time

- **One owner.** The server owns business state; the frontend renders what `/me` and the API return and never keeps an
  authoritative copy.
- **Declared states and moves.** One enum or constrained column, one allowed-transitions table, and one transition
  function that every caller uses. No other code writes the state.
- **Atomic, guarded moves.** `UPDATE ... WHERE id = ? AND state = ?` (or Redis `INCR` and decide on the returned value);
  the side effects of the move and its audit event in the same transaction.
- **An exit from every non-terminal state.** A reconciler, timeout or retry policy for anything a crash or closed tab
  can interrupt; nothing that must survive a restart lives only in memory.
- **Idempotent retries.** A retried request carries an idempotency key and cannot charge, create or apply twice.
- **Tests.** Every allowed move, every refused move, two moves at once, and recovery from each interrupted state.
- **Frontend.** One reducer per flow with named states instead of booleans that combine into impossible states; stale
  requests cancelled; a 401 handled the same way everywhere.

## All 21 machines

Twelve span both sides (the server holds the truth, the client caches or drives it), six are backend only, three are
frontend only. Risk: 7 high, 8 medium, 6 low. "Kind" says where the state lives: stateful means it outlives one
process (database, Redis, disk, registry, browser storage); stateless means a token, environment variables or memory.

| # | Machine | Part | Kind | Risk | Status |
|---|---|---|---|---|---|
| 1 | Account access status, approvals, demo status | Both | Stateful | High | **Done** |
| 2 | Session validity and identity | Both | Mixed (token, database, `localStorage`) | High | **Done** |
| 3 | Sign-in: password lock, emailed code, code lock, trusted browser | Both | Mixed (Redis, database, ticket JWT) | High | **Done** |
| 4 | Held sign-up and verify (now: an emailed sign-up link) | Both | Stateful | High | Fixed, local |
| 5 | Password reset | Both | Stateful | Medium | Fixed, local |
| 6 | Privacy policy acceptance | Both | Stateful | Medium | Fixed, local |
| 7 | Document upload, ingest, ready or failed | Both | Stateful + in-memory jobs | High | **Done** |
| 8 | Asking a question, chat save and charge | Both | Stateful | Medium | Fixed, local |
| 9 | Usage quota and refunds | Both | Stateful | Medium | Fixed, local |
| 10 | OCR evidence jobs and charges | Backend | Stateful | Medium | Fixed, local |
| 11 | Categorization | Backend | Stateful | Low | Fixed, local |
| 12 | Release promotion in CI (dev → prod) | Backend | Stateful (registry) | Medium | Fixed, local |
| 13 | VM deploy (`deploy.sh`) | Backend | Stateful (disk) | High | **Done** |
| 14 | Startup config gates | Backend | Stateless (environment) | High | **Done** |
| 15 | Admin console environment state | Frontend | Browser memory + `sessionStorage` | Medium | Fixed, local |
| 16 | Document viewers | Frontend | Memory | Low | Fixed, local |
| 17 | Cookie consent and the analytics beacon | Frontend | `localStorage` | Medium | Fixed, local |
| 18 | Dev-key unlock | Both (frontend + Caddy) | `localStorage` | Low | Fixed, local |
| 19 | Demo request | Both | Stateful | Low | Fixed, local |
| 20 | Optimistic revisions (state, notes) | Backend | Stateful | Low | Fixed, local |
| 21 | Presence and warmup | Both | Memory | Low | Fixed, local (formalised) |

### Phase A (the high-risk set, fixed first): done

#1, #2, #3, #7, #13 and #14, each with its frontend and backend halves together, on the local branch
`fix/account-state-machine` (worktree `citely-worktrees/state-machines`), committed locally, not yet pushed. On the
way, SQLite was removed: PostgreSQL is the only database (`3c91f18`), which also removed the deploy's SQLite switch.

| # | Commits | What changed |
|---|---|---|
| 1 | `897d674`, `8f85061`, `7b877f7` | `db.transition_account` is the only writer of an account's status (declared moves, compare-and-set, effects and audit in one transaction); one account per inbox; OAuth by inbox; the frontend takes status from `/me`, and the declined page can check again |
| 2 | `d0c36d9`, `7b877f7` | `db._end_sessions_in` ends sessions the same way on every path (codes included); logout audited; `/me` is the only identity; every tab follows a sign-out or another account; the admin console has its own session cookie |
| 3 | `96fcd34` | both sign-in locks in the shared store, counted before the check, the code lock decaying; dead lock columns dropped; trust opt-in; the sign-in form freed after Back |
| 7 | `c0dc3c7` | upload jobs in PostgreSQL with declared moves; startup recovery of what a stopped process left; ready-only documents; the workspace reconciles rows with the server's jobs, keeps Ready documents Ready, re-asks for a missing file, resumes after Back |
| 13 | `3c91f18`, `797b320` | no SQLite switch or `pg/migrated` marker; one deploy at a time (`flock`); a rollback restores the whole release (image, runtime values, frozen settings, Caddy files); dev without its key stops in preflight |
| 14 | `ada4a57` | the startup guard is always on; the user-protecting switches are required in dev and prod |

Getting onto the VM is `scripts/ssh-vm.sh` through OCI Bastion (docs/VM-ACCESS.md).

### Phase B (the medium set): fixed locally

#5, #6, #8, #9, #10, #12, #15 and #17, both halves together where a machine has two, on the same branch (#12, #15
and #17 built on their own branches and merged in). Not yet pushed.

| # | Commits | What changed |
|---|---|---|
| 5 | `05b36f2` | the request finds the account the way the reset does and writes to the account's address; request and completion audited (completion in the same transaction as the password); the verify address forgotten once used; a finished reset confirms |
| 6 | `05b36f2` | the server refuses workspace routes until the current version is accepted (admin console exempt); `/me` and sign-in return both versions; accepting names the version shown (409 if not current); audited in the same transaction |
| 8 | `05b36f2`, `5c1cd74` | `client_question_id`: claimed (asked), answered (response kept), retried for free, freed on failure, taken over when stale, 409 while busy; the workspace keeps one id per question, separates saving from asking, merges a conflicting save by message id, has Stop, reads a garbled stream as an error, queues writes per record and saves the conversation as it is when the write runs |
| 9 | `05b36f2` | the unanswered-question refund cap is one guarded update of the charged counter row (`usage_account_daily.refunded`), on the quota's day; the workspace shows "usage unknown" instead of unlimited |
| 10 | `c47f2f9` | `store.move_job` is the only writer of job and region state (declared moves, compare-and-set); `pending` became a retryable `failed`; every claimed run ends; interrupted work found by age (replica-safe) instead of a startup sweep |
| 12 | `a86295c`, `ecaf72b` | see its section |
| 15 | `58cbc0a`, `625e559` | see its section |
| 17 | `9439f31` | see its section |

The findings from the Phase B pen test are fixed too, each permanently:

| # | Finding | Fix |
|---|---|---|
| 8 | A question id reused for another question returned the old answer | the id is bound to a fingerprint of what was asked (`037fed7`) |
| 8 | The server was not the only writer of chat history (the workspace record kept the messages too) | every answer is a turn of its conversation (`conversation_id`, `client_question_id`), the answer names its `turn_id`, the workspace reads `GET /conversations/{id}/turns` and never writes messages; a record's older messages are shown read-only and never rewritten; Clear deletes the conversation's turns on the server; a document's old history route and its delete reach only turns from before conversations were named |
| 8 | A save meeting a conversation deleted in another tab wrote it back | refused with a message (`037fed7`) |
| 12 | Anyone able to run a workflow with package write access could hand-write an approval | records are signed with `RELEASE_SIGNING_KEY` (oracle-dev / oracle-prod environment secret, develop / main only); prod's last check verifies the signature (`120f9f3`) |
| 17 | A loaded script sent one last report as the page reloaded after a withdrawal | every report is gated when sent (sendBeacon, fetch, XHR): consent, a counted address, not leaving for a private page (`4c19042`) |
| 15 | Leaving and coming back mid-approval re-enabled the row | busy rows live in one store outside the section; the section showing that scope reloads when the change ends (`2a1139a`) |
| 6 | A page without the version check could still accept | a request that does not name the version is refused with 409 and asked to reload (`5a51376`) |

### Phase C (the low set): fixed locally

#11, #16, #18, #19, #20 and #21, each with its frontend and backend halves together, on the same branch. With them all 21
machines are declared, owned and guarded; the sections below say how.

## Each machine in detail

File and line references were taken on 2026-11-13 and shift as code changes; search for the function names if a line
has moved. "Verified" means confirmed by reading the code path (and, where marked, by a failing test); "unverified"
means a likely problem not yet proven.

### 1. Account access status, approvals, demo status (both, high)

- **State:** `users.status` (`pending`, `approved`, `declined`, `suspended`) with `status_reason` and
  `status_changed_at`; an `access_approvals` row per canonical email; `demo_requests.status` (`pending`, `approved`,
  `declined`); `users.email_verified`. On the frontend, `rag.user.status` in `localStorage`, set at sign-in and never
  refreshed, and the `X-Citely-Account` response header.
- **Moves before the fix:** the admin route (`APP/admin.py`, `change_status`), `approve_email`
  (`APP/accounts/demo_access.py`), `approve_access` (`APP/db.py`) and the starting status from `initial_status`
  (`APP/accounts/account_access.py`).
- **What was wrong (verified):**
  - `set_user_status` wrote without checking the current status: approve revived a suspended account, decline weakened
    a suspension.
  - Suspend and decline kept the inbox's approval; OAuth matched the email exactly, not by inbox, and
    `email_canonical` had no unique index. A suspended user could sign in with a `name+tag@` alias and get a second,
    approved account.
  - `demo_requests.declined` could never be set (`mark_demo_requests` had no callers).
  - Read-then-write without a lock in the admin route; the status change by `approve_email` was not audited.
  - Frontend: `landingFor` uses the status from sign-in, so an account approved later still lands on `/review`; the
    declined page has no re-check button; anything but declined reads as "under review".
- **Fix (backend, done):** `db.ACCOUNT_TRANSITIONS` declares approve (pending, declined), decline (pending), suspend
  (approved), unsuspend (suspended); `db.transition_account` is the only writer of `users.status`, a compare-and-set
  that raises `TransitionRefused` (409 at the route). In the same transaction: moves that take access away end every
  session, withdraw the approval and decline pending demo requests; moves that grant access record the approval; the
  audit event is written. A unique index on `users.email_canonical`; startup refuses a database that already breaks it
  (a count, never the addresses). OAuth links an alias to the existing account.
- **Fix (frontend, open):** read the status from `/me` on every load; add "check again" to the declined page; show
  each status as itself.

### 2. Session validity and identity (both, high)

- **State:** `users.token_version` against the JWT claim `tv`; `revoked_sessions`; the `citely_session` cookie
  (host-only on the API host). Frontend: `rag.user` and `rag.jwt` in `localStorage`, Shell's `session` and `loading`,
  and the `rag:signed-out` window event.
- **What was wrong:**
  - Backend (verified): suspend, decline and admin-sent reset links did not bump `token_version`, so unsuspend revived
    every old token, including a stolen one. Live sign-in codes survived a password reset and sign-out-everywhere: a
    sign-in started before the reset could be finished after it (proved by a failing test). Logout wrote no event.
  - Frontend (verified): `session()` calls `getMe()` and throws the answer away, so the shown user is always the
    `localStorage` copy (`lib/adapter.ts:35-38`). The admin console sets the same cookie as the workspace, so an admin
    sign-in in the same browser makes the workspace show user X while it works on the admin's data, and signing out of
    the console signs the workspace out. No `storage` listener anywhere, and the Next pages don't listen for
    `rag:signed-out`. A 403 without an account header leaves `rag.user` in place. A race at page load can delete a
    fresh `rag.user` (unverified).
- **Fix (backend, done):** `db._end_sessions_in` moves the token version on, forgets trusted browsers and retires live
  sign-in codes; `transition_account`, `reset_password_with_token` and `end_all_sessions` all use it. Logout records
  `auth.logout`.
- **Fix (frontend, open):** `/me` is the only identity, refreshed on load; Shell listens for `rag:signed-out` and
  `storage`; the admin console gets its own session (its own cookie name and path, or its own API host), which needs a
  backend and Caddy change too.

### 3. Sign-in: password lock, emailed code, code lock, trusted browser (both, high)

- **State:** Redis `login-fail` per canonical email ("5 per 15 minutes"); the ticket JWT (`typ=login_ticket`, 10
  minutes); `otp_codes` with `purpose='login'`; `users.failed_code_attempts` and `code_locked_until`; Redis `login-code`
  cooldown; `trusted_browsers` plus the `citely_trusted_browser` cookie. Frontend: `Auth.tsx` state (`mode`, `busy`,
  `challenge`), `CodeStep`, sessionStorage `rag.oauthState`.
- **What is wrong:**
  - The password lock checks (`throttle.allowed`) and counts (`throttle.take`) in separate steps, so a parallel burst
    passes the check before any failure is counted (verified).
  - Dead columns `users.failed_login_attempts` and `locked_until` are never read or written, so the schema suggests a
    lock that does not exist (verified).
  - The code-failure counter never decays; it resets only at 10 failures or a correct code (verified).
  - A sign-in through `verify_otp` writes `auth.signup` but no `auth.login` (verified).
  - Frontend: "Trust this browser" is ticked by default (`Auth.tsx`, `Admin.tsx`); coming back with Back after starting
    OAuth can leave every button disabled (unverified).
- **Fix:** an atomic Redis `INCR` with expiry that decides on the returned value, as the only lock store; drop the dead
  columns; a time-windowed code-failure counter; `auth.login` on every sign-in path. Frontend: "trust" unticked by
  default; reset the sign-in screen on `pageshow`.

### 4. Held sign-up and verify (both, high)

- **State:** a `pending_signups` row per canonical email (`code_hash`, `attempts`, `attempts_total`, `sends`,
  `code_expires_at`, `expires_at`, `handle_hash`); Redis `signup-code` cooldown. Frontend: sessionStorage
  `rag.signupId` and `rag.pendingEmail`.
- **What is wrong (verified):** a different browser handle deletes the row and starts a fresh budget, despite the
  comment "nothing resets" (`hold_pending_signup`); repeating that every 60 seconds gives 5 new guesses each time.
  Codes are created even when the email cap stops the send. The real bounds are only per IP and Turnstile. A verify
  link in another tab fails exactly like a wrong code. `create_otp` (purpose `signup`) has no callers.
- **Fix:** key the budget by inbox and never reset it (a handle change rebinds the row but keeps its counters); create
  the code only after the send is accepted; a per-inbox daily guess cap; a distinct "open this in the tab you signed up
  from" message.
- **Done (fixed, local), by replacing the design.** Email-and-password sign-up is finished with an emailed link
  instead of a 6-digit code. Signing in is not changed: password, then the emailed code; Google and GitHub sign-up and
  sign-in, and the admin console's code step, are untouched. Enterprise approvals, organizations and seats are deferred:
  a work address gets an ordinary account with standard limits (pending in review mode, like any new account).

  Flow: (1) the person enters a work email and passes the human check; (2) a link is emailed; (3) opening it shows a
  "choose your password" page for that address, using nothing and signing nobody in; (4) submitting the password
  creates the account and uses the link in one transaction; (5) the page says "Account created. Sign in", and the
  person signs in the normal way with any second factor. Nobody is signed in by the link, on any device, so it works on
  a device other than the one that asked without a session ever crossing over.

  | | |
  |---|---|
  | Owner | table `email_links`: one row per emailed link (purpose `signup`, inbox, the SHA-256 hash of its 32-byte token, expiry, used time). No password, code or token is stored before the inbox is proven. |
  | States | issued, used (once, atomically), expired (by time); withdrawn (deleted) when its email is not accepted |
  | Moves | `issue_email_link` (at most 5 live per inbox: at the cap nothing more is issued and no usable link is evicted), `_use_link` (one conditional `UPDATE ... RETURNING`; the other links for that inbox end with it), `withdraw_email_link`. `complete_signup_link` uses the link and creates the account in one transaction; an account that appeared meanwhile (including one made with Google) refuses it, uses nothing, and keeps its own password or none. |
  | Exit | links last 30 minutes; expired rows are removed at startup; nothing lives only in memory |
  | Retry | a replayed or raced link finds it used and is refused (400); a refused email withdraws its link and releases the cooldown; asking again never cancels an earlier link |

  Opening a link changes nothing (`POST /auth/email-link/inspect`, which a mail scanner running the page's script may
  call harmlessly); only submitting a password does (`/auth/signup/complete`). The token travels in the URL fragment,
  which no server or referrer sees, and the page removes it from the address bar at once; the page also reads no
  existing session, so a stale one cannot send the person away. Reset links moved to the fragment too. Sending is
  limited by a per-inbox cooldown and the email caps (all or none: `throttle.take_all`); redeeming is limited only by
  the per-visitor route limits, so a wrong or expired link never limits an address and nobody can lock someone else out.
  Removed: `pending_signups` (dropped at upgrade, none carried forward), the sign-up code routes and emails, the tab
  handle, the daily guess cap, `create_otp`, the old verify page. Kept from the earlier #4 work: the email caps are all
  or none; `throttle.give_back` is documented as clearing a key.
  Not changed here (outside sign-up): Google and GitHub sign-in link to an existing account whose inbox matches
  (`get_or_create_user_for_oauth`); decide separately whether that stays.

### 5. Password reset (both, medium)

- **State:** `password_reset_tokens` (`consumed_at`, `expires_at`); Redis `reset` cooldown; frontend
  `rag.pendingEmail`.
- **What is wrong (verified):** the request looks the account up by exact email, the reset by `_find_user` (lower case
  and canonical too), so a different spelling silently sends nothing. Neither a requested nor a completed reset is
  audited (only the admin-sent link is). `rag.pendingEmail` is never cleared and a successful reset shows no
  confirmation. The consume step itself is correct (one atomic `UPDATE`).
- **Fix:** normalise email once at the schema boundary so every lookup uses the canonical form; audit request and
  completion; the frontend clears `pendingEmail` and confirms.

### 6. Privacy policy acceptance (both, medium)

- **State:** `users.privacy_policy_version` and `privacy_policy_accepted_at` against `PRIVACY_POLICY_VERSION`; frontend
  `rag.user.privacyPolicyAccepted` and the hard-coded `siteConfig.privacyVersion` (`lib/config.ts`).
- **What is wrong (verified):** only the frontend enforces it; `/me` does not return it and no endpoint refuses an
  account that has not accepted. A stored `true` always maps to the client's current version, so bumping the version
  never asks signed-in users again. Acceptance is not audited. A 401 during acceptance leaves the modal with only
  "Sign out instead".
- **Fix:** the server refuses non-open paths until the accepted version equals the current one; `/me` returns both
  versions and the frontend reads them; audit the acceptance.

### 7. Document upload, ingest, ready or failed (both, high)

- **State:** `documents.status` (`ingesting`, `ready`); `storage_ledger` and `storage_reservations`; the in-memory
  `Job.status` (`queued`, `running`, `succeeded`, `failed`, `APP/ops/jobs.py`); quota counters; spool files. Frontend:
  per row in the saved catalog `d.status` (`Queued`, `Processing`, `Ready`, `Failed`), `d.jobId`, `d.uploadError`,
  `d.uploadNote`, `d.id`; in memory `pendingFiles`, `uploadControllers`, `uploadsStopped` (`public/citely.js`).
- **What is wrong:**
  - Backend (verified): a crash or restart mid-ingest leaves a document in `ingesting` and a storage reservation that
    counts against the owner forever; jobs live only in memory, so after a restart a poll gets 404 and the upload quota
    is never given back; `JobStore.mark` accepts any status; `get_document` ignores status, so `/query` and `DELETE`
    accept an `ingesting` document.
  - Frontend (verified): `delete d.jobId` runs before `await saveCatalog()`, so a failed save (for example a 409 from
    another tab) marks a document the server has indexed as Failed (`citely.js:999-1001`); retry after a reload sends
    `file: undefined`; a job that finishes while the tab is closed leaves two rows with the same id; `pagehide` sets
    `uploadsStopped` and nothing resets it on `pageshow`; rows stuck "Processing" with an error are not resumed; there
    is no `e.limit` branch, so over-limit uploads become Failed rows.
- **Fix:** a persistent jobs table with explicit states and guarded moves; a startup and periodic reconciler that moves
  stale `ingesting` rows to failed, releases the reservation and refunds the quota; query and delete only accept
  `ready`. Frontend: reconcile from the server's job-to-document mapping; clear `jobId` only after the save succeeds;
  retry reopens the file picker when the file is gone; reset upload state on `pageshow`; show the limit message.
- **Found by CI on the sync PR and fixed:** a page put away (`pagehide`) while an upload's first request was still going
  cut that request off, and the row stayed "Queued" with no job and nothing to resume it. Coming back (`pageshow`) now
  resends such a row from the file the page still holds; the row's own id makes the server return the job it already
  made, so there is one job (`tests/browser/uploads.spec.ts`, "cut off when the page was put away").

### 8. Asking a question, chat save and charge (both, medium)

- **State:** frontend globals `busy`, `draft`, `work.messages`, `storageVersions`, the `#thinking` node; server chat
  history and the question charge.
- **What is wrong (verified):** a failed save after a good answer looks like a failed question, so re-asking charges
  again and duplicates the question; a chat-record 409 repeats until reload; a question cannot be cancelled (only a
  120-second timer); `JSON.parse` of a stream line is unguarded; Enter does nothing while notes save.
- **Fix:** the server is the only writer of chat history; an idempotency key per question so a retry returns the same
  answer without a second charge; cancel with `AbortController`; a malformed stream is a clean error.

### 9. Usage quota and refunds (both, medium)

- **State:** `usage_totals`, `usage_account_daily`, `usage_daily`; limits in `app_settings['limits']` (cached 5
  seconds); the "paid work started" flag; frontend `usageInfo` and `ApiError.limit`.
- **What is wrong (verified):** the unanswered-question refund cap counts events, then writes, so parallel requests can
  exceed it; refunds use the UTC day and quotas use `QUOTA_TIMEZONE` (Asia/Kolkata); a failed `/me/usage` is treated as
  unlimited.
- **Fix:** enforce the refund cap in the same locked counter transaction as the quota; one definition of "day"; the
  frontend shows "usage unknown".

### 10. OCR evidence jobs and charges (backend, medium)

- **State:** `evidence_jobs.state` (`queued`, `running`, `indexed_pending`, `done`, `blocked`, `pending`), mirrored in
  `evidence_regions.state` (plus `unsupported`); `extraction_charges.state` (`reserved`, `released`, `pending`,
  `reconciled`); `evidence_files.revision`.
- **What is wrong (verified):** `pending` is a dead end, never retried, and the user re-queue excludes it; a database
  error after extraction (outside the try in `APP/extraction/worker.py`) leaves the job `running` until restart, and
  recovery then marks it `pending` forever; job and region state are stored twice; `recover()` is unsafe with more than
  one replica.
- **Fix:** one state column, regions derived from it; a retry policy with backoff and a maximum leading to a visible
  terminal failed state the user can retry; wrap the whole step so it always ends in a terminal state; a database
  advisory lock for recovery.

### 11. Categorization (backend, low), fixed, local

- **State:** `documents.category_state` (CHECK: `todo`, `tagged`, `uncategorized`, `failed`), `category_attempts`, and
  `category_retry_at` (one timestamp: the next time it may be asked, which is also the lease while an attempt runs);
  `categorized_at` is only the time it was tagged.
- **Was (verified):** a document that could not be tagged stayed NULL and went to the paid classifiers again on every
  start. A first fix that gave up after five tries was wrong: five failed calls do not prove a document cannot be
  classified, and it left documents stuck with no way out except a database edit.
- **Outcomes** (`categorize()`): a tag; `UNASSIGNABLE` (a classifier answered but with nothing in the taxonomy, or the
  document has no text); or `None` (no answer: outage, timeout, rate limit). An outage next to an unassignable answer
  stays an outage (the other classifier may still answer), and an unsure Jev answer still beats none.
- **Moves** (all one guarded `UPDATE` each, only on a `todo` row):
  | From | To | When |
  |---|---|---|
  | todo (due) | todo, attempt counted, leased | `claim_category_attempt`: one caller wins; a crash leaves the lease to end, and the attempt stays counted |
  | todo | tagged | a category came back |
  | todo | uncategorized | a classifier answered and nothing fits, or no text (no classifier is asked) |
  | todo | todo, `category_retry_at` later | an outage: bounded exponential backoff, 60 s ×4 each time up to 30 min, 20 % jitter |
  | todo | failed | outages used up `CATEGORY_MAX_ATTEMPTS` (5) |
  | failed, uncategorized | todo, attempts 0 | the admin's retry only (`requeue_categorization`), or the owner sets a category by hand |
- **Restart:** attempts, the next time and the lease are in the database, so a restart resumes and never starts a
  document over; `failed` and `uncategorized` are never asked again automatically. (Documents uploaded before tagging
  existed are `todo` with no attempts and are still tagged once, at start, as before.) The backlog worker lives while any
  `todo` document is left, sleeping until the next is due (at most 30 s at a time), and `ensure_running` makes sure only
  one runs per process, so a retry never starts a second.
- **Admin:** Database section, "Categorization" card: counts by state, the stuck documents (owner address, state,
  tries; no file names), *Retry* per document and *Retry all*. `POST /admin/categorization/retry` is audited
  (`admin.categorize_retry`), moves in one guarded update (a second click queues nothing) and starts the worker.
- **Users:** the document list carries `category_state`; the workspace says "Categorization failed · Retry available"
  for `failed`, "Uncategorized" for the rest, and the person can always set a category by hand. The state is shown, never
  saved in the workspace record.
- **Tests:** `tests/test_categorize.py` (outcomes, backoff, attempts, failed, restart, claim race, crash lease, late
  result, retry), `tests/test_admin.py` (`CategorizationRetryTest`), `tests/test_pg_schema.py`,
  `tests/browser/auto-category.spec.ts`, `tests/browser/admin.spec.ts`.

### 12. Release promotion in CI (backend, medium), fixed, local

- **Now (2026-11-15): one branch, promotion by a run.** `develop` is retired. A merge to `main` deploys dev and approves
  the release; prod changes only by **Promote to prod** (`promote.yml`), started by hand: the commit must be on `main`
  with a green CI run (`.github/scripts/promote.py`), its release `dev-approved` and signed, never older than live
  unless *rollback*; the prod website is built from the same commit afterwards (`prod-site.yml`). Dry run is the
  default. This removed the merge-commit drift between `develop` and `main` (the sync pull requests) and the triple
  test runs. Tests: `tests/test_promote.py`, `tests/test_ci_pipeline.py` (`ProdChangesOnlyByAPromotion`,
  `TheDeployTakesTheReleaseCommitNotMainsTip`), `tests/test_workflow_trust.py`, `tests/test_release_promotion.py`
  (cleanup of passed-over releases).
- **Was:** GHCR tags `content-<hash>-arm64`, `<tag>-devok`, `oracle-dev`, `oracle-prod`; the tag hash covered only
  `APP prompts docker requirements-api.txt .dockerignore`. Verified faults: `-devok` certified the image, not the
  release, so changes to `deploy/oracle/*` reached prod on an older `-devok` even if their dev deploy failed; the tag and
  `-devok` could drift (a failed dev deploy after the tag moved blocked prod); `-devok` was never withdrawn; the GHCR
  cleanup could delete an image still waiting for prod, and even the image `oracle-dev`/`oracle-prod` wrapped (it
  protected only the pointer's own version).
- **Now (`a86295c`, branch `fix/sm-12-ci-promotion`):** a release is the image digest plus the deploy files
  (`deploy/oracle/` and `deploy-oracle.yml`), keyed `release-<image hash>-<deploy hash>` from git, so develop and its
  merge into main name the same release. Its state is one registry tag, the key itself: a small record image whose
  labels hold the release, state and digest (labels, because GHCR's Docker manifest lists drop annotations, seen on a
  local registry). `.github/scripts/release.py` is the only writer; it declares the states and moves and reads back
  every write:

  | From | To | Who |
  |---|---|---|
  | none or any state | `built` | a dev attempt, before `deploy.sh` (withdraws any earlier approval of that release) |
  | `built` | `dev-approved` | dev healthy |
  | `built` | `dev-failed` | dev failed, rollback included, or a later step failed |
  | `dev-approved`, `promoted` | `promoted` | prod healthy (a redeploy of the same release too) |

  Every move but a new attempt must name the digest the record holds. Prod takes only a `dev-approved` or `promoted`
  release and only the digest its record names (it never asks the image tag), and checks again right before
  `deploy.sh`. A dev run that dies halfway leaves `built`, which prod refuses; the next dev run of that release moves it
  on. `oracle-dev`/`oracle-prod` are set by the same script, before the release moves. The cleanup asks the script
  which versions may go and never deletes what either pointer wraps, nor the image or record of a `dev-approved`
  release; an unreadable pointer or record stops it before anything is deleted.
- **Limits:** the registry has no compare-and-set. Moves of one environment are serialised by the workflow's
  concurrency group and the read-back catches an overtaken write, but a dev attempt started while a prod deploy is
  running can still leave prod on a release that dev has just withdrawn (prod's own move to `promoted` then fails, so
  it is seen). Anyone who can run a workflow with `packages: write` (any branch of this repository) could still write a
  record by hand, as they could write `-devok` before.
- **Proven by:** `tests/test_release_promotion.py` (every move, every refused move, a copied or odd record, a lost
  write, the key from git, the cleanup plan); the record moves were also run against a local `registry:2`. Only a real
  CI run proves `docker build` and `push` of the record on the VM runner and reading it on GitHub's runners.

### 13. VM deploy, `deploy.sh` (backend, high)

- **State:** `runtime.env` and `runtime.env.previous`, `pg/migrated`, `Caddyfile.prev`, `sites/<env>.caddy(.prev)`, the
  per-environment `CF` switch, `SECRETS_FOR` in `app.env`, `PREVIOUS_IMAGE`.
- **What is wrong (verified unless noted):** `pg/migrated` is touched before the new API is proven, so a rollback on
  the first PostgreSQL switch runs the old API on SQLite while the marker says migrated, and writes made in between are
  lost; the `.prev` site blocks are deleted before the public check, so a site-block failure can't be rolled back;
  rollback restores the old image and `runtime.env` but keeps the new settings file; the CF setting lives in three
  places (deploy.sh, Cloudflare proxying, the VM firewall); a missing `DEV_API_KEY` is detected only after the open site
  block is applied; dev and prod deploys can write the shared Caddy files at once (unverified).
- **Fix:** each release in its own directory, switched with an atomic symlink; rollback restores image, environment,
  site block and marker together; the marker is written only after the public check passes; `DEV_API_KEY` is checked
  in preflight before any change; one deploy lock (`flock`) across dev and prod.

### 14. Startup config gates (backend, high), done

- **What was wrong (verified):** the guard ran only when `CITELY_REQUIRE_ENV=1`, so losing that line turned every check
  off; `LOGIN_EMAIL_CODE` defaulted to off and was not required, so prod could silently lose its second factor; without
  `REDIS_STATE_URL` the sign-in locks fell back to one process's memory, reset on every restart.
- **Fix (done, `ada4a57`):** `CITELY_ENV` is required and is the only switch: dev and prod get every check, `local`
  (laptop, tests, the CI image check) gets none and must say so, a missing or unknown name stops the start; a deployed
  `app.env` (`SECRETS_FOR`) can't run as local; dev and prod must have `LOGIN_EMAIL_CODE=on`, `REDIS_STATE_URL` on
  Redis and `ACCESS_MODE` review or open. Both running environments already met these rules when checked on the VM.

### 15. Admin console environment state (frontend, medium), fixed, local

- **State:** per environment `checking`, `signin`, `ready`, `notadmin`, `unavailable`, `error` (with its message);
  sessionStorage `citely.admin.<env>.ok` (now derived from the state), `.signedin`, `.token`; `localStorage`
  `citely.admin.<env>.email`; the URL hash; the module store in `lib/admin.ts`.
- **What was wrong (verified):** a 401 inside a section left the console in `ready`, and Retry repeated the 401;
  sign-out with an expired cookie had to be treated as signed out; one `rowBusy` string covered every row, so two
  approvals at once re-enabled each other's buttons; "Load more" in Activity could write the old filter's events over
  the new view and had no error handling; the Limits form could be overwritten by a refetch while it was being edited.
- **Fix (fixed, local, branch `fix/sm-15-admin-console`):** `lib/admin-console.mjs` declares the states, the only
  allowed moves and one transition function (`envTransition`); the console keeps one entry per environment and changes
  it only through `dispatch`, and `.ok` follows the state. Every end of a session (any 401 from any admin call, or
  signing out, including a 401 from logout) goes through `signOutOf`, which tells the console, so that environment moves
  to `signin`; `signin` accepts only a new check, so a late success can't bring the console back. A session epoch per
  environment (`lib/admin-session.mjs`) means a late 401 from before a new sign-in can't sign the admin out again. Row
  actions (Pending review, Demo requests) are busy per row and refuse a second click. Activity's "Load more" belongs to
  its filter: changing the filter aborts it (`AbortController`), a stale answer is dropped, a failure is shown with the
  button left to retry. The Limits form rebases on each refetch (`rebaseForm`): edited fields stay, untouched ones
  follow the server.
- **Tests:** `tests/admin-console.test.mjs` (every allowed and refused move, failure mapping, the form rebase, epochs);
  browser tests in `tests/browser/admin.spec.ts` and `tests/browser/admin-switch.spec.ts` for each of the five bugs.

### 16. Document viewers (frontend, low), fixed, local

- **State:** per document `originalInfo`, `viewerLoads`, `viewerRoots` (at most 3), `viewerFailed`, `viewerKinds`,
  `viewerPage`, `viewerRevealed`, guarded by `deskEpoch`.
- **Was:** a transient download failure pinned the document to the text view until reload (verified); a render that
  never settled left the viewer loading forever; eviction was by insertion order, not least recently used.
- **Now:** a failure is a visible state: the text view shows "The original could not be displayed" with *Try the
  original again* (clears the failure and renders again); opening is bounded by `VIEWER_TIMEOUT_MS` (60 s), after which
  it ends as that same failure, and a result arriving after the time ran out is destroyed, never shown; opening an
  already rendered original makes it the newest, so the least recently used is the one dropped past three.
- **Tests:** `tests/browser/viewer-docx.spec.ts` (a failed download then a retry; a download that never finishes, with
  a fake clock, then a retry).

### 17. Cookie consent and the analytics beacon (frontend, medium) — Fixed, local

- **State:** `localStorage` `citely.consent` (`{v:1, analytics, at}`), the events `citely:consent-open` and
  `citely:consent-changed`, and whether the beacon script is in the page.
- **What was wrong (verified):** the private-page gate was checked only when the beacon loaded. Run against the real
  Cloudflare script (`beacon.min.js` 2026.10.1, served locally in a browser test), signing in from a counted `/signin/`
  page sent `location: /dev/home/` (approved account) or `/dev/review/` (pending account), each with `referrer:
  /dev/signin/`, on the in-app move and again when the page was hidden. That script version strips the query string
  (so the `?email=` of `/signin/?mode=signup&email=…` was not sent), but nothing on our side guaranteed it, and
  `/signin` was counted with any query. A choice changed in another tab did not reach open tabs.
- **What was done:**
  - `lib/consent.mjs` is the one owner of the choice: declared states (`unset`, `essential`, `analytics`), one move
    (`saveConsent`, which also tells this tab), and `onConsentChange`, which hears a move from this tab or, through the
    `storage` event, from any other (same pattern as the sign-out sync in `services/api.ts`).
  - `lib/beacon.mjs` is the one place that loads the script; whether it runs is derived each time from (consent,
    address) and never stored. The script cannot be unloaded and reports every address its page shows, so the rule is
    about the page: it loads only into a page that has only ever shown counted addresses (back would show the others
    to it); while it is in the page, a `pushState`/`replaceState` to an uncounted address becomes a full page load,
    checked before the script's own wrapper sees it (re-wrapped after the script runs), and the new page starts
    without it; when the choice stops being `analytics`, here or in another tab, the page is loaded afresh without it.
    A full page load was chosen over filtering the script's reports because the script sends with `sendBeacon` and a
    `Blob` body that cannot be read synchronously, and its last report on page hide reads whatever address is current.
  - `lib/analytics-pages.mjs`: an address with a query string counts only when every parameter is declared with a
    harmless value (`mode=signin|signup`, `category=<letters>`); anything else (an email, a code, a token, a tracking
    tag) makes it uncounted.
  - The cookie notice closes in every open tab once one tab answers.
  - Tests: unit (`tests/beacon.test.mjs`, `tests/consent.test.mjs`, `tests/analytics-pages.test.mjs`) and browser
    (`tests/browser/analytics.spec.ts`, with a stand-in for the script that reports like the real one and keeps the
    query). The CI test build now carries a made-up site token so the loader runs as in prod.
- **Still open:** withdrawing consent reloads the page, and the script sends one last report of the current (public)
  address as that page unloads; nothing on our side can stop a loaded script doing that. A loaded script can also see
  where a full page load is going (the Navigation API's `navigate` event); the current version does not send it.
  Only `pushState`/`replaceState` are guarded, which is how Next.js moves; nothing in the app uses
  `navigation.navigate()`.

### 18. Dev-key unlock (both: frontend and Caddy, low), fixed, local

- **State:** `localStorage` `citely.devkey`, captured from `#unlock=<key>`; Caddy refuses a wrong or missing
  `X-Dev-Key` with a 403 except `/health`, `/ready` and OPTIONS (the API's `DevKeyGate` is a second layer).
- **Was (verified):** a locked or wrong-key browser saw a generic `HTTP 403` (or a network error, since the lock's
  answer carried no CORS headers), and the reachability check said the server was up.
- **Now:** both locks add `X-Citely-Lock: dev`; Caddy's answer also names the caller's origin, allows credentials
  (the page's calls carry the cookie, and without that the browser hands over nothing) and exposes the header, with
  fixed words and no data; the API exposes the header through its CORS list. The frontend turns it into "This browser
  is not unlocked for the dev environment. Open the unlock link you were given, then try again." before any account or
  sign-out handling (it says nothing about the account). The config was validated with the real Caddy image.
- **Tests:** `tests/test_dev_api_lock.py`, `tests/test_dev_key_gate.py`, `tests/browser/dev-key.spec.ts`.

### 19. Demo request (both, low), fixed, local

- **State:** `localStorage` `citely.demoRequest` (`{id, token, email, at}`); server `demo_requests.status`.
- **Was (verified):** declined was a dead end in that browser forever; approved cleared the ticket only if the person
  clicked "Create your account"; the page's views were several booleans.
- **Now:** the page is one declared machine (`lib/demo-flow.mjs`: `form`, `sent`, `tracking` with the status, and a
  reducer with every move; `sent` is a success that came without ids, so nothing is stored). The status route also
  returns `decided_at`. After a decline the page says when a new request can be sent (7 days after the decision) and
  then offers *Send a new request*. A ticket expires after 30 days (an older one without a time starts its clock when
  first read), and leaves on a 404, on "Create your account", or on a new request. **Decision (agreed):** the 7 days are
  advice shown to the person ("Please wait seven days before requesting again"), not a server rule: a rule keyed to
  the address would let anyone type another person's address and learn whether it was declined. If a strict wait is
  wanted later it belongs to a verified requester. The server answers every request the same way and a repeat of a
  pending request from the same inbox does not tell the admin again (`demo_requests.notified_at`: set when the notice
  was accepted for sending, so a notice that failed is sent by the next try); the admin list shows a pending inbox once.
  Abuse controls stay: 3 requests an hour per address, review by an admin.
- **Tests:** `tests/demo-flow.test.mjs` (every move, every refused move, the ticket's age and storage failures),
  `tests/test_demo_access.py` (`decided_at`), `tests/browser/demo-access.spec.ts`.

### 20. Optimistic revisions (backend, low), fixed, local

- **State:** `user_state.revision`, `notes.current_revision`, and now `users.revision_floor`.
- **Was (verified):** the guards were correct, but delete and re-create restarted the revision at 1, so a stale tab
  holding revision 1 could overwrite the new row (an ABA case).
- **Now:** deleting a workspace key or a note raises the owner's `revision_floor` to the revision it had, in the same
  transaction as the delete; a new key or note starts at `floor + 1`. A revision number of one owner is never reused,
  one column for all of that owner's keys and notes (bounded: no row per deleted item). The frontend only echoes the
  number the server gives, so it needed no change; a stale save gets the existing 409 and the existing merge.
- **Tests:** `tests/test_revisions_never_return.py`; the old test that pinned the restart at 1 now pins the opposite.

### 21. Presence and warmup (both, low), fixed, local (formalised)

- **State:** a per-tab presence machine (`active`, `idle`, `hidden`, `closed`, `signed_out`, guarded by `seq`); the
  warm-up; the readiness answer.
- **Now:** presence has a `MOVES` table (a live tab may report any state; `signed_out` is final) and one move function
  `_move` that `signal`, `sign_out` and `end` all use (before, three places wrote the state). The warm-up was two
  booleans (`warm`, `warming`) and is now `Warmup` (`APP/ops/warmup.py`: `cold`, `warming`, `warm`; `begin` and
  `finish` under one lock; a failed load goes back to `cold`). Readiness is derived on every read by `readiness_of`
  and never stored, and its three values are declared. On the frontend the states a tab may report are declared and
  frozen (`PRESENCE_STATES`) and `signal` refuses any other. Memory only, on purpose: a restart loses the loaded
  models and the open tabs report again within a minute.
- **Tests:** `tests/test_small_machines.py` (every warm-up move and refusal, 16 callers at once, the route, the
  presence table and move, readiness), `tests/presence.test.mjs`.

## Smaller notes found on the way

- sessionStorage `citely.pending-profile` is read (`studio-api.ts`) and nothing writes it.
- The non-unique index `idx_users_email_canonical` is redundant now that the unique one exists.
- Alias schemes other than `+tag` and Gmail dots are not treated as the same inbox; no concrete case yet.
