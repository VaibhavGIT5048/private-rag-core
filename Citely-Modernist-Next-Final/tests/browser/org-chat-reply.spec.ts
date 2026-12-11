import {test, expect, Page} from '@playwright/test';
import {mockApi, signedIn} from './mock-api';
import {orgApi, studyGroup, Role} from './org-mock';
import {liveApi, userMsg, citelyMsg, DEFAULT_PAGES} from './live-mock';

// Replying to one message in an organization file's chat (2026-12-10). The reply shows what it answers, everywhere: in this tab,
// in every other member's tab (the live copy carries the quote), and after a reload (the history carries it).
const q1 = userMsg(1, 'u-asha', 'Has anyone read chapter 4? The entropy part is hard.');
const SEED = [q1, userMsg(2, 'u1', 'Yes, the second law part.'), citelyMsg(3, userMsg(2, 'u1', 'x'), 'Entropy never decreases in an isolated system.')];

async function openDesk(page: Page, role: Role = 'owner', extra: typeof SEED = []) {
  await mockApi(page);
  await orgApi(page, {orgs: [studyGroup(role)]});
  const live = await liveApi(page, {role, messages: role === 'reader' ? [] : structuredClone([...SEED, ...extra]), pages: DEFAULT_PAGES()});
  await page.goto('studio.html?space=org&org=org-sg');
  await page.locator('[data-org-open="od1"]').first().click();
  await expect(page.locator('.conn')).toHaveAttribute('data-state', 'live');
  return live;
}
const bubble = (page: Page, id: string) => page.locator(`#msgs .m[data-mid="${id}"]`);
const replyTo = (page: Page, id: string) => bubble(page, id).getByRole('button', {name: /^Reply to/});

test.describe('replying in an organization chat', () => {
  test.beforeEach(async ({page}) => { await signedIn(page); });

  test('a reply to a formatted answer quotes plain words: no asterisks, brackets or hashes, in the bar and in the sent quote', async ({page}) => {
    const formatted = citelyMsg(4, userMsg(2, 'u1', 'x'), '**Direct answer:** The fleet has `14` tugboats [1][2].\n\n## Explanation\n- The oldest is the *Marguerite* [2].');
    await openDesk(page, 'owner', [formatted]);
    await bubble(page, formatted.id).hover();
    await replyTo(page, formatted.id).click();
    const bar = page.locator('.reply-bar');
    await expect(bar).toContainText('Direct answer: The fleet has 14 tugboats');
    await expect(bar).not.toContainText(/[*`#\[\]]/);
    await page.locator('#msg').fill('Thanks.');
    await page.locator('#msg').press('Enter');
    const quote = page.locator('#msgs .m.own').last().locator('.quote');
    await expect(quote).toContainText('Direct answer: The fleet has 14 tugboats');
    await expect(quote).not.toContainText(/[*`#\[\]]/);
  });

  test('a reply to a calculation answer quotes its words, not the table lines', async ({page}) => {
    const answer = citelyMsg(5, userMsg(2, 'u1', 'x'), '**Results**\n- Total: **INR 6,000.00**\n\n| Invoice | Vendor | Total |\n| --- | --- | --- |\n| LMT-001 | Lucerne | INR 1,000.00 |');
    await openDesk(page, 'owner', [answer]);
    await bubble(page, answer.id).hover();
    await replyTo(page, answer.id).click();
    const bar = page.locator('.reply-bar');
    await expect(bar).toContainText('Results Total: INR 6,000.00');
    await expect(bar).not.toContainText(/[|*]/);
    await expect(bar).not.toContainText('---');
  });

  test('Reply quotes the message above the box, sends the quote with the message, and the sent reply shows what it answers', async ({page}) => {
    const live = await openDesk(page);
    await bubble(page, 'm1').hover();
    await replyTo(page, 'm1').click();
    const bar = page.locator('.reply-bar');
    await expect(bar).toContainText('Replying to Asha Rao');
    await expect(bar).toContainText('Has anyone read chapter 4?');
    await expect(page.locator('#msg')).toBeFocused();
    await page.locator('#msg').fill('Yes, start with section 4.2.');
    await page.locator('#msg').press('Enter');
    const sent = page.locator('#msgs .m.own').last();
    await expect(sent).toContainText('Yes, start with section 4.2.');
    await expect(sent.locator('.quote')).toContainText('Asha Rao');
    await expect(sent.locator('.quote')).toContainText('Has anyone read chapter 4?');
    await expect(bar).toHaveCount(0);                                              // the box is back to a plain message
    const [post] = live.on('POST', '/chat/messages');
    expect(post.body).toMatchObject({body: 'Yes, start with section 4.2.', quoted_message_id: 'm1'});
  });

  test('a reply from another member arrives live with its quote, and a click on the quote shows the quoted message', async ({page}) => {
    const live = await openDesk(page);
    live.pushMessage(userMsg(4, 'u-asha', 'Thanks, that helps!', {quoted: {id: 'm2', kind: 'user', author_name: 'Test Person', excerpt: 'Yes, the second law part.'}}));
    const arrived = bubble(page, 'm4');
    await expect(arrived.locator('.quote')).toContainText('Yes, the second law part.');
    await arrived.locator('.quote').click();
    await expect(bubble(page, 'm2')).toHaveClass(/flash/);
  });

  test('a quote is shown as text: markup in a quoted name or excerpt never runs', async ({page}) => {
    const live = await openDesk(page);
    live.pushMessage(userMsg(4, 'u-asha', 'ok', {quoted: {id: 'm1', kind: 'user', author_name: '<b id="pwn">x</b>', excerpt: '<img src=x onerror="window.__pwned=1">'}}));
    const quote = bubble(page, 'm4').locator('.quote');
    await expect(quote).toContainText('<img src=x onerror="window.__pwned=1">');
    await expect(quote.locator('img, #pwn')).toHaveCount(0);
    expect(await page.evaluate(() => (window as any).__pwned)).toBeUndefined();
  });

  test('Escape or the close button cancels the reply; a plain message carries no quote', async ({page}) => {
    const live = await openDesk(page);
    await replyTo(page, 'm1').click();
    await page.locator('.reply-bar').getByRole('button', {name: 'Cancel reply'}).click();
    await expect(page.locator('.reply-bar')).toHaveCount(0);
    await replyTo(page, 'c3').click();
    await expect(page.locator('.reply-bar')).toContainText('Replying to Citely');
    await page.locator('#msg').press('Escape');
    await expect(page.locator('.reply-bar')).toHaveCount(0);
    await page.locator('#msg').fill('Just a message.');
    await page.locator('#msg').press('Enter');
    await expect(page.locator('#msgs .m.own').last()).toContainText('Just a message.');
    const [post] = live.on('POST', '/chat/messages');
    expect(post.body.quoted_message_id).toBeUndefined();
  });

  test('a reply whose message was removed meanwhile fails with a clear reason, and Retry sends it without the quote', async ({page}) => {
    const live = await openDesk(page);
    await replyTo(page, 'm1').click();
    live.messages.splice(live.messages.findIndex(m => m.id === 'm1'), 1);       // gone on the server
    await page.locator('#msg').fill('Too late?');
    await page.locator('#msg').press('Enter');
    const pending = page.locator('#msgs .m.own').last();
    await expect(pending).toContainText('The message you replied to is gone');
    await pending.getByRole('button', {name: 'Send without the quote'}).click();
    await expect(page.locator('#msgs .m.own').last()).toContainText('Too late?');
    await expect(page.locator('#msgs .m.own').last().locator('.quote')).toHaveCount(0);
    const posts = live.on('POST', '/chat/messages');
    expect(posts.at(-1)!.body.quoted_message_id).toBeUndefined();
    expect(posts.at(-1)!.body.client_message_id).not.toBe(posts[0].body.client_message_id);   // a new message, not a retry of the refused one
  });

  test('a failed Citely answer and a message still sending have no Reply', async ({page}) => {
    await mockApi(page);
    await orgApi(page, {orgs: [studyGroup('owner')]});
    await liveApi(page, {role: 'owner', messages: [q1, citelyMsg(2, q1, 'Citely could not answer.', [], {error_code: 'answer_failed'})], pages: DEFAULT_PAGES(), postReplyMs: 1500});
    await page.goto('studio.html?space=org&org=org-sg');
    await page.locator('[data-org-open="od1"]').first().click();
    await expect(page.locator('.conn')).toHaveAttribute('data-state', 'live');
    await expect(replyTo(page, 'c2')).toHaveCount(0);
    await page.locator('#msg').fill('Still sending');
    await page.locator('#msg').press('Enter');
    await expect(page.locator('#msgs .m.own[data-key]').getByRole('button', {name: /^Reply to/})).toHaveCount(0);
  });

  test('a read-only member sees replies but has no Reply button', async ({page}) => {
    await mockApi(page);
    await orgApi(page, {orgs: [studyGroup('reader')]});
    await liveApi(page, {role: 'reader', messages: [], pages: DEFAULT_PAGES()});
    await page.goto('studio.html?space=org&org=org-sg');
    await page.locator('[data-org-open="od1"]').first().click();
    await expect(page.getByRole('button', {name: /^Reply to/})).toHaveCount(0);
  });
});
