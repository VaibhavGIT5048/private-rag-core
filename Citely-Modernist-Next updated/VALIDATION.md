# Validation performed

- `npm run build` passed using Next.js 15.5.25. All nine requested routes emitted static HTML. No Next runtime server is required for the export.
- TypeScript validity was checked by the production build; a separate typecheck was also run.
- Original video, poster and favicon match the reference bytes by SHA-256.
- The reference landing/editorial structure was converted from source, with scoped app styles and centralized color/dimension tokens. Original HTML/CSS/JS are included in reference-modernist for comparison only; they are not imported by the React app.
- No backend account, upload, email, retrieval or OAuth operation was exercised: the application's real adapter is not supplied.
- Browser visual/interaction tests could not run: Chromium was unavailable, and the browser download timed out. No screenshot parity, mobile rendering or browser-interaction pass is claimed. The conversion needs that final visual check in your environment.
- The localhost:3411 application was unreachable, so this is not a verified audit of Claude's rendered app.

## Integration acceptance checks

Compare landing/auth/Home/workbench at desktop and phone widths in both modes. Check header duplication, logo identity, text wrapping, form state, theme persistence, bounded scrolling, scrolled-up message arrivals, citation/source selection, mute synchronization, no autoplay, OTP cooldown and consent focus/scroll gating. Connect the adapter before testing private views and successful account flows.
