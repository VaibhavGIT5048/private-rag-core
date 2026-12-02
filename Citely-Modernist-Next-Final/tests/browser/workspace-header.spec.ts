import {test, expect, Page} from '@playwright/test';
import {mockApi, signedIn} from './mock-api';

// Story 3.2, T3.2.7 (workspace page): every workspace-scoped request names the workspace the person is working in with
// X-Citely-Workspace, so asking and uploading in a team workspace are billed and stored in the team. The personal workspace
// and the account's own calls send no header. The mock records the header of every request (`workspace` in its log).

const TEAM = 'w-team';
const entry = (id: string, name: string) => ({id, name, pages: 1, size: '—', kind: 'document', status: 'Ready', folder: null, ingestedAt: '2026-10-01', added: '1/10/2026'});
const catalog = () => ({orgs: [{id: 'personal', name: 'Personal', spaces: [
  {id: 'org', name: 'My workspace', folders: [], docs: [entry('doc1', 'Alpha report.txt')]},
  {id: 'sp2', name: 'Acme', workspace_id: TEAM, folders: [], docs: [entry('doc2', 'Beta report.txt')]}]}]});
type Api = Awaited<ReturnType<typeof mockApi>>;
const since = (api: Api, mark: number) => api.log.slice(mark);
const sent = (api: Api, mark: number, test: (r: Api['log'][number]) => boolean) => since(api, mark).filter(test);
const ask = async (page: Page, text: string) => { await page.locator('#message-input').fill(text); await page.locator('#message-input').press('Enter'); };
const openDoc = (page: Page, id: string) => page.locator(`button.lx-name[data-open="${id}"]`).click();
const upload = async (page: Page, name: string) => {
  await page.locator('[data-upload]').first().click();
  await page.locator('#upload-input').setInputFiles({name, mimeType: name.endsWith('.pdf') ? 'application/pdf' : 'text/plain', buffer: Buffer.from('Source. '.repeat(40))});
};
const switchTo = async (page: Page, space: string) => { await page.locator('[data-menu="ws"]').click(); await page.locator(`.lx-ws-menu [data-switch="${space}"]`).click(); };
const start = async (page: Page, space: string, opts: any = {}) => {
  const api = await mockApi(page, {jobRunningPolls: 1, ...opts});
  api.records.set('catalog', {value: catalog(), revision: 1});
  await page.goto('studio.html?space=' + space);
  await expect(page.locator('#file-search')).toBeVisible();
  return api;
};

test.describe('the workspace header', () => {
  test.beforeEach(async ({page}) => { await signedIn(page); });

  test('in a team workspace, asking (streamed) names the team, and so do the conversation calls around it', async ({page}) => {
    const api = await start(page, 'sp2');
    const mark = api.log.length;
    await openDoc(page, 'doc2');
    await ask(page, 'What is in it?');
    await expect(page.locator('#messages')).toContainText('ANSWER FOR doc2');
    const asked = sent(api, mark, r => r.path === '/query/stream');
    expect(asked.length).toBeGreaterThan(0);
    expect(asked.every(r => r.workspace === TEAM)).toBe(true);
    for (const piece of ['/pages', '/notes', '/annotations', '/turns'])
      expect(sent(api, mark, r => r.path.endsWith(piece)).every(r => r.workspace === TEAM) && sent(api, mark, r => r.path.endsWith(piece)).length > 0, piece).toBe(true);
    const chat = sent(api, mark, r => r.path.startsWith('/state/chat:'));
    expect(chat.length).toBeGreaterThan(0);
    expect(chat.every(r => r.workspace === TEAM)).toBe(true);
  });

  test('in a team workspace, the plain (non-streamed) question route names the team too', async ({page}) => {
    const api = await start(page, 'sp2');
    const mark = api.log.length;
    // An older server without /query/stream answers 404 and the page asks the ordinary way: both calls carry the header.
    await page.route(/127\.0\.0\.1:8000\/query\/stream/, route => route.fulfill({status: 404, json: {detail: 'Not Found'}}));
    await openDoc(page, 'doc2');
    await ask(page, 'And the plain route?');
    await expect(page.locator('#messages')).toContainText('ANSWER FOR doc2');
    const plain = sent(api, mark, r => r.path === '/query');
    expect(plain.length).toBeGreaterThan(0);
    expect(plain.every(r => r.workspace === TEAM)).toBe(true);
  });

  test('in a team workspace, uploading, polling the job and listing documents name the team', async ({page}) => {
    const api = await start(page, 'sp2');
    const mark = api.log.length;
    await upload(page, 'New.pdf');
    await expect.poll(() => sent(api, mark, r => r.path.startsWith('/ingest/jobs/')).length).toBeGreaterThan(0);
    await expect.poll(() => sent(api, mark, r => r.path === '/documents').length).toBeGreaterThan(0);
    for (const [label, test] of [['upload', (r: any) => r.path === '/ingest/async'], ['job', (r: any) => r.path.startsWith('/ingest/jobs/')], ['list', (r: any) => r.path === '/documents']] as const) {
      const calls = sent(api, mark, test);
      expect(calls.length, label).toBeGreaterThan(0);
      expect(calls.every(r => r.workspace === TEAM), label).toBe(true);
    }
  });

  test('in a team workspace, using a sample names the team', async ({page}) => {
    const api = await start(page, 'sp2', {samples: [{kind: 'PDF', items: [{id: 's-pdf', name: 'Annual report', filename: 'annual-report.pdf', kind: 'PDF', bytes: 300_000}]}]});
    const mark = api.log.length;
    await page.locator('[data-upload]').first().click();
    await page.locator('#sample-picker [data-sample="s-pdf"]').click();
    await expect.poll(() => sent(api, mark, r => r.path === '/samples/s-pdf/use').length).toBe(1);
    expect(sent(api, mark, r => r.path === '/samples/s-pdf/use')[0].workspace).toBe(TEAM);
    await expect.poll(() => sent(api, mark, r => r.path.startsWith('/ingest/jobs/')).length).toBeGreaterThan(0);
    expect(sent(api, mark, r => r.path.startsWith('/ingest/jobs/')).every(r => r.workspace === TEAM)).toBe(true);
  });

  test('in a team workspace, deleting a document names the team', async ({page}) => {
    const api = await start(page, 'sp2');
    const mark = api.log.length;
    await page.locator('[data-delete-doc="doc2"]').evaluate(b => (b as HTMLElement).click());
    await page.locator('#delete-confirm').click();
    await expect.poll(() => sent(api, mark, r => r.method === 'DELETE' && r.path === '/documents/doc2').length).toBe(1);
    expect(sent(api, mark, r => r.method === 'DELETE' && r.path === '/documents/doc2')[0].workspace).toBe(TEAM);
  });

  test('in the personal workspace none of them carries the header', async ({page}) => {
    const api = await start(page, 'org');
    const mark = api.log.length;
    await openDoc(page, 'doc1');
    await ask(page, 'What is in it?');
    await expect(page.locator('#messages')).toContainText('ANSWER FOR doc1');
    await page.goto('studio.html?space=org');
    await expect(page.locator('#file-search')).toBeVisible();
    await upload(page, 'Mine.pdf');
    await expect.poll(() => sent(api, mark, r => r.path.startsWith('/ingest/jobs/')).length).toBeGreaterThan(0);
    await expect.poll(() => sent(api, mark, r => r.path === '/documents').length).toBeGreaterThan(1);
    await page.locator('[data-delete-doc="doc1"]').evaluate(b => (b as HTMLElement).click());
    await page.locator('#delete-confirm').click();
    await expect.poll(() => sent(api, mark, r => r.method === 'DELETE' && r.path === '/documents/doc1').length).toBe(1);
    const scoped = since(api, mark).filter(r => r.path.startsWith('/query') || r.path.startsWith('/ingest') || r.path.startsWith('/documents') || r.path.startsWith('/conversations') || r.path.startsWith('/state/chat:'));
    for (const piece of ['/query/stream', '/ingest/async', '/ingest/jobs/', '/documents', '/conversations/', '/state/chat:']) expect(scoped.some(r => r.path.startsWith(piece)), piece).toBe(true);
    // The page lists every space in its own workspace when it starts, so the team's list (reloaded above) names the team; nothing else does.
    expect(scoped.filter(r => r.workspace !== undefined && !(r.path === '/documents' && r.workspace === TEAM))).toEqual([]);
  });

  test('after switching from the team to the personal workspace the next request has no header, and back again it has one', async ({page}) => {
    const api = await start(page, 'sp2');
    await switchTo(page, 'org');
    await expect(page.locator('button.lx-name[data-open="doc1"]')).toBeVisible();
    let mark = api.log.length;
    await openDoc(page, 'doc1');
    await ask(page, 'Personal question');
    await expect(page.locator('#messages')).toContainText('ANSWER FOR doc1');
    const personal = sent(api, mark, r => r.path === '/query/stream');
    expect(personal.length).toBeGreaterThan(0);
    expect(personal.every(r => r.workspace === undefined)).toBe(true);
    await page.goto('studio.html?space=sp2');
    await expect(page.locator('#file-search')).toBeVisible();
    await switchTo(page, 'org');
    await switchTo(page, 'sp2');
    mark = api.log.length;
    await openDoc(page, 'doc2');
    await ask(page, 'Team question');
    await expect(page.locator('#messages')).toContainText('ANSWER FOR doc2');
    expect(sent(api, mark, r => r.path === '/query/stream').every(r => r.workspace === TEAM)).toBe(true);
  });

  test('a question already on its way keeps the header it was sent with, and the next request after a switch has none', async ({page}) => {
    const api = await start(page, 'sp2', {queryDelayMs: 1500});
    await openDoc(page, 'doc2');
    await ask(page, 'A slow question');
    await expect.poll(() => api.log.filter(r => r.path === '/query/stream').length).toBe(1);
    await page.locator('[data-dx-home="overview"]').click();                 // back to the library, where the workspace menu is
    await page.locator('[data-menu="ws"]').click();
    const mark = api.log.length;
    await page.locator('.lx-ws-menu [data-switch="org"]').click();
    await expect.poll(() => sent(api, mark, r => r.path === '/workspace/allowance').length).toBeGreaterThan(0);
    expect(api.log.filter(r => r.path === '/query/stream')[0].workspace).toBe(TEAM);
    expect(sent(api, mark, r => r.path === '/workspace/allowance').every(r => r.workspace === undefined)).toBe(true);
  });

  test("account-level calls never carry it, even in a team workspace", async ({page}) => {
    const api = await start(page, 'sp2');
    await page.evaluate(() => window.dispatchEvent(new Event('focus')));
    await expect.poll(() => api.log.filter(r => r.path === '/me/usage').length).toBeGreaterThan(0);
    const accountLevel = api.log.filter(r => r.path === '/me' || r.path === '/me/usage' || r.path === '/me/presence' || r.path === '/catalog' || r.path === '/state/catalog' || r.path === '/state/profile' || r.path === '/health');
    expect(accountLevel.length).toBeGreaterThan(2);
    expect(accountLevel.filter(r => r.workspace !== undefined)).toEqual([]);
  });
});

// T3.2.7 follow-up: the document list is read once per workspace the catalog shows (each with its own header, the personal one
// with none), and a request about one document names the workspace that holds that document, not the one the page is in.
const owners = {documentOwners: {doc2: TEAM}};
const cite = (id: string, doc: string) => ({citation_id: id, document_id: doc, evidence_role: 'cited', page: 1, page_char_start: 0, page_char_end: 5, quote: 'Page ', content: 'Evidence', extraction_version: 'v1'});
const withCitation = async (page: Page, space: string, desk: string, doc: string) => {
  const api = await mockApi(page, owners);
  api.records.set('catalog', {value: catalog(), revision: 1});
  api.turns.set(`${space}:${desk}`, [{id: 't1', question: 'Where?', answer: 'There.', sources: [cite('c1', doc)], created_at: '2026-11-15T10:00:00Z'}]);
  await page.goto(`studio.html?space=${space}&desk=${desk}`);
  await expect(page.locator('[data-citation="c1"]')).toBeVisible();
  return api;
};

test.describe('the document list and document links name the workspace that holds the document', () => {
  test.beforeEach(async ({page}) => { await signedIn(page); });

  test('opening the page straight into a team space lists the team documents on first load, with the team header', async ({page}) => {
    const api = await start(page, 'sp2', owners);
    await expect(page.locator('button.lx-name[data-open="doc2"]')).toBeVisible();   // no second refresh needed
    const lists = api.log.filter(r => r.path === '/documents');
    expect(lists.some(r => r.workspace === TEAM)).toBe(true);
    expect(lists.every(r => r.workspace === undefined || r.workspace === TEAM)).toBe(true);
  });

  test('with a personal and a team space in the catalog, each space is listed with its own header (personal: none)', async ({page}) => {
    const api = await start(page, 'org', owners);
    await expect(page.locator('button.lx-name[data-open="doc1"]')).toBeVisible();
    const lists = api.log.filter(r => r.path === '/documents');
    expect(lists.filter(r => r.workspace === undefined).length).toBeGreaterThan(0);
    expect(lists.filter(r => r.workspace === TEAM).length).toBeGreaterThan(0);
    expect(lists.every(r => r.workspace === undefined || r.workspace === TEAM)).toBe(true);
    await switchTo(page, 'sp2');
    await expect(page.locator('button.lx-name[data-open="doc2"]')).toBeVisible();
  });

  test('a citation to a team document, opened from the personal space, reads that document with the team header and does not 404', async ({page}) => {
    const api = await withCitation(page, 'org', 'doc1', 'doc2');
    await page.locator('[data-citation="c1"]').click();
    await expect(page.locator('[data-page-text]')).toHaveAttribute('data-document-id', 'doc2');
    await expect(page.locator('[data-page-text]')).toHaveText('Page text of doc2.');
    const pages = api.log.filter(r => r.path === '/documents/doc2/pages');
    expect(pages.length).toBeGreaterThan(0);
    expect(pages.every(r => r.workspace === TEAM)).toBe(true);
    const own = api.log.filter(r => r.path === '/documents/doc1/history');   // the open document is personal: still no header
    expect(own.length).toBeGreaterThan(0);
    expect(own.every(r => r.workspace === undefined)).toBe(true);
  });

  test('a citation to a personal document, opened from a team space, reads it with no header', async ({page}) => {
    const api = await withCitation(page, 'sp2', 'doc2', 'doc1');
    await page.locator('[data-citation="c1"]').click();
    await expect(page.locator('[data-page-text]')).toHaveText('Page text of doc1.');
    const pages = api.log.filter(r => r.path === '/documents/doc1/pages');
    expect(pages.length).toBeGreaterThan(0);
    expect(pages.every(r => r.workspace === undefined)).toBe(true);
  });

  test('a document that is in no known space is requested with no header', async ({page}) => {
    const api = await withCitation(page, 'sp2', 'doc2', 'ghost');
    await page.locator('[data-citation="c1"]').click();
    await expect(page.locator('[data-page-text]')).toHaveText('Page text of ghost.');
    const pages = api.log.filter(r => r.path === '/documents/ghost/pages');
    expect(pages.length).toBeGreaterThan(0);
    expect(pages.every(r => r.workspace === undefined)).toBe(true);
  });
});
