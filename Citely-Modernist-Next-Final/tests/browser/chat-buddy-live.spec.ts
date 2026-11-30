import {test, expect, Page} from '@playwright/test';
import {mockApi, signedIn} from './mock-api';
import {orgApi, studyGroup} from './org-mock';
import {liveApi, userMsg, citelyMsg, DEFAULT_PAGES} from './live-mock';

/** Owner (2026-11-30): make the buddy live: faces and lines while it searches, a badge for each mood, fun on hover. All of it is
 *  CSS on what the chat already draws: the buddy still holds no state. */
const start = async (page: Page, opts: any = {}) => {
  await signedIn(page); await mockApi(page, {queryDelayMs: 6000, ...opts});
  await page.goto('studio.html?space=org');
  await page.locator('button.lx-name[data-open="doc1"]').click();
  await page.locator('#message-input').fill('Go'); await page.locator('#message-input').press('Enter');
};
const visibleOnes = (page: Page, sel: string) => page.locator(sel).evaluateAll(els => els.map((e, i) => Number(getComputedStyle(e).opacity) > .5 ? i : -1).filter(i => i >= 0));

test.describe('with motion on', () => {
  test.use({reducedMotion: 'no-preference'});

  test('while searching it changes faces and lines, one at a time, with a searching badge', async ({page}) => {
    await start(page);
    const buddy = page.locator('#thinking .chat-buddy');
    await expect(buddy).toHaveAttribute('data-look', 'thinking');
    await expect(buddy.locator('.cb-face svg')).toHaveCount(3);
    await expect(buddy.locator('.cb-badge[data-badge="search"] svg')).toBeVisible();
    const quips = page.locator('#thinking .cb-quips');
    await expect(quips).toHaveAttribute('aria-hidden', 'true');                      // the status text already announces; the fun is for the eyes
    await expect(quips.locator('span')).toHaveCount(4);
    await expect(quips).toContainText('Searching your pages');
    const faces = new Set<string>(), lines = new Set<string>();
    for (let i = 0; i < 9; i++) {
      const f = await visibleOnes(page, '#thinking .cb-face svg'), q = await visibleOnes(page, '#thinking .cb-quips span');
      expect(f.length).toBeLessThanOrEqual(2); expect(q.length).toBeLessThanOrEqual(1);   // never a pile of text
      f.forEach(n => faces.add(String(n))); q.forEach(n => lines.add(String(n)));
      await page.waitForTimeout(560);
    }
    expect(faces.size).toBeGreaterThanOrEqual(2);
    expect(lines.size).toBeGreaterThanOrEqual(2);
    await expect(page.locator('#thinking')).toContainText('Finding evidence in your sources');
  });

  test('a landed answer gets a sparkle, and hovering the buddy shows a short line', async ({page}) => {
    await start(page, {queryDelayMs: 300});
    await expect(page.locator('#thinking')).toHaveCount(0);
    const buddy = page.locator('#messages .m.citely.message:not(.message-thinking) .chat-buddy').last();
    await expect(buddy).toHaveAttribute('data-look', 'happy');
    await expect(buddy.locator('.cb-badge[data-badge="sparkle"] svg')).toBeVisible();
    const say = buddy.locator('.cb-say');
    await expect.poll(() => say.evaluate(e => Number(getComputedStyle(e).opacity))).toBe(0);
    await buddy.hover();
    await expect.poll(() => say.evaluate(e => Number(getComputedStyle(e).opacity))).toBe(1);
    await expect(say).toContainText('Found it');
    const b = (await say.boundingBox())!, pane = (await page.locator('#messages').boundingBox())!;
    expect(b.x).toBeGreaterThanOrEqual(pane.x); expect(b.x + b.width).toBeLessThanOrEqual(pane.x + pane.width);
  });
});

test('a failed organization answer looks clearly different: its own face and badge', async ({page}) => {
  await signedIn(page); await mockApi(page); await orgApi(page, {orgs: [studyGroup('owner')]});
  const q = userMsg(1, 'u1', '@citely one'), q2 = userMsg(3, 'u1', '@citely two');
  await liveApi(page, {role: 'owner', pages: DEFAULT_PAGES(), messages: [q, citelyMsg(2, q, 'First.', []), q2, {...citelyMsg(4, q2, 'Citely could not answer that.', []), error_code: 'answer_failed'}]});
  await page.goto('studio.html?space=org&org=org-sg'); await page.locator('[data-org-open="od1"]').first().click();
  const sad = page.locator('#msgs .chat-buddy[data-look="sad"]');
  await expect(sad.locator('.cb-badge[data-badge="oops"] svg')).toBeVisible();
  await expect(sad.locator('.cb-say')).toContainText('that one beat me');
  expect(await sad.locator('.cb-face').evaluate(e => getComputedStyle(e).backgroundColor)).not.toBe(await page.locator('#msgs .chat-buddy[data-look="idle"] .cb-face').evaluate(e => getComputedStyle(e).backgroundColor));
});

test('with reduced motion the buddy is still: one face and one line', async ({page}) => {
  await start(page);
  await expect(page.locator('#thinking .chat-buddy')).toBeVisible();
  expect(await page.locator('#thinking .cb-face svg').evaluateAll(els => els.filter(e => getComputedStyle(e).display !== 'none').length)).toBe(1);
  expect(await page.locator('#thinking .cb-quips span').evaluateAll(els => els.filter(e => getComputedStyle(e).display !== 'none').length)).toBe(1);
  expect(await page.locator('#thinking .cb-face svg').first().evaluate(e => getComputedStyle(e).animationName)).toBe('none');
});

test('each mood is really drawn as a different face', async ({page}) => {
  await signedIn(page); await mockApi(page);
  await page.goto('studio.html?space=org');
  await page.locator('button.lx-name[data-open="doc1"]').click();
  await expect(page.locator('.dx-welcome .chat-buddy')).toBeVisible();
  const drawn = await page.evaluate(async () => {
    const out: Record<string, string> = {};
    for (const look of ['idle', 'happy', 'sad', 'thinking']) {
      const host = document.createElement('div'); host.className = 'rd'; host.innerHTML = (window as any).CitelyChatBuddy.html(look); document.body.append(host);
      await new Promise(r => setTimeout(r, 900));                                   // an expression eases into place
      const svg = host.querySelector('.cb-face svg')!;
      out[look] = [...svg.querySelectorAll('*')].map(e => { const s = getComputedStyle(e); return s.transform + s.scale + s.rotate + s.translate; }).join('|');
      host.remove();
    }
    return out;
  });
  expect(new Set(Object.values(drawn)).size).toBe(4);
});
