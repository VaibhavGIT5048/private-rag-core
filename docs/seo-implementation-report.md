# Citely technical SEO / AEO / GEO foundation

## Product screenshot follow-up

How it works now shows the file library and a selected citation; Document chat shows a conversation beside its source; Source citations shows the precise selected passage; About shows the source, conversation and working notes. Eight 1600×1000 JPEG assets provide four scenes in both themes (about 1.3 MiB total). Pages display only the matching theme, reserve image dimensions, lazy-load screenshots, provide descriptive alt text and link to the full-size image.

Screenshots are captures of the actual local frontend with fictional community-garden documents and sample API responses. Captions identify sample documents. No private synopsis, actual account, external model call or real user history was used or published. The capture script is `scripts/capture-product-screenshots.mjs`; its network interception serves sample responses and prevents external account requests.

Screenshot additions do not change product behavior or the homepage. The existing card remains a static PNG; these screenshots are separate JPEG assets. They are local review work and have not been pushed or deployed.

Validation for this follow-up: 28 unit tests, typecheck and all four isolated builds passed. The artifact/browser inspection passed 26 metadata-page checks, 30 page previews and eight no-JavaScript checks. Visible screenshots were checked for matching theme, successful 1600×1000 image loading, descriptive alt text and matching full-size links at desktop, tablet and mobile widths. Preview assets are in `/tmp/citely-product-page-previews/`; fresh exports are in `/var/folders/xh/gvmxqb794rx506jkcf5qzjhh0000gn/T/citely-seo-preview-Px2Rlh/`.

## Header follow-up — current local revision

The homepage, Privacy, How it works, Document chat, Source citations and About now share `MarketingHeader` and the homepage's SVG `ThemeButton`. The information pages no longer inherit the workspace connection indicator or its text moon/sun icon. Product, How it works and Questions retain their homepage anchors. A native Learn disclosure adds the four information pages to top navigation; Privacy remains in the footer.

At narrow widths the main navigation occupies a second header row so theme, login and signup controls remain usable without horizontal overflow. The disclosure supports keyboard activation, Escape with focus return, outside-click dismissal and closing after navigation. This follow-up changes the earlier footer-only navigation decision; no workspace/auth behavior was changed.

Validation: 28 unit tests, typecheck, four fresh builds, 25 browser tests passed (five API-fixture tests still skipped), 26 production/dev metadata-page checks, 30 screenshots and eight no-JavaScript content checks. The four new browser tests exercise all six public pages at 1440/768/390/320px, including theme persistence across reload, single-header rendering, no connection indicator, SVG control, keyboard dismissal and navigation.

Latest artifacts: `/var/folders/xh/gvmxqb794rx506jkcf5qzjhh0000gn/T/citely-seo-preview-Y6BLTu/`. Updated screenshots: `/tmp/citely-header-previews/`. Local previews: http://127.0.0.1:4176/ and http://127.0.0.1:4175/dev/ while their servers are running. Earlier Lighthouse and external-validator results below predate this header follow-up and were not rerun for it. No push or deployment was performed.

## 1. Outcome and review boundary

Implemented locally on `feat/citely-seo-aeo-geo-foundation`, based on develop `68448821c2995ab5ecc183be23e84856d3287b40`. Implementation commit: `db622fe42d5349d9abc381cc9e184daf0ec0fb4c`. The authoritative app is `Citely-Modernist-Next-Final/`.

Four public pages, unique metadata, absolute canonicals, Open Graph/Twitter tags, server-rendered structured data, static robots/sitemap and a reproducible PNG are ready for review. The approved layout and workspace behavior remain in place; visible homepage changes are the beta eyebrow, product definition and footer links.

**No push, merge, deployment, DNS change, indexing request or external account connection was performed.** External validators received only public marketing HTML in code-input mode. Local commits do not publish the changes.

## 2. Current production audit — 20 September 2026

| Check | Observed result |
| --- | --- |
| Production root | HTTP 200 |
| Live robots.txt / sitemap.xml | Both HTTP 404; this work is not deployed |
| Remote main | `01072e49c1710ae5b0ddda1a92cd72a4482bf4b2` |
| Remote develop | `68448821c2995ab5ecc183be23e84856d3287b40` |
| Latest successful Pages run inspected | [35475163791](https://github.com/VaibhavGIT5048/private-rag-core/actions/runs/35475163791) |
| Production source in that run's checkout log | `01072e4` |
| Dev source in that run's checkout log | `9674cbb`; subsequent `6844882` is documentation-only |
| Production backend image | `ghcr.io/vaibhavgit5048/private-rag-core-api:01072e49c1710ae5b0ddda1a92cd72a4482bf4b2` |
| Production ready revision | `rag-api--0000012` |

The live production `citely.js` SHA-256 is `565759677f71442b750ecaed1b9f5aa31f30e2e819d372785885e824cfe07b7a`, exactly matching remote-main source. Live dev SHA-256 is `ab94cb604054dad889dbaa51a4dae50c5c6a2b247c7f86c787ff7233a0c3b228`, matching develop.

**Production is current with remote main, but not with develop.** The recent citation, annotation, upload-status and answer-validation fixes have not been promoted to production. This is supported by deployment checkout logs, backend image tags and public asset hashes; an authenticated production query was not performed.

## 3. Root, dev and deployment configuration

The existing Pages workflow builds production from main and dev from develop, then publishes one combined artifact. A develop push republishes production from unchanged main. The current workflow does not trigger on a main push.

`deploy.config.mjs` is the shared normalization/validation source used by Next and the studio bundle builder. It:

- Accepts only absolute HTTP(S) site URLs, without credentials, query or fragment.
- Normalizes root/trailing slashes and rejects malformed base paths, dot segments, repeated internal slashes and conflicting BASE_PATH/NEXT_PUBLIC_BASE_PATH values.
- Checks the URL pathname against the normalized deployment path.
- Rejects conflicting SITE_URL/NEXT_PUBLIC_SITE_URL values.
- Defaults a missing site URL to `https://citelyapp.tech` plus the normalized base path. With all variables absent, the build is production-shaped; with only BASE_PATH=/dev, it is a noindex dev build.
- Rejects invalid boolean strings and an explicit noindex=false for non-root deployments.

Resolved values are supplied consistently to both browser builds; `config.ts` itself is unchanged. Its historical github.io fallback remains a latent cleanup item for any future build path that bypasses this validated configuration.

## 4. Changed files

```text
Citely-Modernist-Next-Final/app/about/page.tsx
Citely-Modernist-Next-Final/app/auth/callback/page.tsx
Citely-Modernist-Next-Final/app/features/document-chat/page.tsx
Citely-Modernist-Next-Final/app/features/source-citations/page.tsx
Citely-Modernist-Next-Final/app/forgot-password/page.tsx
Citely-Modernist-Next-Final/app/home/layout.tsx
Citely-Modernist-Next-Final/app/how-it-works/page.tsx
Citely-Modernist-Next-Final/app/icon.svg
Citely-Modernist-Next-Final/app/layout.tsx
Citely-Modernist-Next-Final/app/page.tsx
Citely-Modernist-Next-Final/app/privacy/layout.tsx
Citely-Modernist-Next-Final/app/reset-password/page.tsx
Citely-Modernist-Next-Final/app/robots.ts
Citely-Modernist-Next-Final/app/signin/page.tsx
Citely-Modernist-Next-Final/app/sitemap.ts
Citely-Modernist-Next-Final/app/verify-email/page.tsx
Citely-Modernist-Next-Final/app/workbench/layout.tsx
Citely-Modernist-Next-Final/components/ContentPage.tsx
Citely-Modernist-Next-Final/components/Landing.tsx
Citely-Modernist-Next-Final/components/Marketing.tsx
Citely-Modernist-Next-Final/components/StructuredData.tsx
Citely-Modernist-Next-Final/deploy.config.mjs
Citely-Modernist-Next-Final/lib/faq.ts
Citely-Modernist-Next-Final/lib/seo-data.mjs
Citely-Modernist-Next-Final/lib/seo.ts
Citely-Modernist-Next-Final/next.config.ts
Citely-Modernist-Next-Final/public/og-default.png
Citely-Modernist-Next-Final/public/studio.html
Citely-Modernist-Next-Final/scripts/build-og-image.mjs
Citely-Modernist-Next-Final/scripts/build-seo-previews.mjs
Citely-Modernist-Next-Final/scripts/build-studio.mjs
Citely-Modernist-Next-Final/scripts/verify-seo-previews.mjs
Citely-Modernist-Next-Final/tests/seo.test.mjs
tests/test_marketing_format_claims.py
TODO.md
docs/analytics-setup.md
docs/deploy-workflow.patch
docs/seo-implementation-report.md
docs/seo-promotion-scope.md
```

No application backend code, auth/session logic, citation logic, upload logic, notes logic, stylesheet architecture or active workflow file was changed. One backend test file was added to prove format-processing claims. `scripts/build-studio.mjs` now uses the shared deployment configuration; its bundling behavior is otherwise unchanged.

## 5. Metadata

Five indexable production pages have distinct titles/descriptions and self-canonicals. Each has matching absolute OG URLs and a 1200×630 static PNG; Twitter uses summary_large_image. Dev URLs include /dev exactly once. Private routes receive their own canonical and noindex directives.

Absolute URL helpers make the chosen deployment composition explicit. No claim is made that metadataBase cannot compose correct URLs. The static PNG is an implementation choice; no blanket claim is made that ImageResponse always requires a runtime.

The existing icon was retained with its accent aligned to #e52b15.

## 6. Structured data

Homepage: Organization, WebSite, WebApplication and FAQPage. Organization is referenced by the WebSite publisher. Both feature pages have BreadcrumbList markup. Server components emit the JSON-LD, escape less-than signs and use absolute URLs.

Visible FAQ and JSON-LD share `lib/faq.ts`; emitted content is checked for exact question/answer parity. No offers, ratings, reviews, invented customers or sameAs identifiers were added. FAQ markup mirrors visible content; no ranking or AEO/GEO benefit is promised. Google's [2023 announcement](https://developers.google.com/search/blog/2023/08/howto-faq-changes) restricted FAQ rich-result visibility; do not interpret valid markup as a rich-result entitlement.

**VideoObject deferred.** Historical successful Pages runs were inspected, including 35440758314 and 35465313920. Their logs demonstrate video publication under dev while their production checkout remained older; these do not establish the earliest production publication. A source commit date was not substituted for uploadDate. No VideoObject is emitted until publication evidence is approved.

## 7. Sitemap membership

Production contains only:
`/`, `/how-it-works/`, `/features/document-chat/`, `/features/source-citations/`, `/about/`.

Privacy approval and accuracy have not been established. An older integration document describes a policy as approved, but that is not sufficient evidence of owner approval of this current text. The page is retained with noindex and excluded from the sitemap.

No lastmod, priority or changefreq is emitted. No full-history checkout was added.

## 8. Noindex routes

Both builds: /privacy/, /signin/, /forgot-password/, /reset-password/, /verify-email/, /auth/callback/, /home/, /workbench/ and /studio.html.

Every public page is also noindex in dev. Root robots leaves these URLs crawlable so engines can see noindex. Private data protection remains authentication and owner-scoped APIs, not robots directives. Static shells do not contain account documents, chat history or notes.

## 9. Complete robots output

Production:
```text
User-Agent: *
Allow: /

Sitemap: https://citelyapp.tech/sitemap.xml
```

Dev:
```text
User-Agent: *
Disallow: /
```

The dev file is emitted at /dev/robots.txt and is not the origin's authoritative robots file. Page-level noindex is the mechanism that excludes dev when deployed under the production origin. [Google's technical requirements](https://developers.google.com/search/docs/essentials/technical) distinguish crawl blocking from noindex.

## 10. Complete sitemap output

Production:
```xml
<?xml version="1.0" encoding="UTF-8"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
<url><loc>https://citelyapp.tech/</loc></url>
<url><loc>https://citelyapp.tech/how-it-works/</loc></url>
<url><loc>https://citelyapp.tech/features/document-chat/</loc></url>
<url><loc>https://citelyapp.tech/features/source-citations/</loc></url>
<url><loc>https://citelyapp.tech/about/</loc></url>
</urlset>
```

Dev:
```xml
<?xml version="1.0" encoding="UTF-8"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
</urlset>
```

Whitespace in the emitted XML places loc on its own line; membership above is complete.

## 11. Build and artifact validation

Installed Next.js: **15.5.25**. Both metadata routes explicitly export `dynamic = 'force-static'`. Actual builds emitted robots.txt and sitemap.xml successfully. No fallback generation system was needed. [Next sitemap reference](https://nextjs.org/docs/app/api-reference/file-conventions/metadata/sitemap).

All four final builds used fresh isolated source/output directories:
`/var/folders/xh/gvmxqb794rx506jkcf5qzjhh0000gn/T/citely-seo-preview-kpu9HF/`

- production/out — explicit root configuration.
- dev/out — explicit /dev configuration.
- production-default/out — site/base/noindex variables absent.
- dev-default/out — only BASE_PATH=/dev supplied for deployment shape.

Existing out, out-prod and out-dev folders were not overwritten. Dependencies were linked into isolated trees; .next and outputs were newly generated for each build.

All four artifacts were inspected independently: **52 rendered metadata-page checks**, plus four studio shells and their OG/asset responses. Checks passed for public/private robots, canonical and OG URLs, unique indexable titles/descriptions, sitemap membership, empty dev sitemap, absence of lastmod and /dev/dev/, valid JSON-LD/absolute schema URLs, FAQ parity and resolving scripts/styles/icons/images.

## 12. External validators

- **Schema.org: passed for homepage HTML**, submitted through the code-input dialog. It reported 0 errors, 0 warnings and three top-level items (WebSite with nested Organization, WebApplication, FAQPage).
- **Google Rich Results Test: blocked.** Public homepage HTML was submitted in code-input mode. The tool returned “Something went wrong — Log in and try again.” No account was connected and no pass is claimed.
- Feature breadcrumbs were checked locally for valid JSON and absolute URLs; an external validator result for those pages remains deferred.
- No external tool was asked to fetch localhost. Code-input checks are not Googlebot indexing/rendering verification of a future deployment.

## 13. Local Lighthouse and visual checks

Lighthouse 12.8.2, local Python static server, Chromium, default mobile simulation:

| Build / run | Performance | Accessibility | Best practices | SEO |
| --- | ---: | ---: | ---: | ---: |
| Initial revised homepage | 67 | 96 | 96 | 100 |
| Unchanged baseline | 81 | 96 | 96 | 100 |
| Final revised homepage repeat | 77 | 96 | 96 | 100 |

These are local measurements, not production scores or a controlled performance non-regression proof. Revised runs varied: FCP 4.5s then 2.7s; LCP 6.0s then 5.2s. Baseline FCP was 2.1s and LCP 4.7s. Both had zero blocking time and zero layout shift; transfer sizes were approximately 754 KiB revised vs 746 KiB baseline. External font timing and uncompressed local serving affect this test. **Performance comparison remains a follow-up**, rather than claiming the lower scores are harmless or conclusively explained.

Accessibility findings include existing contrast and visible-label/accessible-name mismatches; console errors include unavailable local backend connectivity. Existing render-blocking/font/image/cache findings were recorded rather than changing the approved design or deployment headers.

Thirty primary previews cover all five public pages at 1440, 768 and 390 pixels in light and dark modes. Thirty additional previews verified the missing-variable builds. No horizontal overflow was detected. Theme controls were exercised using the actual marketing `button.mode-switch` selector; `button[data-mode]` belongs to the workspace, not this marketing shell.

New pages have one H1, visible content and no reveal dependencies. Eight primary no-JavaScript checks (four pages, both CSS themes) passed; another eight passed on default-config artifacts. The default light theme is readable when scripts are disabled; dark CSS was also applied by the test harness without running application JS.

Baseline hero crops were inspected, but are **not byte-identical**: tablet eyebrow wrapping shifts the section with the intended BETA text, and paragraph rasterization/crop rounding differs. Existing hero heading markup and stylesheet files are unchanged. No pixel-perfect equivalence claim is made.

Primary screenshot gallery: `/tmp/citely-seo-final-evidence/index.html`.
Machine-readable assertions: `/tmp/citely-seo-final-evidence/results.json`.
Lighthouse and external-validator evidence: `/tmp/citely-seo-evidence/`.
Local final preview while server is running: http://127.0.0.1:4176/.

## 14. Tests run

- `npm --prefix Citely-Modernist-Next-Final test`: **28 passed**, no skips.
- `npm --prefix Citely-Modernist-Next-Final run typecheck`: passed.
- Four isolated `npm run build` runs: passed.
- Existing browser suite against the new local dev export: **21 passed, 5 skipped**. The five require a separately configured real API fixture; no authenticated live-account smoke test is claimed.
- `.venv/bin/python -m unittest discover -s tests -v`: **176 passed in 5.953s**.
- `git diff --check` and `git apply --check docs/deploy-workflow.patch`: passed.
- Initial backend run inside the network-restricted sandbox could not load a public tokenizer dependency; rerunning with that dependency accessible passed. No external generation call was needed.
- A first browser invocation ran before its local server started and failed to connect; the correctly served final run above passed.

Logs are retained under /tmp/citely-seo-*. Reproduce builds with:
```sh
node Citely-Modernist-Next-Final/scripts/build-seo-previews.mjs
node Citely-Modernist-Next-Final/scripts/verify-seo-previews.mjs BUILD_ROOT EVIDENCE_DIR
```
Use the newly printed BUILD_ROOT; the builder uses mkdtemp and never reuses an existing artifact directory.

## 15. Tests added and claim evidence

Four frontend tests exercise normalization/defaults, invalid/conflicting settings, URL composition, sitemap allowlisting and shared FAQ structure. Browser artifact checks also compare the actual emitted FAQ to visible text.

One backend test exercises **actual parse_document processing of TXT, Markdown, JSON and CSV bytes**, checking returned text and CSV column association. Public named-format claims are limited to those paths. Routing-table membership is not presented as processing evidence. PDF, Office and image processing through external services were not newly verified in this SEO task and are not advertised as a verified named-format list. A prior DOCX XML diagnostic is not treated as proof of the production Document Intelligence path.

The 25-document limit exists in the implementation but was omitted from new public copy because this task did not add a behavioral boundary test for it. Citation/annotation/notes statements are supported by the existing passing backend and browser suites. Parser choices are not presented as privacy or data-residency guarantees.

## 16. Remaining content and owner decisions

Deferred: current privacy-policy approval/accuracy, verified video first-publication date, sameAs identifiers, GA4 measurement ID/consent and event policy, external breadcrumb validation, and Google's blocked rich-results check. No fabricated publication date, ratings, customers, pricing, certifications or accuracy claims were added.

Analytics is documentation-only in analytics-setup.md. Neither Analytics nor LangSmith is claimed to be live. Public copy identifies Citely positively through its domain and document-chat purpose; no competitor is mentioned.

## 17. Deployment risks and CI limitation

The feature has not reached either live environment. Current CI checks only the dev build shape; the four-shape artifact verification above is local. Before any promotion, repeat these build/inspection commands on the actual merge result; a future CI change can make them required gates.

The unapplied deploy-workflow.patch adds main as a frontend deployment trigger. It does not add full-history checkout or modify an active workflow. Adopting it requires a separate release review. The current deploy path still has a main-trigger gap until that patch is deliberately applied.

## 18. Complete promotion scope

**A develop-to-main release is not an SEO-only release.** Before this feature, remote main..develop already contained 11 commits and 162 changed paths (1,843 insertions / 17,455 deletions), including the old export cleanup and substantive backend/frontend fixes.

See seo-promotion-scope.md for the complete pre-feature commit/file inventory. A future release reviewer must inspect the entire then-current develop-to-main diff, including deletions, authentication/security-sensitive interactions, migrations/configuration and backend behavior. Recompute after merge; do not approve production from this feature's diff alone.

## 19. Future deployment sequence — not executed

1. Review this local feature, resolve required checks, then explicitly authorize publishing/merging it into develop. The existing workflow updates /dev/ while rebuilding root from unchanged main. Review the resulting dev deployment.
2. Review the **complete** develop-to-main diff and required checks on the actual merge result, then explicitly authorize the production promotion. Production backend rollout is a separate workflow and must also be reviewed.
3. With the current frontend workflow, a main merge alone does not publish Pages: explicitly dispatch deploy-frontend.yml (or an authorized develop push) after main is updated. If the prepared main-trigger patch is separately approved/applied, verify its trigger behavior instead.
4. Verify HTTPS pages, assets, canonicals, noindex, root robots/sitemap and backend readiness on the deployed revisions. Do not treat a green workflow alone as publication evidence.

## 20. Future Search Console steps — not executed

After the approved production deployment:
1. Confirm the correct verified citelyapp.tech property and inspect the deployed root.
2. Submit https://citelyapp.tech/sitemap.xml.
3. Request indexing for https://citelyapp.tech/.
4. Inspect video indexing if publication evidence and eligible markup have been approved; do not expect the deferred VideoObject to exist in this release.
5. Monitor the Pages report for public discovery and dev/private exclusion, and investigate actual crawl/indexing errors.

These are owner release instructions only. No DNS, Search Console, indexing or account action was performed.
