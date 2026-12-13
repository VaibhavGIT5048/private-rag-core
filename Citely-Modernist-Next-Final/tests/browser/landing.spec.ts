import {test, expect, type Browser} from '@playwright/test';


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

test('the loader shows a big logo, no percentage, and reveals the page within two seconds', async ({browser, baseURL}) => {
  const page = await browser.newPage({reducedMotion: 'no-preference', baseURL, viewport: {width: 1440, height: 900}});
  await page.goto('');
  const logo = page.locator('.brand-intro .intro-logo');
  await expect(logo).toBeVisible();
  expect((await logo.boundingBox())!.width).toBeGreaterThanOrEqual(480);
  await expect(page.locator('.brand-intro')).not.toContainText('%');
  await expect(page.locator('.brand-intro .intro-count')).toHaveCount(0);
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
  const steps = page.locator('.story').getByRole('tab');
  await expect(steps).toHaveCount(6);
  await expect(page.locator('.story .story-scene')).toHaveCount(6);
  await steps.nth(3).click();
  await expect(steps.nth(3)).toHaveAttribute('aria-selected', 'true');
  await expect(page.locator('.story-scene[data-scene="calculations"]')).toBeVisible();
  await expect(page.locator('.story-scene[data-scene="citation"]')).toBeHidden();
  await expect(page.locator('.story').getByRole('tabpanel')).toContainText('$1,200');
});

test('with motion the story stays pinned and scrolling walks through all six steps', async ({browser, baseURL}) => {
  const page = await motion(browser, baseURL);
  await page.goto('');
  await expect(page.locator('.brand-intro')).toBeHidden({timeout: 2500});
  const story = page.locator('.story');
  await story.scrollIntoViewIfNeeded();
  const selected = () => page.locator('.story [role=tab][aria-selected=true]').getAttribute('data-key');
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
  await expect.poll(() => proof.locator('.proof-number').allTextContents(), {timeout: 4000}).toEqual(['4', '1', '3']);
  await expect(proof).toContainText('file formats');
  await expect(proof).toContainText('click to the source');
  await expect(proof).toContainText('roles');
  await expect(proof).not.toContainText('calculation');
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
  await page.locator('.story').getByRole('tab').nth(3).click();
  const selected = () => page.locator('.story [role=tab][aria-selected=true]').getAttribute('data-key');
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
    await page.locator('.story').getByRole('tab').nth(i).click();
    const overflow = await page.locator('.story-scene.is-active').evaluate(scene => {
      const win = scene.closest('.story-window')!.getBoundingClientRect();
      return [...scene.querySelectorAll('*')].map(el => el.getBoundingClientRect()).filter(r => r.width && (r.right > win.right + .5 || r.bottom > win.bottom + .5)).length;
    });
    expect(overflow, 'step ' + (i + 1)).toBe(0);
  }
});

// Owner review, 2026-12-13.
test('the launch film is a plain video from Citely: nothing loads until asked, no YouTube, no captions, no title', async ({page}) => {
  const external: string[] = [];
  page.on('request', r => { if (/youtube|ytimg|\.mp4/.test(r.url())) external.push(r.url()); });
  await page.goto('');
  await expect(page.locator('video, iframe')).toHaveCount(0);
  await page.mouse.wheel(0, 6000); await page.waitForTimeout(300);
  expect(external).toEqual([]);
  const open = page.getByRole('button', {name: 'View the launch video'});
  await open.click();
  const video = page.getByRole('dialog', {name: 'Citely launch video'}).locator('video');
  await expect(video).toHaveAttribute('src', /citely-launch-film\.mp4$/);
  expect(await video.evaluate((v: HTMLVideoElement) => ({controls: v.controls, autoplay: v.autoplay, inline: v.playsInline, tracks: v.querySelectorAll('track').length})))
    .toEqual({controls: true, autoplay: true, inline: true, tracks: 0});
  expect(external.filter(u => /youtube|ytimg/.test(u))).toEqual([]);
  await page.keyboard.press('Escape');
  await expect(page.getByRole('dialog')).toHaveCount(0);
  await expect(open).toBeFocused();
});

test('the landing describes itself to search and answer engines: one h1, the film and the questions', async ({page}) => {
  await page.goto('');
  await expect(page.locator('h1')).toHaveCount(1);
  const graphs = await page.locator('script[type="application/ld+json"]').allTextContents();
  const types = graphs.join(' ');
  for (const t of ['"VideoObject"', '"FAQPage"', '"Organization"', '"WebSite"']) expect(types).toContain(t);
});

test('guides describe themselves as articles to search and answer engines', async ({page}) => {
  await page.goto('blog/calculations-in-chat/');
  expect((await page.locator('script[type="application/ld+json"]').allTextContents()).join(' ')).toContain('"BlogPosting"');
});

test('no pause or play buttons and no step counters on the landing', async ({page}) => {
  await page.goto('');
  await expect(page.locator('.launch').getByRole('button', {name: /pause|resume/i})).toHaveCount(0);
  await expect(page.locator('.launch').getByText(/0\d \/ 0\d/)).toHaveCount(0);
});

test('the first story scene is the library: workspaces to choose from and an upload', async ({page}) => {
  await page.goto('');
  const scene = page.locator('.story-scene[data-scene="library"]');
  for (const name of ['Personal library', 'Personal workspace', 'Organization workspace']) await expect(scene).toContainText(name);
  await expect(scene.locator('.sc-drop')).toHaveCount(1);
});

test('chat, highlights, calculations and team chat each sit beside the document they cite', async ({page}) => {
  await page.goto('');
  for (const key of ['citation', 'notes', 'calculations', 'team']) {
    const scene = page.locator(`.story-scene[data-scene="${key}"]`);
    await expect(scene.locator('.sc-side'), key).toHaveCount(1);
    await expect(scene.locator('.sc-doc'), key).toHaveCount(1);
  }
});

test('the invite scene: nothing overlaps the Invite button, and the confirmation is orange and white', async ({page}) => {
  await page.goto('');
  await page.locator('.story').getByRole('tab').nth(5).click();
  const scene = page.locator('.story-scene[data-scene="organizations"]');
  const invite = (await scene.locator('.sc-invite b').boundingBox())!, shared = (await scene.locator('.sc-shared').boundingBox())!;
  expect(invite.x + invite.width <= shared.x || shared.x + shared.width <= invite.x || invite.y + invite.height <= shared.y || shared.y + shared.height <= invite.y).toBe(true);
  const bg = await scene.locator('.sc-toast').evaluate(el => getComputedStyle(el).backgroundColor.match(/\d+/g)!.map(Number));
  expect((0.2126 * bg[0] + 0.7152 * bg[1] + 0.0722 * bg[2]) / 255).toBeGreaterThan(0.35);
});

test('no empty band after the statement: the story starts right below it, with motion too', async ({browser, baseURL}) => {
  const page = await motion(browser, baseURL);
  await page.goto('');
  await expect(page.locator('.brand-intro')).toBeHidden({timeout: 2500});
  await page.locator('.statement').scrollIntoViewIfNeeded(); await page.waitForTimeout(600);
  const gap = await page.evaluate(() => document.querySelector('.story-copy h2')!.getBoundingClientRect().top - document.querySelector('.statement .format-tour')!.getBoundingClientRect().bottom);
  expect(gap).toBeLessThan(320);
  await page.close();
});

test('the use-case wheel turns on its own and the section has no big empty space', async ({browser, baseURL}) => {
  const page = await motion(browser, baseURL);
  await page.goto('');
  const wheel = page.locator('.use-wheel');
  await wheel.scrollIntoViewIfNeeded();
  const spin = () => wheel.evaluate(el => getComputedStyle(el).getPropertyValue('--spin'));
  const a = await spin(); await page.waitForTimeout(700);
  expect(await spin()).not.toBe(a);
  const section = (await page.locator('.use-cases').boundingBox())!, w = (await wheel.boundingBox())!;
  expect(section.height - w.height).toBeLessThan(200);
  await page.close();
});

test('icons in the menus, the story and the wheel come from the Neat Icons duotone set', async ({page}) => {
  await page.goto('');
  for (const area of ['.public-nav nav', '.story-steps', '.use-wheel']) {
    await expect(page.locator(area + ' svg.lucide'), area).toHaveCount(0);
  }
  await page.locator('.public-nav summary', {hasText: 'Solutions'}).click();
  await expect(page.locator('.public-nav details[open] .nav-icon svg').first()).toBeVisible();
});

test('every journal card has real cover art, not a letter placeholder', async ({page}) => {
  await page.goto('blog/');
  const cards = page.locator('.article-card');
  expect(await cards.count()).toBeGreaterThan(8);
  await expect(page.locator('.article-art > span')).toHaveCount(0);
  for (const art of await page.locator('.article-art').all()) await expect(art.locator('img, svg').first()).toBeVisible();
});

test('the questions are numbered, open smoothly, and line up in one column of even rows', async ({page}) => {
  await page.goto('');
  const items = page.locator('.experience-faq .faq-list details');
  await expect(items).toHaveCount(5);
  await expect(items.first().locator('.faq-no')).toHaveText('01');
  const heights = await items.evaluateAll(list => list.map(d => Math.round(d.getBoundingClientRect().height)));
  expect(Math.max(...heights) - Math.min(...heights)).toBeLessThanOrEqual(2);
  await items.first().locator('summary').click();
  await expect(items.first()).toHaveAttribute('open', '');
  await expect(items.first().locator('p')).toBeVisible();
});

for (const width of [1440, 1024]) test(`the giant wordmark at the foot is centred, whole and clear of the buttons at ${width}px`, async ({page}) => {
  await page.setViewportSize({width, height: 900});
  await page.goto('');
  const giant = page.locator('.last-word .giant');
  await giant.scrollIntoViewIfNeeded();
  const g = (await giant.boundingBox())!, s = (await page.locator('.last-word').boundingBox())!;
  expect(Math.abs(g.x + g.width / 2 - width / 2)).toBeLessThanOrEqual(2);
  expect(g.y + g.height).toBeLessThanOrEqual(s.y + s.height + 1);
  const buttons = (await page.locator('.last-word .last-actions').boundingBox())!;
  expect(g.y).toBeGreaterThanOrEqual(buttons.y + buttons.height + 16);
});

test('the back-to-top button hides at the top and appears after scrolling', async ({page}) => {
  await page.goto('');
  const top = page.locator('.to-top');
  await expect(top).toBeHidden();
  await page.mouse.wheel(0, 1600);
  await expect(top).toBeVisible();
  expect(await top.evaluate(el => getComputedStyle(el).position)).toBe('fixed');
});

test('every footer link reacts to hover, and the small print is readable', async ({page}) => {
  await page.goto('');
  const links = page.locator('.footer-top a:not(.logo)');
  for (const link of (await links.all()).slice(0, 6)) {
    await link.scrollIntoViewIfNeeded();
    const before = await link.evaluate(el => getComputedStyle(el).color);
    await link.hover();
    await expect.poll(() => link.evaluate(el => getComputedStyle(el).color)).not.toBe(before);
  }
  for (const el of await page.locator('.footer-bottom > *').all()) expect(parseFloat(await el.evaluate(e => getComputedStyle(e).fontSize))).toBeGreaterThanOrEqual(15);
});

test('every page below the home page has a way back to Citely', async ({page}) => {
  for (const route of ['how-it-works/', 'features/document-chat/', 'blog/', 'blog/calculations-in-chat/', 'faq/', 'documentation/', 'about/']) {
    await page.goto(route);
    await expect(page.getByRole('link', {name: 'Back to Citely'}), route).toHaveAttribute('href', /\/$/);
  }
});

test('a guide has chapters that follow the reader, and a reading progress bar', async ({browser, baseURL}) => {
  const page = await motion(browser, baseURL);
  await page.goto('blog/calculations-in-chat/');
  const chapters = page.locator('.article-layout aside a[href^="#section-"]');
  await expect(chapters).toHaveCount(5);
  await page.locator('#section-3').scrollIntoViewIfNeeded(); await page.waitForTimeout(500);
  await expect(chapters.nth(3)).toHaveAttribute('aria-current', 'true');
  expect(parseFloat(await page.locator('.read-progress').evaluate(el => getComputedStyle(el).transform.split(',')[0].replace('matrix(', '')))).toBeGreaterThan(.2);
  await page.close();
});

test('the privacy index keeps each number on one line with its heading', async ({page}) => {
  await page.setViewportSize({width: 1100, height: 900});
  await page.goto('privacy/');
  for (const n of await page.locator('.policy-index li span').all()) expect((await n.boundingBox())!.height).toBeLessThan(26);
});

test('drawn journal covers fill their card with no coloured frame around them', async ({page}) => {
  await page.goto('blog/');
  for (const art of await page.locator('.article-art:has(.art-cover)').all()) {
    const [outer, inner] = await Promise.all([art.boundingBox(), art.locator('.art-cover').boundingBox()]);
    expect(Math.round(outer!.width - inner!.width)).toBeLessThanOrEqual(2);
  }
});

// Owner review, 2026-12-13 (second pass).
test('the hero does not jump while the headline resolves: the words keep their width and nothing below moves', async ({browser, baseURL}) => {
  const page = await motion(browser, baseURL);
  await page.goto('');
  await page.waitForSelector('.original-hero h1');
  // Layout positions (offsets), not painted ones: the rise-in animations move things on purpose; a reflow is the glitch.
  const sample = () => page.evaluate(() => ({h1: (document.querySelector('.original-hero h1') as HTMLElement).offsetHeight,
    p: (document.querySelector('.hero-copy > p') as HTMLElement).offsetTop, stage: (document.querySelector('.hero-stage') as HTMLElement).offsetTop}));
  const seen = new Set<string>();
  for (let i = 0; i < 30; i++) { seen.add(JSON.stringify(await sample())); await page.waitForTimeout(100); }
  expect([...seen].length).toBe(1);
  await page.close();
});


// The hero's guided demo (owner, 2026-12-13): sample files, five steps, each done by the visitor or, after a pause, by itself.
const guide = (page: any) => page.locator('.guided-demo');
const step = (page: any) => guide(page).getAttribute('data-step');

test('the guided demo walks a visitor through Citely with sample files, one click at a time', async ({page}) => {
  await page.goto('');
  await expect(guide(page)).toHaveAttribute('data-step', 'upload');
  await expect(guide(page).locator('.gd-hint')).toContainText('Upload');
  await guide(page).getByRole('button', {name: 'Upload sample files'}).click();
  await expect(guide(page)).toHaveAttribute('data-step', 'ask');
  await expect(guide(page).locator('.gd-files li')).toHaveCount(3);
  await guide(page).getByRole('button', {name: 'How many rain barrels do we need?'}).click();
  await expect(guide(page)).toHaveAttribute('data-step', 'open');
  await expect(guide(page).locator('.gd-answer')).toContainText('six rain barrels');
  await guide(page).getByRole('button', {name: /Garden proposal\.pdf · p\. 3/}).click();
  await expect(guide(page)).toHaveAttribute('data-step', 'highlight');
  await expect(guide(page).locator('.gd-viewer')).toContainText('Install six rain barrels by the shed.');
  await guide(page).getByRole('button', {name: 'Highlight and add a note'}).click();
  await expect(guide(page)).toHaveAttribute('data-step', 'calculate');
  await expect(guide(page).locator('.gd-note')).toBeVisible();
  await guide(page).getByRole('button', {name: 'What’s left for seeds after barrels and signs?'}).click();
  await expect(guide(page)).toHaveAttribute('data-step', 'done');
  await expect(guide(page)).toContainText('$1,200');
  await expect(guide(page).getByRole('link', {name: /Sign up/})).toBeVisible();
  await guide(page).getByRole('button', {name: 'Start again'}).click();
  await expect(guide(page)).toHaveAttribute('data-step', 'upload');
});

test('if the visitor waits, each step does itself after a few seconds, and the page never scrolls', async ({page}) => {
  await page.clock.install();
  await page.goto('');
  const y = await page.evaluate(() => scrollY);
  await expect(guide(page)).toHaveAttribute('data-step', 'upload');
  await page.clock.runFor(8000);
  await expect(guide(page)).toHaveAttribute('data-step', 'upload');      // not before its time
  await page.clock.runFor(1500);
  await expect(guide(page)).toHaveAttribute('data-step', 'ask');
  await page.clock.runFor(9500);
  await expect(guide(page)).toHaveAttribute('data-step', 'open');
  expect(await page.evaluate(() => scrollY)).toBe(y);
});

test('a double click, or a click as the timer fires, moves the demo on by one step only', async ({page}) => {
  await page.goto('');
  await guide(page).getByRole('button', {name: 'Upload sample files'}).dblclick();
  await expect(guide(page)).toHaveAttribute('data-step', 'ask');
  await page.waitForTimeout(300);
  expect(await step(page)).toBe('ask');
});

test('the demo’s buttons look like buttons, and its screens stay light in dark mode', async ({page}) => {
  await page.addInitScript(() => localStorage.setItem('citely-modernist-mode', 'dark'));
  await page.goto('');
  const upload = guide(page).getByRole('button', {name: 'Upload sample files'});
  expect(await upload.evaluate((el: Element) => getComputedStyle(el).backgroundColor)).toBe('rgb(235, 80, 61)');
  expect(await page.locator('.gd-body').evaluate(el => getComputedStyle(el).backgroundColor)).toBe('rgb(255, 255, 255)');
});

test('the closing keeps its sunrise and motif, and fades into the footer with no hard line, below the logo', async ({page}) => {
  await page.goto('');
  const last = page.locator('.last-word');
  await last.scrollIntoViewIfNeeded();
  expect(await page.locator('.original-plus .footer').evaluate(el => getComputedStyle(el).borderTopWidth)).toBe('0px');
  expect(await last.locator('.sunrise').evaluate(el => getComputedStyle(el).backgroundImage)).toContain('paper-field');
  const fade = await last.evaluate(el => { const s = getComputedStyle(el, '::after'); return {image: s.backgroundImage, height: parseFloat(s.height)}; });
  expect(fade.image).toContain('linear-gradient');
  const logo = (await last.locator('.giant').boundingBox())!, box = (await last.boundingBox())!;
  expect(logo.y + logo.height).toBeLessThanOrEqual(box.y + box.height - fade.height);
});

test('the demo’s countdown runs only while the demo is on screen', async ({page}) => {
  await page.clock.install();
  await page.goto('');
  await page.evaluate(() => scrollTo(0, 6000));
  await expect(guide(page)).toHaveAttribute('data-seen', 'false');
  await page.clock.runFor(30000);
  await expect(guide(page)).toHaveAttribute('data-step', 'upload');
  await guide(page).scrollIntoViewIfNeeded();
  await expect(guide(page)).toHaveAttribute('data-seen', 'true');
  await page.clock.runFor(9500);
  await expect(guide(page)).toHaveAttribute('data-step', 'ask');
});

// The statement's proof: the real workspace, captured from the demo with sample files (scripts/capture-format-tour.mjs).
const tour = (page: any) => page.locator('.statement .format-tour');

test('the statement shows the real workspace for each format: tabs for PDF, Word, Excel and PowerPoint', async ({page}) => {
  await page.goto('');
  await expect(page.locator('.statement > p')).toHaveText('Every answer comes with its receipt: the exact page, slide or cell it was read from.');
  await expect(page.locator('.ws-demo')).toHaveCount(0);
  const tabs = tour(page).getByRole('tab');
  await expect(tabs).toHaveText(['PDF', 'Word', 'Excel', 'PowerPoint']);
  await expect(tabs.first()).toHaveAttribute('aria-selected', 'true');
  const shot = () => tour(page).locator('[role=tabpanel] img.theme-light');
  await expect(shot()).toHaveAttribute('src', /tour-pdf-light\.jpg$/);
  await expect(tour(page).locator('[role=tabpanel] img.theme-dark')).toHaveAttribute('src', /tour-pdf-dark\.jpg$/);
  await tabs.nth(2).click();
  await expect(shot()).toHaveAttribute('src', /tour-excel-light\.jpg$/);
  await expect(tour(page).locator('[role=tabpanel]')).toContainText('Cash flow model.xlsx');
  for (const img of await tour(page).locator('img').all()) await expect(img).toHaveAttribute('loading', 'lazy');
  await expect(tour(page).getByRole('link', {name: /Open the live demo/})).toHaveAttribute('href', /demo\.html$/);
});

test('the format tour moves on by itself only while it is on screen, and holds under the pointer', async ({browser, baseURL}) => {
  const page = await motion(browser, baseURL);
  await page.clock.install();
  await page.goto('');
  const selected = () => tour(page).locator('[role=tab][aria-selected=true]').textContent();
  await page.clock.runFor(12000);
  expect(await selected()).toBe('PDF');                                   // not yet seen: it waits
  await tour(page).scrollIntoViewIfNeeded();
  await expect(tour(page)).toHaveAttribute('data-seen', 'true');
  await page.clock.runFor(6500);
  await expect.poll(selected).toBe('Word');
  await tour(page).hover();
  await page.clock.runFor(13000);
  expect(await selected()).toBe('Word');
  await page.close();
});

test('every format capture exists in light and dark, and none is heavy', async ({request}) => {
  for (const f of ['pdf', 'word', 'excel', 'slides']) for (const t of ['light', 'dark']) {
    const r = await request.get(`original/assets/product-screenshots/tour-${f}-${t}.jpg`);
    expect(r.status(), f + t).toBe(200);
    expect((await r.body()).length, f + t).toBeLessThan(200_000);
  }
});
