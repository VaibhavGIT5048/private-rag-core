import {test, expect} from '@playwright/test';
import {mockApi, signedIn} from './mock-api';

/** P3: the sidebar's open and close control sits on the sidebar's edge and shows only on hover or keyboard focus. */
const opacity = (el: import('@playwright/test').Locator) => el.evaluate(n => Number(getComputedStyle(n).opacity));

test('on a desktop the edge handle is hidden until hover or focus, and closes and opens the sidebar', async ({page}) => {
  await page.setViewportSize({width: 1440, height: 900});
  await signedIn(page); await mockApi(page);
  await page.goto('studio.html?space=org');
  await expect(page.locator('.lx-shell .side')).toBeVisible();
  await expect(page.locator('.wtop [data-toggle-side]')).toBeHidden();                 // no always-on button on a desktop
  const handle = page.locator('.side-edge [data-toggle-side]');
  await page.mouse.move(900, 500);
  await expect.poll(() => opacity(handle)).toBe(0);
  const side = (await page.locator('.lx-shell .side').boundingBox())!, box = (await handle.boundingBox())!;
  expect(Math.abs(box.x + box.width / 2 - (side.x + side.width))).toBeLessThanOrEqual(2);   // centred on the edge
  await page.mouse.move(side.x + side.width, box.y + box.height / 2);
  await expect.poll(() => opacity(handle)).toBe(1);
  await expect(handle).toHaveAttribute('aria-expanded', 'true');
  await handle.click();
  await expect(page.locator('.lx-shell .side')).toBeHidden();
  await expect(handle).toHaveAttribute('aria-expanded', 'false');
  await expect(handle).toHaveAccessibleName('Show the sidebar');
  await page.mouse.move(900, 500);
  await handle.evaluate((b: HTMLElement) => b.blur());
  await expect.poll(() => opacity(handle)).toBe(0);
  await page.reload();
  await expect(page.locator('.lx-shell')).toBeVisible();
  await expect(page.locator('.lx-shell .side')).toBeHidden();                          // the choice is remembered
  await page.mouse.move(2, 450);
  await expect.poll(() => opacity(handle)).toBe(1);
  await handle.click();
  await expect(page.locator('.lx-shell .side')).toBeVisible();
});

test('keyboard focus shows the handle and Enter uses it', async ({page}) => {
  await page.setViewportSize({width: 1440, height: 900});
  await signedIn(page); await mockApi(page);
  await page.goto('studio.html?space=org');
  const handle = page.locator('.side-edge [data-toggle-side]');
  await page.mouse.move(900, 500);
  for (let i = 0; i < 40 && !(await handle.evaluate(b => b === document.activeElement)); i++) await page.keyboard.press('Tab');
  await expect(handle).toBeFocused();
  await expect.poll(() => opacity(handle)).toBe(1);
  await page.keyboard.press('Enter');
  await expect(page.locator('.lx-shell .side')).toBeHidden();
});

test('on a phone nothing changes: the top bar button stays and there is no edge handle', async ({page}) => {
  await page.setViewportSize({width: 390, height: 760});
  await signedIn(page); await mockApi(page);
  await page.goto('studio.html?space=org');
  await expect(page.locator('.wtop [data-toggle-side]')).toBeVisible();
  await expect(page.locator('.side-edge')).toBeHidden();
});
