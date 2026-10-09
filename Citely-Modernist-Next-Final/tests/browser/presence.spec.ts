import {test, expect, Page} from '@playwright/test';
import {mockApi, signedIn} from './mock-api';

const MIN = 60_000;
// The keep-warm ping: a health read until the server is confirmed awake, then
// the signed-in account's heartbeat (which also tells the admin who is online).
const KEEP_WARM = ['/health', '/me/heartbeat'];
const keepWarmCalls = (api: any) => api.log.filter((r: any) => KEEP_WARM.includes(r.path)).length;
const nudge = (page: Page) => page.mouse.move(200 + Math.random() * 400, 300 + Math.random() * 200);
/** Advance the fake clock a minute at a time, letting requests go out. */
async function pass(page: Page, minutes: number) {
  for (let m = 0; m < minutes; m++) { await page.clock.runFor(MIN); await page.waitForTimeout(20); }
}
const setVisible = (page: Page, visible: boolean) => page.evaluate(v => {
  Object.defineProperty(document, 'visibilityState', {configurable: true, get: () => (v ? 'visible' : 'hidden')});
  document.dispatchEvent(new Event('visibilitychange'));
}, visible);

test('the workspace keeps the server awake while in use, then lets it sleep', async ({page}) => {
  await signedIn(page);
  await page.clock.install();
  const api = await mockApi(page);
  await page.goto('studio.html?space=org');
  await expect(page.locator('#file-search')).toBeVisible();
  // Thirty minutes of light use: a little input every 10 minutes.
  let start = keepWarmCalls(api);
  for (let i = 0; i < 3; i++) { await nudge(page); await pass(page, 10); }
  const during = keepWarmCalls(api) - start;
  expect(during).toBeGreaterThanOrEqual(9);                   // every ~3 minutes, never a 5-minute gap
  // Walk away for an hour: checks stop about 20 minutes after the last input.
  start = keepWarmCalls(api);
  await pass(page, 60);
  expect(keepWarmCalls(api) - start).toBeLessThanOrEqual(7);
  const settled = keepWarmCalls(api);
  await pass(page, 30);
  expect(keepWarmCalls(api)).toBe(settled);                     // asleep: nothing more
  // Coming back checks at once.
  await nudge(page);
  await expect.poll(() => keepWarmCalls(api)).toBeGreaterThan(settled);
});

test('a hidden workspace tab sends nothing, however long it stays open', async ({page}) => {
  await signedIn(page);
  await page.clock.install();
  const api = await mockApi(page);
  await page.goto('studio.html?space=org');
  await expect(page.locator('#file-search')).toBeVisible();
  await setVisible(page, false);
  const start = keepWarmCalls(api);
  await pass(page, 120);
  expect(keepWarmCalls(api)).toBe(start);
  await setVisible(page, true);
  await expect.poll(() => keepWarmCalls(api)).toBeGreaterThan(start);
});

test('public sample interactions never wake the backend', async ({page}) => {
  await page.clock.install();
  const api = await mockApi(page);
  await page.goto('');
  await pass(page, 5);
  expect(api.log.filter((r: any) => ['/health', '/ready', '/warmup', '/me/heartbeat'].includes(r.path))).toEqual([]);
  await nudge(page);
  await pass(page, 30);
  expect(keepWarmCalls(api)).toBe(0);
});
