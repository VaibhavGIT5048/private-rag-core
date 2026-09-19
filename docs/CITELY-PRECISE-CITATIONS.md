# Precise citations and revisioned notes

Authoritative frontend: `Citely-Modernist-Next-Final/`. The dev deployment builds this directory directly. The approved workspace, chat, logo, base styles, and theme remain intact; `public/annotations.css` adds inline range and history/conflict presentation.

Preview: https://vaibhavgit5048.github.io/private-rag-core/dev/

## Behavior

- Citation marks use exact integer `page_char_start` / `page_char_end` bounds against the original page text, with matching extraction versions. Only the selected citation is active; independent citations remain separate. Missing, invalid, or stale locations never trigger paragraph/page fallback and display “Precise passage location unavailable.”
- Citation navigation opens the cited document and page and scrolls its exact range into view. Backend merged citation identities are retained.
- Manual selections across adjacent inline nodes are converted to page-relative offsets. Cross-page selections are rejected. Annotation payloads include quote, page, range, extraction version, document, workspace, and conversation identity.
- Keep citations, manual highlights, and deletes use the persisted annotation API. Reload restores saved annotations and does not resurrect deleted ones.
- Working notes use revisioned GET/PUT APIs. A 409 preserves the local draft and offers explicit comparison, copy, reload, or retry against the fetched revision. History previews old revisions; restore appends a new revision. Restoring over a dirty draft requires explicit confirmation.
- Old documents without exact extraction metadata remain readable and navigable but cannot receive guessed precise highlights. Existing legacy notes can be saved as an explicit revision; old paragraph annotations are not converted into invented offsets.
- Organizations and sharing were not extended.

## Verification

| Check | Result |
| --- | --- |
| `npm --prefix Citely-Modernist-Next-Final test` | 18 passed |
| `npm --prefix Citely-Modernist-Next-Final run typecheck` | Passed |
| Production static export with `/private-rag-core/dev` base path | Passed |
| `npm --prefix Citely-Modernist-Next-Final run test:browser` | 18 passed |
| `.venv/bin/python -m unittest discover -s tests -v` | 125 passed |
| `.venv/bin/python Citely-Modernist-Next-Final/tests/verify_persistence.py` | Real FastAPI + isolated SQLite: annotation create/reload/delete, notes reload, stale 409, restore revision 3 passed |
| Fresh real-ingest `/query`, `top_k=10` | 200; two merged citations with exact ranges 0–327 and 328–528 |

Browser tests cover independent ranges, invalid/missing/stale offsets, document/page navigation, inline-node selection, cross-page rejection, reload persistence, deletion persistence, 409 preservation and deliberate resolution, note history/restore, load/mutation failures, light/dark themes, and exact DOM text preservation including CRLF and literal markup. API responses are intercepted for deterministic browser tests; the separate persistence script exercises actual routes and SQLite. Real-ingest verification used the existing local `Citely-Test-Report.docx` and did not write to its saved chat history. A sanitized page/citation fixture is included for repeatable rendering checks.

Evidence: [light theme](citely-precise-screenshots/precise-light.png), [dark theme](citely-precise-screenshots/precise-dark.png), [real-ingest ranges](citely-precise-screenshots/real-ingest-precise.png).

## Preview walkthrough

Sign in, open a document processed with precise extraction metadata, and ask a question with two cited passages. Click each citation and check that only its exact text range is blue and its citation button is active. Keep the citations, select another passage using Highlighter, and save a working note. Reload; the annotations and note should remain. Delete a highlight and reload again. Use History beside Working notes to preview and restore a previous revision. To check a conflict, edit the same note in two tabs, save in the first, then save the stale draft in the second; the comparison dialog must preserve that draft.

## Changed areas

- `Citely-Modernist-Next-Final/public/citely.js`, `annotations.css`, `studio.html`: finalized shell integration and interactions.
- `Citely-Modernist-Next-Final/lib/ranges.mjs`: exact range validation, segmentation, DOM painting, selection conversion.
- `Citely-Modernist-Next-Final/studio-api.ts`, `services/api.ts`, `types/api.ts`: authenticated annotation and revisioned notes contracts.
- Finalized app routes/components/config/build scripts and package lock: existing working auth/API wiring, direct static export, test tooling.
- `Citely-Modernist-Next-Final/tests/`: unit/browser coverage, real-ingest fixture, actual API persistence check.
- `.github/workflows/ci.yml`, `.github/workflows/deploy-frontend.yml`, `.dockerignore`: validate/build the authoritative dev source and exclude generated frontend artifacts from Docker context.
- `TODO.md` and this report: progress and verification evidence.

Backend source code is unchanged. Pre-existing deletions in the older export are excluded from this change.
