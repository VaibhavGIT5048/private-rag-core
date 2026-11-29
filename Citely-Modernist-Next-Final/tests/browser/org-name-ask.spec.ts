import {test, expect, Page} from '@playwright/test';
import {mockApi, signedIn} from './mock-api';
import {orgApi, studyGroup, Role} from './org-mock';

/** Owner decision b (2026-11-30): a person with no name is asked for one, so teammates never see identical "Member" cards. */
async function enter(page: Page, role: Role, name: string | null = null, view: 'library' | 'team' = 'library') {
  await signedIn(page);
  await mockApi(page, {me: {name} as any});
  const api = await orgApi(page, {orgs: [studyGroup(role)]});
  await page.goto('studio.html?space=org&org=org-sg');
  await expect(page.locator('.lx-shell')).toBeVisible();
  if (view === 'team') await page.locator('[data-org-tab="team"]').click();
  return api;
}

test('someone with no name is asked once, saves it, and the question goes away everywhere', async ({page}) => {
  const api = await enter(page, 'editor');
  const ask = page.locator('[data-name-ask]');
  await expect(ask).toContainText('What should your team call you?');
  await ask.locator('input').fill('   ');
  await ask.locator('button[type=submit]').click();
  await expect(ask.locator('.form-error')).toHaveText('Enter your name.');
  expect(api.calls.filter(c => c.path === '/me/name')).toHaveLength(0);
  await ask.locator('input').fill('Arjun Mehta');
  await ask.locator('button[type=submit]').dblclick();
  await expect(page.locator('#toast')).toContainText('Name saved.');
  expect(api.calls.filter(c => c.method === 'PATCH' && c.path === '/me/name')).toHaveLength(1);
  await expect(page.locator('[data-name-ask]')).toHaveCount(0);
  await page.locator('[data-org-tab="team"]').click();
  await expect(page.locator('[data-name-ask]')).toHaveCount(0);
  await expect(page.locator('.mem-card[data-member="u1"] .mem-who strong')).toHaveText('Arjun Mehta (you)');
});

test('"Not now" hides the question for this visit without saving anything', async ({page}) => {
  const api = await enter(page, 'reader');
  await page.locator('[data-name-later]').click();
  await expect(page.locator('[data-name-ask]')).toHaveCount(0);
  await page.locator('[data-org-tab="team"]').click();
  await expect(page.locator('[data-name-ask]')).toHaveCount(0);
  expect(api.calls.filter(c => c.path === '/me/name')).toHaveLength(0);
});

test('a named person is never asked', async ({page}) => {
  await enter(page, 'editor', 'Priya Named');
  await expect(page.locator('.org-row').first()).toBeVisible();
  await expect(page.locator('[data-name-ask]')).toHaveCount(0);
});

test('on the Team page an unnamed person is asked on their own card, and others show as "Unnamed member" with their join date', async ({page}) => {
  await enter(page, 'reader', null, 'team');
  await expect(page.locator('.team-page [data-name-ask]')).toBeVisible();
  const others = page.locator('.mem-card[data-member]:not([data-member="u1"])');
  await expect(others.filter({hasText: 'Unnamed member'}).first()).toContainText('Joined');
  await expect(page.locator('.team-grid')).not.toContainText(/^Member$/);
  await expect(page.locator('.team-grid')).not.toContainText('@');
});

test('the owner still sees an unnamed member by email', async ({page}) => {
  await enter(page, 'owner', 'Test Owner', 'team');
  await expect(page.locator('.mem-card[data-member="u-arjun"] .mem-who strong')).toHaveText('arjun@example.com');
});

for (const width of [390, 768, 1440]) {
  test(`the name question never covers the file list: a file still opens at ${width}px`, async ({page}) => {
    await page.setViewportSize({width, height: 900});
    await enter(page, 'owner');
    await expect(page.locator('[data-name-ask]')).toBeVisible();
    await expect(page.locator('[data-citely-loader]')).toHaveCount(0);
    const covered = await page.evaluate(() => {
      const ask = document.querySelector('[data-name-ask]')!.getBoundingClientRect();
      return [...document.querySelectorAll('.org-row, .lx-toolbar, [data-org-open]')].filter(el => {
        const b = el.getBoundingClientRect(); return b.height > 0 && b.top < ask.bottom - 1 && b.bottom > ask.top + 1 && b.left < ask.right && b.right > ask.left;
      }).map(el => el.className.toString());
    });
    expect(covered).toEqual([]);
    await page.locator('[data-org-open="od1"]').first().click({timeout: 6000});
    await expect(page.locator('.org-desk, .org-reader').first()).toBeVisible();
  });
}
