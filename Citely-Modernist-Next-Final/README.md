# Citely finalized frontend

This directory is the authoritative frontend source and the direct build target for the `develop` Pages preview. The earlier `frontend/` integration copy is retained for the production branch; it is not the dev implementation target.

The approved landing/authentication components, studio markup, themes and five stylesheet files remain the source of truth. Branding uses the approved Source Point assets in `public/branding/`: Evidence accent on light surfaces, Night on dark/red surfaces, and App tile for app icons. Keep their geometry, outlined typography and colours unchanged; do not restore the former page-and-badge logo. The three-panel studio is `public/studio.html`, with its source renderer in `public/citely.js`. `public/annotations.css` adds only precise inline highlight states and the small note-history/conflict controls.

## Development and build

```sh
npm ci
BASE_PATH='' NEXT_PUBLIC_API_BASE_URL=http://localhost:8000 npm run dev
npm run typecheck
npm test
BASE_PATH=/private-rag-core/dev NEXT_PUBLIC_API_BASE_URL=http://127.0.0.1:8000 npm run build
npx playwright install chromium
npm run test:browser
```

`npm run build` bundles `studio-api.ts` into generated `public/studio-api.js`, then exports Next to `out/`. Do not edit either generated file. The Pages workflow supplies dev API/OAuth settings and `/private-rag-core/dev` as the base path.

## Citation and notes integration

- `lib/ranges.mjs` validates offsets and extraction versions, partitions overlapping ranges, paints exact DOM text nodes, and converts same-page DOM selections into offsets.
- `studio-api.ts` centralizes authenticated requests through the existing `services/api.ts` client. Page text comes directly from `/documents/{id}/pages`; it is never rebuilt from chunks.
- Citations retain backend IDs and merged ranges. Missing or stale ranges never become paragraph/page highlights.
- Shared annotations use `/conversations/{workspace-id}:{desk-id}/annotations`. Both manual highlights and kept citations retain document, page, range, quote, extraction version and conversation identity.
- Notes use `/conversations/{workspace-id}:{desk-id}/notes`, optimistic `expected_revision`, history, and restore routes. Chat state no longer saves notes. A legacy workspace note is retained as an unsaved draft until explicitly saved to the revisioned API.
- Existing legacy paragraph highlights are not guessed into new offsets. They are not applied to exact pages; original legacy state is not deleted.
- Organizations and sharing have not been expanded.

See [the task tracker](../TODO.md), [the verification report](../docs/CITELY-PRECISE-CITATIONS.md), and [the original visual handoff](DESIGN-AND-INTEGRATION.md). Historical handoff documents describe the package before backend integration; current behavior and build instructions are documented here.

## Source Point branding

`components/Brand.tsx` and the workspace `logo()` render the same approved, unmodified SVG assets. `public/branding.css` selects the wordmark for the actual surface before hydration (the red authentication panel always uses Night). Decorative images have empty alternative text; the wrapper/link provides the accessible name. Paths use the configured base path, or document-relative URLs in static studio markup.

Regeneration commands (after `npm ci`):

- `node scripts/generate-brand-icons.mjs` renders PNGs from the approved App tile, including the Apple icon and manifest icons.
- `node scripts/build-og-image.mjs` retains the social card composition and replaces its logo.
- `PREVIEW_URL=http://127.0.0.1:4175/dev/ node scripts/capture-product-screenshots.mjs` captures the real app with fictional sample data.
- `node scripts/build-demo-poster.mjs` regenerates the existing title-card composition.
- `node scripts/build-brand-demo.mjs` requires `ffmpeg`; rebuilds the 45-second film from those captures, preserving the existing narration/music and caption timing. It does not alter old video frames.

`tests/browser/branding.spec.ts` verifies light/dark and editorial variants, pre-hydration visibility, base-path asset URLs, mobile layout, workspace theme switching and assistant marks. No deployment workflow changes are required: merge branding into `develop` only; the existing Pages workflow continues to build production from `main`.
