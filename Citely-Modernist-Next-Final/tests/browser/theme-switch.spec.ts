import {test, expect} from '@playwright/test';
import {mockApi, signedIn} from './mock-api';

// The design's colours follow data-mode on <html>; the workspace used to set it only on <body>, so a theme chosen while the page was open left the
// old colours in place until a reload. The choice must change the colours at once, in both directions, and the loader must follow it (it reads the same attribute).
test('choosing a theme in Settings changes the colours at once, in both directions', async ({page}) => {
  await signedIn(page); await mockApi(page);
  await page.addInitScript(() => localStorage.setItem('citely-modernist-mode', 'dark'));
  await page.goto('studio.html?space=org');
  await expect(page.locator('#file-search')).toBeVisible();
  const shell = () => page.locator('.lx-shell').evaluate(el => getComputedStyle(el).backgroundColor);
  const modes = () => page.evaluate(() => [document.documentElement.dataset.mode, document.body.dataset.mode]);
  expect(await modes()).toEqual(['dark', 'dark']);
  const dark = await shell();
  await page.locator('[data-menu="avatar"]').first().click();await page.locator('[data-view="settings"]').first().click();
  await page.locator('[data-settings-tab="Appearance"]').click();
  await page.locator('[data-theme-choice="light"]').click();
  expect(await modes()).toEqual(['light', 'light']);
  const light = await shell();
  expect(light).not.toBe(dark);
  await page.locator('[data-theme-choice="dark"]').click();
  expect(await modes()).toEqual(['dark', 'dark']);
  expect(await shell()).toBe(dark);
});
