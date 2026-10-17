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

## Detailed execution plan

### Phase 0: Review the dev release

**Owner:** Product owner and engineering
**When:** Before production promotion
**Goal:** Confirm that the public claims and user experience are ready to
publish.

1. Open every dev URL listed in the deployment section.
2. Read each page as a first-time visitor. Confirm that the first paragraph
   answers the page's question without requiring JavaScript.
3. Check desktop and mobile layouts.
4. Follow every internal link and confirm that it reaches the intended page.
5. Confirm that product wording accurately reflects the current beta product.
6. Specifically check that the pages do not promise:
   - Perfect accuracy
   - Hallucination-free answers
   - Complete document extraction
   - Security certifications
   - Pricing or availability that has not been published
7. Confirm that private routes are not linked from public GEO content.
8. Record any wording changes as a separate review commit. Do not edit
   production directly.

### Phase 1: Promote to production

**Owner:** Repository maintainer
**Goal:** Publish the approved GEO content at the canonical domain.

1. Confirm that the GEO commit and handoff documentation are present on
   `develop`.
2. Review the complete `origin/develop..origin/main` and
   `origin/main..origin/develop` differences before merging. The promotion
   must not accidentally include unrelated work.
3. Confirm that `PROJECT_DOCUMENTATION.txt` is not part of the intended GEO
   promotion unless separately reviewed.
4. Merge the approved development changes into `main` using the repository's
   normal pull-request process.
5. Wait for the production frontend workflow to complete successfully.
6. Record the production commit SHA and deployment workflow URL in this file.
7. Do not submit URLs to search engines until the production smoke checks pass.

### Phase 2: Run production smoke checks

**Owner:** Engineering
**Goal:** Ensure crawlers and users see the intended canonical site.

Check these response-level properties:

1. `https://citelyapp.tech/robots.txt` returns successfully and allows public
   marketing and documentation pages.
2. `https://citelyapp.tech/sitemap.xml` returns successfully and contains the
   five GEO pages.
3. `https://citelyapp.tech/llms.txt` returns successfully as plain text.
4. Each GEO page returns successfully without requiring client-side
   rendering.
5. Each page has:
   - One useful title
   - A distinct meta description
   - An absolute canonical URL on `citelyapp.tech`
   - Open Graph metadata
   - Twitter card metadata
   - `index, follow` directives
6. The homepage and public documentation pages remain reachable.
7. Sign-in, workspace, admin, password-reset, and other private pages remain
   excluded from the sitemap and are not accidentally indexed.
8. JSON-LD parses successfully and does not contain malformed JSON or private
   URLs.
9. The production site does not accidentally retain the dev `noindex` setting.
10. Check the browser console and server response for broken asset, font, or
    image requests.

Save the checked URLs, timestamp, production SHA, and any failures in the
release record.

### Phase 3: Configure Google Search Console

**Owner:** Site owner
**Requirement:** Authenticated Google account and domain verification
**Goal:** Make the canonical production site discoverable and measurable.

1. Add `citelyapp.tech` as a Domain property where possible. A Domain
   property covers protocol and subdomain variations; a URL-prefix property
   is an alternative if DNS verification is not available.
2. Complete ownership verification through DNS or another supported method.
3. Submit exactly:

   ```text
   https://citelyapp.tech/sitemap.xml
   ```

4. Use URL Inspection for:
   - `https://citelyapp.tech/`
   - `/ai-document-question-answering/`
   - `/document-chat-source-citations/`
   - `/evidence-grounded-research-assistant/`
   - `/verify-ai-answers/`
   - `/rag-vs-chatbot/`
   - `/documentation/`
5. Request indexing for the homepage and the most important public pages.
   Requesting indexing is a signal, not a guarantee or a replacement for
   crawlable content.
6. Check the Page Indexing report for blocked URLs, duplicate canonicals,
   crawled-but-not-indexed pages, and server errors.
7. Check Enhancements and Core Web Vitals reports as data becomes available.
8. Review Search results after data accumulates. Record queries, impressions,
   clicks, average position, and pages receiving traffic.

Do not submit dev URLs. They are intentionally noindex and are only for
review.

### Phase 4: Configure Bing Webmaster Tools

**Owner:** Site owner
**Requirement:** Authenticated Microsoft account and domain verification
**Goal:** Add a second crawl and search measurement source.

1. Add and verify `citelyapp.tech`.
2. Submit:

   ```text
   https://citelyapp.tech/sitemap.xml
   ```

3. Inspect the homepage and GEO pages.
4. Review crawl errors, blocked resources, indexing status, and search
   queries.
5. If the account supports IndexNow, enable it only after confirming the
   production URLs are final. IndexNow can notify participating engines of
   changes but does not guarantee indexing or ranking.

### Phase 5: Establish the AI visibility baseline

**Owner:** Product and marketing
**Goal:** Measure accurate product understanding, not just brand mentions.

1. Run the baseline prompts in a fresh session on each available platform:
   Google Search, Google AI features where available, Gemini, ChatGPT with
   browsing/search, Perplexity, and Claude web search where available.
2. Run the prompts without adding a leading description of Citely. This
   prevents the test from measuring information supplied by the tester.
3. Repeat each prompt at least twice on different dates because AI answers
   can vary by time, location, model, and search context.
4. Record:
   - Date and platform
   - Exact prompt
   - Whether Citely was mentioned
   - Whether `citelyapp.tech` was linked
   - Description accuracy
   - Citely features claimed
   - Unsupported claims or omissions
   - Competitors mentioned
   - Cited sources
   - Screenshot or transcript reference
5. Classify results as:
   - Accurate and cited
   - Accurate but uncited
   - Mentioned with incorrect facts
   - Not mentioned
   - Confused with another product
6. Do not repeatedly prompt systems to mention Citely or treat one response as
   proof of visibility.

### Phase 6: Build independent authority

**Owner:** Product, engineering, and marketing
**Goal:** Give search engines and AI systems trustworthy sources beyond
Citely's own website.

Prioritize useful, technically specific references:

1. Publish a technical article explaining how Citely connects answers to
   document passages.
2. Publish a transparent product launch or beta announcement.
3. Add a clear GitHub project overview that links to the canonical site.
4. Publish a case study using fictional or permissioned documents and label
   examples accurately.
5. Share genuine engineering lessons about retrieval, citation validation,
   document extraction, or source viewers.
6. Seek legitimate mentions from project, hackathon, community, academic, or
   industry pages where Citely is actually relevant.
7. Keep the product name, domain, description, logo, and beta status
   consistent across every profile.

Avoid paid link schemes, fake reviews, automated directory spam, copied
articles, keyword stuffing, and fabricated customer or performance claims.

### Phase 7: Operate and improve GEO monthly

**Owner:** Product and engineering
**Goal:** Keep public facts accurate as Citely changes.

Every month:

1. Run the AI visibility prompt set again.
2. Review Google and Bing query data.
3. Identify questions where the product is misunderstood.
4. Improve the page that should answer that question rather than creating
   duplicate pages.
5. Check that page metadata, structured data, sitemap entries, and
   `/llms.txt` still match the product.
6. Remove or revise stale claims.
7. Record changes, deployment SHA, and validation results.
8. Re-run the production smoke checks after every SEO/content deployment.

Every quarter:

1. Review the public route inventory.
2. Check for broken links and redirect chains.
3. Reassess whether private or beta-only information is exposed.
4. Review independent references for accuracy.
5. Compare branded search demand, organic visits, AI citations, and
   conversion quality against the previous quarter.

## Completion criteria

The GEO rollout is complete for a release when all of the following are true:

- Approved GEO pages are on production.
- Production robots and sitemap responses are healthy.
- Production canonical and indexing directives are correct.
- Google Search Console ownership and sitemap submission are complete.
- Bing Webmaster Tools ownership and sitemap submission are complete.
- A baseline AI visibility record exists.
- At least one independent, legitimate reference points to the canonical
  Citely domain.
- The owner has recorded the production SHA and deployment result.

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
