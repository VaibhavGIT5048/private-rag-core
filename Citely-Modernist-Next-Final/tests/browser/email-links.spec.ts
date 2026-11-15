import {test, expect} from '@playwright/test';
import {mockApi} from './mock-api';

const TOKEN = 'A'.repeat(43);
const STRONG = 'Velvet-Harbor-73x';

test.describe('sign-up by emailed link', () => {
  test('the form asks for an email only, then says to check the inbox', async ({page}) => {
    const api = await mockApi(page);
    await page.goto('signin/?mode=signup');
    await expect(page.locator('#password')).toHaveCount(0);
    await page.locator('#email').fill(' judge@acme-corp.example ');
    await page.getByRole('button', {name: /Send me a link/}).click();
    await expect(page.getByRole('heading', {name: 'Check your inbox.'})).toBeVisible();
    await expect(page.getByText('judge@acme-corp.example')).toBeVisible();
    expect(page).not.toHaveURL(/verify-email/);
    const body = api.log.find((r: any) => r.path === '/auth/signup')!.body;
    expect(Object.keys(body).sort()).toEqual(['email']);                       // no password, no tab handle
    expect(body.email).toBe('judge@acme-corp.example');
    await page.getByRole('button', {name: 'Use a different address'}).click();
    await expect(page.locator('#email')).toBeVisible();
  });

  test('pressing the button repeatedly sends one request', async ({page}) => {
    const api = await mockApi(page);
    await page.goto('signin/?mode=signup');
    await page.locator('#email').fill('judge@acme-corp.example');
    await page.evaluate(() => { const f = document.querySelector('form')!; for (let i = 0; i < 4; i++) f.requestSubmit(); });
    await expect(page.getByRole('heading', {name: 'Check your inbox.'})).toBeVisible();
    expect(api.log.filter((r: any) => r.path === '/auth/signup')).toHaveLength(1);
  });

  test('the link opens a page that shows the address, removes the token from the URL and signs nobody in', async ({page}) => {
    const api = await mockApi(page);
    await page.goto('complete-signup/#token=' + TOKEN);
    await expect(page.getByRole('heading', {name: 'Choose your password.'})).toBeVisible();
    await expect(page.getByText('new.person@acme-corp.example')).toBeVisible();
    expect(page.url()).not.toContain(TOKEN);
    expect(page.url()).not.toContain('#');
    expect(api.log.find((r: any) => r.path === '/auth/email-link/inspect')!.body).toEqual({token: TOKEN});
    expect(api.log.filter((r: any) => r.path === '/auth/signup/complete')).toHaveLength(0);   // opening it used nothing
    expect(await page.evaluate(() => localStorage.getItem('rag.user'))).toBeNull();            // and signed nobody in
    expect(api.log.filter((r: any) => r.path === '/me')).toEqual([]);                          // the page read no session
  });

  test('choosing a password creates the account and returns to the normal sign-in, signed in nowhere', async ({page}) => {
    const api = await mockApi(page);
    await page.goto('complete-signup/#token=' + TOKEN);
    const create = page.getByRole('button', {name: 'Create account'});
    await page.locator('#password').fill('password');
    await expect(create).toBeDisabled();
    await page.locator('#password').fill(STRONG);
    await page.locator('#confirm-password').fill(STRONG + 'x');
    await create.click();
    await expect(page.getByRole('alert').filter({hasText: 'do not match'}).or(page.locator('.auth-result'))).toContainText('Passwords do not match.');
    await page.locator('#confirm-password').fill(STRONG);
    await create.click();
    await expect(page.getByRole('heading', {name: 'Account created.'})).toBeVisible();
    await expect(page.getByText('new.person@acme-corp.example')).toBeVisible();
    expect(api.log.find((r: any) => r.path === '/auth/signup/complete')!.body).toEqual({token: TOKEN, password: STRONG});
    expect(api.log.filter((r: any) => r.path === '/auth/signup/complete')).toHaveLength(1);
    expect(await page.evaluate(() => localStorage.getItem('rag.user'))).toBeNull();            // no session was made
    await page.getByRole('link', {name: 'Sign in'}).click();
    await expect(page).toHaveURL(/\/signin\/?$/);
    await expect(page.locator('#password')).toBeVisible();                                      // the normal sign-in
  });

  test('a link that is wrong, used, expired or missing says so and offers a new one', async ({page}) => {
    const api = await mockApi(page);
    for (const url of ['complete-signup/#token=bad' + 'x'.repeat(40), 'complete-signup/', 'complete-signup/?token=' + TOKEN]) {
      await page.goto(url);
      await expect(page.getByRole('heading', {name: 'This link is invalid or has expired.'})).toBeVisible();
      await expect(page.getByRole('link', {name: 'Ask for a new link'})).toHaveAttribute('href', /mode=signup/);
      await expect(page.locator('#password')).toHaveCount(0);
    }
    expect(api.log.filter((r: any) => r.body?.token === TOKEN)).toEqual([]);              // a token in the query is never used
  });

  test('a refused password keeps the page and the link', async ({page}) => {
    await mockApi(page);
    await page.route(/127\.0\.0\.1:8000\/auth\/signup\/complete/, r => r.fulfill({status: 400, json: {detail: 'That password is too common.'}}));
    await page.goto('complete-signup/#token=' + TOKEN);
    await page.locator('#password').fill(STRONG);
    await page.locator('#confirm-password').fill(STRONG);
    await page.getByRole('button', {name: 'Create account'}).click();
    await expect(page.locator('.auth-result')).toContainText('That password is too common.');
    await expect(page.locator('#password')).toBeVisible();
  });

  test('the page works on another device or browser: it needs nothing from the one that asked', async ({browser}) => {
    const context = await browser.newContext();                   // a browser that never saw the sign-up form
    const page = await context.newPage();
    await mockApi(page);
    await page.goto('complete-signup/#token=' + TOKEN);
    await expect(page.getByRole('heading', {name: 'Choose your password.'})).toBeVisible();
    await context.close();
  });
});

test.describe('a stale session left in this browser', () => {
  let api: any;
  test.beforeEach(async ({page}) => {
    api = await mockApi(page);
    await page.route(/127\.0\.0\.1:8000\/me$/, r => r.fulfill({status: 401, json: {detail: 'Session has been signed out'}}));
    await page.addInitScript(() => localStorage.setItem('rag.user', JSON.stringify({id: 'old', email: 'old@example.org', acceptedPrivacyVersion: '1.4'})));
  });

  test('does not send the sign-up page away, and the link still finishes', async ({page}) => {
    await page.goto('complete-signup/#token=' + TOKEN);
    await expect(page.getByRole('heading', {name: 'Choose your password.'})).toBeVisible();
    await page.waitForTimeout(1200);                                              // long enough for any session check to fail
    await expect(page.getByRole('heading', {name: 'Choose your password.'})).toBeVisible();
    await page.locator('#password').fill(STRONG);
    await page.locator('#confirm-password').fill(STRONG);
    await page.getByRole('button', {name: 'Create account'}).click();
    await expect(page.getByRole('heading', {name: 'Account created.'})).toBeVisible();
    expect(api.log.filter((r: any) => r.path === '/auth/signup/complete')).toHaveLength(1);
  });
});
