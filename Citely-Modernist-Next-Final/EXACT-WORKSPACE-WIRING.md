# Exact Modernist workspace wiring

`public/studio.html`, `public/citely.css`, and `public/citely.js` retain the approved studio. This directory is now the direct dev build target. The reduced `components/Workspace.tsx` remains an excluded historical example, not an application route.

The existing real authentication/client integration has been carried forward here. `studio-api.ts` bundles it for the static studio. Annotation and note writes use the dedicated backend endpoints introduced in `06f1124`, not the legacy browser demo or generic workspace records. View preferences remain separate owner-scoped state.

Range rendering lives in `lib/ranges.mjs`. It paints the unmodified page string through DOM text nodes, rejects invalid/missing/stale ranges, and preserves merged backend identities. See `README.md` for commands and `../TODO.md` for task progress.

No changes were made to the approved base CSS, layout, logo or dark palette. `public/annotations.css` uses the existing blue/yellow reader colors for exact inline states and adds the requested small history/conflict UI.
