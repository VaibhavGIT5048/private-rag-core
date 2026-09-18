# Citely — Frontend Requirements

Purpose: hand this to a design-conversion tool so it produces frontend code from the **Citely-Modernist** design (`Citely-Modernist/frontend/` in this repo — `landing.html`, `auth.html`, `studio.html` + their `.css`/`.js`) that can then be wired directly to this project's real backend. This document describes what each page must actually DO and what DATA it needs — the visual design itself should be taken from the Citely-Modernist export as-is, exactly, not reinterpreted.

## Technical constraints the output must satisfy

- **Next.js 15, App Router, TypeScript, client components** (`'use client'` at the top of any interactive component).
- **Fully static export** (`next build && next export`-compatible) — deployed as plain HTML/CSS/JS to GitHub Pages. No server-only Next.js APIs (no Server Actions, no API routes, no `getServerSideProps`, no server components that need a runtime).
- **Tailwind CSS + CSS custom properties for theming.** Two themes, "light" and "dark", switched by a `data-theme` attribute on `<html>`, manually toggled (no OS `prefers-color-scheme` auto-switch). All colors/borders/radii must be expressed as CSS variables (e.g. `var(--accent)`, `var(--ink)`, `var(--bg)`, `var(--brd)`) defined once per theme — never a hardcoded hex color inside a component, or the theme toggle silently breaks for that element.
- **One persistent global header**, rendered on every route (not per-page): brand mark + wordmark, nav links, a light/dark toggle, a connectivity indicator, sign-in/sign-out control depending on auth state, and a GitHub repo link. Do not duplicate a second theme toggle or back-navigation control inside individual pages — the global header already provides them.
- **Controlled form inputs everywhere** (React state driving `value`/`onChange`), not uncontrolled DOM manipulation — the code needs to read/write React state directly to wire in real submit handlers.
- **No hardcoded sample/demo data left in a way that's hard to remove.** Anywhere the design shows illustrative content (e.g. a sample document, a sample Q&A), it must be isolated behind clearly-named constants/props so it can be swapped for a real data-fetching call without restructuring the markup.
- **Accessibility already expected**: every icon-only button needs `aria-label`; toggle buttons need `aria-pressed`/`aria-selected`; a skip-to-content link; visible focus states; live regions (`aria-live`) where content updates without a page reload (chat answers arriving, status changes).

## Pages / routes required

### 1. `/` — Landing (public)
Source: `landing.html` + `landing.css`. Sections, in order: hero (headline + CTAs), product demo/film section (video player), a product/workflow explainer section, a workflow-stages interactive section (3 clickable stages, each expands its own description and updates a side "display" panel), a closing CTA section, footer.

Dynamic/interactive requirements:
- Hero CTA buttons link to `/signin` (both "primary" CTAs go there — there's no separate "watch demo" destination other than scrolling to the film section on the same page).
- The film section embeds a **real HTML5 `<video>`** element (not a placeholder image) with: native controls, poster image, `preload="metadata"`, click-to-play only (never autoplay), a separate custom **mute/unmute button** that reads/writes `video.muted` and stays in sync if the user changes mute via the native controls (listen for the `volumechange` event), a `<track kind="captions">` for an included `.vtt` file (present but NOT set as the default/auto-shown track — the video's own audio track already has burned-in captions), and a transcript disclosure element with the real transcript text.
- The workflow section's 3 stage buttons are real `useState`-driven tabs: clicking one sets `activeStage`, expands that stage's description inline, and updates a separate "display" panel elsewhere on the page to show that stage's headline/example content. Needs smooth expand/collapse (CSS grid-rows or max-height transition), not an instant show/hide.
- FAQ section: standard `<details>/<summary>` accordion, several Q&A pairs — content will be supplied separately (must not be the illustrative/prototype FAQ questions from the reference, since this product is real, not a prototype — placeholder Q&A is fine, swappable later).
- Footer needs: a link to `/privacy`, a link to `/signin`, an external link to the project's GitHub repo, license text.

No auth required to view this page.

### 2. `/signin` — Sign in / Sign up (public)
Source: `auth.html` + `auth.css`, `?mode=signin`/`?mode=signup` variants. Two-pane layout: a left "editorial" branded panel (hidden on narrow screens, real design decoration only, no interactive content) and a right form column.

Right column, in order: a two-tab switcher ("Sign up" / "Log in" — pure UI state, not real page navigation, both live under the same route), a headline + subtitle that changes text depending on which tab is active, two OAuth buttons ("Continue with GitHub", "Continue with Google"), a divider, an email field, a password field with a **show/hide toggle button** (`type="password"` ⇄ `type="text"`, eye icon swaps, `aria-pressed`), a "Forgot password?" link (shown only in sign-in mode, not sign-up mode) linking to `/forgot-password`, a submit button whose label changes by mode ("Log in" / "Create account"), an error-message slot (shown conditionally), and a small text link at the bottom to flip between sign-in/sign-up modes.

State needed: `mode` ('signin' | 'signup'), `email`, `password`, `showPassword`, `busy` (disables the form and shows a spinner while a request is in flight), `error` (string | null).

Interaction requirements (the exact backend calls will be wired in later — the conversion just needs clearly identifiable buttons/handlers to attach them to):
- Submitting the form in signup mode should navigate to `/verify-email?email=<the email just entered>` on success (not just show a success message in place).
- Submitting in signin mode should navigate to `/home` on success.
- The two OAuth buttons each need an `onClick` that will kick off a redirect (to be wired in).
- No fake "coming soon" dialog for the OAuth buttons — this app's OAuth is real, so they must behave like real buttons ready for a real handler, not a disabled/preview state.

### 3. `/verify-email` — OTP entry (public)
No direct equivalent in the reference design — style it consistently with `/signin`'s typography/field language (same input styling, same heading treatment) but as a simpler single-column page, no two-pane editorial shell.

Content: a headline, a line saying a 6-digit code was sent to an email address (read from a `?email=` query param, editable if missing), a numeric 6-digit code input, a "check your spam folder" notice box, a submit button ("Verify and continue"), a "Resend code" button with a **60-second cooldown** (disabled and shows a live countdown "Resend in 47s" during the cooldown), and an error-message slot.

### 4. `/forgot-password` — request a reset (public)
Same simple single-column styling as `/verify-email`. Content: headline, an email field, a submit button ("Send reset link"), a link back to `/signin`. On submit, replace the form with a confirmation message (not a new page) — because this can never reveal whether the email actually has an account, the "sent" message must not vary based on outcome.

### 5. `/reset-password` — set a new password (public)
Reads `email` and `token` from the query string. If either is missing, show an "This link is invalid" state with a button back to `/forgot-password` instead of the form. Otherwise: a new-password field (with the same show/hide toggle pattern as sign-in), a confirm-password field, client-side match validation, a submit button ("Reset password"). On success, navigate to `/signin` — **do not sign the user in automatically**, this must end at the login page, not a logged-in state.

### 6. `/auth/callback` — OAuth landing page (public)
No visual design needed beyond a simple centered loading state (spinner + "Signing you in…") and an error state if the exchange fails, with a message and a way back to `/signin`. This page has no real UI beyond a status message — it's a redirect-handling stop, not a designed page.

### 7. `/home` — file manager (requires auth; redirect to `/signin` if not signed in)
Source: `studio.html`'s file-manager sections (the "finder"/file list) in `citely.css`. Content: a page heading ("Pick up where you left off." or similar), a signed-in-as line, an "Ingest a document" button (navigates to `/workbench`), then a bordered panel containing:
- A toolbar row: an "All files" label/breadcrumb (no folder navigation needed yet — just the label), a search input that filters the list client-side by filename, and a **list/grid view toggle** (two icon buttons, active state highlighted).
- Below that, the file list itself, rendered as either:
  - **List view**: one row per document — an icon, filename, metadata line (date, page count, chunk count), a "Resume" button, a delete button.
  - **Grid view**: the same documents as cards in a responsive grid (2–3 columns), same content, same two actions.
- Loading state (spinner + "Loading…"), empty state (different copy depending on whether a search query is active or the account genuinely has zero documents, with an "Ingest your first document" CTA in the genuinely-empty case), and a small footer showing the total document count.
- The list region needs to scroll independently within a bounded height, while the header/toolbar above it stay fixed in place.

Data shape needed per document: `{ id: string, filename: string, ingested_at: string (ISO date), pages: number | null, indexed_chunks: number | null }`. "Resume" navigates to `/workbench?doc=<id>`. Delete needs a confirm step before removing.

Explicitly NOT needed yet (do not build, even as disabled/fake controls): multi-select checkboxes, "create folder", "move to folder", back/forward navigation buttons. There's no folder feature yet — omit these entirely rather than rendering them non-functional.

### 8. `/workbench` — chat workspace (requires auth; optional `?doc=<id>` query param)
Source: `studio.html`'s "desk" sections (`.desk-panes`, `.message`, `.composer-box` in `citely.css`).

**If no `doc` param**: show an "ingest a document" flow — a headline, a connectivity status notice if the backend is unreachable, and a file upload panel (drag-and-drop area, accepted file types, an "advanced parameters" disclosure, an "Ingest documents" submit button, per-file progress/status once ingesting). This is a genuinely different, existing feature — not part of the Citely-Modernist reference — so keep it functionally as-is; only the surrounding visual language should match.

**If a `doc` param is present**: a two-pane chat layout (NOT the reference's three-pane — there is no document-preview pane or notes pane yet, those come later):
- A slim header bar above the two panes: "← Back to Home" link, the current document's identifier, a connectivity indicator, a "+ New document" button (navigates back to `/workbench` with no `doc` param).
- **Left pane — conversation**: a heading ("Ask this document"), a scrollable message region rendered as **stacked chat bubbles, WhatsApp-style** — the user's own messages right-aligned and visually distinct (tinted background) from the assistant's messages (left-aligned, bordered), each bubble showing a sender label and (for saved/historical turns) a timestamp. An assistant bubble's body renders **Markdown**, and contains **inline citation chips** — clickable elements embedded in the answer text that reference a specific source; clicking one should be able to set which turn's sources the right pane is showing. A pending/in-flight turn shows a small "thinking" spinner + rotating status text in place of an answer. A failed turn shows an error message inline in its bubble instead of an answer. Below the message region, a fixed composer: a multi-line textarea (placeholder "Ask a question about this document…"), Enter-to-send / Shift+Enter-for-newline, a circular send button, and a small hint line. An expandable "Options" area above the composer holds two secondary controls: a top-k number selector and an optional "your own OpenAI key" password-style input with a one-line explanation of what it does.
  - **Scrolling behavior, specific and important**: the message region scrolls independently of the rest of the page (bounded height, its own internal scrollbar). When a new message arrives, auto-scroll to the bottom **only if the reader was already near the bottom**; if they've scrolled up to read history, instead show a small floating "↓ New message" pill button that jumps to the bottom on click, rather than yanking their scroll position.
- **Right pane — sources**: a heading ("Sources") showing a count, and below it a list of source cards for whichever turn is currently selected (defaulting to the most recent one) — each card shows a filename, a page reference, a relevance score (rendered as a small horizontal bar plus a number), and an excerpt of the cited text. Clicking a card should be able to toggle a "focused" visual state (for syncing with which citation chip is active in the answer text). Empty state before any question has been asked: "Ask a question and its sources will appear here." A one-line footnote at the bottom of this pane saying document preview is coming in a future update — this pane is real (not a placeholder), it just doesn't yet show an actual rendered PDF.
- Below the two panes, full width: a small reference/diagram panel showing the retrieval pipeline as a static illustrative diagram (this already exists in the current app and doesn't need to be redesigned — just keep it as a full-width block underneath).

Data shape needed per chat turn: `{ id, question: string, answer?: string, sources: Array<{ source: string, page: number|string|null, score: number|null, content: string, chunk_id?: number|string|null }>, pending: boolean, error?: string, model?: string, requestId?: string }`.

### 9. `/privacy` — Privacy Policy (public)
Plain long-form content page — a title, an effective-date line, and a series of headed sections of body text. No special interactivity beyond normal page reading/scrolling; style it consistently with the rest of the site (typography, spacing) but it does not need any Citely-Modernist-specific layout since the reference doesn't have an equivalent page.

## A mandatory global overlay, not a page: the privacy-consent modal
Not a route — a modal that can appear on top of ANY page immediately after a successful sign-in/sign-up, if the signed-in account hasn't yet accepted the current privacy policy version. Requirements: cannot be dismissed by clicking outside it or pressing Escape (mandatory, not skippable); shows the policy text scrolled inside the modal; a checkbox that only becomes enabated once the user has scrolled the text to the bottom (or immediately if the text is short enough to need no scrolling); a link that opens `/privacy` in a new tab for the full policy; an "I agree" button (disabled until the checkbox is checked); a "Sign out instead" escape hatch as the only other way out. This modal must NOT appear when the current page IS `/privacy` itself.

## Summary of what to hand back
Ideally: real Next.js/TypeScript components per page (or per major section) using Tailwind + CSS custom properties for every color/spacing/radius token, with clearly separated, minimal business logic (a handful of `useState`s and stubbed handler functions is fine — real API wiring happens after import) so the visual structure can be dropped in and connected to this app's existing hooks/services layer without re-deriving the DOM structure by hand.
