import {test, expect} from '@playwright/test';

const YOUTUBE = /^https:\/\/www\.youtube-nocookie\.com\/embed\/BUTkOkWEIuU\?/;

test('the landing embeds no film: nothing plays or loads until "View the launch video" is chosen', async ({page}) => {
  const external: string[] = [];
  page.on('request', r => { if (/youtube|\.mp4/.test(r.url())) external.push(r.url()); });
  await page.goto('');
  await expect(page.locator('video, iframe')).toHaveCount(0);
  await expect(page.getByText(/watch film/i)).toHaveCount(0);
  await page.mouse.wheel(0, 6000);
  await page.waitForTimeout(300);
  expect(external).toEqual([]);

  const open = page.getByRole('button', {name: 'View the launch video'});
  await open.click();
  const dialog = page.getByRole('dialog', {name: 'Citely launch video'});
  await expect(dialog.locator('iframe')).toHaveAttribute('src', YOUTUBE);
  await expect(dialog.locator('iframe')).toHaveAttribute('title', 'Citely launch video');
  await page.keyboard.press('Escape');
  await expect(dialog).toHaveCount(0);
  await expect(open).toBeFocused();
});

test('the hero offers sign up and sign in, and nothing on the page asks for a demo', async ({page}) => {
  await page.goto('');
  const hero = page.locator('.original-hero');
  await expect(hero.getByRole('link', {name: 'Sign up'})).toHaveAttribute('href', /signin\/\?mode=signup$/);
  await expect(hero.getByRole('link', {name: 'Sign in'})).toHaveAttribute('href', /signin\/$/);
  await expect(page.getByText(/request (a )?demo|demo access/i)).toHaveCount(0);
});

test('with motion allowed the logo intro plays once and gets out of the way', async ({browser, baseURL}) => {
  const page = await browser.newPage({reducedMotion: 'no-preference', baseURL});
  await page.goto('');
  const intro = page.locator('.brand-intro');
  await expect(intro).toBeVisible();
  expect(await intro.evaluate(el => getComputedStyle(el).pointerEvents)).toBe('none');   // never blocks a click
  await expect(intro).toBeHidden({timeout: 4000});
  await page.close();
});

test('with reduced motion there is no intro and the tour shows still pictures', async ({page}) => {
  await page.goto('');
  await expect(page.locator('.brand-intro')).toBeHidden();
  const imgs = page.locator('.tour-loop img');
  for (const img of await imgs.all()) {                         // lazy pictures: bring each one in, then read what it shows
    await img.scrollIntoViewIfNeeded();
    await expect.poll(() => img.evaluate(i => (i as HTMLImageElement).complete && (i as HTMLImageElement).currentSrc)).toBeTruthy();
  }
  const stills = await imgs.evaluateAll(list => list.map(i => (i as HTMLImageElement).currentSrc));
  expect(stills.length).toBe(6);
  for (const src of stills) expect(src).toMatch(/\/tour\/\w+\.webp$/);
});

test('the tour walks through six steps, each with its own GIF, and the pause button stops them', async ({browser, baseURL}) => {
  const page = await browser.newPage({reducedMotion: 'no-preference', baseURL});
  await page.goto('');
  const steps = page.locator('.tour-row');
  await expect(steps).toHaveCount(6);
  const gifs = await page.locator('.tour-loop source').evaluateAll(s => s.map(e => (e as HTMLSourceElement).srcset));
  expect(gifs.map(s => s.replace(/.*\/tour\//, ''))).toEqual(['library.gif', 'citation.gif', 'notes.gif', 'calculations.gif', 'team.gif', 'organizations.gif']);
  await steps.first().getByRole('button', {name: 'Pause animations'}).click();
  await expect(page.locator('.tour-loop source')).toHaveCount(0);
  await page.close();
});

test('the use-case wheel links each way of working to its guide', async ({page}) => {
  await page.goto('');
  const wheel = page.locator('.use-wheel');
  const links = wheel.getByRole('link');
  await expect(links).toHaveCount(6);
  const hrefs = await links.evaluateAll(a => a.map(e => e.getAttribute('href')));
  for (const href of hrefs) {
    const r = await page.request.get(href!);
    expect(r.status(), href!).toBe(200);
  }
});

test('the journal on the landing page shows the workflow guides with pictures', async ({page}) => {
  await page.goto('');
  const cards = page.locator('.reading-list a');
  await expect(cards).toHaveCount(3);
  await expect(cards.locator('img')).toHaveCount(3);
  for (const img of await cards.locator('img').all()) await expect(img).toHaveAttribute('src', /\/tour\/\w+\.webp$/);
});

test('menu icons sit in tiles big enough to see', async ({page}) => {
  await page.goto('');
  await page.locator('.public-nav summary', {hasText: 'Solutions'}).click();
  const tile = page.locator('.public-nav details[open] .nav-icon').first();
  const box = (await tile.boundingBox())!;
  expect(box.width).toBeGreaterThanOrEqual(40);
  await expect(page.locator('.public-nav details[open]')).toContainText('Organizations');
});

test('public pages follow the device theme, whatever the app stored, and offer no switch', async ({page}) => {
  await page.addInitScript(() => localStorage.setItem('citely-modernist-mode', 'dark'));
  await page.emulateMedia({colorScheme: 'light'});
  for (const route of ['', 'signin/', 'blog/']) {
    await page.goto(route);
    await expect(page.locator('html'), route).toHaveAttribute('data-theme', 'light');
  }
  await expect(page.locator('.mode-switch')).toHaveCount(0);
  await page.emulateMedia({colorScheme: 'dark'});
  await page.goto('');
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'dark');
});

test('light mode is orange and white: no dark bands and no mountain pictures', async ({page}) => {
  const pictures: string[] = [];
  page.on('request', r => pictures.push(r.url()));
  await page.emulateMedia({colorScheme: 'light'});
  await page.goto('');
  await page.mouse.wheel(0, 9000); await page.waitForTimeout(300);
  for (const sel of ['.project-story', '.tour-row', '.last-word', '.hero-stage .sample-desk']) {
    const rgb = await page.locator(sel).first().evaluate(el => {
      const c = getComputedStyle(el).backgroundColor.match(/\d+/g)!.map(Number);
      return c;
    });
    const luminance = (0.2126 * rgb[0] + 0.7152 * rgb[1] + 0.0722 * rgb[2]) / 255;
    expect(luminance, sel).toBeGreaterThan(0.45);
  }
  expect(pictures.filter(u => /dusk\.webp/.test(u))).toEqual([]);
});

test('the loader shows a big logo, counts to 100 and then reveals the page', async ({browser, baseURL}) => {
  const page = await browser.newPage({reducedMotion: 'no-preference', baseURL, viewport: {width: 1440, height: 900}});
  await page.goto('');
  const logo = page.locator('.brand-intro .intro-logo');
  await expect(logo).toBeVisible();
  expect((await logo.boundingBox())!.width).toBeGreaterThanOrEqual(480);
  await expect.poll(() => page.locator('.brand-intro .intro-count').evaluate(el => getComputedStyle(el).getPropertyValue('--pct').trim()), {timeout: 4000}).toBe('100');
  await expect(page.locator('.brand-intro')).toBeHidden({timeout: 4000});
  await page.close();
});
