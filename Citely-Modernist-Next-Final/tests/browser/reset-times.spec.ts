import {test, expect, Page} from '@playwright/test';
import {mockApi, signedIn} from './mock-api';

// 2026-12-01, owner's decisions: a reset is shown in the reader's own time zone with the exact time left, and the time left counts
// down while the page is open. The five hours start at the first question, so before one there is no reset time to show.
// The reader here is in New York; the clock is fixed at 11:00 there (16:00 UTC), so every expected phrase is exact.
test.use({timezoneId: 'America/New_York', locale: 'en-US'});
const NOW = Date.parse('2026-12-01T16:00:00Z');
const at = (minutes: number) => new Date(NOW + minutes * 60_000).toISOString();
const allowance = (questions: any) => ({
  workspace: {id: 'w-personal', name: 'Personal', kind: 'personal'}, plan: {id: 'free', name: 'Free'}, questions,
  documents: {used: 1, limit: 10}, pages: {used: 3, limit: 300}, storage: {used_mb: 1, limit_mb: 100},
  questions_per_document: {limit: 10}, members: {limit: 1}, upgrade: {payments: false, interest_form: true},
});
const toBilling = async (page: Page) => { await page.locator('[data-menu="avatar"]').first().click(); await page.locator('[data-view="settings"]').first().click(); await page.locator('[data-settings-tab="Billing"]').click(); };
const row = (page: Page, name: string) => page.locator('.settings-page .allow-row').filter({has: page.locator('.allow-label', {hasText: new RegExp('^' + name + '$')})});
const openDoc = (page: Page) => page.locator('button.lx-name[data-open="doc1"]').click();
const ask = async (page: Page) => { await page.locator('#message-input').fill('One more question'); await page.locator('#message-input').press('Enter'); };

test.beforeEach(async ({page}) => { await page.clock.install({time: NOW}); await signedIn(page); });

test('a reset shows the reader’s own clock time and the exact time left, and counts down', async ({page}) => {
  const five = {used_percent: 85, resets_at: at(134)};                                 // 13:14 in New York, 2 h 14 min away
  await mockApi(page, {allowance: allowance({day: five, five_hour: five, week: {used_percent: 40, resets_at: at(60 * 24 * 3 + 30)}})});
  await page.goto('studio.html?space=org');
  await toBilling(page);
  await expect(row(page, '5-hour limit')).toContainText('resets today at 01:14 PM (in 2 h 14 min)');
  await expect(row(page, 'This week')).toContainText('resets on Friday at 11:30 AM (in 3 days 30 min)');
  await page.clock.runFor(61_000);
  await expect(row(page, '5-hour limit')).toContainText('resets today at 01:14 PM (in 2 h 13 min)');
});

test('a reset after midnight where the reader is says tomorrow', async ({page}) => {
  const five = {used_percent: 85, resets_at: at(14 * 60)};                              // 01:00 tomorrow in New York
  await mockApi(page, {allowance: allowance({day: five, five_hour: five, week: {used_percent: 40, resets_at: at(6000)}})});
  await page.goto('studio.html?space=org');
  await toBilling(page);
  await expect(row(page, '5-hour limit')).toContainText('resets tomorrow at 01:00 AM (in 14 h)');
});

test('before the first question the five hours have not started, so no reset time is shown', async ({page}) => {
  const idle = {used_percent: 0, resets_at: null};
  await mockApi(page, {allowance: allowance({day: idle, five_hour: idle, week: {used_percent: 0, resets_at: at(6000)}})});
  await page.goto('studio.html?space=org');
  await toBilling(page);
  await expect(row(page, '5-hour limit')).toContainText('Your 5 hours start with your next question');
  await expect(row(page, '5-hour limit')).not.toContainText('resets');
});

test('a refusal is told in the reader’s time, not the server’s words, and keeps counting down', async ({page}) => {
  const five = {used_percent: 40, resets_at: at(134)};
  await mockApi(page, {allowance: allowance({day: five, five_hour: five, week: {used_percent: 40, resets_at: at(6000)}}),
    queryRefusal: {body: {detail: "You've reached your 5-hour question limit. It resets in 2 h 14 min.", limit_key: 'credits_per_5_hours',
      retry_after_seconds: 8040, resets_at: at(134), plan: 'free'}}});
  await page.goto('studio.html?space=org');
  await openDoc(page);
  await ask(page);
  await expect(page.locator('#q-why')).toContainText("You've reached your 5-hour question limit. It resets today at 01:14 PM (in 2 h 14 min).");
  await page.clock.runFor(120_000);
  await expect(page.locator('#q-why')).toContainText('It resets today at 01:14 PM (in 2 h 12 min).');
});

test('a pause with its own words gets the reader’s time added the same way', async ({page}) => {
  await mockApi(page, {allowance: allowance({day: {used_percent: 10, resets_at: at(30)}, five_hour: {used_percent: 10, resets_at: at(30)}, week: {used_percent: 10, resets_at: at(6000)}}),
    queryRefusal: {body: {detail: 'Free answers are paused to protect the budget. It resets in 7 h 30 min.', limit_key: 'azure_daily_budget',
      retry_after_seconds: 27000, resets_at: at(450), plan: 'free'}}});
  await page.goto('studio.html?space=org');
  await openDoc(page);
  await ask(page);
  await expect(page.locator('#q-why')).toContainText('Free answers are paused to protect the budget. It resets today at 06:30 PM (in 7 h 30 min).');
});
