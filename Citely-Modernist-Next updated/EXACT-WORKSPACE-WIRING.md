# Exact Modernist workspace conversion

`public/studio.html`, `public/citely.css`, `public/citely.js`, and
`public/demo-storage.js` are the approved Modernist workspace source restored
without redesigning its UI. Open `/studio.html` for Home and
`/studio.html?desk=annual&space=org` for the single-document chat shown in the
reference. Use `desk=finance` for the folder conversation.

This is now the visual source of truth for the authenticated application. The
reduced `components/Workspace.tsx` implementation is retained only as an API
adapter example; do not ship that reduced layout in place of the approved
workspace.

When connecting the real backend, preserve the DOM structure, classes,
responsive breakpoints, icons, logo, colors, scrolling regions, and animations
in these four files. Replace these data operations behind the existing UI:

- `initialCatalog` and `readRecord('catalog')`: organizations, workspaces,
  folders, documents, ingestion status, page counts, and sizes.
- `openDesk` and `loadDesk`: route the selected file or folder into its real
  conversation and fetch document metadata, conversation history, notes, and
  annotations.
- Chat submit handler and preset responses: call the real RAG service; map each
  citation to document ID, page, passage ID, and display text.
- `paperHTML`: render the real PDF viewer while retaining the current source
  tabs, zoom, orientation, page controls, citation focus, and highlight layer.
- `saveAll`: persist the real conversation, notes, highlights, and annotation
  revisions. Keep view preferences on their separate autosave path.
- Upload, folder, move, workspace copy/import, collaboration, sharing, and
  export handlers: connect the matching backend services without changing the
  visible controls.
- `demo-storage.js`: replace with the real service layer. Do not keep IndexedDB
  or localStorage as the production source of truth.

Acceptance must compare the connected Home and chat routes with `/studio.html`
at desktop and mobile widths in light and dark modes. Any intentional product
scope change should remove a feature cleanly while preserving the approved
layout; it should not substitute the reduced two-pane design.
