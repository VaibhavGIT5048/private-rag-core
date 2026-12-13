// Captures the landing page's format tour from the real workspace with fictional sample data: Word, Excel and PowerPoint
// from the bundled demo (demo.html), and a PDF through the real PDF viewer with a mocked API (as tests/browser/viewer-pdf
// does). Never reads a user account. Run against a CI-style build served by scripts/serve-preview.mjs:
//   PREVIEW_PORT=4190 node scripts/serve-preview.mjs & PREVIEW_URL=http://127.0.0.1:4190/dev/ node scripts/capture-format-tour.mjs
import { chromium, expect } from '@playwright/test';
import { mkdir } from 'node:fs/promises';

const preview = process.env.PREVIEW_URL || 'http://127.0.0.1:4175/dev/';
const output = new URL('../public/original/assets/product-screenshots/', import.meta.url);
await mkdir(output, {recursive: true});
// Capture-only tidying: the tutorial bubble, toasts and the demo's "usage unknown" line (it has no account to ask).
const tidy = '*,*::before,*::after{animation:none!important;transition:none!important;caret-color:transparent!important}'
  + '#toast,.ct-root,.ct-pill{display:none!important}';

// A two-page fictional proposal, printed to PDF by the browser itself so the text layer is real.
const PAGES = [
  'RIVERSIDE GARDEN PROPOSAL\nA shared garden for the Riverside neighbourhood.\nThe garden will open in October. Volunteers will meet every Saturday morning.\nInstall six rain barrels by the shed to collect water for the raised beds.\nThe first season needs twelve volunteers, each giving four hours a month.',
  'BUDGET\nThe team requests $2,050 in total: seeds $1,200, rain barrels $540 and signs $310.\nPurchases are recorded in Materials.xlsx.',
];
const QUOTE = 'Install six rain barrels by the shed to collect water for the raised beds.';

async function makePdf(browser) {
  const page = await browser.newPage();
  await page.setContent(`<style>body{font:15px/1.6 Georgia,serif;margin:64px 72px;color:#111}h1{font:600 22px Georgia;letter-spacing:.02em}section{page-break-after:always}</style>`
    + PAGES.map(p => { const [h, ...lines] = p.split('\n'); return `<section><h1>${h}</h1>${lines.map(l => `<p>${l}</p>`).join('')}</section>`; }).join(''));
  const pdf = await page.pdf({format: 'Letter'});
  await page.close();
  return pdf;
}

async function mockApi(page, pdf) {
  const span = (pageIndex, quote) => { const s = PAGES[pageIndex].indexOf(quote); return {page_char_start: s, page_char_end: s + quote.length, quote}; };
  const sources = [{citation_id: 'barrels', document_id: 'doc1', evidence_role: 'cited', page: 1, content: QUOTE, extraction_version: 'v1', ...span(0, QUOTE)}];
  await page.addInitScript(() => {
    localStorage.setItem('rag.user', JSON.stringify({id: 'sample-owner', email: 'demo@example.com', acceptedPrivacyVersion: '1.4'}));
  });
  await page.route(/127\.0\.0\.1:8000|localhost:8000/, async route => {
    const req = route.request(), p = decodeURIComponent(new URL(req.url()).pathname), m = req.method();
    const json = (data, status = 200) => route.fulfill({status, contentType: 'application/json', body: JSON.stringify(data)});
    if (p === '/health' || p === '/ready') return json({status: 'ok', ready: true, readiness: 'ready'});
    if (p === '/warmup') return json({status: 'warm'});
    if (p === '/catalog') return json({mode: 'legacy', migration: 'pending', error: null});
    if (p === '/workspace/allowance') return json({workspace: {id: 'u1', name: 'Personal', kind: 'personal'}, plan: {id: 'free', name: 'Free'},
      questions: {day: {used_percent: 12, resets_at: '2026-12-13T18:30:00Z'}, week: {used_percent: 8, resets_at: '2026-12-14T18:30:00Z'}},
      documents: {used: 3, limit: 10}, pages: {used: 12, limit: 300}, storage: {used_mb: 4, limit_mb: 100}, questions_per_document: {limit: 10},
      members: {limit: 1}, upgrade: {payments: false, interest_form: true}});
    if (p === '/me') return json({id: 'sample-owner', email: 'demo@example.com', status: 'approved', is_admin: false, privacy_policy_accepted: true, accepted_privacy_policy_version: '1.4'});
    if (p === '/me/usage') return json({limited: false});
    if (p === '/me/workspaces') return json({workspaces: [], invitations: []});
    if (p === '/me/presence') return route.fulfill({status: 204});
    if (p === '/documents') return json([{id: 'doc1', filename: 'Garden proposal.pdf', pages: 2, ingested_at: '2026-12-01', has_original: true, original_compatible: true}]);
    if (p.endsWith('/doc1/file')) return route.fulfill({status: 200, contentType: 'application/pdf', body: pdf});
    if (p.endsWith('/pages')) return json(PAGES.map((text, i) => ({page: i + 1, text, extraction_version: 'v1'})));
    if (p.endsWith('/turns')) return json([]);
    if (p.endsWith('/history')) return json([{id: 'q1', question: 'How many rain barrels do we need?',
      answer: 'The garden needs six rain barrels, installed by the shed to collect water for the raised beds.', sources, created_at: '2026-12-01T09:00:00Z'}]);
    if (p.startsWith('/state/catalog')) return json(m === 'PUT' ? {revision: 2, updated: 'now'} : {value: {orgs: [{id: 'personal', name: 'Personal', spaces: [{id: 'org', name: 'Riverside Garden', folders: [], docs: [
      {id: 'doc1', name: 'Garden proposal.pdf', status: 'Ready', folder: null, pages: 2}]}]}]}, revision: 1});
    if (p.startsWith('/state/')) return json(m === 'PUT' ? {revision: 1, updated: 'now'} : {value: null, revision: 0});
    if (p.endsWith('/annotations')) return json([]);
    if (p.endsWith('/notes/versions')) return json([]);
    if (p.endsWith('/notes')) return json({conversation_id: 'org:doc1', workspace_id: 'org', content: 'Six barrels by the shed. Check the price in Materials.xlsx.', revision: 1});
    if (p.endsWith('/outline')) return json({sections: [], attachments: []});
    return json({detail: 'unexpected ' + p}, 404);
  });
}

async function settle(page, name, theme) {
  await page.addStyleTag({content: tidy});
  // The demo has no account, so it cannot know its usage: its "usage unknown" line is left out of the picture.
  await page.evaluate(() => {
    const walk = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    while (walk.nextNode()) if (walk.currentNode.textContent.includes('Usage unknown')) walk.currentNode.parentElement.style.visibility = 'hidden';
  });
  await page.mouse.move(1590, 990);                       // no hover card left over from the click
  await page.waitForTimeout(600);
  await page.evaluate(async () => { await document.fonts.ready; await new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r))); });
  await page.screenshot({path: new URL(`tour-${name}-${theme}.jpg`, output).pathname, type: 'jpeg', quality: 82});
}

const browser = await chromium.launch();
try {
  const pdf = await makePdf(browser);
  for (const theme of ['light', 'dark']) {
    const fresh = async () => {
      const page = await browser.newPage({viewport: {width: 1600, height: 1000}, deviceScaleFactor: 1, reducedMotion: 'reduce'});
      await page.addInitScript(mode => { localStorage.setItem('citely.tutorial.seen', '1'); localStorage.setItem('citely-modernist-mode', mode); }, theme);
      return page;
    };
    // Word: the annual report, its revenue answer opened on the cited sentence.
    let page = await fresh();
    await page.goto(new URL('demo.html', preview).href);
    await page.locator('[data-open=annual]').first().click();
    await expect(page.locator('.original-docx section.docx').first()).toBeVisible();
    await page.getByRole('button', {name: 'Revenue growth', exact: true}).click();
    await page.locator('.citation-links button').nth(0).click();
    await expect(page.locator('.original-docx mark.current-citation')).toBeVisible();
    await settle(page, 'word', theme); await page.close();
    // Excel: the cash flow model, the cash position answer opened on its cells.
    page = await fresh();
    await page.goto(new URL('demo.html?desk=cash&space=org', preview).href);
    await expect(page.locator('.original-xlsx')).toBeVisible();
    await page.getByRole('button', {name: 'Cash position', exact: true}).click();
    await page.locator('[data-citation]').first().click();
    await expect(page.locator('.original-xlsx .current-citation').first()).toBeVisible();
    await settle(page, 'excel', theme);
    // PowerPoint: the board update, the decision answer opened on its slide.
    await page.getByRole('link', {name: 'Back to Home', exact: true}).click();
    await page.locator('button.lx-place[data-folder=review]').click();
    await page.locator('[data-open=board]').first().click();
    await expect(page.locator('.original-pptx')).toBeVisible();
    await page.getByRole('button', {name: 'Board decision', exact: true}).click();
    await page.locator('[data-citation]').first().click();
    await expect(page.locator('.original-pptx .current-citation').first()).toBeVisible();
    await settle(page, 'slides', theme); await page.close();
    // PDF: the garden proposal in the real PDF viewer, the answer opened on the cited sentence.
    page = await fresh();
    await mockApi(page, pdf);
    await page.goto(new URL('studio.html?desk=doc1&space=org', preview).href);
    await expect(page.locator('.original-pdf section.pdf-page').first()).toBeVisible();
    await page.locator('[data-citation]').first().click();
    await expect(page.locator('.original-pdf mark.current-citation').first()).toBeVisible();
    await settle(page, 'pdf', theme); await page.close();
  }
} finally {
  await browser.close();
}
