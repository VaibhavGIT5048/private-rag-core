# Citely demo access — local review

Branch: `feat/citely-demo-access`, based on develop `dcf6a61`.

## Implemented

- Existing landing design, branding, theme controls and information pages retained.
- Public entry buttons lead to `/try-demo/`. Public login links removed.
- Required name, email, phone and reason fields, validation, pending/error/confirmation states.
- Member login remains at `/signin/?mode=signin`; legacy signup URLs redirect to the form.
- API rejects new email, Google and GitHub accounts unless explicitly approved. Existing users and linked OAuth identities keep access.
- Demo requests go through the existing Azure Communication Services email sender. They never create accounts or approve access.
- Fixed server-side recipient, bounded input, plain-text email, three requests per IP per hour using the existing limiter. Its current in-memory storage resets with the process and is not a distributed abuse-control system.
- Preview flag disables submission entirely; no contact details in local/session storage or browser URL.

## Local preview

In `Citely-Modernist-Next-Final`:

```sh
npm ci
NEXT_PUBLIC_DEMO_PREVIEW=true NEXT_PUBLIC_API_BASE_URL=http://127.0.0.1:8000 BASE_PATH=/dev NEXT_PUBLIC_VIEWER_DOCX=true NEXT_PUBLIC_VIEWER_XLSX=true NEXT_PUBLIC_VIEWER_PPTX=true npm run build
node scripts/serve-preview.mjs
```

Open `http://127.0.0.1:4175/dev/try-demo/` or `/dev/` for the landing page.
`NEXT_PUBLIC_DEMO_PREVIEW` is baked into the build. Do not enable it for a real release.

## Dev release configuration

- Owner reviewed the preview and authorized the dev push.
- Owner confirmed the inbox address on this release. It is configured through staging `CITELY_DEMO_RECIPIENT`, not embedded in frontend code.
- Staging `CITELY_DEMO_RECIPIENT` is configured. Missing or malformed config fails closed with 503, not a fake success.
- Existing `ACS_PRIMARY_CONNECTION_STRING` and `ACS_SENDER_ADDRESS` are required. Real inbox delivery has not been exercised; tests stub the email service.
- To approve a NEW user, add their exact email to the server-only comma-separated `CITELY_APPROVED_EMAILS`, then privately share the signin URL and ask them to use Google or GitHub with that verified email. Existing email/password users keep their login. A new password-based invitation UI and an approval dashboard are not part of this preview.
- Review the privacy notice for the new phone/comment collection before public rollout; the existing policy is still noindex and was not represented as newly approved.
- Deploy the backend access gate before exposing the frontend form, then verify an unapproved account is denied by all three creation paths and a sample request arrives in the confirmed inbox.
- Removing an email from the allowlist does NOT revoke an already-created user's access; the requested policy keeps existing users.

No workflow or DNS changes. No new login subdomain. See the dev release report for commit and deployment status.

## Validation completed locally

- Backend: `python -m unittest discover -s tests -v` — 259 passed.
- Frontend unit: `npm test` — 70 passed.
- TypeScript: `npm run typecheck` — passed; final static builds also typecheck.
- Full browser suite: 98 passed, 5 opt-in live-integration tests skipped.
- Final affected-flow rerun: 17 passed (demo requests, login/wake, marketing header). Includes email request success/failure, duplicate submit prevention and cancellation during wake-up, with stubbed network delivery.
- Production-mode static export with `/dev` base path — passed. This is a local build, not a production deployment.
- Light/dark desktop (1440px) and mobile (390px) screenshots captured; shared header additionally checked at 768px and 320px.
- Production configuration untouched. Video subsequently replaced at the owner’s request; see below.

Deferred: actual inbox delivery and review of collection notice before production rollout. DNS/login subdomain setup is not included.

## Requested video update

- Replaced `public/citely-product-demo.mp4` with the supplied `Citely-Receipts-Film-82s-Voiceover.mp4`, byte-for-byte (SHA-256 `92d4eb08c66540e7fe3864eda78ef0dedfbba21529f875f17ad80f4eb431b3e7`). H.264/AAC, 1920×1080, 82 seconds, 35,887,869 bytes. Source already has front-loaded playback metadata.
- Poster extracted from the new video; labels changed from 45 to 82 seconds.
- Manual playback with sound on by default. No autoplay or scroll-triggered playback. Native looping restarts the video at the beginning when it finishes; inline playback and all controls remain available.
- Captions/transcript regenerated locally with the installed Whisper small model, correcting the product name to Citely. Timing is machine-generated; a full human caption timing review remains optional.
- Mute/unmute, download, transcript and native controls retained. Workspace CTA now leads to the request-access page, consistent with the preceding access change.
- Local build passed. Video and preview browser checks: 9 passed; 2 email-path tests skipped because this build deliberately cannot send requests (those paths passed in the prior normal build).
- No push or deployment. Review at `http://127.0.0.1:4175/dev/#film`.

Latest playback revision: autoplay removed at owner request; sound on, user presses Play, native looping enabled. Static build and desktop/mobile playback-and-loop tests passed (2/2). No push or deployment.

Audio verification: source and served video hashes match. AAC stereo at 48 kHz, 82 seconds; mean -17.1 dBFS, peak -1.0 dBFS. Fresh browser was already unmuted at volume 1 and decoding audio. Added explicit initial defaultMuted=false/muted=false/volume=1 initialization to rule out retained media settings, without resetting later user choices. Browser audio graph test measured non-silent samples. Desktop/mobile looping and audio tests: 3 passed. Build passed. Local speakers, browser-tab mute and OS output are outside this automated verification; the reported silence was not reproduced in a fresh browser.
