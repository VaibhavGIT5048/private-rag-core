import {test, expect} from '@playwright/test';
import {mockApi, signedIn} from './mock-api';

/** Signed in: /home forwards to the workspace; wait until it has loaded there. */
const arrived = (page: any) => page.waitForURL(/studio\.html/);
/** Signed in once (not on every page load, unlike signedIn()), so a test can
 *  see Citely clear the session. */
const signInOnce = async (page: any) => {
  await page.goto('signin/');
  await page.evaluate(() => {
    localStorage.setItem('rag.user', JSON.stringify({id: 'test-owner', email: 'test@example.com', acceptedPrivacyVersion: '1.4'}));
  });
};
const signIn = async (page: any) => {
  await page.getByLabel('Email').fill('test@example.com');
  await page.locator('input[type=password]').first().fill('Velvet-Harbor-73x');
  await page.locator('button.submit-button').click();
};

test('an approved account confirms sign-in with the emailed code, and can trust this browser', async ({page}) => {
  const api = await mockApi(page, {account: {codeRequired: true}});
  await page.goto('signin/');
  await signIn(page);
  await expect(page.getByRole('heading', {name: 'Enter your code.'})).toBeVisible();
  await expect(page.locator('.auth-card')).toContainText('t••••@example.com');
  const trust = page.getByLabel('Trust this browser for 30 days');
  await expect(trust).not.toBeChecked();                              // never trusted unless asked: it may be a shared computer
  await trust.click();                                                // a switch: one click turns it on
  await page.getByLabel('Digit 1').fill('000000');
  await page.getByRole('button', {name: /^Verify/}).click();
  await expect(page.locator('.auth-card [role=alert]')).toContainText("That code isn't right");
  await page.getByLabel('Digit 1').fill('123456');
  await page.getByRole('button', {name: /^Verify/}).click();
  await arrived(page);
  const sent = api.log.find((r: any) => r.path === '/auth/login-code')!.body;
  expect(sent.trust_browser).toBe(true);
  expect(sent.browser_label).toMatch(/ on |Browser|Chrome|Firefox|Safari|Edge/);
  expect(await page.evaluate(() => localStorage.getItem('citely.trusted-browsers.v1'))).toBeNull();
  // Next time from this browser: straight in, no code.
  await page.evaluate(() => { localStorage.removeItem('rag.jwt'); localStorage.removeItem('rag.user'); });
  await page.goto('signin/');
  await signIn(page);
  await arrived(page);
  const logins = api.log.filter((r: any) => r.path === '/auth/login');
  expect(logins.at(-1)!.body.trusted_browser).toBeUndefined();
});

test('without ticking trust nothing is kept on this browser; resend and "different account" work', async ({page}) => {
  const api = await mockApi(page, {account: {codeRequired: true}});
  await page.goto('signin/');
  await signIn(page);
  await expect(page.getByRole('button', {name: /Send a new code in \d+:\d\d/})).toBeDisabled();
  await page.getByRole('button', {name: 'Use another account'}).click();
  await expect(page.getByRole('heading', {name: 'Sign in to Citely.'})).toBeVisible();
  await signIn(page);
  await expect(page.getByLabel('Trust this browser for 30 days')).not.toBeChecked();
  await page.getByLabel('Digit 1').fill('123456');
  await page.getByRole('button', {name: /^Verify/}).click();
  await arrived(page);
  expect(api.log.find((r: any) => r.path === '/auth/login-code')!.body.trust_browser).toBe(false);
  expect(await page.evaluate(() => localStorage.getItem('citely.trusted-browsers.v1'))).toBeNull();
});

test('Google sign-in asks for the code on the callback page when needed', async ({page}) => {
  await mockApi(page, {account: {codeRequired: true}});
  await page.addInitScript(() => sessionStorage.setItem('rag.oauthState', 'google:abc'));
  await page.goto('auth/callback/?code=one-time-code&state=google:abc');
  await expect(page.getByRole('heading', {name: 'Enter your code.'})).toBeVisible();
  await expect(page.locator('.auth-card')).toContainText('o••••@example.com');
});

for (const [status, heading] of [['pending', 'Your account is under review.'], ['declined', 'Your account wasn’t approved this time.']] as const) {
  test(`a ${status} account signs in to the review screen, with the demo and sign out`, async ({page}) => {
    await mockApi(page, {account: {status}});
    await page.goto('signin/');
    await signIn(page);
    await page.waitForURL(/\/review\/?/);
    await expect(page.getByRole('heading', {name: heading})).toBeVisible();
    await expect(page.getByRole('link', {name: /Try the demo/})).toHaveAttribute('href', /demo\.html$/);
    if (status === 'pending') await expect(page.locator('.auth-card')).toContainText('test@example.com');
    // Both can ask again: a declined account may be approved later, and must not need a reload to see it.
    await expect(page.getByRole('button', {name: 'Check again'})).toBeVisible();
    await page.getByRole('button', {name: 'Sign out'}).click();
    await page.waitForURL(/\/signin\/?/);
  });
}

test('an approved account opening the review screen goes on to the workspace', async ({page}) => {
  await signedIn(page);
  await mockApi(page);
  await page.goto('review/');
  await page.waitForURL(/\/(home\/?|studio\.html)/, {waitUntil: 'commit'});
});

test('a workspace refusing a pending account sends it to the review screen', async ({page}) => {
  await signedIn(page);
  await mockApi(page, {account: {status: 'pending', blocked: 'pending'}});
  await page.goto('studio.html?space=org');
  await page.waitForURL(/\/review\/?/);
  await expect(page.getByRole('heading', {name: 'Your account is under review.'})).toBeVisible();
});

test('a suspended account is signed out and told why', async ({page}) => {
  await mockApi(page, {account: {blocked: 'suspended'}});
  await signInOnce(page);
  await page.goto('studio.html?space=org');
  await page.waitForURL(/\/signin\/?/);
  await expect(page.locator('.auth-result[role=alert]')).toContainText('This account is suspended');
  expect(await page.evaluate(() => localStorage.getItem('rag.jwt'))).toBeNull();
});

test('the landing page offers sign-up and preserves account access', async ({page}) => {
  await mockApi(page);
  await page.goto('');
  const hero = page.locator('.hero-actions').first();
  await expect(hero.getByRole('link', {name: /Sign up/})).toHaveAttribute('href', /signin\/\?mode=signup$/);
  const header = page.locator('.public-nav');
  await expect(header.getByRole('link', {name: /Sign up/})).toHaveAttribute('href', /signin\/\?mode=signup/);
  await expect(header.getByRole('link', {name: /Sign in/})).toHaveAttribute('href', /signin\/$/);
});

test('trusted browsers can be reviewed and removed, and sign out everywhere ends every session', async ({page}) => {
  const api = await mockApi(page);
  await signInOnce(page);
  api.account.trusted.push({id: 'b1', label: 'Chrome on macOS', created_at: '2026-10-01T10:00:00Z', expires_at: '2026-10-31T10:00:00Z', last_used_at: null},
                          {id: 'b2', label: 'Safari on iOS', created_at: '2026-10-02T10:00:00Z', expires_at: '2026-11-01T10:00:00Z', last_used_at: null});
  await page.goto('studio.html?space=org');
  await expect(page.locator('#file-search')).toBeVisible();
  await page.locator('[data-menu="avatar"]').click();
  await page.getByRole('menuitem', {name: 'Trusted browsers'}).click();
  const dialog = page.locator('#modal');
  await expect(dialog).toContainText('Chrome on macOS');
  await expect(dialog).toContainText('Safari on iOS');
  await dialog.locator('[data-untrust="b1"]').click();
  await expect(dialog).not.toContainText('Chrome on macOS');
  page.on('dialog', d => d.accept());
  await dialog.getByRole('button', {name: 'Sign out everywhere'}).click();
  await page.waitForURL(/\/signin\/?/);
  expect(api.account.signedOutEverywhere).toBe(1);
  expect(await page.evaluate(() => localStorage.getItem('rag.jwt'))).toBeNull();
});

test('coming back to the sign-in page with Back never leaves it stuck on a sign-in that was under way', async ({page}) => {
  await mockApi(page, {delayMs: {'/auth/login': 60_000}});             // a sign-in that never finishes
  await page.goto('signin/');
  await signIn(page);
  const submit = page.locator('.submit-button');
  await expect(submit).toContainText('Please wait');
  // What a back-forward cache restore delivers: the page as it was, frozen mid-sign-in.
  await page.evaluate(() => window.dispatchEvent(new PageTransitionEvent('pageshow', {persisted: true})));
  await expect(submit).toContainText('Sign in');
  await submit.click();                                               // and it can be used again
  await expect(submit).toContainText('Please wait');
});

test('sign-up says Google and GitHub start at once and only an email sign-up is reviewed', async ({page}) => {
  await mockApi(page);
  await page.goto('signin/?mode=signup');
  await expect(page.locator('.auth-card .sub')).toHaveText('Google and GitHub accounts start right away. Email sign-ups are reviewed first.');
});
