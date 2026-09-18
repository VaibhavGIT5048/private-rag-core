# Integrate this frontend; preserve its design

Use this Citely-Modernist-Next folder as the frontend source, not as inspiration. It is already React/Next.js App Router/TypeScript. Do not recreate its pages, replace the logo, restyle with default component-library cards, or reinterpret the Modernist layout.

For the authenticated Home/file manager and chat workspace, the exact approved
design is `public/studio.html` + `public/citely.css` + `public/citely.js` +
`public/demo-storage.js`. Read `EXACT-WORKSPACE-WIRING.md`. Preserve that
three-pane workspace and full file manager. Do not use the reduced
`components/Workspace.tsx` layout as the production UI; it is only a typed API
boundary example.

1. Read DESIGN-AND-INTEGRATION.md and the supplied requirements. Inspect the existing repository's auth hooks, API services, document ingestion, query/citation shape and privacy policy.
2. Merge the provided routes, components, public video/poster/captions/favicon, and styles. Preserve JSX ordering, classes, original SVG provider icons and animation keyframes. Keep one Shell in the root layout; do not add a second header or theme switch.
3. Implement lib/adapter.ts using the existing backend. Wire session checks, credentials, Google/GitHub redirects and callback, OTP/resend, reset, privacy version acceptance, document listing/deletion, conversation history, ask and upload. Remove the IntegrationRequired stubs only as each real method is connected. Do not simulate success.
4. Reuse the existing ingest business implementation and actual advanced-parameter semantics; adapt the styled ingest view to its props. Replace the small retrieval sequence with the existing diagram if required. These two existing source implementations were not available to the converter.
5. Fill lib/config.ts with the real repository URL, license text, current approved privacy version, effective date and policy, and actual accepted file types. Validate policy acceptance on the server. Do not ship placeholder policy.
6. Keep `/signin` as one route with Sign up/Log in state. Signup -> verify email; login/verification/callback -> Home; reset -> Sign in. All transitions in the same tab except the policy link. Enforce access again on the backend.
7. Normalize retrieved source data and citation syntax in the adapter. Keep the source cards, focused citation state, Markdown safety and scroll position behavior. If using streaming, feed incremental turn state without changing the view composition.
8. Keep Modernist only. Theme is html[data-theme=light|dark], manually switched, saved under citely-modernist-mode. Do not add OS color-mode switching. Preserve the warm palettes and the intentionally paper-colored document illustration. Keep reduced-motion behavior.
9. Keep the approved workspace features shown by the exact source: organizations
   and workspaces, folders, multi-select, workspace copying/export, folder chat,
   document preview, notes, saved highlights, collaboration, sharing, and
   responsive Chat/Document/Notes panes. Connect each control to the matching
   backend capability as that capability becomes available.
10. Preserve the Next 15 static export. Run npm ci, npm run typecheck and npm run build. Do not add server APIs/actions to this frontend. Use output:'export', not next export. Set the GitHub Pages basePath at build time and deploy out/ with .nojekyll.
11. Before calling the integration done, compare landing and auth screenshots with this package at desktop/mobile in both themes. Check the real Home with enough documents to overflow, deletion confirmation, chat history, answering/failures, citations, scrolled-up arrival, reset/OTP flows and mandatory consent. Confirm native and custom video mute controls agree and captions are not doubled by default.

Report API mappings and necessary behavior changes. Do not make unsolicited visual changes. If an existing backend shape differs, adapt the boundary first.
