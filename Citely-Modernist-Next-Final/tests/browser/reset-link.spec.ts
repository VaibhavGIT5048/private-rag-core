import {test, expect} from '@playwright/test';
import {mockApi} from './mock-api';

test('a finished password reset says so and offers sign-in, instead of leaving silently', async ({page}) => {
  await mockApi(page);
  await page.goto('reset-password/#email=judge%40example.org&token=' + 'x'.repeat(32));
  await page.locator('#password').fill('Velvet-Harbor-73x');
  await page.locator('#confirm-password').fill('Velvet-Harbor-73x');
  await page.getByRole('button', {name: 'Reset password'}).click();
  await expect(page.getByRole('status')).toContainText('Your password is changed');
  await expect(page.getByRole('button', {name: 'Reset password'})).toHaveCount(0);   // the used link cannot be sent again
  await expect(page.getByRole('link', {name: 'Back to sign in'})).toBeVisible();
});

test('the reset page takes its address and token from the fragment, leaves them out of the URL and refuses a query link', async ({page}) => {
  const api = await mockApi(page);
  await page.goto('reset-password/#email=judge%40example.org&token=' + 'x'.repeat(32));
  await expect(page.locator('#password')).toBeVisible();
  expect(page.url()).not.toContain('judge');
  expect(page.url()).not.toContain('xxxx');
  await page.goto('reset-password/?email=judge%40example.org&token=' + 'x'.repeat(32));
  await expect(page.getByRole('heading', {name: 'This link is invalid.'})).toBeVisible();
  expect(api.log.filter((r: any) => r.path === '/auth/reset-password')).toEqual([]);
});
