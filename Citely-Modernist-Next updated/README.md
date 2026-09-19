# Citely Modernist — Next.js frontend integration handoff

The accepted Modernist source converted into Next.js 15, TypeScript, React and Tailwind-compatible CSS. Includes all nine requested routes, one shared header, light/dark mode and the original video assets.

The exact approved authenticated workspace is available at `/studio.html`.
Direct chat previews are `/studio.html?desk=annual&space=org` and
`/studio.html?desk=finance&space=org`. See `EXACT-WORKSPACE-WIRING.md` before
connecting backend services.

```sh
npm ci
npm run dev
# or
npm run typecheck
npm run build
python3 -m http.server 8000 --directory out
```

No backend is connected in this package. Public pages are usable; private pages require a real session supplied by the adapter. Give Claude Code CLAUDE-CODE-PROMPT.md and this folder. Read DESIGN-AND-INTEGRATION.md for all deliberate changes and integration limits.

The build emits out/. Do not use the obsolete next export command. Set NEXT_PUBLIC_BASE_PATH for GitHub project Pages and NEXT_PUBLIC_REPOSITORY_URL for the project link. Supply the real policy/license before publishing.
