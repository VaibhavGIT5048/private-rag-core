# Citely Modernist: page structure, dark mode, and conversion decisions

This package converts the supplied Modernist export into Next.js 15 App Router/TypeScript components. It retains the original HTML composition for the landing sections and editorial authentication panel, the source stylesheet geometry and animations, the original citation-style logo, and the existing narrated video. It is a frontend integration handoff, not a connected production app.

## What was and was not reviewed

The original Citely-Frontend-Handoff.zip and supplied Pasted text(3).txt were read. A connection to http://localhost:3411/signin failed from this workspace. That address refers to the host running the browser/server, not a remotely accessible version of your computer. No claim in this document is a verified visual defect in Claude's local app. Its actual logo, spacing, routes, and behavior need source or screenshots to compare.

The existing application repository was not supplied. In particular, its existing upload implementation, advanced parameter names, retrieval diagram, API services, and auth hooks were unavailable. This package supplies an explicit adapter contract and a styled upload interface; it cannot claim to preserve unseen upload logic or the original pipeline diagram byte-for-byte. Preserve those business implementations when integrating.

## Page structure

| Route | Layout and behavior |
|---|---|
| `/` | Public long-scrolling marketing page. Original oversized editorial headline, red emphasis and citation superscript; CTAs; actual film player; interactive sample answer/source illustration; moving text strip; three workflow stages with matching display; red manifesto block; FAQ; closing CTA; footer. |
| `/signin` | Public two-column account screen. The red left editorial panel is original, decorative, and hidden below 760px. Right: Sign up/Log in tabs, matching title/subtitle, GitHub/Google provider buttons using original SVG artwork, divider, controlled email/password, visibility toggle, forgot-password link in sign-in only, submit, errors, mode switch. No second logo or theme control. |
| `/verify-email` | Compact centered account screen, controlled six-digit input, email query parameter, editable email when absent, spam notice, verification handler, resend with 60-second countdown. |
| `/forgot-password` | Compact email request form. Generic inline confirmation avoids revealing whether an account exists. No automatic sign-in. |
| `/reset-password` | Compact new-password and confirmation form. Requires email and token query parameters; invalid links show recovery action. Match validation; successful reset returns to sign-in. |
| `/auth/callback` | Loading/error state; calls adapter to exchange callback information and then opens Home. |
| `/home` | Authenticated file manager. Large Modernist title, email identity, ingest action, retained animated color strip, Finder-style list/grid and search. Toolbar stays outside the internal file scrollbar. Each file has Resume and confirmed Delete. Distinct loading/error/empty/search-empty states. |
| `/workbench` | Without doc: upload/drop area and advanced parameters. With doc: conversation and source-excerpt panes, internal scroll areas, fixed composer, Markdown and inline citation buttons, selectable source cards. Phone layout uses Chat/Sources tabs. Back to Home and New document stay in the same browser tab. |
| `/privacy` | Readable long-form policy page. Supply approved policy content and effective date. |

A shared header is mounted once in the root layout: the original logo, navigation, connectivity state, one manual appearance control, auth control, and repository link when configured. The repository URL was not supplied; it is not guessed. Set NEXT_PUBLIC_REPOSITORY_URL before release.

The privacy consent dialog belongs to the shared shell, not a route. It appears for an authenticated user missing the current policy acceptance except on `/privacy`. Native modal behavior traps focus and makes the underlying page inert. Escape is prevented; backdrop clicks do not dismiss. The checkbox is enabled after scrolling to the end (or immediately for short content). Agreement calls the adapter; signing out is the other exit. Acceptance is intentionally disabled while the policy version remains the placeholder.

## Exact visual preservation versus required functional changes

The attached requirements are NOT the same scope as the final three-pane prototype. These are intentional adaptations, not accidental design drift:

- A single persistent header replaces the export's separate landing/auth/app navigation. This necessarily changes the authentication page's available height and removes duplicate branding/appearance controls.
- `/signin` contains both modes in React state; it is not two differently styled pages. The requirements omit the original signup-only full-name input, so it is removed.
- Home omits folders, multi-select, moves, back/forward history, organization/workspace switching, and workspace copying. They are explicitly excluded or absent in the supplied current scope. Do not restore decorative dead buttons.
- Workbench has TWO panes: chat and actual retrieved source excerpts. It does not have the selected prototype's PDF middle pane, notes, saved highlights, zoom/orientation, collaboration, or export controls. These require a later scope. The interface must not imply those backend features are connected.
- The original video depicts the broader folder/notes/highlights workflow. It is retained unchanged and labeled a product preview. Its narrative therefore goes beyond the current two-pane application. Decide whether to update the film before a production launch; do not silently pretend the omitted features exist.
- The illustrative landing example is isolated in MARKETING_EXAMPLES. Workflow and FAQ content are similarly isolated. The product FAQ is provisional copy, not the old claims that sign-in is a fake preview.
- The existing retrieval diagram was not provided: a compact disclosure contains a simple retrieval sequence, with a documented replacement point. This differs from a full-width always-visible diagram; the disclosure protects viewport height. Replace its content with the actual existing diagram if required.

Do not call this pixel-identical to the original across every route: new global navigation, omitted features, new account pages and two-pane workbench are deliberate changes. It is source-based preservation of the approved visual language with the requested functional adaptations. No pixel-diff claim is made.

## Dark mode in detail

Dark mode is controlled only through `data-theme="light"` or `data-theme="dark"` on `<html>`. It never follows OS color preference automatically. The selected value is stored under `citely-modernist-mode`, read before page paint, and persists between routes and reloads. Storage failure still leaves the toggle usable for the current session. `prefers-reduced-motion` is respected independently; this is not a hidden color-mode switch.

| Token role | Landing/auth light | Landing/auth dark | App light | App dark |
|---|---|---|---|---|
| Page background | `#f0efeb` | `#1d1e1b` | `#ececeb` | `#1f1f1e` |
| Paper/panel | `#faf9f6` | `#262722` | `#fafaf9` | `#292928` |
| Main text | `#20201e` | `#f1f0e8` | `#202020` | `#efefec` |
| Secondary text | `#6f6f68` | `#b5b6aa` | `#858481` | `#a6a49f` |
| Border | `#cecec5` | `#44453e` | `#d3d3d0` | `#474744` |
| Accent | `#e52b15` | `#ff6448` | `#e32c12` | `#ff6248` |
| Tinted surface | `#f8e2da` | `#422c24` | `#fbe4df` | `#49302a` |

The subtle difference between marketing and app palettes is present in the accepted source, not a new theme. Modernist remains the only design.

Dark mode should change the canvas, form inputs, provider-button surfaces, borders, secondary text, file rows, chat bubbles, source cards and modal surfaces together. It should not simply invert an entire page or replace everything with pure black. Primary button text switches to dark ink on the brighter dark-mode accent. Native form controls receive the correct `color-scheme`.

The red editorial panel and manifesto remain branded red with warm light text. The sample document stays paper-colored because it depicts a document. Provider logos retain their official multicolor paths; video and poster colors do not change. These fixed artwork colors are centralized tokens too. Source CSS literal colors have been extracted into tokens, preserving the original artwork and animation shades.

Typography, dimensions, responsive breakpoints, hierarchy and page order do not switch with color mode. Motion continues unless reduced-motion is requested: headline arrivals, citation float/underline, reveal-on-scroll, moving text, stage expansion, evidence highlight and file-row entry. The removed four-square animation and Motion button are absent.

## What can cause the mismatches you described

These are audit targets, not observations of your inaccessible localhost:

1. Recreating the logo from a generic icon instead of using the original red citation mark, yellow `1` badge and Citely wordmark.
2. Building login and signup with separate templates, different widths, fonts or backgrounds instead of sharing one auth layout.
3. Using default Tailwind cards/radii/shadows that replace Modernist's square controls, thin rules and editorial typography.
4. Loading app CSS globally so Home's generic h1, p, button or body selectors alter landing/auth. This package scopes the original app CSS beneath `.app-design`.
5. Mixing `body.dark`, `data-mode`, and `data-theme=modernist` in different files. This package uses one light/dark state; the design itself is always Modernist.
6. Duplicating headers and theme toggles, leaving content under fixed headers, or sizing the app to 100vh PLUS the header. App height here subtracts the shared header.
7. Letting the document list or conversation grow the full page instead of giving the scrollable child `min-height:0` and a bounded flex/grid parent.
8. Replacing the actual video with a mock image, autoplaying sound, or desynchronizing native/custom mute controls.
9. Treating visual conversion as backend implementation. Auth, ingestion and RAG must use real service handlers, never a delayed fake success.

## Wiring contract

Implement `lib/adapter.ts` against the existing service layer. It exports typed methods for session, connectivity, signin/signup, OAuth redirect and callback, OTP, reset, consent, documents, delete, history, question answering and ingestion. Protected routes are frontend navigation guards; the backend must authorize every data operation.

Default adapter behavior is deliberately not a demo login. Public pages work. Private routes redirect to sign-in. Unwired actions report that integration is required. No credentials are saved in localStorage. The optional OpenAI key remains component state and is sent only through the ask adapter options.

The UI recognizes numeric citations `[1]` etc in Markdown and maps them to the corresponding 1-based source index. Normalize your backend's citation syntax in the adapter if it differs. Markdown is rendered without raw HTML execution. Historical turns may provide optional createdAt timestamps; the original requested shape did not contain a timestamp field.

`ask` supports an AbortSignal and a completed answer result. To stream tokens, extend the adapter with a turn-update callback and replace only the turn state; do not rebuild the bubbles or scroll logic. A reader near the bottom follows new output. A reader above the bottom gets a New message button instead.

Upload parameter defaults are a frontend contract, not a claim about the unseen backend. Reconcile chunkSize/overlap, supported file types, error statuses and progress semantics with the actual ingest service. Backend must enforce file validation.

## Build and deployment

Use Node 20.9+ (tested here with Node 24), `npm ci`, `npm run typecheck`, `npm run build`. Next.js 15 uses `output: 'export'`; `next export` is removed. Output is `out/`. There are no API routes, Server Actions or runtime server dependencies. Layout/page modules may render during build; interactive modules declare `use client`.

For a GitHub project Pages URL, set NEXT_PUBLIC_BASE_PATH=/your-repository when building. Next Links and asset() URLs honor the prefix. Deploy `out/` with a `.nojekyll` file. Host a real external API with the required CORS and session policy. A plain static host cannot itself implement auth or ingestion.

The font stylesheet uses Google Fonts as the original source did. Offline environments fall back to Arial/sans-serif and will not be pixel-identical. For a fully offline release, supply and self-host the licensed Archivo and DM Sans font files.

See VALIDATION.md for the exact checks performed and remaining limits.
