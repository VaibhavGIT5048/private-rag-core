import {test, expect} from '@playwright/test';
import {mockApi, signedIn} from './mock-api';
import {orgApi, studyGroup} from './org-mock';

test('the Citations page has no buttons for other pages, in the personal workspace and in an organization', async ({page}) => {
  await signedIn(page); await mockApi(page);
  await orgApi(page, {orgs: [studyGroup('owner')]});
  await page.goto('studio.html?space=org');
  await page.locator('[data-view="citations"]').click();
  await expect(page.locator('.cites-empty')).toBeVisible();                     // the saved-citations workspace (decision 1)
  await expect(page.locator('main [data-new-folder], main [data-new-collection], main [data-upload], main [data-org-upload]')).toHaveCount(0);
  await page.goto('studio.html?space=org&org=org-sg');
  await page.locator('[data-org-tab="citations"]').click();
  await expect(page.locator('.cites, .cites-empty').first()).toBeVisible();         // #66: the organization has the page too
  await expect(page.locator('.soon-card')).toHaveCount(0);
  await expect(page.locator('main [data-new-folder], main [data-new-collection], main [data-upload], main [data-org-upload]')).toHaveCount(0);
});

test.describe('cards lift on hover once they have arrived', () => {
  test.use({reducedMotion: 'no-preference'});
  const lift = (el: import('@playwright/test').Locator) => el.evaluate(e => new DOMMatrix(getComputedStyle(e).transform).m42);
  test('folder cards and grid file cards', async ({page}) => {
    await signedIn(page); const api = await mockApi(page);
    api.records.get('catalog')!.value.orgs[0].spaces[0].folders = [{id: 'f1', name: 'One'}];
    await page.goto('studio.html?space=org');
    await page.locator('[data-view="folders"]').click();
    const folder = page.locator('.fcard').first(); await folder.waitFor(); await page.waitForTimeout(900);
    await folder.hover(); await expect.poll(() => lift(folder)).toBeLessThan(-1);
    await page.locator('[data-view="home"]').click();
    await page.locator('[data-fileview="grid"]').click();
    const card = page.locator('.gcard').first(); await card.waitFor(); await page.waitForTimeout(900);
    await card.hover(); await expect.poll(() => lift(card)).toBeLessThan(-1);
  });
  test('avatar tiles', async ({page}) => {
    await signedIn(page); await mockApi(page);
    await page.goto('studio.html?space=org');
    await page.locator('[data-menu="avatar"]').first().click();await page.locator('[data-view="settings"]').first().click();
    const tile = page.locator('.av-tile').first(); await tile.waitFor(); await page.waitForTimeout(900);
    await tile.hover(); await expect.poll(() => lift(tile)).toBeLessThan(-1);
  });
});
