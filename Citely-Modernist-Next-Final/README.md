# Citely finalized frontend

This directory is the authoritative frontend source and the direct build target for the `develop` Pages preview. The earlier `frontend/` integration copy is retained for the production branch; it is not the dev implementation target.

The approved landing/authentication components, studio markup, logo, themes and five stylesheet files remain the source of truth. The three-panel studio is `public/studio.html`, with its source renderer in `public/citely.js`. `public/annotations.css` adds only precise inline highlight states and the small note-history/conflict controls.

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
