import {test, expect, Page} from '@playwright/test';

// The admin console's Content-Security-Policy (lib/csp.mjs adminCsp, written into every page by scripts/add-admin-csp.mjs).
// Runs against the admin build only: `npm run test:browser:admin`. The two environments' APIs are the build's own addresses
// (https://api.citelyapp.tech and https://dev-api.citelyapp.tech), answered here by the test, so no real server is touched.

const ADMIN = 'citelyapp.tech@gmail.com';
const SECTIONS = ['Overview', 'Pending review', 'Demo requests', 'Users', 'Activity', 'Traffic', 'Limits', 'Safety', 'Samples', 'Database', 'Server'];
const LIMITS = {enabled: true, uploads: 3, questions: 5, period: 'total', daily_uploads: 3, daily_questions: 10, max_upload_mb: 10, max_pages: 200};
const day = (back: number) => new Date(Date.now() - back * 86400000).toISOString().slice(0, 10);

async function watch(page: Page) {
  const errors: string[] = [];
  page.on('pageerror', e => errors.push(e.message));
  await page.addInitScript(() => {
    (window as any).__violations = [];
    document.addEventListener('securitypolicyviolation', e => (window as any).__violations.push(`${e.violatedDirective} ${e.blockedURI}`));
  });
  return errors;
}
const violations = (page: Page) => page.evaluate(() => (window as any).__violations as string[]);

async function signedInConsole(page: Page) {
  await page.addInitScript(() => {
    for (const id of ['prod', 'dev']) { sessionStorage.setItem(`citely.admin.${id}.signedin`, '1'); localStorage.setItem(`citely.admin.${id}.email`, 'citelyapp.tech@gmail.com'); }
  });
  await page.route(/https:\/\/(dev-)?api\.citelyapp\.tech\//, route => {
    const path = new URL(route.request().url()).pathname;
    const json = (data: any, status = 200) => route.fulfill({status, contentType: 'application/json', body: JSON.stringify(data),
      headers: {'access-control-allow-origin': route.request().headers()['origin'] || '*', 'access-control-allow-credentials': 'true'}});
    if (route.request().method() === 'OPTIONS') return json({});
    if (path === '/health') return json({status: 'ok'});
    if (path === '/admin/overview') return json({users: {total: 12, members: 10, by_status: {approved: 10, pending: 1, declined: 0, suspended: 0}, new_24h: 0, new_7d: 1,
      online_now: 1, active_24h: 2, documents: 3, questions: 12, demo_requests_pending: 0, demo_requests_total: 0},
      per_day: Array.from({length: 14}, (_, i) => ({day: day(13 - i), uploads: 0, questions: 0, signups: 0, requests: 1, errors: 0})),
      limits: {enabled: true, period: 'total', uploads_per_account: 3, questions_per_account: 5, uploads_per_day: 200, questions_per_day: 1000, max_upload_mb: 50, max_pages: 300}, usage_today: {upload: 0, question: 0}});
    if (path === '/admin/database') return json({database: {engine: 'PostgreSQL', bytes: 1_200_000, modified_at: new Date().toISOString(), tables: {users: 10, events: 40}},
      storage: {areas: {originals: {bytes: 9_000_000, files: 3}}, disk: {total_bytes: 100e9, used_bytes: 1e9, free_bytes: 99e9}, measured_at: new Date().toISOString(), refresh_error: null},
      vectors: {collection: 'chunks', status: 'green', points: 420}});
    if (path === '/admin/notifications') return json({detail: 'Not Found'}, 404);       // an older server: the console shows nothing
    if (path === '/admin/plans') return json([{id: 'free', name: 'Free', visible: true, sort_order: 10,
      values: {uploads: 10, storage_mb: 100, credits_per_day: 400}}]);
    if (path === '/admin/limits') return json({limits: LIMITS, defaults: LIMITS, saved: false, max_upload_mb_cap: 50});
    if (path === '/admin/safety') return json({budget: {configured: true, state: 'warning', since: new Date().toISOString(), warning_percent: 80, pause_percent: 95, day_percent: 84, month_percent: 30},
      switches: [{scope_kind: 'all_free', scope_id: '', label: 'Free', reason: 'spike', changed_by: 'citelyapp.tech@gmail.com', changed_at: new Date().toISOString()}],
      keys: [{name: 'azure_openai', label: 'Azure OpenAI key', rotated_on: null, age_days: null, overdue: true}], features: [], plans: []});
    if (path === '/admin/users') return json({total: 0, items: []});
    if (path === '/admin/events' || path === '/admin/demo-requests' || path === '/admin/samples') return json({items: []});
    if (path === '/admin/server') return json({status: 'up', readiness: 'ready', dependencies: {qdrant: {state: 'up'}}, started_at: new Date().toISOString(), uptime_seconds: 3700,
      version: 'abc1234', commit: 'abc1234def', revision: 'r1', cold_starts_7d: 0, cold_starts_24h: 0, average_startup_ms: 9500,
      requests_since_start: {requests: 120, errors: 0}, errors_24h: 0, country_lookup: {loaded: true}, python: '3.11.9', memory_peak_mb: 812});
    if (path === '/admin/uptime') return json({configured: false, monitors: []});
    if (path === '/admin/traffic') return json({configured: false, missing: ['CLOUDFLARE_ANALYTICS_TOKEN'], host: 'citelyapp.tech', days: 14});
    return json({detail: 'Not Found'}, 404);
  });
}

test('every admin page carries a policy that allows no inline script and no eval, with hashes for its own scripts', async ({page}) => {
  await signedInConsole(page);
  await page.goto('./#prod/overview');
  const policy = (await page.locator('meta[http-equiv="Content-Security-Policy"]').getAttribute('content')) || '';
  const script = policy.split(';').map(d => d.trim()).find(d => d.startsWith('script-src')) || '';
  expect(script).toMatch(/^script-src 'self' 'sha256-/);
  expect(script).not.toMatch(/unsafe-(inline|eval)/);
  expect(policy).toContain("object-src 'none'");
  expect(policy).toContain("connect-src 'self' https://api.citelyapp.tech https://dev-api.citelyapp.tech");
});

test('injected script is blocked and reported on the admin page', async ({page}) => {
  await watch(page);
  await signedInConsole(page);
  await page.goto('./#prod/overview');
  await expect(page.getByRole('navigation', {name: 'Sections'})).toBeVisible();
  await page.evaluate(() => {
    const host = document.createElement('div');
    host.innerHTML = '<img src="x" onerror="window.__breach=1">';
    document.body.appendChild(host);
    const s = document.createElement('script'); s.textContent = 'window.__breach=1'; document.body.appendChild(s);
  });
  await page.waitForTimeout(400);
  expect(await page.evaluate(() => (window as any).__breach)).toBeUndefined();
  expect((await violations(page)).length).toBeGreaterThan(0);
});

test('every admin section opens with no policy violation, and no inline script appears that the policy did not list', async ({page}) => {
  const errors = await watch(page);
  await signedInConsole(page);
  await page.goto('./#prod/overview');
  const nav = page.getByRole('navigation', {name: 'Sections'});
  await expect(nav).toBeVisible();
  for (const name of SECTIONS) {
    await nav.getByRole('button', {name}).click();
    await page.waitForTimeout(250);
  }
  await page.getByRole('navigation', {name: 'Environment'}).getByRole('button', {name: 'Dev'}).click();
  await page.waitForTimeout(400);
  expect(await violations(page)).toEqual([]);
  expect(errors).toEqual([]);
  // hash drift: every inline script now in the page (after navigation) must be one the policy lists
  const unlisted = await page.evaluate(async () => {
    const policy = document.querySelector('meta[http-equiv="Content-Security-Policy"]')!.getAttribute('content') || '';
    const out: string[] = [];
    for (const s of Array.from(document.querySelectorAll('script:not([src])'))) {
      if ((s.getAttribute('type') || 'text/javascript') !== 'text/javascript' && s.getAttribute('type') !== 'module') continue;
      const bytes = new TextEncoder().encode(s.textContent || '');
      const hash = btoa(String.fromCharCode(...new Uint8Array(await crypto.subtle.digest('SHA-256', bytes))));
      if (!policy.includes(`'sha256-${hash}'`)) out.push((s.textContent || '').slice(0, 60));
    }
    return out;
  });
  expect(unlisted).toEqual([]);
});

test('the sign-in page loads no third-party script (Google sign-in is a redirect, not a script)', async ({page}) => {
  const errors = await watch(page);
  const external: string[] = [];
  page.on('request', r => { if (r.resourceType() === 'script' && !r.url().startsWith('http://127.0.0.1')) external.push(r.url()); });
  await page.route(/https:\/\/(dev-)?api\.citelyapp\.tech\//, route => route.fulfill({status: 401, contentType: 'application/json', body: '{"detail":"Not authenticated"}',
    headers: {'access-control-allow-origin': route.request().headers()['origin'] || '*', 'access-control-allow-credentials': 'true'}}));
  await page.goto('./#prod/overview');
  await expect(page.getByLabel('Email')).toBeVisible();
  await page.waitForTimeout(500);
  expect(external).toEqual([]);
  expect(await violations(page)).toEqual([]);
  expect(errors).toEqual([]);
});

test('Limits on the dedicated admin console opens the Free plan and sends the shared reset reason', async ({page}) => {
  await signedInConsole(page);
  const sent: unknown[] = [];
  await page.route('https://api.citelyapp.tech/admin/limits/reset-today', route => {
    const origin = route.request().headers()['origin'];
    const headers = {'access-control-allow-origin': origin, 'access-control-allow-credentials': 'true',
      'access-control-allow-headers': 'content-type,x-citely-client'};
    if (route.request().method() === 'OPTIONS') return route.fulfill({status: 204, headers});
    sent.push(route.request().postDataJSON());
    return route.fulfill({status: 200, headers, json: {cleared: {question: 100, upload: 0}, shared: {}}});
  });
  await page.goto('./#prod/overview');
  await page.getByRole('navigation', {name: 'Sections'}).getByRole('button', {name: 'Limits'}).click();
  const free = page.getByRole('region', {name: 'Plan Free'});
  await free.getByRole('button', {name: 'Edit Free'}).click();
  await expect(free.getByLabel('Credits per 5 hours')).toHaveValue('400');
  page.once('dialog', dialog => dialog.accept('Correct today’s total'));
  await page.getByRole('button', {name: "Clear today's shared count"}).click();
  await expect.poll(() => sent).toEqual([expect.objectContaining({reason: 'Correct today’s total'})]);
});
