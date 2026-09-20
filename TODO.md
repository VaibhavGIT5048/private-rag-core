# Precise citations, annotations, and notes

## SEO / AEO / GEO foundation — local review only

- [x] Add product screenshots to How it works, Document chat, Source citations and About, using fictional sample data and theme-matched images with full-size links.

- [x] Unify homepage, privacy and four information-page headers; remove their connection indicator, share the SVG theme button and add accessible top-level Learn navigation.
- [x] Verify header/theme/menu behavior on all six pages at 1440, 768, 390 and 320px; pass 25 browser tests and retain footer links.

- [x] Create `feat/citely-seo-aeo-geo-foundation` from `develop`; audit production without changing it.
- [x] Add normalized deployment configuration, metadata, static robots/sitemap, JSON-LD and a reproducible static PNG.
- [x] Add four public content pages, shared FAQ, beta eyebrow and footer links; preserve workspace behavior.
- [x] Keep privacy noindex and outside the sitemap because policy approval is unconfirmed; omit lastmod.
- [x] Build four fresh artifacts: explicit production/dev and missing-variable production/dev.
- [x] Pass backend, frontend, browser, artifact and no-JavaScript checks; capture both themes at three widths.
- [x] Run local Lighthouse and attempt external code-input validators; record results and limitations in the report.
- [x] Prepare analytics documentation and an unapplied deployment patch; inventory the full promotion scope.
- [ ] Owner release review: complete develop-to-main diff, policy approval, video publication evidence, analytics decisions and any deferred validation.
- [ ] Push / merge / deploy / DNS / indexing — intentionally not authorized for this task.

Report: [SEO implementation report](docs/seo-implementation-report.md).

## Supported-answer validation follow-up

- [x] Reproduce all four false refusals after generation; identify exact triggering rules.
- [x] Separate public technical names from protected output; scope absence checks to document-wide claims.
- [x] Check selected quotations and add one bounded evidence-repair attempt with sanitized reason logging.
- [x] Add final API/history regression cases for supported negatives, technical facts and protected output.
- [x] Retest all 12 synopsis questions through Azure: nine generated answers, one verified-excerpt answer, two correct limitations.
- [x] Pass 175 backend tests and all 19 exact citation clicks in the deployed reader using actual diagnostic responses.
- [x] Commit, push and verify the authorized dev deployment: backend `81fbd5b`, healthy revision `rag-api-staging--0000030`; CI and Pages passed at `9674cbb`.
- [x] Stabilize the browser retry test by waiting for the actual failed request; 20 consecutive runs passed.

Details: [supported-answer validation](docs/CITELY-ANSWER-VALIDATION.md).

## Product reliability investigation — 2026-09-20

- [x] Inventory user work; preserve 117 pending export deletions and untracked `.next/`.
- [x] Confirm active source and live assets, dev API, CORS, branch/deployment versions.
- [x] Create isolated `fix/citely-product-reliability` worktree from current `origin/develop`.
- [x] Reproduce citation/persistence defects and deployed upload DOM replacement independently; original live denial remains unreproduced.
- [x] Trace actual synopsis, compare current/neutral weighting, and run user-approved Azure generation (8 final comparisons).
- [x] Fix demonstrated retrieval/citation defects and unrelated-topic answer generation; add regression coverage.
- [x] Fix manual selection/version/persistence defects and test against actual API storage.
- [x] Update upload status incrementally with cancellable polling and regression coverage.
- [x] Pass 158 backend, 24 frontend unit, 26 browser checks, typecheck and production build; capture screenshots.
- [x] Complete deletion/cleanup inventory; preserve unrelated work; make focused code commits.
- [x] Push authorized develop update; CI, Pages and Azure staging succeeded. Live frontend tests passed and healthy revision `rag-api-staging--0000029` serves the new API schema.

Investigation and limitations: [reliability report](docs/CITELY-RELIABILITY-REPORT.md).
Cleanup proposal: [118-entry audit](docs/CITELY-CLEANUP-AUDIT.md). No cleanup performed.
Concurrent update: separate commit `df21a28` accepted the old export deletions while this investigation ran. Its changes were preserved by a normal merge; the original checkout is now clean at that commit.

Current investigation source: `c9c4147` (develop), tree-identical to `01072e4` (main).
Live dev JS hash matches that source. Staging backend: `85a2497`, revision `rag-api-staging--0000028`.
Historical checklist below is retained as recorded; its test counts and pending deployment status are not the current status.

Authoritative source: `Citely-Modernist-Next-Final/`. Backend baseline: `06f1124` on `develop`.

## Task 1 — Citation renderer and persisted annotations
- [x] Confirm finalized directory, read integration docs, update develop, verify backend commit.
- [x] Inspect exact citation/page/annotation/notes API contracts.
- [x] Build directly from finalized source; retain existing auth/API wiring and approved design. Dev deployment workflow now targets this directory.
- [x] Render exact page-text ranges; validate offsets/version; no paragraph/page fallback.
- [x] Stable citation identities, independent ranges, correct document/page focus and scrolling.
- [x] Convert same-page DOM selections to exact offsets; reject cross-page selections.
- [x] Persist/load/delete shared annotations; deduplicate Keep citations; handle failures and stale extraction versions.

## Task 2 — Revisioned notes and verification
- [x] Load/save revisioned notes; preserve dirty text and accurate save status.
- [x] Handle 409 with explicit compare/copy/reload/save-new-revision actions.
- [x] Add note history, preview, and confirmed restore using existing modal styles.
- [x] Add frontend unit and browser tests for range rendering, selection, persistence, conflicts, restore, themes.
- [x] Verify existing real-ingest document: fresh `/query` with `top_k=10` returned two ranges, 0–327 and 328–528.
- [x] Pass production build and all 125 backend tests.
- [ ] Capture evidence, commit, push develop, and verify deployed preview.

Organizations and sharing are out of scope. Existing unrelated deletions are preserved.

Current status: production build, 18 unit checks, 18 browser checks, 125 backend tests, and real API persistence checks passed. Real-ingest top_k=10 verified. Deployment pending.
