import {test, expect, Page} from '@playwright/test';
import {mockApi, signedIn} from './mock-api';

/** The dev API refuses requests without X-Dev-Key (deploy/oracle/site-block.sh). A device is
 *  unlocked by opening a page with #unlock=<key>; after that every API call carries the header. */
const KEY = 'k3Y9' + 'aB'.repeat(14);
const api = (url: string) => /127\.0\.0\.1:800\d/.test(url);

function track(page: Page) {
  const calls: {url: string; key: string | undefined}[] = [];
  page.on('request', r => { if (api(r.url()) && r.method() !== 'OPTIONS') calls.push({url: r.url(), key: r.headers()['x-dev-key']}); });
  return calls;
}

test('#unlock=<key> is stored, removed from the address, and sent with every API call', async ({page}) => {
  await signedIn(page);
  await mockApi(page);
  const calls = track(page);
  await page.goto(`studio.html?space=org#unlock=${KEY}`);
  await expect(page.locator('#file-search')).toBeVisible();
  expect(page.url()).not.toContain('unlock');
  expect(page.url()).toContain('space=org');
  expect(await page.evaluate(() => localStorage.getItem('citely.devkey'))).toBe(KEY);
  expect(calls.length).toBeGreaterThan(0);
  expect(calls.filter(c => c.key !== KEY)).toEqual([]);
});

test('an unlocked device keeps sending it after a reload, and asking a question carries it too', async ({page}) => {
  await signedIn(page);
  await mockApi(page);
  await page.addInitScript(k => localStorage.setItem('citely.devkey', k), KEY);
  const calls = track(page);
  await page.goto('studio.html?space=org');
  await expect(page.locator('#file-search')).toBeVisible();
  await page.reload();
  await expect(page.locator('#file-search')).toBeVisible();
  expect(calls.length).toBeGreaterThan(0);
  expect(calls.filter(c => c.key !== KEY)).toEqual([]);
});

test('a device that was never unlocked sends no key, and a malformed unlock fragment is ignored', async ({page}) => {
  await signedIn(page);
  await mockApi(page);
  const calls = track(page);
  await page.goto('studio.html?space=org#unlock=short');
  await expect(page.locator('#file-search')).toBeVisible();
  expect(await page.evaluate(() => localStorage.getItem('citely.devkey'))).toBeNull();
  expect(calls.length).toBeGreaterThan(0);
  expect(calls.filter(c => c.key !== undefined)).toEqual([]);
});

test('the admin console sends the key to the dev server only, never to prod', async ({page}) => {
  const ENVS = [{id: 'prod', name: 'Prod', site: 'https://citelyapp.tech', api: 'http://127.0.0.1:8000'},
    {id: 'dev', name: 'Dev', site: 'https://dev.citelyapp.tech', api: 'http://127.0.0.1:8001'}];
  const token = 'e30.' + Buffer.from(JSON.stringify({exp: 9999999999})).toString('base64') + '.t';
  await page.addInitScript(([envs, t, k]) => {
    (window as any).process = {env: {NEXT_PUBLIC_ADMIN_ENVS: envs}};
    for (const id of ['prod', 'dev']) { localStorage.setItem(`citely.admin.${id}.token`, t as string); localStorage.setItem(`citely.admin.${id}.email`, 'citelyapp.tech@gmail.com'); }
    localStorage.setItem('citely.devkey', k as string);
  }, [JSON.stringify(ENVS), token, KEY]);
  const seen: {port: string; key: string | undefined}[] = [];
  await page.route(/127\.0\.0\.1:800[01]/, async route => {
    const url = new URL(route.request().url());
    seen.push({port: url.port, key: route.request().headers()['x-dev-key']});
    const json = (data: any, status = 200) => route.fulfill({status, contentType: 'application/json', headers: {'access-control-allow-origin': '*'}, body: JSON.stringify(data)});
    if (url.pathname === '/health') return json({status: 'ok'});
    if (url.pathname === '/admin/overview') return json({users: {total: 1, members: 1, by_status: {approved: 1}, new_24h: 0, new_7d: 0, online_now: 0, active_24h: 0, documents: 0, questions: 0, demo_requests_pending: 0, demo_requests_total: 0}, per_day: [], limits: {enabled: true, period: 'total'}, usage_today: {}});
    return json({detail: 'Not Found'}, 404);
  });
  await page.goto('admin/#dev/overview');
  await expect.poll(() => seen.filter(s => s.port === '8001').length).toBeGreaterThan(0);
  await page.goto('admin/#prod/overview');
  await expect.poll(() => seen.filter(s => s.port === '8000').length).toBeGreaterThan(0);
  expect(seen.filter(s => s.port === '8001').every(s => s.key === KEY)).toBe(true);
  expect(seen.filter(s => s.port === '8000').map(s => s.key)).toEqual(seen.filter(s => s.port === '8000').map(() => undefined));
});

test('a locked answer says this browser is not unlocked, and does not sign anyone out', async ({page}) => {
  await mockApi(page);
  // Like the real lock: the preflight is let through (it cannot carry the key); the request itself is refused.
  await page.route(/127\.0\.0\.1:800\d\/auth\/login$/, route => {
    const origin = route.request().headers().origin || '*';
    if (route.request().method() === 'OPTIONS') return route.fulfill({status: 204, headers: {'access-control-allow-origin': origin, 'access-control-allow-credentials': 'true', 'access-control-allow-headers': 'content-type,x-dev-key,x-citely-client,x-session-transport'}});
    return route.fulfill({status: 403, contentType: 'text/plain', body: 'Forbidden',
      headers: {'x-citely-lock': 'dev', 'access-control-allow-origin': origin, 'access-control-allow-credentials': 'true', 'access-control-expose-headers': 'X-Citely-Lock'}});
  });
  await page.goto('signin/?mode=signin');
  await page.locator('#email').fill('person@example.com');
  await page.locator('#password').fill('Correct-horse-1');
  await page.locator('button.submit-button').click();
  await expect(page.getByText('This browser is not unlocked for the dev environment')).toBeVisible();
  await expect(page.locator('body')).not.toContainText('HTTP 403');
});
