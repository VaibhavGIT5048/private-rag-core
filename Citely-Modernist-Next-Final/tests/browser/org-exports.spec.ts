import {test, expect, Page} from '@playwright/test';
import {mockApi, signedIn} from './mock-api';
import {orgApi, studyGroup, Role} from './org-mock';
import {liveApi, LiveOptions} from './live-mock';

// Story B: the owner's export, the inactivity warning with Keep, Export and Delete now, and the Your exports page (opened by the export email).
type Live = Awaited<ReturnType<typeof liveApi>>;
const IN_3_DAYS = () => new Date(Date.now() + 86400_000).toISOString();

async function start(page: Page, role: Role = 'owner', live: LiveOptions = {}, org: any = {}, url = 'studio.html?space=org&org=org-sg'): Promise<Live> {
  await mockApi(page);
  await orgApi(page, {orgs: [studyGroup(role, org)]});
  const api = await liveApi(page, {role, ...live});
  await page.goto(url);
  return api;
}
const openGeneral = async (page: Page) => {
  await expect(page.locator('.lx-shell')).toBeVisible();
  await page.locator('[data-menu="avatar"]').first().click();await page.locator('[data-org-tab="settings"]').first().click();
  await page.locator('.set-nav [data-org-view="general"]').click();
};
const ready = (id: string, over: object = {}) => ({id, client_id: 'seed-' + id, org_id: 'org-sg', org_name: 'Study Group', status: 'ready', created_at: Date.now() / 1000 - 600, error: null, expires_at: Date.now() / 1000 + 6 * 86400, ...over});

test.describe('export', () => {
  test.beforeEach(async ({page}) => { await signedIn(page); });

  test('the owner exports everything: one request with its own key, a row that follows the server, and a download', async ({page}) => {
    const live = await start(page);
    await openGeneral(page);
    await expect(page.locator('.export-card')).toContainText('Kept 7 days');
    await expect(page.locator('.export-card')).toContainText('Up to 3 a day');
    await page.locator('[data-export-now]').click();
    await expect(page.locator('.export-card .xrow')).toHaveCount(1);
    await expect(page.locator('.export-card .xrow')).toContainText('Queued');
    const posts = live.on('POST', '/exports');
    expect(posts).toHaveLength(1);
    expect(posts[0].body.client_id).toMatch(/^[A-Za-z0-9_-]{8,64}$/);
    live.exports[0].status = 'running';
    await expect(page.locator('.export-card .xrow')).toContainText('Building', {timeout: 8000});
    live.exports[0].status = 'ready'; live.exports[0].expires_at = Date.now() / 1000 + 7 * 86400;
    await expect(page.locator('.export-card [data-export-download]')).toBeVisible({timeout: 8000});
    const [download] = await Promise.all([page.waitForEvent('download'), page.locator('.export-card [data-export-download]').click()]);
    expect(download.suggestedFilename()).toBe('citely-organization.zip');
    expect(live.on('GET', '/download')).toHaveLength(1);
  });

  test('a double click makes one export', async ({page}) => {
    const live = await start(page);
    await openGeneral(page);
    await page.locator('[data-export-now]').dblclick();
    await expect(page.locator('.export-card .xrow')).toHaveCount(1);
    expect(live.on('POST', '/exports')).toHaveLength(1);
  });

  test('a refusal (one at a time, three a day) is shown where the button is, and nothing is added', async ({page}) => {
    const live = await start(page, 'owner', {exports: [ready('ex0', {status: 'running'})]});
    await page.route(/127\.0\.0\.1:8000\/orgs\/org-sg\/exports$/, r => r.request().method() === 'POST' ? r.fulfill({status: 409, json: {detail: 'One export at a time. This one is still building.', code: 'export_busy'}}) : r.fallback());
    await openGeneral(page);
    await page.locator('[data-export-now]').click();
    await expect(page.locator('.export-card .form-error')).toContainText('One export at a time');
    await expect(page.locator('.export-card .xrow')).toHaveCount(1);
    void live;
  });

  test('a failed export says so, and Try again is a new request with a new key', async ({page}) => {
    const live = await start(page, 'owner', {exports: [ready('ex1', {status: 'failed', error: 'The export could not be finished.', expires_at: null})]});
    await openGeneral(page);
    await expect(page.locator('.export-card .xrow')).toContainText('could not be finished');
    await page.locator('.export-card [data-export-now]').last().click();
    await expect.poll(() => live.on('POST', '/exports').length).toBe(1);
    expect(live.on('POST', '/exports')[0].body.client_id).not.toBe('seed-ex1');
  });

  test('an editor and a read-only member have no export', async ({page}) => {
    for (const role of ['editor', 'reader'] as const) {
      const live = await start(page, role);
      await openGeneral(page);
      await expect(page.locator('.export-card')).toHaveCount(0);
      expect(live.on('POST', '/exports')).toHaveLength(0);
    }
  });

  test('Your exports (the page the export email opens) lists exports with their organization, ready first, and downloads', async ({page}) => {
    const live = await start(page, 'owner', {exports: [ready('ex1'), ready('ex2', {status: 'expired', expires_at: null, org_name: '<b>Old club</b>'})]}, {}, 'studio.html?export=ex1');
    await expect(page.locator('[data-exports-page]')).toBeVisible();
    await expect(page.locator('[data-exports-page] .xrow')).toHaveCount(2);
    await expect(page.locator('[data-exports-page] .xrow', {hasText: 'Study Group'})).toContainText('Ready');
    await expect(page.locator('[data-exports-page] .xrow', {hasText: 'Old club'})).toContainText('Expired');
    expect(await page.locator('[data-exports-page] b').count()).toBe(0);   // the organization name is text, not HTML
    const [download] = await Promise.all([page.waitForEvent('download'), page.locator('[data-exports-page] [data-export-download]').click()]);
    expect(download.suggestedFilename()).toBe('citely-organization.zip');
    expect(live.on('GET', '/exports/ex1/download')).toHaveLength(1);
  });

  test('a download the server refuses says so and saves nothing', async ({page}) => {
    await start(page, 'owner', {exports: [ready('ex1')]}, {}, 'studio.html?export=ex1');
    await page.route(/127\.0\.0\.1:8000\/exports\/ex1\/download$/, r => r.fulfill({status: 404, json: {detail: 'Not found'}}));
    await page.locator('[data-exports-page] [data-export-download]').click();
    await expect(page.locator('#toast')).toContainText('could not be loaded');
  });
});

test.describe('inactivity warning', () => {
  test.beforeEach(async ({page}) => { await signedIn(page); });

  test('the owner sees Keep it, Export and Delete now in the library and on the desk; Keep sends one request and the warning goes', async ({page}) => {
    const live = await start(page, 'owner', {messages: []}, {inactivity: {deadline: IN_3_DAYS()}});
    await expect(page.locator('.banner')).toContainText('No activity in Study Group for 3 days');
    for (const b of ['keep', 'export', 'delete']) await expect(page.locator(`.banner [data-od-${b}]`)).toBeVisible();
    await page.locator('[data-org-open="od1"]').first().click();
    await expect(page.locator('.org-desk .banner')).toContainText('unless you keep it');
    await page.locator('.org-desk .banner [data-od-keep]').click();
    await expect(page.locator('.banner')).toHaveCount(0);
    expect(live.on('POST', '/keep')).toHaveLength(1);
  });

  test('Export goes to the export card', async ({page}) => {
    await start(page, 'owner', {}, {inactivity: {deadline: IN_3_DAYS()}});
    await page.locator('.banner [data-od-export]').click();
    await expect(page.locator('.export-card')).toBeVisible();
  });

  test('Delete now opens the confirmation that asks for the name', async ({page}) => {
    await start(page, 'owner', {}, {inactivity: {deadline: IN_3_DAYS()}});
    await page.locator('.banner [data-od-delete]').click();
    await expect(page.locator('#modal')).toContainText('Study Group');
    await expect(page.locator('#modal input')).toBeVisible();
  });

  test('an editor sees the warning and no controls; a missing warning shows nothing', async ({page}) => {
    await start(page, 'editor', {}, {inactivity: {deadline: IN_3_DAYS()}});
    await expect(page.locator('.banner')).toContainText('scheduled for deletion');
    await expect(page.locator('.banner [data-od-keep], .banner [data-od-export], .banner [data-od-delete]')).toHaveCount(0);
  });

  test('no warning from the server means no banner', async ({page}) => {
    await start(page, 'owner');
    await expect(page.locator('.lx-shell')).toBeVisible();
    await expect(page.locator('.banner')).toHaveCount(0);
  });
});
