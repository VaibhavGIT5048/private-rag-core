import {test, expect, Page} from '@playwright/test';
import {mockApi, signedIn} from './mock-api';
import {orgApi, studyGroup} from './org-mock';
import {liveApi, userMsg, citelyMsg, DEFAULT_PAGES} from './live-mock';

/** A wide answer table must stay readable: natural columns, whole words, scrolling inside its own box. */
const HEAD = ['Invoice ID', 'Supplier', 'Invoice date', 'Due date', 'Purchase order', 'Currency', 'All line items subtotal (INR)', 'Discount (INR)', 'Taxable amount (INR)', 'Tax (18%) (INR)', 'Total amount due (INR)'];
const ROW = (n: number) => [`LMT-2026-00${n}`, 'Cedar Financial Services Administration', '03 Nov 2026', '03 Dec 2026', `AURA-PO-240${n}`, 'INR', '68,571.25', '-1,714.28', '66,856.97', '12,034.25', '78,891.22'];
const line = (cells: string[]) => `| ${cells.join(' | ')} |`;
const TABLE = [line(HEAD), line(HEAD.map(() => '---')), line(ROW(3)), line(ROW(4))].join('\n');

const askPersonal = async (page: Page, answer: string) => {
  await signedIn(page);
  await mockApi(page, {answer});
  await page.goto('studio.html?space=org');
  await page.locator('button.lx-name[data-open="doc1"]').click();
  await expect(page.locator('#message-input')).toBeAttached();             // the desk is drawn before we look for its tabs
  const chatTab = page.locator('[data-pane-tab="chat"]');
  if (await chatTab.isVisible()) await chatTab.click();                      // on a phone the chat is one of three panes
  await page.locator('#message-input').fill('in a table form');
  await page.locator('#message-input').press('Enter');
  return page.locator('.message.assistant .message-body').last();
};

/** Every table cell word sits on one line (not broken into letters), the box scrolls sideways, and nothing leaves the chat pane. */
async function checkTable(page: Page, box: string, pane: string) {
  const r = await page.evaluate(([boxSel, paneSel]) => {
    const wrap = document.querySelectorAll(boxSel); const el = wrap[wrap.length - 1] as HTMLElement;
    const broken: string[] = [];
    el.querySelectorAll('th,td').forEach(cell => {
      const walker = document.createTreeWalker(cell, NodeFilter.SHOW_TEXT);
      for (let n = walker.nextNode(); n; n = walker.nextNode()) {
        for (const m of (n.textContent || '').matchAll(/[A-Za-z0-9,.%]+/g)) {
          const range = document.createRange(); range.setStart(n, m.index!); range.setEnd(n, m.index! + m[0].length);
          if (range.getClientRects().length > 1) broken.push(m[0]);
        }
      }
    });
    const chat = (el.closest(paneSel) as HTMLElement).getBoundingClientRect(), own = el.getBoundingClientRect();
    return {broken, scrolls: el.scrollWidth > el.clientWidth + 1, inside: own.left >= chat.left - 1 && own.right <= chat.right + 1,
      page: document.documentElement.scrollWidth <= innerWidth + 1, sticky: getComputedStyle(el.querySelector('thead th')!).position};
  }, [box, pane]);
  expect(r.broken).toEqual([]);
  expect(r.scrolls).toBe(true);
  expect(r.inside).toBe(true);
  expect(r.page).toBe(true);
  expect(r.sticky).toBe('sticky');
}

for (const width of [390, 1440]) {
  test(`personal desk: a wide table keeps whole words and scrolls in its own box at ${width}px`, async ({page}) => {
    await page.setViewportSize({width, height: 900});
    const body = await askPersonal(page, TABLE);
    await expect(body.locator('table tbody tr')).toHaveCount(2);
    await checkTable(page, '.message.assistant .md-table', '#messages');
  });

  test(`organization desk: an answer table is drawn as a table at ${width}px`, async ({page}) => {
    await page.setViewportSize({width, height: 900});
    await signedIn(page);
    await mockApi(page);
    await orgApi(page, {orgs: [studyGroup('owner')]});
    const q = userMsg(1, 'u1', '@citely in a table form');
    await liveApi(page, {role: 'owner', messages: [q, citelyMsg(2, q, 'Here they are:\n\n' + TABLE + ' [1]', [{citation_id: 'c1', page: 2, quote: 'x', page_char_start: 0, page_char_end: 1, document_id: 'od1'}])], pages: DEFAULT_PAGES()});
    await page.goto('studio.html?space=org&org=org-sg');
    await page.locator('[data-org-open="od1"]').first().click();
    const answer = page.locator('#msgs .m.citely').last();
    await expect(answer.locator('table tbody tr')).toHaveCount(2);
    await expect(answer.locator('table .cite')).toHaveCount(1);
    await checkTable(page, '#msgs .md-table', '#msgs');
  });
}

test('a row with a citation after its last pipe stays in the table', async ({page}) => {
  const body = await askPersonal(page, '| a | b |\n| --- | --- |\n| 1 | 2 | [1]\n| 3 | 4 |');
  await expect(body.locator('table tbody tr')).toHaveCount(2);
  await expect(body).not.toContainText('| 1 |');
});

test('a very large table is capped and says so', async ({page}) => {
  const rows = Array.from({length: 260}, (_, i) => `| ${i} | x |`);
  const body = await askPersonal(page, ['| n | v |', '| --- | --- |', ...rows].join('\n'));
  await expect(body.locator('table tbody tr')).toHaveCount(200);
  await expect(body).toContainText('Table cut: showing the first 200 of 260 rows.');
});

test('long unbroken text outside a table still wraps inside the bubble', async ({page}) => {
  await page.setViewportSize({width: 390, height: 900});
  const body = await askPersonal(page, 'See https://example.com/' + 'a'.repeat(200));
  await expect(body).toContainText('See https');
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1)).toBe(true);
});

/** Improvement D: a table wider than its box shows that it scrolls: a soft shadow on the side with more to see, which moves
 *  as you scroll (the CSS "scroll shadow": covers that travel with the content over shadows fixed to the box). */
test('a wide table shows a scroll shadow on the side with more to see', async ({page}) => {
  await askPersonal(page, TABLE);
  const box = page.locator('.message.assistant .md-table').last();
  await expect(box.locator('table')).toBeVisible();
  const style = await box.evaluate(e => { const s = getComputedStyle(e); return {attach: s.backgroundAttachment, images: s.backgroundImage}; });
  expect(style.attach.split(',').map(x => x.trim())).toEqual(['local', 'local', 'scroll', 'scroll']);
  expect((style.images.match(/gradient/g) || []).length).toBe(4);
  expect(await box.evaluate(e => e.scrollWidth > e.clientWidth)).toBe(true);
  await expect(box).toHaveAttribute('aria-label', /scrolls sideways/i);
});
