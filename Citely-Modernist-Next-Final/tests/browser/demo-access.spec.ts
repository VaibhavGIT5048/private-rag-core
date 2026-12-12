import {test, expect} from '@playwright/test';
import {mockApi} from './mock-api';

test('the retired demo URL opens signup without submitting a request', async ({page}) => {
  const api = await mockApi(page);
  await page.goto('try-demo/');
  await expect(page).toHaveURL(/signin\/\?mode=signup$/);
  await expect(page.getByRole('heading', {name: 'Create your account.'})).toBeVisible();
  expect(api.log.some(r => r.path.includes('demo-requests'))).toBe(false);
});

for (const width of [390, 1440]) test('public pages offer only working account links at '+width, async ({page}) => {
  await page.setViewportSize({width, height: 900});
  for (const route of ['', 'how-it-works/', 'blog/', 'features/document-chat/', 'signin/?mode=signup']) {
    await page.goto(route);
    await expect(page.locator('a[href*="try-demo"]')).toHaveCount(0);
    await expect(page.getByText(/request (a )?demo/i)).toHaveCount(0);
    if (!route.startsWith('signin')) {
      const header = page.locator('.public-nav');
      await expect(header.getByRole('link',{name:'Sign in'})).toHaveAttribute('href',/signin\/$/);
      await expect(header.getByRole('link',{name:'Sign up'})).toHaveAttribute('href',/signin\/\?mode=signup$/);
    }
  }
});

test('the answer opens below the headline, wider than it, on desktop and mobile', async ({page})=>{
  await page.goto('');
  const headline = page.locator('.original-hero h1');
  const example = page.getByRole('region',{name:'Example of a cited answer'});
  const title = (await headline.boundingBox())!, stage = (await example.boundingBox())!;
  expect(stage.y).toBeGreaterThanOrEqual(title.y + title.height);
  expect(stage.width).toBeGreaterThan(title.width);
  await page.setViewportSize({width:390,height:850});
  expect((await example.boundingBox())!.y).toBeGreaterThan((await headline.boundingBox())!.y);
  await expect(example).toBeInViewport();
});

test('public hero and signup share the document motif and a single main landmark', async ({page})=>{
  await mockApi(page);
  await page.goto('');
  await expect.soft(page.getByRole('main')).toHaveCount(1,{timeout:1000});
  const image = await page.locator('.hero-stage').evaluate(el=>getComputedStyle(el).backgroundImage);
  expect(image).toMatch(/branding\/paper-field\.svg/);
  await page.locator('.hero-actions .join').click();
  await expect(page.locator('.auth-panel')).toBeVisible();
  expect(await page.locator('.auth-panel').evaluate(el=>getComputedStyle(el).backgroundImage)).toContain('branding/paper-field.svg');
});

test('readers can stop and resume the story animations from the story itself', async ({page})=>{
  await page.emulateMedia({reducedMotion:'no-preference'});
  await page.goto('');
  const stage = page.locator('.story-stage');
  await stage.scrollIntoViewIfNeeded();
  const moving = () => stage.locator('.story-scene.is-active .a').first().evaluate(el => getComputedStyle(el).animationName);
  await expect.poll(moving).toBe('sc-in');
  const control = stage.getByRole('button',{name:'Pause animations'});
  await expect(control).toBeInViewport({timeout:1000});
  await control.click();
  await expect.poll(moving).toBe('none');
  await stage.getByRole('button',{name:'Resume animations'}).click();
  await expect.poll(moving).toBe('sc-in');
});
