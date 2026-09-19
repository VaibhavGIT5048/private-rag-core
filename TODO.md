# Precise citations, annotations, and notes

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
