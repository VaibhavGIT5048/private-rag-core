import {test, expect, Page} from '@playwright/test';
import {mockApi, signedIn} from './mock-api';
import {orgApi, studyGroup} from './org-mock';
import {liveApi, userMsg, DEFAULT_PAGES} from './live-mock';

/** Owner findings (2026-11-30): a dialog opened in the top-left corner, and reacting visibly redrew what was reacted to. Reactions
 *  moved from Team quick notes into the chat (#71, #72); the rule stays: a reaction changes only the reaction. */
async function team(page: Page, width = 1440) {
  await page.setViewportSize({width, height: 900});
  await signedIn(page); await mockApi(page, {me: {name: 'Test Person'} as any});
  const api = await orgApi(page, {orgs: [studyGroup('owner')]});
  await page.goto('studio.html?space=org&org=org-sg');
  if (width < 760) await page.locator('.original-mobile-toggle').click();
  await page.locator('[data-org-tab="team"]').click();
  await expect(page.locator('.mem-card[data-member="u-priya"]')).toBeVisible();
  return api;
}
const offCentre = (page: Page) => page.evaluate(() => { const b = document.querySelector('#modal')!.getBoundingClientRect(); return [Math.abs(b.left + b.width / 2 - innerWidth / 2), Math.abs(b.top + b.height / 2 - innerHeight / 2)]; });

for (const width of [1440, 390]) {
  test(`every Team dialog opens in the middle of the screen at ${width}px`, async ({page}) => {
    await team(page, width);
    const centred = async () => { await expect(page.locator('#modal')).toBeVisible(); await page.waitForTimeout(500); const [x, y] = await offCentre(page); expect(x).toBeLessThanOrEqual(2); expect(y).toBeLessThanOrEqual(2); await page.keyboard.press('Escape'); await expect(page.locator('#modal')).toBeHidden(); };
    await page.locator('.mem-card[data-member="u-priya"] [data-person]').click(); await centred();
    await page.locator('select[data-role-of="u-arjun"]').selectOption('editor'); await centred();
    await page.locator('[data-remove-member="u-arjun"]').click(); await centred();
    await page.locator('[data-invite-open]').click(); await centred();
  });
}

test.describe('reacting in the chat', () => {
  test.use({reducedMotion: 'no-preference'});
  async function desk(page: Page) {
    await signedIn(page); await mockApi(page, {me: {name: 'Test Person'} as any});
    await orgApi(page, {orgs: [studyGroup('owner')]});
    await liveApi(page, {role: 'owner', pages: DEFAULT_PAGES(), messages: [userMsg(1, 'u-priya', 'In the library till 3'), userMsg(2, 'u1', 'See you there')]});
    await page.goto('studio.html?space=org&org=org-sg');
    await page.locator('[data-org-open="od1"]').first().click();
    await expect(page.locator('.conn')).toHaveAttribute('data-state', 'live');
    return page.locator('#msgs .m[data-mid="m1"]');
  }

  test('changes only the reaction: the message stays put, nothing replays, and it shows at once', async ({page}) => {
    const msg = await desk(page);
    await page.route(/\/chat\/messages\/m1\/reactions\/fire$/, async r => { await new Promise(f => setTimeout(f, 1500)); await r.fallback(); });   // registered last, so it runs first
    await page.waitForTimeout(900);
    await page.evaluate(() => {
      const list = document.querySelector('#msgs')!, m = list.querySelector('.m[data-mid="m1"]')!;
      (window as any).__kept = [m, m.querySelector('.bubble'), list.querySelector('.m[data-mid="m2"]')];
      (window as any).__anim = [];
      list.addEventListener('animationstart', e => (window as any).__anim.push((e.target as Element).className));
    });
    const same = () => page.evaluate(() => { const list = document.querySelector('#msgs')!, m = list.querySelector('.m[data-mid="m1"]'); return [m, m?.querySelector('.bubble'), list.querySelector('.m[data-mid="m2"]')].every((x, i) => x === (window as any).__kept[i]); });
    await msg.hover();
    await msg.locator('.rx-btn').click();
    await msg.locator('.rx-palette [data-rx-react="fire"]').click();
    await expect(msg.locator('.rx-pill')).toHaveAccessibleName('Reactions: Fire 1. You reacted.', {timeout: 700});   // before the server answers
    await expect(msg.locator('.rx-palette')).toHaveCount(0);
    expect(await same()).toBe(true);
    await page.waitForTimeout(1800);                                                    // the server's answer and the live copy repaint nothing visible
    expect(await same()).toBe(true);
    const replayed = await page.evaluate(() => (window as any).__anim as string[]);
    expect(replayed.filter(n => /(^|\s)m(\s|$)|bubble/.test(n))).toEqual([]);
    expect(replayed.filter(n => /rx-pill/.test(n)).length).toBe(1);                       // the new pill pops in once
    await page.evaluate(() => { (window as any).__pill = document.querySelector('#msgs .m[data-mid="m1"] .rx-pill'); });
    await msg.locator('.rx-pill').click();
    await msg.locator('.rx-palette [data-rx-react="heart"]').click();
    await expect(msg.locator('.rx-pill img')).toHaveCount(2);
    expect(await page.evaluate(() => document.querySelector('#msgs .m[data-mid="m1"] .rx-pill') === (window as any).__pill)).toBe(true);
  });

  test('a reaction the server refuses is taken back and says so', async ({page}) => {
    const msg = await desk(page);
    await page.route(/\/chat\/messages\/m1\/reactions\/fire$/, r => r.fulfill({status: 500, json: {detail: 'Could not save that.'}}));
    await msg.hover();
    await msg.locator('.rx-btn').click();
    await msg.locator('.rx-palette [data-rx-react="fire"]').click();
    await expect(page.locator('#toast')).toContainText('Could not save that.');
    await expect(msg.locator('.rx-pill')).toHaveCount(0);
  });
});
