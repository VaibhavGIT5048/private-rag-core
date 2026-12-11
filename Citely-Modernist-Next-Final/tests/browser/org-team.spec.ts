import {test, expect, Page} from '@playwright/test';
import {mockApi, signedIn} from './mock-api';
import {orgApi, studyGroup, Role} from './org-mock';
import {liveApi, DEFAULT_PAGES} from './live-mock';

/** P7: the organization's Team page. Members moved here from Settings; cards, a detail panel, confirmed role changes, and
 *  email addresses for the owner only. The server's answers are the only truth the page draws. */
async function team(page: Page, role: Role, width = 1440) {
  await page.setViewportSize({width, height: 900});
  await signedIn(page); await mockApi(page);
  const api = await orgApi(page, {orgs: [studyGroup(role)]});
  await page.goto('studio.html?space=org&org=org-sg');
  await expect(page.locator('.lx-shell')).toBeVisible();
  if (width < 760) await page.locator('.original-mobile-toggle').click();
  await page.locator('[data-org-tab="team"]').click();
  await expect(page.locator('.team-grid .mem-card').first()).toBeVisible();
  return api;
}

test('the owner gets a Team page with counts, a card each, and the details of a person', async ({page}) => {
  await team(page, 'owner');
  await expect(page.locator('h1')).toHaveText('Study Group / Team');                  // #80 #81 the crumb is the title
  await expect(page.locator('.team-counts')).toContainText('3 members · 1 invitation pending');
  await expect(page.locator('.team-grid .mem-card[data-member]')).toHaveCount(3);
  await expect(page.locator('.team-grid .mem-card[data-invitation]')).toHaveCount(1);
  await page.locator('.mem-card[data-member="u-priya"] [data-person]').click();
  const panel = page.locator('#modal .person-panel');
  await expect(panel).toContainText('priya.shah@example.com');
  await expect(panel).toContainText('Joined');
  await expect(page.locator('[data-org-tab="team"]')).toHaveAttribute('aria-current', 'page');
});

test('a role change asks first: cancelling sends nothing, confirming sends it once', async ({page}) => {
  const api = await team(page, 'owner');
  const patches = () => api.calls.filter(c => c.method === 'PATCH' && c.path === '/orgs/org-sg/members/u-arjun');
  await page.locator('select[data-role-of="u-arjun"]').selectOption('editor');
  await expect(page.locator('#modal')).toContainText('Make arjun@example.com an editor?');
  await page.keyboard.press('Escape');
  await expect(page.locator('select[data-role-of="u-arjun"]')).toHaveValue('reader');
  expect(patches()).toHaveLength(0);
  await page.locator('select[data-role-of="u-arjun"]').selectOption('editor');
  await page.locator('#org-role-confirm').dblclick();
  await expect(page.locator('#toast')).toContainText('is now an editor');
  expect(patches()).toHaveLength(1);
});

for (const role of ['editor', 'reader'] as Role[]) {
  test(`a ${role} sees the cards without email addresses or admin controls, and is told what the role allows`, async ({page}) => {
    await team(page, role);
    await expect(page.locator('.team-role')).toContainText(role === 'editor' ? 'You are an editor' : 'You are a read-only member');
    await expect(page.locator('[data-remove-member], [data-resend], [data-revoke], #org-invite-form, [data-invite-open], .team-left')).toHaveCount(0);
    await expect(page.locator('select[data-role-of]')).toHaveCount(0);                  // plain labels, not greyed-out controls
    await expect(page.locator('.mem-card[data-member="u-priya"] .mem-role')).toHaveText(/^(Editor|Read-only)$/);
    await expect(page.locator('.org-members-lock')).toHaveCount(0);                     // the role line already says it
    await expect(page.locator('.team-grid')).not.toContainText('@');
    await page.locator('.mem-card [data-person]').first().click();
    await expect(page.locator('#modal .person-panel')).not.toContainText('@');
  });
}

test('Settings no longer has a Members tab', async ({page}) => {
  await team(page, 'owner');
  await page.locator('[data-menu="avatar"]').first().click();await page.locator('[data-org-tab="settings"]').first().click();
  await expect(page.locator('.set-nav [data-org-view]')).toHaveText(['General', 'Profile', 'Documents', 'Limits']);
});

test('the Team page fits a phone', async ({page}) => {
  await team(page, 'owner', 390);
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
});

test('an open desk follows a role change told by the server: a demoted editor loses the composer', async ({page}) => {
  await signedIn(page); await mockApi(page);
  const api = await orgApi(page, {orgs: [studyGroup('editor')]});
  const live = await liveApi(page, {role: 'editor', messages: [], pages: DEFAULT_PAGES()});
  await page.goto('studio.html?space=org&org=org-sg');
  await page.locator('[data-org-open="od1"]').first().click();
  await expect(page.locator('.conn')).toHaveAttribute('data-state', 'live');
  await expect(page.locator('#msg')).toBeVisible();
  api.orgs[0].members.find(m => m.id === 'u1')!.role = 'reader';     // the server's truth changed
  live.push({t: 'role', role: 'reader'});
  await expect(page.locator('.composer .locked')).toContainText("You're watching this conversation");
  await expect(page.locator('#msg')).toHaveCount(0);
});

/** Card motion (owner, 2026-11-30), the design's own card pattern: cards rise in one after another on arrival, lift on hover,
 *  a redraw never replays the entrance, and reduced motion keeps everything still. */
test.describe('with motion on', () => {
  test.use({reducedMotion: 'no-preference'});                                    // the suite runs with reduced motion by default (playwright.config.ts)

test('Team cards rise in once, one after another, and a redraw does not replay it', async ({page}) => {
  await team(page, 'owner');
  const cards = page.locator('.team-grid .mem-card');
  await expect(cards.first()).toHaveClass(/\benter\b/);
  const motion = await cards.evaluateAll(els => els.map(e => [getComputedStyle(e).animationName, getComputedStyle(e).animationDelay]));
  expect(motion.every(([name]) => name === 'row-in')).toBe(true);
  expect(motion.map(([, d]) => parseFloat(d))).toEqual([0, 0.055, 0.11, 0.165]);   // the pending invitation comes last
  await page.evaluate(() => (window as any).render());
  await expect(cards.first()).not.toHaveClass(/\benter\b/);
  await page.locator('[data-org-tab="library"]').click();
  await page.locator('[data-org-tab="team"]').click();
  await expect(cards.first()).toHaveClass(/\benter\b/);                            // a new visit greets again
});

test('a card lifts on hover and on keyboard focus, and settles back', async ({page}) => {
  await team(page, 'owner');
  await page.waitForTimeout(800);                                                 // the entrance has finished
  const card = page.locator('.mem-card[data-member="u-priya"]');
  const lift = () => card.evaluate(e => new DOMMatrix(getComputedStyle(e).transform).m42);
  await card.hover();
  await expect.poll(lift).toBeLessThan(-1);
  await page.mouse.move(5, 5);
  await expect.poll(lift).toBe(0);
  await card.locator('[data-person]').focus();
  await expect.poll(lift).toBeLessThan(-1);
});

test('the details panel rows arrive in turn', async ({page}) => {
  await team(page, 'owner');
  await page.locator('.mem-card[data-member="u-priya"] [data-person]').click();
  const delays = await page.locator('#modal .person-panel .lrow').evaluateAll(els => els.map(e => parseFloat(getComputedStyle(e).animationDelay)));
  expect(delays.length).toBeGreaterThan(2);
  expect(delays).toEqual([...delays].sort((a, b) => a - b));
  expect(delays.at(-1)!).toBeGreaterThan(0);
});

});

test('with reduced motion nothing moves', async ({page}) => {
  await page.emulateMedia({reducedMotion: 'reduce'});
  await team(page, 'owner');
  const card = page.locator('.mem-card[data-member="u-priya"]');
  expect(await card.evaluate(e => getComputedStyle(e).animationName)).toBe('none');
  await card.hover();
  expect(await card.evaluate(e => getComputedStyle(e).transitionDuration)).toBe('0s');
});
