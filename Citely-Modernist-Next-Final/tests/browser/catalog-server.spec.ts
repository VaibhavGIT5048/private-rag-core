import {test, expect, Page} from '@playwright/test';
import {mockApi, signedIn, MockOptions} from './mock-api';
import {catalogApi, CatalogOptions} from './catalog-mock';

test.beforeEach(async ({page}) => { await signedIn(page); });

async function open(page: Page, catalogOpts: CatalogOptions = {}, mockOpts: MockOptions = {}) {
  const api = await mockApi(page, mockOpts);
  const server = await catalogApi(page, catalogOpts);
  await page.goto('studio.html?space=org');
  await expect(page.locator('#file-search')).toBeVisible();
  return {api, server};
}
const writes = (server: {calls: {method: string; path: string; body: any}[]}) => server.calls.map(c => `${c.method} ${c.path}`);
const toast = (page: Page) => page.locator('#toast');

test('boot in server mode: asks as the new frontend, shows the server catalog, never touches the legacy record', async ({page}) => {
  const server = await (async () => { await mockApi(page); const s = await catalogApi(page); s.catalog.orgs[0].spaces[0].folders.push({id: 'f-reports', name: 'Reports'}); s.catalog.orgs[0].spaces[0].docs[0].folder = 'f-reports'; return s; })();
  await page.goto('studio.html?space=org');
  await expect(page.locator('#file-search')).toBeVisible();
  await expect(page.locator('.lx-folders')).toContainText('Reports');
  expect(server.gets[0].client).toBe('catalog-1');
  expect(server.legacy).toEqual([]);                                  // not read, not written
  await expect(page.locator('[data-file-id="doc1"]')).toBeVisible();
});

test('create folder without a selection: one POST with an id, the space and no documents', async ({page}) => {
  const {server} = await open(page);
  await page.locator('[data-new-folder]').click();
  await page.locator('#folder-name').fill('Reports');
  await page.locator('#folder-form button.primary').click();
  await expect(toast(page)).toHaveText('Folder created.');
  await expect(page.locator('.lx-folders')).toContainText('Reports');
  expect(writes(server)).toEqual(['POST /catalog/folders']);
  const body = server.calls[0].body;
  expect(body).toMatchObject({space_id: 'org', name: 'Reports', document_ids: []});
  expect(typeof body.id).toBe('string');
  expect(server.catalog.orgs[0].spaces[0].folders.map((f: any) => f.name)).toEqual(['Reports']);
  expect(server.legacy).toEqual([]);
});

test('create folder with a selection: the documents travel in the same call', async ({page}) => {
  const {server} = await open(page);
  await page.locator('[data-select="doc1"]').check();
  await page.locator('[data-group]').click();
  await page.locator('#folder-name').fill('Chosen');
  await page.locator('#folder-form button.primary').click();
  await expect(toast(page)).toHaveText('Folder created.');
  expect(writes(server)).toEqual(['POST /catalog/folders']);
  expect(server.calls[0].body.document_ids).toEqual(['doc1']);
  const folder = server.catalog.orgs[0].spaces[0].folders[0];
  expect(server.catalog.orgs[0].spaces[0].docs.find((d: any) => d.id === 'doc1').folder).toBe(folder.id);
});

test('a refused folder shows the server message and leaves no folder behind', async ({page}) => {
  const {server} = await open(page, {fail: {'POST /catalog/folders': {status: 409, detail: 'A folder with that name already exists.'}}});
  await page.locator('[data-new-folder]').click();
  await page.locator('#folder-name').fill('Reports');
  await page.locator('#folder-form button.primary').click();
  await expect(page.locator('#folder-error')).toHaveText('A folder with that name already exists.');
  await expect(page.locator('#folder-form button.primary')).toBeEnabled();
  await expect(page.locator('.lx-folders')).not.toContainText('Reports');
  expect(server.legacy).toEqual([]);
});

test('move documents: one PUT /catalog/placements for the space', async ({page}) => {
  const {server} = await open(page);
  await page.locator('[data-new-folder]').click();
  await page.locator('#folder-name').fill('Target');
  await page.locator('#folder-form button.primary').click();
  await expect(toast(page)).toHaveText('Folder created.');
  const folder = server.catalog.orgs[0].spaces[0].folders[0];
  await page.locator('[data-select="doc2"]').check();
  await page.locator('[data-move]').click();
  await page.locator('#move-target').selectOption(folder.id);
  await page.getByRole('button', {name: 'Move files', exact: true}).click();
  await expect(toast(page)).toHaveText('Files moved.');
  expect(writes(server)).toEqual(['POST /catalog/folders', 'PUT /catalog/placements']);
  expect(server.calls[1].body).toEqual({space_id: 'org', folder_id: folder.id, document_ids: ['doc2']});
  expect(server.legacy).toEqual([]);
});

test('delete a folder and keep its documents: one DELETE, the documents move to All files', async ({page}) => {
  const {server} = await open(page);
  await page.locator('[data-select="doc1"]').check();
  await page.locator('[data-group]').click();
  await page.locator('#folder-name').fill('Temp');
  await page.locator('#folder-form button.primary').click();
  await expect(toast(page)).toHaveText('Folder created.');
  const folder = server.catalog.orgs[0].spaces[0].folders[0];
  await page.locator(`.lx-place[data-folder="${folder.id}"]`).click();
  await page.locator(`[data-delete-folder="${folder.id}"]`).click();
  await page.locator('#delete-confirm').click();
  await expect(toast(page)).toHaveText('Folder deleted. Its documents moved to All files.');
  expect(writes(server)).toEqual(['POST /catalog/folders', `DELETE /catalog/folders/${folder.id}`]);
  expect(server.catalog.orgs[0].spaces[0].docs.find((d: any) => d.id === 'doc1').folder).toBeNull();
  expect(server.legacy).toEqual([]);
});

test('collections: create, add sources, edit sources, delete: one call each', async ({page}) => {
  const {server} = await open(page);
  await page.locator('[data-select="doc1"]').check();
  await page.locator('[data-add-collection]').click();
  await page.locator('#collection-name').fill('Reading list');
  await page.getByRole('button', {name: 'Create collection', exact: true}).click();
  await expect(toast(page)).toHaveText('Collection created.');
  const collection = server.catalog.orgs[0].spaces[0].collections[0];
  expect(server.calls[0]).toMatchObject({method: 'POST', path: '/catalog/collections', body: {space_id: 'org', name: 'Reading list', document_ids: ['doc1']}});
  expect(server.calls[0].body.id).toBe(collection.id);

  await page.locator('[data-select="doc2"]').check();
  await page.locator('[data-add-collection]').click();
  await page.getByRole('button', {name: 'Add sources', exact: true}).click();
  await expect(toast(page)).toHaveText('Sources added to collection.');
  expect(server.calls[1]).toMatchObject({method: 'POST', path: `/catalog/collections/${collection.id}/documents`, body: {document_ids: ['doc2']}});

  await page.locator('[data-view="collections"]').click();
  await page.locator('[data-collection]').filter({hasText: 'Reading list'}).click();
  await page.locator('[data-edit-collection]').click();
  await page.locator('input[name="collection-source"][value="doc1"]').uncheck();
  await page.getByRole('button', {name: 'Save sources'}).click();
  await expect(toast(page)).toHaveText('Collection sources saved.');
  expect(server.calls[2]).toMatchObject({method: 'PUT', path: `/catalog/collections/${collection.id}`, body: {document_ids: ['doc2']}});
  expect(collection.documentIds).toEqual(['doc2']);

  await page.locator('[data-delete-collection]').click();
  await page.locator('#remove-collection-form button').click();
  await expect(toast(page)).toHaveText('Collection removed. Sources kept.');
  expect(server.calls[3]).toMatchObject({method: 'DELETE', path: `/catalog/collections/${collection.id}`});
  expect(server.catalog.orgs[0].spaces[0].collections).toEqual([]);
  expect(server.legacy).toEqual([]);
});

test('set a category and clear it: PATCH per document, an empty label for a cleared one', async ({page}) => {
  const {server} = await open(page);
  await page.locator('[data-category-doc="doc1"]').click();
  await page.locator('#category-name').fill('Finance');
  await page.getByRole('button', {name: 'Save category', exact: true}).click();
  await expect(toast(page)).toHaveText('Category saved.');
  await expect(page.locator('[data-category-doc="doc1"]')).toHaveText('Finance');
  expect(server.calls[0]).toMatchObject({method: 'PATCH', path: '/documents/doc1/category', body: {label: 'Finance'}});

  await page.locator('[data-category-doc="doc1"]').click();
  await page.locator('#category-name').fill('');
  await page.getByRole('button', {name: 'Save category', exact: true}).click();
  await expect(page.locator('[data-category-doc="doc1"]')).toHaveText('Uncategorized');
  expect(server.calls[1].body).toEqual({label: ''});

  await page.locator('[data-select="doc1"]').check();
  await page.locator('[data-select="doc2"]').check();
  await page.locator('[data-category]').click();
  await page.locator('#category-name').fill('Both');
  await page.getByRole('button', {name: 'Save category', exact: true}).click();
  await expect(page.locator('#modal')).not.toBeVisible();           // (the toast of the earlier save may still be showing)
  expect(server.calls.slice(2).map(c => c.path)).toEqual(['/documents/doc1/category', '/documents/doc2/category']);
  expect(server.legacy).toEqual([]);
});

test('settings: the name goes to the account (PATCH /me/name, no revision), the workspace rename is a PATCH, and the profile record is only written for the other settings', async ({page}) => {
  const {server} = await open(page);
  await page.locator('[data-menu="avatar"]').first().click();await page.locator('[data-view="settings"]').first().click();
  await expect(page.getByLabel('Display name', {exact: true})).toHaveValue('Server Ada');       // an older profile name stands in until one is saved
  await page.getByLabel('Display name', {exact: true}).fill('Ada Lovelace');
  await page.getByLabel('Workspace name', {exact: true}).fill('Analytical desk');
  const named = page.waitForRequest(r => r.method() === 'PATCH' && r.url().endsWith('/me/name'));
  await page.getByRole('button', {name: 'Save changes', exact: true}).click();
  expect((await named).postDataJSON()).toEqual({name: 'Ada Lovelace'});
  await expect(toast(page)).toHaveText('Settings saved.');
  expect(writes(server)).toEqual(['PATCH /catalog/spaces/org']);          // nothing in the profile record changed, so it is not written
  expect(server.calls[0].body).toEqual({name: 'Analytical desk'});
  expect(server.revision()).toBe(3);

  await page.locator('[data-settings-tab="Appearance"]').click();
  await page.getByRole('switch', {name: 'Compact rows'}).click();
  await expect(toast(page)).toHaveText('Settings saved.');
  await expect(page.getByRole('switch', {name: 'Compact rows'})).toHaveAttribute('aria-checked', 'true');
  expect(server.calls[1]).toEqual({method: 'PUT', path: '/me/profile', body: {profile: {name: 'Server Ada', compact: true}, revision: 3}});
  expect(server.legacy).toEqual([]);
});

test('settings: a profile saved elsewhere (409) shows the server message and keeps the old setting', async ({page}) => {
  const {server} = await open(page);
  server.setRevision(9);                                                // another tab saved the profile meanwhile
  await page.locator('[data-menu="avatar"]').first().click();await page.locator('[data-view="settings"]').first().click();
  await page.locator('[data-settings-tab="Appearance"]').click();
  await page.getByRole('switch', {name: 'Compact rows'}).click();
  await expect(page.locator('#appearance-error')).toHaveText('Your profile was saved elsewhere. Reload to continue.');
  await expect(page.getByRole('switch', {name: 'Compact rows'})).toHaveAttribute('aria-checked', 'false');   // the switch shows what the server kept
  expect(server.catalog.profile).toEqual({name: 'Server Ada'});
  expect(server.legacy).toEqual([]);
});

test('create and rename a workspace: POST then PATCH /catalog/spaces', async ({page}) => {
  const {server} = await open(page);
  await page.locator('[data-menu="ws"]').click();
  await page.locator('[data-newspace]').first().click();
  await page.locator('#new-name').fill('Projects');
  await page.getByRole('button', {name: 'Create', exact: true}).click();
  await expect(toast(page)).toHaveText('Workspace saved.');
  const created = server.catalog.orgs[0].spaces.find((s: any) => s.name === 'Projects');
  expect(server.calls[0]).toMatchObject({method: 'POST', path: '/catalog/spaces', body: {id: created.id, name: 'Projects'}});

  await page.locator('[data-menu="ws"]').click();
  await page.locator('[data-rename]').click();
  await page.locator('#new-name').fill('Projects 2');
  await page.getByRole('button', {name: 'Save name', exact: true}).click();
  await expect(toast(page)).toHaveText('Workspace saved.');
  expect(server.calls[1]).toMatchObject({method: 'PATCH', path: `/catalog/spaces/${created.id}`, body: {name: 'Projects 2'}});
  expect(server.legacy).toEqual([]);
});

test('create organization opens the organization dialog (Story A), not the folder-catalog workspace form, and sends nothing to the catalog', async ({page}) => {
  const {server} = await open(page);
  await page.locator('[data-menu="ws"]').click();
  await page.locator('[data-create-org]').click();
  await expect(page.locator('#modal h2')).toHaveText('Create an organization');
  await expect(page.locator('#new-name')).toHaveCount(0);
  expect(server.calls).toEqual([]);
});

test('an upload names its destination (space and folder) and a retry of the row names it again', async ({page}) => {
  const {server} = await open(page, {}, {jobFailsFor: ['dest.txt']});
  await page.locator('[data-new-folder]').click();
  await page.locator('#folder-name').fill('Inbox');
  await page.locator('#folder-form button.primary').click();
  await expect(toast(page)).toHaveText('Folder created.');
  const folder = server.catalog.orgs[0].spaces[0].folders[0];
  await page.locator(`.lx-place[data-folder="${folder.id}"]`).click();
  await page.locator('[data-upload]').first().click();
  await page.locator('#upload-input').setInputFiles({name: 'dest.txt', mimeType: 'text/plain', buffer: Buffer.from('hello')});
  await expect(page.locator('[data-file-id]').filter({hasText: 'dest.txt'}).locator('.status')).toContainText('Failed', {timeout: 15000});
  expect(server.uploads).toHaveLength(1);
  expect(server.uploads[0]).toMatchObject({space_id: 'org', folder_id: folder.id});
  await page.locator('[data-retry]').first().click();
  await expect.poll(() => server.uploads.length).toBe(2);
  expect(server.uploads[1]).toEqual(server.uploads[0]);                  // same row id, same destination
  expect(server.legacy).toEqual([]);
});

test('an upload in All files names the space and no folder', async ({page}) => {
  const {server} = await open(page);
  await page.locator('[data-upload]').first().click();
  await page.locator('#upload-input').setInputFiles({name: 'root.txt', mimeType: 'text/plain', buffer: Buffer.from('hello')});
  await expect(page.locator('[data-file-id]').filter({hasText: 'root.txt'}).locator('.status')).toHaveText('Ready', {timeout: 15000});
  expect(server.uploads[0].space_id).toBe('org');
  expect(server.uploads[0].folder_id).toBeUndefined();
  expect(server.legacy).toEqual([]);
});

test('a document uploaded while a collection is open joins that collection on the server, in the upload itself', async ({page}) => {
  const {server} = await open(page);
  await page.locator('[data-select="doc1"]').check();
  await page.locator('[data-add-collection]').click();
  await page.locator('#collection-name').fill('Open set');
  await page.getByRole('button', {name: 'Create collection', exact: true}).click();
  await expect(toast(page)).toHaveText('Collection created.');
  const collection = server.catalog.orgs[0].spaces[0].collections[0];
  await page.locator('[data-view="collections"]').click();
  await page.locator('[data-collection]').filter({hasText: 'Open set'}).click();
  await page.locator('[data-upload]').first().click();
  await page.locator('#upload-input').setInputFiles({name: 'inset.txt', mimeType: 'text/plain', buffer: Buffer.from('hello')});
  await expect(page.locator('[data-file-id]').filter({hasText: 'inset.txt'}).locator('.status')).toHaveText('Ready', {timeout: 15000});
  // The upload itself names the collection and the server adds the document in the step that makes it ready: the page makes no call of its own.
  expect(server.uploads.at(-1)!.collection_ids).toEqual([collection.id]);
  expect(server.calls.filter(c => c.path === `/catalog/collections/${collection.id}/documents`)).toEqual([]);
  expect(server.legacy).toEqual([]);
});

test('Copy workspace is one POST /catalog/import with a new space, renamed folders and placements', async ({page}) => {
  const {server} = await open(page);
  await page.locator('[data-select="doc1"]').check();
  await page.locator('[data-group]').click();
  await page.locator('#folder-name').fill('Src');
  await page.locator('#folder-form button.primary').click();
  await expect(toast(page)).toHaveText('Folder created.');
  const folder = server.catalog.orgs[0].spaces[0].folders[0];
  await page.locator('[data-menu="avatar"]').click();
  await page.locator('[data-manage]').click();
  await page.locator('#copy-workspace').click();
  await page.locator('#copy-name').fill('Copy of work');
  await page.locator('#copy-submit').click();
  await expect(toast(page)).toHaveText('Workspace copied. Source highlights remain shared.');
  const imports = server.calls.filter(c => c.path === '/catalog/import');
  expect(imports).toHaveLength(1);
  const body = imports[0].body;
  expect(body.new_space).toMatchObject({name: 'Copy of work'});
  expect(body.target_space_id).toBeNull();
  expect(body.folders).toHaveLength(1);
  expect(body.folders[0].name).toBe('Src');
  expect(body.folders[0].id).not.toBe(folder.id);                        // a new identity
  expect(body.placements).toEqual(expect.arrayContaining([{document_id: 'doc1', folder_id: body.folders[0].id}, {document_id: 'doc2', folder_id: null}]));
  expect(server.legacy).toEqual([]);                                      // the stale record is never read over the live catalog
});

test('Import bundle into an existing workspace is one POST /catalog/import', async ({page}) => {
  const {server} = await open(page);
  await page.locator('[data-menu="avatar"]').click();
  await page.locator('[data-manage]').click();
  const bundle = {format: 'citely-workspace-v1', exportedAt: '2026-11-01T00:00:00Z', records: {},
    workspace: {id: 'x', name: 'Imported', docs: [{id: 'doc2', name: 'Beta report.txt', pages: 1, folder: 'bf'}], folders: [{id: 'bf', name: 'Bundle folder'}],
      collections: [{id: 'bc', name: 'Bundle set', documentIds: ['doc2']}]}};
  await page.locator('#import-workspace').setInputFiles({name: 'b.json', mimeType: 'application/json', buffer: Buffer.from(JSON.stringify(bundle))});
  await page.locator('#copy-destination').selectOption('sp2');
  await page.locator('#copy-submit').click();
  await expect(toast(page)).toHaveText('Workspace copied. Source highlights remain shared.');
  const imports = server.calls.filter(c => c.path === '/catalog/import');
  expect(imports).toHaveLength(1);
  const body = imports[0].body;
  expect(body.new_space).toBeNull();
  expect(body.target_space_id).toBe('sp2');
  expect(body.collections).toHaveLength(1);
  expect(body.collections[0]).toMatchObject({name: 'Bundle set', document_ids: ['doc2']});
  expect(body.placements).toEqual([{document_id: 'doc2', folder_id: body.folders[0].id}]);
  expect(server.legacy).toEqual([]);
});

test('migrating: the loader says to reload in a moment, and nothing is written', async ({page}) => {
  await mockApi(page);
  const server = await catalogApi(page, {mode: 'migrating'});
  await page.goto('studio.html?space=org');
  await expect(page.locator('[data-citely-loader]').getByRole('alert')).toContainText('Your folders are being moved to the new version. Reload this page in a moment.');
  expect(server.legacy).toEqual([]);
  expect(server.calls).toEqual([]);
});

test('a failing GET /catalog (500) is a boot error, not legacy', async ({page}) => {
  await mockApi(page);
  const server = await catalogApi(page, {catalogStatus: 500});
  await page.goto('studio.html?space=org');
  await expect(page.locator('[data-citely-loader]').getByRole('alert')).toBeVisible({timeout: 15000});
  expect(server.legacy).toEqual([]);
});

test('legacy: a catalog save answering 423 shows the message, and the page stops saving the catalog', async ({page}) => {
  const {api} = await open(page, {mode: 'legacy'});
  const moved = 'Your folders moved to the new version of Citely. Reload this page.';
  await page.route(/127\.0\.0\.1:8000\/state\/catalog/, r => r.request().method() === 'PUT' ? r.fulfill({status: 423, json: {detail: moved}}) : r.fallback());
  const puts = () => api.log.filter(r => r.method === 'PUT' && r.path === '/state/catalog').length;
  await page.locator('[data-new-folder]').click();
  await page.locator('#folder-name').fill('First');
  await page.locator('#folder-form button.primary').click();
  await expect(page.locator('#folder-error')).toHaveText(moved);
  await expect(page.locator('.lx-folders')).not.toContainText('First');
  const after = puts();
  await page.locator('#folder-name').fill('Second');
  await page.locator('#folder-form button.primary').click();
  await expect(page.locator('#folder-error')).toHaveText(moved);
  expect(puts()).toBe(after);                                             // no second request, no loop
});

test('legacy: GET /catalog answering 404 (an older server) works exactly as before', async ({page}) => {
  const {api, server} = await open(page, {mode: 'missing'});
  expect(server.gets.length).toBeGreaterThan(0);
  await page.locator('[data-new-folder]').click();
  await page.locator('#folder-name').fill('Old way');
  await page.locator('#folder-form button.primary').click();
  await expect(toast(page)).toHaveText('Folder created.');
  expect(server.calls).toEqual([]);                                       // no granular call
  expect(api.records.get('catalog')!.value.orgs[0].spaces[0].folders.map((f: any) => f.name)).toEqual(['Old way']);
});

test('legacy: a server that answers legacy keeps the browser-written record', async ({page}) => {
  const {api, server} = await open(page, {mode: 'legacy'});
  await page.locator('[data-new-folder]').click();
  await page.locator('#folder-name').fill('Still legacy');
  await page.locator('#folder-form button.primary').click();
  await expect(toast(page)).toHaveText('Folder created.');
  expect(server.calls).toEqual([]);
  expect(api.records.get('catalog')!.value.orgs[0].spaces[0].folders.map((f: any) => f.name)).toEqual(['Still legacy']);
});

test('settings: two quick taps on Compact rows send one save, and the switch ends up where the server is', async ({page}) => {
  const {server} = await open(page);
  await page.route('**/me/profile', async route => { if (route.request().method() === 'PUT') await new Promise(r => setTimeout(r, 700)); await route.fallback(); });
  await page.locator('[data-menu="avatar"]').first().click();await page.locator('[data-view="settings"]').first().click();
  await page.locator('[data-settings-tab="Appearance"]').click();
  const sw = page.getByRole('switch', {name: 'Compact rows'});
  await sw.click();
  await sw.click({force: true});
  await expect(toast(page)).toHaveText('Settings saved.');
  expect(writes(server).filter(w => w === 'PUT /me/profile').length).toBe(1);
  await expect(sw).toHaveAttribute('aria-checked', String(server.catalog.profile.compact === true));
  expect(server.catalog.profile.compact).toBe(true);
});

test('avatar: a pick is saved as exactly the shape the server validates, and the account avatar draws it', async ({page}) => {
  const {server} = await open(page);
  await page.locator('[data-menu="avatar"]').first().click();await page.locator('[data-view="settings"]').first().click();
  await page.locator('[data-av="sugg"]').first().click();
  await expect.poll(() => writes(server).includes('PUT /me/profile')).toBe(true);
  const saved = server.calls.find(c => c.path === '/me/profile')!.body.profile.avatar;
  expect(Object.keys(saved).sort()).toEqual(['bg', 'hairColor', 'initials', 'parts', 'skin', 'theme']);   // no screen state (tab, group, seed) is saved
  expect(saved.initials).toBe(false);
  await expect(page.locator('.lx-avatar .rd-avatar')).toHaveCount(1);
});

test('avatar: when the save is refused (409) the page says so and goes back to the avatar the server holds', async ({page}) => {
  const {server} = await open(page, {fail: {'PUT /me/profile': {status: 409, detail: 'Your profile was saved elsewhere. Reload to continue.'}}});
  await page.locator('[data-menu="avatar"]').first().click();await page.locator('[data-view="settings"]').first().click();
  await page.locator('[data-av="sugg"]').first().click();
  await expect(toast(page)).toContainText('Your profile was saved elsewhere. Reload to continue.');
  await expect(page.locator('.lx-avatar .rd-avatar')).toHaveCount(0);          // the server never stored it, so the page does not keep it
  expect(server.catalog.profile.avatar).toBeUndefined();
});
