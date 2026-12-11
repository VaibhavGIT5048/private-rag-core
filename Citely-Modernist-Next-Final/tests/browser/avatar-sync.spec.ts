import {test, expect, Page} from '@playwright/test';
import {mockApi, signedIn} from './mock-api';
import {orgApi, studyGroup} from './org-mock';
import {liveApi, userMsg, citelyMsg, DEFAULT_PAGES} from './live-mock';
import {catalogApi} from './catalog-mock';

// A person's avatar is one saved setting on the server (their profile). Every picture of them, in every workspace, is a copy that is
// read again: the library's Uploaded by column, the Team cards, the chat desk and a second tab of their own all follow a change
// without a refresh (2026-12-11).
const AV1 = {theme: 'micah', skin: 6, hairColor: 0, bg: 0, parts: {mouth: 'smile'}, initials: false};
const AV2 = {theme: 'micah', skin: 2, hairColor: 5, bg: 3, parts: {mouth: 'smile'}, initials: false};
const picture = (loc: ReturnType<Page['locator']>) => loc.locator('.rd-avatar').first();

async function library(page: Page) {
  await page.clock.install();
  await signedIn(page); await mockApi(page, {me: {name: 'Test Person'} as any});
  const api = await orgApi(page, {orgs: [studyGroup('owner')]});
  await page.goto('studio.html?space=org&org=org-sg');
  await expect(page.locator('[data-file-id="od1"]')).toBeVisible();
  return api;
}
const priyasFile = (api: Awaited<ReturnType<typeof library>>) => api.orgs[0].docs!.find(d => d.id === 'od1')!;

test.describe('avatars follow a change without a refresh', () => {
  test('library: Uploaded by draws the uploader\'s picture, and a changed avatar replaces it at the next read', async ({page}) => {
    const api = await library(page);
    const cell = page.locator('[data-file-id="od1"] .org-by');
    await expect(cell.locator('.rd-avatar')).toHaveCount(0);                      // no avatar saved: initials
    priyasFile(api).uploaded_by.avatar = AV1;
    await page.clock.fastForward(11_000);
    await expect(picture(cell)).toBeVisible();
    const first = await picture(cell).innerHTML();
    priyasFile(api).uploaded_by.avatar = AV2;
    await page.clock.fastForward(11_000);
    await expect.poll(async () => picture(cell).innerHTML()).not.toBe(first);
    priyasFile(api).uploaded_by.avatar = null;                                    // reset to initials
    await page.clock.fastForward(11_000);
    await expect(cell.locator('.rd-avatar')).toHaveCount(0);
  });

  test('library: the row of a file still being added draws the uploader\'s picture too', async ({page}) => {
    const api = await library(page);
    api.orgs[0].uploading = [{id: 'job-9', filename: 'Being read.pdf', status: 'running', started_at: new Date().toISOString(),
      uploaded_by: {id: 'u-priya', email: null, name: 'Priya Shah', avatar: AV1}}];
    await page.clock.fastForward(11_000);
    await expect(picture(page.locator('[data-file-id="upload-job-9"]'))).toBeVisible();
  });

  test('Team: a member\'s card follows a changed avatar at the next read', async ({page}) => {
    const api = await library(page);
    await page.locator('[data-org-tab="team"]').click();
    const card = page.locator('.mem-card[data-member="u-priya"]');
    await expect(card).toBeVisible();
    api.orgs[0].members.find(m => m.id === 'u-priya')!.avatar = AV1;
    await page.clock.fastForward(11_000);
    await expect(picture(card)).toBeVisible();
    const first = await picture(card).innerHTML();
    api.orgs[0].members.find(m => m.id === 'u-priya')!.avatar = AV2;
    await page.clock.fastForward(11_000);
    await expect.poll(async () => picture(card).innerHTML()).not.toBe(first);
  });

  test('chat desk: a members frame redraws the author\'s picture in chat and in the people at the top', async ({page}) => {
    await signedIn(page); await mockApi(page);
    await orgApi(page, {orgs: [studyGroup('owner')]});
    const live = await liveApi(page, {role: 'owner', messages: [userMsg(1, 'u-asha', 'Has anyone read chapter 4?'), citelyMsg(2, userMsg(1, 'u-asha', 'x'), 'Yes.')], pages: DEFAULT_PAGES()});
    await page.goto('studio.html?space=org&org=org-sg');
    await page.locator('[data-org-open="od1"]').first().click();
    await expect(page.locator('.conn')).toHaveAttribute('data-state', 'live');
    const bubble = page.locator('#msgs .m[data-mid="m1"]');
    await expect(bubble).toBeVisible();
    await expect(bubble.locator('.rd-avatar')).toHaveCount(0);
    const card = (id: string, name: string, avatar: unknown) => ({id, name, role: 'editor', avatar});
    live.push({t: 'members', members: [card('u-me', 'Test Person', null), card('u-asha', 'Asha Rao', AV1), card('u-priya', 'Priya Shah', null), card('u-arjun', 'Arjun', null)]});
    await expect(picture(bubble)).toBeVisible();
    const first = await picture(bubble).innerHTML();
    live.push({t: 'members', members: [card('u-me', 'Test Person', null), card('u-asha', 'Asha Rao', AV2), card('u-priya', 'Priya Shah', null), card('u-arjun', 'Arjun', null)]});
    await expect.poll(async () => picture(bubble).innerHTML()).not.toBe(first);
  });

  test('chat desk: a malformed members frame is dropped and the people stay as they were', async ({page}) => {
    await signedIn(page); await mockApi(page);
    await orgApi(page, {orgs: [studyGroup('owner')]});
    const live = await liveApi(page, {role: 'owner', messages: [userMsg(1, 'u-asha', 'Hello')], pages: DEFAULT_PAGES(), avatars: {'u-asha': AV1}});
    await page.goto('studio.html?space=org&org=org-sg');
    await page.locator('[data-org-open="od1"]').first().click();
    const bubble = page.locator('#msgs .m[data-mid="m1"]');
    await expect(picture(bubble)).toBeVisible();
    live.push({t: 'members', members: [{id: 7, name: {}, avatar: '<img src=x onerror="window.__pwned=1">'}]});
    await page.waitForTimeout(300);
    await expect(picture(bubble)).toBeVisible();
    expect(await page.evaluate(() => (window as any).__pwned)).toBeUndefined();
  });

  test('your own avatar changed in another tab or on another device shows here when you come back to this page', async ({page}) => {
    await signedIn(page); await mockApi(page);
    const server = await catalogApi(page);
    await page.goto('studio.html?space=org');
    await expect(page.locator('#file-search')).toBeVisible();
    await expect(page.locator('.lx-avatar .rd-avatar')).toHaveCount(0);
    server.saveElsewhere({...server.catalog.profile, avatar: AV1});                  // saved elsewhere
    await page.evaluate(() => window.dispatchEvent(new Event('focus')));
    await expect(page.locator('.lx-avatar .rd-avatar')).toHaveCount(1);
  });

  test('pen test: a forged message on the avatar channel changes nothing by itself (the page reads the server, never the message) and runs no markup', async ({page}) => {
    await signedIn(page); await mockApi(page);
    const server = await catalogApi(page);
    await page.goto('studio.html?space=org');
    await expect(page.locator('#file-search')).toBeVisible();
    const before = server.calls.length, reads = () => 0;
    void before; void reads;
    await page.evaluate(() => {
      const evil = new BroadcastChannel('citely-profile');
      evil.postMessage({avatar: {theme: '<img src=x onerror="window.__pwned=1">'}, profile: {name: '<img src=x onerror="window.__pwned=1">'}});
      evil.postMessage('<img src=x onerror="window.__pwned=1">');
    });
    await page.waitForTimeout(500);
    await expect(page.locator('.lx-avatar .rd-avatar')).toHaveCount(0);                     // the server holds no avatar: none is drawn
    await expect(page.locator('body')).not.toContainText('onerror');
    expect(await page.evaluate(() => (window as any).__pwned)).toBeUndefined();
    server.saveElsewhere({...server.catalog.profile, avatar: AV1});                          // only a real change on the server shows
    await page.evaluate(() => new BroadcastChannel('citely-profile').postMessage('saved'));
    await expect(page.locator('.lx-avatar .rd-avatar')).toHaveCount(1);
  });
});
