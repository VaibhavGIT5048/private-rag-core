import {test, expect, Page} from '@playwright/test';
import {mockApi, signedIn} from './mock-api';
import {orgApi, studyGroup, Role} from './org-mock';
import {liveApi, userMsg, citelyMsg, LiveOptions, PAGE1, DEFAULT_PAGES} from './live-mock';

// Story B: the shared desk of an organization file: group chat with @citely, the live channel, notes, highlights. The server owns every fact;
// the page renders what the API and the socket say. The live connection is one declared machine (public/citely-live.js, tests/live-conn.test.mjs).

type Live = Awaited<ReturnType<typeof liveApi>>;
const q1 = userMsg(1, 'u-asha', 'Has anyone read chapter 4?');
const SEED = [q1, userMsg(2, 'u1', 'Yes, the second law part.'), citelyMsg(3, userMsg(2, 'u1', 'x'), 'Entropy never decreases in an isolated system [1].',
  [{citation_id: 'c1', page: 2, quote: 'the total entropy of an isolated system never decreases.', page_char_start: 24, page_char_end: 73, document_id: 'od1'}])];

async function openDesk(page: Page, role: Role = 'owner', live: LiveOptions = {}, org: any = {}): Promise<{live: Live}> {
  await mockApi(page);
  await orgApi(page, {orgs: [studyGroup(role, org)]});
  const api = await liveApi(page, {role, messages: role === 'reader' ? [] : SEED, pages: DEFAULT_PAGES(), ...live});
  await page.goto('studio.html?space=org&org=org-sg');
  await expect(page.locator('.lx-shell')).toBeVisible();
  await page.locator('[data-org-open="od1"]').first().click();
  await expect(page.locator('.rd.desk.org-desk')).toBeVisible();
  await expect(page.locator('.conn')).toHaveAttribute('data-state', 'live');   // the socket is authenticated, so frames pushed by a test reach the page
  return {live: api};
}
const chip = (page: Page) => page.locator('.conn');
const msgs = (page: Page) => page.locator('#msgs .m');
const send = async (page: Page, text: string) => { await page.locator('#msg').fill(text); await page.locator('#msg').press('Enter'); };

test.describe('the shared desk: chat and the live connection', () => {
  test.beforeEach(async ({page}) => { await signedIn(page); });

  test('opens with the history, connects with a single-use ticket and shows Live', async ({page}) => {
    const {live} = await openDesk(page);
    await expect(chip(page)).toHaveAttribute('data-state', 'live');
    await expect(msgs(page)).toHaveCount(3);
    await expect(page.locator('#msgs .m.own')).toContainText('Yes, the second law part.');
    await expect(page.locator('#msgs .m.other').first()).toContainText('Asha Rao');
    await expect(page.locator('#msgs .m.citely .cite')).toHaveCount(1);
    expect(live.on('POST', '/live-ticket')).toHaveLength(1);
    expect(live.frames[0]).toEqual({t: 'auth', ticket: 'tk-1'});
    expect(live.on('GET', '/chat').filter(c => !c.query.includes('after'))).toHaveLength(1);
  });

  test('a message is posted once with its own key, appears as sent, and is not doubled by the live copy', async ({page}) => {
    const {live} = await openDesk(page);
    await send(page, 'Count me in for tonight.');
    await expect(page.locator('#msgs .m.own').last()).toContainText('Count me in for tonight.');
    await expect(page.locator('#msgs .m.own')).toHaveCount(2);
    const posts = live.on('POST', '/chat/messages');
    expect(posts).toHaveLength(1);
    expect(posts[0].body.body).toBe('Count me in for tonight.');
    expect(posts[0].body.client_message_id).toMatch(/^[A-Za-z0-9_-]{8,64}$/);
    await page.waitForTimeout(300);
    await expect(page.locator('#msgs .m.own')).toHaveCount(2);   // the live frame carried the same message id
    await expect(page.locator('#msg')).toHaveValue('');
  });

  test('a failed post shows Not sent with Retry, and the retry reuses the same key', async ({page}) => {
    await signedIn(page);
    const {live} = await openDesk(page);
    let fail = true;
    await page.route(/127\.0\.0\.1:8000\/orgs\/org-sg\/documents\/od1\/chat\/messages$/, r => fail ? (fail = false, r.fulfill({status: 503, json: {detail: 'Try again'}})) : r.fallback());
    await send(page, 'Flaky network message');
    await expect(page.locator('#msgs .m.own .err')).toBeVisible();
    await page.locator('#msgs .m.own [data-act="resend"]').click();
    await expect(page.locator('#msgs .m.own .err')).toHaveCount(0);
    const posts = live.on('POST', '/chat/messages');
    expect(posts).toHaveLength(1);   // the failed attempt never reached the mock; the retry did
    expect(posts[0].body.client_message_id).toMatch(/^[A-Za-z0-9_-]{8,64}$/);
  });

  test('@citely asks: an answering state, then the answer with citations that open the passage', async ({page}) => {
    const {live} = await openDesk(page, 'owner', {answerMs: 600});
    await send(page, '@citely what is a reversible process?');
    await expect(page.locator('#msgs .m.citely .state-row')).toBeVisible();
    await expect(page.locator('#msgs .m.citely').last().locator('.cite')).toHaveCount(1);
    await expect(page.locator('#msgs .m.citely .state-row')).toHaveCount(0);
    expect(live.on('POST', '/chat/messages')).toHaveLength(1);
    await page.locator('#msgs .m.citely').last().locator('.cite').click();
    await expect(page.locator('.pager')).toContainText('1');
    await expect(page.locator('.page .hl.cur')).toHaveText('Reversible processes pass through equilibrium states.');
  });

  test('a message with no @citely is free and gets no answer', async ({page}) => {
    await openDesk(page, 'owner', {answerMs: 100});
    await send(page, 'Plain chat only');
    await page.waitForTimeout(500);
    await expect(page.locator('#msgs .m.citely')).toHaveCount(1);   // only the seeded one
  });

  test('a live message from another member arrives; scrolled up, it shows New messages instead of jumping', async ({page}) => {
    const many = Array.from({length: 40}, (_, i) => userMsg(100 + i, 'u-asha', 'Earlier message number ' + i));
    const {live} = await openDesk(page, 'owner', {messages: many});
    await expect(page.locator('#msgs .m').last()).toContainText('number 39');
    live.pushMessage(userMsg(200, 'u-priya', 'Page 3 is the core of 4.2.'));
    await expect(page.locator('#msgs .m.other').last()).toContainText('Page 3 is the core of 4.2.');   // at the end: it follows
    await page.evaluate(() => { const m = document.querySelector('#msgs') as HTMLElement; m.scrollTop = 0; });
    await page.waitForTimeout(100);
    live.pushMessage(userMsg(201, 'u-priya', 'Second thought.'));
    await expect(page.locator('#newpill')).toHaveClass(/on/);
    await expect(page.locator('#newpill')).toContainText('1 new message');
  });

  test('a ping from the server is answered with a pong', async ({page}) => {
    const {live} = await openDesk(page);
    live.push({t: 'ping'});
    await expect.poll(() => live.frames.some(f => f.t === 'pong')).toBe(true);
  });

  test('typing: my typing is sent at most every 2 seconds; others typing shows a line', async ({page}) => {
    const {live} = await openDesk(page);
    await page.locator('#msg').pressSequentially('hello there', {delay: 20});
    await expect.poll(() => live.frames.filter(f => f.t === 'typing').length).toBe(1);
    live.push({t: 'typing', user: {id: 'u-priya', name: 'Priya Shah'}, ms: 5000});
    await expect(page.locator('#typing')).toContainText('Priya is typing');
    await expect(page.locator('#typing')).toHaveText('', {timeout: 8000});
  });

  test('a lost connection reconnects by itself and a message committed in the gap appears once', async ({page}) => {
    const {live} = await openDesk(page);
    live.hooks.onCatchUp = () => { live.hooks.onCatchUp = null; };
    live.addMessageQuietly(userMsg(20, 'u-asha', 'Posted while you were away.'));
    live.closeAll(1006);
    await expect(chip(page)).toHaveAttribute('data-state', /reconnecting|connecting/);
    await expect(chip(page)).toHaveAttribute('data-state', 'live', {timeout: 10000});
    await expect(page.locator('#msgs .m', {hasText: 'Posted while you were away.'})).toHaveCount(1);
    // one catch-up when first connected and one after the reconnect, both from the last cursor the page had (3)
    const catchUps = live.on('GET', '/chat').filter(c => c.query.includes('after=3'));
    expect(catchUps).toHaveLength(2);
    expect(live.on('POST', '/live-ticket')).toHaveLength(2);   // a new ticket for every connection
  });

  test('a message committed between the history read and the subscription is not lost', async ({page}) => {
    const {live} = await openDesk(page);
    live.hooks.onCatchUp = () => { live.hooks.onCatchUp = null; live.pushMessage(userMsg(30, 'u-priya', 'Sent in the gap.')); };
    live.closeAll(1006);
    await expect(page.locator('#msgs .m', {hasText: 'Sent in the gap.'})).toHaveCount(1, {timeout: 10000});
    await expect(chip(page)).toHaveAttribute('data-state', 'live');
  });

  test('another window taking over (4409) stops this one without reconnecting; Use here reconnects', async ({page}) => {
    const {live} = await openDesk(page);
    live.closeAll(4409);
    await expect(chip(page)).toHaveAttribute('data-state', 'stopped');
    await expect(page.locator('.desk')).toContainText('another window');
    await page.waitForTimeout(2500);
    expect(live.connections()).toBe(1);
    await page.locator('[data-act="live-retry"]').click();
    await expect(chip(page)).toHaveAttribute('data-state', 'live');
    expect(live.connections()).toBe(2);
  });

  test('a refusal (4403) stops and says so; nothing keeps retrying', async ({page}) => {
    const {live} = await openDesk(page);
    live.closeAll(4403);
    await expect(chip(page)).toHaveAttribute('data-state', 'stopped');
    await page.waitForTimeout(2500);
    expect(live.connections()).toBe(1);
  });

  test('a read-only member: sees the document, no chat or notes requests at all, no typing, a locked composer', async ({page}) => {
    const {live} = await openDesk(page, 'reader');
    await expect(page.locator('#msg')).toHaveCount(0);
    await expect(page.locator('.composer .locked')).toContainText("You're watching this conversation");
    await expect(page.locator('.page')).toContainText('Reversible processes pass through equilibrium states.');
    await expect(chip(page)).toHaveAttribute('data-state', 'live');
    expect(live.calls.filter(c => /\/(chat|notes)/.test(c.path))).toHaveLength(0);
    expect(live.frames.filter(f => f.t === 'typing')).toHaveLength(0);
  });

  test('text from other people is never HTML: bodies, names and quotes are shown as text', async ({page}) => {
    const evil = '<img src=x onerror="window.__pwned=1"><b>bold</b>';
    const {live} = await openDesk(page, 'owner', {messages: [userMsg(1, 'u-asha', evil, {author_name: '<i>Asha</i>'})]});
    await expect(page.locator('#msgs .m.other .bubble')).toContainText('<img src=x onerror="window.__pwned=1"><b>bold</b>');
    await expect(page.locator('#msgs .m.other')).toContainText('<i>Asha</i>');
    expect(await page.evaluate(() => (window as any).__pwned)).toBeUndefined();
    expect(await page.locator('#msgs img, #msgs b, #msgs i').count()).toBe(0);
    live.pushMessage(userMsg(2, 'u-priya', '<script>window.__pwned=2</script>'));
    await expect(page.locator('#msgs .m.other').last()).toContainText('<script>');
    expect(await page.evaluate(() => (window as any).__pwned)).toBeUndefined();
  });

  test('the document page shows the real text, and the pager moves between pages', async ({page}) => {
    await openDesk(page);
    await expect(page.locator('.page')).toContainText(PAGE1.split('\n')[0]);
    await page.locator('[data-act="page"][data-d="1"]').click();
    await expect(page.locator('.page')).toContainText('The second law');
    await expect(page.locator('.pager')).toContainText('2');
  });
});
