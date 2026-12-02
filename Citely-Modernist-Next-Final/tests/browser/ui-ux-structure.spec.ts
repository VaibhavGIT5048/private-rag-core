import {test, expect, Page} from '@playwright/test';
import {readFileSync} from 'node:fs';
import path from 'node:path';
import {mockApi, signedIn} from './mock-api';

// Epic 04 T4.1.6.1 on screen (owner, 2026-12-01): the document viewer has an outline of the document's sections, tables and
// attached files, each one click from its page; a page that came from a file attached inside the PDF is shown as its text, under
// a label saying which file and which of its pages, while the original viewer keeps showing the PDF itself.
const PDF = readFileSync(path.join(__dirname, '..', 'fixtures', 'pdf', 'sample.pdf'));       // 3 pages of its own
const PAGES = [
  {page: 1, text: 'Quarterly revenue grew by twelve percent.\nEnterprise sales led the growth.', extraction_version: 'v1'},
  {page: 2, text: 'Costs were flat.\nHeadcount stayed at 40.', extraction_version: 'v1'},
  {page: 3, text: '', extraction_version: 'v1'},
  {page: 4, text: 'Invoice LMT-009\nTotal INR 9.00', extraction_version: 'v1', attachment: {name: 'invoice-9.pdf', page: 1, pages: 2}},
  {page: 5, text: 'Invoice LMT-009 continued\nThank you.', extraction_version: 'v1', attachment: {name: 'invoice-9.pdf', page: 2, pages: 2}},
];
const OUTLINE = {sections: [{title: 'QUARTERLY RESULTS', page: 1, kind: 'heading'}, {title: 'Table', page: 2, kind: 'table'},
                            {title: 'invoice-9.pdf', page: 4, kind: 'attachment'}],
                 attachments: [{name: 'invoice-9.pdf', first_page: 4, pages: 2, read: true}, {name: 'tool.exe', read: false, reason: 'unsupported'}]};

async function open(page: Page, outline: any = OUTLINE) {
  await signedIn(page);
  const api = await mockApi(page);
  const d = api.records.get('catalog')!.value.orgs[0].spaces[0].docs.find((x: any) => x.id === 'doc1'); d.name = 'Report.pdf'; d.pages = 5;
  const json = (r: any, body: any, status = 200) => r.fulfill({status, contentType: 'application/json', body: JSON.stringify(body)});
  await page.route(/127\.0\.0\.1:8000\/documents$/, r => json(r, [{id: 'doc1', filename: 'Report.pdf', pages: 5, ingested_at: '2026-10-01', has_original: true, original_compatible: true},
                                                                {id: 'doc2', filename: 'Beta report.txt', pages: 1, ingested_at: '2026-10-01'}]));
  await page.route(/127\.0\.0\.1:8000\/documents\/doc1\/file/, r => r.fulfill({status: 200, contentType: 'application/pdf', body: PDF}));
  await page.route(/127\.0\.0\.1:8000\/documents\/doc1\/pages/, r => json(r, PAGES));
  await page.route(/127\.0\.0\.1:8000\/documents\/doc1\/outline/, r => outline === 'fail' ? json(r, {detail: 'down'}, 503) : json(r, outline));
  await page.goto('studio.html?space=org&desk=doc1');
  await expect(page.locator('.original-pdf')).toBeVisible({timeout: 15000});
  return api;
}
const control = (page: Page) => page.locator('.page-control > span');

test('the outline lists sections, tables and attached files, and one click goes to its page', async ({page}) => {
  await open(page);
  await page.getByRole('button', {name: 'Outline'}).click();
  const menu = page.locator('#dx-pop-outline');
  await expect(menu.getByRole('menuitem')).toHaveText([/QUARTERLY RESULTS.*Page 1/, /Table.*Page 2/, /invoice-9\.pdf.*Attached file · page 4/]);
  await menu.getByRole('menuitem', {name: /Table/}).click();
  await expect(control(page)).toHaveText(/^2\s*\/\s*5$/);
});

test('an attached file’s page shows as its text, labelled with the file and its page, and the PDF comes back after', async ({page}) => {
  await open(page);
  await page.getByRole('button', {name: 'Outline'}).click();
  await page.locator('#dx-pop-outline').getByRole('menuitem', {name: /invoice-9\.pdf/}).click();
  const paper = page.locator('#paper');
  await expect(paper.locator('.paper-kicker')).toHaveText('ATTACHED FILE · PAGE 1 OF 2');
  await expect(paper.locator('h1')).toHaveText('invoice-9.pdf');
  await expect(paper).toContainText('Attached inside Report.pdf');
  await expect(paper.locator('[data-page-text]')).toContainText('Total INR 9.00');
  await expect(page.locator('.original-pdf')).toHaveCount(0);
  await page.getByRole('button', {name: 'Previous page'}).click();
  await expect(page.locator('.original-pdf')).toBeVisible({timeout: 15000});
});

test('a file that could not be read is listed in the outline with why', async ({page}) => {
  await open(page);
  await page.getByRole('button', {name: 'Outline'}).click();
  await expect(page.locator('#dx-pop-outline')).toContainText('Not read: tool.exe — this kind of file cannot be read.');
});

test('an outline that cannot be loaded says so and can be tried again', async ({page}) => {
  await open(page, 'fail');
  await page.getByRole('button', {name: 'Outline'}).click();
  const menu = page.locator('#dx-pop-outline');
  await expect(menu).toContainText('The outline could not be loaded.');
  await page.unroute(/127\.0\.0\.1:8000\/documents\/doc1\/outline/);
  await page.route(/127\.0\.0\.1:8000\/documents\/doc1\/outline/, r => r.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify(OUTLINE)}));
  await menu.getByRole('button', {name: 'Try again'}).click();
  await expect(menu.getByRole('menuitem')).toHaveCount(3);
});

test('opening a document asks for its page text and its outline once each', async ({page}) => {
  await signedIn(page);
  await mockApi(page);
  const seen: Record<string, number> = {};
  page.on('request', r => { const p = new URL(r.url()).pathname; if (/\/documents\/doc1\/(pages|outline)$/.test(p)) seen[p] = (seen[p] || 0) + 1; });
  await page.goto('studio.html?space=org&desk=doc1');
  await expect(page.locator('[data-page-text]')).toBeVisible();
  await page.waitForTimeout(1500);
  expect(seen).toEqual({'/documents/doc1/pages': 1, '/documents/doc1/outline': 1});
});

test('a citation on an attached file’s page opens that page and highlights the passage', async ({page}) => {
  const quote = 'Total INR 9.00', at = PAGES[3].text.indexOf(quote);
  await signedIn(page);
  const api = await mockApi(page, {answer: 'It is nine rupees [1].', sources: [{citation_id: 'a1', document_id: 'doc1', source: 'Report.pdf', page: 4, quote, content: quote,
    page_char_start: at, page_char_end: at + quote.length, extraction_version: 'v1', evidence_role: 'cited'}]});
  const d = api.records.get('catalog')!.value.orgs[0].spaces[0].docs.find((x: any) => x.id === 'doc1'); d.name = 'Report.pdf'; d.pages = 5;
  await page.route(/127\.0\.0\.1:8000\/documents$/, r => r.fulfill({json: [{id: 'doc1', filename: 'Report.pdf', pages: 5, ingested_at: '2026-10-01', has_original: true, original_compatible: true}]}));
  await page.route(/127\.0\.0\.1:8000\/documents\/doc1\/file/, r => r.fulfill({status: 200, contentType: 'application/pdf', body: PDF}));
  await page.route(/127\.0\.0\.1:8000\/documents\/doc1\/pages/, r => r.fulfill({json: PAGES}));
  await page.goto('studio.html?space=org&desk=doc1');
  await expect(page.locator('.original-pdf')).toBeVisible({timeout: 15000});
  await page.locator('#message-input').fill('How much is the invoice?'); await page.locator('#message-input').press('Enter');
  await page.locator('#messages .m.citely[data-once] .cite').first().click();
  await expect(page.locator('#paper .paper-kicker')).toHaveText('ATTACHED FILE · PAGE 1 OF 2');
  await expect(page.locator('#paper mark.current-citation')).toHaveText(quote);
});

test('the guided demo opens a document without an outline button and without errors', async ({page}) => {
  const errors: string[] = [];
  page.on('pageerror', e => errors.push(e.message));
  await page.goto('demo.html');
  await expect(page.locator('.lx-shell,.dx-shell')).toBeVisible();
  await page.locator('button.lx-name[data-open]').first().click();
  await expect(page.locator('.dx-shell')).toBeVisible();
  await page.waitForTimeout(500);
  await expect(page.getByRole('button', {name: 'Outline'})).toHaveCount(0);            // the demo has no server to work one out
  expect(errors).toEqual([]);
});

test('hostile text in an outline title or an attached file’s name is shown as text and runs nothing', async ({page}) => {
  const evil = '<img src=x onerror="window.__pwned=1"><b>x</b>';
  const dialogs: string[] = [];
  page.on('dialog', d => { dialogs.push(d.message()); void d.dismiss(); });
  await open(page, {sections: [{title: evil, page: 1, kind: 'heading'}, {title: evil + '.pdf', page: 4, kind: 'attachment'}],
                    attachments: [{name: evil + '.pdf', first_page: 4, pages: 2, read: true}, {name: evil, read: false, reason: '<script>window.__pwned=1</script>'}]});
  await page.route(/127\.0\.0\.1:8000\/documents\/doc1\/pages/, r => r.fulfill({json: PAGES.map(p => p.attachment ? {...p, attachment: {...p.attachment, name: evil + '.pdf'}} : p)}));
  await page.reload();
  await expect(page.locator('.original-pdf')).toBeVisible({timeout: 15000});
  await page.getByRole('button', {name: 'Outline'}).click();
  const menu = page.locator('#dx-pop-outline');
  await expect(menu).toContainText('<img src=x');
  await menu.getByRole('menuitem').last().click();
  await expect(page.locator('#paper h1')).toContainText('<img src=x');
  await expect(page.locator('#paper .paper-attached')).toContainText('Attached inside Report.pdf');
  expect(await page.evaluate(() => (window as any).__pwned)).toBeUndefined();
  expect(await page.locator('#dx-pop-outline img, #paper img, #paper h1 img, #paper h1 b').count()).toBe(0);
  expect(dialogs).toEqual([]);
});
