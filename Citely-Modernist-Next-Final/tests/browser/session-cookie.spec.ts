import {test, expect} from '@playwright/test';
import {mockApi, signedIn} from './mock-api';

// The session is the API's HttpOnly cookie: no script-readable token anywhere in this browser's storage,
// and no Authorization header on the API calls the pages make (the browser attaches the cookie itself).

const everyStoredValue = (page: any) => page.evaluate(() => [
  ...Object.keys(localStorage).map(k => k + '=' + localStorage.getItem(k)),
  ...Object.keys(sessionStorage).map(k => k + '=' + sessionStorage.getItem(k)),
].join('\n'));

test('signing in stores no token, and API calls carry no Authorization header', async ({page}) => {
  const api = await mockApi(page);
  const violations: string[] = [];
  page.on('console', m => { if (/Content Security Policy/i.test(m.text())) violations.push(m.text()); });
  await page.goto('signin/');
  await page.getByLabel('Email').fill('test@example.com');
  await page.locator('input[type=password]').first().fill('Velvet-Harbor-73x');
  await page.getByRole('button', {name: /Log in/}).click();
  await page.waitForURL(/studio\.html/);
  await expect(page.locator('#file-search')).toBeVisible();
  expect(await page.evaluate(() => localStorage.getItem('rag.jwt'))).toBeNull();
  expect(await everyStoredValue(page)).not.toContain('e30.');        // the mock's token is a JWT-shaped string
  expect(await page.evaluate(() => localStorage.getItem('rag.user'))).toContain('test@example.com');
  expect(api.log.length).toBeGreaterThan(5);
  expect(api.log.filter((r: any) => r.auth)).toEqual([]);
  expect(violations).toEqual([]);
});

test('a token stored by an earlier version is traded once for the cookie and deleted', async ({page}) => {
  const api = await mockApi(page);
  await page.goto('signin/');
  const stored = 'e30.' + Buffer.from(JSON.stringify({exp: 9999999999})).toString('base64') + '.old';
  await page.evaluate(t => {
    localStorage.setItem('rag.jwt', t);
    localStorage.setItem('rag.user', JSON.stringify({id: 'test-owner', email: 'test@example.com', privacyPolicyAccepted: true}));
  }, stored);
  await page.goto('studio.html?space=org');
  await expect(page.locator('#file-search')).toBeVisible();
  const trades = () => api.log.filter((r: any) => r.path === '/auth/session');
  expect(trades()).toHaveLength(1);
  expect(trades()[0]).toMatchObject({method: 'POST', auth: 'Bearer ' + stored});
  expect(await page.evaluate(() => localStorage.getItem('rag.jwt'))).toBeNull();
  await page.reload();
  await expect(page.locator('#file-search')).toBeVisible();
  expect(trades()).toHaveLength(1);                                   // once only
  expect(api.log.filter((r: any) => r.path !== '/auth/session' && r.auth)).toEqual([]);
});

test('signing out asks the API to clear the cookie', async ({page}) => {
  await signedIn(page);
  const api = await mockApi(page);
  await page.goto('404.html');
  await page.getByRole('banner').getByRole('button', {name: 'Sign out'}).click();
  await expect(page).toHaveURL(/signin/);
  expect(api.log.filter((r: any) => r.path === '/auth/logout' && r.method === 'POST')).toHaveLength(1);
  expect(await page.evaluate(() => localStorage.getItem('rag.user'))).toBeNull();
});

test('a failed server logout keeps the local session so the user can retry', async ({page}) => {
  await signedIn(page);
  const server = {logoutStatus: 503};
  const api = await mockApi(page, server);
  await page.goto('404.html');
  await page.getByRole('banner').getByRole('button', {name: 'Sign out'}).click();
  await expect(page.getByRole('alert').filter({hasText: 'Could not end the server session.'})).toBeVisible();
  await expect(page).toHaveURL(/404\.html$/);
  expect(await page.evaluate(() => localStorage.getItem('rag.user'))).toContain('test@example.com');
  server.logoutStatus = 200;
  await page.getByRole('banner').getByRole('button', {name: 'Sign out'}).click();
  await expect(page).toHaveURL(/signin/);
  expect(api.log.filter(r => r.path === '/auth/logout' && r.method === 'POST')).toHaveLength(2);
  expect(await page.evaluate(() => localStorage.getItem('rag.user'))).toBeNull();
});

test('a session the API no longer accepts ends at load', async ({page}) => {
  await mockApi(page);
  await page.goto('signin/');
  await page.evaluate(() => localStorage.setItem('rag.user', JSON.stringify({id: 'test-owner', email: 'test@example.com', privacyPolicyAccepted: true})));
  await page.route(/127\.0\.0\.1:8000\/me$/, route => route.fulfill({status: 401, json: {detail: 'Invalid or expired token'}}));
  await page.goto('studio.html?space=org');
  await page.waitForURL(/signin/);
  expect(await page.evaluate(() => localStorage.getItem('rag.user'))).toBeNull();
});
