import {test, expect, Page} from '@playwright/test';
import {mockApi, signedIn} from './mock-api';

/** P5: the personal workspace has no Team. P6: Citations stays "Soon" and says what it will be for. */
const open = async (page: Page, width: number) => {
  await page.setViewportSize({width, height: 900});
  await signedIn(page); await mockApi(page);
  await page.goto('studio.html?space=org');
  await expect(page.locator('.lx-shell')).toBeVisible();
  if (width < 760) await page.locator('.original-mobile-toggle').click();
};

for (const width of [390, 1440]) {
  test(`the personal sidebar has no Team at ${width}px`, async ({page}) => {
    await open(page, width);
    await expect(page.locator('.lx-tabs button')).toHaveText([/Overview/, /Library/, /Folders/, /Collections/, /Citations/]);   // Settings is in the profile menu (decision 8)
    await expect(page.locator('[data-view="team"]')).toHaveCount(0);
  });

  test(`Citations opens the saved-citations workspace, with no Soon badge, at ${width}px`, async ({page}) => {
    await open(page, width);
    await expect(page.locator('[data-view="citations"]')).not.toContainText('Soon');   // decision 1: it is built
    await page.locator('[data-view="citations"]').click();
    await expect(page.locator('.cites-empty')).toContainText('No kept citations yet');
    await expect(page.locator('.cites-empty')).toContainText('Keep citations');
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  });

}

test('a saved way back to the old personal Team page lands on Overview', async ({page}) => {
  await open(page, 1440);
  await page.locator('[data-view="home"]').click();                                          // start somewhere else
  await expect(page.locator('[data-key="view-home"]')).toBeVisible();
  await page.evaluate(() => (window as any).selectLibraryView('team'));
  await expect(page.locator('[data-key="view-overview"]')).toBeVisible();
  await expect(page.locator('main')).not.toContainText('coming soon');
});
