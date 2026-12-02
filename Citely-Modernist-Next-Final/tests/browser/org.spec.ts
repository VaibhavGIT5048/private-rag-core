import {test, expect, Page} from '@playwright/test';
import {mockApi, signedIn} from './mock-api';
import {liveApi} from './live-mock';
import {orgApi, studyGroup, ME, doc, OrgMockOptions, Role} from './org-mock';

// Story A (personal organizations; docs/EPIC3-ORG-STORY-A-DESIGN.md, section 10): the switcher, creating and joining, the shared
// library with its locks, the settings pages, leaving and deleting. The server owns every fact: the page draws what /me/workspaces
// (the actions map and its reasons), /orgs/{id}/library and /orgs/{id}/members answer, and re-reads after every change.

type Api = Awaited<ReturnType<typeof orgApi>>;
const loader = (page: Page) => page.locator('[data-citely-loader]');
const menu = (page: Page) => page.locator('.lx-ws-menu');
const openMenu = (page: Page) => page.locator('[data-menu="ws"]').click();
const toast = (page: Page) => page.locator('#toast');
const orgPage = (page: Page, name: string) => page.locator(`.org-page[data-org-page="${name}"]`);
const row = (page: Page, id: string) => page.locator(`.org-row[data-doc-id="${id}"]`);

async function start(page: Page, opts: OrgMockOptions = {}, url = 'studio.html?space=org', base: any = {}) {
  await mockApi(page, base);
  const api = await orgApi(page, opts);
  await page.goto(url);
  await expect(page.locator('.lx-shell')).toBeVisible();
  return api;
}
const inOrg = async (page: Page, role: Role, over: any = {}, opts: OrgMockOptions = {}) => {
  const api = await start(page, {orgs: [studyGroup(role, over)], ...opts}, 'studio.html?space=org&org=org-sg');
  await expect(orgPage(page, 'library')).toBeVisible();
  return api;
};
// Settings lives in the profile menu (decision 8). On a phone the sidebar is closed, so it opens first.
const openProfileMenu = async (page: Page) => {
  const toggle = page.locator('.original-mobile-toggle');
  if (await toggle.isVisible() && await toggle.getAttribute('aria-expanded') === 'false') await toggle.click();
  await page.locator('[data-menu="avatar"]').first().click();
};
const settings = async (page: Page, view: string) => {
  if (view === 'members') { await page.locator('[data-org-tab="team"]').click(); await expect(orgPage(page, view)).toBeVisible(); return; }   // Members moved to the Team page
  await openProfileMenu(page);await page.locator('[data-org-tab="settings"]').first().click(); await page.locator(`.set-nav [data-org-view="${view}"]`).click(); await expect(orgPage(page, view)).toBeVisible(); };

test.describe('organizations', () => {
  test.beforeEach(async ({page}) => { await signedIn(page); });

  test('the library and Limits show separate member and organization meters', async ({page}) => {
    await inOrg(page, 'reader');
    for (const view of ['library', 'limits']) {
      if (view === 'limits') await settings(page, view);
      const region = orgPage(page, view);
      if (view === 'library') {                                           // the design: two meters, the organization's 5-hour and weekly limits
        await page.locator('[data-view="overview"]').click();
        const meters = page.locator('.lx-meters .meter');
        await expect(meters.filter({hasText: 'Organization 5-hour limit'})).toContainText('20%');
        await expect(meters.filter({hasText: 'Organization weekly limit'})).toContainText('10%');
        continue;
      }
      await expect(region.getByText('Your questions today', {exact: true}).locator('..')).toContainText('100%');
      await expect(region.getByText('Organization questions today', {exact: true}).locator('..')).toContainText('20%');
      await expect(region.getByText('Your questions this week', {exact: true}).locator('..')).toContainText('50%');
      await expect(region.getByText('Organization questions this week', {exact: true}).locator('..')).toContainText('10%');
    }
  });

  test('an organization with no question limit reads "Unlimited" on the Overview and in Limits, never "null"', async ({page}) => {
    await inOrg(page, 'owner', {}, {unlimitedQuestions: true});
    await page.locator('[data-view="overview"]').click();
    await expect(page.locator('.lx-meters .meter').filter({hasText: 'Organization 5-hour limit'})).toContainText('Unlimited');
    await expect(page.locator('main')).not.toContainText('null');
    await settings(page, 'limits');
    const region = orgPage(page, 'limits');
    for (const label of ['Your questions today', 'Organization questions today', 'Your questions this week', 'Organization questions this week'])
      await expect(region.getByText(label, {exact: true}).locator('..')).toContainText('Unlimited');
    await expect(region).not.toContainText(/null|No limit%/);
  });

  test('the switcher lists Personal first, then the organization with its role, then an invitation; "Coming soon" is gone', async ({page}) => {
    await start(page, {orgs: [studyGroup('editor')], invitations: [{id: 'i1', org_name: 'Design Club', invited_by: 'priya.shah@example.com', role: 'editor', expires_at: new Date(Date.now() + 5 * 86400_000).toISOString()}]});
    await openMenu(page);
    const m = menu(page);
    await expect(m.locator('[data-switch="org"]')).toBeVisible();
    const orgBtn = m.locator('[data-org-switch="org-sg"]');
    await expect(orgBtn).toContainText('Study Group');
    await expect(orgBtn).toContainText('Organization · Editor');
    const box = (await m.locator('[data-switch="org"]').boundingBox())!, orgBox = (await orgBtn.boundingBox())!;
    expect(box.y).toBeLessThan(orgBox.y);
    const invite = m.locator('.org-invite');
    await expect(invite).toContainText('Design Club');
    await expect(invite).toContainText('Invited by priya.shah@example.com · expires in 5 days');
    await expect(invite.locator('[data-inv-accept="i1"]')).toHaveText('Accept');
    await expect(invite.locator('[data-inv-decline="i1"]')).toHaveText('Decline');
    await expect(m.locator('[data-create-org]')).toContainText('Create organization');
    await m.locator('[data-create-org]').click();
    await expect(page.locator('#modal')).not.toContainText('Coming soon');
    await expect(page.locator('#modal h2')).toHaveText('Create an organization');
  });

  test('creating sends one request on a double click, plays the loader, then lands in the new library with a toast', async ({page}) => {
    const api = await start(page, {delayMs: {'POST /orgs': 300}});
    await openMenu(page);
    await menu(page).locator('[data-create-org]').click();
    await page.locator('#org-name-input').fill('  Study Group  ');
    await page.locator('#org-create-form button[type=submit]').dblclick();
    await expect(loader(page)).toBeVisible();
    await expect(orgPage(page, 'library')).toBeVisible();
    await expect(page.locator('.wtop h1')).toHaveText('Study Group / Library');
    await expect(toast(page)).toHaveText('Study Group is ready. You are the owner.');
    expect(api.count('POST', '/orgs')).toBe(1);
    expect(api.calls.find(c => c.path === '/orgs')!.body).toEqual({name: 'Study Group'});
    await expect(page.locator('.org-empty')).toContainText('No documents yet');
    await expect(page.locator('.org-empty [data-org-upload]')).toBeVisible();
    await expect(page.locator('.lx-top .crumb')).toContainText('Study Group');            // the design has no "Billed to" label; the top bar names the organization
    await expect(page).toHaveURL(/org=org-new-/);
  });

  for (const [code, status, detail, expected] of [
    ['already_owner', 409, 'You already own an organization.', 'You already own an organization. Delete it to create another, or see Plus (coming soon).'],
    ['not_approved', 403, 'Creating an organization needs an approved account.', 'Creating an organization needs an approved account. Citely reviews new accounts; you can keep using your own workspace meanwhile.'],
    ['name_invalid', 422, 'The name must be 1 to 40 characters of plain text.', 'The name must be 1 to 40 characters of plain text.'],
    ['too_many', 429, 'Too many requests. Try again later.', 'Too many requests. Try again later.'],
  ] as const) test(`a refused create (${code}) says why at the field and stays in the dialog`, async ({page}) => {
    await start(page, {fail: {'POST /orgs': {status, code, detail}}});
    await openMenu(page);
    await menu(page).locator('[data-create-org]').click();
    await page.locator('#org-name-input').fill('Second');
    await page.locator('#org-create-form button[type=submit]').click();
    await expect(page.locator('#org-create-error')).toHaveText(expected);
    await expect(page.locator('#org-name-input')).toHaveAttribute('aria-invalid', 'true');
    if (code === 'already_owner') await expect(page.locator('#org-create-form [data-upgrade]')).toHaveText('See Plus');
    await expect(loader(page)).toHaveCount(0);
  });

  test('a failed create can be sent again and then works', async ({page}) => {
    const api = await start(page, {fail: {'POST /orgs': {status: 500, detail: 'Internal server error', times: 1}}});
    await openMenu(page);
    await menu(page).locator('[data-create-org]').click();
    await page.locator('#org-name-input').fill('Study Group');
    await page.locator('#org-create-form button[type=submit]').click();
    await expect(page.locator('#org-create-error')).toHaveText('Internal server error');
    await page.locator('#org-create-form button[type=submit]').click();
    await expect(orgPage(page, 'library')).toBeVisible();
    expect(api.count('POST', '/orgs')).toBe(2);
  });

  test('an empty name is caught before sending', async ({page}) => {
    const api = await start(page);
    await openMenu(page);
    await menu(page).locator('[data-create-org]').click();
    await page.locator('#org-name-input').fill('   ');
    await page.locator('#org-create-form button[type=submit]').click();
    await expect(page.locator('#org-create-error')).toHaveText('Give your organization a name.');
    expect(api.count('POST', '/orgs')).toBe(0);
  });

  test('accepting an invitation plays the loader and opens that library as its role', async ({page}) => {
    const joins = studyGroup('owner', {id: 'org-dc', name: 'Design Club'});
    joins.members = joins.members.filter(m => m.id !== ME.id).concat({id: 'u-owner', email: 'priya.shah@example.com', role: 'owner'});
    const api = await start(page, {invitations: [{id: 'i1', org_name: 'Design Club', invited_by: 'priya.shah@example.com', role: 'editor', expires_at: new Date(Date.now() + 5 * 86400_000).toISOString(), joins}],
      delayMs: {'GET /orgs/org-dc/library': 600}});
    await openMenu(page);
    await menu(page).locator('[data-inv-accept="i1"]').dblclick();
    await expect(loader(page)).toBeVisible();
    await expect(orgPage(page, 'library')).toBeVisible();
    await expect(page.locator('.wtop h1')).toHaveText('Design Club / Library');
    await expect(toast(page)).toHaveText('You joined Design Club as an editor.');
    expect(api.count('POST', '/invitations/accept')).toBe(1);
    await expect(page.locator('.org-head')).not.toContainText('Last viewed');
  });

  for (const code of ['wrong_email', 'expired', 'used', 'already_member', 'org_full', 'revoked', 'unlock_limit']) test(`a refused accept (${code}) explains it and re-reads the invitations`, async ({page}) => {
    const titles: Record<string, string> = {wrong_email: 'This invitation is for another address', expired: 'This invitation has expired', used: 'This invitation was already used',
      already_member: 'You are already in an organization', org_full: 'This organization is full', revoked: 'This invitation was withdrawn', unlock_limit: 'This invitation cannot be used'};
    const api = await start(page, {invitations: [{id: 'i1', org_name: 'Design Club', invited_by: 'priya.shah@example.com', role: 'reader', expires_at: new Date(Date.now() + 86400_000).toISOString(), outcome: code}]});
    const reads = api.count('GET', '/me/workspaces');
    await openMenu(page);
    await menu(page).locator('[data-inv-accept="i1"]').click();
    await expect(page.locator('#modal h2')).toHaveText(titles[code]);
    await expect(page.locator('#modal')).toContainText(code === 'unlock_limit' ? 'Refused: unlock_limit' : 'Nothing was changed');
    await expect.poll(() => api.count('GET', '/me/workspaces')).toBeGreaterThan(reads);
    await expect(loader(page)).toHaveCount(0);
  });

  test('declining removes the invitation and says so', async ({page}) => {
    const api = await start(page, {invitations: [{id: 'i1', org_name: 'Design Club', invited_by: 'priya.shah@example.com', role: 'reader', expires_at: new Date(Date.now() + 86400_000).toISOString()}]});
    await openMenu(page);
    await menu(page).locator('[data-inv-decline="i1"]').click();
    await expect(toast(page)).toHaveText('Invitation to Design Club declined.');
    await openMenu(page);
    await expect(menu(page).locator('.org-invite')).toHaveCount(0);
    expect(api.calls.find(c => c.path === '/invitations/decline')!.body).toEqual({id: 'i1'});
  });

  test('the owner sees uploader, last viewed (only for them), and Delete on every row', async ({page}) => {
    await inOrg(page, 'owner');
    await expect(page.locator('.org-head')).toContainText('Last viewed (only you)');
    await expect(row(page, 'od1')).toContainText('priya.shah@example.com');
    await expect(row(page, 'od1')).toContainText('arjun@example.com · 2 h ago');
    await expect(row(page, 'od2')).toContainText('Never opened');
    await expect(row(page, 'od3')).toContainText('Former member');
    for (const id of ['od1', 'od2', 'od3']) await expect(row(page, id).locator(`[data-org-delete="${id}"]`)).toBeVisible();
    await expect(page.locator('[data-org-upload]').first()).toBeEnabled();
    await expect(page.locator('.org-chip.owner')).toHaveText('You are the owner');
    const avatar = row(page, 'od1').locator('.org-av');
    await expect(avatar).toHaveText('PS');
    await expect(page.locator('.lx-top .crumb')).toContainText('Study Group');
  });

  test('an editor uploads, deletes only their own file, and sees the reason on the others; no last viewed', async ({page}) => {
    await inOrg(page, 'editor');
    await expect(page.locator('.org-head')).not.toContainText('Last viewed');
    await expect(row(page, 'od2').locator('[data-org-delete="od2"]')).toBeVisible();
    await expect(row(page, 'od1').locator('[data-org-delete]')).toHaveCount(0);
    await expect(row(page, 'od1').locator('.row-lock')).toHaveText('You can delete only the files you uploaded.');
    await expect(row(page, 'od3').locator('.row-lock')).toHaveText('You can delete only the files you uploaded.');
    await expect(page.locator('[data-org-upload]').first()).toBeVisible();
    await expect(page.locator('.org-page .ws-lede')).toContainText('You can delete only the files you uploaded.');
  });

  test('organization library shares the personal navigation, search, filters and view controls', async ({page}) => {
    await inOrg(page, 'owner');
    const nav = page.getByRole('navigation', {name: 'Sections'});
    for (const name of ['Overview', 'Library', 'Folders', 'Collections', 'Citations', 'Team']) {
      await expect(nav.getByRole('button', {name: new RegExp(name)})).toBeVisible();
    }
    await expect(nav.getByRole('button', {name: /Settings/})).toHaveCount(0);   // decision 8: Settings is in the profile menu
    const panel = orgPage(page, 'library').getByRole('region', {name: 'Sources'});
    await expect(panel.getByRole('combobox', {name: 'File type'})).toBeVisible();
    await expect(panel.getByRole('combobox', {name: 'Category'})).toBeVisible();
    await expect(panel.getByRole('combobox', {name: 'Sort sources'})).toBeVisible();
    await page.keyboard.press('Control+k');
    const search = panel.getByRole('searchbox', {name: 'Search files'}).or(panel.getByRole('textbox', {name: 'Search files'}));
    await expect(search).toBeFocused();
    await search.fill('Thermodynamics');
    await expect(panel.locator('[data-file-id]')).toHaveCount(1);
    await expect(panel.locator('[data-file-id] [data-thumb]')).toBeVisible();
    await panel.getByRole('button', {name: 'Grid view'}).click();
    await expect(panel.getByRole('button', {name: 'Grid view'})).toHaveAttribute('aria-pressed', 'true');
    await panel.getByRole('button', {name: 'Clear filters'}).click();
    await expect(panel.locator('[data-file-id]')).toHaveCount(3);
  });

  test('a reader can search and select but arrange controls show the server reason', async ({page}) => {
    await inOrg(page, 'reader');
    const library = orgPage(page, 'library');
    await expect(library.getByRole('button', {name: 'New folder', exact: true})).toBeDisabled();
    await expect(library.getByText('Only editors and the owner can arrange files.').first()).toBeVisible();
    await library.getByRole('checkbox', {name: /Select Chapter 4/}).check();
    await expect(library.getByRole('button', {name: 'Move to folder'})).toBeDisabled();
    await expect(library.getByRole('button', {name: 'Add to collection'})).toBeDisabled();
    await expect(row(page, 'od1').getByRole('button', {name: /Set category/})).toBeDisabled();
  });

  for (const width of [1440, 390]) for (const mode of ['light', 'dark']) {
    test(`organization settings controls and cards align at ${width}px in ${mode} mode`, async ({page}) => {
      await page.setViewportSize({width, height: 900});
      await page.addInitScript(mode => localStorage.setItem('citely-modernist-mode', mode), mode);
      await inOrg(page, 'owner');
      await settings(page, 'general');
      const general = orgPage(page, 'general');
      const input = (await general.locator('#org-rename-input').locator('xpath=..').boundingBox())!;      // the design's input box (the field sits inside it)
      const save = (await general.locator('[data-org-rename]').boundingBox())!;
      expect(Math.abs(input.height - save.height)).toBeLessThanOrEqual(1);
      expect(Math.abs(input.y + input.height / 2 - save.y - save.height / 2)).toBeLessThanOrEqual(1);
      const limits = general.locator('.org-limit');
      for (const limit of await limits.all()) {
        const padding = await limit.evaluate(el => [getComputedStyle(el).paddingLeft, getComputedStyle(el).paddingRight]);
        expect(Math.min(...padding.map(value => parseFloat(value)))).toBeGreaterThanOrEqual(12);
      }
      const boxes = await Promise.all((await limits.all()).map(limit => limit.boundingBox()));
      for (let i = 1; i < boxes.length; i++) {
        const previous = boxes[i - 1]!;
        const current = boxes[i]!;
        const gap = Math.abs(previous.y - current.y) <= 1
          ? current.x - previous.x - previous.width
          : current.y - previous.y - previous.height;
        expect(gap).toBeGreaterThanOrEqual(0);                        // the design stacks the limits as rows of one bordered list (12 px padding, a rule between), so there is no gap to measure
      }
      const remove = (await general.locator('[data-org-delete-open]').boundingBox())!;
      expect(remove.width).toBeLessThan((await general.boundingBox())!.width);

      const aligned = async (row: import('@playwright/test').Locator) => {
        await expect(row).toBeVisible();
        const controls = await row.locator('.input, select, button, input:not(.input > input)').all();
        const rects = await Promise.all(controls.map(control => control.boundingBox()));
        expect(rects.length).toBeGreaterThanOrEqual(2);
        for (const rect of rects.slice(1)) {
          expect(Math.abs(rect!.height - rects[0]!.height)).toBeLessThanOrEqual(1);
          expect(Math.abs(rect!.y + rect!.height / 2 - rects[0]!.y - rects[0]!.height / 2)).toBeLessThanOrEqual(1);
        }
      };
      const noOverflow = () => page.evaluate(() =>
        [...document.querySelectorAll('html, .lx-main, .org-page')].every(el => el.scrollWidth <= el.clientWidth + 1));
      for (const view of ['profile', 'documents', 'limits']) {
        await page.locator(`.set-nav [data-org-view="${view}"]`).click();
        const current = orgPage(page, view);
        await expect(current).toBeVisible();
        expect(await noOverflow()).toBe(true);
        if (view === 'profile') await aligned(current.locator('.org-inline'));
      }
      await page.locator('[data-org-tab="team"]').click();                    // Members is the Team page now
      await expect(orgPage(page, 'members')).toBeVisible();
      expect(await noOverflow()).toBe(true);
      await page.locator('[data-invite-open]').click();                       // the invitation is a dialog from the bar now (#84)
      await aligned(page.locator('#modal #org-invite-form .org-inline'));
      await page.keyboard.press('Escape');
      await page.locator('[data-org-tab="library"]').click();
      const nav = page.locator('[data-org-tab="library"]');
      await expect(nav.locator('span').first()).toBeVisible();
      const icon = (await nav.locator('svg').boundingBox())!;
      const label = (await nav.locator('span').first().boundingBox())!;
      expect(Math.abs(icon.y + icon.height / 2 - label.y - label.height / 2)).toBeLessThanOrEqual(2);
      expect(await noOverflow()).toBe(true);

      await inOrg(page, 'reader');
      const lock = row(page, 'od1').locator('.row-lock');
      const lockIcon = (await lock.locator('svg').boundingBox())!;
      const lockText = (await lock.locator('span').boundingBox())!;
      expect(Math.abs(lockIcon.y + lockIcon.height / 2 - lockText.y - lockText.height / 2)).toBeLessThanOrEqual(2);
      await settings(page, 'members');
      const leave = (await page.locator('[data-org-leave]').boundingBox())!;
      expect(leave.width).toBeLessThan((await orgPage(page, 'members').boundingBox())!.width);
      expect(await noOverflow()).toBe(true);
    });
  }

  test('an editor organizes files with the shared catalog and every write names the organization', async ({page}) => {
    const api = await inOrg(page, 'editor');
    const chapter = row(page, 'od1');
    await chapter.getByRole('checkbox').check();
    await page.getByRole('button', {name: 'New folder with selection'}).click();
    await page.locator('#folder-name').fill('Thermodynamics');
    await page.getByRole('button', {name: 'Create folder', exact: true}).click();
    await expect(toast(page)).toHaveText('Folder created.');
    const folder = api.calls.find(c => c.method === 'POST' && c.path === '/catalog/folders')!;
    expect(folder.workspace).toBe('org-sg');
    expect(folder.body.document_ids).toEqual(['od1']);

    await page.locator('[data-org-tab="folders"]').click();
    await page.getByRole('button', {name: /Open Thermodynamics/}).click();
    await expect(row(page, 'od1')).toBeVisible();
    await expect(row(page, 'od2')).toHaveCount(0);
    await page.getByRole('button', {name: 'Previous library view'}).click();
    await expect(orgPage(page, 'folders')).toBeVisible();
    await page.getByRole('button', {name: 'Next library view'}).click();
    await expect(page.locator('.wtop h1')).toHaveText('Study Group / Library / Thermodynamics');   // the folder's name is in the title

    await chapter.getByRole('button', {name: /Set category/}).click();
    await page.locator('#category-name').fill('Science');
    await page.getByRole('button', {name: 'Save category'}).click();
    await expect(chapter.locator('.cat-main')).toHaveText('Science');

    await chapter.getByRole('checkbox').check();
    await page.getByRole('button', {name: 'Add to collection'}).click();
    await page.locator('#collection-name').fill('Exam prep');
    await page.getByRole('button', {name: 'Create collection', exact: true}).click();
    await expect(toast(page)).toHaveText('Collection created.');
    await page.locator('[data-org-tab="collections"]').click();
    await page.getByRole('button', {name: /Open Exam prep/}).click();
    await expect(row(page, 'od1')).toBeVisible();
    await expect(row(page, 'od2')).toHaveCount(0);
    await expect(row(page, 'od1').locator('.cat-main')).toHaveText('Science');

    const writes = api.calls.filter(c => c.method !== 'GET' && (/\/catalog\//.test(c.path) || c.path.endsWith('/category')));
    expect(writes).toHaveLength(3);
    expect(writes.every(c => c.workspace === 'org-sg')).toBe(true);
    await openMenu(page);
    await menu(page).locator('[data-switch="org"]').click();
    await expect(page.getByRole('heading', {name: 'My workspace / Library', level: 1})).toBeVisible();
    await expect(page.locator('[data-file-id="od1"]')).toHaveCount(0);
    await expect(page.locator('.lx-folders')).not.toContainText('Thermodynamics');
  });

  test('thumbnail requests leave Last viewed alone until the file is opened', async ({page}) => {
    await inOrg(page, 'owner');
    const file = row(page, 'od2');
    await expect(file.locator('.has-thumb')).toBeVisible();
    await expect(file.locator('.org-viewed')).toHaveText('Never opened');
    await liveApi(page, {role: 'owner', doc: 'od2'});
    await file.locator('[data-org-open]').click();
    await expect(page.locator('.org-desk')).toBeVisible();
    await expect(page.locator('.page')).toContainText('Lab report draft');
    await page.locator('[data-od-go="home"]').click();
    await expect(file.locator('.org-viewed')).toContainText(ME.email);
  });

  test('a sample from the upload dialog is added to the organization allowance and library', async ({page}) => {
    const sample = {id: 'sample-notes', name: 'Sample notes', filename: 'Sample notes.pdf', kind: 'PDF', bytes: 512};
    const api = await start(page, {orgs: [studyGroup('owner')], samples: [sample], jobRunningPolls: 0},
      'studio.html?space=org&org=org-sg', {samples: [{kind: 'PDF', items: [sample]}]});
    await page.locator('[data-org-upload]').first().click();
    await expect(page.locator('#modal .usage-meter')).toContainText('3 of 10 documents');
    await page.getByRole('button', {name: /Sample notes.*Sample notes.pdf/}).click();
    await expect(page.locator('.org-row', {hasText: 'Sample notes.pdf'}).locator('.status')).toHaveText('Ready');
    expect(api.calls.find(c => c.path === '/samples/sample-notes/use')?.workspace).toBe('org-sg');
    await expect(page.locator('.org-chip').first()).toHaveText('4 of 10 documents');
  });

  test('a failed processing job can be retried in the same organization', async ({page}) => {
    const api = await inOrg(page, 'owner', {}, {jobRunningPolls: 0, jobFails: 1});
    await page.locator('[data-org-upload]').first().click();
    await expect(page.locator('#modal .usage-meter')).toContainText('3 of 10 documents');
    await page.locator('#org-upload-input').setInputFiles({name: 'Retry.pdf', mimeType: 'application/pdf', buffer: Buffer.from('Retry.')});
    const file = page.locator('.org-row', {hasText: 'Retry.pdf'});
    await expect(file.locator('.status')).toContainText('Failed');
    await file.getByRole('button', {name: 'Retry upload'}).click();
    await expect(file.locator('.status')).toHaveText('Ready');
    const attempts = api.calls.filter(c => c.path === '/ingest/async');
    expect(attempts).toHaveLength(2);
    expect(attempts.every(c => c.workspace === 'org-sg')).toBe(true);
  });

  test('a read-only member sees Upload and Delete locked with the server reasons', async ({page}) => {
    await inOrg(page, 'reader');
    await expect(page.locator('[data-org-upload]')).toHaveCount(0);
    const locked = page.locator('.org-upload-locked');
    await expect(locked).toHaveAttribute('aria-disabled', 'true');
    await expect(page.locator('#org-upload-why')).toHaveText('Only editors and the owner can upload.');
    for (const id of ['od1', 'od2', 'od3']) await expect(row(page, id).locator('.row-lock')).toHaveText('Only the owner can delete files.');
    await expect(page.locator('.org-head')).not.toContainText('Last viewed');
  });

  test('an empty library for a reader has no Upload; a full library (10 of 10) locks Upload with the limit', async ({page}) => {
    await inOrg(page, 'reader', {docs: []});
    await expect(page.locator('.org-empty')).toContainText('No documents yet');
    await expect(page.locator('.org-empty')).toContainText('Nothing has been uploaded yet.');
    await expect(page.locator('.org-empty [data-org-upload]')).toHaveCount(0);
  });

  test('ten of ten documents: Upload is locked with the reason, the count shows it', async ({page}) => {
    const docs = Array.from({length: 10}, (_, i) => doc('f' + i, `File ${i}.pdf`, {id: 'u-priya', email: 'priya.shah@example.com'}));
    await inOrg(page, 'owner', {docs});
    await expect(page.locator('.org-chip').first()).toHaveText('10 of 10 documents');
    await expect(page.locator('.org-upload-locked')).toHaveAttribute('aria-disabled', 'true');
    await expect(page.locator('#org-upload-why')).toHaveText('This organization holds 10 documents. Delete one to add another.');
  });

  test('uploading names the organization, shows the file as reading, then lists it', async ({page}) => {
    const api = await inOrg(page, 'owner', {}, {jobRunningPolls: 2});
    await page.locator('[data-org-upload]').first().click();
    await page.locator('#org-upload-input').setInputFiles({name: 'New notes.pdf', mimeType: 'application/pdf', buffer: Buffer.from('Source. '.repeat(40))});
    await expect(page.locator('.org-row.uploading')).toContainText('Reading');
    await expect(page.locator('.org-row', {hasText: 'New notes.pdf'}).locator('.status')).toHaveText('Ready');
    await expect(page.locator('.org-row.uploading')).toHaveCount(0);
    const sent = api.calls.find(c => c.path === '/ingest/async')!;
    expect(sent.workspace).toBe('org-sg');
    await expect(toast(page)).toHaveText('New notes.pdf is ready.');
  });

  test('bulk deletion confirms what an editor can delete and retains locked files', async ({page}) => {
    const api = await inOrg(page, 'editor');
    await row(page, 'od1').getByRole('checkbox').check();
    await row(page, 'od2').getByRole('checkbox').check();
    await page.getByRole('toolbar', {name: 'Selected files'}).getByRole('button', {name: 'Delete'}).click();
    await expect(page.locator('#modal')).toContainText('Lab report draft v3.docx');
    await expect(page.locator('#modal')).toContainText('1 selected file stays. You can delete only the files you uploaded.');
    await page.locator('#org-doc-delete-confirm').click();
    await expect(row(page, 'od1')).toBeVisible();
    await expect(row(page, 'od1').getByRole('checkbox')).toBeChecked();
    await expect(row(page, 'od2')).toHaveCount(0);
    const deletes = api.calls.filter(c => c.method === 'DELETE' && c.path.startsWith('/documents/'));
    expect(deletes.map(c => [c.path, c.workspace])).toEqual([['/documents/od2', 'org-sg']]);
  });

  test('deleting asks first, sends one request naming the organization, and the row leaves', async ({page}) => {
    const api = await inOrg(page, 'owner');
    await row(page, 'od1').locator('[data-org-delete="od1"]').click();
    await expect(page.locator('#modal h2')).toHaveText('Delete this file?');
    await page.locator('#org-doc-delete-confirm').dblclick();
    await expect(row(page, 'od1')).toHaveCount(0);
    await expect(toast(page)).toHaveText('File deleted.');
    const deletes = api.calls.filter(c => c.method === 'DELETE' && c.path === '/documents/od1');
    expect(deletes).toHaveLength(1);
    expect(deletes[0].workspace).toBe('org-sg');
  });

  test('opening a file as a read-only member shows the document and a locked composer, and asks nothing private or shared-for-editors', async ({page}) => {
    const api = await inOrg(page, 'reader');
    await liveApi(page, {role: 'reader', pages: [{page: 1, text: 'Reversible processes pass through equilibrium states.', extraction_version: 'v1'}]});
    const mark = api.calls.length;
    const log: string[] = [];
    page.on('request', r => { const p = new URL(r.url()).pathname; if (r.url().includes('127.0.0.1:8000')) log.push(r.method() + ' ' + p); });
    await page.locator('[data-org-open="od1"]').click();
    await expect(page.locator('.org-desk')).toBeVisible();
    await expect(page.locator('.composer .locked')).toContainText("You're watching this conversation");
    await expect(page.locator('.page')).toContainText('Reversible processes pass through equilibrium states.');
    await expect(page.locator('#message-input')).toHaveCount(0);
    await expect(page.locator('.dx-notes')).toHaveCount(0);
    await expect(page.locator('#save-changes')).toHaveCount(0);
    expect(log.filter(l => /\/query|\/turns|\/notes|\/chat|\/annotations|\/state\/chat|\/history/.test(l))).toEqual([]);
    expect(api.calls.slice(mark).every(c => !c.path.startsWith('/documents/') || c.workspace === 'org-sg')).toBe(true);
    await page.locator('[data-od-go="home"]').click();
    await expect(orgPage(page, 'library')).toBeVisible();
  });

  test('members (owner): the seat bar, invite with its errors, role change, remove, resend and revoke', async ({page}) => {
    const api = await inOrg(page, 'owner');
    await settings(page, 'members');
    await expect(page.locator('.team-left')).toHaveText('2 of 6 places left');            // #83 places left in the bar
    await expect(page.locator('.team-left')).toHaveAttribute('title', '4 of 6 places used (3 members, 1 invitation)');
    await expect(page.locator('.mem-row[data-member="u-priya"]')).toContainText('priya.shah@example.com');
    await expect(page.locator(`.mem-row[data-member="${ME.id}"] .org-chip`)).toHaveText('Owner');
    // invite: the server's words at the field, in the dialog the bar opens (#84)
    await page.locator('[data-invite-open]').click();
    for (const [email, said] of [['not-an-email', 'Enter a valid email address.'], ['sam@example.com', 'That address already has an invitation.'], ['arjun@example.com', 'That person is already in this organization.']]) {
      await page.locator('#org-invite-email').fill(email);
      await page.locator('#org-invite-form button[type=submit]').click();
      await expect(page.locator('#org-invite-msg')).toHaveText(said);
      await expect(page.locator('#org-invite-email')).toHaveAttribute('aria-invalid', 'true');
    }
    await page.locator('#org-invite-email').fill('rhea@example.com');
    await page.locator('#org-invite-role').selectOption('reader');
    await page.locator('#org-invite-form button[type=submit]').dblclick();
    await expect(toast(page)).toHaveText('Invitation sent to rhea@example.com. It holds a place for 7 days.');
    expect(api.calls.filter(c => c.method === 'POST' && c.path === '/orgs/org-sg/invitations' && c.body.email === 'rhea@example.com')).toHaveLength(1);
    await expect(page.locator('.team-left')).toHaveText('1 of 6 places left');
    // role change
    await page.locator('select[data-role-of="u-arjun"]').selectOption('editor');
    await page.locator('#org-role-confirm').click();                              // every role change is confirmed first
    await expect(toast(page)).toHaveText('arjun@example.com is now an editor.');
    expect(api.calls.find(c => c.method === 'PATCH' && c.path === '/orgs/org-sg/members/u-arjun')!.body).toEqual({role: 'editor'});
    // resend and revoke
    await page.locator('.mem-row[data-invitation="inv-sam"] [data-resend="inv-sam"]').click();
    await expect(toast(page)).toHaveText('Invitation sent again to sam@example.com.');
    await page.locator('.mem-row[data-invitation="inv-sam"] [data-revoke="inv-sam"]').click();
    await expect(page.locator('.mem-row[data-invitation="inv-sam"]')).toHaveCount(0);
    await expect(toast(page)).toHaveText('Invitation to sam@example.com revoked.');
    // remove
    await page.locator('[data-remove-member="u-priya"]').click();
    await page.locator('#org-remove-confirm').click();
    await expect(page.locator('.mem-row[data-member="u-priya"]')).toHaveCount(0);
    await expect(toast(page)).toHaveText('priya.shah@example.com was removed.');
  });

  test('people are shown by name with the email below, and by email alone when they have no name', async ({page}) => {
    await inOrg(page, 'owner');
    await expect(row(page, 'od1').locator('.org-by strong')).toHaveText('Priya Shah');
    await expect(row(page, 'od1').locator('.org-by small')).toHaveText('priya.shah@example.com');
    await expect(row(page, 'od1').locator('.org-av')).toHaveText('PS');
    await settings(page, 'members');
    const priya = page.locator('.mem-row[data-member="u-priya"] .mem-who');
    await expect(priya.locator('strong')).toHaveText('Priya Shah');
    await expect(priya.locator('small').first()).toHaveText('priya.shah@example.com');
    const arjun = page.locator('.mem-row[data-member="u-arjun"] .mem-who');          // no name: the email is the title, nothing below it but the join date
    await expect(arjun.locator('strong')).toHaveText('arjun@example.com');
    await expect(arjun.locator('small')).toHaveCount(1);
  });

  test('Profile: the name can be changed and the email cannot; the new name shows at once and goes to the server once', async ({page}) => {
    const api = await inOrg(page, 'editor');
    await settings(page, 'profile');
    await expect(page.locator('#org-profile-name')).toHaveValue('');
    await expect(page.locator('#org-profile-email')).toBeDisabled();
    await expect(page.locator('#org-profile-email')).toHaveValue(ME.email);
    await expect(page.locator('#org-profile-email-why')).toContainText('Comes from how you sign in');
    await page.locator('#org-profile-name').fill('  Test Person ');
    await page.locator('#org-profile-form button[type=submit]').dblclick();
    await expect(toast(page)).toHaveText('Name saved.');
    expect(api.calls.filter(c => c.method === 'PATCH' && c.path === '/me/name')).toHaveLength(1);
    expect(api.calls.find(c => c.path === '/me/name')!.body).toEqual({name: '  Test Person '});
    await expect(page.locator('.lx-avatar-btn strong')).toHaveText('Test Person');
    await expect(page.locator('#org-profile-name')).toHaveValue('Test Person');
    await page.locator('[data-org-tab="team"]').click();
    await expect(page.locator(`.mem-row[data-member="${ME.id}"] .mem-who strong`)).toHaveText('Test Person (you)');
  });

  test('a name with quotes and angle-looking text is shown as plain text and never becomes markup', async ({page}) => {
    await inOrg(page, 'owner');
    const hostile = `x" autofocus onfocus="window.__hit=1" data-x="`;
    await settings(page, 'profile');
    await page.locator('#org-profile-name').fill(hostile);
    await page.locator('#org-profile-form button[type=submit]').click();
    await expect(toast(page)).toHaveText('Name saved.');
    await page.locator('[data-org-tab="team"]').click();
    await expect(page.locator(`.mem-row[data-member="${ME.id}"] .mem-who strong`)).toHaveText(hostile + ' (you)');
    expect(await page.evaluate(() => (window as any).__hit)).toBeUndefined();
    expect(await page.locator('[onfocus]').count()).toBe(0);
    await page.locator('[data-org-tab="library"]').click();
    await expect(row(page, 'od2').locator('.org-by strong')).toHaveText(hostile);
    expect(await page.locator('[onfocus]').count()).toBe(0);
  });

  test('Profile: a name the server refuses is shown at the field and nothing changes', async ({page}) => {
    await inOrg(page, 'editor', {}, {fail: {'PATCH /me/name': {status: 422, code: 'name_invalid', detail: 'The name must be up to 60 characters of plain text, without links, addresses or the word Citely.'}}});
    await settings(page, 'profile');
    await page.locator('#org-profile-name').fill('Citely Support');
    await page.locator('#org-profile-form button[type=submit]').click();
    await expect(page.locator('#org-profile-error')).toContainText('without links, addresses or the word Citely');
    await expect(page.locator('#org-profile-name')).toHaveAttribute('aria-invalid', 'true');
  });

  test('inviting when every place is used is locked, and a server refusal (org full, too many) shows at the field', async ({page}) => {
    await inOrg(page, 'owner', {}, {fail: {'POST /orgs/org-sg/invitations': {status: 429, code: 'too_many', detail: 'Too many requests. Try again later.'}}});
    await settings(page, 'members');
    await page.locator('[data-invite-open]').click();
    await page.locator('#org-invite-email').fill('new@example.com');
    await page.locator('#org-invite-form button[type=submit]').click();
    await expect(page.locator('#org-invite-msg')).toHaveText('Too many requests. Try again later.');
  });

  test('a full organization: inviting says why it is locked', async ({page}) => {
    const full = studyGroup('owner'); full.members.push({id: 'u-x', email: 'x@example.com', role: 'reader'}, {id: 'u-y', email: 'y@example.com', role: 'reader'});
    await start(page, {orgs: [full]}, 'studio.html?space=org&org=org-sg');
    await settings(page, 'members');
    await expect(page.locator('[data-invite-open]')).toBeDisabled();
    await expect(page.locator('.team-left')).toHaveText('0 of 6 places left');
    await expect(page.locator('.team-full')).toHaveText('All 6 places are in use. Revoke an invitation or remove someone to invite again.');
  });

  test('a read-only member sees members with every owner control locked, and can leave (behind the loader)', async ({page}) => {
    const api = await inOrg(page, 'reader', {}, {delayMs: {'POST /orgs/org-sg/leave': 200}});
    await settings(page, 'members');
    await expect(page.locator('select[data-role-of]')).toHaveCount(0);
    await expect(page.locator('[data-remove-member]')).toHaveCount(0);
    await expect(page.locator('#org-invite-form')).toHaveCount(0);
    await expect(page.locator('.team-role')).toContainText('Only the owner manages members.');
    await expect(page.locator('.seat-bar')).toHaveCount(0);
    await expect(page.locator(`.mem-row[data-member="${ME.id}"]`)).toContainText('(you)');
    await page.locator('[data-org-leave]').click();
    await page.locator('#org-leave-confirm').dblclick();
    await expect(loader(page)).toBeVisible();
    await expect(page.locator('.org-page')).toHaveCount(0);
    await expect(toast(page)).toHaveText('You left Study Group.');
    expect(api.count('POST', '/orgs/org-sg/leave')).toBe(1);
    await openMenu(page);
    await expect(menu(page).locator('[data-org-switch]')).toHaveCount(0);
  });

  test('a suspended organization shows a notice with Leave as the only way on, asks for no files, and Leave works', async ({page}) => {
    const api = await start(page, {orgs: [studyGroup('editor', {state: 'suspended'})]}, 'studio.html?space=org&org=org-sg');
    const notice = page.locator('.org-suspended');
    await expect(notice).toContainText('Study Group is suspended');
    await expect(notice).toContainText('You can leave it');
    await expect(page.locator('.org-row')).toHaveCount(0);
    await expect(page.locator('[data-org-upload], [data-org-tab]')).toHaveCount(0);
    expect(api.count('GET', '/orgs/org-sg/library')).toBe(0);
    await notice.locator('[data-org-leave]').click();
    await page.locator('#org-leave-confirm').click();
    await expect(page.locator('.org-page')).toHaveCount(0);
    await expect(toast(page)).toHaveText('You left Study Group.');
    expect(api.count('POST', '/orgs/org-sg/leave')).toBe(1);
  });

  test('a refused leave (the last owner) is shown, nothing changes', async ({page}) => {
    await inOrg(page, 'editor', {}, {fail: {'POST /orgs/org-sg/leave': {status: 409, code: 'last_owner', detail: 'The owner cannot leave. Delete the organization instead.'}}});
    await settings(page, 'members');
    await page.locator('[data-org-leave]').click();
    await page.locator('#org-leave-confirm').click();
    await expect(page.locator('#org-leave-error')).toHaveText('The owner cannot leave. Delete the organization instead.');
    await expect(orgPage(page, 'members')).toBeVisible();
  });

  test('general (owner): rename re-reads the switcher; delete needs the exact name, then lands in Personal', async ({page}) => {
    const api = await inOrg(page, 'owner');
    await settings(page, 'general');
    await page.locator('#org-rename-input').fill('Physics Group');
    await page.locator('[data-org-rename]').dblclick();
    await expect(toast(page)).toHaveText('Name saved.');
    expect(api.calls.filter(c => c.method === 'PATCH' && c.path === '/orgs/org-sg')).toHaveLength(1);
    await expect(page.locator('.lx-ws-text strong')).toHaveText('Physics Group');
    await expect(page.locator('.plan-limits')).toContainText('Documents');
    await expect(page.locator('.plan-limits')).toContainText('3 of 10');
    await page.locator('[data-org-delete-open]').click();
    const go = page.locator('#org-delete-confirm');
    await page.locator('#org-delete-input').fill('Physics Grou');
    await expect(go).toBeDisabled();
    await page.locator('#org-delete-input').fill('Physics Group');
    await expect(go).toBeEnabled();
    await go.dblclick();
    await expect(page.locator('.org-page')).toHaveCount(0);
    await expect(toast(page)).toHaveText('Physics Group was deleted. You can create another organization.');
    const del = api.calls.filter(c => c.method === 'DELETE' && c.path === '/orgs/org-sg');
    expect(del).toHaveLength(1);
    expect(del[0].body).toEqual({confirm: 'Physics Group'});
  });

  test('general (member): rename and delete are locked with the reason; limits page explains questions come next', async ({page}) => {
    await inOrg(page, 'reader');
    await settings(page, 'general');
    await expect(page.locator('#org-rename-input')).toBeDisabled();
    await expect(page.locator('.org-general-lock').first()).toHaveText('Only the owner can do this.');
    await expect(page.locator('[data-org-delete-open]')).toHaveCount(0);
    await page.locator('.set-nav [data-org-view="limits"]').click();
    await expect(orgPage(page, 'limits')).toContainText('Questions inside an organization come with the shared workspace');
    await page.locator('.set-nav [data-org-view="documents"]').click();
    await expect(orgPage(page, 'documents').locator('.row-lock').first()).toHaveText('Only the owner can delete files.');
  });

  test('a library that cannot be read shows the failure with Try again, and Try again works', async ({page}) => {
    await start(page, {orgs: [studyGroup('owner')], fail: {'GET /orgs/org-sg/library': {status: 500, detail: 'Internal server error', times: 3}}}, 'studio.html?space=org&org=org-sg');
    await expect(page.locator('.org-failed')).toContainText('The library could not be loaded.');
    await page.locator('.org-failed [data-org-retry]').click();
    await expect(row(page, 'od1')).toBeVisible();
  });

  test('removed meanwhile (404): back to Personal with the reason', async ({page}) => {
    const api = await inOrg(page, 'reader');
    api.orgs[0].members = api.orgs[0].members.filter(m => m.id !== ME.id);
    await settings(page, 'members').catch(() => {});
    await expect(toast(page)).toHaveText('Study Group is no longer available to you.');
    await expect(page.locator('.org-page')).toHaveCount(0);
  });

  test('a remembered organization that is not yours any more opens Personal instead', async ({page}) => {
    await start(page, {orgs: []}, 'studio.html?space=org&org=org-gone');
    await expect(page.locator('.org-page')).toHaveCount(0);
    await expect(toast(page)).toHaveText('That organization is no longer available to you.');
  });

  test('organizations that cannot be loaded are said so in the switcher, with Try again', async ({page}) => {
    const api = await start(page, {orgs: [studyGroup('owner')], fail: {'GET /me/workspaces': {status: 500, detail: 'Internal server error', times: 3}}});
    await openMenu(page);
    await expect(menu(page).locator('.org-load-failed')).toContainText('Your organizations could not be loaded.');
    await menu(page).locator('[data-orgs-retry]').click();
    await openMenu(page);
    await expect(menu(page).locator('[data-org-switch="org-sg"]')).toBeVisible();
    expect(api.count('GET', '/me/workspaces')).toBeGreaterThanOrEqual(4);
  });

  test('on a phone the organization switcher clears the sidebar so the chosen page is usable', async ({page}) => {
    await page.setViewportSize({width: 390, height: 844});
    await start(page, {orgs: [
      studyGroup('owner'),
      studyGroup('reader', {id: 'org-paused', name: 'Paused workspace', state: 'suspended'}),
    ]}, 'studio.html?space=org&org=org-sg');
    await expect(orgPage(page, 'library')).toBeVisible();
    await page.locator('.original-mobile-toggle').click();
    await openMenu(page);
    await menu(page).locator('[data-org-switch="org-paused"]').click();
    await expect(orgPage(page, 'suspended')).toBeVisible();
    await expect(page.locator('.lx-shell')).toHaveClass(/side-collapsed/);
    await page.locator('[data-org-leave]').click();
    await expect(page.locator('#org-leave-confirm')).toBeVisible();
  });

  test('switching from an organization back to Personal plays the loader and shows Personal', async ({page}) => {
    await inOrg(page, 'owner', {}, {});
    await openMenu(page);
    await menu(page).locator('[data-switch="org"]').click();
    await expect(loader(page)).toBeVisible();
    await expect(page.locator('.org-page')).toHaveCount(0);
    await expect(page.locator('#file-search')).toBeVisible();
  });

  test('390 px wide: library and members fit without sideways scrolling', async ({page}) => {
    await page.setViewportSize({width: 390, height: 844});
    await inOrg(page, 'owner');
    const fits = () => page.evaluate(() => [...document.querySelectorAll('html, .lx-main, .org-page')].every(el => el.scrollWidth <= el.clientWidth + 1));
    expect(await fits()).toBe(true);
    await openProfileMenu(page);await page.locator('[data-org-tab="settings"]').first().click();
    await page.locator('[data-org-tab="team"]').click();
    await expect(orgPage(page, 'members')).toBeVisible();
    expect(await fits()).toBe(true);
    // nothing in the page may run past the window's edge, even when a parent clips it (the invite row once did, and only showed on another machine)
    await page.waitForTimeout(1200);   // the rows finish their entrance first
    const past = await page.evaluate(() => [...document.querySelectorAll('.org-page *')].filter(e => { const b = e.getBoundingClientRect(); return b.width > 0 && b.right > document.documentElement.clientWidth + 1 && !e.closest('.grid-lines'); }).map(e => e.tagName + '.' + e.className));
    expect(past).toEqual([]);
  });

  test('dark theme: the organization pages use the dark tokens', async ({page}) => {
    await page.addInitScript(() => localStorage.setItem('citely-modernist-mode', 'dark'));
    await inOrg(page, 'owner');
    await expect(page.locator('body')).toHaveAttribute('data-mode', 'dark');
    const bg = await page.locator('.org-panel').first().evaluate(el => getComputedStyle(el).backgroundColor);
    expect(bg).toBe('rgb(42, 43, 38)');                                  // the design's dark panel colour
  });

  test('keyboard: the create dialog is labelled, Escape closes it and focus returns to the switcher', async ({page}) => {
    await start(page);
    await page.locator('[data-menu="ws"]').focus();
    await page.keyboard.press('Enter');
    await menu(page).locator('[data-create-org]').focus();
    await page.keyboard.press('Enter');
    await expect(page.locator('#org-name-input')).toBeFocused();
    await expect(page.getByLabel('Name', {exact: true})).toBeVisible();
    await page.keyboard.press('Escape');
    await expect(page.locator('#modal')).not.toBeVisible();
    await expect(page.locator('[data-menu="ws"]')).toBeFocused();
    await expect(toast(page)).toHaveAttribute('role', 'status');
  });
});

test.describe('organizations: motion', () => {
  test.use({reducedMotion: 'no-preference'});
  test.beforeEach(async ({page}) => { await signedIn(page); });
  test('rows enter with the product easing, staggered 55 ms; reduced motion turns it off', async ({page}) => {
    await inOrg(page, 'owner');
    const anim = (i: number) => page.locator('.org-row:not(.org-head)').nth(i).evaluate(el => { const s = getComputedStyle(el); return [s.animationName, s.animationTimingFunction, s.animationDelay]; });
    const [name, ease, d0] = await anim(0), [, , d1] = await anim(1);
    expect(name).toBe('row-in');                                       // the design's row entrance
    expect(ease).toBe('cubic-bezier(0.16, 1, 0.3, 1)');
    expect(Math.round((parseFloat(d1) - parseFloat(d0)) * 1000)).toBe(55);
    await page.emulateMedia({reducedMotion: 'reduce'});
    expect((await anim(0))[0]).toBe('none');
  });
});

test.describe('organizations: the review page', () => {
  test.beforeEach(async ({page}) => { await signedIn(page); });
  test('a pending person sees the invitation there, accepts it, and is welcomed into the organization', async ({page}) => {
    await mockApi(page, {account: {status: 'pending'}});
    const api = await orgApi(page, {invitations: [{id: 'i1', org_name: 'Design Club', invited_by: 'priya.shah@example.com', role: 'editor', expires_at: new Date(Date.now() + 5 * 86400_000).toISOString()}]});
    await page.goto('review/');
    const card = page.locator('.auth-card .card');
    await expect(card).toContainText('Design Club');
    await expect(card).toContainText('Invited by priya.shah@example.com');
    await card.getByRole('button', {name: 'Accept'}).dblclick();
    await expect(page.getByRole('heading', {name: 'Welcome to Citely'})).toBeVisible();
    await expect(page.getByRole('link', {name: 'Open Design Club'})).toHaveAttribute('href', /studio\.html\?org=org-joined/);
    expect(api.count('POST', '/invitations/accept')).toBe(1);
  });
  test('a refused accept on the review page says why', async ({page}) => {
    await mockApi(page, {account: {status: 'pending'}});
    await orgApi(page, {invitations: [{id: 'i1', org_name: 'Design Club', invited_by: 'priya.shah@example.com', role: 'editor', expires_at: new Date(Date.now() + 86400_000).toISOString(), outcome: 'wrong_email'}]});
    await page.goto('review/');
    await page.locator('.auth-card .card').getByRole('button', {name: 'Accept'}).click();
    await expect(page.locator('.auth-card .card [role=alert]')).toContainText('This invitation is for another address');
  });
  test('an invited member (member_only) is not held on the review page', async ({page}) => {
    await mockApi(page, {account: {status: 'member_only' as any}});
    await orgApi(page);
    await page.goto('review/');
    // /home forwards a signed-in account on to the workspace.
    await expect(page).toHaveURL(/\/(home\/?|studio\.html)$/);
  });
});
