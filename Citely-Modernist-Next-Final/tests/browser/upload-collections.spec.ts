import {test, expect, Page} from '@playwright/test';
import {mockApi, signedIn} from './mock-api';
import {orgApi, studyGroup} from './org-mock';

// A file uploaded while a collection is open names that collection in the upload itself (2026-12-11): the server adds the document
// in the step that makes it ready, so the page no longer makes a second call afterwards (closing the tab could skip it).
async function inOpenCollection(page: Page) {
  await signedIn(page); await mockApi(page, {me: {name: 'Test Person'} as any});
  const api = await orgApi(page, {orgs: [studyGroup('owner')]});
  await page.goto('studio.html?space=org&org=org-sg');
  await expect(page.locator('[data-file-id="od1"]')).toBeVisible();
  await page.locator('[data-select="od1"]').check();
  await page.locator('[data-add-collection]').click();
  await page.locator('#collection-name').fill('Exam set');
  await page.getByRole('button', {name: 'Create collection', exact: true}).click();
  await page.locator('[data-view="collections"]').click();
  await page.locator('[data-collection]').filter({hasText: 'Exam set'}).click();
  return api;
}

test('organization: an upload into an open collection carries the collection and makes no follow-up call', async ({page}) => {
  const api = await inOpenCollection(page);
  const posted: string[] = [];
  page.on('request', r => { if (r.url().includes('/ingest/async')) posted.push(r.postData() || ''); });
  await page.locator('[data-org-upload]').first().click();
  await page.locator('input[type=file]').first().setInputFiles({name: 'inset.txt', mimeType: 'text/plain', buffer: Buffer.from('hello')});
  await expect.poll(() => posted.length).toBe(1);
  expect(posted[0]).toMatch(/name="collection_id"\r\n\r\ncol-|name="collection_id"\r\n\r\n[^\r]+/);
  await expect(page.locator('#toast')).toContainText('inset.txt is ready', {timeout: 15000});
  expect(api.calls.filter((c: any) => /\/catalog\/collections\/[^/]+\/documents$/.test(c.path))).toEqual([]);
});

test('organization: a batch of files uploads three at a time, not one after another, and all of them finish', async ({page}) => {
  await signedIn(page); await mockApi(page, {me: {name: 'Test Person'} as any});
  const api = await orgApi(page, {orgs: [studyGroup('owner')], jobRunningPolls: 4});
  await page.goto('studio.html?space=org&org=org-sg');
  await expect(page.locator('[data-file-id="od1"]')).toBeVisible();
  const posted: string[] = [];
  page.on('request', r => { if (r.url().includes('/ingest/async')) posted.push(/filename="([^"]*)"/.exec(r.postData() || '')?.[1] || ''); });
  await page.locator('[data-org-upload]').first().click();
  await page.locator('input[type=file]').first().setInputFiles(['a', 'b', 'c', 'd'].map(n => ({name: `${n}.txt`, mimeType: 'text/plain', buffer: Buffer.from('hello ' + n)})));
  await expect.poll(() => posted.length, {timeout: 3000}).toBe(3);               // three started together
  await page.waitForTimeout(700);
  expect(posted.length).toBe(3);                                                  // the fourth waits for a free place
  await expect.poll(() => posted.length, {timeout: 15000}).toBe(4);
  for (const n of ['a', 'b', 'c', 'd']) await expect(page.locator('#toast, [data-file-id]').filter({hasText: `${n}.txt`}).first()).toBeVisible({timeout: 20000});
  await expect.poll(() => api.orgs[0].docs!.filter((d: any) => /^[a-d]\.txt$/.test(d.filename)).length, {timeout: 20000}).toBe(4);
});
