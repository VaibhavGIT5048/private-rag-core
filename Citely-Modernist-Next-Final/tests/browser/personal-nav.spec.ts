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
    await expect(page.locator('.lx-tabs button')).toHaveText([/Overview/, /Library/, /Folders/, /Collections/, /Citations/, /Settings/]);
    await expect(page.locator('[data-view="team"]')).toHaveCount(0);
  });

  test(`Citations explains what it is for and stays "Soon" at ${width}px`, async ({page}) => {
    await open(page, width);
    await expect(page.locator('[data-view="citations"]')).toContainText('Soon');
    await page.locator('[data-view="citations"]').click();
    const card = page.locator('.soon-card');
    await expect(card.locator('.tag')).toHaveText('Soon');
    await expect(card).toContainText('Citations collects every passage you keep from your documents, with its source and page, in one place. Build a reference list, check a claim against its source, and export it for a report or paper.');
    await expect(card).toContainText('It is not available yet');
    await expect(card.locator('button, a')).toHaveCount(1);                                  // only a way back
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    await card.getByRole('button', {name: 'Back to Overview'}).click();
    await expect(page.locator('[data-key="view-overview"]')).toBeVisible();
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
