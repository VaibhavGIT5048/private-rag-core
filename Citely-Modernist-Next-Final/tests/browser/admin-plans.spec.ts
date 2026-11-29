import {test, expect, Page} from '@playwright/test';

/** Story 3.2, T3.2.7: the admin console's Plans screen, one workspace's plan and overrides (in the user drawer), the ledger viewer and the
 *  new activity labels, against a stateful mock of the /admin API. Every screen state: loading, empty, error with retry, saving, saved,
 *  refused (422 per key and for the reason) and failed (a server error that can be retried). A change asks for a reason in a confirmation
 *  dialog, and a double click sends once. */

const ADMIN = 'citelyapp.tech@gmail.com';
const token = () => 'e30.' + Buffer.from(JSON.stringify({exp: 9999999999})).toString('base64') + '.t';
const signedIn = (page: Page) => page.addInitScript(t => { sessionStorage.setItem('citely.admin.this.token', t); localStorage.setItem('citely.admin.this.email', 'citelyapp.tech@gmail.com'); }, token());
const NO_LIMIT = 1_000_000_000;

type Plan = {id: string; name: string; visible: boolean; sort_order: number; values: Record<string, any>};
type Control = {
  plans: 'ok' | 'empty' | 'error' | 'slow'; plansDelayMs: number;
  save: 'ok' | 'key-422' | 'reason-422' | 'fail' | 'fail-once'; saveDelayMs: number;
  entitlements: 'ok' | 'error-once' | 'not-found';
  ledger: 'ok' | 'empty' | 'error-once';
  admin: boolean;               // the one account in the list is an admin account
};

async function adminApi(page: Page, init: Partial<Control> = {}) {
  const ctl: Control = {plans: 'ok', plansDelayMs: 0, save: 'ok', saveDelayMs: 0, entitlements: 'ok', ledger: 'ok', admin: false, ...init};
  const plans: Plan[] = [
    {id: 'free', name: 'Free', visible: true, sort_order: 10, values: {uploads: 10, pages_held: 300, max_upload_mb: 10, max_pages_per_document: 30, questions_per_document: 10, questions_per_hour: 20, storage_mb: 100, members: 1, max_concurrent_ai: 1, credits_per_day: 400, credits_per_week: 800}},
    {id: 'plus', name: 'Plus', visible: true, sort_order: 20, values: {uploads: 50, max_upload_mb: 25, credits_per_day: 1000, credits_per_week: 3500, uploads_per_day: 10}},
    {id: 'internal', name: 'Internal', visible: false, sort_order: 99, values: {uploads: NO_LIMIT, credits_per_day: NO_LIMIT}},
  ];
  const ws = {plan: 'free', overrides: {} as Record<string, any>};
  const effective = () => {
    const base = plans.find(p => p.id === ws.plan)!.values;
    return {uploads: NO_LIMIT, features: [], ...base, ...Object.fromEntries(Object.entries(ws.overrides).map(([k, o]: any) => [k, o.value]))};
  };
  const view = () => ({plan: ws.plan, effective: effective(), overrides: ws.overrides});
  const log: {method: string; path: string; query: string; body?: any}[] = [];
  const count = (method: string, path: string) => log.filter(r => r.method === method && r.path === path).length;
  let saveFailures = 0, entitlementErrors = 0, ledgerErrors = 0;
  const day = new Date().toISOString().slice(0, 10);
  await page.route(/127\.0\.0\.1:8000/, async route => {
    const req = route.request(), url = new URL(req.url()), path = url.pathname, method = req.method();
    let body: any; try { body = req.postDataJSON(); } catch { body = undefined; }
    log.push({method, path, query: url.search, body});
    const json = (status: number, data: any) => route.fulfill({status, contentType: 'application/json', headers: {'access-control-allow-origin': '*', 'access-control-allow-methods': '*', 'access-control-allow-headers': '*'}, body: JSON.stringify(data)});
    if (method === 'OPTIONS') return json(204, {});
    if (path === '/health') return json(200, {status: 'ok'});
    if (!(req.headers()['authorization'] || '').startsWith('Bearer ')) return json(401, {detail: 'Not authenticated'});
    if (path === '/admin/overview') return json(200, {environment: {name: 'local'}, users: {total: 2, members: 2, by_status: {approved: 2, pending: 0, declined: 0, suspended: 0}, new_24h: 0, new_7d: 0, online_now: 0, active_24h: 0, documents: 0, questions: 0, demo_requests_pending: 0, demo_requests_total: 0},
      per_day: [], limits: {enabled: true, period: 'total', uploads_per_account: 3, questions_per_account: 5, uploads_per_day: 200, questions_per_day: 1000, max_upload_mb: 50, max_pages: 300}, usage_today: {upload: 0, question: 0}});
    if (path === '/admin/users') return json(200, {total: 1, items: [{id: 'u-mem', email: 'member@example.org', status: 'approved', created_at: '2026-09-20T10:00:00Z', last_seen_at: null, documents: 0, questions: 0, providers: [], has_password: true, is_admin: ctl.admin, online: false, presence: 'offline'}]});
    if (path === '/admin/users/u-mem') return json(200, {user: {id: 'u-mem', email: 'member@example.org', status: 'approved', created_at: '2026-09-20T10:00:00Z', last_seen_at: null, has_password: true, is_admin: ctl.admin, status_reason: null, presence: 'offline'},
      providers: [], documents: [], questions: 0, highlights: 0, notes: 0, storage_bytes: 0, usage: {total: {}, today: {}}, trusted_browsers: [], events: []});
    if (path === '/admin/events') return json(200, {items: [
      {id: 4, at: new Date().toISOString(), type: 'allowance.adjusted', email: null, country: null, timezone: null, detail: {workspace_id: 'u-mem', credits: -100, reason: 'refund'}},
      {id: 3, at: new Date().toISOString(), type: 'entitlement.override_cleared', email: null, country: null, timezone: null, detail: {key: 'max_upload_mb', from: 25, to: null, by: ADMIN, reason: 'back to plan'}},
      {id: 2, at: new Date().toISOString(), type: 'entitlement.override_set', email: null, country: null, timezone: null, detail: {key: 'max_upload_mb', from: null, to: 25, by: ADMIN, reason: 'asked'}},
      {id: 1, at: new Date().toISOString(), type: 'plan.changed', email: null, country: null, timezone: null, detail: {plan_id: 'free', changed: {credits_per_day: [400, 500]}, by: ADMIN, reason: 'raise'}}]});
    if (path === '/admin/plans' && method === 'GET') {
      if (ctl.plansDelayMs) await new Promise(r => setTimeout(r, ctl.plansDelayMs));
      if (ctl.plans === 'error') return json(500, {detail: 'The plans table is busy.'});
      return json(200, ctl.plans === 'empty' ? [] : plans);
    }
    const planPath = path.match(/^\/admin\/plans\/([^/]+)$/);
    if (planPath && method === 'PUT') {
      if (ctl.saveDelayMs) await new Promise(r => setTimeout(r, ctl.saveDelayMs));
      if (ctl.save === 'key-422') return json(422, {detail: 'max_upload_mb must be a whole number from 1 to 10240', key: 'max_upload_mb', errors: {max_upload_mb: 'max_upload_mb must be a whole number from 1 to 10240'}});
      if (ctl.save === 'reason-422') return json(422, {detail: 'a reason of 1 to 500 characters is required', key: 'reason'});
      if (ctl.save === 'fail' || (ctl.save === 'fail-once' && saveFailures++ === 0)) return json(500, {detail: 'Internal server error'});
      const plan = plans.find(p => p.id === planPath[1])!;
      Object.assign(plan.values, body.values);
      return json(200, plan);
    }
    const w = path.match(/^\/admin\/workspaces\/([^/]+)\/(entitlements|plan|overrides\/([^/]+))$/);
    if (w) {
      if (w[1] !== 'u-mem' || ctl.entitlements === 'not-found') return json(404, {detail: 'Workspace not found.'});
      if (method === 'GET') {
        if (ctl.entitlements === 'error-once' && entitlementErrors++ === 0) return json(500, {detail: 'The entitlements are busy.'});
        return json(200, view());
      }
      if (ctl.saveDelayMs) await new Promise(r => setTimeout(r, ctl.saveDelayMs));
      if (ctl.save === 'key-422' && w[3]) return json(422, {detail: `${w[3]} must be a whole number from 1 to 10240`, key: w[3]});
      if (ctl.save === 'reason-422') return json(422, {detail: 'a reason of 1 to 500 characters is required', key: 'reason'});
      if (w[2] === 'plan') { ws.plan = body.plan_id; return json(200, view()); }
      if (method === 'PUT') { ws.overrides[w[3]] = {value: body.value, reason: body.reason, set_by: ADMIN, set_at: new Date().toISOString()}; return json(200, view()); }
      if (method === 'DELETE') {
        if (!ws.overrides[w[3]]) return json(404, {detail: 'This workspace has no override for that setting.'});
        delete ws.overrides[w[3]]; return json(200, view());
      }
    }
    if (path === '/admin/ledger') {
      if (ctl.ledger === 'error-once' && ledgerErrors++ === 0) return json(500, {detail: 'The ledger is busy.'});
      const feature = url.searchParams.get('feature');
      const rows = ctl.ledger === 'empty' || feature === 'diagram' ? [] : [
        {day, feature: 'question', entries: 2, credits: 150, input_tokens: 3000, output_tokens: 400, estimated_micro_usd: 5500},
        {day, feature: 'embedding', entries: 1, credits: 10, input_tokens: 5000, output_tokens: 0, estimated_micro_usd: 200},
        {day: '2026-11-01', feature: 'question', entries: 1, credits: 70, input_tokens: 900, output_tokens: 90, estimated_micro_usd: 900}].filter(r => !feature || r.feature === feature);
      return json(200, {rows, today: {credits: rows.filter(r => r.day === day).reduce((a, r) => a + r.credits, 0), estimated_micro_usd: 5700}, month: {credits: 230, estimated_micro_usd: 6600}});
    }
    return json(404, {detail: 'Not Found'});
  });
  return {log, ctl, plans, ws, count};
}

const plan = (page: Page, name: string) => page.getByRole('region', {name: `Plan ${name}`});
const dialog = (page: Page) => page.getByRole('dialog');

test.describe('Plans screen', () => {
  test('lists every plan with its values, marks a hidden one and reads "No limit"', async ({page}) => {
    await adminApi(page);
    await signedIn(page);
    await page.goto('admin/#this/plans');
    await expect(page.getByRole('heading', {name: 'Plans', exact: true})).toBeVisible();
    const free = plan(page, 'Free');
    await expect(free).toContainText('Credits per 5 hours');
    await expect(free.locator('dt', {hasText: 'Credits per 5 hours'}).locator('+ dd')).toHaveText('400');
    await expect(free.locator('dt', {hasText: 'Largest file'}).locator('+ dd')).toHaveText('10 MB');
    await expect(free.locator('dt', {hasText: 'Uploads per day'}).locator('+ dd')).toHaveText('Default');   // Free stores no per-day upload value
    await expect(plan(page, 'Internal')).toContainText('hidden');
    await expect(plan(page, 'Internal').locator('dt', {hasText: 'Documents held'}).locator('+ dd')).toHaveText('No limit');
    await expect(plan(page, 'Plus')).toContainText('3500');
  });

  test('loading, then an empty list', async ({page}) => {
    await adminApi(page, {plans: 'empty', plansDelayMs: 600});
    await signedIn(page);
    await page.goto('admin/#this/plans');
    await expect(page.getByRole('status').filter({hasText: 'Loading'})).toBeVisible();
    await expect(page.getByText('No plans are set up on this server yet.')).toBeVisible();
  });

  test('an error shows with Try again, and trying again shows the plans', async ({page}) => {
    const api = await adminApi(page, {plans: 'error'});
    await signedIn(page);
    await page.goto('admin/#this/plans');
    await expect(page.getByRole('main').getByRole('alert')).toContainText('The plans table is busy.');
    api.ctl.plans = 'ok';
    await page.getByRole('button', {name: 'Try again'}).click();
    await expect(plan(page, 'Free')).toBeVisible();
    await expect(page.getByRole('main').getByRole('alert')).toHaveCount(0);
  });

  test('an edit asks for a reason in a dialog, sends only what changed, once, and shows the saved plan', async ({page}) => {
    const api = await adminApi(page, {saveDelayMs: 500});
    await signedIn(page);
    await page.goto('admin/#this/plans');
    const free = plan(page, 'Free');
    await free.getByRole('button', {name: 'Edit Free'}).click();
    await expect(free.getByRole('button', {name: 'Review changes'})).toBeDisabled();      // nothing changed yet
    await free.getByLabel('Credits per 5 hours').fill('500');
    await free.getByRole('button', {name: 'Review 1 change'}).click();
    await expect(dialog(page)).toContainText('Credits per 5 hours: 400 → 500');
    const confirm = dialog(page).getByRole('button', {name: 'Confirm and save'});
    await expect(confirm).toBeDisabled();                                                 // a reason is required
    await dialog(page).getByLabel(/Reason/).fill('  raise for the beta  ');
    expect(api.count('PUT', '/admin/plans/free')).toBe(0);                                // nothing is sent before the confirmation
    await confirm.dblclick();                                                             // a double click
    await expect(dialog(page).getByRole('button', {name: 'Saving…'})).toBeDisabled();
    await expect(page.getByRole('status').filter({hasText: 'Saved. Free applies from the next request.'})).toBeVisible();
    await expect(dialog(page)).toHaveCount(0);
    expect(api.log.filter(r => r.method === 'PUT' && r.path === '/admin/plans/free').map(r => r.body)).toEqual([{values: {credits_per_day: 500}, reason: 'raise for the beta'}]);
    await expect(free.locator('dt', {hasText: 'Credits per 5 hours'}).locator('+ dd')).toHaveText('500');
  });

  test('cancelling the dialog sends nothing and keeps the draft', async ({page}) => {
    const api = await adminApi(page);
    await signedIn(page);
    await page.goto('admin/#this/plans');
    const free = plan(page, 'Free');
    await free.getByRole('button', {name: 'Edit Free'}).click();
    await free.getByLabel('Largest file').fill('20');
    await free.getByRole('button', {name: 'Review 1 change'}).click();
    await dialog(page).getByRole('button', {name: 'Cancel'}).click();
    await expect(dialog(page)).toHaveCount(0);
    await expect(free.getByLabel('Largest file')).toHaveValue('20');
    await free.getByRole('button', {name: 'Cancel'}).click();                              // leaving the editor
    await expect(free.locator('dt', {hasText: 'Largest file'}).locator('+ dd')).toHaveText('10 MB');
    expect(api.count('PUT', '/admin/plans/free')).toBe(0);
  });

  test('a value that is not a number is refused on the spot and never sent', async ({page}) => {
    const api = await adminApi(page);
    await signedIn(page);
    await page.goto('admin/#this/plans');
    const free = plan(page, 'Free');
    await free.getByRole('button', {name: 'Edit Free'}).click();
    await free.getByLabel('Largest file').fill('ten');
    await expect(free.getByRole('alert')).toHaveText('Enter a whole number, 0 or more.');
    await expect(free.getByRole('button', {name: 'Review changes'})).toBeDisabled();
    expect(api.count('PUT', '/admin/plans/free')).toBe(0);
  });

  test('a 422 for a value shows its message next to that field, and the edit can continue', async ({page}) => {
    const api = await adminApi(page, {save: 'key-422'});
    await signedIn(page);
    await page.goto('admin/#this/plans');
    const free = plan(page, 'Free');
    await free.getByRole('button', {name: 'Edit Free'}).click();
    await free.getByLabel('Largest file').fill('0');
    await free.getByRole('button', {name: 'Review 1 change'}).click();
    await dialog(page).getByLabel(/Reason/).fill('try');
    await dialog(page).getByRole('button', {name: 'Confirm and save'}).click();
    await expect(dialog(page)).toHaveCount(0);
    await expect(free.getByRole('alert')).toHaveText('max_upload_mb must be a whole number from 1 to 10240');
    await expect(free.getByLabel('Largest file')).toHaveAttribute('aria-invalid', 'true');
    api.ctl.save = 'ok';
    await free.getByLabel('Largest file').fill('12');                                    // typing clears the refusal
    await expect(free.getByRole('alert')).toHaveCount(0);
    await free.getByRole('button', {name: 'Review 1 change'}).click();
    await dialog(page).getByRole('button', {name: 'Confirm and save'}).click();
    await expect(free.locator('dt', {hasText: 'Largest file'}).locator('+ dd')).toHaveText('12 MB');
  });

  test('a 422 for the reason keeps the dialog open and says so there', async ({page}) => {
    await adminApi(page, {save: 'reason-422'});
    await signedIn(page);
    await page.goto('admin/#this/plans');
    const free = plan(page, 'Free');
    await free.getByRole('button', {name: 'Edit Free'}).click();
    await free.getByLabel('Credits per 5 hours').fill('450');
    await free.getByRole('button', {name: 'Review 1 change'}).click();
    await dialog(page).getByLabel(/Reason/).fill('x');
    await dialog(page).getByRole('button', {name: 'Confirm and save'}).click();
    await expect(dialog(page).getByRole('alert')).toHaveText('a reason of 1 to 500 characters is required');
    await expect(dialog(page).getByRole('button', {name: 'Confirm and save'})).toBeEnabled();
  });

  test('a server error keeps the dialog with Try again, and trying again saves', async ({page}) => {
    const api = await adminApi(page, {save: 'fail-once'});
    await signedIn(page);
    await page.goto('admin/#this/plans');
    const free = plan(page, 'Free');
    await free.getByRole('button', {name: 'Edit Free'}).click();
    await free.getByLabel('Credits per 5 hours').fill('450');
    await free.getByRole('button', {name: 'Review 1 change'}).click();
    await dialog(page).getByLabel(/Reason/).fill('beta');
    await dialog(page).getByRole('button', {name: 'Confirm and save'}).click();
    await expect(dialog(page).getByRole('alert')).toHaveText('Internal server error');
    await dialog(page).getByRole('button', {name: 'Try again'}).click();
    await expect(page.getByRole('status').filter({hasText: 'Saved. Free applies'})).toBeVisible();
    expect(api.count('PUT', '/admin/plans/free')).toBe(2);                                // one failed try, one that worked: never two at once
  });

  test('Escape closes the dialog without closing anything behind it', async ({page}) => {
    await adminApi(page);
    await signedIn(page);
    await page.goto('admin/#this/plans');
    const free = plan(page, 'Free');
    await free.getByRole('button', {name: 'Edit Free'}).click();
    await free.getByLabel('Credits per 5 hours').fill('450');
    await free.getByRole('button', {name: 'Review 1 change'}).click();
    await page.keyboard.press('Escape');
    await expect(dialog(page)).toHaveCount(0);
    await expect(free.getByLabel('Credits per 5 hours')).toHaveValue('450');
  });
});

test.describe('One workspace: plan and overrides in the user drawer', () => {
  const open = async (page: Page) => {
    await page.goto('admin/#this/users');
    await page.getByRole('button', {name: 'member@example.org'}).click();
    return page.getByRole('complementary', {name: 'Account member@example.org'});
  };

  test('shows the plan and every effective value with where it comes from', async ({page}) => {
    const api = await adminApi(page);
    await signedIn(page);
    const drawer = await open(page);
    const table = drawer.getByRole('table', {name: 'Effective limits'});
    await expect(table.getByRole('row', {name: /Credits per 5 hours/})).toContainText('400');
    await expect(table.getByRole('row', {name: /Credits per 5 hours/})).toContainText('plan');
    await expect(drawer.getByRole('combobox', {name: 'Plan', exact: true})).toHaveValue('free');
    expect(api.log.find(r => r.path === '/admin/workspaces/u-mem/entitlements')).toBeTruthy();
    // Internal is hidden from the picker unless the workspace is on it ...
    await expect(drawer.getByRole('combobox', {name: 'Plan', exact: true}).locator('option')).toHaveText(['Free', 'Plus']);
  });

  test('an admin account can be moved to the hidden Internal plan, which has no limits', async ({page}) => {
    const api = await adminApi(page, {admin: true});
    await signedIn(page);
    const drawer = await open(page);
    const picker = drawer.getByRole('combobox', {name: 'Plan', exact: true});
    await expect(picker.locator('option')).toHaveText(['Free', 'Plus', 'Internal']);
    await picker.selectOption('internal');
    await drawer.getByRole('button', {name: 'Change plan'}).click();
    await dialog(page).getByLabel(/Reason/).fill('the admin account is unrestricted');
    await dialog(page).getByRole('button', {name: 'Confirm and save'}).click();
    await expect(drawer.getByRole('status').filter({hasText: 'Plan changed.'})).toBeVisible();
    expect(api.log.find(r => r.method === 'PUT' && r.path === '/admin/workspaces/u-mem/plan')?.body).toMatchObject({plan_id: 'internal'});
  });

  test('sets an override with a confirmation and a reason, then clears it with one', async ({page}) => {
    const api = await adminApi(page, {saveDelayMs: 300});
    await signedIn(page);
    const drawer = await open(page);
    await drawer.getByRole('button', {name: 'Set override for Largest file'}).click();
    await drawer.getByRole('form', {name: 'Override Largest file'}).getByRole('textbox').fill('25');
    await drawer.getByRole('button', {name: 'Review override'}).click();
    await expect(dialog(page)).toContainText('Largest file: 10 MB → 25 MB');
    await dialog(page).getByLabel(/Reason/).fill('asked by support');
    await dialog(page).getByRole('button', {name: 'Confirm and save'}).dblclick();
    await expect(drawer.getByRole('status').filter({hasText: 'Saved.'})).toBeVisible();
    expect(api.log.filter(r => r.method === 'PUT' && r.path === '/admin/workspaces/u-mem/overrides/max_upload_mb').map(r => r.body)).toEqual([{value: 25, reason: 'asked by support'}]);
    const row = drawer.getByRole('table', {name: 'Effective limits'}).getByRole('row', {name: /Largest file/});
    await expect(row).toContainText('25 MB');
    await expect(row).toContainText('override');
    await expect(row.getByText('override', {exact: true})).toHaveAttribute('title', /asked by support — citelyapp\.tech@gmail\.com/);
    // Clear it.
    await drawer.getByRole('button', {name: 'Clear override for Largest file'}).click();
    await expect(dialog(page)).toContainText('remove the override');
    await dialog(page).getByLabel(/Reason/).fill('back to plan');
    await dialog(page).getByRole('button', {name: 'Confirm and save'}).click();
    await expect(row).toContainText('10 MB');
    await expect(row.getByText('override', {exact: true})).toHaveCount(0);
    expect(api.log.filter(r => r.method === 'DELETE').map(r => r.query)).toEqual(['?reason=back%20to%20plan']);
  });

  test('a refused override value shows its message by the field; a bad number is refused before it is sent', async ({page}) => {
    const api = await adminApi(page, {save: 'key-422'});
    await signedIn(page);
    const drawer = await open(page);
    await drawer.getByRole('button', {name: 'Set override for Largest file'}).click();
    const form = drawer.getByRole('form', {name: 'Override Largest file'});
    await form.getByRole('textbox').fill('abc');
    await expect(form.getByRole('alert')).toHaveText('Enter a whole number, 0 or more.');
    await expect(drawer.getByRole('button', {name: 'Review override'})).toBeDisabled();
    await form.getByRole('textbox').fill('0');
    await drawer.getByRole('button', {name: 'Review override'}).click();
    await dialog(page).getByLabel(/Reason/).fill('test');
    await dialog(page).getByRole('button', {name: 'Confirm and save'}).click();
    await expect(form.getByRole('alert')).toHaveText('max_upload_mb must be a whole number from 1 to 10240');
    expect(api.count('PUT', '/admin/workspaces/u-mem/overrides/max_upload_mb')).toBe(1);
  });

  test('changes the plan with a confirmation and a reason', async ({page}) => {
    const api = await adminApi(page, {saveDelayMs: 300});
    await signedIn(page);
    const drawer = await open(page);
    await expect(drawer.getByRole('button', {name: 'Change plan'})).toBeDisabled();       // nothing chosen
    await drawer.getByRole('combobox', {name: 'Plan', exact: true}).selectOption('plus');
    await drawer.getByRole('button', {name: 'Change plan'}).click();
    await expect(dialog(page)).toContainText('Free → Plus');
    await dialog(page).getByLabel(/Reason/).fill('upgraded by hand');
    await dialog(page).getByRole('button', {name: 'Confirm and save'}).dblclick();
    await expect(drawer.getByRole('status').filter({hasText: 'Plan changed.'})).toBeVisible();
    expect(api.log.filter(r => r.method === 'PUT' && r.path === '/admin/workspaces/u-mem/plan').map(r => r.body)).toEqual([{plan_id: 'plus', reason: 'upgraded by hand'}]);
    await expect(drawer.getByRole('table', {name: 'Effective limits'}).getByRole('row', {name: /Credits per 5 hours/})).toContainText('1000');
  });

  test('a load error shows with Try again', async ({page}) => {
    await adminApi(page, {entitlements: 'error-once'});
    await signedIn(page);
    const drawer = await open(page);
    await expect(drawer.getByRole('alert')).toContainText('The entitlements are busy.');
    await drawer.getByRole('button', {name: 'Try again'}).click();
    await expect(drawer.getByRole('table', {name: 'Effective limits'})).toBeVisible();
  });

  test('a workspace the server does not know shows its message', async ({page}) => {
    await adminApi(page, {entitlements: 'not-found'});
    await signedIn(page);
    const drawer = await open(page);
    await expect(drawer.getByRole('alert')).toContainText('Workspace not found.');
  });
});

test.describe('Ledger viewer', () => {
  test('shows today and this month, the rows, and the filters that were sent', async ({page}) => {
    const api = await adminApi(page);
    await signedIn(page);
    await page.goto('admin/#this/ledger');
    await expect(page.getByRole('heading', {name: 'Ledger', exact: true})).toBeVisible();
    await expect(page.locator('.adm-tile').filter({hasText: 'Today'})).toContainText('160');
    await expect(page.locator('.adm-tile').filter({hasText: 'Today'})).toContainText('est. $0.0057');
    await expect(page.locator('.adm-tile').filter({hasText: 'This month'})).toContainText('230');
    const rows = page.getByRole('table').getByRole('row');
    await expect(rows).toHaveCount(4);                                                    // the header and three rows
    await expect(rows.nth(1)).toContainText('Questions');
    await expect(rows.nth(1)).toContainText('3,000');
    await expect(rows.nth(1)).toContainText('$0.0055');
    await page.getByLabel('Workspace id').fill('u-mem');
    await page.getByLabel('Feature').selectOption('embedding');
    await page.getByLabel('Day').fill('2026-11-01');
    await page.getByRole('button', {name: 'Show', exact: true}).click();
    await expect.poll(() => api.log.filter(r => r.path === '/admin/ledger').pop()!.query).toBe('?workspace_id=u-mem&feature=embedding&day=2026-11-01');
    await expect(page.locator('.adm-fine')).toContainText('Only settled spend is counted');
    expect(JSON.stringify(api.log)).not.toMatch(/filename|document_text/);
  });

  test('an empty answer says nothing was spent but still shows the totals', async ({page}) => {
    await adminApi(page, {ledger: 'empty'});
    await signedIn(page);
    await page.goto('admin/#this/ledger');
    await expect(page.getByText('Nothing was spent for these filters.')).toBeVisible();
    await expect(page.locator('.adm-tile').filter({hasText: 'Today'})).toBeVisible();
  });

  test('an error shows with Try again', async ({page}) => {
    await adminApi(page, {ledger: 'error-once'});
    await signedIn(page);
    await page.goto('admin/#this/ledger');
    await expect(page.getByRole('main').getByRole('alert')).toContainText('The ledger is busy.');
    await page.getByRole('button', {name: 'Try again'}).click();
    await expect(page.getByRole('table')).toBeVisible();
  });

  test('the drawer opens the same viewer for that workspace only', async ({page}) => {
    const api = await adminApi(page);
    await signedIn(page);
    await page.goto('admin/#this/users');
    await page.getByRole('button', {name: 'member@example.org'}).click();
    const drawer = page.getByRole('complementary', {name: 'Account member@example.org'});
    expect(api.count('GET', '/admin/ledger')).toBe(0);                                    // not asked until opened
    await drawer.getByRole('button', {name: 'Show spend'}).click();
    await expect(drawer.locator('.adm-ledger').getByRole('table')).toBeVisible();
    await expect(drawer.getByLabel('Workspace id')).toHaveCount(0);
    expect(api.log.find(r => r.path === '/admin/ledger')!.query).toBe('?workspace_id=u-mem');
  });
});

test('the activity feed names the plan and allowance events', async ({page}) => {
  await adminApi(page);
  await signedIn(page);
  await page.goto('admin/#this/activity');
  const feed = page.locator('.adm-feed');
  for (const label of ['Plan changed', 'Limit override set', 'Limit override cleared', 'Allowance adjusted']) await expect(feed).toContainText(label);
  await expect(feed).toContainText('changed: {"credits_per_day":[400,500]}');             // never "[object Object]"
  await expect(feed).not.toContainText('[object Object]');
  await page.getByRole('button', {name: 'Plans and limits'}).click();
  await expect(page.getByRole('button', {name: 'Plans and limits'})).toHaveAttribute('aria-pressed', 'true');
});
