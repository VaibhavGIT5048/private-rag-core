import {test, expect, Page} from '@playwright/test';
import {mockApi} from './mock-api';

/** The sign-up page's red panel, and the hackathon build where sign-up is open.
 *  The open build is represented the way an unset build variable is read in the
 *  browser (Next's process.env falls back to window.process), as in the admin tests. */

const openSignup = (page: Page) => page.addInitScript(() => { (window as any).process = {env: {NEXT_PUBLIC_OPEN_SIGNUP: 'true'}}; });

test('the tagline on the sign-up panel is readable: its letters never run into each other', async ({page}) => {
  await mockApi(page);
  await page.goto('signin/?mode=signup');
  const tagline = page.locator('.auth-panel .foot span').first();
  await expect(tagline).toHaveText('Grounded answers, cited.')   // drawn in capitals by the stylesheet;
  const m = await tagline.evaluate(el => {
    const cs = getComputedStyle(el), range = document.createRange(); range.selectNodeContents(el);
    return {spacing: parseFloat(cs.letterSpacing) || 0, width: range.getBoundingClientRect().width, chars: el.textContent!.length, size: parseFloat(cs.fontSize)};
  });
  expect(m.spacing).toBeGreaterThanOrEqual(0);
  expect(m.width / m.chars).toBeGreaterThan(m.size * 0.5);          // a real line of text, not letters stacked on one spot
});

test('where reviews apply, the demo request is offered as before', async ({page}) => {
  await mockApi(page);
  await page.goto('signin/?mode=signup');   // the design offers the demo request on the sign-up side
  await expect(page.getByRole('link', {name: /Request demo access/})).toBeVisible();
  await page.goto('');
  await expect(page.locator('header').getByRole('link', {name: /Request demo/})).toBeVisible();
});

test('on the hackathon site there is no demo request anywhere: sign-up is open', async ({page}) => {
  await openSignup(page);
  await mockApi(page);
  await page.goto('signin/');
  await expect(page.getByRole('button', {name: 'Create account'})).toBeVisible();
  await expect(page.getByRole('link', {name: /Request demo/})).toHaveCount(0);
  await page.getByRole('button', {name: 'Create account'}).click();
  await expect(page.locator('.auth-card .sub')).toHaveText('Create your account and start right away.');
  await expect(page.getByRole('link', {name: /Request demo/})).toHaveCount(0);

  await page.goto('');
  await expect(page.getByRole('link', {name: /Sign up/}).first()).toBeVisible();
  await expect(page.getByRole('link', {name: /Request demo/})).toHaveCount(0);
  await expect(page.getByRole('link', {name: /Create an account/}).first()).toHaveAttribute('href', /signin\/\?mode=signup$/);
});

test('on the hackathon site the old demo-request address goes straight to sign-up', async ({page}) => {
  await openSignup(page);
  await mockApi(page);
  await page.goto('try-demo/');
  await page.waitForURL(/signin\/\?mode=signup$/);
  await expect(page.getByRole('heading', {name: 'Create your account.'})).toBeVisible();
});
