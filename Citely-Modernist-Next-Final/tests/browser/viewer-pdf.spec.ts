import {test, expect, Page} from '@playwright/test';
import {readFileSync} from 'node:fs';
import path from 'node:path';
import {signedIn} from './mock-api';

// A real (tiny) PDF: pages 1 and 2 carry typed text, page 3 is a picture only, like a scan.
const PDF = readFileSync(path.join(__dirname, '..', 'fixtures', 'pdf', 'sample.pdf'));
const PAGES = [
  'Quarterly revenue grew by twelve percent.\nEnterprise sales led the growth.',
  'Costs were flat.\nHeadcount stayed at 40.',
  '',
];
const span = (pageIndex: number, quote: string) => { const s = PAGES[pageIndex].indexOf(quote); return {page_char_start: s, page_char_end: s + quote.length, quote}; };
const cite = (id: string, pageIndex: number, quote: string, extra: any = {}) =>
  ({citation_id: id, document_id: 'doc1', evidence_role: 'cited', page: pageIndex + 1, content: quote, extraction_version: 'v1', ...span(pageIndex, quote), ...extra});
const CITATIONS = [
  cite('t1', 0, 'Enterprise sales led the growth.'),
  cite('t2', 1, 'Headcount stayed at 40.'),
  cite('stale', 0, 'Quarterly revenue grew by twelve percent.', {extraction_version: 'old'}),
  // Text read from a picture on a scanned page: no text to mark, so its place on the page is marked.
  {citation_id: 'pic', document_id: 'doc1', evidence_role: 'cited', page: 3, content: 'Revenue 10 12 14', quote: 'Revenue 10 12 14', extraction_version: 'v1',
   provenance: 'ocr', anchor: {format: 'pdf', page: 3, box: [0.1, 0.2, 0.5, 0.3], evidence_region: true}},
];

async function setup(page: Page) {
  const state: any = {viewerRequests: 0, workerRequests: 0, errors: [] as string[], posted: [] as any[], ocr: null as any};
  page.on('request', r => { if (/\/viewers\/pdf\.js/.test(r.url())) state.viewerRequests++; if (/pdf\.worker/.test(r.url())) state.workerRequests++; });
  page.on('pageerror', e => state.errors.push(e.message));
  page.on('console', m => { if (m.type() === 'error') state.errors.push(m.text()); });
  await signedIn(page);
  await page.route(/127\.0\.0\.1:8000/, async route => {
    const req = route.request(), p = decodeURIComponent(new URL(req.url()).pathname), m = req.method();
    const json = (data: any, status = 200) => route.fulfill({status, contentType: 'application/json', body: JSON.stringify(data)});
    const docId = p.includes('/doc1/') || p.endsWith('/doc1') ? 'doc1' : p.includes('/doc9/') ? 'doc9' : p.match(/org:(doc\d)/)?.[1];
    if (p === '/health' || p === '/ready') return json({status: 'ok', ready: true, readiness: 'ready'});
    if (p === '/warmup') return json({status: 'warm'});
    if (p === '/catalog') return json({mode: 'legacy', migration: 'pending', error: null});   // answered, so the browser logs no 404 for it
    if (p === '/workspace/allowance') return json({   // answered as the 3.2 backend does (docs/EPIC3-3.2-API.md), so the browser logs no 404 for it
      workspace: {id: 'u1', name: 'Personal', kind: 'personal'}, plan: {id: 'free', name: 'Free'},
      questions: {day: {used_percent: 0, resets_at: '2026-11-22T18:30:00Z'}, week: {used_percent: 0, resets_at: '2026-11-23T18:30:00Z'}},
      documents: {used: 1, limit: 10}, pages: {used: 3, limit: 300}, storage: {used_mb: 1, limit_mb: 100},
      questions_per_document: {limit: 10}, members: {limit: 1}, upgrade: {payments: false, interest_form: true}});
    if (p === '/me') return json({id: 'test-owner', email: 'test@example.com', status: 'approved', is_admin: false, privacy_policy_accepted: true, accepted_privacy_policy_version: '1.4'});   // the session is the cookie: the page asks who it is
    if (p === '/me/usage') return json({limited: false});
    if (p === '/me/workspaces') return json({workspaces: [], invitations: []});   // answered as the Story A backend does, so the browser logs no 404 for it
    if (p === '/me/presence') return route.fulfill({status: 204});
    if (p === '/documents') return json([{id: 'doc1', filename: 'Report.pdf', pages: 3, ingested_at: '2026-10-01', has_original: true, original_compatible: true},
                                         {id: 'doc9', filename: 'Notes.txt', pages: 1, ingested_at: '2026-10-01', has_original: true, original_compatible: true}]);
    if (docId === 'doc1' && p.endsWith('/file')) return route.fulfill({status: 200, contentType: 'application/pdf', body: PDF});
    if (p.endsWith('/pages')) return json(docId === 'doc1' ? PAGES.map((text, i) => ({page: i + 1, text, extraction_version: 'v1', ...(i === 2 && state.ocr ? {ocr_words: state.ocr} : {})})) : [{page: 1, text: 'Plain notes text.', extraction_version: 'v1'}]);
    if (p.endsWith('/turns')) return json([]);   // a conversation's turns: none yet
    if (p.endsWith('/history')) return json(docId === 'doc1' ? [{id: 't1', question: 'Where?', answer: 'Here.', sources: CITATIONS, created_at: '2026-10-01T00:00:00Z'}] : []);
    if (p.startsWith('/state/catalog')) {
      if (m === 'PUT') return json({revision: 2, updated: 'now'});
      return json({value: {orgs: [{id: 'personal', name: 'Personal', spaces: [{id: 'org', name: 'My workspace', folders: [], docs: [
        {id: 'doc1', name: 'Report.pdf', status: 'Ready', folder: null, pages: 3}, {id: 'doc9', name: 'Notes.txt', status: 'Ready', folder: null, pages: 1}]}]}]}, revision: 1});
    }
    if (p.startsWith('/state/')) return json(m === 'PUT' ? {revision: 1, updated: 'now'} : {value: null, revision: 0});
    if (p.endsWith('/annotations')) {
      if (m === 'POST') { const a = {...req.postDataJSON(), id: 'h' + (state.posted.length + 1), conversation_id: 'x', created_at: 'n', updated_at: 'n'}; state.posted.push(a); return json(a, 201); }
      return json([]);
    }
    if (p.endsWith('/notes/versions')) return json([]);
    if (p.endsWith('/notes')) return json({conversation_id: 'x', workspace_id: 'org', content: '', revision: 0});
    if (p.endsWith('/outline')) return json({sections: [], attachments: []});   // Epic 04 T4.1.6.1, as the backend answers
    return json({detail: 'unexpected ' + p}, 404);
  });
  return state;
}

const viewer = (page: Page) => page.locator('.original-pdf');
const marked = (page: Page) => page.evaluate(() => [...document.querySelectorAll('.original-pdf mark.current-citation')].map(m => m.textContent).join(''));
async function open(page: Page, state?: any) {
  await page.goto('studio.html?desk=doc1&space=org');
  try { await expect(viewer(page).locator('section.pdf-page')).toHaveCount(3); }
  catch (e) { throw new Error(`${(e as Error).message}\nPage errors: ${JSON.stringify(state?.errors ?? [])}\nStatus: ${await page.locator('#highlight-hint, .status, [role=status]').allInnerTexts()}`); }
}

test('a PDF original opens as its real pages, loaded only when needed, with drawn pictures and a text layer', async ({page}) => {
  const state = await setup(page);
  await page.goto('studio.html?desk=doc9&space=org');
  await expect(page.locator('[data-page-text]')).toHaveText('Plain notes text.');
  expect(state.viewerRequests).toBe(0);                                                   // a text file never loads the PDF viewer
  await open(page, state);
  expect(state.viewerRequests).toBe(1);
  await expect(viewer(page).locator('canvas.pdf-canvas').first()).toBeVisible();          // the page itself is drawn
  await expect(viewer(page).locator('section.pdf-page').nth(0).locator('.pdf-text')).toContainText('Enterprise sales led the growth.');
  await expect(viewer(page).locator('section.pdf-page').nth(1).locator('.pdf-text')).toContainText('Headcount stayed at 40.');
  await expect(viewer(page).locator('section.pdf-page').nth(2).locator('.pdf-text')).toHaveText('');   // the scanned page has no text layer
  await expect(page.locator('#paper-viewport')).not.toContainText('EXTRACTED DOCUMENT TEXT');
  expect(state.workerRequests).toBeGreaterThan(0);
  expect(state.errors).toEqual([]);
});

test('a citation highlights exactly its passage on the right page, and brings it into view', async ({page}) => {
  const state = await setup(page);
  await open(page, state);
  await page.locator('[data-citation="t1"]').last().click();
  await expect.poll(() => marked(page)).toBe('Enterprise sales led the growth.');
  await expect(page.locator('.original-pdf mark.current-citation').first()).toBeInViewport();
  await page.locator('[data-citation="t2"]').last().click();
  await expect.poll(() => marked(page)).toBe('Headcount stayed at 40.');
  await expect(page.locator('.original-pdf mark.current-citation').first()).toBeInViewport();
  await expect(page.locator('.page-control span')).toContainText('2 / 3');
  expect(state.errors).toEqual([]);
});

test('text read from a picture on a scanned page is shown as a marked region of that page', async ({page}) => {
  const state = await setup(page);
  await open(page, state);
  await page.locator('[data-citation="pic"]').last().click();
  const region = viewer(page).locator('section.pdf-page').nth(2).locator('.pdf-region.current-citation');
  await expect(region).toHaveCount(1);
  await expect(region).toHaveCSS('left', /^\d/);
  const style = await region.evaluate(el => ({left: (el as HTMLElement).style.left, top: (el as HTMLElement).style.top, width: (el as HTMLElement).style.width, height: (el as HTMLElement).style.height}));
  expect(style).toEqual({left: '10%', top: '20%', width: '50%', height: '30%'});
  expect(await marked(page)).toBe('');                                                      // and no text is marked elsewhere
  await expect(region).toBeInViewport();
});

test('a citation made against other text than this original is never moved onto it', async ({page}) => {
  const state = await setup(page);
  await open(page, state);
  await page.locator('[data-citation="stale"]').last().click();
  await expect(page.locator('.original-pdf mark.current-citation')).toHaveCount(0);
  await expect(page.locator('.original-pdf .pdf-region.current-citation')).toHaveCount(0);
});

test('opening another citation clears the previous mark instead of stacking them', async ({page}) => {
  const state = await setup(page);
  await open(page, state);
  await page.locator('[data-citation="pic"]').last().click();
  await expect(viewer(page).locator('.pdf-region.current-citation')).toHaveCount(1);
  await page.locator('[data-citation="t1"]').last().click();
  await expect(viewer(page).locator('.pdf-region')).toHaveCount(0);                      // none is left behind, not even an invisible one
  await expect.poll(() => marked(page)).toBe('Enterprise sales led the growth.');
});

test('the file list shows the first page of the PDF as its thumbnail', async ({page}) => {
  const state = await setup(page);
  await page.goto('studio.html?space=org');
  await expect(page.locator('.thumb-pdf canvas').first()).toBeVisible({timeout: 20000});
  expect(state.errors).toEqual([]);
});

test('the page itself never scrolls: only the document pane does, and the top bar stays in view', async ({page}) => {
  const state = await setup(page);
  await open(page, state);
  const windowState = () => page.evaluate(() => ({y: window.scrollY, spare: document.documentElement.scrollHeight - window.innerHeight}));
  expect(await windowState()).toEqual({y: 0, spare: 0});                                    // pdf.js's measuring canvas is hidden, so the page is exactly the window's height
  await expect(page.locator('body > canvas.hiddenCanvasElement')).toBeHidden();
  for (const id of ['t2', 'pic', 't1']) {
    await page.locator(`[data-citation="${id}"]`).last().click();
    await page.waitForTimeout(700);
    expect((await windowState()).y, id).toBe(0);
  }
  // The app's frame starts at the very top of the window, so nothing of its top bar is cut off.
  expect(await page.evaluate(() => Math.round(document.querySelector('.dx-shell')!.getBoundingClientRect().top))).toBe(0);
});

// UI/UX Phase 1, Issue 19 (#39): the redraw that follows a page click must not put the old scroll position back.
test('the page arrows move the document page by page and back', async ({page}) => {
  await setup(page);
  await page.goto('studio.html?desk=doc1&space=org');
  const pages = page.locator('.original-pdf [data-page]');
  await expect(pages).toHaveCount(PAGES.length);
  const offset = (n: number) => page.evaluate(n => {const v = document.querySelector('#paper-viewport')!, p = document.querySelectorAll('.original-pdf [data-page]')[n - 1]; return Math.round(p.getBoundingClientRect().top - v.getBoundingClientRect().top);}, n);
  const atTop = async (n: number) => {
    await expect(page.locator('.page-control span')).toHaveText(new RegExp(`^${n}\\s*/\\s*${PAGES.length}$`));
    // the page is at the top of the pane, or the pane is scrolled as far as it goes
    await expect.poll(async () => {const end = await page.evaluate(() => {const v = document.querySelector('#paper-viewport')!; return v.scrollTop >= v.scrollHeight - v.clientHeight - 2;}); return end || Math.abs(await offset(n)) <= 4;}).toBe(true);
  };
  await page.setViewportSize({width: 1440, height: 520});   // short pane: each page click has somewhere to scroll to
  for (const n of [2, 3]) { await page.locator('.page-control button[data-page="1"]').click(); await atTop(n); }
  for (const n of [2, 1]) { await page.locator('.page-control button[data-page="-1"]').click(); await atTop(n); }
});

// Owner, 2026-12-02: the page number follows the scroll, as in Acrobat: scrolling the original to a page shows that page's number.
test('the page number follows the scroll, down and back up', async ({page}) => {
  await setup(page);
  await page.goto('studio.html?desk=doc1&space=org');
  await expect(page.locator('.original-pdf [data-page]')).toHaveCount(PAGES.length);
  await page.setViewportSize({width: 1440, height: 520});
  const scrollTo = (n: number) => page.evaluate(n => {const v = document.querySelector('#paper-viewport')!, p = document.querySelectorAll('.original-pdf [data-page]')[n - 1] as HTMLElement;
    v.scrollTop += p.getBoundingClientRect().top - v.getBoundingClientRect().top + 20;}, n);
  for (const n of [2, 3, 1]) {
    await scrollTo(n);
    await expect(page.locator('.page-control span')).toHaveText(new RegExp(`^${n}\\s*/\\s*${PAGES.length}$`));
  }
  await page.locator('.page-control button[data-page="1"]').click();                 // the arrows still work from where the scroll left it
  await expect(page.locator('.page-control span')).toHaveText(new RegExp(`^2\\s*/\\s*${PAGES.length}$`));
});

// Owner, 2026-12-02: a highlight dragged to the bottom edge of the pane must not race to the last page. The browser scrolls a
// selection that reaches the edge, about a page per second; with the highlighter on it is held to a reading pace.
test('holding a highlight drag at the bottom edge does not race through the document', async ({page}) => {
  await setup(page);
  await page.goto('studio.html?desk=doc1&space=org');
  await expect(viewer(page).locator('section.pdf-page').nth(0).locator('.pdf-text')).toContainText('Enterprise');
  await page.setViewportSize({width: 1440, height: 620});
  await tools(page); await page.locator('#highlight-tool').click();
  const word = viewer(page).locator('section.pdf-page').nth(0).locator('.pdf-text span', {hasText: 'Enterprise'}).first();
  const w = (await word.boundingBox())!, vp = (await page.locator('#paper-viewport').boundingBox())!;
  const top = () => page.evaluate(() => document.querySelector('#paper-viewport')!.scrollTop);
  const before = await top();
  await page.mouse.move(w.x + 2, w.y + w.height / 2); await page.mouse.down();
  await page.mouse.move(w.x + 40, vp.y + vp.height - 3, {steps: 8});
  await page.waitForTimeout(1500);
  const moved = await top() - before;
  await page.mouse.up();
  expect(moved).toBeLessThan(400);
});

test('the document keeps its place when the workspace redraws', async ({page}) => {
  const state = await setup(page);
  await open(page, state);
  await page.evaluate(() => { const v = document.querySelector('#paper-viewport') as HTMLElement; v.style.scrollBehavior = 'auto'; v.scrollTop = 1000; });
  const top = () => page.evaluate(() => Math.round((document.querySelector('#paper-viewport') as HTMLElement).scrollTop));
  expect(await top()).toBe(1000);
  await page.evaluate(() => (document.querySelector('#highlight-tool') as HTMLElement).click());                                          // any redraw of the workspace
  await page.waitForTimeout(500);
  expect(await top()).toBe(1000);
  await page.evaluate(() => (document.querySelector('#highlight-tool') as HTMLElement).click());
  await page.waitForTimeout(500);
  expect(await top()).toBe(1000);
});

test('opening a PDF trips no Content-Security-Policy violation (pdf.js must not need eval)', async ({page}) => {
  await page.addInitScript(() => {
    (window as any).__violations = [];
    document.addEventListener('securitypolicyviolation', e => (window as any).__violations.push(`${e.violatedDirective} ${e.blockedURI}`));
  });
  const state = await setup(page);
  await page.goto('studio.html?desk=doc9&space=org');
  await expect(page.locator('[data-page-text]')).toHaveText('Plain notes text.');
  await open(page, state);
  await expect(viewer(page).locator('canvas.pdf-canvas').first()).toBeVisible();
  await expect(viewer(page).locator('section.pdf-page').nth(0).locator('.pdf-text')).toContainText('Enterprise sales led the growth.');
  expect(await page.evaluate(() => (window as any).__violations)).toEqual([]);
});

/** P4: zooming works in place, like a desktop PDF viewer: nothing is rebuilt or fetched, the view stays where it was, and the
 *  pages are redrawn sharper once the zoom settles. */
const zoomState = (page: Page) => page.evaluate(() => {
  const sec = document.querySelectorAll<HTMLElement>('.original-pdf section.pdf-page')[1], canvas = sec.querySelector('canvas');
  return {kept: (sec as any).__same === true, sameCanvasPresent: !!canvas, width: sec.getBoundingClientRect().width, pixels: canvas?.width || 0,
    pagesWithoutPicture: [...document.querySelectorAll('.original-pdf section.pdf-page')].slice(0, 2).filter(s => !s.querySelector('canvas')).length};
});

test('zooming keeps the pages on screen, fetches nothing, holds the place and sharpens the picture', async ({page}) => {
  const state = await setup(page);
  await page.setViewportSize({width: 1440, height: 900});
  await open(page, state);
  await page.locator('[data-citation="t2"]').last().click();                         // look at page 2
  await expect(page.locator('.original-pdf mark.current-citation').first()).toBeInViewport();
  await expect.poll(async () => (await zoomState(page)).sameCanvasPresent).toBe(true);
  await page.evaluate(() => { document.querySelectorAll<any>('.original-pdf section.pdf-page')[1].__same = true; (window as any).__app = document.querySelector('.pdesk'); });
  const before = await zoomState(page);
  const requests: string[] = []; page.on('request', r => requests.push(r.url()));
  await page.locator('[data-dx-pop="tools"]').click();
  for (let i = 0; i < 5; i++) await page.locator('[data-zoom="10"]').click();
  await expect(page.locator('.zoom-control output')).toHaveText('150%');
  expect(await page.evaluate(() => (window as any).__app === document.querySelector('.pdesk'))).toBe(true);   // the desk was not rebuilt
  const during = await zoomState(page);
  expect(during.kept).toBe(true);
  expect(during.pagesWithoutPicture).toBe(0);                                       // never a blank frame
  expect(during.width / before.width).toBeGreaterThan(1.35);                        // visibly bigger
  await expect.poll(async () => (await zoomState(page)).pixels).toBeGreaterThan(before.pixels);   // redrawn sharper once settled
  expect((await zoomState(page)).pagesWithoutPicture).toBe(0);
  await expect(page.locator('.page-control span')).toContainText('2 / 3');
  await expect(page.locator('.original-pdf mark.current-citation').first()).toBeInViewport();
  expect(requests.filter(u => /127\.0\.0\.1:8000/.test(u))).toEqual([]);
  expect(state.errors).toEqual([]);
});

test('a trackpad pinch and the keyboard zoom the document, within its limits', async ({page}) => {
  const state = await setup(page);
  await open(page, state);
  await expect(page.locator('[data-citely-loader]')).toHaveCount(0);                    // the opening loader is gone: a pinch reaches the document
  const out = () => page.evaluate(() => document.querySelector('.zoom-control output')!.textContent);
  const box = (await page.locator('#paper-viewport').boundingBox())!;
  await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
  await page.keyboard.down('Control'); await page.mouse.wheel(0, -20); await page.keyboard.up('Control');   // how a browser reports a pinch
  await expect.poll(out).not.toBe('100%');
  expect(parseInt((await out())!, 10)).toBeGreaterThan(100);
  await page.keyboard.press('ControlOrMeta+0'); await expect.poll(out).toBe('100%');
  await page.keyboard.press('ControlOrMeta+Equal'); await expect.poll(out).toBe('110%');
  await page.keyboard.press('ControlOrMeta+Minus'); await expect.poll(out).toBe('100%');
  for (let i = 0; i < 12; i++) await page.keyboard.press('ControlOrMeta+Equal');
  await expect.poll(out).toBe('180%');
  for (let i = 0; i < 20; i++) await page.keyboard.press('ControlOrMeta+Minus');
  await expect.poll(out).toBe('50%');
  await expect(page.locator('#save-state')).toContainText('Unsaved changes');          // the zoom is still saved with the document
  expect(state.errors).toEqual([]);
});

test('a zoom saved with the document applies when it is opened again', async ({page}) => {
  const state = await setup(page);
  await page.setViewportSize({width: 1440, height: 900});
  await open(page, state);
  const width = async () => (await page.locator('.original-pdf section.pdf-page').first().boundingBox())!.width;
  const at100 = await width();
  await page.locator('#paper-viewport').focus();                                       // the zoom keys belong to the document when you are on it
  for (let i = 0; i < 5; i++) await page.keyboard.press('ControlOrMeta+Equal');
  await expect.poll(async () => (await width()) / at100).toBeGreaterThan(1.35);
  await page.evaluate(() => (window as any).render());                                 // the desk is redrawn around the kept viewer
  await expect.poll(async () => (await width()) / at100).toBeGreaterThan(1.35);
  expect(await page.evaluate(() => document.querySelector('.zoom-control output')!.textContent)).toBe('150%');
});

// UI/UX Phase 1, Issue 14 (#30-#32), decisions 17 and 18.
const pageBox = (page: Page, n: number) => viewer(page).locator(`section.pdf-page[data-page="${n}"]`).boundingBox();
const tools = async (page: Page) => { if (await page.locator('#dx-pop-tools').isHidden()) await page.locator('[data-dx-pop="tools"]').click(); };   // the menu stays open after a layout choice

test('Landscape page turns the pages sideways and Portrait turns them back', async ({page}) => {
  const state = await setup(page);
  await open(page, state);
  const before = (await pageBox(page, 1))!;
  expect(before.height).toBeGreaterThan(before.width);
  await tools(page); await page.locator('[data-layout="landscape"]').click();
  await expect.poll(async () => { const b = (await pageBox(page, 1))!; return b.width > b.height; }).toBe(true);
  await tools(page); await page.locator('[data-layout="portrait"]').click();
  await expect.poll(async () => { const b = (await pageBox(page, 1))!; return b.height > b.width; }).toBe(true);
});

test('the highlighter saves a single character', async ({page}) => {
  const state = await setup(page);
  await open(page, state);
  await expect(viewer(page).locator('section.pdf-page').nth(0).locator('.pdf-text')).toContainText('Enterprise');
  await tools(page); await page.locator('#highlight-tool').click();
  await page.evaluate(() => {
    const layer = document.querySelector('.original-pdf section.pdf-page[data-page="1"] .pdf-text')!;
    const walker = document.createTreeWalker(layer, NodeFilter.SHOW_TEXT);
    let node: Node | null; while ((node = walker.nextNode()) && !(node.nodeValue || '').includes('Enterprise'));
    const at = node!.nodeValue!.indexOf('Enterprise'), range = document.createRange();
    range.setStart(node!, at); range.setEnd(node!, at + 1);
    const sel = getSelection()!; sel.removeAllRanges(); sel.addRange(range);
    document.querySelector('#paper')!.dispatchEvent(new Event('pointerup', {bubbles: true}));
  });
  await expect.poll(() => state.posted.length).toBe(1);
  expect(state.posted[0].quote).toBe('E');
  expect(state.posted[0].page_number).toBe(1);
});

test('a scanned page gets a selectable OCR text layer, and the highlighter marks an area on it', async ({page}) => {
  const state = await setup(page);
  state.ocr = [{text: 'Revenue', box: [0.1, 0.2, 0.2, 0.05], start: 0, end: 7}, {text: '10', box: [0.32, 0.2, 0.05, 0.05], start: 8, end: 10}];
  await open(page, state);
  await page.locator('.page-control button[data-page="1"]').click();
  await page.locator('.page-control button[data-page="1"]').click();
  const scan = viewer(page).locator('section.pdf-page[data-page="3"]');
  await expect(scan.locator('.ocr-text')).toContainText('Revenue');
  await tools(page); await page.locator('#highlight-tool').click();
  const b = (await scan.boundingBox())!;
  await page.mouse.move(b.x + b.width * 0.55, b.y + b.height * 0.5);
  await page.mouse.down();
  await page.mouse.move(b.x + b.width * 0.8, b.y + b.height * 0.7, {steps: 8});
  await page.mouse.up();
  await expect.poll(() => state.posted.length).toBe(1);
  const saved = state.posted[0];
  expect(saved.page_number).toBe(3);
  expect(saved.bounding_boxes).toHaveLength(1);
  const box = saved.bounding_boxes[0];
  expect(box.page_number).toBe(3);
  expect(Math.abs(box.x - 0.55)).toBeLessThan(0.03); expect(Math.abs(box.width - 0.25)).toBeLessThan(0.03);
  await expect(scan.locator('.pdf-region.permanent-mark')).toHaveCount(1);
});

// Found on the owner's real scanned invoice (2026-12-02): a saved highlight on a PDF was stored and listed, but drawn with a fully
// transparent background (".original-pdf .textLayer mark" beat the highlight colour), so it looked as if nothing had happened.
const SAVED = 'rgba(255, 213, 0, 0.28)';

test('a highlight saved on a PDF page with real text is drawn in the highlight colour', async ({page}) => {
  const state = await setup(page);
  await open(page, state);
  await expect(viewer(page).locator('section.pdf-page').nth(0).locator('.pdf-text')).toContainText('Enterprise');
  await tools(page); await page.locator('#highlight-tool').click();
  await page.evaluate(() => {
    const layer = document.querySelector('.original-pdf section.pdf-page[data-page="1"] .pdf-text')!;
    const walker = document.createTreeWalker(layer, NodeFilter.SHOW_TEXT);
    let node: Node | null; while ((node = walker.nextNode()) && !(node.nodeValue || '').includes('Enterprise'));
    const at = node!.nodeValue!.indexOf('Enterprise'), range = document.createRange();
    range.setStart(node!, at); range.setEnd(node!, at + 'Enterprise'.length);
    const sel = getSelection()!; sel.removeAllRanges(); sel.addRange(range);
    document.querySelector('#paper')!.dispatchEvent(new Event('pointerup', {bubbles: true}));
  });
  await expect.poll(() => state.posted.length).toBe(1);
  const mark = viewer(page).locator('mark.permanent-mark').first();
  await expect(mark).toBeVisible();
  await expect(mark).toHaveCSS('background-color', SAVED);
});

test('a saved-highlight mark inside the OCR text of a scanned page is drawn in the highlight colour, a cited one is not', async ({page}) => {
  const state = await setup(page);
  state.ocr = [{text: 'Revenue', box: [0.1, 0.2, 0.2, 0.05], start: 0, end: 7}, {text: '10', box: [0.32, 0.2, 0.05, 0.05], start: 8, end: 10}];
  await open(page, state);
  await page.locator('.page-control button[data-page="1"]').click();
  await page.locator('.page-control button[data-page="1"]').click();
  const scan = viewer(page).locator('section.pdf-page[data-page="3"]');
  await expect(scan.locator('.ocr-text')).toContainText('Revenue');
  // The viewer wraps saved text in <mark class="permanent-mark"> and a cited passage in <mark class="citation-range">.
  const colours = await page.evaluate(() => {
    const layer = document.querySelector('.original-pdf section.pdf-page[data-page="3"] .ocr-text')!;
    const make = (cls: string) => { const m = document.createElement('mark'); m.className = cls; m.textContent = 'x'; layer.appendChild(m); return getComputedStyle(m).backgroundColor; };
    return {saved: make('permanent-mark'), cited: make('citation-range')};
  });
  expect(colours.saved).toBe(SAVED);
  expect(colours.cited).toBe('rgba(0, 0, 0, 0)');             // a citation is shown by its flash, not by a lasting colour
});

// Found on the owner's scanned invoice (2026-12-02): a highlight or a cited passage covered only 65 to 80 percent of each scanned word,
// because the invisible text kept its natural width instead of being stretched to the word's box.
test('the text of a scanned word is as wide as the word itself, so a highlight covers all of it', async ({page}) => {
  const state = await setup(page);
  state.ocr = [{text: 'Revenue', box: [0.1, 0.2, 0.2, 0.05], start: 0, end: 7}, {text: '10', box: [0.32, 0.2, 0.05, 0.05], start: 8, end: 10}];
  await open(page, state);
  await page.locator('.page-control button[data-page="1"]').click();
  await page.locator('.page-control button[data-page="1"]').click();
  const scan = viewer(page).locator('section.pdf-page[data-page="3"]');
  await expect(scan.locator('.ocr-text')).toContainText('Revenue');
  const fits = await page.evaluate(() => {
    const section = document.querySelector('.original-pdf section.pdf-page[data-page="3"]') as HTMLElement, page = section.getBoundingClientRect();
    const wanted = [['Revenue', 0.2], ['10', 0.05]] as const;
    return wanted.map(([text, share]) => {
      const span = [...section.querySelectorAll('.ocr-text span')].find(s => s.textContent === text)!;
      const range = document.createRange(); range.selectNodeContents(span);
      return {text, textShare: range.getBoundingClientRect().width / page.width, wanted: share};
    });
  });
  for (const f of fits) expect(Math.abs(f.textShare - f.wanted) / f.wanted, JSON.stringify(f)).toBeLessThan(0.06);
});
