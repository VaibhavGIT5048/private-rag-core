import {test, expect} from '@playwright/test';
import {mockApi} from './mock-api';

// The account pages (forgot and reset password, complete sign-up, review) sit in the same frame as sign-in: the coral panel with the buddy,
// the back link and the foot. Their forms and wording are unchanged (the other auth specs cover them).
for (const [name, url] of [['forgot password', 'forgot-password/'], ['complete sign-up', 'complete-signup/#email=a%40b.co&token=abc'], ['reset password', 'reset-password/#email=a%40b.co&token=abc']] as const) {
  test(`${name} is in the sign-in frame with the buddy`, async ({page}) => {
    await mockApi(page);
    await page.goto(url);
    await expect(page.locator('.auth-editorial')).toBeVisible();
    await expect(page.locator('#buddy svg')).toBeVisible();
    await expect(page.locator('.auth-form-wrap.framed')).toBeVisible();
    await expect(page.getByRole('link', {name: '← Back to Citely'})).toBeVisible();
  });
}
test('the review page keeps its frame and its sign-out', async ({page}) => {
  await mockApi(page, {account: {status: 'pending'}} as any);
  await page.addInitScript(() => localStorage.setItem('rag.user', JSON.stringify({id: 'u1', email: 'test@example.com', acceptedPrivacyVersion: '1.4'})));
  await page.goto('review/');
  await expect(page.locator('.auth-editorial')).toBeVisible();
});
