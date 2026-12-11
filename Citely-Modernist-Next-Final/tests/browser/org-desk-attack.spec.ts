import {test, expect, Page} from '@playwright/test';
import {mockApi, signedIn} from './mock-api';
import {orgApi, studyGroup, Role} from './org-mock';
import {liveApi, userMsg, citelyMsg, LiveOptions, DEFAULT_PAGES, PAGE1} from './live-mock';

// Browser pen test of the shared desk: what a hostile member, a hostile server frame or a hostile page text can do to this page.
// Every payload tries to run script, add elements, break the page or leak a secret; each assertion is about that.
type Live = Awaited<ReturnType<typeof liveApi>>;
const XSS = ['<img src=x onerror="window.__pwned=1">', '<svg onload="window.__pwned=2">', '"><script>window.__pwned=3</script>', "'-alert(1)-'", '<a href="javascript:window.__pwned=4">x</a>', '&lt;b&gt;', '</div><div id="evil">'];

async function openDesk(page: Page, role: Role = 'owner', live: LiveOptions = {}, org: any = {}): Promise<{live: Live; errors: string[]; logs: string[]}> {
  const errors: string[] = [], logs: string[] = [];
  page.on('pageerror', e => errors.push(e.message)); page.on('console', m => logs.push(m.text()));
  await mockApi(page);
  await orgApi(page, {orgs: [studyGroup(role, org)]});
  const api = await liveApi(page, {role, pages: DEFAULT_PAGES(), messages: [], ...live});
  await page.goto('studio.html?space=org&org=org-sg');
  await expect(page.locator('.lx-shell')).toBeVisible();
  await page.locator('[data-org-open="od1"]').first().click();
  await expect(page.locator('.org-desk')).toBeVisible();
  await expect(page.locator('.conn')).toHaveAttribute('data-state', 'live');
  return {live: api, errors, logs};
}
const clean = async (page: Page) => { expect(await page.evaluate(() => (window as any).__pwned)).toBeUndefined(); expect(await page.locator('#evil').count()).toBe(0); };
const note = (id: string, by: string, name: string, content: string) => ({id, document_id: 'od1', author_id: by, author_name: name, revision: 1, content, updated_at: new Date().toISOString()});

test.describe('shared desk: attacks', () => {
  test.beforeEach(async ({page}) => { await signedIn(page); });

  test('A1 hostile text in every field (message, answer, citation, note, names, quote) is shown as text and runs nothing', async ({page}) => {
    for (const x of XSS) void x;
    const msgs = XSS.map((x, i) => userMsg(i + 1, 'u-asha', x, {author_name: XSS[(i + 1) % XSS.length]}));
    const q = userMsg(50, 'u1', '@citely hi');
    const ans = citelyMsg(51, q, 'Answer ' + XSS[0] + ' [1] [2] [__proto__] [99] [constructor]', [{citation_id: 'c1', page: XSS[2], quote: XSS[1], page_char_start: 0, page_char_end: 5, document_id: 'od1'}, {citation_id: 'c2', page: 1, quote: 'q', page_char_start: -5, page_char_end: 999999, document_id: 'od1'}], {greeting: XSS[0]});
    const {live, errors} = await openDesk(page, 'owner', {messages: [...msgs, q, ans], notes: XSS.map((x, i) => note('n' + i, 'u-asha', XSS[(i + 2) % XSS.length], x)),
      highlights: [{id: 'h1', document_id: 'od1', author_id: 'u-asha', author_name: XSS[0], created_at: new Date().toISOString(), page_number: 1, quote: PAGE1.slice(0, 10), page_char_start: 0, page_char_end: 10, extraction_version: 'v1'}]});
    await page.locator('#notes [data-tab="all"]').click();
    await page.locator('#notes [data-tab="hls"]').click();
    live.push({t: 'typing', user: {id: 'u-priya', name: XSS[0]}, ms: 3000});
    live.push({t: 'presence', users: [{id: 'u-priya', name: XSS[1]}]});
    live.push({t: 'note', note: note('nx', 'u-priya', XSS[0], XSS[0])});
    await page.waitForTimeout(400);
    await page.locator('#msgs .m.citely .cite').first().click();
    await page.waitForTimeout(200);
    await clean(page);
    expect(await page.locator('#msgs img, #msgs svg[onload], #msgs script, #notes img, #notes script, #typing img').count()).toBe(0);
    expect(errors).toEqual([]);
  });

  test('A2 hostile frames from the server never throw and never break the desk', async ({page}) => {
    const {live, errors} = await openDesk(page, 'owner', {messages: [userMsg(1, 'u-asha', 'alive')]});
    const frames: any[] = [{t: 'message'}, {t: 'message', message: null}, {t: 'message', message: {id: 1, seq: 'x', body: null}}, {t: 'message', message: {id: 'm9', seq: 9, body: {a: 1}, author_id: null, created_at: 'bad', kind: 'user'}},
      {t: 'highlight', highlight: null}, {t: 'highlight', highlight: {id: 'h', page_number: 'x', page_char_start: 'a', page_char_end: {}}}, {t: 'highlight_deleted'},
      {t: 'note'}, {t: 'note', note: {id: 'n'}}, {t: 'note_deleted', id: {}}, {t: 'presence'}, {t: 'presence', users: null}, {t: 'presence', users: [null, 5, {id: {}}]},
      {t: 'typing'}, {t: 'typing', user: null}, {t: 'typing', user: {id: 'x'}, ms: 'NaN'}, {t: 'bogus'}, {}, {t: 'hello'}, [], 'str', 5, null];
    for (const f of frames) live.push(f);
    live.push({t: 'ping'});
    await expect.poll(() => live.frames.filter(f => f.t === 'pong').length).toBeGreaterThan(0);
    expect(errors).toEqual([]);
    await expect(page.locator('#msgs')).toContainText('alive');
    await page.locator('#msg').fill('still usable'); await page.locator('#msg').press('Enter');
    await expect(page.locator('#msgs .m.own').last()).toContainText('still usable');
  });

  test('A3 a flood of live messages keeps the page responsive and the list bounded', async ({page}) => {
    const {live} = await openDesk(page);
    const started = Date.now();
    for (let i = 0; i < 700; i++) live.pushMessage(userMsg(1000 + i, 'u-asha', 'flood message ' + i));
    await expect(page.locator('#msgs')).toContainText('flood message 699', {timeout: 20000});
    expect(Date.now() - started).toBeLessThan(15000);
    expect(await page.locator('#msgs .m').count()).toBeLessThanOrEqual(500);   // old ones leave the page, newest stay
    await page.locator('#msg').fill('typing still works'); await expect(page.locator('#msg')).toHaveValue('typing still works');
  });

  test('A4 the ticket and the session never appear in the socket address, the console or the page', async ({page}) => {
    const {live, logs} = await openDesk(page);
    const urls = live.socketUrls;
    expect(urls.length).toBeGreaterThan(0);
    for (const u of urls) { expect(u).not.toMatch(/ticket|tk-|token|session/i); expect(new URL(u).search).toBe(''); }
    expect(logs.join('\n')).not.toMatch(/tk-\d|Bearer|ticket/i);
    expect(await page.evaluate(() => JSON.stringify(Object.assign({}, localStorage)) + JSON.stringify(Object.assign({}, sessionStorage)))).not.toMatch(/tk-\d|ticket/i);
  });

  test('A5 a selection that starts in the page and ends outside it, or in other text, saves nothing', async ({page}) => {
    const {live} = await openDesk(page, 'owner', {messages: [userMsg(1, 'u-asha', 'chat text that is long enough to select')]});
    await page.getByRole('button', {name:'Tools',exact:true}).click();
    await page.locator('[data-act="hl-tool"]').click();
    const from = await page.locator('#pgtext').boundingBox(), to = await page.locator('#msgs .m .bubble').first().boundingBox();
    await page.mouse.move(from!.x + 10, from!.y + 10); await page.mouse.down(); await page.mouse.move(to!.x + 20, to!.y + 5, {steps: 8}); await page.mouse.up();
    await page.waitForTimeout(300);
    expect(live.on('POST', '/highlights')).toHaveLength(0);
    // a single character, and whitespace only
    await page.evaluate(() => { const t = document.querySelector('#pgtext')!.firstChild!, r = document.createRange(); r.setStart(t, 0); r.setEnd(t, 1); const s = getSelection()!; s.removeAllRanges(); s.addRange(r); document.querySelector('.org-desk')!.dispatchEvent(new MouseEvent('mouseup', {bubbles: true})); });
    await page.waitForTimeout(200);
    expect(live.on('POST', '/highlights')).toHaveLength(0);
  });

  test('A6 page text with markup and unusual characters is shown as text and highlights keep exact offsets', async ({page}) => {
    const text = 'A <b>bold</b> & "quoted" claim: <script>window.__pwned=9</script> é中😀 end.';
    const {live} = await openDesk(page, 'owner', {pages: [{page: 1, text, extraction_version: 'v1'}]});
    await expect(page.locator('#pgtext')).toContainText('<script>window.__pwned=9</script>');
    expect(await page.locator('#pgtext b, #pgtext script').count()).toBe(0);
    await clean(page);
    await page.getByRole('button', {name:'Tools',exact:true}).click();
    await page.locator('[data-act="hl-tool"]').click();
    await page.evaluate(() => { const t = document.querySelector('#pgtext')!.firstChild!, s = (t.textContent || ''), a = s.indexOf('中'), r = document.createRange(); r.setStart(t, a); r.setEnd(t, a + 3); const sel = getSelection()!; sel.removeAllRanges(); sel.addRange(r); document.querySelector('.org-desk')!.dispatchEvent(new MouseEvent('mouseup', {bubbles: true})); });
    await expect.poll(() => live.on('POST', '/highlights').length).toBe(1);
    const body = live.on('POST', '/highlights')[0].body;
    expect(text.slice(body.page_char_start, body.page_char_end)).toBe(body.quote);
    expect(body.quote).toBe('中😀');
  });

  test('A7 a note saved twice quickly sends the revisions in order and never a stale one', async ({page}) => {
    const {live} = await openDesk(page);
    const ta = page.locator('#my-note');
    await ta.fill('one'); await page.waitForTimeout(1000); await ta.fill('one two'); await page.waitForTimeout(150); await ta.fill('one two three');
    await expect(page.locator('#note-saved')).toContainText('Saved', {timeout: 8000});
    await expect(page.locator('#note-saved')).toContainText('revision 2');   // the two quick edits become one save
    expect(live.on('PUT', '/notes/mine').map(c => c.body.expected_revision)).toEqual([0, 1]);
    expect(live.on('PUT', '/notes/mine').at(-1)!.body.content).toBe('one two three');
  });

  test('A8 a read-only member cannot send chat, notes or typing frames by any control on the page', async ({page}) => {
    const {live} = await openDesk(page, 'reader');
    await page.evaluate(() => { for (const id of ['msg', 'my-note']) document.getElementById(id)?.dispatchEvent(new Event('input', {bubbles: true})); });
    await page.keyboard.type('hello');
    await page.waitForTimeout(300);
    expect(live.calls.filter(c => /\/(chat|notes)/.test(c.path))).toHaveLength(0);
    expect(live.frames.filter(f => f.t === 'typing')).toHaveLength(0);
    await expect(page.locator('#notes [data-act="notes-tab"]')).toHaveCount(1);
  });

  test('A9 a server that never answers the ticket or says no leaves a visible state, not a spinner forever', async ({page}) => {
    await mockApi(page);
    await orgApi(page, {orgs: [studyGroup('owner')]});
    await liveApi(page, {role: 'owner', pages: DEFAULT_PAGES(), ticketFails: 20, messages: []});
    await signedIn(page);
    await page.goto('studio.html?space=org&org=org-sg');
    await page.locator('[data-org-open="od1"]').first().click();
    await expect(page.locator('.org-desk')).toBeVisible();
    await expect(page.locator('.conn')).toHaveAttribute('data-state', /reconnecting|offline/, {timeout: 15000});
    await expect(page.locator('#msgs')).toBeVisible();
    await expect(page.locator('.page')).toContainText('Reversible');   // the document stays readable without the live channel
  });
});
