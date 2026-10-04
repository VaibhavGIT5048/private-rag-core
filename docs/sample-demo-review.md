# Real-workspace interactive demo review

Preview homepage: http://127.0.0.1:4175/dev/?demo=workspace-v2#product
Full-size demo: http://127.0.0.1:4175/dev/demo.html

Branch: `feat/citely-demo-access`, based on develop `dcf6a61e18fe097ce641dd48757d175f93edfab9`.
Local uncommitted preview only. No push, PR, merge or deployment.

## What changed after review

The earlier custom card has been replaced. The homepage now embeds the actual `public/citely.js` application and provides an Open full demo link. Visitors use the same file home, folders, list/grid view, search, upload statuses, conversation workspace, original-document viewers, notes, history, citations, highlights, export and mobile tabs as the product. The sample-mode banner is the only added app chrome.

Four fictional original files are bundled:

- Annual report 2025.docx: two Word pages with headings, paragraphs and a table.
- Cash flow model.xlsx: two actual workbook sheets.
- Board update.pptx: two actual slides.
- Customer research memo.docx: available through Upload to demonstrate adding a new document.

These files open through the existing docx-preview, SheetJS/AG Grid and PPTX renderers. They are not HTML imitations of extracted text. Citations use exact offsets and native cell/shape anchors matched to the sample originals. The renderer, viewer implementations and product styling are shared rather than copied into a second product UI.

Upload offers only bundled files, then runs the real library's Queued → Processing → Ready presentation with local simulated jobs. Visitors can open the resulting file and ask its prepared questions. They can delete and re-add samples, make folders, chat with a folder, return home and navigate back/forward.

## No backend or model usage

`demo.html` loads the dedicated `studio-demo.ts` bundle, never `studio-api.ts`. The demo bridge imports no account, HTTP API, wake/presence or model client. Its only fetches read bundled static original files; viewer modules and styles also come from this site's static assets. The shared renderer calls the local bridge for all state, annotations, notes, questions and upload jobs.

The demo page has a same-origin connection policy. Its generated product stylesheet omits the external Google Fonts import, using the existing local font fallbacks. Prepared fixture files contain no external links or assets.

Typed questions can select matching prepared examples, or receive an explicit message to use the suggested questions. No arbitrary response generation occurs. Real file inputs are absent; dropped personal files are rejected without reading them, and the upload bridge also rejects File objects not issued by its sample picker. Sharing, invitations, account management and workspace imports show an explanatory modal; nothing is shared or emailed. Notes/chat exports remain local downloads.

Sample state is isolated in `sessionStorage['citely.studio-demo.v2']`. It survives reloads within the tab, not as durable account storage. Reset clears only this key; live auth/workspace data is neither read nor cleared. Theme preference is shared with the website intentionally. Public pages continue to skip backend session/wake checks.

## Source files

- `components/ProductDemo.tsx`: embeds the real app; links to full-size view and synchronizes website theme.
- `styles/sample-demo.css`: spacious homepage frame and controls.
- `public/demo.html`, `public/studio-demo.css`: isolated entry point, connection policy and sample banner.
- `studio-demo.ts`: local data bridge implementing the existing workspace interface.
- `lib/studio-demo-data.json`: prepared document text, questions, answers and citation anchors.
- `public/demo-files/*`: four fictional original files.
- `scripts/generate-demo-files.py`: regenerates originals and matching fixtures using python-docx, openpyxl and python-pptx; not required during normal builds.
- `scripts/build-studio.mjs`, `.gitignore`: bundle demo independently and generate the shared stylesheet without the external font import.
- `public/citely.js`: small sample-mode hooks for upload choices, prepared prompts, labels, theme synchronization and unavailable account actions. All hooks are conditional on the demo bridge.
- `tests/browser/sample-demo.spec.ts`: original viewers, exact citations, upload statuses, saved state, navigation, isolation and desktop/mobile checks.
- This report.

The earlier `lib/sample-demo.ts` imitation has been removed. Existing access-request, video and responsive-layout changes remain in the cumulative review bundle. The video was not modified during this revision.

## Review checklist

- [x] Reuse actual file home and workspace renderer.
- [x] Use genuine original files and existing original-file viewers.
- [x] Simulate upload locally and reject personal files.
- [x] Keep citations, notes and annotation persistence local.
- [x] Verify home/workspace/back/forward navigation.
- [x] Check absence of live bridge and external requests.
- [x] Verify light/dark desktop and mobile screenshots.
- [x] Final full-suite results recorded below.
- [ ] User preview review; no deployment requested for this revision.

## Preview build

From `Citely-Modernist-Next-Final/`:

```sh
NEXT_PUBLIC_DEMO_PREVIEW=true NEXT_PUBLIC_API_BASE_URL=http://127.0.0.1:8000 BASE_PATH=/dev NEXT_PUBLIC_VIEWER_DOCX=true NEXT_PUBLIC_VIEWER_XLSX=true NEXT_PUBLIC_VIEWER_PPTX=true npm run build
node scripts/serve-preview.mjs
```

The sample workspace is always local-only, independent of the access-request form's preview flag. The form in this review build remains no-send. Real email delivery, model calls, uploads, live accounts, production deployment and real-device checks are intentionally not part of this validation.

## Final validation

- Production-mode `/dev` static export: passed.
- TypeScript (`npx tsc --noEmit`): passed.
- Frontend unit tests: 70 passed.
- Full browser suite: 126 passed, 7 skipped in 2.8 minutes. The seven skips are five optional live integration cases and two email-delivery cases disabled in the no-send preview.
- All 10 revised demo checks passed: library/back/forward navigation; real Word/Excel/PowerPoint viewers; precise passage/cell/shape citations; queued/processing/ready upload simulation; notes/revision restore; saved/deleted highlights after reload; rejection of private files; unchanged real auth storage after reset; desktop/mobile light/dark; homepage iframe and theme synchronization.
- No external requests or browser page errors during the audited standalone demo interactions. The authenticated studio bridge was never requested.
- Desktop 1440px and mobile 390px screenshots reviewed. Public-page layout regression also passed from 320px through 2560px.
- `git diff --check`: passed.

Backend tests were not rerun: this revision changes only the frontend demo and shared renderer hooks. Browser coverage uses Chromium; Safari, Firefox and real-device behavior remain unverified. There was no backend/model/email call, push or deployment.
