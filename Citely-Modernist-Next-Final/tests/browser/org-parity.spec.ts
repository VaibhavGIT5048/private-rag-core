import {test, expect, Page} from '@playwright/test';
import {mockApi, signedIn} from './mock-api';
import {orgApi, studyGroup, Role} from './org-mock';
import {liveApi, userMsg, citelyMsg, DEFAULT_PAGES, PAGE1} from './live-mock';

// #66: the organization workspace matches the personal one. On the desk: the account menu, zoom and page orientation, Keep
// citations and a Citations tab. In the library: the Citations page. Kept citations are each member's own (the server copies
// the quote from its own answer: tests/test_org_kept_citations.py). Nothing here may send a personal-only request (#68).
const Q = 'Reversible processes pass through equilibrium states.';
const ask = userMsg(1, 'u1', '@citely what is a reversible process?');
const answer = citelyMsg(2, ask, 'It passes through equilibrium states [1]. Entropy never decreases [2].', [
  {citation_id: 'cit-a', document_id: 'od1', page: 1, quote: Q, page_char_start: 0, page_char_end: Q.length, extraction_version: 'v1'},
  {citation_id: 'cit-b', document_id: 'od1', page: 2, quote: 'the total entropy of an isolated system never decreases.', page_char_start: 24, page_char_end: 80, extraction_version: 'v1'}]);

async function setup(page: Page, role: Role = 'owner') {
  const wrong: string[] = [];
  page.on('request', r => { const path = new URL(r.url()).pathname; if (r.headers()['x-citely-workspace'] === 'org-sg' && /^\/(conversations|state|query|annotations)\b|^\/documents\/[^/]+\/history/.test(path)) wrong.push(r.method() + ' ' + path); });
  await signedIn(page); await mockApi(page, {me: {name: 'Test Person'} as any});
  await orgApi(page, {orgs: [studyGroup(role)]});
  const live = await liveApi(page, {role, messages: role === 'reader' ? [] : [ask, answer], pages: DEFAULT_PAGES()});
  const kept: any[] = [], saves: any[] = []; let ref: any = {reference: {}, revision: 0}, next = 1;
  await page.route(/127\.0\.0\.1:8000\/orgs\/org-sg\/(citations|documents\/od1\/(citations|reference))/, async route => {
    const req = route.request(), path = new URL(req.url()).pathname, m = req.method();
    if (role === 'reader') return route.fulfill({status: 404, json: {detail: 'Not found'}});
    if (path.endsWith('/documents/od1/citations')) {
      const body = req.postDataJSON(); saves.push(body); let added = 0, already = 0;
      for (const n of body.sources) { const s = (answer.sources as any[])[n - 1]; if (kept.some(k => k.citation_id === s.citation_id)) { already++; continue; } added++;
        kept.push({id: 'k' + next++, document_id: 'od1', kind: 'citation', citation_id: s.citation_id, page_number: s.page, quote: s.quote, page_char_start: s.page_char_start, page_char_end: s.page_char_end, extraction_version: 'v1', anchor: null, created_at: new Date().toISOString()}); }
      return route.fulfill({json: {added, already}});
    }
    if (path.endsWith('/reference')) { if (m === 'PUT') { const {expected_revision, ...value} = req.postDataJSON(); if (expected_revision !== ref.revision) return route.fulfill({status: 409, json: {detail: 'Changed elsewhere.', code: 'revision_conflict'}}); ref = {reference: value, revision: ref.revision + 1}; } return route.fulfill({json: ref}); }
    if (m === 'DELETE') { const at = kept.findIndex(k => path.endsWith('/' + k.id)); if (at < 0) return route.fulfill({status: 404, json: {detail: 'Not found'}}); kept.splice(at, 1); return route.fulfill({json: {deleted: true}}); }
    return route.fulfill({json: {citations: kept}});
  });
  await page.goto('studio.html?space=org&org=org-sg');
  await expect(page.locator('.lx-shell')).toBeVisible();
  return {live, kept, saves, wrong, ref: () => ref};
}
async function desk(page: Page) {
  await page.locator('[data-org-open="od1"]').first().click();
  await expect(page.locator('.conn')).toHaveAttribute('data-state', 'live');
}

test('the rail has the account menu: name, Settings, How it works, Trusted browsers, Sign out', async ({page}) => {
  const s = await setup(page); await desk(page);
  await page.locator('.org-desk .rail [data-od-account]').click();
  const menu = page.locator('#modal[open]');
  await expect(menu).toContainText('Test Person');
  for (const name of ['Settings', 'How it works', 'Trusted browsers', 'Sign out']) await expect(menu.getByRole('button', {name})).toBeVisible();
  await menu.getByRole('button', {name: 'Settings'}).click();
  await expect(page.locator('#modal[open]')).toContainText('Quick settings');
  expect(s.wrong).toEqual([]);
});

test('zoom and page orientation work on the document and are remembered on this device', async ({page}) => {
  const s = await setup(page); await desk(page);
  await page.getByRole('button',{name:'Tools',exact:true}).click();
  const out = page.locator('.org-desk .dbar .od-zoom output');
  await expect(out).toHaveText('100%');
  const size = () => page.locator('#pgtext').evaluate(e => parseFloat(getComputedStyle(e).fontSize));
  const before = await size();
  await page.locator('.org-desk [data-od-zoom="10"]').click();
  await expect(out).toHaveText('110%');
  expect(await size()).toBeGreaterThan(before);
  await page.locator('.org-desk [data-od-layout="landscape"]').click();
  await expect(page.locator('.org-desk [data-od-layout="landscape"]')).toHaveAttribute('aria-pressed', 'true');
  await page.reload(); await expect(page.locator('.org-desk .conn')).toHaveAttribute('data-state', 'live');
  await page.getByRole('button',{name:'Tools',exact:true}).click();
  await expect(out).toHaveText('110%');
  await expect(page.locator('.org-desk [data-od-layout="landscape"]')).toHaveAttribute('aria-pressed', 'true');
  expect(s.wrong).toEqual([]);
});

test('Keep citations: choose the passages, they appear in the Citations tab, and one can be deleted', async ({page}) => {
  const s = await setup(page); await desk(page);
  await page.locator('#msgs .m.citely').getByRole('button', {name: 'Keep citations'}).click();
  const picker = page.locator('#modal[open]');
  await expect(picker.locator('input[name="keep"]')).toHaveCount(2);
  await picker.locator('input[name="keep"]').nth(1).uncheck();
  await picker.getByRole('button', {name: 'Keep 1 citation'}).click();
  await expect(page.locator('.org-desk .notes [data-tab="cites"]')).toHaveAttribute('aria-selected', 'true');
  await expect(page.locator('.org-desk .notes .od-kept')).toHaveCount(1);
  await expect(page.locator('.org-desk .notes .od-kept')).toContainText(Q);
  expect(s.saves).toEqual([{message_id: 'c2', sources: [1]}]);
  await page.locator('#msgs .m.citely').getByRole('button', {name: 'Keep citations'}).click();
  await expect(page.locator('#modal[open] input[name="keep"]').first()).toBeDisabled();            // already kept
  await page.keyboard.press('Escape');
  await page.locator('.org-desk .notes .od-kept').getByRole('button', {name: /Delete/}).click();
  await expect(page.locator('.org-desk .notes .od-kept')).toHaveCount(0);
  expect(s.kept).toHaveLength(0);
  expect(s.wrong).toEqual([]);
});

test('the organization Citations page lists my kept citations, saves reference details, and opens the passage', async ({page}) => {
  const s = await setup(page); await desk(page);
  await page.locator('#msgs .m.citely').getByRole('button', {name: 'Keep citations'}).click();
  await page.locator('#modal[open]').getByRole('button', {name: /Keep 2/}).click();
  await expect(page.locator('.org-desk .notes .od-kept')).toHaveCount(2);
  await page.locator('.org-desk .topbar [data-od-go="home"]').click();
  await expect(page.locator('[data-org-tab="citations"] .soon')).toHaveCount(0);
  await page.locator('[data-org-tab="citations"]').click();
  await expect(page.locator('.cites [data-cite-item]')).toHaveCount(2);
  await page.locator('#bib-form [name="authors"]').fill('Ada Lovelace');
  await page.locator('#bib-form').getByRole('button', {name: 'Save details'}).click();
  await expect(page.locator('#toast')).toContainText('Reference details saved');
  expect(s.ref().reference.authors).toBe('Ada Lovelace');
  await page.getByRole('option').filter({hasText:Q}).click();
  await page.locator('[data-cite-open]').click();
  await expect(page.locator('.rd.desk.org-desk')).toBeVisible();
  // The passage may be drawn in more than one piece (another mark's edge can fall inside it): what matters is the text marked.
  await expect(page.locator('.page .hl.cur').first()).toBeVisible();
  await expect.poll(() => page.locator('.page .hl.cur').allTextContents().then(t => t.join(''))).toBe(Q);
  expect(s.wrong).toEqual([]);
});

test('a read-only member is told why there are no citations, and has no Keep button', async ({page}) => {
  await setup(page, 'reader');
  await page.locator('[data-org-tab="citations"]').click();
  await expect(page.locator('.lx-main')).toContainText('Kept citations come from the group chat');
  await expect(page.locator('.cites-empty [data-cites-retry]')).toHaveCount(0);
});

test('kept citations that cannot be loaded say so with Try again, and the rest of the desk keeps working', async ({page}) => {
  const errors: string[] = []; page.on('pageerror', e => errors.push(e.message));
  await setup(page);
  let fail = true;
  await page.route(/\/orgs\/org-sg\/citations$/, r => fail ? r.fulfill({status: 503, json: {detail: 'Try again'}}) : r.fallback());
  await desk(page);
  await expect(page.locator('#my-note')).toBeEnabled();                                  // the other panes are untouched
  await page.locator('.org-desk .notes [data-tab="cites"]').click();
  await expect(page.locator('.org-desk .notes')).toContainText('Your kept citations could not be loaded');
  fail = false;
  await page.locator('.org-desk .notes [data-act="kept-retry"]').click();
  await expect(page.locator('.org-desk .notes')).toContainText('No kept citations for this file yet');
  expect(errors).toEqual([]);
});

test('the shared desk has the personal document tools button and restores its file on refresh', async ({page}) => {
  const s = await setup(page); await desk(page);
  await expect(page.locator('.dbar .dx-file-static')).toContainText('pdf');
  const tools = page.locator('.dbar').getByRole('button', {name:'Tools', exact:true});
  await tools.click();
  await expect(page.getByRole('button', {name:'Zoom in'})).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(tools).toBeFocused();
  await expect(tools).toHaveAttribute('aria-expanded', 'false');
  await page.reload();
  await expect(page.locator('.org-desk .conn')).toHaveAttribute('data-state','live');
  expect(s.wrong).toEqual([]);
});

test('a shared file reopens at the page and notes tab being reviewed', async ({page}) => {
  await setup(page); await desk(page);
  await page.getByRole('button',{name:'Next page'}).click();
  await page.locator('[data-act="notes-tab"][data-tab="hls"]').click();
  await page.reload();
  await expect(page.locator('#pager')).toContainText('2 / 2');
  await expect(page.locator('[data-act="notes-tab"][data-tab="hls"]')).toHaveAttribute('aria-selected','true');
});
