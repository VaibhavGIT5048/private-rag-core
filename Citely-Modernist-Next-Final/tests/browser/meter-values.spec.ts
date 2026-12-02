import {test, expect, Page} from '@playwright/test';
import {mockApi, signedIn} from './mock-api';
import {orgApi, studyGroup} from './org-mock';

/** Pen-test finding 4: a percentage that is not a number is shown as "Unknown" (no bar), never as page markup, in every meter. */
const inHours = (h: number) => new Date(Date.now() + h * 3600_000).toISOString();
const BAD = ['"><b id=inj>x</b>', '50;background:red', 'NaN', {} as any, [] as any, true as any];
const personal = (v: any) => ({workspace: {id: 'w-personal', name: 'Personal', kind: 'personal'}, plan: {id: 'free', name: 'Free'},
  questions: {day: {used_percent: v, resets_at: inHours(4)}, five_hour: {used_percent: v, resets_at: inHours(4)}, week: {used_percent: v, resets_at: inHours(72)}},
  documents: {used: 1, limit: 10}, pages: {used: 1, limit: 300}, storage: {used_mb: 1, limit_mb: 100}, questions_per_document: {limit: 10}, members: {limit: 1}, upgrade: {payments: false, interest_form: true}});
const noMarkup = async (page: Page) => { await expect(page.locator('#inj, b#inj')).toHaveCount(0); expect(await page.locator('[style*="background:red"]').count()).toBe(0); };

for (const bad of BAD) {
  test(`personal meters with used_percent = ${JSON.stringify(bad)}: Unknown, no bar, no markup`, async ({page}) => {
    await signedIn(page); await mockApi(page, {allowance: personal(bad)});
    await page.goto('studio.html?space=org');
    const meters = page.locator('.lx-meters .meter');
    await expect(meters.first()).toContainText('Unknown');
    await expect(meters.first().locator('.bar')).toHaveCount(0);
    await page.locator('[data-menu="avatar"]').first().click();await page.locator('[data-view="settings"]').first().click(); await page.locator('[data-settings-tab="Billing"]').click();
    await expect(page.locator('.allow-row').first()).toContainText('Unknown');
    await expect(page.locator('.allow-row').first().locator('.bar')).toHaveCount(0);
    await noMarkup(page);
    await page.locator('[data-view="home"]').click(); await page.locator('button.lx-name[data-open="doc1"]').click();
    await expect(page.locator('#q-why')).toHaveText('5-hour limit Unknown · This week Unknown');
    await noMarkup(page);
  });
}

test('a real percentage outside 0 to 100 is clamped, and a fraction rounded', async ({page}) => {
  await signedIn(page); await mockApi(page, {allowance: {...personal(150), questions: {five_hour: {used_percent: 150, resets_at: inHours(4)}, day: {used_percent: 150, resets_at: inHours(4)}, week: {used_percent: 37.6, resets_at: inHours(72)}}}});
  await page.goto('studio.html?space=org');
  await expect(page.locator('.lx-meters .meter').first()).toContainText('100%');
  await expect(page.locator('.lx-meters .meter').nth(1)).toContainText('38%');
});

test('the organization limits and the desk meter chip are safe too', async ({page}) => {
  await signedIn(page); await mockApi(page);
  const api = await orgApi(page, {orgs: [studyGroup('owner')]});
  await page.route('**/workspace/allowance', route => route.fulfill({json: {workspace: {id: 'org-sg', name: 'Study Group', kind: 'org'}, plan: {id: 'organization', name: 'Organization'}, scope: 'member',
    questions: {day: {used_percent: '"><b id=inj>x</b>'}, week: {used_percent: 'NaN'}}, organization: {members: 5, questions: {day: {used_percent: '"><b id=inj>x</b>'}, week: {used_percent: {}}}},
    documents: {used: 1, limit: 10}, pages: {used: 1, limit: 300}, storage: {used_mb: 1, limit_mb: 100}, questions_per_document: {limit: 10}, members: {used: 3, limit: 6}, upgrade: {payments: false, interest_form: true}}}));
  await page.goto('studio.html?space=org&org=org-sg');
  await page.locator('[data-menu="avatar"]').first().click();await page.locator('[data-org-tab="settings"]').first().click(); await page.locator('.set-nav [data-org-view="limits"]').click();
  await expect(page.getByText('Your questions today', {exact: true}).locator('..')).toContainText('Unknown');
  await noMarkup(page);
  void api;
});
