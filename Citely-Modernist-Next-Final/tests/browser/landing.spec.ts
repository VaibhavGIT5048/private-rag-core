import {test, expect, type Browser} from '@playwright/test';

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

test('menu icons sit in tiles big enough to see', async ({page}) => {
  await page.goto('');
  await page.locator('.public-nav summary', {hasText: 'Solutions'}).click();
  const tile = page.locator('.public-nav details[open] .nav-icon').first();
  const box = (await tile.boundingBox())!;
  expect(box.width).toBeGreaterThanOrEqual(40);
  await expect(page.locator('.public-nav details[open]')).toContainText('Organizations');
});

test('public pages have the theme switch back, and the choice is remembered', async ({page}) => {
  await page.emulateMedia({colorScheme: 'light'});
  await page.goto('');
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'light');
  await page.locator('.public-nav .mode-switch').click();
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'dark');
  await page.goto('blog/');
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'dark');
});

test('light mode is orange and white: no dark bands and no mountain pictures', async ({page}) => {
  const pictures: string[] = [];
  page.on('request', r => pictures.push(r.url()));
  await page.emulateMedia({colorScheme: 'light'});
  await page.goto('');
  await page.mouse.wheel(0, 9000); await page.waitForTimeout(300);
  for (const sel of ['.launch', '.last-word', '.hero-window']) {
    const rgb = await page.locator(sel).first().evaluate(el => {
      const c = getComputedStyle(el).backgroundColor.match(/\d+/g)!.map(Number);
      return c;
    });
    const luminance = (0.2126 * rgb[0] + 0.7152 * rgb[1] + 0.0722 * rgb[2]) / 255;
    expect(luminance, sel).toBeGreaterThan(0.45);
  }
  expect(pictures.filter(u => /dusk\.webp/.test(u))).toEqual([]);
});

test('the loader shows a big logo, counts to 100 and reveals the page within two seconds', async ({browser, baseURL}) => {
  const page = await browser.newPage({reducedMotion: 'no-preference', baseURL, viewport: {width: 1440, height: 900}});
  await page.goto('');
  const logo = page.locator('.brand-intro .intro-logo');
  await expect(logo).toBeVisible();
  expect((await logo.boundingBox())!.width).toBeGreaterThanOrEqual(480);
  await expect.poll(() => page.locator('.brand-intro .intro-count').evaluate(el => getComputedStyle(el).getPropertyValue('--pct').trim()), {timeout: 4000}).toBe('100');
  await expect(page.locator('.brand-intro')).toBeHidden({timeout: 2000});
  await page.close();
});

const motion = (browser: Browser, baseURL?: string) => browser.newPage({reducedMotion: 'no-preference', baseURL, viewport: {width: 1440, height: 900}});

test('the loader plays once per visit: coming back to the home page does not replay it', async ({browser, baseURL}) => {
  const page = await motion(browser, baseURL);
  await page.goto('');
  await expect(page.locator('.brand-intro')).toBeHidden({timeout: 2500});
  await page.locator('.public-nav').getByRole('link', {name: 'Journal', exact: true}).click();
  await expect(page).toHaveURL(/\/blog\/$/);
  await page.locator('.public-nav .original-logo').click();
  await expect(page.locator('.original-hero h1')).toBeVisible();
  await expect(page.locator('.brand-intro')).toHaveCount(0);
  await page.close();
});

test('the headline resolves from citation marks into its words, and reads the same to a screen reader throughout', async ({browser, baseURL}) => {
  const page = await motion(browser, baseURL);
  await page.goto('');
  const h1 = page.locator('.original-hero h1');
  await expect(h1).toHaveAttribute('aria-label', 'Chat with your documents.');
  await expect.poll(() => h1.evaluate(el => el.textContent!.replace(/\s+/g, ' ').trim()), {timeout: 4000}).toBe('Chat with your documents.');
  await page.close();
});

test('the nav floats once you scroll: the logo shrinks to its mark and the bar turns to glass', async ({browser, baseURL}) => {
  const page = await motion(browser, baseURL);
  await page.goto('');
  const nav = page.locator('.public-nav');
  await expect(nav).not.toHaveAttribute('data-floating', 'true');
  await page.mouse.wheel(0, 600);
  await expect(nav).toHaveAttribute('data-floating', 'true');
  await expect.poll(async () => (await nav.locator('.original-logo').boundingBox())!.width).toBeLessThanOrEqual(48);
  expect(await nav.evaluate(el => getComputedStyle(el).backdropFilter)).toContain('blur');
  await page.mouse.wheel(0, -600);
  await expect(nav).not.toHaveAttribute('data-floating', 'true');
  await page.close();
});

test('menus open on hover on desktop and close when the pointer leaves', async ({page}) => {
  await page.goto('');
  const summary = page.locator('.public-nav summary', {hasText: 'Product'});
  await summary.hover();
  await expect(page.locator('.public-nav details[open]')).toContainText('Document chat');
  await page.mouse.move(700, 800);
  await expect(page.locator('.public-nav details[open]')).toHaveCount(0);
});

test('the feature story: six steps, one window; a step can be chosen and its scene shows', async ({page}) => {
  await page.goto('');
  const steps = page.getByRole('tab');
  await expect(steps).toHaveCount(6);
  await expect(page.locator('.story-scene')).toHaveCount(6);
  await steps.nth(3).click();
  await expect(steps.nth(3)).toHaveAttribute('aria-selected', 'true');
  await expect(page.locator('.story-scene[data-scene="calculations"]')).toBeVisible();
  await expect(page.locator('.story-scene[data-scene="citation"]')).toBeHidden();
  await expect(page.getByRole('tabpanel')).toContainText('$1,200');
});

test('with motion the story stays pinned and scrolling walks through all six steps', async ({browser, baseURL}) => {
  const page = await motion(browser, baseURL);
  await page.goto('');
  await expect(page.locator('.brand-intro')).toBeHidden({timeout: 2500});
  const story = page.locator('.story');
  await story.scrollIntoViewIfNeeded();
  const selected = () => page.locator('[role=tab][aria-selected=true]').getAttribute('data-key');
  await expect.poll(selected).toBe('library');
  const top = await story.evaluate(el => el.getBoundingClientRect().top + scrollY);
  await page.evaluate((y: number) => scrollTo(0, y), top + 900 * 3.2);
  await expect.poll(selected).toBe('calculations');
  expect(Math.round((await story.boundingBox())!.y)).toBeLessThanOrEqual(80);      // still pinned near the top
  await page.evaluate((y: number) => scrollTo(0, y), top + 900 * 5.6);
  await expect.poll(selected).toBe('organizations');
  await page.close();
});

test('with reduced motion nothing is pinned, nothing waits to appear, and every step is readable', async ({page}) => {
  await page.goto('');
  await expect(page.locator('.brand-intro')).toBeHidden();
  await expect(page.locator('.pin-spacer')).toHaveCount(0);
  for (const copy of await page.locator('.story-step p').all()) await expect(copy).toBeVisible();
  for (const el of await page.locator('.reveal, .story, .proof, .use-cases, .journal').all())
    expect(await el.evaluate(e => getComputedStyle(e).opacity)).toBe('1');
});

test('the proof band counts up to facts from the product, never invented figures', async ({browser, baseURL}) => {
  const page = await motion(browser, baseURL);
  await page.goto('');
  const proof = page.locator('.proof');
  await proof.scrollIntoViewIfNeeded();
  await expect.poll(() => proof.locator('.proof-number').allTextContents(), {timeout: 4000}).toEqual(['4', '30', '1']);
  await expect(proof).toContainText('file formats');
  await expect(proof).toContainText('kinds of calculation');
  await page.close();
});

test('the journal is a carousel with arrows, and every card opens its guide', async ({page}) => {
  await page.goto('');
  const track = page.locator('.journal-track');
  const cards = track.getByRole('link');
  await expect(cards).toHaveCount(6);
  await track.scrollIntoViewIfNeeded();
  const before = await track.evaluate(el => el.scrollLeft);
  await page.getByRole('button', {name: 'Next guides'}).click();
  await expect.poll(() => track.evaluate(el => el.scrollLeft)).toBeGreaterThan(before);
  await page.getByRole('button', {name: 'Previous guides'}).click();
  await expect.poll(() => track.evaluate(el => el.scrollLeft)).toBeLessThan(10);
  for (const href of await cards.evaluateAll(a => a.map(e => e.getAttribute('href')))) expect((await page.request.get(href!)).status(), href!).toBe(200);
});

test('buttons are pills whose arrow moves on hover, and cards follow the pointer with a soft light', async ({page}) => {
  await page.goto('');
  const join = page.locator('.original-hero a.join');
  expect(parseFloat(await join.evaluate(el => getComputedStyle(el).borderRadius))).toBeGreaterThanOrEqual(26);
  const card = page.locator('.journal-track a').first();
  await card.scrollIntoViewIfNeeded();
  const box = (await card.boundingBox())!;
  await page.mouse.move(box.x + 30, box.y + 40);
  await expect.poll(() => card.evaluate(el => (el as HTMLElement).style.getPropertyValue('--mx'))).not.toBe('');
});

// Pen-test fixes, 2026-12-13.
test('the hero Pause button can be clicked with a mouse: nothing covers it', async ({page}) => {
  await page.goto('');
  const toggle = page.locator('.hero-window .motion-toggle');
  await toggle.scrollIntoViewIfNeeded();
  const box = (await toggle.boundingBox())!;
  const onTop = await page.evaluate(({x, y}) => !!document.elementFromPoint(x, y)?.closest('.motion-toggle'), {x: box.x + box.width / 2, y: box.y + box.height / 2});
  expect(onTop).toBe(true);
  await toggle.click();
  await expect(toggle).toHaveAttribute('aria-label', 'Resume motion');
});

test('pausing motion also stops the dot field, and resuming starts it again', async ({browser, baseURL}) => {
  const page = await motion(browser, baseURL);
  await page.addInitScript(() => { (window as any).__draws = 0; const c = CanvasRenderingContext2D.prototype.clearRect;
    CanvasRenderingContext2D.prototype.clearRect = function (...a: [number, number, number, number]) { if (this.canvas.classList.contains('dot-field')) (window as any).__draws++; return c.apply(this, a); }; });
  await page.goto('');
  await expect(page.locator('.brand-intro')).toBeHidden({timeout: 2500});
  const draws = () => page.evaluate(() => (window as any).__draws as number);
  await page.locator('.hero-window .motion-toggle').click();
  await page.waitForTimeout(200);
  const a = await draws(); await page.waitForTimeout(800);
  expect(await draws()).toBe(a);
  await page.locator('.hero-window .motion-toggle').click();
  await expect.poll(draws).toBeGreaterThan(a);
  await page.close();
});

test('a menu stays open while the pointer travels from its name down to its links', async ({page}) => {
  await page.goto('');
  await page.locator('.public-nav summary', {hasText: 'Product'}).hover();
  const link = (await page.locator('.public-nav details[open] .nav-links a').first().boundingBox())!;
  await page.mouse.move(link.x + 40, link.y + link.height / 2, {steps: 15});
  await expect(page.locator('.public-nav details[open]')).toHaveCount(1);
});

test('when the story is pinned, choosing a step scrolls to it, so the scroll and the scene always agree', async ({browser, baseURL}) => {
  const page = await motion(browser, baseURL);
  await page.goto('');
  await expect(page.locator('.brand-intro')).toBeHidden({timeout: 2500});
  await page.locator('.story').scrollIntoViewIfNeeded();
  await page.getByRole('tab').nth(3).click();
  const selected = () => page.locator('[role=tab][aria-selected=true]').getAttribute('data-key');
  await expect.poll(selected).toBe('calculations');
  await page.waitForTimeout(1200);                                       // the scroll settles
  await page.mouse.wheel(0, 120); await page.waitForTimeout(600);
  expect(await selected()).toBe('calculations');
  await page.close();
});

for (const [width, height] of [[1440, 900], [1280, 800], [1100, 820], [1024, 768]]) test(`every story scene fits inside its window at ${width}x${height}`, async ({page}) => {
  await page.setViewportSize({width, height});
  await page.goto('');
  for (let i = 0; i < 6; i++) {
    await page.getByRole('tab').nth(i).click();
    const overflow = await page.locator('.story-scene.is-active').evaluate(scene => {
      const win = scene.closest('.story-window')!.getBoundingClientRect();
      return [...scene.querySelectorAll('*')].map(el => el.getBoundingClientRect()).filter(r => r.width && (r.right > win.right + .5 || r.bottom > win.bottom + .5)).length;
    });
    expect(overflow, 'step ' + (i + 1)).toBe(0);
  }
});
