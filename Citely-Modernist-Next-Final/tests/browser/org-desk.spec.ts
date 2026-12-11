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

  test('#61 a live copy that arrives before the post reply replaces the pending bubble: the message shows once', async ({page}) => {
    await openDesk(page, 'owner', {postReplyMs: 800});
    await send(page, 'Echo first, reply later.');
    await page.waitForTimeout(400);   // the socket copy is in, the POST reply is not
    expect(await page.locator('#msgs').getByText('Echo first, reply later.', {exact: true}).count()).toBe(1);   // a snapshot: auto-retry would wait for the reply
    expect(await page.locator('#msgs .m.own[data-key]').count()).toBe(0);   // no pending bubble left
    await page.waitForTimeout(700);
    await expect(page.locator('#msgs').getByText('Echo first, reply later.', {exact: true})).toHaveCount(1);
    await expect(page.locator('#msgs .err')).toHaveCount(0);
  });

  test('#61 a message not yet on the server shows the time it was written', async ({page}) => {
    await openDesk(page);
    await page.route(/127\.0\.0\.1:8000\/orgs\/org-sg\/documents\/od1\/chat\/messages$/, r => r.fulfill({status: 503, json: {detail: 'Try again'}}));
    const now = await page.evaluate(() => new Date().toLocaleTimeString([], {hour: '2-digit', minute: '2-digit', hour12: false}));
    await send(page, 'What time is it?');
    await expect(page.locator('#msgs .m.own[data-key] time')).toHaveText(now);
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

  test('#62 @citely shows Citely thinking the moment it is sent, before the server replies, and through the live copy', async ({page}) => {
    await openDesk(page, 'owner', {postReplyMs: 800, answerMs: 1500});
    await send(page, '@citely is entropy conserved?');
    expect(await page.locator('#msgs [data-asking]').count()).toBe(1);   // at once: no wait for the POST
    await page.waitForTimeout(400);   // the live copy is in, the POST reply is not
    expect(await page.locator('#msgs [data-asking]').count()).toBe(1);
    await expect(page.locator('#msgs [data-asking] .chat-buddy[data-look="thinking"]')).toBeVisible();
    await expect(page.locator('#msgs [data-asking]')).toHaveCount(0, {timeout: 5000});
  });

  test('#64 overlapping passages are one reference: one chip, numbered in order, and it opens the passage', async ({page}) => {
    const q = userMsg(10, 'u1', '@citely tell me about entropy');
    const src = (id: string, start: number, end: number, page = 2) => ({citation_id: id, page, quote: 'q', page_char_start: start, page_char_end: end, document_id: 'od1'});
    const ans = citelyMsg(11, q, 'Entropy never decreases [1][2][3]. Reversible processes are ideal [4].',
      [src('a', 24, 73), src('b', 30, 60), src('c', 40, 73), src('d', 0, 53, 1)]);
    await openDesk(page, 'owner', {messages: [q, ans]});
    const chips = page.locator('#msgs .m.citely .cite');
    await expect(chips).toHaveText(['1', '2']);
    await chips.nth(1).click();
    await expect(page.locator('.page .hl.cur')).toHaveText('Reversible processes pass through equilibrium states.');
  });

  test('#67 a member who saved an avatar shows it in the chat; one who did not shows initials', async ({page}) => {
    const avatar = {theme: 'micah', skin: 6, hairColor: 0, bg: 0, parts: {mouth: 'smile'}, initials: false};
    await openDesk(page, 'owner', {avatars: {'u-asha': avatar}});
    const asha = page.locator('#msgs .m.other').first();
    await expect(asha.locator('.av.pic > .mono-ic > svg')).toBeVisible();
    await expect(page.locator('.av-group .av.pic')).toHaveCount(1);   // presence: Asha's picture, my initials
  });

  test('#68 the Settings gear opens quick settings over the chat, and All settings opens the organization settings', async ({page}) => {
    await openDesk(page);
    const bad: string[] = [];
    page.on('response', r => { if (r.status() >= 400 && r.url().includes('127.0.0.1:8000')) bad.push(r.status() + ' ' + r.url()); });
    await page.locator('.org-desk .rail [aria-label="Settings"]').click();
    const dialog = page.locator('#modal[open]');
    await expect(dialog).toContainText('Quick settings');
    await expect(page.locator('.rd.desk.org-desk')).toBeVisible();   // still on the chat
    await dialog.getByRole('button', {name: 'All settings'}).click();
    await expect(page.locator('.whead h1')).toHaveText('Settings');
    await expect(page.locator('body')).not.toContainText('Workspace not available');
    expect(bad).toEqual([]);
  });

  test('#72 react to a teammate\'s message: the row of six, a pill at once, the same emoji again takes it back', async ({page}) => {
    const {live} = await openDesk(page);
    const asha = page.locator('#msgs .m.other').first();
    await asha.hover();
    await asha.locator('.rx-btn').click();
    await expect(asha.locator('.rx-palette button')).toHaveCount(6);
    await asha.locator('.rx-palette [data-rx-react="heart"]').click();
    await expect(asha.locator('.rx-pill')).toHaveAccessibleName('Reactions: Heart 1. You reacted.');
    await expect(asha.locator('.rx-palette')).toHaveCount(0);
    expect(live.on('PUT', '/messages/m1/reactions/heart')).toHaveLength(1);
    await asha.locator('.rx-pill').click();
    await asha.locator('.rx-palette [data-rx-react="heart"]').click();
    await expect(asha.locator('.rx-pill')).toHaveCount(0);
    expect(live.on('DELETE', '/messages/m1/reactions/heart')).toHaveLength(1);
  });

  test('#72 a teammate\'s reaction arrives live; a refused one is taken back and says so', async ({page}) => {
    const {live} = await openDesk(page);
    live.push({t: 'reactions', message_id: 'm2', reactions: [{emoji: 'fire', user_id: 'u-asha'}, {emoji: 'fire', user_id: 'u-priya'}]});
    const mine = page.locator('#msgs .m.own[data-mid="m2"]');
    await expect(mine.locator('.rx-pill')).toHaveAccessibleName('Reactions: Fire 2');
    await page.route(/\/chat\/messages\/m2\/reactions\/clap$/, r => r.fulfill({status: 500, json: {detail: 'Could not save that.'}}));
    await mine.locator('.rx-pill').click();
    await mine.locator('.rx-palette [data-rx-react="clap"]').click();
    await expect(page.locator('#toast')).toContainText('Could not save that.');
    await expect(mine.locator('.rx-pill')).toHaveAccessibleName('Reactions: Fire 2');
  });

  test('#68 nothing personal-only is ever sent with an organization workspace: desk, gear, All settings, profile Settings', async ({page}) => {
    const wrong: string[] = [];
    page.on('request', r => {
      const ws = r.headers()['x-citely-workspace'], path = new URL(r.url()).pathname;
      if (ws === 'org-sg' && /^\/(conversations|state|query|annotations)\b|^\/documents\/[^/]+\/history/.test(path)) wrong.push(r.method() + ' ' + path);
    });
    await openDesk(page);
    await page.locator('.org-desk .rail [aria-label="Settings"]').click();
    await page.locator('#modal[open]').getByRole('button', {name: 'All settings'}).click();
    await expect(page.locator('.whead h1')).toHaveText('Settings');
    await page.locator('[data-org-tab="library"]').first().click();
    await page.locator('[data-org-open="od1"]').first().click();
    await expect(page.locator('.rd.desk.org-desk')).toBeVisible();
    await page.locator('.org-desk .rail [data-od-go="overview"]').click();
    await page.locator('[data-menu="avatar"]').first().click();
    await page.locator('[data-org-tab="settings"]').first().click();
    await expect(page.locator('.whead h1')).toHaveText('Settings');
    await page.waitForTimeout(500);
    expect(wrong).toEqual([]);
  });

  test('#68 the same after a personal desk was open first in this tab', async ({page}) => {
    const wrong: string[] = [];
    page.on('request', r => {
      const ws = r.headers()['x-citely-workspace'], path = new URL(r.url()).pathname;
      if (ws === 'org-sg' && /^\/(conversations|state|query|annotations)\b|^\/documents\/[^/]+\/history/.test(path)) wrong.push(r.method() + ' ' + path);
    });
    await mockApi(page);
    await orgApi(page, {orgs: [studyGroup('owner')]});
    await liveApi(page, {role: 'owner', messages: SEED, pages: DEFAULT_PAGES()});
    await page.goto('studio.html?desk=doc1');
    await expect(page.locator('.dx-shell')).toBeVisible();
    await page.locator('.desk-back-home').click();
    await expect(page.locator('.lx-shell')).toBeVisible();
    await page.locator('[data-menu="ws"]').first().click();
    await page.locator('[data-org-switch="org-sg"]').click();
    await page.locator('[data-org-open="od1"]').first().click();
    await expect(page.locator('.conn')).toHaveAttribute('data-state', 'live');
    await page.locator('.org-desk .rail [aria-label="Settings"]').click();
    await page.locator('#modal[open]').getByRole('button', {name: 'All settings'}).click();
    await expect(page.locator('.whead h1')).toHaveText('Settings');
    await page.waitForTimeout(800);
    expect(wrong).toEqual([]);
  });

  test('#27 the organization chat has a Field guide button on its rail too: Coming soon, and the chat stays', async ({page}) => {
    await openDesk(page);
    await page.locator('.org-desk .rail [data-field-guide]').click();
    await expect(page.locator('#modal[open]')).toContainText('Coming soon');
    await expect(page.locator('.rd.desk.org-desk')).toBeVisible();
  });

  test('#63 an answer has no "Answered for" line: the answer already greets the person', async ({page}) => {
    await openDesk(page);
    await expect(page.locator('#msgs .m.citely .meta')).toHaveCount(1);
    await expect(page.locator('#msgs .m.citely .meta')).not.toContainText('for ');
    await expect(page.locator('#msgs .m.citely .meta')).toContainText('Answered');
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

const note = (id: string, by: string, name: string, content: string, revision = 1) => ({id, document_id: 'od1', author_id: by, author_name: name, revision, content, updated_at: new Date(Date.now() - 600_000).toISOString()});
const hl = (id: string, by: string, name: string, quote: string, start: number, page = 1) => ({id, document_id: 'od1', author_id: by, author_name: name, created_at: new Date().toISOString(), page_number: page, quote, page_char_start: start, page_char_end: start + quote.length, extraction_version: 'v1'});
const notesPane = (page: Page) => page.locator('#notes');
const tab = (page: Page, key: string) => page.locator(`#notes [data-act="notes-tab"][data-tab="${key}"]`).click();
// A real mouse drag across the text that starts at `from` in the page text and is `text` long.
async function dragText(page: Page, text: string) {
  const box = await page.evaluate((t) => {
    const root = document.querySelector('#pgtext') as HTMLElement, full = root.textContent || '', at = full.indexOf(t);
    const find = (target: number) => { const w = document.createTreeWalker(root, NodeFilter.SHOW_TEXT); let p = 0, n: Node | null; while ((n = w.nextNode())) { const len = (n.textContent || '').length; if (target <= p + len) return {n: n!, o: target - p}; p += len; } return null; };
    const a = find(at)!, b = find(at + t.length)!, r = document.createRange(); r.setStart(a.n, a.o); r.setEnd(b.n, b.o);
    const rs = [...r.getClientRects()].filter(x => x.width > 2); const f = rs[0], l = rs[rs.length - 1];
    return {x1: f.left + 1, y1: f.top + f.height / 2, x2: l.right - 1, y2: l.top + l.height / 2};
  }, text);
  await page.mouse.move(box.x1, box.y1); await page.mouse.down(); await page.mouse.move((box.x1 + box.x2) / 2, box.y2, {steps: 4}); await page.mouse.move(box.x2, box.y2, {steps: 4}); await page.mouse.up();
}

test.describe('the shared desk: notes', () => {
  test.beforeEach(async ({page}) => { await signedIn(page); });

  test('my note is saved with the revision I last saw, and the next save carries the new one', async ({page}) => {
    const {live} = await openDesk(page);
    await page.locator('#my-note').fill('Reversible = undone with no net change.');
    await expect(page.locator('#note-saved')).toContainText('Saved · revision 1');
    await page.locator('#my-note').fill('Reversible = undone with no net change. Irreversible = entropy up.');
    await expect(page.locator('#note-saved')).toContainText('Saved · revision 2');
    const puts = live.on('PUT', '/notes/mine');
    expect(puts.map(c => c.body.expected_revision)).toEqual([0, 1]);
    expect(puts[1].body.content).toContain('Irreversible');
  });

  test('a note changed somewhere else is never overwritten: it says so, keeps my text, and loads the latest on request', async ({page}) => {
    const {live} = await openDesk(page, 'owner', {notes: [note('n-me', 'u1', 'Test User', 'Version two', 2)]});
    await expect(page.locator('#my-note')).toHaveValue('Version two');
    live.notes[0].revision = 5; live.notes[0].content = 'Written in another tab';
    await page.locator('#my-note').fill('My newer words');
    await expect(page.locator('#note-saved')).toContainText('Changed elsewhere');
    await expect(page.locator('#my-note')).toHaveValue('My newer words');
    await page.locator('[data-act="note-reload"]').click();
    await expect(page.locator('#my-note')).toHaveValue('Written in another tab');
    await expect(page.locator('#note-saved')).toContainText('revision 5');
  });

  test("everyone's notes are read-only; only the owner can delete one, after a confirmation", async ({page}) => {
    const {live} = await openDesk(page, 'owner', {notes: [note('n1', 'u-asha', 'Asha Rao', 'Key formulas: dS = dQ/T.'), note('n2', 'u-priya', 'Priya Shah', 'Free expansion is irreversible.')]});
    await tab(page, 'all');
    await expect(notesPane(page).locator('.ncard')).toHaveCount(2);
    await expect(notesPane(page).locator('.ro').first()).toContainText('Read-only');
    await expect(notesPane(page).locator('textarea')).toHaveCount(0);
    await notesPane(page).locator('[data-act="note-delete"]').first().click();
    await expect(page.locator('#modal')).toContainText('Delete this note for everyone?');
    await page.locator('#od-confirm').click();
    await expect(notesPane(page).locator('.ncard')).toHaveCount(1);
    expect(live.on('DELETE', '/notes/n1')).toHaveLength(1);
  });

  test('an editor cannot delete anyone’s note; a note from another member arrives live and a deleted one goes', async ({page}) => {
    const {live} = await openDesk(page, 'editor', {notes: [note('n1', 'u-asha', 'Asha Rao', 'Key formulas.')]});
    await tab(page, 'all');
    await expect(notesPane(page).locator('[data-act="note-delete"]')).toHaveCount(0);
    live.push({t: 'note', note: note('n9', 'u-priya', 'Priya Shah', 'Written just now.')});
    await expect(notesPane(page).locator('.ncard', {hasText: 'Written just now.'})).toHaveCount(1);
    live.push({t: 'note_deleted', id: 'n1'});
    await expect(notesPane(page).locator('.ncard', {hasText: 'Key formulas.'})).toHaveCount(0);
  });

  test('revision history lists my revisions; restoring one saves it as a new revision', async ({page}) => {
    const {live} = await openDesk(page, 'owner', {notes: [note('n-me', 'u1', 'Test User', 'Third text', 3)]});
    await page.locator('[data-act="history"]').click();
    await expect(page.locator('#drawer .rev')).toHaveCount(3);
    await expect(page.locator('#drawer')).toContainText('Revision 3 · current');
    await page.locator('#drawer [data-act="restore"][data-rev="2"]').click();
    await expect(page.locator('#note-saved')).toContainText('revision 4');
    expect(live.on('PUT', '/notes/mine').at(-1)!.body).toEqual({content: 'Earlier text 2', expected_revision: 3});
  });

  test('note text and names are shown as text, never HTML', async ({page}) => {
    await openDesk(page, 'owner', {notes: [note('n1', 'u-asha', '<b>Asha</b>', '<img src=x onerror="window.__pwned=3">')]});
    await tab(page, 'all');
    await expect(notesPane(page).locator('.ncard')).toContainText('<img src=x onerror="window.__pwned=3">');
    await expect(notesPane(page).locator('.ncard')).toContainText('<b>Asha</b>');
    expect(await page.evaluate(() => (window as any).__pwned)).toBeUndefined();
    expect(await notesPane(page).locator('img, b').count()).toBe(0);
  });
});

test.describe('the shared desk: highlights', () => {
  test.beforeEach(async ({page}) => { await signedIn(page); });

  test('a real mouse drag with the highlighter on saves one highlight with the exact offsets; clicking it removes it', async ({page}) => {
    const {live} = await openDesk(page);
    await page.getByRole('button', {name:'Tools',exact:true}).click();
    await page.locator('[data-act="hl-tool"]').click();
    await dragText(page, 'equilibrium states');
    await expect(page.locator('.page .hl.mine')).toHaveText('equilibrium states');
    const posts = live.on('POST', '/highlights');
    expect(posts).toHaveLength(1);
    const at = PAGE1.indexOf('equilibrium states');
    expect(posts[0].body).toMatchObject({page_number: 1, quote: 'equilibrium states', page_char_start: at, page_char_end: at + 18, extraction_version: 'v1'});
    expect(posts[0].body.client_id).toMatch(/^[A-Za-z0-9_-]{8,64}$/);
    await page.getByRole('button', {name:'Tools',exact:true}).click();
    await page.locator('[data-act="hl-tool"]').click();
    await page.locator('.page .hl.mine').click();
    await expect(page.locator('.page .hl')).toHaveCount(0);
    expect(live.on('DELETE', '/highlights/h1')).toHaveLength(1);
  });

  test('a drag across the line break keeps the exact characters, newline included', async ({page}) => {
    const {live} = await openDesk(page);
    await page.getByRole('button', {name:'Tools',exact:true}).click();
    await page.locator('[data-act="hl-tool"]').click();
    await dragText(page, 'states.\nIrreversible');
    await expect.poll(() => live.on('POST', '/highlights').length).toBe(1);
    const body = live.on('POST', '/highlights')[0].body;
    expect(body.quote).toBe('states.\nIrreversible');
    expect(PAGE1.slice(body.page_char_start, body.page_char_end)).toBe(body.quote);
  });

  test('without the highlighter, selecting text saves nothing', async ({page}) => {
    const {live} = await openDesk(page);
    await dragText(page, 'equilibrium states');
    await page.waitForTimeout(300);
    expect(live.on('POST', '/highlights')).toHaveLength(0);
  });

  test('other members’ highlights show their author and come and go live; an editor cannot remove them, the owner can', async ({page}) => {
    const {live} = await openDesk(page, 'editor', {highlights: [hl('hx', 'u-asha', 'Asha Rao', 'equilibrium states', PAGE1.indexOf('equilibrium states'))]});
    await expect(page.locator('.page .hl')).toHaveText('equilibrium states');
    await expect(page.locator('.page .hl')).toHaveAttribute('title', 'Asha Rao');
    await page.locator('.page .hl').click();
    await page.waitForTimeout(200);
    expect(live.on('DELETE', '/highlights/hx')).toHaveLength(0);
    live.push({t: 'highlight', highlight: hl('hy', 'u-priya', 'Priya Shah', 'generate entropy', PAGE1.indexOf('generate entropy'))});
    await expect(page.locator('.page .hl', {hasText: 'generate entropy'})).toHaveCount(1);
    live.push({t: 'highlight_deleted', id: 'hx'});
    await expect(page.locator('.page .hl', {hasText: 'equilibrium states'})).toHaveCount(0);
  });

  test('the owner can remove anyone’s highlight', async ({page}) => {
    const {live} = await openDesk(page, 'owner', {highlights: [hl('hx', 'u-asha', 'Asha Rao', 'equilibrium states', PAGE1.indexOf('equilibrium states'))]});
    await page.locator('.page .hl').click();
    await expect.poll(() => live.on('DELETE', '/highlights/hx').length).toBe(1);
  });

  test('a read-only member can highlight, sees everyone’s highlights, and still has no chat or notes requests', async ({page}) => {
    const {live} = await openDesk(page, 'reader', {highlights: [hl('hx', 'u-asha', 'Asha Rao', 'generate entropy', PAGE1.indexOf('generate entropy'))]});
    await expect(page.locator('.page .hl')).toHaveText('generate entropy');
    await page.getByRole('button', {name:'Tools',exact:true}).click();
    await page.locator('[data-act="hl-tool"]').click();
    await dragText(page, 'equilibrium states');
    await expect(page.locator('.page .hl.mine')).toHaveText('equilibrium states');
    await expect(page.locator('#notes [data-act="notes-tab"]')).toHaveCount(1);
    expect(live.calls.filter(c => /\/(chat|notes)/.test(c.path))).toHaveLength(0);
  });

  test('the Highlights tab lists them with the author, goes to the page, and removes my own', async ({page}) => {
    const {live} = await openDesk(page, 'owner', {highlights: [hl('hm', 'u1', 'Test User', 'The second law', 0, 2), hl('hx', 'u-asha', 'Asha Rao', 'equilibrium states', PAGE1.indexOf('equilibrium states'))]});
    await tab(page, 'hls');
    await expect(notesPane(page).locator('.ncard')).toHaveCount(2);
    await expect(notesPane(page).locator('.ncard', {hasText: 'Your highlight'})).toContainText('Page 2');
    await notesPane(page).locator('.ncard', {hasText: 'Your highlight'}).locator('[data-act="go-hl"]').click();
    await expect(page.locator('.pager')).toContainText('2');
    await notesPane(page).locator('.ncard', {hasText: 'Your highlight'}).locator('[data-act="hl-del"]').click();
    await expect.poll(() => live.on('DELETE', '/highlights/hm').length).toBe(1);
    await expect(notesPane(page).locator('.ncard')).toHaveCount(1);
  });

  test('a saved highlight whose text no longer matches the page is not painted', async ({page}) => {
    await openDesk(page, 'owner', {highlights: [{...hl('hz', 'u-asha', 'Asha Rao', 'equilibrium states', PAGE1.indexOf('equilibrium states')), quote: 'something else entirely'}]});
    await expect(page.locator('.page .hl')).toHaveCount(0);
  });
});

// UI/UX Phase 1, Issue 10 for organizations (#23, #24): the same pane edges as the personal desk.
test('organization desk: the chat edge hides and shows the chat, and drags wider', async ({page}) => {
  await signedIn(page);
  await openDesk(page);
  const chat = page.locator('.org-desk .chat'), edge = page.locator('.org-desk .dx-edge[data-edge="left"]');
  await expect(edge).toHaveCount(1);
  const w0 = Math.round((await chat.boundingBox())!.width);
  await edge.hover(); await edge.locator('.dx-edge-pill').click();
  await expect.poll(async () => Math.round((await chat.boundingBox())?.width ?? 0)).toBeLessThanOrEqual(1);
  await edge.hover(); await edge.locator('.dx-edge-pill').click();
  await expect.poll(async () => Math.round((await chat.boundingBox())!.width)).toBe(w0);
  const e = (await edge.boundingBox())!;
  await page.mouse.move(e.x + e.width / 2, e.y + e.height * 0.85); await page.mouse.down(); await page.mouse.move(e.x + e.width / 2 + 60, e.y + e.height * 0.85, {steps: 5}); await page.mouse.up();
  await expect.poll(async () => Math.round((await chat.boundingBox())!.width)).toBe(w0 + 60);
});
