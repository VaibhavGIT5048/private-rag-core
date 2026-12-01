import {test, expect} from '@playwright/test';
import {mockApi, signedIn} from './mock-api';
import {orgApi, studyGroup} from './org-mock';
import {liveApi, DEFAULT_PAGES} from './live-mock';

// #71 (owner decision 3, 2026-12-01): the 24-hour Team quick note is dropped. Nothing of it is drawn and nothing asks for it, on
// Team or on the desk. Its emoji moved into the chat as reactions (#72, org-desk.spec.ts).
test.beforeEach(async ({page}) => { await signedIn(page); await mockApi(page, {me: {name: 'Test Person'} as any}); });

for (const role of ['owner', 'reader'] as const) {
  test(`no quick notes on Team for ${role === 'owner' ? 'the owner' : 'a read-only member'}`, async ({page}) => {
    const api = await orgApi(page, {orgs: [studyGroup(role)]});
    await page.goto('studio.html?space=org&org=org-sg');
    await page.locator('[data-org-tab="team"]').click();
    await expect(page.locator('.mem-card').first()).toBeVisible();
    await expect(page.locator('.qn-compose,.qn-note,.qn-slot,[data-qn-text],.qn-react-btn')).toHaveCount(0);
    await expect(page.locator('body')).not.toContainText('Your quick note');
    await page.evaluate(() => window.dispatchEvent(new Event('focus')));
    await page.waitForTimeout(300);
    expect(api.calls.filter(c => c.path.includes('quick-notes'))).toEqual([]);
  });
}

test('the desk presence list shows people without a note dot, and asks for no notes', async ({page}) => {
  const api = await orgApi(page, {orgs: [studyGroup('owner')]});
  await liveApi(page, {role: 'owner', pages: DEFAULT_PAGES(), messages: []});
  await page.goto('studio.html?space=org&org=org-sg');
  await page.locator('[data-org-open="od1"]').first().click();
  await expect(page.locator('.conn')).toHaveAttribute('data-state', 'live');
  await expect(page.locator('#presence .av').first()).toBeVisible();
  await expect(page.locator('#presence .qn-who,#presence .qn-dot')).toHaveCount(0);
  expect(api.calls.filter(c => c.path.includes('quick-notes'))).toEqual([]);
});
