import {test, expect, Page} from '@playwright/test';
import {readFileSync} from 'node:fs';
import path from 'node:path';
import {mockApi, signedIn} from './mock-api';
import {orgApi, studyGroup} from './org-mock';
import {liveApi, userMsg, citelyMsg} from './live-mock';

// The organization desk's spreadsheet: cells selected with the Highlighter are saved as a shared highlight with their cell anchor,
// a saved one is drawn again, and a citation that names a cell opens that sheet, marks the cell and flashes it (the personal desk does
// the same). A citation with no cell location says so instead of silently marking nothing.
const BOOK = readFileSync(path.join(__dirname, '..', 'fixtures', 'xlsx', 'merge_formula_cached.xlsx'));
const PAGES = [{page: 1, text: 'Sheet: Merges', extraction_version: 'v1'}, {page: 2, text: 'Sheet: Formulas', extraction_version: 'v1'}];
const ANCHOR = {format: 'xlsx', sheet_name: 'Formulas', sheet_index: 1, range: 'A2:B3'};
const q = userMsg(1, 'u1', '@citely what is in the formulas sheet?');
const source = (extra: any = {}) => ({citation_id: 'c1', document_id: 'od1', page: 2, quote: 'Formulas!A2:B3', content: 'Formulas!A2:B3', extraction_version: 'v1', evidence_role: 'cited', ...extra});
const answer = (sources: any[]) => citelyMsg(2, q, 'It holds the formulas [1].', sources);
const grid = (page: Page) => page.locator('#canvas .original-xlsx');
const cell = (page: Page, row: number, col: number) => grid(page).locator(`.ag-row[row-index="${row}"] .ag-cell[col-id="c${col}"]`);

async function desk(page: Page, opts: {messages?: any[]; highlights?: any[]} = {}) {
  await signedIn(page); await mockApi(page);
  const group = studyGroup('owner'); group.docs![0].filename = 'Plan.xlsx';
  await orgApi(page, {orgs: [group]});
  const live = await liveApi(page, {role: 'owner', messages: opts.messages ?? [q, answer([source({anchor: ANCHOR})])], pages: PAGES, highlights: opts.highlights});
  await page.route(/127\.0\.0\.1:8000\/documents(\/od1\/file)?$/, async route => {
    if (route.request().headers()['x-citely-workspace'] !== 'org-sg') return route.fallback();
    if (route.request().url().endsWith('/documents')) return route.fulfill({json: [{id: 'od1', filename: 'Plan.xlsx', has_original: true, original_compatible: true}]});
    return route.fulfill({status: 200, contentType: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet', body: BOOK});
  });
  await page.goto('studio.html?space=org&org=org-sg');
  await page.locator('[data-org-open="od1"]').first().click();
  await expect(page.locator('.rd.desk.org-desk')).toBeVisible();
  await expect(grid(page).locator('.ag-row').first()).toBeVisible({timeout: 15000});
  return live;
}

test('cells selected with the Highlighter are saved as a shared highlight with their anchor, and drawn', async ({page}) => {
  const live = await desk(page);
  await page.getByRole('button', {name: 'Tools', exact: true}).click();
  await page.locator('[data-act="hl-tool"]').click();
  await grid(page).locator('.xl-tabs button', {hasText: 'Formulas'}).click();
  const a2 = await cell(page, 1, 0).boundingBox(), b3 = await cell(page, 2, 1).boundingBox();
  await page.mouse.move(a2!.x + 10, a2!.y + 8); await page.mouse.down();
  await page.mouse.move(b3!.x + 10, b3!.y + 8, {steps: 6}); await page.mouse.up();
  await expect.poll(() => live.on('POST', '/highlights').length).toBe(1);
  const body = live.on('POST', '/highlights')[0].body;
  expect(body).toMatchObject({page_number: 2, extraction_version: 'v1', anchor: {format: 'xlsx', sheet_name: 'Formulas', sheet_index: 1, range: 'A2:B3'}});
  expect(body.page_char_start).toBeUndefined();
  await expect(grid(page).locator('.ag-cell.permanent-mark')).toHaveCount(4);
});

test('a saved cell highlight, also one a colleague made, is drawn on its sheet', async ({page}) => {
  await desk(page, {highlights: [{id: 'h9', document_id: 'od1', author_id: 'u2', author_name: 'Asha', created_at: '2026-10-01T00:00:00Z', page_number: 2, quote: 'x', extraction_version: 'v1', anchor: ANCHOR}]});
  await grid(page).locator('.xl-tabs button', {hasText: 'Formulas'}).click();
  await expect(grid(page).locator('.ag-cell.permanent-mark')).toHaveCount(4);
});

test('a citation with a cell opens that sheet, marks the cell and flashes it', async ({page}) => {
  await page.emulateMedia({reducedMotion: 'no-preference'});           // the flash is off for people who asked for less motion
  await desk(page);
  await page.locator('#msgs .m.citely .cite').first().click();
  await expect(grid(page).locator('.xl-tabs button[aria-selected="true"]')).toHaveText(/Formulas/);
  const marked = grid(page).locator('.ag-cell.current-citation');
  await expect(marked).toHaveCount(4);
  expect(await marked.first().evaluate(el => getComputedStyle(el).animationName)).toMatch(/citation-flash/);
});

test('a citation with no cell location says so', async ({page}) => {
  await desk(page, {messages: [q, answer([source()])]});
  await page.locator('#msgs .m.citely .cite').first().click();
  await expect(page.locator('#toast')).toContainText('no cell location');
  await expect(grid(page).locator('.ag-cell.current-citation')).toHaveCount(0);
});
