import {test, expect} from '@playwright/test';
import {readdirSync, readFileSync, statSync} from 'node:fs';
import {join} from 'node:path';
import {mockApi, signedIn} from './mock-api';

const loader = (page: any) => page.locator('[data-citely-loader]');

test('the workspace opens under the loader, which finishes and reveals it', async ({page}) => {
  const errors: string[] = []; page.on('pageerror', e => errors.push(e.message));
  await signedIn(page);
  await mockApi(page, {delayMs: {'/state/catalog': 1200}});
  await page.goto('studio.html?space=org');
  await expect(loader(page)).toBeVisible();
  await expect(loader(page)).toHaveAttribute('aria-busy', 'true');
  await expect(loader(page)).toHaveAttribute('data-ready', 'false');
  // Ready: the workspace is drawn underneath, then the loader fades away.
  await expect(page.locator('#file-search')).toBeVisible({timeout: 10000});
  await expect(loader(page)).toHaveCount(0, {timeout: 5000});
  await page.locator('#file-search').click();                       // nothing left on top of it
  expect(errors).toEqual([]);
});

test('with full motion the animation plays and still ends in the workspace', async ({browser}) => {
  const page = await browser.newPage({reducedMotion: 'no-preference', viewport: {width: 1280, height: 900}});
  const errors: string[] = []; page.on('pageerror', e => errors.push(e.message));
  await signedIn(page);
  await mockApi(page, {delayMs: {'/state/catalog': 1500}});
  await page.goto('studio.html?space=org');
  await expect(loader(page)).toBeVisible();
  // GSAP is running: the card has faded in (inline opacity set by the timeline).
  await expect.poll(() => page.locator('.rc-card').evaluate((el: SVGElement) => Number(getComputedStyle(el).opacity))).toBeGreaterThan(0.5);
  await expect(page.locator('#file-search')).toBeVisible({timeout: 10000});
  await expect(loader(page)).toHaveCount(0, {timeout: 6000});
  expect(errors).toEqual([]);
  await page.close();
});

test('opening a document shows the loader until it has loaded, then reveals it', async ({page}) => {
  await signedIn(page);
  await mockApi(page, {delayMs: {'/documents/doc1/pages': 1500}});
  await page.goto('studio.html?space=org');
  await expect(page.locator('#file-search')).toBeVisible();
  await expect(loader(page)).toHaveCount(0);
  await page.locator('button.lx-name[data-open="doc1"]').click();
  await expect(loader(page)).toHaveAttribute('data-citely-loader', 'document');
  await expect(page.locator('.doc-title span:last-child')).toHaveText('Alpha report.txt');
  await expect(loader(page)).toHaveCount(0, {timeout: 6000});
});

test('the loader follows the dark theme', async ({page}) => {
  await signedIn(page);
  await page.addInitScript(() => localStorage.setItem('citely-modernist-mode', 'dark'));
  await mockApi(page, {delayMs: {'/state/catalog': 1500}});
  await page.goto('studio.html?space=org');
  await expect(loader(page)).toHaveClass(/crl-dark/);
  const bg = await loader(page).evaluate((el: HTMLElement) => getComputedStyle(el).backgroundColor);
  expect(bg).toBe('rgb(31, 31, 29)');
});

test('signing in: the loader plays on the way to the workspace and ends there', async ({page}) => {
  await mockApi(page, {delayMs: {'/state/catalog': 800}});
  await page.goto('signin/?mode=signin');
  await page.locator('#email').fill('person@example.com');
  await page.locator('#password').fill('Correct-horse-1');
  await page.locator('button.submit-button').click();
  await page.waitForURL(/studio\.html/, {timeout: 15000});
  await expect(page.locator('#file-search')).toBeVisible({timeout: 10000});
  await expect(loader(page)).toHaveCount(0, {timeout: 5000});
});

test('the review screen opens under the loader', async ({page}) => {
  await signedIn(page);
  await mockApi(page, {account: {status: 'pending'}, delayMs: {'/me': 800}});
  await page.goto('review/');
  await expect(loader(page)).toHaveAttribute('data-citely-loader', 'review');
  await expect(page.getByRole('heading', {name: 'Your account is under review.'})).toBeVisible();
  await expect(loader(page)).toHaveCount(0, {timeout: 5000});
});

test('marketing pages open instantly, with no loader', async ({page}) => {
  for (const path of ['', 'privacy/', 'how-it-works/', 'try-demo/']) {
    await page.goto(path);
    await page.waitForLoadState('networkidle');
    await expect(loader(page), path || 'landing').toHaveCount(0);
  }
});

test('a server that stays down: after a quiet retry, a plain error with Try again', async ({page}) => {
  await page.clock.install();
  await signedIn(page);
  const api = await mockApi(page, {readySequence: [503]});
  await page.goto('studio.html?space=org');
  await expect(loader(page)).toBeVisible();
  const alert = loader(page).getByRole('alert');
  // The first seconds of retrying show nothing but the loader.
  await page.clock.runFor(10_000);
  await expect(alert).toBeHidden();
  for (let i = 0; i < 30 && !(await alert.isVisible()); i++) { await page.clock.runFor(2_000); await page.waitForTimeout(20); }
  await expect(alert).toContainText("Citely's server isn't answering right now. Please try again in a minute.");
  await expect(page.locator('body')).not.toContainText(/wak|cold start/i);
  expect(api.log.filter(r => r.path === '/health').length).toBeGreaterThan(3);   // it did retry, with backoff
  // Back up: Try again reloads and opens the workspace.
  await page.clock.resume();
  await mockApi(page);
  await loader(page).getByRole('button', {name: 'Try again'}).click();
  await expect(page.locator('#file-search')).toBeVisible({timeout: 10000});
});

test('the built site says nothing about waking a server', () => {
  const root = join(__dirname, '..', '..', 'out');
  const hits: string[] = [];
  const walk = (dir: string) => {
    for (const name of readdirSync(dir)) {
      const p = join(dir, name);
      if (statSync(p).isDirectory()) { if (!['demo-files', 'fonts', 'viewers'].includes(name)) walk(p); continue; }
      if (!/\.(html|js|css|txt|json)$/.test(name)) continue;
      const m = readFileSync(p, 'utf8').match(/waking|wake up|wake-up|cold start|connecting to the server|seconds to wake/i);
      if (m) hits.push(`${p.slice(root.length)}: ${m[0]}`);
    }
  };
  walk(root);
  expect(hits).toEqual([]);
});

test('no page is prerendered with its loader twice', () => {
  // A Suspense boundary that React streams leaves a hidden second copy of its content
  // (id="S:0") beside the visible one until hydration clears it; the loader must not be in it.
  const root = join(__dirname, '..', '..', 'out');
  const bad: string[] = [];
  const walk = (dir: string) => {
    for (const name of readdirSync(dir)) {
      const p = join(dir, name);
      if (statSync(p).isDirectory()) { if (!['demo-files', 'fonts', 'viewers', '_next'].includes(name)) walk(p); continue; }
      if (!name.endsWith('.html')) continue;
      const html = readFileSync(p, 'utf8');
      const loaders = (html.match(/data-citely-loader=/g) || []).length;
      if (loaders > 1) bad.push(`${p.slice(root.length)}: ${loaders} loaders`);
      if (loaders && /id="S:\d+"/.test(html)) bad.push(`${p.slice(root.length)}: a loader beside a streamed Suspense copy`);
    }
  };
  walk(root);
  expect(bad).toEqual([]);
});
