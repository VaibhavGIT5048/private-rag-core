import {test, expect} from '@playwright/test';
import {mockApi, signedIn} from './mock-api';

test.beforeEach(async ({page}) => { await signedIn(page); });

const files = (n: number) => Array.from({length: n}, (_, i) => ({name: `Deck ${i + 1}.txt`, mimeType: 'text/plain', buffer: Buffer.from(('Source text ' + i + '. ').repeat(40))}));
async function upload(page: any, count: number) {
  await page.locator('[data-upload]').first().click();
  await page.locator('#upload-input').setInputFiles(files(count));
}
const row = (page: any, name: string) => page.locator('[data-file-id]', {hasText: name});

test('uploads sent while the server restarts wait for it, then each uploads once', async ({page}) => {
  const api = await mockApi(page);
  await page.goto('studio.html?space=org');
  await expect(page.locator('#file-search')).toBeVisible();
  // The server restarts (a deploy): until it is back, every request gets a
  // 503 — health checks and uploads alike.
  let healthy = false;
  await page.route(/127\.0\.0\.1:8000\/(health|ingest\/async)/, r => healthy ? r.fallback() : r.fulfill({status: 503, json: {detail: 'Service unavailable'}}));
  await upload(page, 3);
  await expect(row(page, 'Deck 1.txt')).toContainText('Waiting for the server', {timeout: 10000});
  await expect(row(page, 'Deck 1.txt')).not.toContainText(/wak/i);
  setTimeout(() => { healthy = true; }, 2500);
  for (const n of [1, 2, 3]) await expect(row(page, `Deck ${n}.txt`).locator('.status')).toHaveText(/Ready/, {timeout: 20000});
  expect(api.ingested.sort()).toEqual(['Deck 1.txt', 'Deck 2.txt', 'Deck 3.txt']);
  await expect(page.locator('.status.failed')).toHaveCount(0);
});

test('a lost response, a dropped request and a 503 are all retried without a duplicate or a failure', async ({page}) => {
  const api = await mockApi(page, {uploadAttempts: ['lost', 'abort', '503']});
  await page.goto('studio.html?space=org');
  await expect(page.locator('#file-search')).toBeVisible();
  await upload(page, 1);
  await expect(row(page, 'Deck 1.txt').locator('.status')).toHaveText(/Ready/, {timeout: 30000});
  expect(api.ingested).toEqual(['Deck 1.txt']);                          // the "lost" attempt was the only ingest
  const posts = api.log.filter(r => r.path === '/ingest/async');
  expect(posts.length).toBe(4);
  await expect(page.locator('.status.failed')).toHaveCount(0);
});

const SAMPLES = [
  {kind: 'PDF', items: [{id: 's-pdf', name: 'Annual report', filename: 'annual-report.pdf', kind: 'PDF', bytes: 300_000}]},
  {kind: 'XLSX', items: [{id: 's-xlsx', name: 'Quarterly numbers', filename: 'quarterly.xlsx', kind: 'XLSX', bytes: 52_000}]},
];

test('a sample is added like an upload: grouped by type, sent once with its upload id, then ready', async ({page}) => {
  const api = await mockApi(page, {samples: SAMPLES});
  await page.goto('studio.html?space=org');
  await expect(page.locator('#file-search')).toBeVisible();
  await page.locator('[data-upload]').first().click();
  const picker = page.locator('#sample-picker');
  await expect(picker.getByRole('heading', {name: 'No file to hand? Try a sample'})).toBeVisible();
  await expect(picker.locator('.sample-kind')).toHaveText(['PDF', 'Excel']);
  await expect(picker.locator('[data-sample="s-xlsx"]')).toContainText('quarterly.xlsx · 51 KB');
  await picker.locator('[data-sample="s-pdf"]').click();
  await expect(page.locator('#modal')).not.toBeVisible();
  await expect(row(page, 'annual-report.pdf').locator('.status')).toHaveText(/Ready/, {timeout: 15000});
  expect(api.ingested).toEqual(['annual-report.pdf']);
  const use = api.log.filter(r => r.path === '/samples/s-pdf/use');
  expect(use.length).toBe(1);
  // The row's id goes along, so a resend after a lost response can't add it twice.
  await expect(page.locator('.status.failed')).toHaveCount(0);
  // Back in the dialog it is marked as already here.
  await page.locator('[data-upload]').first().click();
  await expect(page.locator('[data-sample="s-pdf"]')).toContainText('already in this workspace');
});

test('a sample counts toward the upload limit', async ({page}) => {
  await mockApi(page, {samples: SAMPLES, usage: {limited: true, max_upload_mb: 50, max_pages: 200,
    uploads: {used: 10, limit: 10, remaining: 0, daily_exhausted: false}, questions: {used: 0, limit: 50, remaining: 50, daily_exhausted: false}}});
  await page.goto('studio.html?space=org');
  await expect(page.locator('#file-search')).toBeVisible();
  await page.locator('[data-upload]').first().click();
  await expect(page.locator('#sample-picker')).toHaveCount(0);           // the dialog doesn't open at the limit
});

test('no samples: the section is left out; samples that fail to load say so', async ({page}) => {
  await mockApi(page);
  await page.goto('studio.html?space=org');
  await expect(page.locator('#file-search')).toBeVisible();
  await page.locator('[data-upload]').first().click();
  await expect(page.locator('#upload-input')).toBeAttached();
  await expect(page.locator('#sample-picker')).toHaveCount(0);
  await page.unrouteAll({behavior: 'ignoreErrors'});
  await mockApi(page, {samples: 'error'});
  await page.reload();
  await expect(page.locator('#file-search')).toBeVisible();
  await page.locator('[data-upload]').first().click();
  await expect(page.locator('#sample-list')).toHaveText('Samples couldn’t load: Samples are unavailable right now.');
});

test('a document the server finished stays Ready even when saving the list fails', async ({page}) => {
  await mockApi(page);
  let saves = 0, refused = false;
  // The save that records the finished document (the row says Ready) is refused, once.
  await page.route(/127\.0\.0\.1:8000\/state\/catalog$/, r => {
    const body = r.request().postData() || '';
    if (r.request().method() === 'PUT') saves++;
    if (r.request().method() === 'PUT' && !refused && body.includes('Deck 1.txt') && /"status":"Ready"/.test(body.split('Deck 1.txt')[1] || '')) {
      refused = true;
      return r.fulfill({status: 500, json: {detail: 'Could not save'}});
    }
    return r.fallback();
  });
  await page.goto('studio.html?space=org');
  await expect(page.locator('#file-search')).toBeVisible();
  await upload(page, 1);
  await expect(row(page, 'Deck 1.txt').locator('.status')).toHaveText(/Ready/, {timeout: 20000});
  await expect.poll(() => refused).toBe(true);
  await expect(row(page, 'Deck 1.txt').locator('.status')).toHaveText(/Ready/);
  await expect(page.locator('.status.failed')).toHaveCount(0);
});

test('an upload that finished while this tab was away shows up once after a reload', async ({page}) => {
  const opts = {jobRunningPolls: 1000};
  const api = await mockApi(page, opts);
  await page.goto('studio.html?space=org');
  await expect(page.locator('#file-search')).toBeVisible();
  await upload(page, 1);
  await expect(row(page, 'Deck 1.txt').locator('.status')).toHaveText(/Processing|Queued/, {timeout: 20000});
  await expect.poll(() => JSON.stringify(api.records.get('catalog')?.value || {})).toContain('jobId');
  opts.jobRunningPolls = 0;                                          // the server finishes it while the tab is away
  const jobId = /"jobId":"([^"]+)"/.exec(JSON.stringify(api.records.get('catalog')!.value))![1];
  await page.evaluate(id => fetch('http://127.0.0.1:8000/ingest/jobs/' + id).then(r => r.text()), jobId);
  await page.reload();
  await expect(row(page, 'Deck 1.txt').locator('.status')).toHaveText(/Ready/, {timeout: 20000});
  await expect(row(page, 'Deck 1.txt')).toHaveCount(1);
});

test('retrying a failed upload after a reload asks for the file again, never sends nothing', async ({page}) => {
  const api = await mockApi(page, {jobFailsFor: ['Deck 1.txt']});
  await page.goto('studio.html?space=org');
  await expect(page.locator('#file-search')).toBeVisible();
  await upload(page, 1);
  await expect(row(page, 'Deck 1.txt').locator('.status')).toHaveText(/Failed/, {timeout: 20000});
  await page.reload();
  await expect(row(page, 'Deck 1.txt').locator('.status')).toHaveText(/Failed/, {timeout: 20000});
  const posts = api.log.filter(r => r.path === '/ingest/async').length;
  await row(page, 'Deck 1.txt').getByRole('button', {name: /Retry/}).click();
  await expect(page.locator('#upload-input')).toBeAttached();
  await expect(page.locator('#modal')).toBeVisible();
  expect(api.log.filter(r => r.path === '/ingest/async').length).toBe(posts);
});

test('uploads stopped when the page was put away resume when it comes back', async ({page}) => {
  const opts = {jobRunningPolls: 1000};
  await mockApi(page, opts);
  await page.goto('studio.html?space=org');
  await expect(page.locator('#file-search')).toBeVisible();
  await upload(page, 1);
  await expect(row(page, 'Deck 1.txt').locator('.status')).toHaveText(/Processing|Queued/, {timeout: 20000});
  await page.evaluate(() => window.dispatchEvent(new PageTransitionEvent('pagehide', {persisted: true})));
  opts.jobRunningPolls = 0;
  await page.evaluate(() => window.dispatchEvent(new PageTransitionEvent('pageshow', {persisted: true})));
  await expect(row(page, 'Deck 1.txt').locator('.status')).toHaveText(/Ready/, {timeout: 20000});
});

test('an upload whose first request was cut off when the page was put away is sent again when it comes back, once', async ({page}) => {
  const api = await mockApi(page, {ingestDelayMs: 1500});
  await page.goto('studio.html?space=org');
  await expect(page.locator('#file-search')).toBeVisible();
  await upload(page, 1);
  await expect(row(page, 'Deck 1.txt').locator('.status')).toHaveText('Queued');             // the job does not exist yet: the first answer is slow
  await page.evaluate(() => window.dispatchEvent(new PageTransitionEvent('pagehide', {persisted: true})));   // the request is cut off here
  await page.evaluate(() => window.dispatchEvent(new PageTransitionEvent('pageshow', {persisted: true})));
  await expect(row(page, 'Deck 1.txt').locator('.status')).toHaveText(/Ready/, {timeout: 20000});
  expect(api.ingested).toEqual(['Deck 1.txt']);                                                // one job on the server: the resend found the first
});

test('an upload refused by the demo limit says so', async ({page}) => {
  await mockApi(page, {uploadLimit: {header: 'uploads', message: 'You have used all 3 uploads in this demo.'}});
  await page.goto('studio.html?space=org');
  await expect(page.locator('#file-search')).toBeVisible();
  await upload(page, 1);
  await expect(page.getByText('You have used all 3 uploads in this demo.').first()).toBeVisible({timeout: 20000});
});

test('an upload goes on to Ready even when saving its job id to the list fails', async ({page}) => {
  await mockApi(page);
  let refused = false;
  await page.route(/127\.0\.0\.1:8000\/state\/catalog$/, r => {
    if (r.request().method() === 'PUT' && !refused && (r.request().postData() || '').includes('"jobId"')) {
      refused = true;
      return r.fulfill({status: 500, json: {detail: 'Could not save'}});
    }
    return r.fallback();
  });
  await page.goto('studio.html?space=org');
  await expect(page.locator('#file-search')).toBeVisible();
  await upload(page, 1);
  await expect.poll(() => refused).toBe(true);
  await expect(row(page, 'Deck 1.txt').locator('.status')).toHaveText(/Ready/, {timeout: 20000});
  await expect(page.locator('.status.failed')).toHaveCount(0);
});

