# Responsive public-site layout review

Local branch: `feat/citely-demo-access`. Preview only; no push or deployment.

## Findings at 100% zoom

At 1366×768 the landing headline was approximately 123px and the video tile
approximately 1243×700px. Public sections allowed an 1800px canvas, while the
header continued to spread across the entire viewport. Desktop headings and
vertical spacing grew with viewport width even after sections reached their cap.
Mobile hero-divider text also used -5px letter spacing on a 9px font, crushing
letters together.

## Changes

- Shared 80rem (1280px at the standard root size) public content container.
- Fluid 20–32px gutters; header content follows the same centered alignment.
- Desktop marketing header reduced from 92px to 76px.
- Hero type scales from mobile sizes to a 104px cap. At 1366px it is about
  102px. Body text remains 16px, with no CSS zoom or whole-page transforms.
- Video/transcript region capped at 64rem (1024px); the 16:9 video is about
  576px high, with native controls and original aspect ratio retained.
- Consistent section spacing and bounded headings across marketing, information,
  privacy and demo-request pages. Reading paragraphs are capped in character units.
- Private login uses a bounded canvas on ultrawide monitors.
- Mobile divider tracking corrected; small footer/closing labels remain legible.
- Existing workspace, document reader, brand assets, themes and video playback
  behavior are preserved. Layout rules target the public site and auth canvas.

## Verification

Responsive coverage: 320, 390, 768, 1024, 1366, 1440, 1920 and 2560 CSS pixels,
light and dark, at 100% browser zoom. Covers landing, how-it-works, document chat,
source citations, about, privacy, demo requests and sign-in. Checks remove the
body overflow-hiding rule before measuring overflow, so clipping cannot disguise
an oversized layout. Also asserts normal text sizing, capped content, visible
entry buttons and readable mobile letter spacing.

Production-mode static /dev build and TypeScript checks pass. Combined layout,
header, demo-form and film checks: 28 passed, 2 skipped (email-delivery tests in
the intentionally no-send preview; those paths passed in the prior normal build).
Final responsive/header rerun after the privacy-spacing adjustment: 20 passed.

Preview: http://127.0.0.1:4175/dev/?layout=responsive-v1
Before/after screenshots and measured dimensions are in the review bundle.
