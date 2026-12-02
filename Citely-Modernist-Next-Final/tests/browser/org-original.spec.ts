import {test, expect, Page} from '@playwright/test';
import {readFileSync} from 'node:fs';
import path from 'node:path';
import {mockApi, signedIn} from './mock-api';
import {orgApi, studyGroup} from './org-mock';
import {liveApi, userMsg, citelyMsg} from './live-mock';

// #60 #65 #66 The organization desk shows the original file like the personal desk: the same viewer, citations marked on it,
// shared highlights drawn and made on it. Without an original, or when it cannot be shown, the extracted text is the fallback.
const PDF = readFileSync(path.join(__dirname, '..', 'fixtures', 'pdf', 'sample.pdf'));
const PAGES = [{page: 1, text: 'Quarterly revenue grew by twelve percent.\nEnterprise sales led the growth.', extraction_version: 'v1'},
  {page: 2, text: 'Costs were flat.\nHeadcount stayed at 40.', extraction_version: 'v1'}, {page: 3, text: '', extraction_version: 'v1'}];
const QUOTE = 'Enterprise sales led the growth.', AT = PAGES[0].text.indexOf(QUOTE);
const q = userMsg(1, 'u1', '@citely who led the growth?');
const ANSWER = citelyMsg(2, q, 'Enterprise sales did [1].', [{citation_id: 'c1', page: 1, quote: QUOTE, page_char_start: AT, page_char_end: AT + QUOTE.length, document_id: 'od1'}]);

// Page 3 is a picture; its OCR text repeats page 1 word for word (an invoice's header on every page), so a citation must be found on
// its own page, never searched for across the whole file.
const REPEAT = PAGES[0].text, WORDS = REPEAT.split(/\s+/);
const OCR = (() => { let at = 0; return WORDS.map((w, i) => { const start = REPEAT.indexOf(w, at); at = start + w.length; return {text: w, box: [0.1 + (i % 6) * 0.12, 0.2 + Math.floor(i / 6) * 0.05, 0.1, 0.04], start, end: at}; }); })();
async function desk(page: Page, original: 'ok' | 'none' | 'broken', pages = PAGES) {
  await signedIn(page); await mockApi(page);
  const group = studyGroup('owner'); group.docs![0].filename = 'Quarterly report.pdf';
  await orgApi(page, {orgs: [group]});
  const live = await liveApi(page, {role: 'owner', messages: [q, ANSWER], pages});
  await page.route(/127\.0\.0\.1:8000\/documents(\/od1\/file)?$/, async route => {
    const req = route.request();
    if (req.headers()['x-citely-workspace'] !== 'org-sg') return route.fallback();
    if (req.url().endsWith('/documents')) return route.fulfill({json: [{id: 'od1', filename: 'Quarterly report.pdf', has_original: original !== 'none', original_compatible: true}]});
    if (original === 'broken') return route.fulfill({status: 200, contentType: 'application/pdf', body: Buffer.from('not a pdf')});
    return route.fulfill({status: 200, contentType: 'application/pdf', body: PDF});
  });
  await page.goto('studio.html?space=org&org=org-sg');
  await page.locator('[data-org-open="od1"]').first().click();
  await expect(page.locator('.rd.desk.org-desk')).toBeVisible();
  return live;
}

test('the original is shown, and a citation is marked on it and brought into view', async ({page}) => {
  await desk(page, 'ok');
  await expect(page.locator('#canvas section.pdf-page')).toHaveCount(3);
  await expect(page.locator('#canvas .pgtext')).toHaveCount(0);
  await page.locator('#msgs .m.citely .cite').first().click();
  await expect(page.locator('#canvas mark.current-citation').first()).toBeVisible();
  expect(await page.locator('#canvas mark.current-citation').allTextContents()).toEqual(expect.arrayContaining([expect.stringContaining('Enterprise')]));
  await expect(page.locator('#canvas mark.current-citation').first()).toBeInViewport();  if (process.env.SHOT) await page.screenshot({path: process.env.SHOT});
});

test('a highlight made on the original is saved once, as page-text offsets', async ({page}) => {
  const live = await desk(page, 'ok');
  await expect(page.locator('#canvas section.pdf-page').nth(0).locator('.pdf-text')).toContainText('Enterprise');
  await page.getByRole('button', {name:'Tools',exact:true}).click();
    await page.locator('[data-act="hl-tool"]').click();
  await page.evaluate(() => {
    const layer = document.querySelector('#canvas section.pdf-page[data-page="1"] .pdf-text')!;
    const walker = document.createTreeWalker(layer, NodeFilter.SHOW_TEXT);
    let node: Node | null; while ((node = walker.nextNode()) && !(node.nodeValue || '').includes('Enterprise'));
    const at = node!.nodeValue!.indexOf('Enterprise'), range = document.createRange();
    range.setStart(node!, at); range.setEnd(node!, at + 'Enterprise'.length);
    const sel = getSelection()!; sel.removeAllRanges(); sel.addRange(range);
    document.querySelector('.org-desk')!.dispatchEvent(new MouseEvent('mouseup', {bubbles: true}));
  });
  await expect.poll(() => live.on('POST', '/highlights').length).toBe(1);
  const body = live.on('POST', '/highlights')[0].body;
  expect([body.page_number, body.quote, body.page_char_start, body.extraction_version]).toEqual([1, 'Enterprise', AT, 'v1']);
  await expect(page.locator('#canvas mark.permanent-mark')).not.toHaveCount(0);
});

// Owner, 2026-12-02: clicking a saved highlight in the list takes the reader to it and flashes that highlight only.
test('clicking a shared highlight marks and flashes that one only', async ({page}) => {
  await page.emulateMedia({reducedMotion: 'no-preference'});
  const COSTS = 'Costs were flat.';
  const h = (id: string, pageNo: number, quote: string, start: number) => ({id, document_id: 'od1', author_id: 'u1', author_name: 'Me', created_at: '2026-10-01T00:00:00Z',
    page_number: pageNo, quote, page_char_start: start, page_char_end: start + quote.length, extraction_version: 'v1'});
  await signedIn(page); await mockApi(page);
  const group = studyGroup('owner'); group.docs![0].filename = 'Quarterly report.pdf';
  await orgApi(page, {orgs: [group]});
  await liveApi(page, {role: 'owner', messages: [q, ANSWER], pages: PAGES, highlights: [h('h1', 1, QUOTE, AT), h('h2', 2, COSTS, 0)]});
  await page.route(/127\.0\.0\.1:8000\/documents(\/od1\/file)?$/, async route => {
    if (route.request().headers()['x-citely-workspace'] !== 'org-sg') return route.fallback();
    if (route.request().url().endsWith('/documents')) return route.fulfill({json: [{id: 'od1', filename: 'Quarterly report.pdf', has_original: true, original_compatible: true}]});
    return route.fulfill({status: 200, contentType: 'application/pdf', body: PDF});
  });
  await page.goto('studio.html?space=org&org=org-sg');
  await page.locator('[data-org-open="od1"]').first().click();
  await expect(page.locator('#canvas section.pdf-page')).toHaveCount(3);
  await expect(page.locator('#canvas mark.permanent-mark')).not.toHaveCount(0);
  await page.locator('#notes [data-tab="hls"]').click();
  await page.locator('#notes [data-hl="h2"] [data-act="go-hl"]').click();
  const cur = page.locator('#canvas mark.current-citation');
  await expect(cur.first()).toBeVisible();
  expect((await cur.allTextContents()).join('')).toContain('Costs');
  const anims = await page.evaluate(() => [...document.querySelectorAll('#canvas mark.permanent-mark')].map(m => ({cur: m.classList.contains('current-citation'), anim: getComputedStyle(m).animationName})));
  for (const a of anims) expect(a.cur ? /citation-flash/.test(a.anim) : a.anim === 'none').toBe(true);
});

// Owner, 2026-12-02: in the organization desk too, the page number follows the scroll of the original.
test('the page number follows the scroll of the original', async ({page}) => {
  await desk(page, 'ok');
  await expect(page.locator('#canvas section.pdf-page')).toHaveCount(3);
  await page.setViewportSize({width: 1440, height: 520});
  const scrollTo = (n: number) => page.evaluate(n => {const v = document.querySelector('#canvas > .orig-viewport')!, p = document.querySelectorAll('#canvas section.pdf-page')[n - 1] as HTMLElement;
    v.scrollTop += p.getBoundingClientRect().top - v.getBoundingClientRect().top + 20;}, n);
  for (const n of [2, 3, 1]) {
    await scrollTo(n);
    await expect(page.locator('#pager')).toContainText(new RegExp(`${n}\\s*/\\s*3`));
  }
});

test('no original: the extracted text, with no warning', async ({page}) => {
  await desk(page, 'none');
  await expect(page.locator('#canvas .pgtext')).toContainText('Quarterly revenue');
  await expect(page.locator('#canvas .orig-note')).toHaveCount(0);
});

test('an original that cannot be shown falls back to the text and says why', async ({page}) => {
  await desk(page, 'broken');
  await expect(page.locator('#canvas .pgtext')).toContainText('Quarterly revenue');
  await expect(page.locator('#canvas .orig-note')).toContainText('The original could not be displayed');
});

test('a citation is found on its own page even when another page repeats it word for word', async ({page}) => {
  await desk(page, 'ok', [PAGES[0], PAGES[1], {page: 3, text: REPEAT, extraction_version: 'v1', ocr_words: OCR} as any]);
  await expect(page.locator('#canvas section.pdf-page[data-page="3"] .ocr-text')).toContainText('Enterprise');
  await page.locator('#msgs .m.citely .cite').first().click();
  const marks = page.locator('#canvas mark.current-citation');
  await expect(marks.first()).toBeVisible();
  expect(await marks.evaluateAll(ms => [...new Set(ms.map(m => m.closest('section.pdf-page')!.getAttribute('data-page')))])).toEqual(['1']);
});

// Epic 04 T4.1.6.1 in an organization: a page from a file attached inside the PDF shows as its text under a label, and the desk has
// the same outline as the personal one.
test('an attached file’s page shows as labelled text, and the outline goes to it', async ({page}) => {
  const withAttachment = [...PAGES, {page: 4, text: 'Invoice LMT-009\nTotal INR 9.00', extraction_version: 'v1', attachment: {name: 'invoice-9.pdf', page: 1, pages: 1}}];
  await desk(page, 'ok', withAttachment);
  const asked: (string | undefined)[] = [];                                                    // registered after the desk's own routes
  await page.route(/127\.0\.0\.1:8000\/documents\/od1\/outline$/, r => { asked.push(r.request().headers()['x-citely-workspace']); return r.fulfill({json: {sections: [{title: 'QUARTERLY RESULTS', page: 1, kind: 'heading'},
    {title: 'invoice-9.pdf', page: 4, kind: 'attachment'}], attachments: [{name: 'invoice-9.pdf', first_page: 4, pages: 1, read: true}]}}); });
  await expect(page.locator('#canvas section.pdf-page')).toHaveCount(3);
  await page.getByRole('button', {name: 'Outline'}).click();
  await page.locator('#od-outline').getByRole('menuitem', {name: /invoice-9\.pdf/}).click();
  await expect(page.locator('#canvas .page small')).toHaveText('ATTACHED FILE · INVOICE-9.PDF · PAGE 1 OF 1');
  await expect(page.locator('#canvas .pgtext')).toContainText('Total INR 9.00');
  await page.getByRole('button', {name: 'Previous page'}).click();
  await expect(page.locator('#canvas section.pdf-page')).toHaveCount(3);
  expect(asked).toEqual(['org-sg']);                                                          // read once, in the organization's workspace
});
