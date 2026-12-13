import {test, expect, Page} from '@playwright/test';
import {mockApi, signedIn, markDocument, isSameDocument} from './mock-api';
import {orgApi, studyGroup} from './org-mock';

// The browser's Back arrow never shows a sign-in page to someone who is signed in, and never shows the workspace after signing out.
// Signing in, signing out and the provider hop replace their history entry; the sign-in page sends a session the server confirms
// straight on; a workspace restored from the back-forward cache checks the session before anything is shown. Inside the workspace,
// opening an organization file and switching between Personal and an organization are history steps, so Back undoes them.

const signInForm = (page: Page) => page.locator('button.submit-button');

async function signInThroughTheForm(page: Page) {
  await page.getByLabel('Email').fill('test@example.com');
  await page.locator('input[type=password]').first().fill('Velvet-Harbor-73x');
  await signInForm(page).click();
  await page.waitForURL(/studio\.html/);
  await expect(page.locator('#file-search')).toBeVisible();
}

test('Back after signing in goes to the page before the sign-in page, never to the sign-in form', async ({page}) => {
  await mockApi(page);
  await page.goto('404.html');
  await page.goto('signin/');
  await signInThroughTheForm(page);
  await page.goBack();
  await expect(page).toHaveURL(/404\.html/);
  await expect(signInForm(page)).toHaveCount(0);
});

test('opening the sign-in page while the server confirms a session lands in the workspace, and Back does not return to it', async ({page}) => {
  await signedIn(page);
  await mockApi(page);
  await page.goto('404.html');
  await page.goto('signin/');
  await page.waitForURL(/studio\.html/);
  await expect(page.locator('#file-search')).toBeVisible();
  await page.goBack();
  await expect(page).toHaveURL(/404\.html/);
});

test('the sign-up page also sends a confirmed session to the workspace', async ({page}) => {
  await signedIn(page);
  await mockApi(page);
  await page.goto('signin/?mode=signup');
  await page.waitForURL(/studio\.html/);
});

test('a session only this browser remembers, with the server unreachable, keeps the sign-in form', async ({page}) => {
  await signedIn(page);
  await mockApi(page);
  await page.route(/127\.0\.0\.1:8000\/me$/, route => route.fulfill({status: 502, body: 'bad gateway'}));
  await page.goto('signin/');
  await expect(signInForm(page)).toBeVisible();
  await page.waitForTimeout(800);
  await expect(page).toHaveURL(/signin/);
});

test('a suspended sign-out keeps the sign-in page and its note', async ({page}) => {
  await signedIn(page);
  await mockApi(page);
  await page.goto('signin/?reason=suspended');
  await expect(signInForm(page)).toBeVisible();
  await page.waitForTimeout(800);
  await expect(page).toHaveURL(/signin/);
});

// CI, 2026-12-13: the workspace signs a suspended account out to a plain /signin/ and leaves the note in session storage. The page
// showed the note but still moved on when GET /me answered, and the workspace sent it back: a loop. The stored note keeps the page too.
test('a suspended sign-out from the workspace keeps the sign-in page and its note, with no reason in the address', async ({page}) => {
  await signedIn(page);
  await mockApi(page);
  await page.addInitScript(() => { if (location.pathname.endsWith('/signin/') && !sessionStorage.getItem('test.once')) {
    sessionStorage.setItem('test.once', '1'); sessionStorage.setItem('citely.signin-notice', 'suspended'); } });
  await page.goto('signin/');
  await expect(page.getByText('This account is suspended.')).toBeVisible();
  await page.waitForTimeout(800);
  await expect(page).toHaveURL(/signin\/$/);
});

test('Back after signing out from the workspace does not show the workspace', async ({page}) => {
  await signedIn(page);
  await mockApi(page);
  await page.goto('404.html');
  await page.goto('studio.html?space=org');
  await expect(page.locator('#file-search')).toBeVisible();
  await page.evaluate(() => (window as any).CitelyAPI.logout());   // the account menu's Sign out runs exactly this
  await page.waitForURL(/signin/);
  await page.goBack();
  await expect(page).toHaveURL(/404\.html/);
  await expect(page.locator('#file-search')).toHaveCount(0);
});

test('a workspace page come back to after signing out elsewhere goes to the sign-in page, not the old library', async ({page}) => {
  await mockApi(page);
  await page.goto('404.html');   // stored once (not on every load, as signedIn() does), so signing out really removes it
  await page.evaluate(() => localStorage.setItem('rag.user', JSON.stringify({id: 'u1', email: 'test@example.com', acceptedPrivacyVersion: '1.4'})));
  await page.goto('studio.html?space=org');
  await expect(page.locator('#file-search')).toBeVisible();
  await page.goto('404.html');
  await page.getByRole('banner').getByRole('button', {name: 'Sign out'}).click();
  await expect(page).toHaveURL(/signin/);
  await page.route(/127\.0\.0\.1:8000\/me$/, route => route.fulfill({status: 401, json: {detail: 'Not signed in'}}));   // the cookie is gone
  // Signing out replaced 404.html with the sign-in page, so one Back is the workspace entry: restored from the cache or loaded
  // again, it must not show the library. It leaves at once, which can cut short the navigation Playwright waits for.
  await page.goBack({waitUntil: 'commit'}).catch(() => {});
  await expect(page).toHaveURL(/signin/);
  await expect(page.locator('#file-search')).toHaveCount(0);
});

test.describe('history inside an organization', () => {
  test.beforeEach(async ({page}) => { await signedIn(page); });

  test('Back from an open organization file returns to its library, and Forward opens it again, without a page load', async ({page}) => {
    const errors: string[] = []; page.on('pageerror', e => errors.push(e.message));
    await mockApi(page);
    await orgApi(page, {orgs: [studyGroup('owner')]});
    await page.goto('404.html');
    await page.goto('studio.html?space=org&org=org-sg');
    await expect(page.locator('.lx-shell')).toBeVisible();
    await markDocument(page);
    for (let round = 0; round < 3; round++) {
      await page.locator('[data-org-open="od1"]').first().click();
      await expect(page.locator('.rd.desk.org-desk')).toBeVisible();
      await expect.poll(() => new URL(page.url()).searchParams.get('file')).toBe('od1');
      await page.goBack();
      await expect(page.locator('.rd.desk.org-desk')).toHaveCount(0);
      await expect(page.locator('[data-org-open="od1"]').first()).toBeVisible();
      await expect.poll(() => new URL(page.url()).searchParams.get('file')).toBeNull();
      expect(new URL(page.url()).searchParams.get('org')).toBe('org-sg');
      await page.goForward();
      await expect(page.locator('.rd.desk.org-desk')).toBeVisible();
      await page.goBack();
      await expect(page.locator('.rd.desk.org-desk')).toHaveCount(0);
    }
    expect(await isSameDocument(page)).toBe(true);
    await page.goBack();
    await expect(page).toHaveURL(/404\.html/);    // one entry per opened file, never a pile of them
    expect(errors).toEqual([]);
  });

  test('Back after switching from Personal to an organization returns to Personal', async ({page}) => {
    const errors: string[] = []; page.on('pageerror', e => errors.push(e.message));
    await mockApi(page);
    await orgApi(page, {orgs: [studyGroup('owner')]});
    await page.goto('studio.html?space=org');
    await expect(page.locator('#file-search')).toBeVisible();
    await markDocument(page);
    await page.locator('[data-menu="ws"]').click();
    await page.locator('.lx-ws-menu [data-org-switch="org-sg"]').click();
    await expect.poll(() => new URL(page.url()).searchParams.get('org')).toBe('org-sg');
    await expect(page.locator('[data-org-open="od1"]').first()).toBeVisible();
    await page.goBack();
    await expect.poll(() => new URL(page.url()).searchParams.get('org')).toBeNull();
    await expect(page.locator('[data-org-open="od1"]')).toHaveCount(0);
    await expect(page.locator('#file-search')).toBeVisible();
    await page.goForward();
    await expect(page.locator('[data-org-open="od1"]').first()).toBeVisible();
    expect(await isSameDocument(page)).toBe(true);
    expect(errors).toEqual([]);
  });

  test('a fast Back then Forward lands on the last place asked for, not on whichever read finished last', async ({page}) => {
    await mockApi(page);
    await orgApi(page, {orgs: [studyGroup('owner')], delayMs: {'GET /orgs/org-sg/library': 600}} as any);
    await page.goto('studio.html?space=org');
    await expect(page.locator('#file-search')).toBeVisible();
    await page.locator('[data-menu="ws"]').click();
    await page.locator('.lx-ws-menu [data-org-switch="org-sg"]').click();
    await expect(page.locator('[data-org-open="od1"]').first()).toBeVisible();
    // Steps sent faster than the slow library read: the browser may merge some of them, so the test does not assume where
    // history ends; it checks that the screen and the address agree once the reads are done, every time.
    for (let round = 0; round < 4; round++) {
      await page.goBack();
      await page.goForward();
      await page.goBack();
      await page.waitForTimeout(1500);
      const inOrg = new URL(page.url()).searchParams.get('org') === 'org-sg';
      if (inOrg) await expect(page.locator('[data-org-open="od1"]').first()).toBeVisible();
      else { await expect(page.locator('[data-org-open="od1"]')).toHaveCount(0); await expect(page.locator('#file-search')).toBeVisible(); }
      if (inOrg) await page.goBack();
      await expect.poll(() => new URL(page.url()).searchParams.get('org')).toBeNull();
      await expect(page.locator('[data-org-open="od1"]')).toHaveCount(0);
      await page.goForward();
      await expect(page.locator('[data-org-open="od1"]').first()).toBeVisible();
    }
  });
});
