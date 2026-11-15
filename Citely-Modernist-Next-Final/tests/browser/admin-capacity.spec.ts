import {test, expect, Page} from '@playwright/test';

/** Limits → Capacity guide: production only (dev and hack are for testing).
 *  The table comes from the size of the server's volume, falls back to the
 *  planned 102 GB, highlights the row closest to the number of accounts and
 *  warns when the storage allowance is above the safe value for them. The
 *  environments are handed to the page as in admin-switch.spec.ts, each with
 *  its API mocked on its own port. */

const GB = 1024 ** 3;
const ENVS = [{id: 'prod', name: 'Prod', site: 'https://citelyapp.tech', api: 'http://127.0.0.1:8000'},
  {id: 'dev', name: 'Dev', site: 'https://dev.citelyapp.tech', api: 'http://127.0.0.1:8001'}];
const token = () => 'e30.' + Buffer.from(JSON.stringify({exp: 9999999999})).toString('base64') + '.t';
const day = (back: number) => new Date(Date.now() - back * 86400000).toISOString().slice(0, 10);

type Setup = {members: number; storageMb: number | null; volume?: number | 'error'};

async function prodAndDev(page: Page, setup: Setup) {
  await page.addInitScript(([envs, t]) => {
    (window as any).process = {env: {NEXT_PUBLIC_ADMIN_ENVS: envs}};
    for (const id of ['prod', 'dev']) { sessionStorage.setItem(`citely.admin.${id}.signedin`, '1');   // prod and dev hold the session in the cookie: the console keeps only this flag
     localStorage.setItem(`citely.admin.${id}.email`, 'citelyapp.tech@gmail.com'); }
  }, [JSON.stringify(ENVS), token()]);
  const log: {env: string; path: string}[] = [];
  await page.route(/127\.0\.0\.1:800[01]/, async route => {
    const url = new URL(route.request().url()), env = url.port === '8001' ? 'dev' : 'prod', path = url.pathname;
    log.push({env, path});
    const json = (data: any, status = 200) => route.fulfill({status, contentType: 'application/json', headers: {'access-control-allow-origin': route.request().headers()['origin'] || '*', 'access-control-allow-credentials': 'true'}, body: JSON.stringify(data)});
    if (path === '/health') return json({status: 'ok'});
    if (path === '/admin/overview') return json({users: {total: setup.members + 2, members: setup.members, by_status: {approved: setup.members, pending: 2, declined: 0, suspended: 0},
      new_24h: 0, new_7d: 1, online_now: 1, active_24h: 2, documents: 3, questions: 12, demo_requests_pending: 0, demo_requests_total: 0},
      per_day: Array.from({length: 14}, (_, i) => ({day: day(13 - i), uploads: 0, questions: 0, signups: 0, requests: 1, errors: 0})),
      limits: {enabled: true, period: 'total', uploads_per_account: 3, questions_per_account: 5, uploads_per_day: 200, questions_per_day: 1000, max_upload_mb: 10, max_pages: 300}, usage_today: {upload: 0, question: 0}});
    if (path === '/admin/limits') {
      const limits = {enabled: true, uploads: 3, questions: 5, period: 'total', daily_uploads: 200, daily_questions: 1000, max_upload_mb: 10, max_pages: 300, storage_mb: setup.storageMb};
      return json({limits, defaults: limits, saved: true, max_upload_mb_cap: 50, storage_default_mb: setup.storageMb ?? 1024});
    }
    if (path === '/admin/database') {
      if (setup.volume === 'error') return json({detail: 'Disk unavailable'}, 500);
      return json({database: {engine: 'PostgreSQL', bytes: 1_200_000, modified_at: new Date().toISOString(), tables: {users: setup.members}},
        storage: {areas: {originals: {bytes: 9_000_000, files: 3}}, disk: {total_bytes: setup.volume ?? 102 * GB, used_bytes: 4 * GB, free_bytes: 98 * GB}, measured_at: new Date().toISOString(), refresh_error: null},
        vectors: {collection: `chunks_${env}`, status: 'green', points: 420}});
    }
    return json({detail: 'Not Found'}, 404);
  });
  return log;
}

const guide = (page: Page) => page.getByRole('region', {name: 'Capacity guide'});
const rowTexts = (page: Page) => guide(page).locator('tbody tr').evaluateAll(rows => rows.map(r => [...r.querySelectorAll('td')].map(td => td.textContent!.trim())));

test('prod: the guide is the last card in Limits, from the server\'s volume, with the closest row highlighted and a warning', async ({page}) => {
  await prodAndDev(page, {members: 120, storageMb: 1024});
  await page.goto('admin/#prod/limits');
  await expect(guide(page)).toBeVisible();
  await expect(page.locator('form.adm-limits > section').last()).toHaveAttribute('aria-label', 'Capacity guide');
  await expect(guide(page)).toContainText('Based on this server’s 102 GB volume, with a quarter kept free: 76.5 GB for people’s data.');
  await expect(guide(page)).toContainText('This server has 120 accounts.');
  await expect(guide(page).getByRole('columnheader')).toHaveText(['Users', 'Minimum', 'Safe range', 'Maximum', 'Suggested']);
  expect(await rowTexts(page)).toEqual([
    ['5', '100 MB', '100 MB – 5 GB', '25 GB', '5 GB'],
    ['10', '100 MB', '100 MB – 2.5 GB', '12 GB', '2 GB'],
    ['25', '100 MB', '100 MB – 1 GB', '5 GB', '1 GB'],
    ['50', '100 MB', '100 MB – 500 MB', '2.5 GB', '500 MB'],
    ['100closest to now', '100 MB', '100 MB – 250 MB', '1.2 GB', '500 MB'],
    ['200', '100 MB', '100 MB – 125 MB', '600 MB', '250 MB'],
    ['500', '100 MB', 'up to 50 MB (below the minimum)', '250 MB', '100 MB'],
  ]);
  // 120 accounts: the 100 row is closest, and is the only highlighted one.
  const current = guide(page).locator('tbody tr[aria-current="true"]');
  await expect(current).toHaveCount(1);
  await expect(current.locator('td').first()).toHaveText('100closest to now');
  await expect(current).toHaveClass(/\bon\b/);
  // 1 GB each is above the safe 200 MB for 120 accounts (25.5 GB / 120, rounded down).
  await expect(guide(page).getByRole('alert')).toContainText('Your current limit (1 GB) is above the safe value for 120 users (200 MB).');
  await expect(guide(page).getByRole('alert')).toHaveClass(/adm-banner/);
  await expect(guide(page)).toContainText('Uploads and questions are limited by the Cloudflare daily embedding allowance and the Azure OpenAI cost, not by disk');
  await expect(guide(page)).toContainText('Minimum: room for ten files at the largest size an account may upload (10 MB), and never under 100 MB');
});

test('prod: without the server\'s volume it uses the planned 102 GB, and an allowance within the safe value has no warning', async ({page}) => {
  await prodAndDev(page, {members: 24, storageMb: 1024, volume: 'error'});
  await page.goto('admin/#prod/limits');
  await expect(guide(page)).toContainText('Based on the planned 102 GB volume');
  await expect(guide(page)).toContainText('Couldn’t read this server’s volume (Disk unavailable), so this uses the planned size.');
  await expect(guide(page).locator('tbody tr[aria-current="true"] td').first()).toHaveText('25closest to now');
  // 24 accounts: 25.5 GB / 24 = 1088 MB, rounded down to 1 GB; an allowance of 1 GB is safe.
  await expect(guide(page).getByRole('alert')).toHaveCount(0);
  expect((await rowTexts(page))[1]).toEqual(['10', '100 MB', '100 MB – 2.5 GB', '12 GB', '2 GB']);
});

test('prod: a smaller server volume scales the table', async ({page}) => {
  await prodAndDev(page, {members: 8, storageMb: 512, volume: 10 * GB});
  await page.goto('admin/#prod/limits');
  await expect(guide(page)).toContainText('Based on this server’s 10 GB volume');
  await expect(guide(page).locator('tbody tr[aria-current="true"] td').first()).toHaveText('10closest to now');
  // 8 accounts on 10 GB: 2.5 GB / 8 = 320 MB, rounded down to 300 MB, so 512 MB is too much.
  await expect(guide(page).getByRole('alert')).toContainText('Your current limit (512 MB) is above the safe value for 8 users (300 MB).');
});

test('dev: no capacity guide (dev is for testing), and nothing is fetched for it', async ({page}) => {
  const log = await prodAndDev(page, {members: 120, storageMb: 1024});
  await page.goto('admin/#dev/limits');
  await expect(page.getByRole('button', {name: 'Save limits'})).toBeVisible();
  await expect(page.getByLabel('Reset one account')).toBeVisible();
  await expect(guide(page)).toHaveCount(0);
  expect(log.filter(c => c.env === 'dev' && c.path === '/admin/database')).toHaveLength(0);
  // Switching to Prod shows it.
  await page.getByRole('navigation', {name: 'Environment'}).getByRole('button', {name: 'Prod'}).click();
  await expect(guide(page)).toBeVisible();
});
