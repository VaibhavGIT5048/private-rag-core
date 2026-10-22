import {test, expect, Page} from '@playwright/test';

/** The guided tutorial in the sample workspace (demo.html). It runs for a first-time visitor, can be
 *  skipped, remembers that it was seen, can be replayed from "See tutorial", and never loads in the
 *  real workspace. */

const SEEN = 'citely.tutorial.seen';
const open = async (page: Page, path = 'demo.html') => { await page.goto(path); await expect(page.locator('.lx-shell,.dx-shell')).toBeVisible(); };
const card = (page: Page) => page.locator('.ct-card');
const title = (page: Page) => page.locator('.ct-title');
const next = (page: Page) => page.locator('.ct-next');
/** Presses Next and waits until the card shows a different title (the page may reload in between). */
async function advance(page: Page) {
  const before = await title(page).textContent();
  await next(page).click();
  await expect(title(page)).not.toHaveText(before!);
}

test('a first-time visitor is welcomed, and Start walks the library then a conversation', async ({page}) => {
  const errors: string[] = []; page.on('pageerror', e => errors.push(e.message));
  await open(page);
  await expect(card(page)).toBeVisible();
  await expect(title(page)).toHaveText('Welcome to Citely.');
  await expect(card(page)).toContainText('sample workspace');
  await expect(page.locator('.ct-spot')).toBeHidden();                        // the welcome has no highlight
  await next(page).click();
  await expect(title(page)).toHaveText('Add your files');
  await expect(page.locator('.ct-spot')).toBeVisible();                       // it points at Upload
  const spot = await page.locator('.ct-spot').boundingBox(), upload = await page.locator('[data-upload]').first().boundingBox();
  expect(Math.abs(spot!.x + 8 - upload!.x)).toBeLessThan(3);
  const walked = ['Add your files'];
  for (let i = 0; i < 9; i++) {
    if ((await next(page).textContent())!.trim() === 'Finish') break;
    await advance(page);
    walked.push((await title(page).textContent())!);
  }
  expect(walked).toEqual(['Add your files', 'Group sources into folders', 'Every file, at a glance', 'Ask in plain language', 'Every claim has a receipt',
    'Your original, highlighted', 'Keep what matters', 'Audio overview', "That's the tour."]);
  await expect(page).toHaveURL(/desk=annual/);                                // the middle of the tour moved into a conversation
  await expect(page.locator('[data-citation]').first()).toBeVisible();        // the tour asked the suggested question itself
  await next(page).click();                                                   // Finish
  await expect(page.locator('.ct-root.ct-open')).toHaveCount(0);
  await expect(page.getByRole('button', {name: /See tutorial/})).toBeVisible();
  expect(await page.evaluate(k => localStorage.getItem(k), SEEN)).toBe('1');
  expect(errors).toEqual([]);
});

test('skipping or Escape ends it, it does not come back, and See tutorial replays it', async ({page}) => {
  await open(page);
  await expect(card(page)).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(page.locator('.ct-root.ct-open')).toHaveCount(0);
  await page.reload();
  await expect(page.locator('.lx-shell,.dx-shell')).toBeVisible();
  await page.waitForTimeout(1500);
  await expect(page.locator('.ct-root.ct-open')).toHaveCount(0);              // seen once: not shown again by itself
  await page.getByRole('button', {name: /See tutorial/}).click();
  await expect(title(page)).toHaveText('Add your files');                    // replay starts at the screen they are on
  await page.getByRole('button', {name: 'Skip'}).click();
  await expect(page.locator('.ct-root.ct-open')).toHaveCount(0);
});

test('See tutorial inside a conversation starts at the chat step', async ({page}) => {
  await page.addInitScript(k => localStorage.setItem(k, '1'), SEEN);
  await open(page, 'demo.html?desk=annual&space=org');
  await page.getByRole('button', {name: /See tutorial/}).click();
  await expect(title(page)).toHaveText('Ask in plain language');
  await expect(page.locator('.ct-spot')).toBeVisible();
});

test('the card is a dialog the keyboard can use: focus starts on Next and stays inside', async ({page}) => {
  await open(page);
  await expect(card(page)).toBeVisible();
  await expect(card(page)).toHaveAttribute('role', 'dialog');
  await expect(next(page)).toBeFocused();
  for (let i = 0; i < 6; i++) { await page.keyboard.press('Tab'); expect(await page.evaluate(() => !!document.activeElement?.closest('.ct-card'))).toBe(true); }
});

test('on a phone the panels that are not on screen are left out of the tour', async ({page}) => {
  await page.setViewportSize({width: 390, height: 844});
  await open(page);
  await next(page).click();
  await expect(page.locator('.ct-eyebrow')).toHaveText('STEP 1 OF 5');
  const titles: string[] = [(await title(page).textContent())!];
  while ((await next(page).textContent())!.trim() !== 'Finish') { await advance(page); titles.push((await title(page).textContent())!); }
  expect(titles).toEqual(['Add your files', 'Group sources into folders', 'Every file, at a glance', 'Ask in plain language', 'Every claim has a receipt', "That's the tour."]);
  const box = await card(page).boundingBox();
  expect(box!.x).toBeGreaterThanOrEqual(0); expect(box!.x + box!.width).toBeLessThanOrEqual(390);
});

test('the real workspace never loads the tutorial', async ({page}) => {
  await page.route(/127\.0\.0\.1:8000/, route => route.fulfill({status: 404, contentType: 'application/json', headers: {'access-control-allow-origin': '*'}, body: '{"detail":"x"}'}));
  await page.goto('studio.html');
  await page.waitForTimeout(1500);
  await expect(page.locator('.ct-root, .ct-pill')).toHaveCount(0);
  expect(await page.evaluate(() => typeof (window as any).CitelyTutorial)).toBe('undefined');
});
