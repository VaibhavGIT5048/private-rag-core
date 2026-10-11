import {test, expect} from '@playwright/test';
import {mockApi, signedIn} from './mock-api';

/** Answers as lists and tables, rendered safely, and the Format menu that
 *  sets how answers should look (a standing default sent with each question). */

const ASK = async (page: any, text = 'Summarise this') => {
  await page.locator('button.lx-name[data-open="doc1"]').click();
  await page.locator('#message-input').fill(text);
  await page.locator('#message-input').press('Enter');
};

test('bullets, numbers, tables and bold are drawn as such', async ({page}) => {
  await signedIn(page);
  await mockApi(page, {answer: ['The report covers **three** things:', '', '- First point', '- Second point', '', '1. Step one', '2. Step two', '',
    '| Risk | Impact |', '| --- | --- |', '| Delay | **High** |', '| Cost | Medium |', '', 'A closing line.'].join('\n')});
  await page.goto('studio.html?space=org');
  await ASK(page);
  const answer = page.locator('.message.assistant .message-body').last();
  await expect(answer.locator('ul > li')).toHaveText(['First point', 'Second point']);
  await expect(answer.locator('ol > li')).toHaveText(['Step one', 'Step two']);
  await expect(answer.locator('table thead th')).toHaveText(['Risk', 'Impact']);
  await expect(answer.locator('table tbody tr')).toHaveCount(2);
  await expect(answer.locator('table tbody tr').first().locator('td').nth(1).locator('strong')).toHaveText('High');
  await expect(answer.locator('p').first().locator('strong')).toHaveText('three');
  await expect(answer.locator('p').last()).toHaveText('A closing line.');
});

test('nothing in an answer can add markup', async ({page}) => {
  await signedIn(page);
  await mockApi(page, {answer: ['- <img src=x onerror="window.__pwned=1"> bullet', '', '| <script>window.__pwned=2</script> | b |', '| --- | --- |', '| <b onmouseover="window.__pwned=3">cell</b> | d |'].join('\n')});
  await page.goto('studio.html?space=org');
  await ASK(page);
  const answer = page.locator('.message.assistant .message-body').last();
  await expect(answer.locator('table')).toBeVisible();
  await expect(answer.locator('img, script, b')).toHaveCount(0);
  await expect(answer).toContainText('<img src=x onerror="window.__pwned=1"> bullet');
  expect(await page.evaluate(() => (window as any).__pwned)).toBeUndefined();
});

test('a half-written table or a stray pipe stays plain text', async ({page}) => {
  await signedIn(page);
  await mockApi(page, {answer: 'Option A | Option B\n\n| only a header |\n\nUse a pipe | like this.'});
  await page.goto('studio.html?space=org');
  await ASK(page);
  const answer = page.locator('.message.assistant .message-body').last();
  await expect(answer.locator('table')).toHaveCount(0);
  await expect(answer).toContainText('Option A | Option B');
  await expect(answer).toContainText('only a header');
});

test('the Format menu sets a default that goes with every question, and can be cleared', async ({page}) => {
  await signedIn(page);
  const api = await mockApi(page);
  await page.goto('studio.html?space=org');
  await page.locator('button.lx-name[data-open="doc1"]').click();
  const button = page.locator('.answer-fmt');
  await expect(button).toContainText('Format');
  await button.click();
  const menu = page.locator('#dx-pop-format');
  await expect(menu).toBeVisible();
  await expect(menu).toContainText('Answers always come from your sources');
  await menu.getByRole('menuitemradio', {name: 'Table'}).click();
  await expect(button).toContainText('Table');
  await button.click();
  await page.locator('#dx-pop-format').getByRole('menuitemradio', {name: /About 300 words/}).click();
  await expect(button).toContainText('Table · 300 words');
  await page.locator('#message-input').fill('Summarise this');
  await page.locator('#message-input').press('Enter');
  await expect.poll(() => api.log.filter(r => r.path === '/query').length).toBe(1);
  expect(api.log.find(r => r.path === '/query')!.body).toMatchObject({question: 'Summarise this', answer_format: 'table', target_words: 300});
  // Back to Auto: nothing extra is sent.
  await button.click();
  await page.locator('#dx-pop-format').getByRole('menuitemradio', {name: 'Auto'}).first().click();
  await button.click();
  await page.locator('#dx-pop-format').getByRole('menuitemradio', {name: 'Auto'}).last().click();
  await expect(button).toHaveText('Format');
  await page.locator('#message-input').fill('And the risks?');
  await page.locator('#message-input').press('Enter');
  await expect.poll(() => api.log.filter(r => r.path === '/query').length).toBe(2);
  const second = api.log.filter(r => r.path === '/query')[1].body;
  expect(second.answer_format).toBeUndefined();
  expect(second.target_words).toBeUndefined();
});
