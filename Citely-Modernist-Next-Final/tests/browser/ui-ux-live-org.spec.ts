import {test, expect, Page} from '@playwright/test';
import {mockApi, signedIn} from './mock-api';
import {orgApi, studyGroup, doc} from './org-mock';

// Live without a browser refresh (owner, 2026-12-01): files other people add or delete in the organization library, and what an
// invited person does (accept or decline) on the Team tab. A change is made on the server side of the mock; the page is not touched.
async function org(page: Page, tab: 'library' | 'team' = 'library') {
  await page.clock.install();
  await signedIn(page); await mockApi(page, {me: {name: 'Test Person'} as any});
  const api = await orgApi(page, {orgs: [studyGroup('owner')]});
  await page.goto('studio.html?space=org&org=org-sg');
  await expect(page.locator('[data-file-id="od1"]')).toBeVisible();
  if (tab === 'team') { await page.locator('[data-org-tab="team"]').click(); await expect(page.locator('.mem-card[data-invitation="inv-sam"]')).toBeVisible(); }
  return api;
}
const newFile = () => doc('od9', 'Added by Priya.pdf', {id: 'u-priya', email: 'priya.shah@example.com', name: 'Priya Shah'}, {ingested_at: new Date().toISOString()});

test('a file another member adds appears in the library, and one they delete leaves', async ({page}) => {
  const api = await org(page);
  api.orgs[0].docs!.unshift(newFile());
  await page.clock.fastForward(11_000);
  await expect(page.locator('[data-file-id="od9"]')).toContainText('Added by Priya.pdf');
  api.orgs[0].docs = api.orgs[0].docs!.filter(d => d.id !== 'od2');
  await page.clock.fastForward(11_000);
  await expect(page.locator('[data-file-id="od2"]')).toHaveCount(0);
  await expect(page.locator('[data-file-id="od9"]')).toBeVisible();
});

test('coming back to the window reads the library at once', async ({page}) => {
  const api = await org(page);
  api.orgs[0].docs!.unshift(newFile());
  await page.evaluate(() => window.dispatchEvent(new Event('focus')));
  await expect(page.locator('[data-file-id="od9"]')).toBeVisible();
});

test('a live read keeps what the person is doing: the search, its cursor and the ticked files', async ({page}) => {
  const api = await org(page);
  await page.locator('#file-search').fill('Chapter');
  api.orgs[0].docs!.unshift(doc('od8', 'Chapter 5.pdf', {id: 'u-priya', email: 'priya.shah@example.com', name: 'Priya Shah'}));
  await page.clock.fastForward(11_000);
  await expect(page.locator('[data-file-id="od8"]')).toBeVisible();
  await expect(page.locator('#file-search')).toBeFocused();
  await expect(page.locator('#file-search')).toHaveValue('Chapter');
});

test('a live read that fails keeps the library on screen', async ({page}) => {
  await org(page);
  await page.route(/\/orgs\/org-sg\/library$/, r => r.fulfill({status: 503, json: {detail: 'Try again'}}));
  await page.clock.fastForward(11_000);
  await page.clock.runFor(60_000);
  await page.locator('#file-search').fill('Chapter');                                  // any later redraw
  await expect(page.locator('[data-file-id="od1"]')).toBeVisible();
  await expect(page.locator('.org-failed')).toHaveCount(0);
});

test('Team: an accepted invitation becomes a member card without a refresh', async ({page}) => {
  const api = await org(page, 'team');
  api.orgs[0].invitations = [];
  api.orgs[0].members.push({id: 'u-sam', email: 'sam@example.com', name: 'Sam Lee', role: 'editor', joined_at: new Date().toISOString()});
  await page.clock.fastForward(11_000);
  await expect(page.locator('.mem-card[data-member="u-sam"]')).toContainText('Sam Lee');
  await expect(page.locator('.mem-card[data-invitation="inv-sam"]')).toHaveCount(0);
});

test('Team: a declined invitation leaves, and its place is free again, without a refresh', async ({page}) => {
  const api = await org(page, 'team');
  await expect(page.locator('.team-left')).toHaveText('2 of 6 places left');
  api.orgs[0].invitations = [];
  await page.clock.fastForward(11_000);
  await expect(page.locator('.mem-card[data-invitation="inv-sam"]')).toHaveCount(0);
  await expect(page.locator('.team-left')).toHaveText('3 of 6 places left');
  await expect(page.locator('.mem-card[data-member]')).toHaveCount(3);
});

// The server scales to zero: live reads happen only while someone is here (visible tab, input in the last 10 minutes).
for (const [tab, read] of [['library', /\/library$/], ['team', /\/members$/]] as const) {
  test(`${tab}: a forgotten or hidden tab stops reading, and reads again when someone returns`, async ({page}) => {
    const api = await org(page, tab);
    let reads = 0;
    page.on('request', r => { if (/127\.0\.0\.1:8000/.test(r.url()) && (read.test(new URL(r.url()).pathname) || /\/me\/workspaces$/.test(new URL(r.url()).pathname))) reads++; });
    const pass = async (minutes: number) => { for (let i = 0; i < minutes * 6; i++) { await page.clock.runFor(10_000); await page.waitForTimeout(5); } };
    await pass(11);                                                                     // past the 10 idle minutes
    const asleep = reads;
    await pass(10);
    expect(reads).toBe(asleep);
    await page.mouse.move(300, 300);
    await expect.poll(() => reads).toBeGreaterThan(asleep);
    await page.evaluate(() => { Object.defineProperty(document, 'visibilityState', {configurable: true, get: () => 'hidden'}); document.dispatchEvent(new Event('visibilitychange')); });
    await page.waitForTimeout(300);
    const hidden = reads;
    await pass(5);
    expect(reads).toBe(hidden);
    void api;
  });
}

test('a file another member is still uploading shows as Reading with their name, then turns Ready within seconds', async ({page}) => {
  const api = await org(page);
  api.orgs[0].uploading = [{id: 'job-9', filename: 'Added by Priya.pdf', status: 'running', started_at: new Date().toISOString(),
    uploaded_by: {id: 'u-priya', email: 'priya.shah@example.com', name: 'Priya Shah'}}];
  await page.clock.fastForward(11_000);
  const row = page.locator('[data-file-id="upload-job-9"]');
  await expect(row).toContainText('Added by Priya.pdf');
  await expect(row).toContainText('Reading');
  await expect(row).toContainText('Being added by Priya Shah');
  const note = await row.locator('.st small').boundingBox(), label = await row.locator('.st').boundingBox();
  expect(note!.width).toBeGreaterThan(100);   // the whole status column, not a 34px sliver                                // the note sits under the word Reading, not squeezed beside it
  expect(note!.y).toBeGreaterThanOrEqual(label!.y + 10);
  await expect(row.locator('[data-org-open]')).toBeDisabled();            // not ready: it cannot be opened or selected yet
  await expect(row.locator('[data-select]')).toBeDisabled();
  api.orgs[0].uploading = [];
  api.orgs[0].docs!.unshift(newFile());
  await page.clock.fastForward(3_500);                                     // read again every 3 seconds while something uploads
  await expect(page.locator('[data-file-id="upload-job-9"]')).toHaveCount(0);
  await expect(page.locator('[data-file-id="od9"]')).toContainText('Added by Priya.pdf');
});

test('with nothing uploading the library is read on the 10-second clock, not every 3 seconds', async ({page}) => {
  const api = await org(page);
  const reads = () => api.calls.filter((c: any) => c.method === 'GET' && c.path === '/orgs/org-sg/library').length;
  const before = reads();
  await page.clock.fastForward(3_500);
  await page.clock.fastForward(3_500);
  expect(reads()).toBe(before);
  await page.clock.fastForward(4_000);
  await expect.poll(reads).toBe(before + 1);
});

test('the 3-second read while another member uploads follows the same idle rule as every live read: it stops after 10 minutes without input and returns with the next input', async ({page}) => {
  const api = await org(page);
  api.orgs[0].uploading = [{id: 'job-9', filename: 'Stuck job.pdf', status: 'running', started_at: new Date().toISOString(),
    uploaded_by: {id: 'u-priya', email: null, name: 'Priya Shah'}}];
  const reads = () => api.calls.filter((c: any) => c.method === 'GET' && c.path === '/orgs/org-sg/library').length;
  const step = async (ms: number, times = 1) => { for (let i = 0; i < times; i++) { await page.clock.fastForward(ms); await page.waitForTimeout(60); } };
  await step(11_000);
  await expect(page.locator('[data-file-id="upload-job-9"]')).toBeVisible();
  const busy = reads();
  await step(3_100, 6);
  expect(reads() - busy).toBeGreaterThanOrEqual(5);                            // someone is here: about one read every 3 seconds
  await step(10 * 60_000 + 5_000);                                             // nobody touches the page for over 10 minutes
  const stopped = reads();
  await step(3_100, 6);
  expect(reads()).toBe(stopped);                                               // a job that never ends no longer keeps an idle tab reading
  await page.mouse.move(40, 40); await page.mouse.down(); await page.mouse.up();   // someone is back
  await step(3_100, 3);
  expect(reads()).toBeGreaterThan(stopped);
});
