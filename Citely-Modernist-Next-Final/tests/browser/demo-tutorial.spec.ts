import {test, expect, Page} from '@playwright/test';

/** The guided tutorial in the sample workspace (demo.html). It runs for a first-time visitor, can be
 *  skipped, remembers that it was seen, can be replayed from "See tutorial", walks Tools in the same
 *  order as the menu (Highlighter, then Audio overview) and never loads in the real workspace. */

const SEEN = 'citely.tutorial.seen';
const open = async (page: Page, path = 'demo.html') => { await page.goto(path); await expect(page.locator('.lx-shell,.dx-shell')).toBeVisible(); };
const card = (page: Page) => page.locator('.ct-card');
const title = (page: Page) => page.locator('.ct-title');
const next = (page: Page) => page.locator('.ct-next');
const titleOf = async (page: Page) => ((await title(page).textContent()) ?? '').trim();
/** Presses Next and waits until the card shows a different title (the page may reload in between). */
async function advance(page: Page) {
  const before = await titleOf(page);
  await next(page).click();
  await expect(title(page)).not.toHaveText(before);
}
/** The overlapping area between the highlight and a page element, as a fraction of the element. */
// The spotlight settles a moment after the card's title changes, so callers poll this rather than read it once
// (a single read right after a step caught it mid-move in CI and saw 0). Missing elements count as 0, not a throw.
async function covers(page: Page, selector: string) {
  return page.evaluate(sel => {
    const spot = document.querySelector('.ct-spot'), target = document.querySelector(sel);
    if (!spot || !target) return 0;
    const s = spot.getBoundingClientRect(), e = target.getBoundingClientRect();
    const w = Math.max(0, Math.min(s.right, e.right) - Math.max(s.left, e.left)), h = Math.max(0, Math.min(s.bottom, e.bottom) - Math.max(s.top, e.top));
    return (w * h) / (e.width * e.height);
  }, selector);
}
/** Moves through the library steps into the conversation and stops on "Ask in your own words". */
async function toAsk(page: Page) {
  await open(page);
  await expect(card(page)).toBeVisible();
  await next(page).click();                                                          // Start tutorial
  for (const t of ['Add your files', 'Group sources into folders', 'Every file, at a glance']) { await expect(title(page)).toHaveText(t); await next(page).click(); }
  await expect(title(page)).toHaveText('Ask in your own words');
}

test('a first-time visitor is welcomed and the tour walks the library, a question, highlighter and audio', async ({page}) => {
  const errors: string[] = []; page.on('pageerror', e => errors.push(e.message));
  await open(page);
  await expect(title(page)).toHaveText('Welcome to Citely.');
  await expect(card(page)).toContainText('sample workspace');
  await expect(page.locator('.ct-spot')).toBeHidden();                               // the welcome has no highlight
  await next(page).click();
  await expect(title(page)).toHaveText('Add your files');
  await expect(page.locator('.ct-spot')).toBeVisible();
  await expect.poll(() => covers(page, '[data-upload]')).toBeGreaterThan(0.95);                 // it points at Upload
  await next(page).click(); await expect(title(page)).toHaveText('Group sources into folders');
  await next(page).click(); await expect(title(page)).toHaveText('Every file, at a glance');
  await next(page).click(); await expect(title(page)).toHaveText('Ask in your own words');
  await expect(page).toHaveURL(/desk=annual/);                                       // it moved into a conversation

  // The chat step waits for the visitor: three sample questions to click, or they can type one.
  await expect(next(page)).toBeDisabled();
  await expect(page.locator('.ct-chips button')).toHaveCount(3);
  await expect(page.locator('.ct-chips button').first()).toContainText('revenue growth');
  await page.locator('.ct-chips button').first().click();
  await expect(title(page)).toHaveText('An answer from your file');                  // it moved on by itself once the answer arrived
  await expect(page.locator('[data-citation]').first()).toBeVisible();
  await advance(page); await expect(title(page)).toHaveText('Every claim has a receipt');
  await advance(page); await expect(title(page)).toHaveText('Your original, highlighted');
  await expect(page.locator('.current-citation').first()).toBeVisible();             // Next on the citation step opened the passage
  await advance(page); await expect(title(page)).toHaveText('Keep what matters');

  // Tools, in the menu's own order: Highlighter first, with its whole story, then Audio overview.
  await advance(page); await expect(title(page)).toHaveText('Tools: Highlighter');
  await expect(page.locator('#dx-pop-tools')).toBeVisible();                         // the menu is open
  await expect.poll(() => covers(page, '#highlight-tool')).toBeGreaterThan(0.95);              // and the highlight is on that menu item
  await advance(page); await expect(title(page)).toHaveText('Select text to highlight');
  await expect(page.locator('#highlight-tool')).toHaveAttribute('aria-pressed', 'true');   // turned on for them
  await expect(next(page)).toBeDisabled();
  await page.locator('.ct-assist').click();                                          // "Highlight one for me"
  await expect(title(page)).toHaveText('Your highlights');                           // saved, so it moved on
  await expect(page.locator('[data-dx-tab="hls"] sup')).toHaveText('1');
  await expect(page.locator('.highlight-card')).toHaveCount(1);
  await advance(page); await expect(title(page)).toHaveText('Keep citations');
  await expect.poll(() => covers(page, '#keep-citations')).toBeGreaterThan(0.95);
  await advance(page); await expect(title(page)).toHaveText('Tools: Audio overview');
  await expect(page.locator('#highlight-tool')).toHaveAttribute('aria-pressed', 'false'); // the highlighter was turned back off
  await expect.poll(() => covers(page, '[data-au-toggle]')).toBeGreaterThan(0.95);              // the highlight is on Audio overview, not on Highlighter
  await advance(page); await expect(title(page)).toHaveText('Make it yours');
  await expect(page.locator('dialog[open] .ct-root')).toHaveCount(1);                // the card sits inside the open dialog, not behind it
  await expect(page.locator('dialog[open] .dx-au')).toBeVisible();
  await advance(page); await expect(title(page)).toHaveText('Listen');
  await expect(page.locator('#dx-player')).toBeVisible();
  await advance(page); await expect(title(page)).toHaveText("That's the tour.");
  await next(page).click();                                                          // Finish
  await expect(page.locator('.ct-root.ct-open')).toHaveCount(0);
  await expect(page.getByRole('button', {name: /See tutorial/})).toBeVisible();
  expect(await page.evaluate(k => localStorage.getItem(k), SEEN)).toBe('1');
  expect(errors).toEqual([]);
});

test('the visitor can type a sample question instead of clicking one', async ({page}) => {
  await toAsk(page);
  await page.locator('#message-input').fill('What drove revenue growth this year?');
  await page.locator('#message-input').press('Enter');
  await expect(title(page)).toHaveText('An answer from your file');
  await expect(page.locator('[data-citation]').first()).toBeVisible();
});

test('"Ask one for me" asks a sample question when the visitor would rather watch', async ({page}) => {
  await toAsk(page);
  await page.locator('.ct-assist').click();
  await expect(title(page)).toHaveText('An answer from your file');
});

test('skipping or Escape ends it, it does not come back, and See tutorial replays it', async ({page}) => {
  await open(page);
  await expect(card(page)).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(page.locator('.ct-root.ct-open')).toHaveCount(0);
  await page.reload();
  await expect(page.locator('.lx-shell,.dx-shell')).toBeVisible();
  await page.waitForTimeout(1500);
  await expect(page.locator('.ct-root.ct-open')).toHaveCount(0);                     // seen once: not shown again by itself
  await page.getByRole('button', {name: /See tutorial/}).click();
  await expect(title(page)).toHaveText('Add your files');                            // replay starts at the screen they are on
  await page.getByRole('button', {name: 'Skip'}).click();
  await expect(page.locator('.ct-root.ct-open')).toHaveCount(0);
});

test('skipping in the middle of the Tools steps leaves no menu or highlighter behind', async ({page}) => {
  await page.addInitScript(k => localStorage.setItem(k, '1'), SEEN);
  await open(page, 'demo.html?desk=annual&space=org');
  await page.getByRole('button', {name: /See tutorial/}).click();
  await page.locator('.ct-assist').click();                                          // ask a question
  for (const t of ['An answer from your file', 'Every claim has a receipt', 'Your original, highlighted', 'Keep what matters', 'Tools: Highlighter']) { await expect(title(page)).toHaveText(t); if (t !== 'Tools: Highlighter') await advance(page); }
  await advance(page);                                                               // turns the highlighter on
  await expect(page.locator('#highlight-tool')).toHaveAttribute('aria-pressed', 'true');
  await page.getByRole('button', {name: 'Skip'}).click();
  await expect(page.locator('.ct-root.ct-open')).toHaveCount(0);
  await expect(page.locator('#highlight-tool')).toHaveAttribute('aria-pressed', 'false');
  await expect(page.locator('#dx-pop-tools')).toBeHidden();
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
  await toAsk(page);
  await page.locator('.ct-assist').click();
  const titles: string[] = ['Ask in your own words'];
  for (let i = 0; i < 4; i++) { await expect(title(page)).not.toHaveText(titles.at(-1)!); titles.push(await titleOf(page)); if (titles.at(-1) === "That's the tour.") break; await advance(page); }
  expect(titles).toEqual(['Ask in your own words', 'An answer from your file', 'Every claim has a receipt', "That's the tour."]);
  const box = await card(page).boundingBox();
  expect(box!.x).toBeGreaterThanOrEqual(0); expect(box!.x + box!.width).toBeLessThanOrEqual(390);
});

test('See tutorial inside a conversation starts at the question step', async ({page}) => {
  await page.addInitScript(k => localStorage.setItem(k, '1'), SEEN);
  await open(page, 'demo.html?desk=annual&space=org');
  await page.getByRole('button', {name: /See tutorial/}).click();
  await expect(title(page)).toHaveText('Ask in your own words');
  await expect(page.locator('.ct-spot')).toBeVisible();
});

test('the real workspace never loads the tutorial', async ({page}) => {
  await page.route(/127\.0\.0\.1:8000/, route => route.fulfill({status: 404, contentType: 'application/json', headers: {'access-control-allow-origin': '*'}, body: '{"detail":"x"}'}));
  await page.goto('studio.html');
  await page.waitForTimeout(1500);
  await expect(page.locator('.ct-root, .ct-pill')).toHaveCount(0);
  expect(await page.evaluate(() => typeof (window as any).CitelyTutorial)).toBe('undefined');
});
