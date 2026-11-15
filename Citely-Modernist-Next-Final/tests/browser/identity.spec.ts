import {test, expect} from '@playwright/test';
import {isSameDocument, markDocument, mockApi, signedIn} from './mock-api';

// Who is signed in is the server's answer (GET /me), never this browser's stored copy. The copy in
// localStorage is only a cache that /me replaces, and every tab of this browser follows it: a sign-out
// in one tab signs out all of them, and another account signing in reloads them as that account.

const storedUser = (page: any) => page.evaluate(() => JSON.parse(localStorage.getItem('rag.user') || 'null'));

test('the signed-in identity comes from the server, not from this browser\'s copy', async ({page}) => {
  await signedIn(page);                                                  // the copy says test@example.com
  const api = await mockApi(page, {me: {id: 'u-other', email: 'other@example.com'}});
  await page.goto('studio.html?space=org');
  await expect(page.locator('#file-search')).toBeVisible();
  expect(api.log.filter((r: any) => r.path === '/me').length).toBeGreaterThan(0);
  expect(await storedUser(page)).toMatchObject({id: 'u-other', email: 'other@example.com'});
});

test('a policy the server says is not accepted is asked for again, whatever this browser stored', async ({page}) => {
  await signedIn(page);                                                  // the copy says accepted
  await mockApi(page, {me: {acceptedVersion: null}});
  await page.goto('home/');
  await expect(page.getByRole('heading', {name: 'Your privacy, before we begin.'})).toBeVisible();
});

test('signing out in one tab signs out every tab of this browser', async ({context}) => {
  const first = await context.newPage(), second = await context.newPage();
  for (const page of [first, second]) { await signedIn(page); await mockApi(page); await page.goto('404.html'); }
  await expect(first.getByRole('banner').getByRole('button', {name: 'Sign out'})).toBeVisible();
  await second.getByRole('banner').getByRole('button', {name: 'Sign out'}).click();
  await expect(second).toHaveURL(/signin/);
  await expect(first).toHaveURL(/signin/);
});

test('a sign-out in another tab also closes an open workspace', async ({context}) => {
  const workspace = await context.newPage(), other = await context.newPage();
  for (const page of [workspace, other]) { await signedIn(page); await mockApi(page); }
  await workspace.goto('studio.html?space=org');
  await expect(workspace.locator('#file-search')).toBeVisible();
  await other.goto('404.html');
  await other.getByRole('banner').getByRole('button', {name: 'Sign out'}).click();
  await expect(workspace).toHaveURL(/signin/);
});

test('another account signing in elsewhere reloads this tab as that account', async ({context}) => {
  const workspace = await context.newPage(), other = await context.newPage();
  for (const page of [workspace, other]) { await signedIn(page); await mockApi(page); }
  await workspace.goto('studio.html?space=org');
  await expect(workspace.locator('#file-search')).toBeVisible();
  await markDocument(workspace);
  await other.goto('404.html');
  await other.evaluate(() => localStorage.setItem('rag.user', JSON.stringify({id: 'u2', email: 'second@example.com', acceptedPrivacyVersion: '1.4'})));
  await expect.poll(() => isSameDocument(workspace).catch(() => false)).toBe(false);
  await expect(workspace.locator('#file-search')).toBeVisible();
});

test('a declined account can check again, and is let in once approved', async ({page}) => {
  await signedIn(page);
  const api = await mockApi(page, {account: {status: 'declined'}});
  await page.goto('review/');
  await expect(page.getByRole('heading', {name: /wasn.t approved/})).toBeVisible();
  api.account.status = 'approved';
  await page.getByRole('button', {name: 'Check again'}).click();
  await page.waitForURL(/\/(home\/?|studio\.html)/, {waitUntil: 'commit'});
});
