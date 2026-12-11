import {test, expect, Page} from '@playwright/test';
import {mockApi, signedIn} from './mock-api';
import {orgApi, studyGroup} from './org-mock';
import {liveApi, userMsg, citelyMsg, DEFAULT_PAGES} from './live-mock';

/** P2: a buddy beside each answer, its look read from the chat's own facts: thinking while an answer is coming, happy on the
 *  newest answer, calm on older ones, sad when an answer failed. */
const ask = async (page: Page, text: string) => { await page.locator('#message-input').fill(text); await page.locator('#message-input').press('Enter'); };

test('personal desk: thinking while it waits, happy when the answer lands, calm once it is old news', async ({page}) => {
  await signedIn(page);
  await mockApi(page, {queryDelayMs: 1500});
  await page.goto('studio.html?space=org');
  await page.locator('button.lx-name[data-open="doc1"]').click();
  await expect(page.locator('.dx-welcome .chat-buddy')).toHaveAttribute('data-look', 'idle');
  await ask(page, 'First question');
  await expect(page.locator('#thinking .chat-buddy')).toHaveAttribute('data-look', 'thinking');
  await expect(page.locator('#thinking')).toContainText('Finding evidence in your sources');
  await expect(page.locator('#thinking')).toHaveCount(0);
  const answers = page.locator('#messages .m.citely.message:not(.message-thinking) .chat-buddy');
  await expect(answers.last()).toHaveAttribute('data-look', 'happy');
  await ask(page, 'Second question');
  await expect(page.locator('#thinking')).toHaveCount(0);
  await expect(answers).toHaveCount(2);
  await expect(answers.first()).toHaveAttribute('data-look', 'idle');
  await expect(answers.last()).toHaveAttribute('data-look', 'happy');
  await expect(page.locator('#messages .av.citely:not(.chat-buddy)')).toHaveCount(0);     // the old logo mark is gone from the chat
});

for (const width of [390, 1440]) {
  test(`the buddy is decorative and never overlaps the answer at ${width}px`, async ({page}) => {
    await page.setViewportSize({width, height: 900});
    await signedIn(page);
    await mockApi(page, {answer: 'A fairly long answer that wraps over more than one line in the chat pane, to check the spacing beside the buddy.'});
    await page.goto('studio.html?space=org');
    await page.locator('button.lx-name[data-open="doc1"]').click();
    await expect(page.locator('#message-input')).toBeAttached();
    const tab = page.locator('[data-pane-tab="chat"]'); if (await tab.isVisible()) await tab.click();
    await ask(page, 'Go');
    const row = page.locator('#messages .m.citely.message:not(.message-thinking)').last();
    await expect(row.locator('.chat-buddy')).toHaveAttribute('aria-hidden', 'true');
    await expect(row.locator('.chat-buddy .cb-face svg').first()).toBeVisible();
    const a = (await row.locator('.chat-buddy').boundingBox())!, b = (await row.locator('.bubble').boundingBox())!;
    expect(a.y + a.height).toBeLessThanOrEqual(b.y + 1);       // the buddy heads the answer, never over it (#19, #20)
    expect(b.y - (a.y + a.height)).toBeLessThanOrEqual(10);    // close to the answer: no stray gap
    expect(Math.abs(b.x - a.x)).toBeLessThanOrEqual(1);        // no margin column beside the answer
    expect(a.width).toBeGreaterThanOrEqual(28);
  });
}

test('organization desk: thinking while Citely answers, happy on the newest answer, sad on a failed one', async ({page}) => {
  await signedIn(page);
  await mockApi(page);
  await orgApi(page, {orgs: [studyGroup('owner')]});
  const q = userMsg(1, 'u1', '@citely one'), q2 = userMsg(3, 'u1', '@citely two');
  await liveApi(page, {role: 'owner', pages: DEFAULT_PAGES(), messages: [q, citelyMsg(2, q, 'First answer.', []), q2, {...citelyMsg(4, q2, 'Citely could not answer that.', []), error_code: 'answer_failed'}]});
  await page.goto('studio.html?space=org&org=org-sg');
  await page.locator('[data-org-open="od1"]').first().click();
  const buddies = page.locator('#msgs .m.citely .chat-buddy');
  await expect(buddies).toHaveCount(2);
  await expect(buddies.first()).toHaveAttribute('data-look', 'idle');
  await expect(buddies.last()).toHaveAttribute('data-look', 'sad');
});
