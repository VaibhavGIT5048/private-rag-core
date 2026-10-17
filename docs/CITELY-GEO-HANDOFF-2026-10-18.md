# Citely GEO implementation and dev handoff

**Date:** 18 October 2026  
**Scope:** Generative Engine Optimization (GEO) foundation for Citely  
**Repository:** `VaibhavGIT5048/private-rag-core`  
**Production domain:** <https://citelyapp.tech/>  
**Dev domain:** <https://dev.citelyapp.tech/>

## Executive summary

Citely's first GEO foundation has been implemented, tested, committed, and
deployed to the dev environment. The work improves how public search engines
and AI systems can understand Citely's product, capabilities, limitations, and
documentation.

Production has **not** been changed by this work. The frontend deployment
workflow builds production from `main` and dev from `develop`. The GEO changes
were pushed to `develop` only.

The dev environment intentionally sends `noindex` signals. It is for review and
must not be submitted to Google Search Console, Bing Webmaster Tools, or used
as Citely's canonical public source.

## Changes made

### 1. Added an AI-readable product knowledge surface

Added:

- [`Citely-Modernist-Next-Final/app/llms.txt/route.ts`](../Citely-Modernist-Next-Final/app/llms.txt/route.ts)

The generated `/llms.txt` content includes:

- Citely's product definition
- The `Grounded answers, cited.` positioning
- Core capabilities
- Beta status
- Evidence and citation limitations
- Links to authoritative public pages
- Guidance against inventing unsupported product claims

The file does not link to private routes such as sign-in, workspace, or
private account pages.

`llms.txt` is an additional machine-readable information surface. It does not
guarantee inclusion in ChatGPT, Gemini, Google AI Overviews, Perplexity, or
other AI systems.

### 2. Added five public GEO content pages

The following pages were added:

- [`/ai-document-question-answering/`](../Citely-Modernist-Next-Final/app/ai-document-question-answering/page.tsx)
- [`/document-chat-source-citations/`](../Citely-Modernist-Next-Final/app/document-chat-source-citations/page.tsx)
- [`/evidence-grounded-research-assistant/`](../Citely-Modernist-Next-Final/app/evidence-grounded-research-assistant/page.tsx)
- [`/verify-ai-answers/`](../Citely-Modernist-Next-Final/app/verify-ai-answers/page.tsx)
- [`/rag-vs-chatbot/`](../Citely-Modernist-Next-Final/app/rag-vs-chatbot/page.tsx)

These pages answer common product and educational questions directly:

- What AI document question answering is
- How document chat with citations works
- How Citely supports evidence-grounded research
- How to verify AI answers against source documents
- How retrieval-augmented document chat differs from a general chatbot

The content deliberately avoids unsupported promises such as “hallucination
free,” guaranteed accuracy, certifications, or guaranteed AI-search inclusion.

### 3. Expanded structured data

Updated [`ContentPage.tsx`](../Citely-Modernist-Next-Final/components/ContentPage.tsx)
so public content pages emit:

- `WebPage` structured data
- `BreadcrumbList` structured data
- A relationship to the Citely `WebSite`

### 4. Expanded sitemap coverage

Updated [`lib/seo-data.mjs`](../Citely-Modernist-Next-Final/lib/seo-data.mjs)
to include the five new public GEO pages in `PUBLIC_ROUTES`.

This makes them eligible for the generated production sitemap while keeping
private routes excluded.

### 5. Added regression tests

Updated [`tests/seo.test.mjs`](../Citely-Modernist-Next-Final/tests/seo.test.mjs)
to verify:

- The GEO knowledge surface exists
- The knowledge surface includes capabilities and limitations
- Private routes are not exposed through it
- The new public routes are represented in the sitemap allowlist
- Public content pages contain `WebPage` and breadcrumb relationships

## Validation completed

Validation was run from
`Citely-Modernist-Next-Final/`.

- Frontend unit tests: **88 passed**
- TypeScript typecheck: **passed**
- Production frontend build: **passed**
- `git diff --check`: **passed**
- Static build generated all five new pages and `/llms.txt`

The local build displayed warnings about the optional macOS SWC binary, but
Next.js compiled successfully and exported the application.

## Commits and deployment

### GEO implementation commit

```text
41698a6 Add GEO discovery and answer pages
```

This commit contains the GEO source, sitemap, structured-data, and test
changes listed above.

### Dev branch update

```text
3918443 Merge remote-tracking branch 'origin/develop' into fix/signup-tagline-open-signup
```

The `develop` branch was updated to this commit and pushed to GitHub.

### Frontend deployment

The frontend deployment workflow completed successfully for commit
`3918443543440b87773dc83245d2ab033f38fdb9`.

Deployment workflow run:

- <https://github.com/VaibhavGIT5048/private-rag-core/actions/runs/39067088634>

The dev review URLs are:

- <https://dev.citelyapp.tech/llms.txt>
- <https://dev.citelyapp.tech/ai-document-question-answering/>
- <https://dev.citelyapp.tech/document-chat-source-citations/>
- <https://dev.citelyapp.tech/evidence-grounded-research-assistant/>
- <https://dev.citelyapp.tech/verify-ai-answers/>
- <https://dev.citelyapp.tech/rag-vs-chatbot/>
- <https://dev.citelyapp.tech/sitemap.xml>
- <https://dev.citelyapp.tech/robots.txt>

## Production status

The GEO changes are **not on production**.

Reason:

- Production is built from `main`
- The GEO changes were pushed to `develop`
- No merge or promotion to `main` was performed

The unrelated existing modification to
[`PROJECT_DOCUMENTATION.txt`](../PROJECT_DOCUMENTATION.txt) was intentionally
not included in the GEO commit.

## Next steps after production promotion

These steps should be performed only after the GEO pages are reviewed and
approved on dev:

1. Promote the approved GEO commit to `main`.
2. Wait for the production frontend deployment to complete.
3. Verify:
   - <https://citelyapp.tech/robots.txt>
   - <https://citelyapp.tech/sitemap.xml>
   - <https://citelyapp.tech/llms.txt>
   - All five production GEO pages
4. Confirm production pages have:
   - Absolute `citelyapp.tech` canonical URLs
   - `index, follow` behavior
   - Correct Open Graph and Twitter metadata
   - Valid structured data
5. Verify ownership of `citelyapp.tech` in Google Search Console.
6. Submit:

   ```text
   https://citelyapp.tech/sitemap.xml
   ```

7. Request indexing for the homepage, GEO pages, and documentation overview.
8. Verify the domain in Bing Webmaster Tools and submit the same sitemap.
9. Start a baseline AI visibility record across Google Search, Gemini,
   ChatGPT with browsing, Perplexity, and other available search-enabled AI
   systems.

Google Search Console and Bing Webmaster Tools require account or domain
ownership verification. Those account actions cannot be completed from this
repository without the site owner's authenticated session.

## AI visibility baseline prompts

Use the same prompts periodically and record whether Citely appears, whether
the description is accurate, and whether the official URL is cited:

1. What is Citely?
2. Which tools let me chat with documents and inspect source citations?
3. What is an evidence-grounded document chatbot?
4. How can I verify an AI answer against a PDF?
5. What tools support questions across multiple files?
6. What is the difference between RAG and an ordinary chatbot?
7. Which document-chat tools show the source passage behind an answer?
8. Is Citely suitable for reviewing business documents?
9. What are Citely's limitations?
10. What is Citely's official website?

Track:

- Whether Citely is mentioned
- Whether the product description is accurate
- Whether `https://citelyapp.tech/` is cited
- Which sources the AI system uses
- Whether unsupported claims are made
- Which competitors or alternative products appear

## Important operating notes

- Dev remains intentionally `noindex`.
- Do not submit dev URLs to search engines.
- Do not treat `/llms.txt` as a guarantee of AI-model inclusion.
- Do not publish unsupported claims about accuracy, security, pricing, or
  certifications.
- Build independent authority through useful technical articles, legitimate
  launch announcements, documentation, and third-party references.
