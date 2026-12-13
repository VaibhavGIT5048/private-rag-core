import {test, expect, Page} from '@playwright/test';

// Every other browser test starts with a saved choice (playwright.config.ts), so the notice never covers what they click.
// These start with none.
test.use({storageState: {cookies: [], origins: []}});

const notice = (page: Page) => page.locator('[data-testid=consent-notice]');
const saved = (page: Page) => page.evaluate(() => localStorage.getItem('citely.consent'));

test('a first visit is asked once, with two equal choices and a link to the policy', async ({page}) => {
  await page.route(/127\.0\.0\.1:8000/, r => r.fulfill({status: 503, body: '{}'}));
  await page.goto('');
  await expect(notice(page)).toBeVisible();
  const essential = notice(page).getByRole('button', {name: 'Essential only'});
  const analytics = notice(page).getByRole('button', {name: 'Accept analytics'});
  await expect(essential).toBeVisible();
  await expect(analytics).toBeVisible();
  const [a, b] = await Promise.all([essential.boundingBox(), analytics.boundingBox()]);
  expect(Math.abs(a!.height - b!.height)).toBeLessThan(2);          // neither choice is made small or hidden
  expect(Math.abs(a!.width - b!.width)).toBeLessThan(40);
  await expect(notice(page).getByRole('link', {name: /privacy policy/i})).toHaveAttribute('href', /privacy/);
  expect(await saved(page)).toBeNull();                                // nothing is saved until a choice is made
});

test('choosing essential only is saved and not asked again', async ({page}) => {
  await page.route(/127\.0\.0\.1:8000/, r => r.fulfill({status: 503, body: '{}'}));
  await page.goto('');
  await notice(page).getByRole('button', {name: 'Essential only'}).click();
  await expect(notice(page)).toHaveCount(0);
  expect(JSON.parse((await saved(page))!)).toMatchObject({v: 1, analytics: false});
  await page.reload();
  await expect(page.locator('main, #main-content').first()).toBeVisible();
  await expect(notice(page)).toHaveCount(0);
});

test('accepting analytics is saved, and Cookie settings in the footer opens the choice again', async ({page}) => {
  await page.route(/127\.0\.0\.1:8000/, r => r.fulfill({status: 503, body: '{}'}));
  await page.route('https://static.cloudflareinsights.com/**', r => r.fulfill({contentType: 'text/javascript', body: ''}));   // the counter, answered here
  await page.goto('');
  await notice(page).getByRole('button', {name: 'Accept analytics'}).click();
  expect(JSON.parse((await saved(page))!)).toMatchObject({v: 1, analytics: true});
  await page.getByRole('button', {name: 'Cookie settings'}).click();
  await expect(notice(page)).toBeVisible();
  await notice(page).getByRole('button', {name: 'Essential only'}).click();
  expect(JSON.parse((await saved(page))!)).toMatchObject({v: 1, analytics: false});
});

test('a saved value that is not exactly ours is ignored and the visitor is asked again', async ({page}) => {
  await page.route(/127\.0\.0\.1:8000/, r => r.fulfill({status: 503, body: '{}'}));
  await page.addInitScript(() => localStorage.setItem('citely.consent', '{"v":1,"analytics":"yes"}'));
  await page.goto('');
  await expect(notice(page)).toBeVisible();
});

test('the notice can be used by keyboard and fits a phone', async ({page}) => {
  await page.setViewportSize({width: 390, height: 760});
  await page.route(/127\.0\.0\.1:8000/, r => r.fulfill({status: 503, body: '{}'}));
  await page.goto('');
  await expect(notice(page)).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth > innerWidth + 1)).toBe(false);
  const box = await notice(page).boundingBox();
  expect(box!.x).toBeGreaterThanOrEqual(0);
  expect(box!.x + box!.width).toBeLessThanOrEqual(390);
  await notice(page).getByRole('button', {name: 'Essential only'}).focus();
  await page.keyboard.press('Enter');
  await expect(notice(page)).toHaveCount(0);
});

test('the sign-in page works behind the notice and the notice does not block it', async ({page}) => {
  await page.route(/127\.0\.0\.1:8000/, r => r.fulfill({status: 503, body: '{}'}));
  await page.goto('signin/');
  await expect(notice(page)).toBeVisible();
  await page.locator('#email').fill('someone@example.org');                // the form is still usable with the notice up
  await expect(page.locator('#email')).toHaveValue('someone@example.org');
});

test('the landing page notice leaves room for the product on a phone', async ({page}) => {
  await page.setViewportSize({width:390,height:844});
  await page.goto('');
  await expect(notice(page)).toBeVisible();
  expect((await notice(page).boundingBox())!.height).toBeLessThan(180);
});
