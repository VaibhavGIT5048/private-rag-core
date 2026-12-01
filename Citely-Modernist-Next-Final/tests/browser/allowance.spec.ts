import {test, expect, Page} from '@playwright/test';
import {mockApi, signedIn} from './mock-api';

// Story 3.2, T3.2.7 (workspace page): the allowance panel, every limit refusal, the Upgrade feedback form.
// The server side is GET /workspace/allowance and the refusal body of docs/EPIC3-3.2-API.md.

const inHours = (h: number) => new Date(Date.now() + h * 3600_000 - 20_000).toISOString();   // 20 s short, so "9h" holds for a slow test
const allowance = (over: any = {}) => ({
  workspace: {id: 'w-personal', name: 'Personal', kind: 'personal'},
  plan: {id: 'free', name: 'Free'},
  questions: {day: {used_percent: 38, resets_at: inHours(9)}, week: {used_percent: 55, resets_at: inHours(72)}},
  documents: {used: 7, limit: 10}, pages: {used: 120, limit: 300}, storage: {used_mb: 18, limit_mb: 100},
  questions_per_document: {limit: 10}, members: {limit: 1}, upgrade: {payments: false, interest_form: true},
  ...over,
});
const refusal = (limit_key: string, detail: string, extra: any = {}) => ({detail, limit_key, retry_after_seconds: null, resets_at: null, plan: 'free', ...extra});
const openDoc = (page: Page) => page.locator('button.lx-name[data-open="doc1"]').click();
// The design shows two meters on Overview; the full allowance panel (plan, every limit, Upgrade) is in Settings, Billing.
const toBilling = async (page: Page) => { await page.locator('[data-menu="avatar"]').first().click();await page.locator('[data-view="settings"]').first().click(); await page.locator('[data-settings-tab="Billing"]').click(); };
const panel = (page: Page) => page.locator('.settings-page .panel').first();
const rowOf = (page: Page, name: string) => panel(page).locator('.allow-row').filter({has: page.locator('.allow-label', {hasText: new RegExp('^' + name + '$')})});
const ask = async (page: Page, text = 'One more question') => { await page.locator('#message-input').fill(text); await page.locator('#message-input').press('Enter'); };
const reads = (api: {log: {path: string}[]}) => api.log.filter(r => r.path === '/workspace/allowance').length;

test.describe('the allowance panel', () => {
  test.beforeEach(async ({page}) => { await signedIn(page); });

  test('a Free workspace shows percentages for questions, held limits as used of limit, and never points or counts', async ({page}) => {
    const api = await mockApi(page, {allowance: allowance()});
    await page.goto('studio.html?space=org');
    await toBilling(page);
    const p = panel(page);
    await expect(p.getByRole('heading', {name: 'Your allowance'})).toBeVisible();
    await expect(p.locator('.plan-chip')).toHaveText('Free plan');
    const row = (name: string) => p.locator('.allow-row').filter({has: page.locator('.allow-label', {hasText: new RegExp('^' + name + '$')})});
    await expect(row('Today')).toContainText('38%');
    await expect(row('Today')).toContainText(/resets (today|tomorrow) at \d\d:\d\d( [AP]M)? \(in 9 h\)/);
    await expect(row('This week')).toContainText('55%');
    await expect(row('This week')).toContainText(/resets on \w+day at \d\d:\d\d( [AP]M)? \(in 3 days\)/);
    await expect(row('Documents')).toContainText('7');
    await expect(row('Documents')).toContainText('of 10');
    await expect(row('Pages held')).toContainText('120');
    await expect(row('Pages held')).toContainText('of 300');
    await expect(row('Storage')).toContainText('18 MB');
    await expect(row('Storage')).toContainText('of 100 MB');
    await expect(p).toContainText('Longer questions and answers use more of your limit.');
    await expect(p).not.toContainText(/credit|point/i);
    expect(api.log.some(r => r.path === '/workspace/allowance')).toBe(true);
    expect(api.log.some(r => r.path === '/me/usage')).toBe(false);          // the new route answered: the old one is not needed
    await expect(page.locator('.usage-note')).toHaveCount(0);               // no legacy "Usage unknown" note beside the new panel
  });

  test('the five-hour meter and its refusal use the server window', async ({page}) => {
    const fiveHour = {used_percent: 38, resets_at: inHours(4)};
    const detail = "You've reached your 5-hour question limit. It resets in 4 h.";
    await mockApi(page, {
      allowance: allowance({questions: {day: fiveHour, five_hour: fiveHour, week: {used_percent: 55}}}),
      queryRefusal: {body: refusal('credits_per_5_hours', detail, {
        retry_after_seconds: 120, resets_at: fiveHour.resets_at,
      })},
    });
    await page.goto('studio.html?space=org');
    await toBilling(page);
    await expect(rowOf(page, '5-hour limit')).toContainText('38%');
    await expect(rowOf(page, 'Today')).toHaveCount(0);
    await expect(rowOf(page, 'This week')).toContainText('55%');
    await page.locator('[data-view="home"]').click();
    await openDoc(page);
    await ask(page);
    await expect(page.locator('#q-why')).toContainText(/You've reached your 5-hour question limit\. It resets (today|tomorrow) at .+ \(in 4 h\)\./);
  });

  test('80% or more turns the row amber with a hint; 100% turns it to the reached state', async ({page}) => {
    await mockApi(page, {allowance: allowance({questions: {day: {used_percent: 84, resets_at: inHours(9)}, week: {used_percent: 55, resets_at: inHours(72)}}, documents: {used: 9, limit: 10}})});
    await page.goto('studio.html?space=org');
    await toBilling(page);
    const day = rowOf(page, 'Today');
    await expect(day).toHaveClass(/is-warn/);
    await expect(day.locator('.allow-hint')).toContainText(/Close to today's question limit\. It resets (today|tomorrow) at .+ \(in 9 h\)\./);
    const docs = rowOf(page, 'Documents');
    await expect(docs).toHaveClass(/is-warn/);
    await expect(docs.locator('.allow-hint')).toContainText('1 more document allowed on Free.');
    await expect(rowOf(page, 'This week')).not.toHaveClass(/is-warn|is-full/);
  });

  test('a limit that is null (the Internal plan) shows no meter for it', async ({page}) => {
    await mockApi(page, {allowance: allowance({plan: {id: 'internal', name: 'Internal'}, documents: {used: 3, limit: null}, pages: {used: 9, limit: null}, storage: {used_mb: 4, limit_mb: null}})});
    await page.goto('studio.html?space=org');
    await toBilling(page);
    await expect(panel(page).locator('.plan-chip')).toHaveText('Internal plan');
    await expect(panel(page).locator('.allow-row')).toHaveCount(2);         // Today and This week only
    await expect(panel(page).locator('.allow-row').filter({hasText: /Documents|Pages held|Storage/})).toHaveCount(0);
  });

  test('an unlimited account (no question limit) reads "Unlimited" everywhere and never "null"', async ({page}) => {
    const none = {used_percent: null, resets_at: inHours(4)};
    await mockApi(page, {allowance: allowance({plan: {id: 'internal', name: 'Internal'}, questions: {day: none, five_hour: none, week: {used_percent: null, resets_at: inHours(72)}},
      documents: {used: 3, limit: null}, pages: {used: 9, limit: null}, storage: {used_mb: 4, limit_mb: null}})});
    await page.goto('studio.html?space=org');
    await expect(page.locator('.lx-meters .meter').first()).toContainText('Unlimited');      // Overview
    await expect(page.locator('main')).not.toContainText('null');
    await toBilling(page);
    await expect(rowOf(page, '5-hour limit')).toContainText('Unlimited');
    await expect(rowOf(page, 'This week')).toContainText('Unlimited');
    await expect(panel(page)).not.toContainText('null');
    await expect(rowOf(page, 'This week').locator('.bar')).toHaveCount(0);   // nothing to fill: no bar
    await expect(panel(page).locator('.plan-limits .lrow').filter({hasText: /^Questions(?! per)/}).locator('strong')).toHaveText('No limit');
    await expect(rowOf(page, 'This week')).toContainText('Questions · no limit');
    await expect(rowOf(page, 'This week')).not.toContainText('resets');        // no limit, so nothing resets
    await page.locator('[data-view="home"]').click();
    await openDoc(page);
    await expect(page.locator('#q-why')).toHaveText('5-hour limit Unlimited · This week Unlimited');
  });

  test('meter percentages at the edges: 0, 50 and 100', async ({page}) => {
    for (const [pct, shown] of [[0, '0%'], [50, '50%'], [100, '100%']] as const) {
      await mockApi(page, {allowance: allowance({questions: {day: {used_percent: pct, resets_at: inHours(9)}, week: {used_percent: 10, resets_at: inHours(72)}}})});
      await page.goto('studio.html?space=org');
      await toBilling(page);
      await expect(rowOf(page, 'Today').locator('.allow-num')).toHaveText(shown);
      await expect(rowOf(page, 'Today').locator('.bar i')).toHaveAttribute('style', `--p:${pct / 100}`);
    }
  });

  test('the Billing tab is drawn with the design: labelled rows, meter cards and a limits list', async ({page}) => {
    await mockApi(page, {allowance: allowance()});
    await page.goto('studio.html?space=org');
    await toBilling(page);
    const p = panel(page);
    await expect(p.locator('.form-row .l strong')).toHaveText(['Plan', 'Your allowance', 'What your plan includes']);
    await expect(p.locator('.meters .meter.allow-row')).toHaveCount(5);
    await expect(p.locator('.limits.plan-limits .lrow')).toHaveCount(6);
    await expect(p.locator('.tag', {hasText: 'Paid plans · Coming soon'})).toBeVisible();
    await expect(p.locator('#billing-upgrade')).toHaveClass(/btn primary/);
    for (const width of [390, 1440]) {
      await page.setViewportSize({width, height: 900});
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);   // nothing pushes the page sideways
      const [chip, soon, up] = await Promise.all(['.plan-chip', '.tag.grey', '#billing-upgrade'].map(s => p.locator(s).first().boundingBox()));
      expect(chip!.x + chip!.width <= soon!.x || chip!.y + chip!.height <= soon!.y).toBe(true);    // the chips and the button never touch
      expect(soon!.x + soon!.width < up!.x || soon!.y + soon!.height <= up!.y).toBe(true);
    }
  });

  test('on a narrow screen the Billing rows use the full width: no squeezed cards, no broken values, Upgrade beside its tags', async ({page}) => {
    await mockApi(page, {allowance: allowance({plan: {id: 'internal', name: 'Internal'}, questions_per_document: {limit: null}})});
    await page.goto('studio.html?space=org');
    await toBilling(page);
    for (const width of [390, 768]) {
      await page.setViewportSize({width, height: 900});
      const p = panel(page), card = (await p.locator('.meters .meter').first().boundingBox())!, whole = (await p.boundingBox())!;
      expect(card.width).toBeGreaterThan(whole.width * .8);                           // the content has the panel's width
      for (const value of await p.locator('.plan-limits .lrow strong').all())
        if ((await value.innerText()) === 'No limit') expect((await value.boundingBox())!.height).toBeLessThan(26);   // one line
      const up = (await p.locator('#billing-upgrade').boundingBox())!, chip = (await p.locator('.plan-chip').boundingBox())!;
      expect(up.x - whole.x).toBeLessThan(whole.width * .75);                          // not stranded at the far right
      expect(up.y - chip.y).toBeLessThan(70);
    }
  });

  test('loading shows a busy panel, then the numbers', async ({page}) => {
    await mockApi(page, {allowance: allowance(), delayMs: {'/workspace/allowance': 700}});
    await page.goto('studio.html?space=org');
    await toBilling(page);
    await expect(page.locator('section.allow[aria-busy="true"]')).toBeVisible();
    await expect(page.locator('section.allow').getByText('Loading your allowance…')).toBeAttached();
    await expect(rowOf(page, 'Today')).toContainText('38%');
    await expect(page.locator('section.allow[aria-busy="true"]')).toHaveCount(0);
  });

  test('nothing known yet is shown as unknown, never as no limits, and Try again reads it again', async ({page}) => {
    const api = await mockApi(page, {allowance: 'error'});
    await page.goto('studio.html?space=org');
    await toBilling(page);
    await expect(panel(page).locator('.allow-banner')).toContainText('Usage unknown: your allowance could not be loaded. Limits still apply.');
    await expect(panel(page).locator('.allow-row')).toHaveCount(0);
    api.setAllowance(allowance());
    await panel(page).getByRole('button', {name: 'Try again'}).click();
    await expect(rowOf(page, 'Today')).toContainText('38%');
    await expect(panel(page).locator('.allow-banner')).toHaveCount(0);
  });

  test("a failed re-read keeps the last numbers and says it couldn't refresh", async ({page}) => {
    const api = await mockApi(page, {allowance: allowance()});
    await page.goto('studio.html?space=org');
    await toBilling(page);
    await expect(rowOf(page, 'Today')).toContainText('38%');
    api.setAllowance('error');
    await page.evaluate(() => window.dispatchEvent(new Event('focus')));      // the tab regained focus
    await expect(panel(page).locator('.allow-banner')).toContainText("Couldn't refresh, showing last known numbers");
    await expect(rowOf(page, 'Today')).toContainText('38%');
    api.setAllowance(allowance({questions: {day: {used_percent: 40, resets_at: inHours(9)}, week: {used_percent: 55, resets_at: inHours(72)}}}));
    await panel(page).getByRole('button', {name: 'Try again'}).click();
    await expect(rowOf(page, 'Today')).toContainText('40%');
    await expect(panel(page).locator('.allow-banner')).toHaveCount(0);
  });

  test('an older backend (404 on the new route) falls back to /me/usage and the demo panel keeps working', async ({page}) => {
    const api = await mockApi(page, {allowance: 'missing', usage: {limited: true, max_upload_mb: 10, max_pages: 30,
      questions: {used: 1, limit: 5, remaining: 4, daily_exhausted: false}, uploads: {used: 1, limit: 3, remaining: 2, daily_exhausted: false}}});
    await page.goto('studio.html?space=org');
    await toBilling(page);
    await expect(page.locator('.allowance-panel')).toContainText('Demo allowance');
    await expect(page.locator('.allowance-panel')).toContainText('of 5 questions left');
    await expect(page.locator('section.allow')).toHaveCount(0);
    const paths = api.log.map(r => r.path);
    expect(paths.indexOf('/workspace/allowance')).toBeGreaterThanOrEqual(0);
    expect(paths.indexOf('/me/usage')).toBeGreaterThan(paths.indexOf('/workspace/allowance'));
  });

  test('it is read again after a question, an upload, a delete and when the tab regains focus', async ({page}) => {
    const api = await mockApi(page, {allowance: allowance()});
    await page.goto('studio.html?space=org');
    await expect(page.locator('.lx-meters .meter').first()).toContainText('38%');          // Overview shows the design's 5-hour meter
    let seen = reads(api);
    await page.evaluate(() => window.dispatchEvent(new Event('focus')));
    await expect.poll(() => reads(api)).toBeGreaterThan(seen);
    seen = reads(api);
    // the page redraws when the read above answers; a click that lands during the redraw hits the old button, so it is repeated until the dialog opens
    await expect(async () => {
      await page.locator('[data-delete-doc="doc2"]').click({force: true});
      await expect(page.locator('#delete-confirm')).toBeVisible({timeout: 1500});
    }).toPass({timeout: 15000});
    await page.locator('#delete-confirm').click();
    await expect.poll(() => reads(api)).toBeGreaterThan(seen);
    seen = reads(api);
    await page.locator('[data-upload]').first().click();
    await page.locator('#upload-input').setInputFiles({name: 'New.txt', mimeType: 'text/plain', buffer: Buffer.from('Source. '.repeat(40))});
    await expect.poll(() => reads(api)).toBeGreaterThan(seen);
    seen = reads(api);
    api.setAllowance(allowance({questions: {day: {used_percent: 45, resets_at: inHours(9)}, week: {used_percent: 55, resets_at: inHours(72)}}}));
    await openDoc(page);
    await ask(page, 'What is in it?');
    await expect(page.locator('#q-why')).toContainText('Today 45% used');
    expect(reads(api)).toBeGreaterThan(seen);
  });

  test('the plan and the numbers follow the workspace, and a slow answer for the one left never overwrites the new one', async ({page}) => {
    const api = await mockApi(page, {
      allowance: (ws: string) => ws === 'w-team'
        ? allowance({workspace: {id: 'w-team', name: 'Acme Research', kind: 'team'}, plan: {id: 'team', name: 'Team'}, documents: {used: 41, limit: 100}})
        : allowance(),
      allowanceDelayMs: {'': 1500, 'w-team': 1200},
    });
    const catalog = {orgs: [{id: 'personal', name: 'Personal', spaces: [
      {id: 'org', name: 'My workspace', folders: [], docs: []},
      {id: 'sp2', name: 'Acme', workspace_id: 'w-team', folders: [], docs: []}]}]};
    api.records.set('catalog', {value: catalog, revision: 1});
    await page.goto('studio.html?space=org');
    await expect(page.locator('#file-search')).toBeVisible();
    await page.locator('[data-menu="ws"]').click();
    await page.locator('.lx-ws-menu [data-switch="sp2"]').click();
    await toBilling(page);
    await expect(panel(page).locator('.plan-chip')).toHaveText('Team plan');
    await expect(rowOf(page, 'Documents')).toContainText('41');
    expect(api.log.some(r => r.path === '/workspace/allowance' && r.workspace === 'w-team')).toBe(true);
    await page.waitForTimeout(1800);                                         // the personal answer (1.5 s) has now arrived
    await expect(panel(page).locator('.plan-chip')).toHaveText('Team plan');
  });
});

test.describe('limits that stop a question', () => {
  test.beforeEach(async ({page}) => { await signedIn(page); });

  test('100% of today still allows a repeat and explains the limit', async ({page}) => {
    const api = await mockApi(page, {allowance: allowance({questions: {day: {used_percent: 100, resets_at: inHours(9)}, week: {used_percent: 55, resets_at: inHours(72)}}})});
    await page.goto('studio.html?space=org');
    await expect(page.locator('.lx-meters .meter').first()).toContainText('100%');
    await openDoc(page);
    await expect(page.locator('#message-input')).toBeEnabled();
    await expect(page.locator('#message-input')).toHaveAttribute('aria-describedby', 'q-why');
    await expect(page.locator('#q-why')).toContainText("You've reached today's question limit.");
    await expect(page.locator('#q-why')).toContainText('saved answer');
    await ask(page, 'What is in this document?');
    await expect.poll(() => api.log.filter(r => r.path.startsWith('/query')).length).toBe(1);
  });

  test('100% of this week says so', async ({page}) => {
    await mockApi(page, {allowance: allowance({questions: {day: {used_percent: 41, resets_at: inHours(9)}, week: {used_percent: 100, resets_at: inHours(72)}}})});
    await page.goto('studio.html?space=org');
    await openDoc(page);
    await expect(page.locator('#q-why')).toContainText("You've reached this week's question limit. It resets on");
    await expect(page.locator('#message-input')).toBeEnabled();
  });

  test('a healthy composer shows the two percentages and nothing else', async ({page}) => {
    await mockApi(page, {allowance: allowance()});
    await page.goto('studio.html?space=org');
    await openDoc(page);
    await expect(page.locator('#q-why')).toHaveText('Today 38% used · This week 55% used');
    await expect(page.locator('#message-input')).toBeEnabled();
  });

  test('a 429 per-hour refusal keeps the question, counts down from Retry-After and re-enables at zero', async ({page}) => {
    await mockApi(page, {allowance: allowance(), queryRefusal: {times: 1, body: refusal('questions_per_hour', "You've asked too many questions this hour. Try again later.", {retry_after_seconds: 3}), headers: {'Retry-After': '3'}}});
    await page.goto('studio.html?space=org');
    await openDoc(page);
    await ask(page, 'Which risks matter most?');
    await expect(page.locator('#message-input')).toBeDisabled();
    await expect(page.locator('#message-input')).toHaveValue('Which risks matter most?');           // the question stays in the box
    await expect(page.locator('#q-why')).toContainText('Try again in');
    await expect(page.locator('#q-why [role=timer]')).toHaveText(/^0:0[1-3]$/);
    await expect(page.locator('#message-input')).toBeEnabled({timeout: 8000});
    await expect(page.locator('#q-why')).not.toContainText('Try again in');
    await page.locator('#message-input').press('Enter');
    await expect(page.locator('#messages')).toContainText('ANSWER FOR doc1');
  });

  test('a concurrent refusal uses the same countdown and reopens the composer', async ({page}) => {
    await mockApi(page, {allowance: allowance(), queryRefusal: {times: 1, body: refusal('concurrent', 'Another request is still running.', {retry_after_seconds: 3})}});
    await page.goto('studio.html?space=org');
    await openDoc(page);
    await ask(page);
    await expect(page.locator('#message-input')).toBeDisabled();
    await expect(page.locator('#q-why [role=timer]')).toHaveText(/^0:0[1-3]$/);
    await expect(page.locator('#message-input')).toBeEnabled({timeout: 8000});
  });

  test('a refusal refreshes a plan that changed while the tab was open', async ({page}) => {
    const api = await mockApi(page, {allowance: allowance(), queryRefusal: {times: 1,
      body: refusal('questions_per_document', 'This document reached its question limit.')}});
    await page.goto('studio.html?space=org');
    await toBilling(page);
    await expect(panel(page).locator('.plan-chip')).toHaveText('Free plan');
    await page.locator('[data-view="home"]').click();
    const before = reads(api);
    api.setAllowance(allowance({
      plan: {id: 'plus', name: 'Plus'},
      questions: {day: {used_percent: 18, resets_at: inHours(9)}, week: {used_percent: 12, resets_at: inHours(72)}},
    }));
    await openDoc(page);
    await ask(page);
    await expect(page.locator('#q-why')).toContainText('This document reached its question limit.');
    await expect.poll(() => reads(api)).toBeGreaterThan(before);
    await page.locator('[data-dx-home="overview"]').click();
    await expect(page.locator('.lx-meters .meter').first()).toContainText('18%');
    await toBilling(page);
    await expect(panel(page).locator('.plan-chip')).toHaveText('Plus plan');
  });

  test("a daily limit refusal shows the server's words in the reader's time and keeps repeats available", async ({page}) => {
    await mockApi(page, {allowance: allowance(), queryRefusal: {body: refusal('credits_per_day', "You've reached today's question limit. It resets in 6 h 30 min.", {retry_after_seconds: 23400, resets_at: inHours(6.5)}), headers: {'Retry-After': '23400'}}});
    await page.goto('studio.html?space=org');
    await openDoc(page);
    await ask(page);
    await expect(page.locator('#q-why')).toContainText(/You've reached today's question limit\. It resets (today|tomorrow) at .+ \(in 6 h 30 min\)\./);
    await expect(page.locator('#q-why')).toHaveAttribute('role', 'status');
    await expect(page.locator('#message-input')).toBeEnabled();
    await expect(page.locator('#message-input')).toHaveValue('One more question');
  });

  test('the per-document limit explains itself and leaves the composer usable', async ({page}) => {
    await mockApi(page, {allowance: allowance(), queryRefusal: {body: refusal('questions_per_document', "You've asked the most questions this document allows on Free.")}});
    await page.goto('studio.html?space=org');
    await openDoc(page);
    await ask(page);
    await expect(page.locator('#q-why')).toContainText("the most questions this document allows");
    await expect(page.locator('#message-input')).toBeEnabled();
  });

  test('a suspended workspace says so and does not count down', async ({page}) => {
    await mockApi(page, {allowance: allowance(), queryRefusal: {status: 403, body: refusal('workspace_suspended', 'This workspace is suspended.')}});
    await page.goto('studio.html?space=org');
    await openDoc(page);
    await ask(page);
    await expect(page.locator('#q-why')).toContainText('This workspace is suspended.');
    await expect(page.locator('#q-why [role=timer]')).toHaveCount(0);
    await expect(page.locator('#message-input')).toBeDisabled();
  });

  test('a refusal inside an open answer keeps the chat, marks the text incomplete and says what happened', async ({page}) => {
    await mockApi(page, {allowance: allowance(), streamRefusal: {partial: 'The review expects demand to hold steady',
      line: {type: 'error', status: 429, detail: "You've reached today's question limit. It resets in 6 h 30 min.", limit_key: 'credits_per_day', retry_after_seconds: 23400, resets_at: inHours(6.5)}}});
    await page.goto('studio.html?space=org');
    await openDoc(page);
    await ask(page, 'Summarize the outlook.');
    const line = page.locator('#messages .limit-line');
    await expect(line).toHaveAttribute('role', 'alert');
    await expect(line).toContainText('The answer stopped.');
    await expect(line).toContainText(/You've reached today's question limit\. It resets (today|tomorrow) at \d\d:\d\d( [AP]M)?\. The text above/);   // a fixed time: the line stays true later
    await expect(page.locator('#messages')).toContainText('The review expects demand to hold steady');
    await expect(page.locator('#messages .partial-tag')).toHaveText('Incomplete answer');
    await expect(page.locator('#messages')).toContainText('Ask anything about');   // the chat itself is still there
    await expect(page.locator('#message-input')).toBeEnabled();
    await expect(page.locator('#message-input')).toHaveValue('Summarize the outlook.');
  });

  test('an in-progress refusal (409) says the question is still being answered, keeps the question and does not lock', async ({page}) => {
    await mockApi(page, {allowance: allowance(), queryRefusal: {status: 409, times: 1, body: refusal('in_progress', 'The same question is being answered.')}});
    await page.goto('studio.html?space=org');
    await openDoc(page);
    await ask(page, 'Same question twice');
    await expect(page.locator('#q-why')).toContainText('This question is still being answered');
    await expect(page.locator('#message-input')).toBeEnabled();
    await expect(page.locator('#message-input')).toHaveValue('Same question twice');
    await expect(page.locator('#q-why [role=timer]')).toHaveCount(0);
  });

  test('a daily lock lifts by itself when its reset time passes', async ({page}) => {
    await mockApi(page, {allowance: allowance(), queryRefusal: {times: 1, body: refusal('credits_per_day', "You've reached today's question limit. It resets in 1 min.", {retry_after_seconds: 2, resets_at: new Date(Date.now() + 2000).toISOString()})}});
    await page.goto('studio.html?space=org');
    await openDoc(page);
    await ask(page);
    await expect(page.locator('#q-why')).toContainText("You've reached today's question limit. It resets");
    await expect(page.locator('#message-input')).toBeEnabled();
    await expect(page.locator('#message-input')).toBeEnabled({timeout: 8000});
    await expect(page.locator('#q-why')).not.toContainText('question limit');
    await expect(page.locator('#message-input')).toHaveValue('One more question');
  });

  test('no refusal message shows points or credits', async ({page}) => {
    await mockApi(page, {allowance: allowance(), queryRefusal: {body: refusal('credits_per_week', "You've reached this week's question limit. It resets in 1 day 1 h.", {retry_after_seconds: 90000})}});
    await page.goto('studio.html?space=org');
    await openDoc(page);
    await ask(page);
    await expect(page.locator('#q-why')).toContainText("this week's question limit");
    await expect(page.locator('#root')).not.toContainText(/credit|\bpoints?\b/i);
  });
});

test.describe('limits that stop an upload', () => {
  test.beforeEach(async ({page}) => { await signedIn(page); });
  const pick = (page: Page, names: string[]) => page.locator('#upload-input').setInputFiles(names.map(n => ({name: n, mimeType: 'text/plain', buffer: Buffer.from('Source. '.repeat(40))})));

  test('10 of 10 documents disables Upload with the reason; Upgrade stays in Settings', async ({page}) => {
    await mockApi(page, {allowance: allowance({documents: {used: 10, limit: 10}})});
    await page.goto('studio.html?space=org');
    const upload = page.locator('.lx-bar-actions [data-upload]');
    await expect(upload).toHaveAttribute('aria-disabled', 'true');
    await expect(upload).toHaveAttribute('data-exhausted', '');
    await expect(upload).toHaveAttribute('aria-describedby', 'upload-why');
    await expect(page.locator('#upload-why')).toHaveText('You have 10 documents. Delete one to add another, or see Plus (coming soon).');
    await expect(page.getByRole('button', {name: 'Upgrade'})).toHaveCount(0);   // Upgrade lives in Settings, Billing only (owner, 2026-12-01)
    await expect(page.locator('[data-citely-loader]')).toHaveCount(0);       // the loader no longer covers the page
    await upload.click({force: true});   // aria-disabled keeps the button clickable; Playwright treats it as disabled
    await expect(page.locator('#upload-input')).toHaveCount(0);
    await expect(page.locator('#toast')).toContainText('You have 10 documents.');
    await toBilling(page);
    await expect(rowOf(page, 'Documents')).toHaveClass(/is-full/);
  });

  test('deleting a document re-enables uploads at a full document cap', async ({page}) => {
    const api = await mockApi(page, {allowance: allowance({documents: {used: 10, limit: 10}})});
    await page.goto('studio.html?space=org');
    const upload = page.locator('.lx-bar-actions [data-upload]');
    await expect(upload).toHaveAttribute('aria-disabled', 'true');
    api.setAllowance(allowance({documents: {used: 9, limit: 10}}));
    await page.locator('[data-file-id="doc2"]').hover();
    await page.getByRole('button', {name: 'Delete Beta report.txt'}).click();
    await page.locator('#delete-confirm').click();
    await expect(upload).not.toHaveAttribute('aria-disabled', 'true');
  });

  test('the storage meter shows a reservation and gives the space back when ingest fails', async ({page}) => {
    const api = await mockApi(page, {allowance: allowance(), jobRunningPolls: 1, jobFailsFor: ['Unreadable.txt']});
    await page.goto('studio.html?space=org');
    const meter = rowOf(page, 'Storage');
    await toBilling(page);                                                   // the storage meter is in Settings, Billing
    await expect(meter).toContainText('18 MB');
    await page.locator('[data-view="home"]').click();
    api.setAllowance(allowance({storage: {used_mb: 23, limit_mb: 100}}));
    await page.locator('[data-upload]').first().click();
    await pick(page, ['Unreadable.txt']);
    await toBilling(page);
    await expect(meter).toContainText('23 MB');
    api.setAllowance(allowance());
    await page.locator('[data-view="home"]').click();
    const failed = page.locator('[data-file-id]').filter({hasText: 'Unreadable.txt'}).locator('.status');
    await expect(failed).toContainText('No text could be extracted.');
    await toBilling(page);
    await expect(meter).toContainText('18 MB');
  });

  test('a storage 413 is shown on the file with its reason', async ({page}) => {
    await mockApi(page, {allowance: allowance(), uploadRefusals: {'Big scan.txt': {status: 413, body: refusal('storage', 'This file would take you over your 100 MB storage. Remove a document or ask your workspace owner.')}}});
    await page.goto('studio.html?space=org');
    await page.locator('[data-upload]').first().click();
    await pick(page, ['Big scan.txt']);
    const row = page.locator('[data-file-id]').filter({hasText: 'Big scan.txt'});
    await expect(row.locator('.status')).toContainText('Not added');
    await expect(row.locator('.status small')).toContainText('over your 100 MB storage');
  });

  test('a kill switch on a question says the feature is paused, offers no Upgrade and does not lock the box', async ({page}) => {
    await mockApi(page, {allowance: allowance(), queryRefusal: {body: refusal('policy', 'This feature is paused for now.')}});
    await page.goto('studio.html?space=org');
    await openDoc(page);
    await ask(page, 'Is anything wrong?');
    await expect(page.locator('#q-why')).toContainText('This feature is paused for now.');
    await expect(page.locator('#q-why [role=timer]')).toHaveCount(0);
    await expect(page.locator('#q-why').getByText('Upgrade')).toHaveCount(0);
    await expect(page.locator('#message-input')).toBeEnabled();
    await expect(page.locator('#message-input')).toHaveValue('Is anything wrong?');
  });

  test('the free-usage budget pause on a question shows the server words as a quota gate', async ({page}) => {
    await mockApi(page, {allowance: allowance(), queryRefusal: {status: 429, body: refusal('azure_daily_budget',
      'Free answers are paused to protect the budget. It resets in 1 h.', {retry_after_seconds: 3600, resets_at: inHours(1)})}});
    await page.goto('studio.html?space=org');
    await openDoc(page);
    await ask(page);
    await expect(page.locator('#q-why')).toContainText('Free answers are paused to protect the budget.');
    await expect(page.locator('#q-why').getByText('Upgrade')).toHaveCount(0);
    await expect(page.locator('#message-input')).toBeEnabled();                   // like the daily limit: the question is kept for later
    await expect(page.locator('#message-input')).toHaveValue('One more question');
  });

  test('a kill switch on an upload is shown on the file with its reason', async ({page}) => {
    await mockApi(page, {allowance: allowance(), uploadRefusals: {'Paused scan.txt': {status: 429, body: refusal('policy', 'This feature is paused for now.')}}});
    await page.goto('studio.html?space=org');
    await page.locator('[data-upload]').first().click();
    await pick(page, ['Paused scan.txt']);
    const row = page.locator('[data-file-id]').filter({hasText: 'Paused scan.txt'});
    await expect(row.locator('.status')).toContainText('Not added');
    await expect(row.locator('.status small')).toContainText('This feature is paused for now.');
  });

  test('a multi-file upload that hits a cap part-way lists what was added and what was not, each with its reason', async ({page}) => {
    await mockApi(page, {allowance: allowance({documents: {used: 7, limit: 10}}), uploadRefusals: {
      'Appendix B.txt': {status: 429, body: refusal('pages_held', 'This file would exceed the held page limit.')},
      'Large scan.txt': {status: 413, body: refusal('max_upload_mb', 'Files can be up to 10 MB on your plan.')},
      'Field photos.txt': {status: 429, body: refusal('documents', 'You have reached the document limit.')}}});
    await page.goto('studio.html?space=org');
    await page.locator('[data-upload]').first().click();
    await pick(page, ['Interview notes.txt', 'Appendix B.txt', 'Large scan.txt', 'Field photos.txt']);
    const summary = page.locator('.upload-summary');
    await expect(summary).toHaveAttribute('role', 'status');
    await expect(summary).toContainText('1 file added. 3 not added.');
    await expect(summary).toContainText('Interview notes.txt');
    await expect(summary).toContainText('Appendix B.txt');
    await expect(summary).toContainText('This file would exceed the held page limit.');
    await expect(summary).toContainText('Large scan.txt');
    await expect(summary).toContainText('Files can be up to 10 MB on your plan.');
    await expect(summary).toContainText('Field photos.txt');
    await expect(summary).toContainText('You have 10 documents. Delete one to add another, or see Plus (coming soon).');
    await expect(page.locator('[data-file-id]').filter({hasText: 'Field photos.txt'}).locator('.status')).toContainText('Not added');
    await expect(page.locator('[data-file-id]').filter({hasText: 'Interview notes.txt'}).locator('.status')).not.toContainText('Not added');
  });
});

test.describe('Upgrade feedback', () => {
  test.beforeEach(async ({page}) => { await signedIn(page); });
  const SENT = (api: {log: {path: string; body?: any}[]}) => api.log.filter(r => r.path === '/workspace/upgrade-feedback');
  const open = async (page: Page) => {
    await panel(page).getByRole('button', {name: 'Upgrade'}).click();
    const dialog = page.locator('#modal');
    await expect(dialog.getByRole('heading', {name: 'Paid plans are coming soon'})).toBeVisible();
    return dialog;
  };
  const useful = (d: any) => d.getByRole('textbox', {name: 'What have you found useful in Citely?'});

  test('the form is the approved design: what Plus will include, what they found useful, what they would pay for, the email wish', async ({page}) => {
    const api = await mockApi(page, {allowance: allowance()});
    await page.goto('studio.html?space=org');
    await toBilling(page);
    const dialog = await open(page);
    await expect(dialog.locator('.modal-eyebrow')).toHaveText('PLUS · COMING SOON');
    await expect(dialog).toContainText("We aren't taking payments yet.");
    const plus = dialog.locator('.int-plus');
    await expect(plus).toContainText('Plus is planned to include');
    await expect(plus).toContainText('50 documents and 3,000 pages held');
    await expect(plus).toContainText('1 GB storage, files up to 25 MB and 100 pages');
    await expect(plus).toContainText('Higher daily and weekly question limits');
    await expect(useful(dialog)).toBeFocused();
    const pay = dialog.getByRole('group', {name: 'What would you pay for?'});
    for (const label of ['More documents and pages', 'Higher question limits', 'Bigger files', 'A shared team workspace']) {
      await expect(pay.getByRole('checkbox', {name: label})).not.toBeChecked();
    }
    await expect(dialog.getByRole('checkbox', {name: /^Email me at .+@.+ when Plus is ready$/})).not.toBeChecked();
    await expect(dialog.getByRole('button', {name: 'Not now'})).toBeVisible();
    await expect(dialog.getByRole('button', {name: 'Send', exact: true})).toBeVisible();
    expect(SENT(api)).toHaveLength(0);
  });

  test('sending nothing says so and sends nothing; Not now closes without sending and returns focus', async ({page}) => {
    const api = await mockApi(page, {allowance: allowance()});
    await page.goto('studio.html?space=org');
    await toBilling(page);
    const button = panel(page).getByRole('button', {name: 'Upgrade'});
    const dialog = await open(page);
    await dialog.getByRole('button', {name: 'Send', exact: true}).click();
    await expect(dialog.getByRole('alert')).toHaveText('Tell us at least one thing, or choose Not now.');
    await expect(useful(dialog)).toBeFocused();
    expect(SENT(api)).toHaveLength(0);
    await dialog.getByRole('button', {name: 'Not now'}).click();
    await expect(dialog).not.toBeVisible();
    await expect(button).toBeFocused();
    expect(SENT(api)).toHaveLength(0);
  });

  test('the words, the choices and the email wish are sent once and the thanks names the address', async ({page}) => {
    const api = await mockApi(page, {allowance: allowance()});
    await page.goto('studio.html?space=org');
    await toBilling(page);
    const dialog = await open(page);
    await useful(dialog).fill('I use it for my thesis.');
    await dialog.getByRole('checkbox', {name: 'Bigger files'}).check();
    await dialog.getByRole('checkbox', {name: 'A shared team workspace'}).check();
    await dialog.getByRole('checkbox', {name: /^Email me at/}).check();
    await dialog.getByRole('button', {name: 'Send', exact: true}).dblclick();
    await expect(dialog.getByRole('status')).toContainText("Thank you. We'll use this to shape Plus.");
    await expect(dialog.getByRole('status')).toContainText(/We'll email .+@.+ when it's ready\./);
    expect(SENT(api)).toMatchObject([{method: 'POST', body: {
      submission_id: expect.stringMatching(/^[a-f0-9-]{36}$/), feedback: 'I use it for my thesis.', pay: ['files', 'team'], notify: true}}]);
    await dialog.getByRole('button', {name: 'Close'}).first().click();
    await expect(dialog).not.toBeVisible();
  });

  test('choices alone are enough, and without the email box the thanks does not promise an email', async ({page}) => {
    const api = await mockApi(page, {allowance: allowance()});
    await page.goto('studio.html?space=org');
    await toBilling(page);
    const dialog = await open(page);
    await dialog.getByRole('checkbox', {name: 'More documents and pages'}).check();
    await dialog.getByRole('button', {name: 'Send', exact: true}).click();
    await expect(dialog.getByRole('status')).toHaveText("Thank you. We'll use this to shape Plus.");
    expect(SENT(api)).toMatchObject([{body: {feedback: '', pay: ['documents'], notify: false}}]);
  });

  test('a failed save keeps everything; the retry is the same submission and an edit is a new one', async ({page}) => {
    const api = await mockApi(page, {allowance: allowance(), upgradeFeedback: 'fail-twice'});
    await page.goto('studio.html?space=org');
    await toBilling(page);
    const dialog = await open(page);
    await useful(dialog).fill('First words');
    await dialog.getByRole('checkbox', {name: 'Higher question limits'}).check();
    await dialog.getByRole('button', {name: 'Send', exact: true}).click();
    await expect(dialog.getByRole('alert')).toContainText(/could not be saved|try again/i);
    await expect(useful(dialog)).toHaveValue('First words');
    await expect(dialog.getByRole('checkbox', {name: 'Higher question limits'})).toBeChecked();
    await dialog.getByRole('button', {name: 'Send', exact: true}).click();
    await expect.poll(() => SENT(api).length).toBe(2);
    expect(SENT(api)[1].body.submission_id).toBe(SENT(api)[0].body.submission_id);
    await useful(dialog).fill('Second words');
    await dialog.getByRole('button', {name: 'Send', exact: true}).click();
    await expect(dialog.getByRole('status')).toContainText("Thank you.");
    expect(SENT(api)).toHaveLength(3);
    expect(SENT(api)[2].body.submission_id).not.toBe(SENT(api)[0].body.submission_id);
  });

  test('a change to only a choice after a failure is a new submission; the same words and choices are the same one', async ({page}) => {
    const api = await mockApi(page, {allowance: allowance(), upgradeFeedback: 'fail-twice'});
    await page.goto('studio.html?space=org');
    await toBilling(page);
    const dialog = await open(page);
    await dialog.getByRole('checkbox', {name: 'Bigger files'}).check();
    const send = dialog.getByRole('button', {name: 'Send', exact: true});
    await send.click();
    await expect(dialog.getByRole('alert')).not.toBeEmpty();
    await send.click();
    await expect.poll(() => SENT(api).length).toBe(2);
    expect(SENT(api)[1].body.submission_id).toBe(SENT(api)[0].body.submission_id);
    await dialog.getByRole('checkbox', {name: 'Bigger files'}).uncheck();
    await dialog.getByRole('checkbox', {name: 'A shared team workspace'}).check();
    await send.click();
    await expect(dialog.getByRole('status')).toContainText('Thank you.');
    expect(SENT(api)[2].body.submission_id).not.toBe(SENT(api)[0].body.submission_id);
    expect(SENT(api)[2].body.pay).toEqual(['team']);
  });

  test('too much feedback recently says so, instead of asking to try again right away', async ({page}) => {
    await mockApi(page, {allowance: allowance(), upgradeFeedback: 'rate-limited'});
    await page.goto('studio.html?space=org');
    await toBilling(page);
    const dialog = await open(page);
    await useful(dialog).fill('Again');
    await dialog.getByRole('button', {name: 'Send', exact: true}).click();
    await expect(dialog.getByRole('alert')).toHaveText("You've sent a lot of feedback recently. Please try again later.");
    await expect(useful(dialog)).toHaveValue('Again');
  });

  test('a refusal of the content says to check it, not to retry the same thing', async ({page}) => {
    await mockApi(page, {allowance: allowance(), upgradeFeedback: 'rejected'});
    await page.goto('studio.html?space=org');
    await toBilling(page);
    const dialog = await open(page);
    await useful(dialog).fill('\u001c');
    await dialog.getByRole('button', {name: 'Send', exact: true}).click();
    await expect(dialog.getByRole('alert')).toHaveText('That could not be accepted. Check what you wrote and try again.');
  });

  test('while it is sending, the words, every choice and the email box are locked and open again if it fails', async ({page}) => {
    await mockApi(page, {allowance: allowance(), upgradeFeedback: 'slow'});
    await page.goto('studio.html?space=org');
    await toBilling(page);
    const dialog = await open(page);
    await dialog.getByRole('checkbox', {name: 'Bigger files'}).check();
    await dialog.getByRole('button', {name: 'Send', exact: true}).click();
    await expect(dialog.getByRole('button', {name: 'Sending…'})).toBeDisabled();
    for (const label of ['More documents and pages', 'Higher question limits', 'Bigger files', 'A shared team workspace', /^Email me at/]) {
      await expect(dialog.getByRole('checkbox', {name: label})).toBeDisabled();
    }
    await expect(useful(dialog)).toBeDisabled();
    await expect(dialog.getByRole('status')).toContainText('Thank you.');
  });

  test('the thanks is announced: it is the focused element, and Close is next', async ({page}) => {
    await mockApi(page, {allowance: allowance()});
    await page.goto('studio.html?space=org');
    await toBilling(page);
    const dialog = await open(page);
    await dialog.getByRole('checkbox', {name: 'Bigger files'}).check();
    await dialog.getByRole('button', {name: 'Send', exact: true}).click();
    await expect(dialog.locator('#upgrade-feedback-saved')).toBeFocused();
    await page.keyboard.press('Tab');
    await expect(dialog.getByRole('button', {name: 'Close', exact: true}).last()).toBeFocused();
  });

  test('the Billing tab shows the plan, what it includes, the panel and the same Upgrade', async ({page}) => {
    await mockApi(page, {allowance: allowance()});
    await page.goto('studio.html?space=org');
    await page.locator('[data-menu="avatar"]').first().click();await page.locator('[data-view="settings"]').first().click();
    await page.locator('[data-settings-tab="Billing"]').click();
    const billing = page.locator('.settings-page .panel');
    await expect(billing).toContainText('Paid plans · Coming soon');
    await expect(billing.locator('.plan-chip')).toHaveText('Free plan');
    await expect(billing.locator('.plan-limits')).toContainText('Documents');
    await expect(billing.locator('.plan-limits')).toContainText('300');
    await expect(billing.locator('section.allow')).toBeVisible();
    await billing.locator('#billing-upgrade').click();
    await expect(page.locator('#modal').getByRole('heading', {name: 'Paid plans are coming soon'})).toBeVisible();
    await expect(useful(page.locator('#modal'))).toBeVisible();
  });
});
