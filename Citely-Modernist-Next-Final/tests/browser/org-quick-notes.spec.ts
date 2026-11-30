import {test, expect, Page} from '@playwright/test';
import {mockApi, signedIn} from './mock-api';
import {orgApi, studyGroup, Role} from './org-mock';
import {liveApi, DEFAULT_PAGES} from './live-mock';

/** P8: a member's quick note on the Team page: posted for everyone or chosen teammates, 24 hours, with reactions. */
const later = () => new Date(Date.now() + 20 * 3600_000).toISOString();
const priya = (over: any = {}) => ({id: 'qn-priya', author: {id: 'u-priya', name: 'Priya Shah'}, text: 'In the library till 3', created_at: new Date().toISOString(), expires_at: later(), ...over});

async function team(page: Page, role: Role, opts: any = {}, width = 1440) {
  await page.setViewportSize({width, height: 900});
  await signedIn(page); await mockApi(page, {me: {name: 'Test Person'} as any});
  const api = await orgApi(page, {orgs: [studyGroup(role)], ...opts});
  await page.goto('studio.html?space=org&org=org-sg');
  await expect(page.locator('.lx-shell')).toBeVisible();
  if (width < 760) await page.locator('.original-mobile-toggle').click();
  await page.locator('[data-org-tab="team"]').click();
  await expect(page.locator('.team-grid .mem-card').first()).toBeVisible();
  return api;
}
const posts = (api: any) => api.calls.filter((c: any) => c.method === 'PUT' && c.path === '/orgs/org-sg/quick-notes/mine');

for (const role of ['owner', 'reader'] as Role[]) {
  test(`a ${role} posts a note for everyone; it shows on their card with its 24 hour life`, async ({page}) => {
    const api = await team(page, role);
    const box = page.locator('.qn-compose');
    await expect(box).toContainText('disappears in 24 hours');
    await expect(box.locator('[data-qn-post]')).toBeDisabled();
    await box.locator('[data-qn-text]').fill('Out till 3, ping me after');
    await expect(box.locator('.qn-count')).toHaveText('25/120');
    await box.locator('[data-qn-post]').dblclick();
    await expect(page.locator('.mem-card[data-member="u1"] .qn-text')).toHaveText('Out till 3, ping me after');
    expect(posts(api)).toHaveLength(1);
    expect(posts(api)[0].body).toMatchObject({text: 'Out till 3, ping me after', audience: 'everyone', recipients: []});
    expect(posts(api)[0].body.client_id).toMatch(/^[A-Za-z0-9-]{8,64}$/);
    await expect(box.locator('[data-qn-text]')).toHaveValue('');
    await page.locator('.mem-card[data-member="u1"] [data-qn-delete]').click();
    await expect(page.locator('.mem-card[data-member="u1"] .qn-text')).toHaveCount(0);
  });
}

test('chosen teammates: nothing can be posted until someone is picked, and only they are sent', async ({page}) => {
  const api = await team(page, 'editor');
  await page.locator('[data-qn-text]').fill('Just for you two');
  await page.locator('[data-qn-audience]').selectOption('chosen');
  await expect(page.locator('[data-qn-post]')).toBeDisabled();
  await expect(page.locator('.qn-people label')).not.toContainText(['Test Person']);      // not yourself
  await page.locator('.qn-people input[value="u-priya"]').check();
  await page.locator('[data-qn-post]').click();
  await expect(page.locator('.mem-card[data-member="u1"] .qn-for')).toHaveText('For 1 teammate');
  expect(posts(api)[0].body).toMatchObject({audience: 'chosen', recipients: ['u-priya']});
});

test('a failed post keeps the words, says why, and the retry reuses the same key', async ({page}) => {
  const api = await team(page, 'editor', {fail: {'PUT /orgs/org-sg/quick-notes/mine': {status: 500, detail: 'Try again shortly.', times: 1}}});
  await page.locator('[data-qn-text]').fill('Keep me');
  await page.locator('[data-qn-post]').click();
  await expect(page.locator('.qn-compose .form-error')).toHaveText('Try again shortly.');
  await expect(page.locator('[data-qn-text]')).toHaveValue('Keep me');
  await page.locator('[data-qn-post]').click();
  await expect(page.locator('.mem-card[data-member="u1"] .qn-text')).toHaveText('Keep me');
  expect(posts(api)).toHaveLength(2);
  expect(posts(api)[1].body.client_id).toBe(posts(api)[0].body.client_id);
});

test('reactions are subtle, like WhatsApp: a floating row of six, and one small pill on the note', async ({page}) => {
  const api = await team(page, 'reader', {quickNotes: [priya({reactions: [{emoji: 'thumbs_up', count: 2, mine: false}]})]});
  const card = page.locator('.mem-card[data-member="u-priya"]'), pill = card.locator('.qn-pill');
  await expect(card.locator('.qn-text')).toHaveText('In the library till 3');
  await expect(card.locator('[data-qn-delete]')).toHaveCount(0);                        // not mine, and I am not the owner
  await expect(pill).toHaveCount(1);
  await expect(pill).toHaveAccessibleName('Reactions: Thumbs up 2');
  expect((await pill.boundingBox())!.height).toBeLessThanOrEqual(24);                    // small, sitting on the note's edge
  const note = (await card.locator('.qn-bubble').boundingBox())!, p = (await pill.boundingBox())!;
  expect(p.y).toBeLessThan(note.y + note.height);
  expect(p.y + p.height).toBeGreaterThan(note.y + note.height);
  const tall = (await card.boundingBox())!.height;
  await card.locator('.qn-react-btn').click();
  const row = card.locator('.qn-palette');
  await expect(row.locator('button')).toHaveCount(6);
  expect((await card.boundingBox())!.height).toBe(tall);                                 // the row floats: nothing is pushed down
  expect((await row.boundingBox())!.height).toBeLessThanOrEqual(40);
  await expect.poll(async () => {                                                      // beside the smiley, on its line, not above the note
    const r = (await row.boundingBox())!, s = (await card.locator('.qn-react-btn').boundingBox())!, own = (await card.boundingBox())!;
    return [Math.abs(r.y + r.height / 2 - s.y - s.height / 2) <= 4, r.x + r.width <= s.x + 1, s.x - (r.x + r.width) <= 12, r.x >= own.x];
  }).toEqual([true, true, true, true]);
  for (const image of await row.locator('img').all()) {
    expect((await image.boundingBox())!.width).toBeLessThanOrEqual(20);
    expect(await image.evaluate((i: HTMLImageElement) => i.naturalWidth)).toBeGreaterThan(0);
  }
  await row.locator('[data-qn-react="fire"]').click();
  await expect(card.locator('.qn-palette')).toHaveCount(0);
  await expect(pill).toHaveAccessibleName('Reactions: Thumbs up 2, Fire 1. You reacted.');
  await expect(pill.locator('img')).toHaveCount(2);
  await expect(pill).toContainText('3');
  await pill.click();                                                                  // the pill opens the row; mine is marked
  await expect(row.locator('[data-qn-react="fire"]')).toHaveAttribute('aria-pressed', 'true');
  await expect(row.locator('[data-qn-react="thumbs_up"]')).toHaveAttribute('aria-pressed', 'false');
  await row.locator('[data-qn-react="fire"]').click();
  await expect(pill).toHaveAccessibleName('Reactions: Thumbs up 2');
  await pill.click();
  await page.keyboard.press('Escape');
  await expect(card.locator('.qn-palette')).toHaveCount(0);
  await pill.click();
  await page.locator('h1').click();                                                     // a click elsewhere closes the row
  await expect(card.locator('.qn-palette')).toHaveCount(0);
  expect(api.calls.filter(c => c.path === '/orgs/org-sg/quick-notes/qn-priya/reactions/fire').map(c => c.method)).toEqual(['PUT', 'DELETE']);
  const gap = await page.locator('.mem-card[data-member="u-arjun"]').evaluate(c => c.querySelector('.mem-acts')!.getBoundingClientRect().top - c.querySelector('.mem-who')!.getBoundingClientRect().bottom);
  expect(gap).toBeLessThan(20);                                                        // a neighbour's note does not stretch this card's inside
});

test('the owner can remove anyone\'s note; note text is shown as text, never markup', async ({page}) => {
  await team(page, 'owner', {quickNotes: [priya({text: '<img src=x onerror="window.__qn=1">'})]});
  const card = page.locator('.mem-card[data-member="u-priya"]');
  await expect(card.locator('.qn-text')).toHaveText('<img src=x onerror="window.__qn=1">');
  expect(await page.evaluate(() => (window as any).__qn)).toBeUndefined();
  await card.locator('[data-qn-delete]').click();
  await expect(card.locator('.qn-text')).toHaveCount(0);
});

test('notes that arrive later show on the next look, without wiping what is being typed', async ({page}) => {
  const api = await team(page, 'editor');
  await page.locator('[data-qn-text]').fill('half written');
  (api.orgs[0] as any).quick.push({reactions: [], audience: 'everyone', to: [], ...priya()});
  await page.evaluate(() => window.dispatchEvent(new Event('focus')));
  await expect(page.locator('.mem-card[data-member="u-priya"] .qn-text')).toHaveText('In the library till 3');
  await expect(page.locator('[data-qn-text]')).toHaveValue('half written');
});

test('a load failure is shown with a retry, never as "no notes"', async ({page}) => {
  await team(page, 'reader', {quickNotes: [priya()], fail: {'GET /orgs/org-sg/quick-notes': {status: 500, detail: 'x', times: 1}}});
  await expect(page.locator('.qn-compose .qn-failed')).toContainText('Quick notes could not be loaded');
  await page.locator('[data-qn-retry]').click();
  await expect(page.locator('.mem-card[data-member="u-priya"] .qn-text')).toBeVisible();
});

test('the desk presence list shows a note beside the person', async ({page}) => {
  await signedIn(page); await mockApi(page, {me: {name: 'Test Person'} as any});
  await orgApi(page, {orgs: [studyGroup('editor')], quickNotes: [priya()]});
  const live = await liveApi(page, {role: 'editor', messages: [], pages: DEFAULT_PAGES()});
  await page.goto('studio.html?space=org&org=org-sg');
  await page.locator('[data-org-open="od1"]').first().click();
  await expect(page.locator('.conn')).toHaveAttribute('data-state', 'live');
  live.push({t: 'presence', users: [{id: 'u-priya', name: 'Priya Shah'}]});
  const who = page.locator('#presence .qn-who[data-user="u-priya"]');
  await expect(who).toHaveAttribute('title', 'Priya Shah: In the library till 3');
  await expect(who.locator('.qn-dot')).toBeVisible();
});

test('the quick notes fit a phone', async ({page}) => {
  await team(page, 'owner', {quickNotes: [priya({text: 'x'.repeat(120)})]}, 390);
  await expect(page.locator('.mem-card[data-member="u-priya"] .qn-text')).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
});

test('a note the server refuses shows the server\'s own sentence and keeps the words', async ({page}) => {
  await team(page, 'editor', {fail: {'PUT /orgs/org-sg/quick-notes/mine': {status: 422, code: 'not_plain', detail: 'Use plain text: hidden or direction-changing characters are not allowed.', times: 1}}});
  await page.locator('[data-qn-text]').fill('ok‮gnp.exe');
  await page.locator('[data-qn-post]').click();
  await expect(page.locator('.qn-compose .form-error')).toHaveText('Use plain text: hidden or direction-changing characters are not allowed.');
  await expect(page.locator('[data-qn-text]')).toHaveValue('ok‮gnp.exe');
});

test('a refused read (too many) keeps the notes already shown', async ({page}) => {
  const api = await team(page, 'reader', {quickNotes: [priya()]});
  await expect(page.locator('.mem-card[data-member="u-priya"] .qn-text')).toBeVisible();
  await page.route('**/orgs/org-sg/quick-notes', route => route.request().method() === 'GET'
    ? route.fulfill({status: 429, json: {detail: 'Too many requests. Try again later.', code: 'too_many'}}) : route.fallback());
  await page.evaluate(() => window.dispatchEvent(new Event('focus')));
  await expect(page.locator('.qn-compose .qn-failed')).toBeVisible();
  await expect(page.locator('.mem-card[data-member="u-priya"] .qn-text')).toHaveText('In the library till 3');
});
