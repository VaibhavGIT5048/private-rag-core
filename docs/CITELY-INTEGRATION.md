# Citely frontend integration

This report records the initial integration in `7acdbfa`. Dev now builds directly from `Citely-Modernist-Next-Final/`; notes and annotations now use their dedicated APIs. See [the current citation/notes report](CITELY-PRECISE-CITATIONS.md) for updated implementation and test results. The route map and backend capability limitations below still apply.

The deployed frontend now uses `Citely-Modernist-Next-Final` as its visual source. All five supplied stylesheet files plus `public/citely.css` are byte-identical to that package. The static three-panel studio is the authenticated workspace; the reduced React workbench is not routed into the application.

The supplied compiled authentication reference still renders a generic header. The integration follows the explicit requirement and the supplied source components: landing/authentication have their own headers, with no connection indicator or authenticated navigation.

## Changed files

- `frontend/app/*`: approved landing, authentication and privacy routes; home/workbench redirects; theme bootstrap and supplied favicon.
- `frontend/src/components/{Auth,Editorial,Landing,Marketing,Shell}.tsx`: supplied components, connected authentication, consent, and deployment-relative links.
- `frontend/src/lib/{adapter,config}.ts`: authentication adapter and existing approved privacy policy.
- `frontend/src/services/api.ts`, `frontend/src/types/api.ts`: reuse the API client for state and multi-document queries/citations.
- `frontend/src/studio-api.ts`, `frontend/scripts/build-studio.mjs`: bundle the existing authenticated services for the static studio using the same environment as Next.
- `frontend/public/{studio.html,citely.js,citely.css,favicon.svg,citely-captions.vtt}` and `frontend/styles/*`: approved assets; production studio data operations replace browser demo storage.
- `frontend/{package.json,package-lock.json,next.config.mjs,postcss.config.mjs,.gitignore}`: supplied frontend dependencies and static-export build wiring.
- `APP/{main.py,schemas.py,rag/service.py}`: retain the pending PUT CORS fix and multi-document retrieval/citation changes.
- `tests/test_password_reset.py`: provide an isolated test signing key, fixing the existing CI/deployment failure in environments without a developer `.env`.
- `tests/test_citely_integration.py`, `frontend/tests/integration.cjs`: owner isolation, revision conflicts, folder retrieval and browser regression coverage.
- `docs/citely-screenshots/*`: desktop/mobile captures and supplied reference captures.

The supplied source directory and pre-existing deletions of `Citely-Modernist-Next updated` are not included in the deployment commit.

## Routes

All paths below are relative to `/private-rag-core/dev` on GitHub Pages.

| Route | Screen |
| --- | --- |
| `/` | Approved landing |
| `/signin/?mode=signin` | Login |
| `/signin/?mode=signup` | Sign-up |
| `/verify-email/?email=…` | Verification code |
| `/forgot-password/` | Request password reset |
| `/reset-password/?email=…&token=…` | Set new password |
| `/auth/callback/` | GitHub/Google callback |
| `/home/` | Authentication/consent gate, then studio |
| `/workbench/?document_id=…` | Legacy route into studio |
| `/studio.html` | File/folder browser, Overview and Team |
| `/studio.html?desk=<document-id>&space=<workspace-id>` | Document chat |
| `/studio.html?desk=<folder-id>&space=<workspace-id>` | Folder chat |
| `/privacy/` | Existing privacy policy in supplied layout |

The reference IDs `annual`, `finance`, and `org` are examples, not seeded production data. Production links use real document and saved folder/workspace IDs. Unknown desk IDs return to the library.

## Connected services

- Existing email/password, verification/resend, reset, GitHub and Google auth endpoints. OAuth callbacks require an exact stored state match.
- Existing JWT/session storage and 401 handling; desktop/mobile sign-out.
- Existing privacy policy acceptance endpoint, with real policy content replacing the package placeholder.
- Full name saved in the owner-scoped `profile` state record after verification.
- `/documents` reconciles backend-owned documents with saved workspace/folder organization.
- `/state/{key}` persists organizations, workspaces, folders, names, moves, conversations, notes, annotations and view settings. Revision checks reject stale writes.
- `/ingest/async` and `/ingest/jobs/{id}` process actual file contents, show queued/processing/ready/error status, and support retry while the selected file remains available.
- `/query` retrieves across the selected document or all ready folder documents (up to 25). Returned document IDs identify each citation even when filenames repeat.
- `/documents/{id}/history` restores existing single-document conversations; studio conversations persist in workspace state.
- `/documents/{id}/pages` supplies actual extracted text, with page selection, zoom, orientation, citation focus, text highlighting and saved citations.
- Search, selection, list/grid view, workspace switching, renaming, folder creation/moves, JSON workspace copy/import and Markdown/JSON export use the supplied controls. Copies retain backend source identities and share source annotations.
- One persisted theme preference across React and static pages, system preference only before a user selection, applied before paint.

The pane-tab event handler is restricted to its buttons. The supplied selector also matched the entire pane container, which rebuilt the form on every click and canceled Send.

## Backend capabilities still absent

- **Original PDF bytes and PDF rendering:** ingestion retains extracted/indexed text, not downloadable originals. The viewer displays extracted page text within the approved layout. An authenticated original-file storage/download endpoint is required for actual PDF rendering.
- **Streaming:** `/query` returns a complete JSON response; no SSE/WebSocket/token-stream endpoint exists.
- **Shared access and collaboration:** no member authorization, invitations, shared links, or shared organization permissions exist. Organization/workspace records are private organizational metadata owned by the signed-in user. Share/Collaborate controls remain and explain the limitation; exports work. No simulated invitations or public links are presented as real.
- Upload jobs are polled in the current page. A refresh recovers completed documents from `/documents`; resuming an in-flight job across reloads is not implemented.

Live account login, delivery of verification/reset emails, provider authorization, and paid retrieval/generation require an authorized account and were not exercised with user credentials. Browser tests intercept API responses; production builds contain no fixture catalog, preset chat answers, or demo browser persistence.

## Validation and preview

- Production static export: passed with `BASE_PATH=/private-rag-core/dev` and dev API/OAuth settings.
- TypeScript: `npm --prefix frontend run typecheck` passed.
- Backend: 102 unittest checks passed, including folder source identity, account isolation and stale revision rejection.
- Browser regression: passed with zero page errors. `frontend/tests/integration.cjs` runs desktop (1440px) and mobile (390px) route/layout and API-contract checks. Screenshots use explicitly controlled test account/documents, not a real user's data.
- CSS comparison: supplied styles and studio CSS are unchanged. Reference screenshots are included for visual review.

Local preview:

```sh
cd frontend
npm ci
BASE_PATH='' NEXT_PUBLIC_API_BASE_URL=http://localhost:8000 npm run dev
```

For a deployment-shaped export, use `BASE_PATH=/private-rag-core/dev npm run build` and serve `frontend/out` mounted under that prefix. Build the backend from the same commit to include folder query support and PUT CORS.

Browser test reproduction (Playwright and its Chromium installed separately):

```sh
PLAYWRIGHT_MODULE=/path/to/playwright \
PREVIEW_URL=http://127.0.0.1:4173/private-rag-core/dev \
node frontend/tests/integration.cjs
```

## Screenshots

| Screen | Desktop | Mobile |
| --- | --- | --- |
| Landing | [1440px](citely-screenshots/landing-1440.png) | [390px](citely-screenshots/landing-390.png) |
| Login | [1440px](citely-screenshots/login-1440.png) | [390px](citely-screenshots/login-390.png) |
| Sign-up | [1440px](citely-screenshots/signup-1440.png) | [390px](citely-screenshots/signup-390.png) |
| Workspace | [1440px](citely-screenshots/workspace-1440.png) | [390px](citely-screenshots/workspace-390.png) |
| Document chat | [1440px](citely-screenshots/document-chat-1440.png) | [390px](citely-screenshots/document-chat-390.png) |
| Folder chat | [1440px](citely-screenshots/folder-chat-1440.png) | [390px](citely-screenshots/folder-chat-390.png) |

[Light-mode login](citely-screenshots/login-light.png). `reference-*.png` files capture the supplied compiled package.
