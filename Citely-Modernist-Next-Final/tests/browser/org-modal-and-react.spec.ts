import {test, expect, Page} from '@playwright/test';
import {mockApi, signedIn} from './mock-api';
import {orgApi, studyGroup} from './org-mock';

/** Owner findings (2026-11-30): a dialog opened in the top-left corner, and reacting visibly redrew the note. */
async function team(page: Page, width = 1440, opts: any = {}) {
  await page.setViewportSize({width, height: 900});
  await signedIn(page); await mockApi(page, {me: {name: 'Test Person'} as any});
  const api = await orgApi(page, {orgs: [studyGroup('owner')], quickNotes: [{id: 'qn-priya', author: {id: 'u-priya', name: 'Priya Shah'}, text: 'In the library till 3',
    created_at: new Date().toISOString(), expires_at: new Date(Date.now() + 20 * 3600_000).toISOString()}], ...opts});
  await page.goto('studio.html?space=org&org=org-sg');
  if (width < 760) await page.locator('.original-mobile-toggle').click();
  await page.locator('[data-org-tab="team"]').click();
  await expect(page.locator('.mem-card[data-member="u-priya"] .qn-text')).toBeVisible();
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
  });
}

test.describe('reacting', () => {
  test.use({reducedMotion: 'no-preference'});
  test('changes only the reaction: the note stays put, nothing replays, and it shows at once', async ({page}) => {
    await team(page, 1440, {delayMs: {'PUT /orgs/org-sg/quick-notes/qn-priya/reactions/fire': 1500}});
    const card = page.locator('.mem-card[data-member="u-priya"]');
    await page.waitForTimeout(900);
    await page.evaluate(() => {
      const c = document.querySelector('.mem-card[data-member="u-priya"]')!;
      (window as any).__kept = ['.qn-note', '.qn-bubble', '.qn-text', '.qn-react-btn'].map(s => c.querySelector(s));
      (window as any).__anim = [];
      c.addEventListener('animationstart', e => (window as any).__anim.push((e.target as Element).className));
    });
    const same = () => page.evaluate(() => { const c = document.querySelector('.mem-card[data-member="u-priya"]')!; return ['.qn-note', '.qn-bubble', '.qn-text', '.qn-react-btn'].every((s, i) => c.querySelector(s) === (window as any).__kept[i]); });
    await card.locator('.qn-react-btn').click();
    await card.locator('.qn-palette [data-qn-react="fire"]').click();
    await expect(card.locator('.qn-pill')).toHaveAccessibleName('Reactions: Fire 1. You reacted.', {timeout: 700});   // before the server answers
    await expect(card.locator('.qn-palette')).toHaveCount(0);
    expect(await same()).toBe(true);
    await page.waitForTimeout(1800);                                                    // the server's answer repaints nothing visible
    expect(await same()).toBe(true);
    const replayed = await page.evaluate(() => (window as any).__anim as string[]);
    expect(replayed.filter(n => /qn-note|qn-bubble|mem-card/.test(n))).toEqual([]);
    expect(replayed.filter(n => /qn-pill/.test(n)).length).toBe(1);                      // the new pill pops in once
    await page.evaluate(() => { (window as any).__pill = document.querySelector('.mem-card[data-member="u-priya"] .qn-pill'); });
    await card.locator('.qn-pill').click();
    await card.locator('.qn-palette [data-qn-react="heart"]').click();
    await expect(card.locator('.qn-pill img')).toHaveCount(2);
    expect(await page.evaluate(() => document.querySelector('.mem-card[data-member="u-priya"] .qn-pill') === (window as any).__pill)).toBe(true);
  });

  test('a reaction the server refuses is taken back and says so', async ({page}) => {
    await team(page, 1440, {fail: {'PUT /orgs/org-sg/quick-notes/qn-priya/reactions/fire': {status: 500, detail: 'Could not save that.', times: 1}}});
    const card = page.locator('.mem-card[data-member="u-priya"]');
    await card.locator('.qn-react-btn').click();
    await card.locator('.qn-palette [data-qn-react="fire"]').click();
    await expect(page.locator('#toast')).toContainText('Could not save that.');
    await expect(card.locator('.qn-pill')).toHaveCount(0);
  });
});
