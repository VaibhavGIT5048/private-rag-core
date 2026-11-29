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
  await expect(page.locator('h1')).toHaveText('Team');
  await expect(page.locator('.team-counts')).toHaveText('3 members · 1 invitation pending');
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
    await expect(page.locator('[data-remove-member], [data-resend], [data-revoke], #org-invite-form')).toHaveCount(0);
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
  await page.locator('[data-org-tab="settings"]').click();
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
