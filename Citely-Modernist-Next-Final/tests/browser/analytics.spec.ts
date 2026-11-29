import {test, expect, Page, BrowserContext} from '@playwright/test';
import {mockApi, markDocument, isSameDocument} from './mock-api';

/** Cloudflare Web Analytics (lib/beacon.mjs). The test build carries a made-up site token (ci.yml), so the
 *  loader runs as in prod; the script itself never comes from Cloudflare here. A stand-in answers instead,
 *  reporting the way Cloudflare's script does (checked against beacon.min.js 2026.10.1): the address on load,
 *  every pushState, back and forward, Navigation API moves within the page (a move to a new page is left to that
 *  page, as the real script does), and the address again when the page is hidden.
 *  Unlike the real one it keeps the query string, so a leak of one shows up here too. */
const STAND_IN = `(() => {
  window.__beacon = true;
  const report = (u) => { const a = new URL(u, location.href); fetch('https://cloudflareinsights.com/cdn-cgi/rum', {method: 'POST', keepalive: true, body: a.pathname + a.search}); };
  report(location.href);
  const push = history.pushState;
  history.pushState = function (s, t, u) { if (u != null) report(u); return push.apply(this, arguments); };
  addEventListener('popstate', () => report(location.href));
  if (window.navigation) navigation.addEventListener('navigate', (e) => { if (e.destination.sameDocument) report(e.destination.url); });
  document.addEventListener('visibilitychange', () => { if (document.visibilityState === 'hidden') report(location.href); });
})();`;

const port = process.env.PREVIEW_PORT || '4175';
const withConsent = (analytics: boolean | null) => ({cookies: [], origins: analytics === null ? [] :
  [{origin: `http://127.0.0.1:${port}`, localStorage: [{name: 'citely.consent', value: JSON.stringify({v: 1, analytics, at: '2026-01-01T00:00:00.000Z'})}]}]});

/** Every address the stand-in reported, and every time the script was asked for, in this context. */
async function watch(context: BrowserContext) {
  const reported: string[] = [], loads: string[] = [];
  await context.route('https://static.cloudflareinsights.com/**', r => { loads.push(r.request().url()); return r.fulfill({contentType: 'text/javascript', body: STAND_IN}); });
  await context.route('https://cloudflareinsights.com/**', r => { reported.push(r.request().postData() || ''); return r.fulfill({status: 204}); });
  await context.route(/127\.0\.0\.1:8000/, r => r.fulfill({status: 503, body: '{}'}));
  return {reported, loads};
}
const counting = (page: Page) => expect.poll(() => page.evaluate(() => (window as any).__beacon === true),
  {message: 'the counter never ran: build with NEXT_PUBLIC_CF_BEACON_TOKEN set, as ci.yml does'}).toBe(true);
const beaconTags = (page: Page) => page.locator('script[data-cf-beacon]');
const hide = (page: Page) => page.evaluate(() => {
  Object.defineProperty(document, 'visibilityState', {value: 'hidden', configurable: true});
  document.dispatchEvent(new Event('visibilitychange'));
});

test.describe('without a yes to analytics', () => {
  for (const [name, analytics] of [['no choice yet', null], ['essential only', false]] as const) {
    test.describe(name, () => {
      test.use({storageState: withConsent(analytics)});
      test('the counter never loads', async ({page, context}) => {
        const {loads, reported} = await watch(context);
        for (const path of ['', 'faq/', 'signin/']) {
          await page.goto(path);
          await page.waitForTimeout(300);
          await expect(beaconTags(page)).toHaveCount(0);
        }
        expect(loads).toEqual([]);
        expect(reported).toEqual([]);
      });
    });
  }
});

test.describe('after accepting analytics', () => {
  test.use({storageState: withConsent(true)});

  test('a public page loads the counter once and it counts that page', async ({page, context}) => {
    const {loads, reported} = await watch(context);
    await page.goto('faq/');
    await counting(page);
    await expect(beaconTags(page)).toHaveCount(1);
    expect(loads).toHaveLength(1);
    await expect.poll(() => reported).toContain('/dev/faq/');
  });

  test('following a link to a private page is a full page load, and the private page is never reported', async ({page, context}) => {
    const {reported} = await watch(context);
    await page.goto('signin/');
    await counting(page);
    await markDocument(page);
    await page.locator('a[href*="forgot-password"]').click();
    await page.waitForURL(/forgot-password/);
    await expect(page.getByRole('link', {name: 'Back to sign in'})).toBeVisible();
    expect(await isSameDocument(page)).toBe(false);
    await expect(beaconTags(page)).toHaveCount(0);
    await hide(page);
    await page.waitForTimeout(300);
    expect(reported.filter(r => !r.startsWith('/dev/signin/'))).toEqual([]);
  });

  test('signing in from a counted sign-in page reaches the private page without reporting it', async ({page, context}) => {
    const {reported} = await watch(context);
    await context.unroute(/127\.0\.0\.1:8000/);
    await mockApi(page, {account: {status: 'pending'}});
    await page.goto('signin/');
    await counting(page);
    await page.locator('#email').fill('person@example.com');
    await page.locator('#password').fill('Correct-horse-1');
    await page.locator('button.submit-button').click();
    await expect(page.getByRole('heading', {name: 'Your account is under review.'})).toBeVisible({timeout: 15000});
    await expect(beaconTags(page)).toHaveCount(0);
    await hide(page);
    await page.waitForTimeout(300);
    expect(reported.filter(r => !r.startsWith('/dev/signin/'))).toEqual([]);
    expect(reported.join(' ')).not.toContain('person');
  });

  test('an address carrying an email address never loads the counter', async ({page, context}) => {
    const {loads, reported} = await watch(context);
    await page.goto('signin/?mode=signup&email=person%40example.com');
    await expect(page.locator('#email')).toHaveValue('person@example.com');
    await page.waitForTimeout(500);
    await expect(beaconTags(page)).toHaveCount(0);
    expect(loads).toEqual([]);
    expect(reported).toEqual([]);
  });

  test('a page that began at a private address never loads it, even after moving to a public one', async ({page, context}) => {
    const {loads, reported} = await watch(context);
    await page.goto('forgot-password/');
    await markDocument(page);
    await page.getByRole('link', {name: 'Back to sign in'}).click();
    await page.waitForURL(/\/signin\/$/);
    expect(await isSameDocument(page)).toBe(true);
    await page.waitForTimeout(500);
    await page.goBack();
    await page.waitForURL(/forgot-password/);
    await expect(beaconTags(page)).toHaveCount(0);
    expect(loads).toEqual([]);
    expect(reported).toEqual([]);
  });

  test('moving between counted pages, including sign-up, stays in the page and keeps counting', async ({page, context}) => {
    const {reported} = await watch(context);
    await page.goto('');
    await counting(page);
    await markDocument(page);
    await page.getByRole('link', {name: /^Sign up/}).first().click();
    await page.waitForURL(/signin\/\?mode=signup/);
    expect(await isSameDocument(page)).toBe(true);
    await expect.poll(() => reported).toContain('/dev/signin/?mode=signup');
  });
});

test.describe('several open tabs', () => {
  test.use({storageState: withConsent(true)});

  test('withdrawing sends no last report as the page reloads, whatever the script tries', async ({page, context}) => {
    const {reported} = await watch(context);
    await page.goto('faq/');
    await counting(page);
    await page.evaluate(() => {
      // What a loaded script does as a page goes away: one last report, by every way it has.
      const rum = 'https://cloudflareinsights.com/cdn-cgi/rum';
      addEventListener('pagehide', () => {
        navigator.sendBeacon(rum, 'goodbye-beacon');
        fetch(rum, {method: 'POST', keepalive: true, body: 'goodbye-fetch'});
        const x = new XMLHttpRequest(); x.open('POST', rum); x.send('goodbye-xhr');
      });
    });
    const before = reported.length;
    await page.getByRole('button', {name: 'Cookie settings'}).click();
    await page.locator('[data-testid=consent-notice]').getByRole('button', {name: 'Essential only'}).click();
    await page.waitForLoadState('load');
    await page.waitForTimeout(500);
    expect(reported.slice(before)).toEqual([]);
    await expect(beaconTags(page)).toHaveCount(0);
  });

  test('withdrawing in one tab stops the counter in the other; accepting again starts it there', async ({context}) => {
    await watch(context);
    const [a, b] = [await context.newPage(), await context.newPage()];
    for (const p of [a, b]) { await p.goto(''); await counting(p); }
    await markDocument(b);
    await a.getByRole('button', {name: 'Cookie settings'}).click();
    await a.locator('[data-testid=consent-notice]').getByRole('button', {name: 'Essential only'}).click();
    await expect.poll(() => isSameDocument(b).catch(() => false)).toBe(false);   // b loaded afresh, without the script
    await b.waitForLoadState('load');
    await expect(beaconTags(b)).toHaveCount(0);
    await a.waitForLoadState('load');
    await a.getByRole('button', {name: 'Cookie settings'}).click();
    await a.locator('[data-testid=consent-notice]').getByRole('button', {name: 'Accept analytics'}).click();
    await counting(b);
    await expect(beaconTags(b)).toHaveCount(1);
  });
});

test.describe('several open tabs, before any choice', () => {
  test.use({storageState: withConsent(null)});

  test('answering the notice in one tab closes it in the others', async ({context}) => {
    await watch(context);
    const [a, b] = [await context.newPage(), await context.newPage()];
    for (const p of [a, b]) { await p.goto(''); await expect(p.locator('[data-testid=consent-notice]')).toBeVisible(); }
    await a.locator('[data-testid=consent-notice]').getByRole('button', {name: 'Essential only'}).click();
    await expect(b.locator('[data-testid=consent-notice]')).toHaveCount(0);
  });
});
