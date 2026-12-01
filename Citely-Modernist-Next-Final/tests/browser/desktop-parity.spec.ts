import {test, expect, Page} from '@playwright/test';
import {readFileSync} from 'node:fs';
import path from 'node:path';
import {mockApi, signedIn} from './mock-api';
import {orgApi, studyGroup, doc as orgDoc} from './org-mock';
import {liveApi, userMsg, citelyMsg, DEFAULT_PAGES, PAGE1} from './live-mock';

const PDF = readFileSync(path.join(__dirname, '..', 'fixtures', 'pdf', 'sample.pdf'));
const XLSX = readFileSync(path.join(__dirname, '..', 'fixtures', 'xlsx', 'formatting.xlsx'));
const SAVED_AVATAR = {theme: 'micah', skin: 2, hairColor: 1, bg: 2, parts: {mouth: 'smile'}};
const LONG_NAME = 'LUMA_10_Scanned_Invoices_20_Pages_Very_Long_Filename_Audit_Check.pdf';

const noOverflow = (page: Page) => page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth);

async function setupBoth(page: Page, opts: {
  width: number;
  height: number;
  longFile?: boolean;
  xlsx?: boolean;
  streamRefusal?: boolean;
  orgMessages?: any[];
  orgAvatars?: Record<string, any>;
} = {width: 1440, height: 900}) {
  await page.setViewportSize({width: opts.width, height: opts.height});
  await signedIn(page);
  const api = await mockApi(page, {
    me: {name: 'Test Person'} as any,
    allowance: {
      workspace: {id: 'w-personal', name: 'Personal', kind: 'personal'},
      plan: {id: 'free', name: 'Free'},
      questions: {five_hour: {used_percent: opts.streamRefusal ? 100 : 15, resets_at: new Date(Date.now() + 3600_000).toISOString()}, week: {used_percent: 20, resets_at: new Date(Date.now() + 86400_000).toISOString()}},
      documents: {used: 2, limit: 10}, pages: {used: 2, limit: 300}, storage: {used_mb: 1, limit_mb: 100},
      questions_per_document: {limit: 10}, members: {limit: 1}, upgrade: {payments: false, interest_form: true},
    },
    ...(opts.streamRefusal ? {
      streamRefusal: {
        partial: 'Demand stayed steady across Q4.',
        line: {type: 'error', status: 429, detail: "You've reached your 5-hour question limit.", limit_key: 'credits_per_5_hours', retry_after_seconds: 3600, resets_at: new Date(Date.now() + 3600_000).toISOString()},
      },
    } : {}),
  });
  api.records.get('catalog')!.value.profile = {avatar: SAVED_AVATAR};
  if (opts.longFile) {
    const d1 = api.records.get('catalog')!.value.orgs[0].spaces[0].docs[0];
    d1.name = LONG_NAME;
  }

  const group = studyGroup('owner');
  if (opts.longFile) group.docs![0].filename = LONG_NAME;
  if (opts.xlsx) {
    group.docs!.unshift(orgDoc('od-xlsx', 'PII_Detection_Redaction_Report.xlsx', {id: 'u1', email: 'test@example.com'}));
  }
  await orgApi(page, {orgs: [group]});
  const live = await liveApi(page, {
    role: 'owner',
    messages: opts.orgMessages || [],
    pages: DEFAULT_PAGES(),
    avatars: opts.orgAvatars,
  });

  if (opts.xlsx) {
    await page.route(/127\.0\.0\.1:8000\/documents(\/od-xlsx\/file)?$/, async route => {
      const req = route.request();
      if (req.url().endsWith('/documents')) {
        return route.fulfill({json: [
          {id: 'od-xlsx', filename: 'PII_Detection_Redaction_Report.xlsx', has_original: true, original_compatible: true},
          {id: 'od1', filename: group.docs!.find(d => d.id === 'od1')!.filename, has_original: false, original_compatible: true},
        ]});
      }
      if (req.url().endsWith('/od-xlsx/file')) {
        return route.fulfill({status: 200, contentType: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet', body: XLSX});
      }
      return route.fallback();
    });
  } else {
    await page.route(/127\.0\.0\.1:8000\/documents(\/(doc1|od1)\/file)?$/, async route => {
      const req = route.request();
      if (req.url().endsWith('/documents')) {
        return route.fulfill({json: [
          {id: 'doc1', filename: opts.longFile ? LONG_NAME : 'Alpha report.txt', pages: 3, ingested_at: '2026-10-01', has_original: true, original_compatible: true},
          {id: 'doc2', filename: 'Beta report.txt', pages: 1, ingested_at: '2026-10-01'},
          {id: 'od1', filename: opts.longFile ? LONG_NAME : 'Chapter 4 - Thermodynamics.pdf', pages: 2, has_original: true, original_compatible: true},
        ]});
      }
      if (req.url().endsWith('/file')) {
        return route.fulfill({status: 200, contentType: 'application/pdf', body: PDF});
      }
      return route.fallback();
    });
  }
  return {api, live};
}

for (const [width, height] of [[1280, 800], [1440, 900]] as const) {
  test.describe(`desktop parity at ${width}x${height}`, () => {
    test(`Personal & Org pages render current UI, zero legacy remnants, zero overflow, and Edit avatar opens Profile`, async ({page}) => {
      await setupBoth(page, {width, height});

      // --- Personal workspace ---
      await page.goto('studio.html?space=org');
      await expect(page.locator('.lx-shell')).toBeVisible();
      await expect(page.locator('[data-citely-loader]')).toHaveCount(0);

      // Sidebar avatar is 44px, no email in foot, email only inside open profile menu
      const sideAv = page.locator('.lx-side-foot .lx-avatar');
      const avBox = (await sideAv.boundingBox())!;
      expect(Math.round(avBox.width)).toBe(44);
      expect(Math.round(avBox.height)).toBe(44);
      await expect(page.locator('.lx-side-foot small')).toHaveCount(0);

      for (const view of ['overview', 'home', 'folders', 'collections', 'citations'] as const) {
        await page.locator(`[data-view="${view}"]`).first().click();
        await expect(page.locator('.lx-main .rd-legacy')).toHaveCount(0);
        expect(await noOverflow(page)).toBe(true);
        if (view === 'home') {
          await page.locator('[data-fileview="grid"]').click();
          expect(await noOverflow(page)).toBe(true);
          await page.locator('[data-fileview="list"]').click();
        }
      }

      // Personal Settings tabs
      await page.locator('[data-menu="avatar"]').click();
      await expect(page.locator('.lx-account-menu .lx-account-card small')).toBeVisible();
      await expect(page.locator('.lx-account-menu [role="menuitem"]').first()).toContainText('Settings');
      await page.locator('.lx-account-menu [data-view="settings"]').click();
      for (const tab of ['Profile', 'Appearance', 'Notifications', 'Data & privacy', 'Your exports', 'Billing']) {
        await page.locator(`[data-settings-tab="${tab}"]`).click();
        await expect(page.locator('.settings-page')).toBeVisible();
        await expect(page.locator('.lx-main > .rd-legacy')).toHaveCount(0);
        expect(await noOverflow(page)).toBe(true);
      }

      // Personal long-press Edit avatar -> Profile
      await sideAv.dispatchEvent('pointerdown', {button: 0, bubbles: true});
      await page.waitForTimeout(500);
      await sideAv.dispatchEvent('pointerup', {button: 0, bubbles: true});
      await expect(page.locator('#modal .avatar-peek')).toBeVisible();
      await page.locator('#modal [data-peek-edit]').click();
      await expect(page.locator('[data-settings-tab="Profile"]')).toHaveAttribute('aria-selected', 'true');

      // --- Organization workspace ---
      await page.goto('studio.html?space=org&org=org-sg');
      await expect(page.locator('.lx-shell.org-mode')).toBeVisible();
      await expect(page.locator('[data-citely-loader]')).toHaveCount(0);

      for (const tab of ['overview', 'library', 'folders', 'collections', 'citations', 'team'] as const) {
        await page.locator(`[data-org-tab="${tab}"]`).first().click();
        await expect(page.locator('.lx-main .rd-legacy')).toHaveCount(0);
        expect(await noOverflow(page)).toBe(true);
        if (tab === 'library') {
          await page.locator('[data-fileview="grid"]').click();
          expect(await noOverflow(page)).toBe(true);
          await page.locator('[data-fileview="list"]').click();
        }
      }

      // Org Settings parity: .settings-page wrapper, h2 + .org-muted styling, updated Limits copy
      await page.locator('[data-menu="avatar"]').click();
      await expect(page.locator('.lx-account-menu [role="menuitem"]').first()).toContainText('Settings');
      await page.locator('.lx-account-menu [data-org-tab="settings"]').click();
      await expect(page.locator('.settings-page')).toBeVisible();

      for (const section of ['general', 'profile', 'documents', 'limits'] as const) {
        await page.locator(`.set-nav [data-org-view="${section}"]`).click();
        await expect(page.locator(`.org-page[data-org-page="${section}"]`)).toBeVisible();
        expect(await noOverflow(page)).toBe(true);
        if (section === 'documents' || section === 'limits') {
          const h2Size = await page.locator(`.org-page[data-org-page="${section}"] h2`).evaluate(e => parseFloat(getComputedStyle(e).fontSize));
          expect(h2Size).toBeGreaterThanOrEqual(19);
        }
        if (section === 'limits') {
          const muted = page.locator('.org-page[data-org-page="limits"] .org-muted');
          await expect(muted).toBeVisible();
          await expect(muted).not.toContainText('Until then, asking happens in your own workspace');
          const colors = await muted.evaluate(e => ({
            muted: getComputedStyle(e).color,
            body: getComputedStyle(document.body).color,
          }));
          expect(colors.muted).not.toBe(colors.body);
        }
      }

      // Org long-press Edit avatar -> MUST land on Org Profile (not General!)
      await page.locator('.set-nav [data-org-view="general"]').click();
      const orgSideAv = page.locator('.lx-side-foot [data-avatar-peek]');
      await orgSideAv.dispatchEvent('pointerdown', {button: 0, bubbles: true});
      await page.waitForTimeout(500);
      await orgSideAv.dispatchEvent('pointerup', {button: 0, bubbles: true});
      await expect(page.locator('#modal .avatar-peek')).toBeVisible();
      await page.locator('#modal [data-peek-edit]').click();
      await expect(page.locator('.org-page[data-org-page="profile"]')).toBeVisible();
      await expect(page.locator('.set-nav [data-org-view="profile"]')).toHaveAttribute('aria-current', 'page');

      // Reload persistence on Org Profile
      await page.reload();
      await expect(page.locator('.org-page[data-org-page="profile"]')).toBeVisible();

      // Workspace switcher "+ Workspace" works from Org mode
      await page.locator('[data-menu="ws"]').click();
      await page.locator('.lx-ws-menu [data-newspace]').first().click();
      await expect(page.locator('#modal[open] h2')).toHaveText('Create workspace');
      await page.keyboard.press('Escape');
    });

    test(`Personal Chat vs Org Chat desk parity: rail, tools, long filename, notes-tabs, crumb, overflow`, async ({page}) => {
      const q = userMsg(1, 'u1', '@citely compare sources');
      const ans = citelyMsg(2, q, 'First [1] and second [2].', [
        {citation_id: 'c1', document_id: 'od1', page: 1, quote: 'Reversible', page_char_start: 0, page_char_end: 10, extraction_version: 'v1'},
        {citation_id: 'c2', document_id: 'od2', page: 1, quote: 'Reversible', page_char_start: 0, page_char_end: 10, extraction_version: 'v1'},
      ]);
      await setupBoth(page, {width, height, longFile: true, orgMessages: [q, ans], orgAvatars: {}});

      // --- Personal Chat Desk ---
      await page.goto('studio.html?space=org&desk=doc1');
      await expect(page.locator('.rd.desk.pdesk')).toBeVisible();
      await expect(page.locator('[data-citely-loader]')).toHaveCount(0);
      await expect(page.locator('.pdesk .dbar .dx-file')).toBeVisible();
      await expect(page.locator('.pdesk .rail.dx-rail .dx-avatar .lx-avatar[data-avatar-peek]')).toHaveCount(1);
      expect(await noOverflow(page)).toBe(true);

      // Long filename truncation in Personal .dbar
      const pDbar = (await page.locator('.pdesk .dbar').boundingBox())!;
      const pFile = (await page.locator('.pdesk .dbar .dx-file').boundingBox())!;
      expect(pFile.width).toBeLessThanOrEqual(pDbar.width * 0.52);

      // Narrow notes pane to 260px: Personal .notes-tabs must wrap/fit without horizontal overflow
      await page.evaluate(() => {
        const cols = document.querySelector('.pdesk .cols') as HTMLElement;
        cols?.style.setProperty('--notes-w', '260px');
      });
      const pTabsFit = await page.locator('.pdesk .notes-tabs').evaluate(el => el.scrollWidth <= el.clientWidth + 1);
      expect(pTabsFit).toBe(true);

      // --- Org Chat Desk ---
      await page.goto('studio.html?space=org&org=org-sg');
      await page.locator('[data-org-open="od1"]').first().click();
      await expect(page.locator('.rd.desk.org-desk')).toBeVisible();
      await expect(page.locator('.conn')).toHaveAttribute('data-state', 'live');
      expect(await noOverflow(page)).toBe(true);

      // .dx-rail and data-avatar-peek on Org Desk
      await expect(page.locator('.org-desk .rail.dx-rail')).toHaveCount(1);
      await expect(page.locator('.org-desk .dx-rail .dx-avatar .lx-avatar[data-avatar-peek]')).toHaveCount(1);

      // Org Desk .topbar .crumb white-space: nowrap
      const crumbWs = await page.locator('.org-desk .topbar .crumb').evaluate(e => getComputedStyle(e).whiteSpace);
      expect(crumbWs).toBe('nowrap');

      // Long filename truncation in Org .dbar
      const oDbar = (await page.locator('.org-desk .dbar').boundingBox())!;
      const oFile = (await page.locator('.org-desk .dbar #od-file').boundingBox())!;
      expect(oFile.width).toBeLessThanOrEqual(oDbar.width * 0.52);

      // Distinct document_id citations must produce 2 separate reference chips (not merged!)
      await expect(page.locator('#msgs .m.citely .cite')).toHaveText(['1', '2']);

      // authorAv fallback to catalog.profile.avatar when OD.members omits current user's avatar
      await page.locator('#msg').fill('Check my avatar');
      await page.locator('#msg').press('Enter');
      await expect(page.locator('.org-desk #presence .av.pic > .mono-ic > svg')).toHaveCount(1);

      // 9-dot Tools menu parity: Highlighter checkbox semantics, check icon, hint text, #canvas.hl-on, zoom max 180%
      await page.getByRole('button', {name: 'Tools', exact: true}).click();
      const hlBtn = page.locator('#od-tools [data-act="hl-tool"]');
      await expect(hlBtn).toHaveAttribute('role', 'menuitemcheckbox');
      await expect(hlBtn).toHaveAttribute('aria-checked', 'false');
      await hlBtn.click();
      await expect(page.locator('#canvas')).toHaveClass(/hl-on/);
      await page.getByRole('button', {name: 'Tools', exact: true}).click();
      await expect(hlBtn).toHaveAttribute('aria-checked', 'true');
      await expect(hlBtn).toContainText('On · select text to highlight');
      await expect(hlBtn.locator('svg').nth(1)).toBeVisible();
      for (let i = 0; i < 8; i++) await page.locator('#od-tools [data-od-zoom="10"]').click();
      await expect(page.locator('#od-tools .od-zoom output')).toHaveText('180%');
      await expect(page.locator('#od-tools [data-od-zoom="10"]')).toBeDisabled();
      await page.keyboard.press('Escape');

      // ⌘K inside Org Desk must NOT hijack into library search
      await page.keyboard.press('ControlOrMeta+k');
      await expect(page.locator('.org-desk')).toBeVisible();
      await expect(page.locator('#file-search')).toHaveCount(0);

      // Org Desk long-press rail avatar -> Edit avatar -> Org Profile
      const railAv = page.locator('.org-desk .dx-rail [data-avatar-peek]');
      await railAv.dispatchEvent('pointerdown', {button: 0, bubbles: true});
      await page.waitForTimeout(500);
      await railAv.dispatchEvent('pointerup', {button: 0, bubbles: true});
      await expect(page.locator('#modal .avatar-peek')).toBeVisible();
      await page.locator('#modal [data-peek-edit]').click();
      await expect(page.locator('.org-page[data-org-page="profile"]')).toBeVisible();
    });
  });
}

test('Personal Desk stoppedHTML renders in .m.citely outside .rd-legacy', async ({page}) => {
  await setupBoth(page, {width: 1440, height: 900, streamRefusal: true});
  await page.goto('studio.html?space=org&desk=doc1');
  await expect(page.locator('.pdesk')).toBeVisible();
  await page.locator('#message-input').fill('Summarize Q4.');
  await page.locator('#message-input').press('Enter');
  await expect(page.locator('#messages .limit-line')).toBeVisible();
  await expect(page.locator('#messages .rd-legacy')).toHaveCount(0);
  await expect(page.locator('#messages .m.citely .partial-tag')).toHaveText('Incomplete answer');
});

test('Org Desk Excel viewer (.original-sheet) has 12px padding matching Personal Desk', async ({page}) => {
  await setupBoth(page, {width: 1440, height: 900, xlsx: true});
  await page.goto('studio.html?space=org&org=org-sg');
  await page.locator('[data-org-open="od-xlsx"]').first().click();
  await expect(page.locator('.org-desk .original-sheet')).toBeVisible({timeout: 15000});
  const pad = await page.locator('.org-desk .orig-viewport').evaluate(e => getComputedStyle(e).padding);
  expect(pad).toBe('12px');
});

test('Account menu initials fallback avatar stays circular (border-radius >= 24px / 50%)', async ({page}) => {
  await signedIn(page);
  await mockApi(page, {me: {name: 'Test Person'} as any});
  await page.goto('studio.html?space=org');
  await page.locator('[data-menu="avatar"]').click();
  const av = page.locator('.lx-account-card .mono-ic');
  await expect(av).toBeVisible();
  const radius = await av.evaluate(e => parseFloat(getComputedStyle(e).borderTopLeftRadius));
  expect(radius).toBeGreaterThanOrEqual(24);
});
