import {test, expect} from '@playwright/test';

// Checks asked for at the review of P3 and P4.
import {mockApi, signedIn} from './mock-api';
import {orgApi, studyGroup} from './org-mock';

test('a suspended organization with the sidebar closed can still open it on a desktop (P3)', async ({page}) => {
  await page.setViewportSize({width: 1440, height: 900});
  await signedIn(page);
  await page.addInitScript(() => localStorage.setItem('citely-side-collapsed', '1'));
  await mockApi(page);
  await orgApi(page, {orgs: [studyGroup('owner', {state: 'suspended'} as any)]});
  await page.goto('studio.html?space=org&org=org-sg');
  await expect(page.locator('.lx-shell')).toBeVisible();
  const reachable = await page.locator('[data-toggle-side]').evaluateAll(bs => bs.some(b => (b as HTMLElement).offsetParent !== null || getComputedStyle(b).position === 'fixed'));
  expect(reachable).toBe(true);
});

test('one pinch is one zoom step, however many times the desk was redrawn (P4)', async ({page}) => {
  await signedIn(page); await mockApi(page);
  await page.goto('studio.html?space=org');
  await page.locator('button.lx-name[data-open="doc1"]').click();
  await expect(page.locator('#paper-viewport')).toBeVisible();
  for (let i = 0; i < 3; i++) await page.evaluate(() => (window as any).render());       // the desk is rebound each time
  const box = (await page.locator('#paper-viewport').boundingBox())!;
  await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
  await page.keyboard.down('Control'); await page.mouse.wheel(0, -20); await page.keyboard.up('Control');
  await expect.poll(() => page.evaluate(() => document.querySelector('.zoom-control output')!.textContent)).toBe('111%');
});

test('a text page zooms in place: the page element stays (P4)', async ({page}) => {
  await signedIn(page); await mockApi(page);
  await page.goto('studio.html?space=org');
  await page.locator('button.lx-name[data-open="doc1"]').click();
  await expect(page.locator('#paper [data-page-text]')).toBeVisible();
  await page.waitForTimeout(600);                                                      // the desk's first loads have drawn
  await page.evaluate(() => { (document.querySelector('#paper') as any).__same = true; });
  const tall = async () => (await page.locator('#paper h1').boundingBox())!.height;      // the page fits its pane; the zoom scales what is on it
  const before = await tall();
  await page.keyboard.press('ControlOrMeta+Equal'); await page.keyboard.press('ControlOrMeta+Equal');
  expect(await page.evaluate(() => (document.querySelector('#paper') as any).__same)).toBe(true);
  expect(await tall()).toBeGreaterThan(before);
});
