import {test, expect} from '@playwright/test';
import {mockApi} from './mock-api';

test('a finished password reset says so and offers sign-in, instead of leaving silently', async ({page}) => {
  await mockApi(page);
  await page.goto('reset-password/?email=judge%40example.org&token=' + 'x'.repeat(32));
  await page.locator('#password').fill('Velvet-Harbor-73x');
  await page.locator('#confirm-password').fill('Velvet-Harbor-73x');
  await page.getByRole('button', {name: 'Reset password'}).click();
  await expect(page.getByRole('status')).toContainText('Your password is changed');
  await expect(page.getByRole('button', {name: 'Reset password'})).toHaveCount(0);   // the used link cannot be sent again
  await expect(page.getByRole('link', {name: 'Back to sign in'})).toBeVisible();
});

test('the address kept for the verify page is forgotten once the account is verified', async ({page}) => {
  await mockApi(page);
  await page.addInitScript(() => { if (!sessionStorage.getItem('seeded')) { sessionStorage.setItem('seeded', '1'); sessionStorage.setItem('rag.pendingEmail', 'judge@example.org'); sessionStorage.setItem('rag.signupId', 'tab-signup-0123456789abcdef'); } });
  await page.goto('verify-email/');
  await expect(page.getByText('judge@example.org')).toBeVisible();
  await page.locator('#code').fill('123456');
  await page.getByRole('button', {name: 'Verify and continue'}).click();
  await expect(page).not.toHaveURL(/verify-email/);
  expect(await page.evaluate(() => sessionStorage.getItem('rag.pendingEmail'))).toBeNull();
});

test('the verify page in a tab that did not start the sign-up says so, instead of failing like a wrong code', async ({page}) => {
  await mockApi(page);
  await page.addInitScript(() => sessionStorage.setItem('rag.pendingEmail', 'judge@example.org'));   // an address, but no sign-up in this tab
  await page.goto('verify-email/');
  await expect(page.getByRole('heading', {name: 'Open this in the tab you signed up from.'})).toBeVisible();
  await expect(page.locator('#code')).toHaveCount(0);
  await expect(page.getByRole('link', {name: 'Sign up again here'})).toHaveAttribute('href', /mode=signup/);
});
