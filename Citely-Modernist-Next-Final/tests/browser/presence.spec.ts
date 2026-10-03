import {test, expect, Page} from '@playwright/test';
import {mockApi, signedIn} from './mock-api';

const MIN = 60_000;
const healthCalls = (api: any) => api.log.filter((r: any) => r.path === '/health').length;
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
  let start = healthCalls(api);
  for (let i = 0; i < 3; i++) { await nudge(page); await pass(page, 10); }
  const during = healthCalls(api) - start;
  expect(during).toBeGreaterThanOrEqual(9);                   // every ~3 minutes, never a 5-minute gap
  // Walk away for an hour: checks stop about 20 minutes after the last input.
  start = healthCalls(api);
  await pass(page, 60);
  expect(healthCalls(api) - start).toBeLessThanOrEqual(7);
  const settled = healthCalls(api);
  await pass(page, 30);
  expect(healthCalls(api)).toBe(settled);                     // asleep: nothing more
  // Coming back checks at once.
  await nudge(page);
  await expect.poll(() => healthCalls(api)).toBeGreaterThan(settled);
});

test('a hidden workspace tab sends nothing, however long it stays open', async ({page}) => {
  await signedIn(page);
  await page.clock.install();
  const api = await mockApi(page);
  await page.goto('studio.html?space=org');
  await expect(page.locator('#file-search')).toBeVisible();
  await setVisible(page, false);
  const start = healthCalls(api);
  await pass(page, 120);
  expect(healthCalls(api)).toBe(start);
  await setVisible(page, true);
  await expect.poll(() => healthCalls(api)).toBeGreaterThan(start);
});

test('a signed-out visit to the homepage wakes nothing until a person does something', async ({page}) => {
  await page.clock.install();
  const api = await mockApi(page);
  await page.goto('');
  await pass(page, 5);
  expect(api.log.filter((r: any) => ['/health', '/ready', '/warmup'].includes(r.path))).toEqual([]);
  await nudge(page);
  await expect.poll(() => healthCalls(api)).toBeGreaterThan(0);
});
