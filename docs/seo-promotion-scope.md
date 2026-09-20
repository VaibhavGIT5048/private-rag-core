# Production promotion scope — review required

Snapshot before this SEO feature: remote main `01072e49c1710ae5b0ddda1a92cd72a4482bf4b2` to develop `68448821c2995ab5ecc183be23e84856d3287b40`. This is an inventory, not approval of the complete release. Recompute and review the full diff at promotion time, including the SEO commits and any later work.

```sh
git log --oneline origin/main..origin/develop
git diff --stat origin/main..origin/develop
git diff --find-renames origin/main..origin/develop
```

Complete pre-feature commits and changed paths:

```text
6844882 Record verified supported-answer dev deployment
9674cbb Wait for actual page failure before testing retry
81fbd5b Preserve supported document answers through evidence-aware validation
3bedb04 Record verified dev frontend and healthy staging deployment
16e4e1c Record concurrent cleanup commit without overwriting user work
671e581 Merge remote-tracking branch 'origin/develop' into fix/citely-product-reliability
335bb9f Document reliability evidence and preserve pending cleanup decisions
91dd7ea Update upload status in place with cancellable concurrent polling
9014e88 Preserve exact citation ranges and acknowledged manual highlights
e4cbf86 Fix evidence selection, retrieval ordering and Unicode annotation validation
df21a28 Remove Citely-Modernist-Next updated/, superseded before it shipped
M	.github/workflows/ci.yml
M	APP/main.py
M	APP/rag/cache.py
M	APP/rag/chunking.py
A	APP/rag/evidence.py
M	APP/rag/quality_gate.py
M	APP/rag/service.py
M	APP/rag/structure_chunking.py
M	APP/rag/vector_store.py
M	APP/schemas.py
M	APP/security/guardrails.py
D	Citely-Modernist-Next updated/.gitignore
A	Citely-Modernist-Next updated/.next/trace
D	Citely-Modernist-Next updated/.openai/hosting.json
D	Citely-Modernist-Next updated/CLAUDE-CODE-PROMPT.md
D	Citely-Modernist-Next updated/DESIGN-AND-INTEGRATION.md
D	Citely-Modernist-Next updated/EXACT-WORKSPACE-WIRING.md
D	Citely-Modernist-Next updated/README.md
D	Citely-Modernist-Next updated/SUPPLIED-REQUIREMENTS.txt
D	Citely-Modernist-Next updated/VALIDATION.md
D	Citely-Modernist-Next updated/app/auth/callback/page.tsx
D	Citely-Modernist-Next updated/app/forgot-password/page.tsx
D	Citely-Modernist-Next updated/app/globals.css
D	Citely-Modernist-Next updated/app/home/page.tsx
D	Citely-Modernist-Next updated/app/layout.tsx
D	Citely-Modernist-Next updated/app/page.tsx
D	Citely-Modernist-Next updated/app/privacy/page.tsx
D	Citely-Modernist-Next updated/app/reset-password/page.tsx
D	Citely-Modernist-Next updated/app/signin/page.tsx
D	Citely-Modernist-Next updated/app/verify-email/page.tsx
D	Citely-Modernist-Next updated/app/workbench/page.tsx
D	Citely-Modernist-Next updated/components/Auth.tsx
D	Citely-Modernist-Next updated/components/Editorial.tsx
D	Citely-Modernist-Next updated/components/Landing.tsx
D	Citely-Modernist-Next updated/components/Marketing.tsx
D	Citely-Modernist-Next updated/components/Shell.tsx
D	Citely-Modernist-Next updated/components/Workspace.tsx
D	Citely-Modernist-Next updated/lib/adapter.ts
D	Citely-Modernist-Next updated/lib/api.ts
D	Citely-Modernist-Next updated/lib/config.ts
D	Citely-Modernist-Next updated/lib/types.ts
D	Citely-Modernist-Next updated/next-env.d.ts
D	Citely-Modernist-Next updated/next.config.ts
D	Citely-Modernist-Next updated/out/.nojekyll
D	Citely-Modernist-Next updated/out/404.html
D	Citely-Modernist-Next updated/out/404/index.html
D	Citely-Modernist-Next updated/out/_next/static/chunks/255-a85cef9cc3a04b12.js
D	Citely-Modernist-Next updated/out/_next/static/chunks/383-dca71c01bb63ca2f.js
D	Citely-Modernist-Next updated/out/_next/static/chunks/435-71d369536306083e.js
D	Citely-Modernist-Next updated/out/_next/static/chunks/4bd1b696-c023c6e3521b1417.js
D	Citely-Modernist-Next updated/out/_next/static/chunks/619-ba102abea3e3d0e4.js
D	Citely-Modernist-Next updated/out/_next/static/chunks/853-152f7391379960af.js
D	Citely-Modernist-Next updated/out/_next/static/chunks/app/_not-found/page-943588300b053d95.js
D	Citely-Modernist-Next updated/out/_next/static/chunks/app/auth/callback/page-62745aebdfdb8d4b.js
D	Citely-Modernist-Next updated/out/_next/static/chunks/app/forgot-password/page-62745aebdfdb8d4b.js
D	Citely-Modernist-Next updated/out/_next/static/chunks/app/home/page-d97df63b0fc00888.js
D	Citely-Modernist-Next updated/out/_next/static/chunks/app/layout-1001acc4c2093398.js
D	Citely-Modernist-Next updated/out/_next/static/chunks/app/page-8b9bafac7a5f0579.js
D	Citely-Modernist-Next updated/out/_next/static/chunks/app/privacy/page-df048e2d64b8db72.js
D	Citely-Modernist-Next updated/out/_next/static/chunks/app/reset-password/page-62745aebdfdb8d4b.js
D	Citely-Modernist-Next updated/out/_next/static/chunks/app/signin/page-d1ed97cede6d8726.js
D	Citely-Modernist-Next updated/out/_next/static/chunks/app/verify-email/page-62745aebdfdb8d4b.js
D	Citely-Modernist-Next updated/out/_next/static/chunks/app/workbench/page-8686b8faee03013b.js
D	Citely-Modernist-Next updated/out/_next/static/chunks/framework-4891de286d38ef96.js
D	Citely-Modernist-Next updated/out/_next/static/chunks/main-2a84abe4e2dda471.js
D	Citely-Modernist-Next updated/out/_next/static/chunks/main-app-77261bb54973c6e4.js
D	Citely-Modernist-Next updated/out/_next/static/chunks/pages/_app-7d307437aca18ad4.js
D	Citely-Modernist-Next updated/out/_next/static/chunks/pages/_error-cb2a52f75f2162e2.js
D	Citely-Modernist-Next updated/out/_next/static/chunks/polyfills-42372ed130431b0a.js
D	Citely-Modernist-Next updated/out/_next/static/chunks/webpack-3844d017889aa547.js
D	Citely-Modernist-Next updated/out/_next/static/css/0375e283c1f50ae0.css
D	Citely-Modernist-Next updated/out/_next/static/ro5F1O-_sdDlo3P6GddA0/_buildManifest.js
D	Citely-Modernist-Next updated/out/_next/static/ro5F1O-_sdDlo3P6GddA0/_ssgManifest.js
D	Citely-Modernist-Next updated/out/auth/callback/index.html
D	Citely-Modernist-Next updated/out/auth/callback/index.txt
D	Citely-Modernist-Next updated/out/citely-captions.vtt
D	Citely-Modernist-Next updated/out/citely-demo-poster.jpg
D	Citely-Modernist-Next updated/out/citely-product-demo.mp4
D	Citely-Modernist-Next updated/out/citely.css
D	Citely-Modernist-Next updated/out/citely.js
D	Citely-Modernist-Next updated/out/demo-storage.js
D	Citely-Modernist-Next updated/out/favicon.svg
D	Citely-Modernist-Next updated/out/forgot-password/index.html
D	Citely-Modernist-Next updated/out/forgot-password/index.txt
D	Citely-Modernist-Next updated/out/home/index.html
D	Citely-Modernist-Next updated/out/home/index.txt
D	Citely-Modernist-Next updated/out/index.html
D	Citely-Modernist-Next updated/out/index.txt
D	Citely-Modernist-Next updated/out/privacy/index.html
D	Citely-Modernist-Next updated/out/privacy/index.txt
D	Citely-Modernist-Next updated/out/reset-password/index.html
D	Citely-Modernist-Next updated/out/reset-password/index.txt
D	Citely-Modernist-Next updated/out/signin/index.html
D	Citely-Modernist-Next updated/out/signin/index.txt
D	Citely-Modernist-Next updated/out/studio.html
D	Citely-Modernist-Next updated/out/verify-email/index.html
D	Citely-Modernist-Next updated/out/verify-email/index.txt
D	Citely-Modernist-Next updated/out/workbench/index.html
D	Citely-Modernist-Next updated/out/workbench/index.txt
D	Citely-Modernist-Next updated/package-lock.json
D	Citely-Modernist-Next updated/package.json
D	Citely-Modernist-Next updated/postcss.config.mjs
D	Citely-Modernist-Next updated/public/.nojekyll
D	Citely-Modernist-Next updated/public/citely-captions.vtt
D	Citely-Modernist-Next updated/public/citely-demo-poster.jpg
D	Citely-Modernist-Next updated/public/citely-product-demo.mp4
D	Citely-Modernist-Next updated/public/citely.css
D	Citely-Modernist-Next updated/public/citely.js
D	Citely-Modernist-Next updated/public/demo-storage.js
D	Citely-Modernist-Next updated/public/favicon.svg
D	Citely-Modernist-Next updated/public/studio.html
D	Citely-Modernist-Next updated/reference-modernist/auth.css
D	Citely-Modernist-Next updated/reference-modernist/auth.html
D	Citely-Modernist-Next updated/reference-modernist/auth.js
D	Citely-Modernist-Next updated/reference-modernist/citely.css
D	Citely-Modernist-Next updated/reference-modernist/citely.js
D	Citely-Modernist-Next updated/reference-modernist/demo-storage.js
D	Citely-Modernist-Next updated/reference-modernist/favicon.svg
D	Citely-Modernist-Next updated/reference-modernist/index.html
D	Citely-Modernist-Next updated/reference-modernist/landing.css
D	Citely-Modernist-Next updated/reference-modernist/landing.html
D	Citely-Modernist-Next updated/reference-modernist/landing.js
D	Citely-Modernist-Next updated/reference-modernist/studio.html
D	Citely-Modernist-Next updated/styles/auth.css
D	Citely-Modernist-Next updated/styles/integration.css
D	Citely-Modernist-Next updated/styles/landing.css
D	Citely-Modernist-Next updated/styles/studio.css
D	Citely-Modernist-Next updated/styles/tokens.css
D	Citely-Modernist-Next updated/tsconfig.json
M	Citely-Modernist-Next-Final/.gitignore
M	Citely-Modernist-Next-Final/lib/ranges.mjs
A	Citely-Modernist-Next-Final/lib/upload-poll.mjs
M	Citely-Modernist-Next-Final/package.json
M	Citely-Modernist-Next-Final/playwright.config.ts
M	Citely-Modernist-Next-Final/public/annotations.css
M	Citely-Modernist-Next-Final/public/citely.js
M	Citely-Modernist-Next-Final/scripts/serve-preview.mjs
M	Citely-Modernist-Next-Final/services/api.ts
M	Citely-Modernist-Next-Final/studio-api.ts
M	Citely-Modernist-Next-Final/tests/browser/annotations.spec.ts
A	Citely-Modernist-Next-Final/tests/browser/integrated.spec.ts
A	Citely-Modernist-Next-Final/tests/uploads.test.mjs
M	Citely-Modernist-Next-Final/tests/verify_persistence.py
M	Citely-Modernist-Next-Final/types/api.ts
M	TODO.md
A	docs/CITELY-ANSWER-VALIDATION.md
A	docs/CITELY-CLEANUP-AUDIT.md
A	docs/CITELY-RELIABILITY-EVIDENCE.json
A	docs/CITELY-RELIABILITY-REPORT.md
A	docs/citely-reliability-screenshots/precise-dark.png
A	docs/citely-reliability-screenshots/real-api-citations-Disposable-synopsis.txt.png
A	docs/citely-reliability-screenshots/real-api-legacy-highlight.png
A	docs/citely-reliability-screenshots/real-api-upload-no-refresh.png
A	scripts/citely_test_server.py
A	scripts/diagnose_citely.py
A	scripts/probe_deployed_upload.cjs
A	scripts/verify_citely_answers.cjs
A	tests/test_answer_validation.py
M	tests/test_citations.py
M	tests/test_citely_integration.py
M	tests/test_guardrails.py
A	tests/test_product_reliability.py
```
