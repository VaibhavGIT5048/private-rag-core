import {test, expect, Page} from '@playwright/test';
import {mockApi, signedIn, MockOptions} from './mock-api';

// Epic 04 T4.1.6 on screen: every answer says how it was made and can be asked the other way; a whole-document result can be
// copied as Markdown with its pages; a long run is not cut off while it is still reporting progress.
const TABLE = 'Read 2 of 2 pages.\n\n| Invoice | Total |\n| --- | --- |\n| LMT-001 [1] | INR 5.00 [2] |\n\n**Results**\n- Total Total: **INR 5.00**';
const source = (id: string, page: number, quote: string) => ({citation_id: id, document_id: 'doc1', source: 'Alpha report.txt', page, quote, content: quote,
  page_char_start: 0, page_char_end: quote.length, extraction_version: 'v1', evidence_role: 'cited'});
const SOURCES = [source('c1', 1, 'LMT-001'), source('c2', 2, 'INR 5.00')];

async function desk(page: Page, opts: MockOptions = {}) {
  await signedIn(page);
  const api = await mockApi(page, opts);
  await page.goto('studio.html?space=org&desk=doc1');
  await expect(page.locator('#message-input')).toBeEnabled();
  return api;
}
const ask = async (page: Page, text: string) => { await page.locator('#message-input').fill(text); await page.locator('#message-input').press('Enter'); };
const queries = (api: any) => api.log.filter((r: any) => r.path === '/query/stream').map((r: any) => r.body);
const answers = (page: Page) => page.locator('#messages .m.citely[data-once]');   // answers only, not the welcome or the working bubble

test('an answer from passages says so and can be asked of the whole document, as a new question with the same words', async ({page}) => {
  const api = await desk(page, {strategy: 'passages'});
  await ask(page, 'Who are the suppliers?');
  const how = answers(page).last().locator('.dx-how');
  await expect(how).toContainText('Answered from the passages found');
  await how.getByRole('button', {name: 'Read the whole document instead'}).click();
  await expect(answers(page)).toHaveCount(2);
  await expect(answers(page).last().locator('.dx-how')).toContainText('Read the whole document');
  await expect(answers(page).last().getByRole('button', {name: 'Answer from passages instead'})).toBeVisible();
  const sent = queries(api);
  expect(sent.map((b: any) => [b.question, b.mode])).toEqual([['Who are the suppliers?', undefined], ['Who are the suppliers?', 'whole_document']]);
  expect(sent[1].client_question_id).not.toBe(sent[0].client_question_id);
});

// The theme switch and these buttons once shared an attribute (data-mode): asking the other way flipped light and dark.
test('asking the other way never changes the theme', async ({page}) => {
  await desk(page, {strategy: 'passages'});
  const theme = () => page.locator('html').getAttribute('data-mode');
  const before = await theme();
  await ask(page, 'Who are the suppliers?');
  await answers(page).last().getByRole('button', {name: 'Read the whole document instead'}).click();
  await expect(answers(page)).toHaveCount(2);
  expect(await theme()).toBe(before);
  await answers(page).last().getByRole('button', {name: 'Answer from passages instead'}).click();
  await expect(answers(page)).toHaveCount(3);
  expect(await theme()).toBe(before);
});

for (const [strategy, words] of [['overview', 'Summary of the whole document'], ['multi_part', 'Searched the passages for each question'], ['combined', 'Read the whole document, and answered your other question from passages']] as const) {
  test(`how it was answered: ${strategy}`, async ({page}) => {
    await desk(page, {strategy});
    await ask(page, 'Tell me about the invoices');
    await expect(answers(page).last().locator('.dx-how')).toContainText(words);
  });
}

test('a whole-document result is a table with citations, and copying it keeps the pages instead of the numbers', async ({page}) => {
  await page.addInitScript(() => { (window as any).__copied = []; Object.defineProperty(navigator, 'clipboard', {configurable: true, value: {writeText: async (t: string) => { (window as any).__copied.push(t); }}}); });
  await desk(page, {strategy: 'whole_document', answer: TABLE, sources: SOURCES});
  await ask(page, 'Total of all invoices');
  const answer = answers(page).last();
  await expect(answer.locator('table')).toBeVisible();
  await expect(answer.locator('table .dx-cite')).toHaveCount(2);
  await answer.getByRole('button', {name: 'Copy table and method'}).click();
  const copied: string = await page.evaluate(() => (window as any).__copied.at(-1));
  expect(copied).toContain('| LMT-001 (Alpha report.txt p.1) | INR 5.00 (Alpha report.txt p.2) |');
  expect(copied).not.toMatch(/\[\d+\]/);
  expect(copied).toContain('Total of all invoices');
});

test('how it was answered is still there after a reload, and older answers show nothing', async ({page}) => {
  const api = await desk(page, {strategy: 'whole_document'});
  await ask(page, 'Total of all invoices');
  await expect(answers(page).last().locator('.dx-how')).toContainText('Read the whole document');
  api.turns.get('org:doc1')!.unshift({id: 'old', client_question_id: undefined, question: 'An older question', answer: 'An older answer', sources: [], created_at: '2026-10-01T00:00:00Z'});
  await page.reload();
  await expect(answers(page)).toHaveCount(2);
  await expect(answers(page).first().locator('.dx-how')).toHaveCount(0);
  await expect(answers(page).last().locator('.dx-how')).toContainText('Read the whole document');
});

test('a run over the page limit gives the reason and keeps the question in the box', async ({page}) => {
  await desk(page, {queryRefusal: {status: 413, body: {detail: 'A whole-document calculation reads at most 100 pages, and this has 101.'}}});
  await ask(page, 'Total of all invoices');
  await expect(page.locator('#toast')).toContainText('reads at most 100 pages');
  await expect(page.locator('#message-input')).toHaveValue('Total of all invoices');
});

test('a long answer that keeps reporting progress is not cut off at two minutes', async ({page}) => {
  await page.clock.install();
  await page.addInitScript(() => {
    const real = window.fetch;
    window.fetch = ((input: any, init?: any) => {
      if (!String(input).endsWith('/query/stream')) return real(input, init);
      const done = {type: 'done', response: {request_id: 'q', answer: 'FINISHED AFTER A LONG RUN', sources: [], model: 'm', strategy: 'whole_document'}};
      const body = new ReadableStream({start(controller) {
        const send = (o: any) => controller.enqueue(new TextEncoder().encode(JSON.stringify(o) + '\n'));
        for (let n = 1; n <= 3; n++) setTimeout(() => send({type: 'delta', text: `Reading pages, step ${n}…`}), n * 100_000);
        setTimeout(() => { send(done); controller.close(); }, 390_000);
        init?.signal?.addEventListener('abort', () => controller.error(new DOMException('aborted', 'AbortError')));
      }});
      return Promise.resolve(new Response(body, {status: 200, headers: {'content-type': 'application/x-ndjson'}}));
    }) as typeof fetch;
  });
  await desk(page);
  await ask(page, 'Total of all invoices');
  for (let i = 0; i < 40; i++) { await page.clock.runFor(10_000); await page.waitForTimeout(5); }
  await expect(answers(page).last()).toContainText('FINISHED AFTER A LONG RUN');
});

// The server's own keep-alive: a first "started" line and a "ping" every 15 seconds while a step is silent. The page shows nothing for
// them, they keep the long run alive, and the answer still arrives.
test('the keep-alive lines of a long silent run are ignored and the answer still arrives', async ({page}) => {
  await page.clock.install();
  await page.addInitScript(() => {
    const real = window.fetch;
    window.fetch = ((input: any, init?: any) => {
      if (!String(input).endsWith('/query/stream')) return real(input, init);
      const done = {type: 'done', response: {request_id: 'q', answer: 'FINISHED AFTER A SILENT RUN', sources: [], model: 'm', strategy: 'whole_document'}};
      const body = new ReadableStream({start(controller) {
        const send = (o: any) => controller.enqueue(new TextEncoder().encode(JSON.stringify(o) + '\n'));
        send({type: 'started'});
        for (let n = 1; n <= 26; n++) setTimeout(() => send({type: 'ping'}), n * 15_000);
        setTimeout(() => { send(done); controller.close(); }, 395_000);
        init?.signal?.addEventListener('abort', () => controller.error(new DOMException('aborted', 'AbortError')));
      }});
      return Promise.resolve(new Response(body, {status: 200, headers: {'content-type': 'application/x-ndjson'}}));
    }) as typeof fetch;
  });
  await desk(page);
  await ask(page, 'Total of all invoices');
  for (let i = 0; i < 41; i++) { await page.clock.runFor(10_000); await page.waitForTimeout(5); }
  await expect(answers(page).last()).toContainText('FINISHED AFTER A SILENT RUN');
  await expect(page.locator('#messages')).not.toContainText('interrupted');
});

// Stop for a whole-document run (owner, 2026-12-02): the server says the run can be stopped, Stop asks it to stop (the work done is
// charged) and the run ends with a "cancelled" line; the question goes back to the box. A stop that did not go through says so and
// can be pressed again; the run goes on meanwhile.
async function stoppableRun(page: Page, cancelStatus: number) {
  await page.addInitScript((cancelStatus: number) => {
    const real = window.fetch, w = window as any; w.__cancels = [];
    window.fetch = ((input: any, init?: any) => {
      const url = String(input);
      if (url.endsWith('/query/cancel')) {
        w.__cancels.push(JSON.parse(init.body));
        if (cancelStatus === 202) setTimeout(() => w.__end?.({type: 'cancelled'}), 50);
        return Promise.resolve(new Response(JSON.stringify(cancelStatus === 202 ? {requested: true} : {detail: 'Stopping did not go through. Try again.'}),
          {status: cancelStatus, headers: {'content-type': 'application/json'}}));
      }
      if (!url.endsWith('/query/stream')) return real(input, init);
      const body = new ReadableStream({start(controller) {
        const send = (o: any) => controller.enqueue(new TextEncoder().encode(JSON.stringify(o) + '\n'));
        send({type: 'started', stoppable: true}); send({type: 'delta', text: 'Reading pages 1 to 6 of 20…'});
        w.__end = (o: any) => { send(o); controller.close(); };
      }});
      return Promise.resolve(new Response(body, {status: 200, headers: {'content-type': 'application/x-ndjson'}}));
    }) as typeof fetch;
  }, cancelStatus);
  await desk(page);
  await ask(page, 'Total of all invoices');
  await expect(page.locator('#messages')).toContainText('Reading pages 1 to 6');
}

test('Stop asks the server to stop a whole-document run, and the question comes back to the box', async ({page}) => {
  await stoppableRun(page, 202);
  const stop = page.getByRole('button', {name: 'Stop answering'});
  await stop.click();
  await expect.poll(() => page.evaluate(() => (window as any).__cancels.map((c: any) => Object.keys(c)))).toEqual([['client_question_id']]);
  await expect(page.locator('#message-input')).toHaveValue('Total of all invoices');
  await expect(page.locator('#toast')).toContainText('Stopped');
  await expect(page.getByRole('button', {name: 'Send message'})).toBeVisible();
  expect(await page.evaluate(() => (window as any).__cancels.length)).toBe(1);
});

test('a Stop that did not go through says so, can be pressed again, and the answer still arrives', async ({page}) => {
  await stoppableRun(page, 503);
  await page.getByRole('button', {name: 'Stop answering'}).click();
  await expect(page.locator('#toast')).toContainText('Stopping did not go through');
  await expect(page.getByRole('button', {name: 'Stop answering'})).toBeEnabled();
  await page.evaluate(() => (window as any).__end({type: 'done', response: {request_id: 'q', answer: 'FINISHED ANYWAY', sources: [], model: 'm', strategy: 'whole_document'}}));
  await expect(answers(page).last()).toContainText('FINISHED ANYWAY');
});

test('a calculation too large for the plan says why under the box and keeps saying it, with the question kept', async ({page}) => {
  const words = 'This calculation needs more than your whole 5-hour question allowance, so it cannot run on your plan. Ask about fewer pages, for example “pages 1 to 18”.';
  const meter = {used_percent: 5, resets_at: new Date(Date.now() + 3 * 3600_000).toISOString()};
  await desk(page, {queryRefusal: {status: 413, body: {detail: words}}, allowance: {workspace: {id: 'w', name: 'Personal', kind: 'personal'}, plan: {id: 'free', name: 'Free'},
    questions: {day: meter, five_hour: meter, week: {used_percent: 2, resets_at: new Date(Date.now() + 72 * 3600_000).toISOString()}},
    documents: {used: 1, limit: 10}, pages: {used: 1, limit: 300}, storage: {used_mb: 1, limit_mb: 100}, questions_per_document: {limit: 10}, members: {limit: 1}, upgrade: {payments: false, interest_form: true}}});
  await ask(page, 'Total of all invoices');
  await expect(page.locator('#q-why')).toContainText(words);
  await page.waitForTimeout(6000);                                       // longer than a toast stays
  await expect(page.locator('#q-why')).toContainText(words);
  await expect(page.locator('#message-input')).toHaveValue('Total of all invoices');
  await expect(page.locator('#message-input')).toBeEnabled();
});
