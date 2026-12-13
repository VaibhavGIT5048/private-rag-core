// Captures the landing page's product pictures from the real workspace, never a drawing of it:
//  - the hero's guided demo: each step of the bundled demo (demo.html) with the place of the button to press;
//  - the six feature-story scenes: the library, document chat, notes, a calculation (demo.html), and an organization's
//    group chat and team (studio.html with the same mocked API the browser tests use).
// Sample data only; never a user account. Run against a CI-style build:
//   PREVIEW_PORT=4190 node scripts/serve-preview.mjs &
//   PREVIEW_URL=http://127.0.0.1:4190/dev/ npx playwright test -c scripts/capture/playwright.config.ts
import {test, expect, Page} from '@playwright/test';
import {writeFileSync} from 'node:fs';
import path from 'node:path';
import {mockApi, signedIn} from '../../tests/browser/mock-api';
import {orgApi, studyGroup, doc, ME} from '../../tests/browser/org-mock';
import {liveApi, userMsg, citelyMsg} from '../../tests/browser/live-mock';

const OUT = path.join(__dirname, '../../public/original/assets/product-screenshots/');
const THEMES = ['light', 'dark'] as const;
// Capture-only tidying: the demo's tutorial button and toasts, and its "usage unknown" line (the demo has no account).
async function tidy(page: Page) {
  await page.addStyleTag({content: '*,*::before,*::after{animation:none!important;transition:none!important;caret-color:transparent!important}#toast,.ct-root,.ct-pill{display:none!important}'});
  await page.evaluate(() => {
    const walk = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    while (walk.nextNode()) if (walk.currentNode.textContent!.includes('Usage unknown')) walk.currentNode.parentElement!.style.visibility = 'hidden';
  });
  await page.mouse.move(5, 5);
  await page.waitForTimeout(500);
  await page.evaluate(async () => { await document.fonts.ready; await new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r))); });
}
const shot = async (page: Page, name: string, theme: string) => { await tidy(page); await page.screenshot({path: `${OUT}${name}-${theme}.jpg`, type: 'jpeg', quality: 80}); };
const themed = (page: Page, theme: string) => page.addInitScript(mode => {
  localStorage.setItem('citely.tutorial.seen', '1'); localStorage.setItem('citely-modernist-mode', mode);
}, theme);

test.describe.configure({mode: 'serial'});

// The hero's guided demo: one picture per step, and where the visitor's click goes (as fractions of the picture).
for (const theme of THEMES) test(`guided demo, from the bundled demo (${theme})`, async ({page}) => {
  test.setTimeout(240_000);
  await page.setViewportSize({width: 1440, height: 860});
  const spots: Record<string, any> = {};
  {
    await themed(page, theme);
    await page.goto('demo.html');
    await expect(page.locator('.lx-shell')).toBeVisible();
    const step = async (name: string, target: ReturnType<Page['locator']> | null, label = '') => {
      if (target) {
        await expect(target).toBeVisible();
        const box = (await target.boundingBox())!;
        if (theme === 'light') spots[name] = {x: box.x / 1440, y: box.y / 860, w: box.width / 1440, h: box.height / 860, label};
      }
      await shot(page, 'demo-' + name, theme);
    };
    await step('upload', page.getByRole('button', {name: 'Upload files', exact: true}).first(), 'Upload files');
    await page.getByRole('button', {name: 'Upload files', exact: true}).first().click();
    await step('pick', page.locator('[data-sample-file=memo]'), 'Customer research memo.docx');
    await page.locator('[data-sample-file=memo]').click();
    const row = page.locator('[data-file-id]').filter({hasText: 'Customer research memo.docx'});
    await expect(row).toContainText('Ready', {timeout: 20_000});
    await step('open', page.locator('[data-open=memo]').first(), 'Open Customer research memo.docx');
    await page.locator('[data-open=memo]').first().click();
    await expect(page.locator('.original-docx section.docx').first()).toBeVisible();
    await step('ask', page.getByRole('button', {name: 'Customer findings', exact: true}), 'Customer findings');
    await page.getByRole('button', {name: 'Customer findings', exact: true}).click();
    await expect(page.locator('.message.assistant').last()).toContainText('twelve sample customers');
    await step('cite', page.locator('[data-citation]').first(), 'Open citation 1');
    await page.locator('[data-citation]').first().click();
    await expect(page.locator('.original-docx mark.current-citation').first()).toBeVisible();
    await step('done', null);
  }
  if (theme === 'light') writeFileSync(`${OUT}demo-steps.json`, JSON.stringify(spots, null, 1) + '\n');
});

// The feature story: library, chat, notes and a calculation from the bundled demo.
for (const theme of THEMES) test(`story: library, document chat, notes, calculation (${theme})`, async ({page}) => {
  test.setTimeout(240_000);
  await page.setViewportSize({width: 1440, height: 900});
  {
    await themed(page, theme);
    await page.goto('demo.html');
    await expect(page.locator('.lx-shell')).toBeVisible();
    await shot(page, 'story-library', theme);
    await page.locator('[data-open=annual]').first().click();
    await expect(page.locator('.original-docx section.docx').first()).toBeVisible();
    await page.getByRole('button', {name: 'Revenue growth', exact: true}).click();
    await page.locator('.citation-links button').nth(0).click();
    await expect(page.locator('.original-docx mark.current-citation')).toBeVisible();
    await shot(page, 'story-chat', theme);
    // Notes: keep the answer's citations, then write a note beside the cited report.
    await page.locator('[data-dx-tab="cites"]').click();
    await page.locator('#keep-citations').click();
    await page.locator('#keep-go').click();
    await expect(page.locator('.highlight-card')).toHaveCount(2);
    await page.locator('[data-dx-tab="notes"]').click();
    await page.locator('#notes-editor').fill('REVENUE\n\n• Up 24%, led by enterprise accounts.\n• Enterprise is 62% of revenue.\n\nCheck retention (118%) before the board meeting.');
    await page.locator('#save-changes').click();
    await expect(page.locator('#save-state')).toHaveText('All changes saved');
    await shot(page, 'story-notes', theme);
    await page.goto('demo.html?desk=cash&space=org');
    await expect(page.locator('.original-xlsx')).toBeVisible();
    await page.getByRole('button', {name: 'Cash position', exact: true}).click();
    await page.locator('[data-citation]').first().click();
    await expect(page.locator('.original-xlsx .current-citation').first()).toBeVisible();
    await shot(page, 'story-calc', theme);
  }
});

// The feature story: an organization's group chat beside its shared file, and its team.
const MAYA = {...ME, email: 'maya@riverside.example', name: 'Maya Lee'};
const PAGES = [
  {page: 1, text: 'RIVERSIDE GARDEN BUDGET\nSeeds $1,200\nRain barrels (six) $540\nSigns $310\nTotal requested $2,050', extraction_version: 'v1'},
  {page: 2, text: 'Purchases are recorded in Materials.xlsx and reviewed by the team each month.', extraction_version: 'v1'},
];
const SIGNS = 'Signs $310';
const riverside = () => studyGroup('owner', {
  name: 'Riverside Garden',
  members: [{...MAYA, role: 'owner', joined_at: '2026-11-12T10:00:00Z'},
    {id: 'u-priya', email: 'priya@riverside.example', name: 'Priya Shah', role: 'editor', joined_at: '2026-11-12T11:00:00Z'},
    {id: 'u-arjun', email: 'arjun@riverside.example', name: 'Arjun Mehta', role: 'reader', joined_at: '2026-11-18T11:00:00Z'}],
  invitations: [{id: 'inv-sam', email: 'sam@riverside.example', role: 'reader', created_at: '2026-12-10T10:00:00Z', expires_at: new Date(Date.now() + 6 * 86400_000).toISOString()}],
  docs: [doc('od1', 'Riverside budget.pdf', {id: 'u-priya', email: 'priya@riverside.example', name: 'Priya Shah'}),
    doc('od2', 'Garden proposal.docx', {id: MAYA.id, email: MAYA.email, name: MAYA.name}),
    doc('od3', 'Materials.xlsx', {id: 'u-priya', email: 'priya@riverside.example', name: 'Priya Shah'})],
});

for (const theme of THEMES) test(`story: group chat and team, from the real organization desk (${theme})`, async ({page}) => {
  test.setTimeout(240_000);
  await page.setViewportSize({width: 1440, height: 900});
  {
    await themed(page, theme);
    await signedIn(page);
    await mockApi(page);
    await orgApi(page, {orgs: [riverside()]});
    // The signed-in member has a name, as a real one would after joining.
    await page.route(/127\.0\.0\.1:8000\/me$/, route => route.fulfill({contentType: 'application/json', body: JSON.stringify(
      {id: MAYA.id, email: MAYA.email, name: MAYA.name, display_name: MAYA.name, status: 'approved', is_admin: false, privacy_policy_accepted: true, accepted_privacy_policy_version: '1.4'})}));
    const q = userMsg(1, 'u-priya', '@citely how much can we spend on signs?');
    const start = PAGES[0].text.indexOf(SIGNS);
    await liveApi(page, {role: 'owner', pages: PAGES, messages: [q,
      citelyMsg(2, q, 'The budget sets aside $310 for signs [1].', [{citation_id: 'c1', page: 1, quote: SIGNS, page_char_start: start, page_char_end: start + SIGNS.length, document_id: 'od1'}]),
      userMsg(3, 'u1', 'Thanks. I will ask for a quote this week.')]});
    await page.goto('studio.html?space=org&org=org-sg');
    await expect(page.locator('.lx-shell')).toBeVisible();
    await page.locator('[data-org-tab="team"]').click();
    await expect(page.locator('.team-grid .mem-card').first()).toBeVisible();
    const later = page.getByRole('button', {name: 'Not now'});
    if (await later.isVisible()) await later.click();
    await shot(page, 'story-org', theme);
    await page.goto('studio.html?space=org&org=org-sg');
    await page.locator('[data-org-open="od1"]').first().click();
    await expect(page.locator('.rd.desk.org-desk')).toBeVisible();
    await expect(page.locator('#msgs .m.citely .cite')).toHaveCount(1);
    await page.locator('#msgs .m.citely .cite').first().click();
    await page.waitForTimeout(800);
    await shot(page, 'story-team', theme);
  }
});
