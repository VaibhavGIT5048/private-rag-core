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
  const stored = 'e30.' + Buffer.from(JSON.stringify({exp: 9999999999})).toString('base64') + '.old';
  // Stored before the workspace loads and only for it: a page loaded earlier (the sign-in page) could still be starting
  // up on a slow machine and trade the token itself, which the test would then count as a second trade.
  await page.addInitScript(t => {
    if (!location.pathname.includes('studio')) return;
    if (!localStorage.getItem('rag.user')) localStorage.setItem('rag.jwt', t);
    localStorage.setItem('rag.user', JSON.stringify({id: 'test-owner', email: 'test@example.com', acceptedPrivacyVersion: '1.4'}));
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

test('a stored token is traded once even when the answer is slow', async ({page}) => {
  const api = await mockApi(page);
  await page.route(/\/auth\/session$/, async route => { await new Promise(r => setTimeout(r, 700)); await route.fallback(); });   // the answer is slow: the callers overlap
  const stored = 'e30.' + Buffer.from(JSON.stringify({exp: 9999999999})).toString('base64') + '.old';
  // Stored before the workspace loads and only for it: a page loaded earlier (the sign-in page) could still be starting
  // up on a slow machine and trade the token itself, which the test would then count as a second trade.
  await page.addInitScript(t => {
    if (!location.pathname.includes('studio')) return;
    if (!localStorage.getItem('rag.user')) localStorage.setItem('rag.jwt', t);
    localStorage.setItem('rag.user', JSON.stringify({id: 'test-owner', email: 'test@example.com', acceptedPrivacyVersion: '1.4'}));
  }, stored);
  await page.goto('studio.html?space=org');
  await expect(page.locator('#file-search')).toBeVisible();
  await expect.poll(() => page.evaluate(() => localStorage.getItem('rag.jwt'))).toBeNull();
  expect(api.log.filter((r: any) => r.path === '/auth/session')).toHaveLength(1);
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

test('signing out ends this browser\'s session even when the server refuses the logout', async ({page}) => {
  await signedIn(page);
  await page.route(/127\.0\.0\.1:8000\/auth\/logout$/, route => route.fulfill({status: 403, json: {detail: 'This account is suspended.'}}));
  await page.goto('404.html');
  await page.evaluate(() => localStorage.setItem('citely.trusted-browsers.v1', JSON.stringify([{token: 'legacy-device-token'}])));
  await page.getByRole('banner').getByRole('button', {name: 'Sign out'}).click();
  await expect(page).toHaveURL(/signin/);
  expect(await page.evaluate(() => localStorage.getItem('rag.user'))).toBeNull();
  expect(await page.evaluate(() => localStorage.getItem('citely.trusted-browsers.v1'))).toBeNull();   // the old script-readable device token goes too
});

test('a session the API no longer accepts ends at load', async ({page}) => {
  await mockApi(page);
  await page.goto('signin/');
  await page.evaluate(() => localStorage.setItem('rag.user', JSON.stringify({id: 'test-owner', email: 'test@example.com', acceptedPrivacyVersion: '1.4'})));
  await page.route(/127\.0\.0\.1:8000\/me$/, route => route.fulfill({status: 401, json: {detail: 'Invalid or expired token'}}));
  await page.goto('studio.html?space=org');
  await page.waitForURL(/signin/);
  expect(await page.evaluate(() => localStorage.getItem('rag.user'))).toBeNull();
});
