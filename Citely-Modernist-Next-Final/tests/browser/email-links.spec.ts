import {test, expect, Page} from '@playwright/test';
import {mockApi} from './mock-api';

const TOKEN = 'A'.repeat(43);
const STRONG = 'Velvet-Harbor-73x';

test.describe('sign-up by email link', () => {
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

  test('the link opens a page that shows the address, removes the token from the URL and sets the password', async ({page}) => {
    const api = await mockApi(page);
    await page.goto('complete-signup/#token=' + TOKEN);
    await expect(page.getByRole('heading', {name: 'Choose your password.'})).toBeVisible();
    await expect(page.getByText('new.person@acme-corp.example')).toBeVisible();
    expect(page.url()).not.toContain(TOKEN);
    expect(page.url()).not.toContain('#');
    expect(api.log.filter((r: any) => r.path === '/auth/email-link/inspect')).toHaveLength(1);
    expect(api.log.find((r: any) => r.path === '/auth/email-link/inspect')!.body).toEqual({token: TOKEN});
    expect(api.log.filter((r: any) => r.path === '/auth/signup/complete')).toHaveLength(0);   // opening it used nothing
    const create = page.getByRole('button', {name: 'Create account'});
    await page.locator('#password').fill('password');
    await expect(create).toBeDisabled();
    await page.locator('#password').fill(STRONG);
    await page.locator('#confirm-password').fill(STRONG);
    await create.click();
    await expect(page).not.toHaveURL(/complete-signup/);
    expect(api.log.find((r: any) => r.path === '/auth/signup/complete')!.body).toEqual({token: TOKEN, password: STRONG});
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
});

test.describe('password sign-in confirmed by an email link', () => {
  const signIn = async (page: Page) => {
    await page.goto('signin/');
    await page.locator('#email').fill('test@example.com');
    await page.locator('#password').fill(STRONG);
    await page.getByRole('button', {name: /Log in/}).click();
  };

  test('after the password the page says to open the link, with a resend that waits', async ({page}) => {
    const api = await mockApi(page, {account: {linkRequired: true}});
    await signIn(page);
    await expect(page.getByRole('heading', {name: 'Check your inbox.'})).toBeVisible();
    await expect(page.getByText('sign-in link')).toBeVisible();
    await expect(page.getByText('t••••@example.com')).toBeVisible();
    await expect(page.locator('#login-code')).toHaveCount(0);                    // no code to type
    await expect(page.getByRole('button', {name: /Resend in/})).toBeDisabled();
    expect(api.log.filter((r: any) => r.path === '/auth/login')).toHaveLength(1);
    await page.getByRole('button', {name: 'Use a different account'}).click();
    await expect(page.locator('#email')).toBeVisible();
  });

  test('opening the link in another tab of this browser signs this tab in too', async ({context}) => {
    const first = await context.newPage();
    await mockApi(first, {account: {linkRequired: true}});
    await signIn(first);
    await expect(first.getByRole('heading', {name: 'Check your inbox.'})).toBeVisible();
    const second = await context.newPage();
    await mockApi(second, {account: {linkRequired: true}});
    await second.goto('confirm-signin/#token=signin' + 'x'.repeat(40));
    await second.getByRole('button', {name: 'Sign in'}).click();
    await expect(second).not.toHaveURL(/confirm-signin/);
    await expect(first).not.toHaveURL(/\/signin\/?$/);
  });

  test('the link page shows who is signing in, never trusts the browser unless asked, and signs in', async ({page}) => {
    const api = await mockApi(page);
    await page.goto('confirm-signin/#token=signin' + 'x'.repeat(40));
    await expect(page.getByRole('heading', {name: 'Confirm your sign-in.'})).toBeVisible();
    await expect(page.getByText('t••••@acme-corp.example')).toBeVisible();
    expect(page.url()).not.toContain('signin' + 'x'.repeat(10));
    expect(api.log.filter((r: any) => r.path === '/auth/signin-link/complete')).toHaveLength(0);
    const trust = page.getByLabel('Trust this browser for 30 days');
    await expect(trust).not.toBeChecked();
    await trust.check();
    await page.getByRole('button', {name: 'Sign in'}).click();
    await expect(page).not.toHaveURL(/confirm-signin/);
    expect(api.log.find((r: any) => r.path === '/auth/signin-link/complete')!.body).toMatchObject({trust_browser: true});
  });

  test('a wrong or used sign-in link says so and sends the person back to sign in', async ({page}) => {
    await mockApi(page);
    await page.goto('confirm-signin/#token=bad' + 'x'.repeat(40));
    await expect(page.getByRole('heading', {name: 'This link is invalid or has expired.'})).toBeVisible();
    await expect(page.getByRole('link', {name: 'Back to sign in'})).toBeVisible();
  });
});

test.describe('a stale session left in this browser', () => {
  let api: any;
  test.beforeEach(async ({page}) => {
    api = await mockApi(page);
    await page.route(/127\.0\.0\.1:8000\/me$/, r => r.fulfill({status: 401, json: {detail: 'Session has been signed out'}}));
    await page.addInitScript(() => localStorage.setItem('rag.user', JSON.stringify({id: 'old', email: 'old@example.org', acceptedPrivacyVersion: '1.4'})));
  });

  test('does not send the sign-up link page away, and the link still finishes', async ({page}) => {
    await page.goto('complete-signup/#token=' + TOKEN);
    await expect(page.getByRole('heading', {name: 'Choose your password.'})).toBeVisible();
    await page.waitForTimeout(1200);                                              // long enough for the session check to fail
    await expect(page.getByRole('heading', {name: 'Choose your password.'})).toBeVisible();
    await page.locator('#password').fill(STRONG);
    await page.locator('#confirm-password').fill(STRONG);
    await page.getByRole('button', {name: 'Create account'}).click();
    await expect(page).not.toHaveURL(/complete-signup/);
    expect(api.log.filter((r: any) => r.path === '/auth/signup/complete')).toHaveLength(1);
  });

  test('does not send the sign-in link page away, and the link still finishes', async ({page}) => {
    await page.goto('confirm-signin/#token=signin' + 'x'.repeat(40));
    await expect(page.getByRole('heading', {name: 'Confirm your sign-in.'})).toBeVisible();
    await page.waitForTimeout(1200);
    await expect(page.getByRole('heading', {name: 'Confirm your sign-in.'})).toBeVisible();
    await page.getByRole('button', {name: 'Sign in'}).click();
    await expect(page).not.toHaveURL(/confirm-signin/);
    expect(api.log.filter((r: any) => r.path === '/auth/signin-link/complete')).toHaveLength(1);
  });
});
