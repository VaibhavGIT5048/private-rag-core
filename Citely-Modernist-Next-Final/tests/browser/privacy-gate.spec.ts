import {test, expect, type Page} from '@playwright/test';
import {mockApi, signedIn} from './mock-api';

const modal = (page: Page) => page.getByRole('dialog', {name: 'Your privacy, before we begin.'});
async function agree(page: Page) {
  const scroll = modal(page).locator('.policy-scroll');
  await scroll.evaluate(el => { el.scrollTop = el.scrollHeight; el.dispatchEvent(new Event('scroll')); });
  await modal(page).getByRole('checkbox').check();
  await modal(page).getByRole('button', {name: 'I agree'}).click();
}

test('the workspace refused for an unaccepted policy goes to the policy, not to a broken page', async ({page}) => {
  await signedIn(page);
  await mockApi(page, {me: {acceptedVersion: null}, account: {blocked: 'privacy'}});
  await page.goto('studio.html?space=org');
  await expect(page).toHaveURL(/\/home/);
  await expect(modal(page)).toBeVisible();
});

test('agreeing names the version that was shown, then opens the workspace', async ({page}) => {
  await signedIn(page);
  const api = await mockApi(page, {me: {acceptedVersion: '0.9'}});
  await page.goto('home/');
  await agree(page);
  await expect(page).toHaveURL(/studio/);
  expect(api.log.find((r: any) => r.path === '/auth/accept-privacy-policy')?.body).toEqual({version: '1.4'});
});

test('a policy changed on the server meanwhile is reported, not recorded as agreed', async ({page}) => {
  await signedIn(page);
  await mockApi(page, {me: {acceptedVersion: null}, acceptStatus: 409});
  await page.goto('home/');
  await agree(page);
  await expect(modal(page).getByRole('alert')).toContainText('The privacy policy has changed');
  await expect(page).toHaveURL(/\/home/);
});

test('a session that ended while the policy was open goes to sign-in', async ({page}) => {
  await signedIn(page);
  await mockApi(page, {me: {acceptedVersion: null}, acceptStatus: 401});
  await page.goto('home/');
  await agree(page);
  await expect(page).toHaveURL(/signin/);
});
