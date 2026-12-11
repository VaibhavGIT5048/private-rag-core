import {test, expect, Page} from '@playwright/test';
import {mockApi, signedIn} from './mock-api';
import {orgApi} from './org-mock';

// Invitations, phase 1 (#86-#90): the email opens the person's own workspace (/home/?invited=1, through sign-in when signed out),
// a pop-up says where to answer, the workspace button carries a badge, and Accept or Decline sit in the workspace menu.
const INVITE = {id: 'i1', org_name: 'Design Club', invited_by: 'priya.shah@example.com', role: 'editor' as const, expires_at: new Date(Date.now() + 5 * 86400_000).toISOString()};

async function open(page: Page, url: string, invitations = [INVITE]) {
  await signedIn(page); await mockApi(page);
  const api = await orgApi(page, {invitations});
  await page.goto(url);
  await expect(page.locator('.lx-shell')).toBeVisible();
  return api;
}

test('#86 #89 arriving from the email: a pop-up says where to accept, and the address forgets the mark', async ({page}) => {
  await open(page, 'studio.html?invited=1');
  const dialog = page.locator('#modal[open]');
  await expect(dialog).toContainText('You have been invited to Design Club');
  await expect(page).not.toHaveURL(/invited=/);
  await dialog.getByRole('button', {name: 'Show invitation'}).click();
  await expect(page.locator('.lx-ws-menu [data-inv-accept="i1"]')).toBeVisible();     // #90 Accept and Decline are right there
  await expect(page.locator('.lx-ws-menu [data-inv-decline="i1"]')).toBeVisible();
});

test('#86 signed out first: the mark survives the sign-in and the pop-up still shows', async ({page}) => {
  await page.addInitScript(() => { if (!sessionStorage.getItem('seeded')) { sessionStorage.setItem('seeded', '1'); sessionStorage.setItem('citely.invited', '1'); } });
  await open(page, 'studio.html');
  await expect(page.locator('#modal[open]')).toContainText('You have been invited to Design Club');
  await page.keyboard.press('Escape');
  await page.reload();
  await expect(page.locator('.lx-shell')).toBeVisible();
  await page.waitForTimeout(500);
  await expect(page.locator('#modal[open]')).toHaveCount(0);                            // once only
});

test('#87 #88 a pending invitation puts a badge on the workspace button; none without one', async ({page}) => {
  await open(page, 'studio.html');
  await expect(page.locator('.lx-ws-btn .lx-badge')).toHaveText('1');
  await expect(page.locator('.lx-ws-btn')).toHaveAttribute('aria-label', /1 invitation/);
  await expect(page.locator('#modal[open]')).toHaveCount(0);                            // no pop-up unless they came from the email
});

test('#88 no invitation, no badge and no pop-up even from the email link', async ({page}) => {
  await open(page, 'studio.html?invited=1', []);
  await page.waitForTimeout(500);
  await expect(page.locator('.lx-ws-btn .lx-badge')).toHaveCount(0);
  await expect(page.locator('#modal[open]')).toHaveCount(0);
});

test('#87 #88 an invitation sent while the app is open appears without a refresh, and a failed re-read keeps it', async ({page}) => {
  await page.clock.install();
  const api = await open(page, 'studio.html', []);
  await expect(page.locator('.lx-ws-btn .lx-badge')).toHaveCount(0);
  api.setInvitations([INVITE]);
  await page.clock.fastForward(11_000);
  await expect(page.locator('.lx-ws-btn .lx-badge')).toHaveText('1');
  await page.route(/\/me\/workspaces$/, r => r.fulfill({status: 503, json: {detail: 'Try again'}}));
  await page.evaluate(() => window.dispatchEvent(new Event('focus')));
  await page.clock.runFor(60_000);
  await page.locator('[data-menu="ws"]').first().click();
  await expect(page.locator('.lx-ws-menu [data-inv-accept="i1"]')).toBeVisible();
  await expect(page.locator('.org-load-failed')).toHaveCount(0);
});

test('#87 a withdrawn invitation leaves without a refresh', async ({page}) => {
  await page.clock.install();
  const api = await open(page, 'studio.html');
  await expect(page.locator('.lx-ws-btn .lx-badge')).toHaveText('1');
  api.setInvitations([]);
  await page.clock.fastForward(11_000);
  await expect(page.locator('.lx-ws-btn .lx-badge')).toHaveCount(0);
});
