import {test, expect, Page} from '@playwright/test';

/** Switching environments in the admin console (admin.citelyapp.tech has
 *  Prod and Dev). The test build has no NEXT_PUBLIC_ADMIN_ENVS, so the two
 *  environments are handed to the page the way an unset build variable is
 *  read in the browser (Next's process.env falls back to window.process).
 *  Each environment's API is mocked on its own port, with its own data and
 *  a controllable response time. */

const ADMIN = 'citelyapp.tech@gmail.com';
const ENVS = [{id: 'prod', name: 'Prod', site: 'https://citelyapp.tech', api: 'http://127.0.0.1:8000'},
  {id: 'dev', name: 'Dev', site: 'https://dev.citelyapp.tech', api: 'http://127.0.0.1:8001'}];
const MEMBERS: Record<string, number> = {prod: 120, dev: 7};
const day = (back: number) => new Date(Date.now() - back * 86400000).toISOString().slice(0, 10);

type Call = {env: string; path: string; at: number; client?: string; method?: string};

async function twoEnvironments(page: Page, signedInto = ['prod', 'dev']) {
  await page.addInitScript(([envs, signed]) => {
    (window as any).process = {env: {NEXT_PUBLIC_ADMIN_ENVS: envs}};
    for (const id of signed as string[]) { sessionStorage.setItem(`citely.admin.${id}.signedin`, '1');   // prod and dev hold the session in the cookie: the console keeps only this flag
     localStorage.setItem(`citely.admin.${id}.email`, 'citelyapp.tech@gmail.com'); }
  }, [JSON.stringify(ENVS), signedInto]);
  const log: Call[] = [];
  const signed = new Set(signedInto);
  const delay: Record<string, number> = {prod: 0, dev: 0};
  await page.route(/127\.0\.0\.1:800[01]/, async route => {
    const url = new URL(route.request().url()), env = url.port === '8001' ? 'dev' : 'prod', path = url.pathname;
    log.push({env, path, at: Date.now(), client: route.request().headers()['x-citely-client'], method: route.request().method()});
    if (delay[env]) await new Promise(r => setTimeout(r, delay[env]));
    const json = (data: any, status = 200) => route.fulfill({status, contentType: 'application/json', headers: {'access-control-allow-origin': route.request().headers()['origin'] || '*', 'access-control-allow-credentials': 'true'}, body: JSON.stringify(data)})
      .catch(() => { /* the page went away while this answer was held back */ });
    if (path === '/health') return json({status: 'ok'});
    if (path === '/auth/login') return json({access_token: null, email: ADMIN, status: 'approved', code_required: true, ticket: `ticket-${env}`, sent_to: 'c••••@gmail.com'});
    if (path === '/auth/login-code') { signed.add(env); return json({access_token: null, email: ADMIN, status: 'approved'}); }
    if (path === '/admin/session/logout') { if (!signed.delete(env)) return json({detail: 'Not authenticated'}, 401); return json({signed_out: true}); }
    if (path.startsWith('/admin/') && !signed.has(env)) return json({detail: 'Not authenticated'}, 401);
    if (path === '/admin/overview') return json({users: {total: MEMBERS[env] + 2, members: MEMBERS[env], by_status: {approved: MEMBERS[env], pending: 1, declined: 0, suspended: 0},
      new_24h: 0, new_7d: 1, online_now: 1, active_24h: 2, documents: 3, questions: 12, demo_requests_pending: 0, demo_requests_total: 0},
      per_day: Array.from({length: 14}, (_, i) => ({day: day(13 - i), uploads: 0, questions: 0, signups: 0, requests: 1, errors: 0})),
      limits: {enabled: true, period: 'total', uploads_per_account: 3, questions_per_account: 5, uploads_per_day: 200, questions_per_day: 1000, max_upload_mb: 50, max_pages: 300}, usage_today: {upload: 0, question: 0}});
    if (path === '/admin/database') return json({database: {engine: 'PostgreSQL', bytes: 1_200_000, modified_at: new Date().toISOString(), tables: {users: MEMBERS[env], events: 40}},
      storage: {areas: {originals: {bytes: 9_000_000, files: 3}}, disk: {total_bytes: 100e9, used_bytes: 1e9, free_bytes: 99e9}, measured_at: new Date(Date.now() - 120000).toISOString(), refresh_error: null},
      vectors: {collection: `chunks_${env}`, status: 'green', points: 420}});
    return json({detail: 'Not Found'}, 404);
  });
  return {log, delay, signed};
}

const membersTile = (page: Page) => page.locator('.adm-tile').filter({hasText: 'MEMBERS'}).locator('strong');
const envTab = (page: Page, name: string) => page.getByRole('navigation', {name: 'Environment'}).getByRole('button', {name});
const sections = (page: Page) => page.getByRole('navigation', {name: 'Sections'});

async function signIn(page: Page) {
  await page.getByLabel('Email').fill(ADMIN);
  await page.getByLabel('Password').fill('Velvet-Harbor-73x');
  await page.getByRole('button', {name: 'Sign in', exact: true}).click();
  await page.getByLabel('Sign-in code').fill('123456');
  await page.getByRole('button', {name: 'Verify and continue'}).click();
}

test('prod and dev admin sign-in stores no bearer token and cookie-authenticated calls succeed', async ({page}) => {
  await twoEnvironments(page, []);
  await page.goto('admin/#prod/overview');
  await signIn(page);
  await expect(membersTile(page)).toHaveText('120');
  await envTab(page, 'Dev').click();
  await signIn(page);
  await expect(membersTile(page)).toHaveText('7');
  const storage = await page.evaluate(() => [...Object.keys(localStorage), ...Object.keys(sessionStorage)]);
  expect(storage.filter(k => k.endsWith('.token'))).toEqual([]);
  expect(storage).toEqual(expect.arrayContaining(['citely.admin.prod.signedin', 'citely.admin.dev.signedin']));
});

test('the console has its own session: every call says it is the console, and signing out ends only that session', async ({page}) => {
  const api = await twoEnvironments(page);
  await page.goto('admin/#prod/overview');
  await expect(membersTile(page)).toHaveText('120');
  await page.getByRole('button', {name: 'Account for Prod'}).click();
  await page.getByRole('menuitem', {name: 'Sign out of Prod'}).click();
  await expect(page.getByRole('heading', {name: 'Sign in to Prod.'})).toBeVisible();
  const prod = api.log.filter(c => c.env === 'prod');
  expect(prod.filter(c => c.path === '/admin/session/logout' && c.method === 'POST')).toHaveLength(1);
  expect(prod.filter(c => c.path === '/auth/logout')).toEqual([]);               // the workspace's session is never touched
  expect(api.log.filter(c => c.client !== 'admin')).toEqual([]);
});

test('signing out after the console session already expired still ends at the sign-in screen', async ({page}) => {
  const api = await twoEnvironments(page, ['prod']);
  await page.goto('admin/#prod/overview');
  await expect(membersTile(page)).toHaveText('120');
  await page.waitForLoadState('networkidle');                // no request still on its way to meet the 401 first
  api.signed.delete('prod');                                 // the session expired on the server meanwhile
  await page.getByRole('button', {name: 'Account for Prod'}).click();
  await page.getByRole('menuitem', {name: 'Sign out of Prod'}).click();
  await expect(page.getByRole('heading', {name: 'Sign in to Prod.'})).toBeVisible();
  await expect(page.locator('.adm-problem[role=alert]')).toHaveCount(0);
});

test('switching to a prefetched environment shows its data at once, without waiting on its server', async ({page}) => {
  const api = await twoEnvironments(page);
  await page.goto('admin/#prod/overview');
  await expect(membersTile(page)).toHaveText('120');
  // Dev's overview was fetched in the background, once, and the signed-in
  // check and the Overview shared Prod's single request.
  await expect.poll(() => api.log.filter(c => c.env === 'dev' && c.path === '/admin/overview').length).toBe(1);
  expect(api.log.filter(c => c.env === 'prod' && c.path === '/admin/overview')).toHaveLength(1);
  // From here Dev's server takes 10 s to answer anything: switching must not wait for it.
  api.delay.dev = 10_000;
  const started = Date.now();
  await envTab(page, 'Dev').click();
  await expect(membersTile(page)).toHaveText('7', {timeout: 1000});
  expect(Date.now() - started).toBeLessThan(1000);
  await expect(page.locator('.adm-head .adm-label')).toContainText('DEV');
  // And back to Prod: still there.
  await envTab(page, 'Prod').click();
  await expect(membersTile(page)).toHaveText('120', {timeout: 1000});

  // A slower section: opening Database on Prod gets Dev's ready too.
  api.delay.dev = 0;
  await sections(page).getByRole('button', {name: 'Database'}).click();
  await expect(page.locator('.adm-tile').filter({hasText: 'VECTORS'})).toContainText('chunks_prod');
  await expect.poll(() => api.log.filter(c => c.env === 'dev' && c.path === '/admin/database').length).toBe(1);
  api.delay.dev = 10_000;
  await envTab(page, 'Dev').click();
  await expect(page.locator('.adm-tile').filter({hasText: 'VECTORS'})).toContainText('chunks_dev', {timeout: 1000});
  await expect(page.getByText(/Measured 2 min ago/)).toBeVisible();
});

test('nothing is fetched for an environment that is not signed in, beyond one wake-up on opening', async ({page}) => {
  const api = await twoEnvironments(page, ['prod']);
  await page.goto('admin/#prod/overview');
  await expect(membersTile(page)).toHaveText('120');
  await page.waitForTimeout(1000);
  expect(api.log.filter(c => c.env === 'dev').map(c => c.path)).toEqual(['/health']);
});

const MIN = 60_000;
const nudge = (page: Page) => page.mouse.move(200 + Math.random() * 400, 300 + Math.random() * 200);
async function pass(page: Page, minutes: number) {
  for (let m = 0; m < minutes; m++) { await page.clock.runFor(MIN); await page.waitForTimeout(20); }
}
const setVisible = (page: Page, visible: boolean) => page.evaluate(v => {
  Object.defineProperty(document, 'visibilityState', {configurable: true, get: () => (v ? 'visible' : 'hidden')});
  document.dispatchEvent(new Event('visibilitychange'));
}, visible);

test('keeps both servers awake while the console is in use, and lets them sleep when hidden or left', async ({page}) => {
  await page.clock.install();
  const api = await twoEnvironments(page);
  await page.goto('admin/#prod/overview');
  await expect(membersTile(page)).toHaveText('120');
  const count = (env: string) => api.log.filter(c => c.env === env).length;
  // Twelve minutes of use: each server hears from the console at least every
  // 3 minutes (they sleep after 5 minutes without a request).
  let prod = count('prod'), dev = count('dev');
  for (let i = 0; i < 4; i++) { await nudge(page); await pass(page, 3); }
  expect(count('prod') - prod).toBeGreaterThanOrEqual(4);
  expect(count('dev') - dev).toBeGreaterThanOrEqual(4);
  // A hidden tab sends nothing.
  await setVisible(page, false);
  prod = count('prod'); dev = count('dev');
  await pass(page, 30);
  expect([count('prod') - prod, count('dev') - dev]).toEqual([0, 0]);
  // Visible but nobody there: it stops within 10 minutes of the last input.
  await setVisible(page, true);
  await pass(page, 12);
  prod = count('prod'); dev = count('dev');
  await pass(page, 30);
  expect([count('prod') - prod, count('dev') - dev]).toEqual([0, 0]);
});

test('an environment not signed in is woken once on opening, not kept awake while the console is used', async ({page}) => {
  await page.clock.install();
  const api = await twoEnvironments(page, ['prod']);
  await page.goto('admin/#prod/overview');
  await expect(membersTile(page)).toHaveText('120');
  for (let i = 0; i < 3; i++) { await nudge(page); await pass(page, 3); }
  expect(api.log.filter(c => c.env === 'dev').map(c => c.path)).toEqual(['/health']);
  expect(api.log.filter(c => c.env === 'prod').length).toBeGreaterThanOrEqual(3);     // the one in use stays awake
});

test('a 401 inside a section signs out of that environment only: Prod shows its sign-in, Dev stays open', async ({page}) => {
  const api = await twoEnvironments(page);
  await page.goto('admin/#prod/overview');
  await expect(membersTile(page)).toHaveText('120');
  await page.waitForLoadState('networkidle');
  api.signed.delete('prod');                                 // Prod's console session expired on the server
  await sections(page).getByRole('button', {name: 'Database'}).click();
  await expect(page.getByRole('heading', {name: 'Sign in to Prod.'})).toBeVisible();
  await expect(page.getByRole('button', {name: 'Try again'})).toHaveCount(0);
  expect(await page.evaluate(() => [sessionStorage.getItem('citely.admin.prod.signedin'), sessionStorage.getItem('citely.admin.dev.signedin')])).toEqual([null, '1']);
  await envTab(page, 'Dev').click();
  await expect(page.locator('.adm-tile').filter({hasText: 'VECTORS'})).toContainText('chunks_dev');
});
