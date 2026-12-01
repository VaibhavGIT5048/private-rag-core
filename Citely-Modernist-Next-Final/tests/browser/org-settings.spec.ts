import {test, expect, Page} from '@playwright/test';
import {mockApi, signedIn} from './mock-api';
import {orgApi, studyGroup, LOGO_PNG, Role} from './org-mock';

// Story B: the organization icon picker and logo upload (General settings) in the saved design. The server owns the icon: the page sends
// one call per pick and draws what /me/workspaces answers afterwards. A logo is a protected image, fetched with the session and shown from a blob address.

type Api = Awaited<ReturnType<typeof orgApi>>;
const general = (page: Page) => page.locator('.org-page[data-org-page="general"]');
async function openGeneral(page: Page, role: Role, over: any = {}): Promise<Api> {
  await mockApi(page);
  const api = await orgApi(page, {orgs: [studyGroup(role, over)]});
  await page.goto('studio.html?space=org&org=org-sg');
  await expect(page.locator('.lx-shell')).toBeVisible();
  await page.locator('[data-menu="avatar"]').first().click();await page.locator('[data-org-tab="settings"]').first().click();
  await page.locator('.set-nav [data-org-view="general"]').click();
  await expect(general(page)).toBeVisible();
  return api;
}
const puts = (api: Api) => api.calls.filter(c => c.method === 'PUT' && c.path === '/orgs/org-sg/icon');
const posts = (api: Api) => api.calls.filter(c => c.method === 'POST' && c.path === '/orgs/org-sg/icon/logo');
const toast = (page: Page) => page.locator('#toast');

test.describe('the organization icon', () => {
  test.beforeEach(async ({page}) => { await signedIn(page); });

  test('the owner picks an icon and its colour; each pick is one server call and the switcher icon follows', async ({page}) => {
    const api = await openGeneral(page, 'owner');
    await general(page).locator('[data-oi="icon"]').first().click();
    await expect.poll(() => puts(api).length).toBe(1);
    expect(puts(api)[0].body).toMatchObject({kind: 'icon', set: 'Study', color: 0});
    expect(typeof puts(api)[0].body.name).toBe('string');
    await expect(toast(page)).toContainText('Organization icon updated.');
    await expect(page.locator('.lx-ws-btn .org-ic svg')).toBeVisible();          // the sidebar icon is now an icon, not initials
    await general(page).locator('[data-oi="color"][data-i="3"]').click();
    await expect.poll(() => puts(api).length).toBe(2);
    expect(puts(api)[1].body).toMatchObject({kind: 'icon', color: 3});
    await expect(general(page).locator('[data-oi="color"][data-i="3"]')).toHaveAttribute('aria-checked', 'true');
  });

  test('initials on a colour: Use initials sends the mono icon with the current colour', async ({page}) => {
    const api = await openGeneral(page, 'owner');
    await general(page).locator('[data-oi="tab"][data-v="initials"]').click();
    await general(page).locator('[data-oi="color"][data-i="2"]').click();
    await expect.poll(() => puts(api).length).toBe(1);
    expect(puts(api)[0].body).toEqual({kind: 'mono', color: 2});
    await expect(page.locator('.lx-ws-btn .org-ic')).toContainText('SG');
  });

  test('a logo: the raw PNG is sent with its type, then shown from a blob address, and Remove logo goes back to the default', async ({page}) => {
    const api = await openGeneral(page, 'owner');
    await general(page).locator('[data-oi="tab"][data-v="upload"]').click();
    await general(page).locator('#oi-in').setInputFiles({name: 'logo.png', mimeType: 'image/png', buffer: LOGO_PNG});
    await expect.poll(() => posts(api).length).toBe(1);
    expect(posts(api)[0].contentType).toBe('image/png');
    const logo = page.locator('.lx-ws-btn .org-ic[data-org-logo]');
    await expect(logo).toHaveAttribute('data-logo-state', 'done');
    expect(await logo.evaluate(el => getComputedStyle(el).backgroundImage)).toContain('blob:');
    await expect(toast(page)).toContainText('Logo saved.');
    await general(page).locator('[data-oi="remove-photo"]').click();
    await expect.poll(() => api.calls.filter(c => c.method === 'DELETE' && c.path === '/orgs/org-sg/icon/logo').length).toBe(1);
    await expect(page.locator('.lx-ws-btn .org-ic[data-org-logo]')).toHaveCount(0);
  });

  test('a file that is not a PNG, JPEG or WebP, and a file over 1 MB, are refused in the page with a reason and nothing is sent', async ({page}) => {
    const api = await openGeneral(page, 'owner');
    await general(page).locator('[data-oi="tab"][data-v="upload"]').click();
    await general(page).locator('#oi-in').setInputFiles({name: 'logo.svg', mimeType: 'image/svg+xml', buffer: Buffer.from('<svg xmlns="http://www.w3.org/2000/svg"/>')});
    await expect(page.locator('#oi-err')).toBeVisible();
    await expect(page.locator('#oi-err')).toContainText('Use a PNG, JPEG or WebP image.');
    await general(page).locator('#oi-in').setInputFiles({name: 'big.png', mimeType: 'image/png', buffer: Buffer.alloc(1024 * 1024 + 1)});
    await expect(page.locator('#oi-err')).toContainText('The logo can be up to 1 MB.');
    expect(posts(api).length).toBe(0);
  });

  test('a refusal from the server (not a real image) is shown in the page, never swallowed, and the icon does not change', async ({page}) => {
    const api = await openGeneral(page, 'owner');
    await general(page).locator('[data-oi="tab"][data-v="upload"]').click();
    await general(page).locator('#oi-in').setInputFiles({name: 'fake.png', mimeType: 'image/png', buffer: Buffer.from('this is text, not a picture')});
    await expect.poll(() => posts(api).length).toBe(1);
    await expect(page.locator('#oi-err')).toContainText('That is not a usable image.');
    await expect(page.locator('.lx-ws-btn .org-ic[data-org-logo]')).toHaveCount(0);
  });

  test('an editor sees the icon but no picker, and a hand-made request is refused by the server', async ({page}) => {
    const api = await openGeneral(page, 'editor');
    await expect(general(page).locator('.oipick')).toHaveCount(0);
    await expect(general(page).locator('[data-oi]')).toHaveCount(0);
    const refused = await page.evaluate(async () => { try { await (window as any).CitelyAPI.orgs.setIcon('org-sg', {kind: 'mono', color: 1}); return 'accepted'; } catch (e: any) { return e.status; } });
    expect(refused).toBe(404);
    expect(puts(api).length).toBe(1);                                              // the attempt reached the server, which refused it
  });

  test('a logo that cannot be loaded keeps the initials and says so in a state the page can see', async ({page}) => {
    await mockApi(page);
    const api = await orgApi(page, {orgs: [studyGroup('owner', {icon: {kind: 'photo', v: 'f'.repeat(16)}})], fail: {'GET /orgs/org-sg/icon/logo': {status: 500, detail: 'broken'}}});
    await page.goto('studio.html?space=org&org=org-sg');
    await expect(page.locator('.lx-ws-btn .org-ic[data-org-logo]')).toHaveAttribute('data-logo-state', 'failed');
    await expect(page.locator('.lx-ws-btn .org-ic[data-org-logo]')).toContainText('SG');
    expect(api.calls.some(c => c.method === 'GET' && c.path === '/orgs/org-sg/icon/logo')).toBe(true);
  });
});

test('Documents uses aligned columns and keeps each file readable on mobile', async ({page}) => {
  await signedIn(page); await openGeneral(page, 'owner');
  await page.locator('[data-org-view="documents"]').click();
  const table = page.getByRole('table');
  const header = table.locator('.org-head'), row = table.locator('[data-doc-id]').first();
  await expect(row.locator('[data-org-open]')).toBeVisible();
  for (let column = 0; column < 5; column++) {
    const head = (await header.locator(':scope > *').nth(column).boundingBox())!;
    const cell = (await row.locator(':scope > *').nth(column).boundingBox())!;
    expect(Math.abs(head.x - cell.x)).toBeLessThan(2);
    if (column > 0) {
      const previous = (await header.locator(':scope > *').nth(column-1).boundingBox())!;
      expect(head.x - previous.x - previous.width).toBeGreaterThanOrEqual(8);
    }
  }
  await page.setViewportSize({width:390, height:844});
  await expect(row.locator('[data-org-delete]')).toBeVisible();
  expect(await row.evaluate(e => e.scrollWidth <= e.clientWidth)).toBe(true);
});

test('refresh restores the organization settings tab and switching to personal clears it', async ({page}) => {
  await signedIn(page); await openGeneral(page, 'owner');
  await page.locator('[data-org-view="documents"]').click();
  await page.reload();
  await expect(page.locator('[data-org-page="documents"]')).toBeVisible();
  await page.locator('[data-menu="ws"]').click();
  await page.locator('[data-switch="org"]').click();
  await expect(page.locator('#file-search')).toBeVisible();
  await page.reload();
  await expect(page.locator('#file-search')).toBeVisible();
  await expect(page.locator('.org-mode')).toHaveCount(0);
});
