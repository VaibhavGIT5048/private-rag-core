import {test, expect} from '@playwright/test';
import {mockApi} from './mock-api';

// The sign-in page in the saved design: the Sign in / Create account switch and the buddy (Blobatar) in the coral panel.
// The buddy is a presentation only (public/citely-buddy.js): it never touches the form. Reduced motion (the suite's default) keeps it home.
const buddy = (page: any) => page.locator('#bd-actor');

test.describe('sign-in page: switch and buddy', () => {
  test('the switch changes between signing in and creating an account and keeps the URL in step', async ({page}) => {
    await mockApi(page);
    await page.goto('signin/');
    const group = page.getByRole('group', {name: 'Sign in or create an account'});
    await expect(group.getByRole('button', {name: 'Sign in'})).toHaveAttribute('aria-pressed', 'true');
    await expect(page.getByRole('heading', {name: 'Sign in to Citely.'})).toBeVisible();
    await group.getByRole('button', {name: 'Create account'}).click();
    await expect(group.getByRole('button', {name: 'Create account'})).toHaveAttribute('aria-pressed', 'true');
    await expect(page.getByRole('heading', {name: 'Create your account.'})).toBeVisible();
    await expect(page).toHaveURL(/mode=signup/);
    await group.getByRole('button', {name: 'Sign in'}).click();
    await expect(page.getByRole('heading', {name: 'Sign in to Citely.'})).toBeVisible();
  });

  test('the buddy is drawn in the panel and says hello', async ({page}) => {
    const errors: string[] = []; page.on('pageerror', e => errors.push(e.message)); page.on('console', m => { if (m.type() === 'error') errors.push(m.text()); });
    await mockApi(page);
    await page.goto('signin/');
    await expect(page.locator('#buddy svg')).toBeVisible();
    await expect(page.locator('.buddy-note')).toContainText('I’ll look away while you type');
    expect(errors.filter(e => !/favicon|Failed to load resource/.test(e))).toEqual([]);
  });

  test('typing an email or password covers its eyes; leaving the field uncovers; showing the password peeks', async ({page}) => {
    await mockApi(page);
    await page.goto('signin/');
    await expect(page.locator('#buddy svg')).toBeVisible();
    await page.locator('#email').focus();
    await expect(buddy(page)).toHaveAttribute('data-mode', 'privacy');
    await expect(buddy(page)).toHaveAttribute('data-prop', 'cover');
    await page.locator('#password').focus();
    await expect(buddy(page)).toHaveAttribute('data-mode', 'privacy');
    await page.getByRole('button', {name: 'Show password'}).click();
    await expect(buddy(page)).toHaveAttribute('data-mode', 'peek');
    await expect(buddy(page)).toHaveAttribute('data-prop', 'peek');
    await page.locator('body').click({position: {x: 5, y: 5}});
    await expect(buddy(page)).toHaveAttribute('data-mode', 'wander');
  });

  test('a refused sign-in makes it sad, and the form still says what happened', async ({page}) => {
    await mockApi(page);
    await page.route(/127\.0\.0\.1:8000\/auth\/login$/, r => r.fulfill({status: 401, json: {detail: 'Incorrect email or password.'}}));
    await page.goto('signin/');
    await page.locator('#email').fill('person@example.com');
    await page.locator('#password').fill('Wrong-horse-1');
    await page.locator('button.submit-button').click();
    await expect(page.locator('.auth-result')).toContainText('Incorrect email or password.');
    await expect(buddy(page)).toHaveAttribute('data-mode', 'sad');
  });

  test('the buddy is decoration: it is hidden from assistive technology and never takes focus or clicks', async ({page}) => {
    await mockApi(page);
    await page.goto('signin/');
    await expect(page.locator('.bd-stage')).toHaveAttribute('aria-hidden', 'true');
    const email = page.locator('#email');
    await email.click();
    await email.fill('a@b.co');
    await expect(email).toHaveValue('a@b.co');
  });
});

test('the greeting appears once and stays inside the panel', async ({page})=>{
  await page.clock.install();
  await mockApi(page);
  await page.goto('signin/?mode=signup');
  await expect(page.locator('#buddy svg')).toBeVisible();
  await page.clock.fastForward(600);
  await expect(page.getByText(/I’ll look away while you type/).filter({visible:true})).toHaveCount(1);
  const panel = await page.locator('.auth-panel').boundingBox();
  const greeting = await page.locator('.buddy-note').boundingBox();
  expect(greeting!.x + greeting!.width).toBeLessThanOrEqual(panel!.x + panel!.width);
});

test('the panel shows a cited passage and the buddy idles when it is not acting', async ({browser, baseURL}) => {
  const page = await browser.newPage({reducedMotion: 'no-preference', baseURL});
  await mockApi(page);
  await page.goto('signin/');
  const source = page.locator('.auth-panel .src');
  await expect(source).toContainText('Garden proposal.pdf');
  await expect(source.locator('mark')).toHaveText('six rain barrels');
  await expect(page.locator('#buddy svg')).toBeVisible();
  await expect.poll(() => page.locator('#buddy').evaluate(el => getComputedStyle(el).animationName)).toContain('bd-idle');
  // The source card and the buddy never cover the form.
  const card = (await page.locator('.auth-card').boundingBox())!, panel = (await page.locator('.auth-panel').boundingBox())!;
  expect(panel.x + panel.width).toBeLessThanOrEqual(card.x);
  await page.close();
});

test('with reduced motion the buddy stays still', async ({page}) => {
  await mockApi(page);
  await page.goto('signin/');
  await expect(page.locator('#buddy svg')).toBeVisible();
  expect(await page.locator('#buddy').evaluate(el => getComputedStyle(el).animationName)).not.toContain('bd-idle');
});

test('the sign-in panel uses the document motif, not the mountain picture', async ({page}) => {
  const pictures: string[] = [];
  page.on('request', r => pictures.push(r.url()));
  await mockApi(page);
  await page.goto('signin/');
  await expect(page.locator('#buddy svg')).toBeVisible();
  expect(await page.locator('.auth-panel').evaluate(el => getComputedStyle(el).backgroundImage)).toContain('paper-field');
  expect(pictures.filter(u => /dusk\.webp/.test(u))).toEqual([]);
});
