import {test, expect} from '@playwright/test';
import {mockApi, signedIn} from './mock-api';

test.beforeEach(async ({page}) => { await signedIn(page); });

const files = (n: number) => Array.from({length: n}, (_, i) => ({name: `Deck ${i + 1}.txt`, mimeType: 'text/plain', buffer: Buffer.from(('Source text ' + i + '. ').repeat(40))}));
async function upload(page: any, count: number) {
  await page.locator('[data-upload]').first().click();
  await page.locator('#upload-input').setInputFiles(files(count));
}
const row = (page: any, name: string) => page.locator('[data-file-id]', {hasText: name});

test('uploads sent while the server sleeps wait for it, then each uploads once', async ({page}) => {
  const api = await mockApi(page);
  await page.goto('studio.html?space=org');
  await expect(page.locator('#file-search')).toBeVisible();
  // The server goes to sleep: until it is back, every request gets the
  // platform's 503 — health checks and uploads alike.
  let healthy = false;
  await page.route(/127\.0\.0\.1:8000\/(health|ingest\/async)/, r => healthy ? r.fallback() : r.fulfill({status: 503, json: {detail: 'Service unavailable'}}));
  await upload(page, 3);
  await expect(row(page, 'Deck 1.txt')).toContainText('Waiting for the server to wake up', {timeout: 10000});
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
