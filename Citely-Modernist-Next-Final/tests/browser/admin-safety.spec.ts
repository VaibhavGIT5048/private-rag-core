import {test, expect, Page} from '@playwright/test';

/** Story 3.3: the admin console's Safety screen (budget, kill switches, key rotation dates), the Overview banner and the Audit filter in
 *  Activity, against a stateful mock of the /admin API. Every screen state: loading, empty, error with retry, in flight (that form only),
 *  saved, refused (at the field) and failed (retry with the same operation id). */

const ADMIN = 'citelyapp.tech@gmail.com';
const token = () => 'e30.' + Buffer.from(JSON.stringify({exp: 9999999999})).toString('base64') + '.t';
const signedIn = (page: Page) => page.addInitScript(t => { sessionStorage.setItem('citely.admin.this.token', t); localStorage.setItem('citely.admin.this.email', 'citelyapp.tech@gmail.com'); }, token());

type Budget = {configured: boolean; state: 'open' | 'warning' | 'paused_free'; since: string | null; warning_percent: number; pause_percent: number; day_percent: number; month_percent: number};
type Control = {
  safety: 'ok' | 'error' | 'error-once' | 'slow';
  budget: Partial<Budget>;
  startSwitches: any[];
  switchPut: 'ok' | 'slow' | 'fail-once' | 'fail' | 'reason-422';
  keyPut: 'ok' | 'slow' | 'fail-once' | 'date-422';
  alertTest: 'ok' | 'refused' | 'failed';
  notices: 'ok' | 'absent';
};
const hoursAgo = (h: number) => new Date(Date.now() - h * 3600_000).toISOString();

async function adminApi(page: Page, init: Partial<Control> = {}) {
  const ctl: Control = {safety: 'ok', budget: {}, startSwitches: [], switchPut: 'ok', keyPut: 'ok', alertTest: 'ok', notices: 'ok', ...init};
  const budget = (): Budget => ({configured: true, state: 'open', since: null, warning_percent: 80, pause_percent: 95, day_percent: 12.5, month_percent: 4, ...ctl.budget});
  const switches: any[] = [...ctl.startSwitches];
  const keys = [
    {name: 'azure_openai', label: 'Azure OpenAI key', rotated_on: '2026-11-01', age_days: 21, overdue: false},
    {name: 'cloudflare', label: 'Cloudflare key', rotated_on: null, age_days: null, overdue: true},
    {name: 'email', label: 'Email service key', rotated_on: '2026-06-01', age_days: 174, overdue: true},
  ];
  const known = {plans: [{id: 'free', label: 'Free'}, {id: 'plus', label: 'Plus'}], features: [{id: 'ocr_image', label: 'OCR'}, {id: 'question', label: 'Questions'}]};
  const people: Record<string, string> = {'member@example.org': 'u-mem'};
  const log: {method: string; path: string; query: string; body?: any}[] = [];
  const puts = (path: string) => log.filter(r => r.method === 'PUT' && r.path === path);
  let safetyErrors = 0, switchFailures = 0, keyFailures = 0, testReads = 0;
  const view = () => ({budget: budget(), switches: [...switches], keys: keys.map(k => ({...k})), ...known});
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
    if (path === '/admin/uptime') return json(200, {configured: false});
    if (path === '/admin/events') {
      const audit = url.searchParams.get('group') === 'audit';
      const rows = [
        {id: 3, at: new Date().toISOString(), type: 'switch.changed', email: null, country: null, timezone: null, detail: {scope: 'all_free', state: 'on', by: ADMIN, reason: 'spend spike'}},
        {id: 2, at: new Date().toISOString(), type: 'key.rotated', email: null, country: null, timezone: null, detail: {name: 'azure_openai', rotated_on: '2026-11-01', actor: ADMIN, reason: 'quarterly'}},
        {id: 1, at: new Date().toISOString(), type: 'auth.login', email: 'member@example.org', country: null, timezone: null, detail: null}];
      return json(200, {items: audit ? rows.slice(0, 2) : rows});
    }
    if (path === '/admin/notifications/test-alert' && method === 'POST') {
      if (ctl.alertTest === 'refused') return json(502, {detail: 'Refused by the email service: RuntimeError: DomainNotLinked'});
      return json(202, {test_id: 'al1', state: 'accepted', recipient: 'c••••@gmail.com'});
    }
    if (path === '/admin/notifications') {
      if (ctl.notices === 'absent') return json(404, {detail: 'Not Found'});
      const data: any = {recipient: 'c••••@gmail.com', sender: 'hello@citelyapp.tech', recent: [], days: 7, failed: 0, last_failed: null, last_sent: null};
      if (url.searchParams.get('test_id')) {
        data.test = ++testReads < 2 ? null : {id: 40, at: new Date().toISOString(), type: 'admin.notified', email: null, detail: ctl.alertTest === 'failed'
          ? {kind: 'test', outcome: 'failed', reason: 'RuntimeError: status Failed: EmailDroppedAllRecipientsSuppressed', test_id: 'al1'} : {kind: 'test', outcome: 'sent', test_id: 'al1'}};
      }
      return json(200, data);
    }
    if (path === '/admin/safety' && method === 'GET') {
      if (ctl.safety === 'slow') await new Promise(r => setTimeout(r, 700));
      if (ctl.safety === 'error' || (ctl.safety === 'error-once' && safetyErrors++ === 0)) return json(500, {detail: 'The safety numbers are busy.'});
      return json(200, view());
    }
    if (path === '/admin/safety/switch' && method === 'PUT') {
      if (ctl.switchPut === 'slow') await new Promise(r => setTimeout(r, 600));
      if (ctl.switchPut === 'fail' || (ctl.switchPut === 'fail-once' && switchFailures++ === 0)) return json(500, {detail: 'Internal server error'});
      if (ctl.switchPut === 'reason-422') return json(422, {detail: 'a reason of 3 to 300 characters is required', key: 'reason', errors: {reason: 'a reason of 3 to 300 characters is required'}});
      let scopeId = body.scope_id ?? '', label = 'Free';
      if (body.scope_kind === 'plan') { const p = known.plans.find(x => x.id === scopeId); if (!p) return json(404, {detail: 'No such plan.'}); label = p.label; }
      if (body.scope_kind === 'feature') { const f = known.features.find(x => x.id === scopeId); if (!f) return json(404, {detail: 'No such feature.'}); label = f.label; }
      if (body.scope_kind === 'user') { if (!people[body.email]) return json(404, {detail: 'No account with that email address.'}); scopeId = people[body.email]; label = body.email; }
      const at = switches.findIndex(s => s.scope_kind === body.scope_kind && s.scope_id === scopeId);
      if (body.on && at < 0) switches.push({scope_kind: body.scope_kind, scope_id: scopeId, label, reason: body.reason, changed_by: ADMIN, changed_at: new Date().toISOString()});
      if (!body.on && at >= 0) switches.splice(at, 1);
      return json(200, view());
    }
    if (path === '/admin/safety/key' && method === 'PUT') {
      if (ctl.keyPut === 'slow') await new Promise(r => setTimeout(r, 600));
      if (ctl.keyPut === 'fail-once' && keyFailures++ === 0) return json(500, {detail: 'Internal server error'});
      if (ctl.keyPut === 'date-422') return json(422, {detail: 'The date cannot be in the future.', key: 'rotated_on', errors: {rotated_on: 'The date cannot be in the future.'}});
      const key = keys.find(k => k.name === body.name);
      if (!key) return json(404, {detail: 'No such key.'});
      key.rotated_on = body.rotated_on; key.age_days = 0; key.overdue = false;
      return json(200, view());
    }
    return json(404, {detail: 'Not Found'});
  });
  return {log, ctl, switches, keys, puts, count: (method: string, path: string) => log.filter(r => r.method === method && r.path === path).length};
}

const SWITCH = {scope_kind: 'all_free', scope_id: '', label: 'Free', reason: 'spend spike', changed_by: ADMIN, changed_at: hoursAgo(3)};
const block = (page: Page, name: string) => page.getByRole('region', {name});
const dialog = (page: Page) => page.getByRole('dialog');
const open = async (page: Page, api: Partial<Control> = {}) => { const mock = await adminApi(page, api); await signedIn(page); await page.goto('admin/#this/safety'); return mock; };
const addForm = (page: Page) => page.getByRole('form', {name: 'Add a switch'});
const keyForm = (page: Page) => page.getByRole('form', {name: 'Record a key rotation'});

test.describe('Safety section', () => {
  test('is in the section list after Plans, and has its three blocks', async ({page}) => {
    await open(page);
    await expect(page.getByRole('heading', {name: 'Safety', exact: true})).toBeVisible();
    const names = await page.getByRole('navigation', {name: 'Sections'}).getByRole('button').allInnerTexts();
    const at = (n: string) => names.findIndex(t => t.endsWith(n));
    expect(at('Safety')).toBe(at('Plans') + 1);
    await expect(page.getByRole('navigation', {name: 'Sections'}).getByRole('button', {name: /Safety/})).toHaveAttribute('aria-current', 'page');
    for (const name of ['Budget', 'Kill switches', 'Keys']) await expect(block(page, name)).toBeVisible();
  });

  test('loading shows a status, an error shows with Try again, and trying again shows the screen', async ({page}) => {
    const api = await adminApi(page, {safety: 'slow'});
    await signedIn(page);
    await page.goto('admin/#this/safety');
    await expect(page.getByRole('status').filter({hasText: 'Loading'}).first()).toBeVisible();   // the page can show more than one Loading status while it waits
    await expect(block(page, 'Budget')).toBeVisible();
    api.ctl.safety = 'error';
    await page.reload();
    await expect(page.getByRole('main').getByRole('alert')).toContainText('The safety numbers are busy.');
    api.ctl.safety = 'ok';
    await page.getByRole('button', {name: 'Try again'}).click();
    await expect(block(page, 'Budget')).toBeVisible();
    await expect(page.getByRole('main').getByRole('alert')).toHaveCount(0);
  });
});

test.describe('Budget', () => {
  test('open: a pill, a plain sentence, and two meters with the warning and pause marks', async ({page}) => {
    await open(page);
    const budget = block(page, 'Budget');
    await expect(budget.getByText('Open', {exact: true})).toBeVisible();
    await expect(budget).toContainText('Free usage is running normally');
    const today = budget.getByRole('meter', {name: /^Today/});
    await expect(today).toHaveAttribute('aria-valuenow', '12.5');
    await expect(today).toHaveAttribute('aria-valuetext', '12.5% of the daily cap');
    await expect(budget.getByRole('meter', {name: /^This month/})).toHaveAttribute('aria-valuenow', '4');
    await expect(budget).toContainText('Warning at 80%');
    await expect(budget).toContainText('free usage pauses at 95%');
  });

  test('warning, and paused: the pill and the sentence say what people experience, and since when', async ({page}) => {
    const api = await open(page, {budget: {state: 'warning', since: hoursAgo(2), day_percent: 84}});
    const budget = block(page, 'Budget');
    await expect(budget.getByText('Warning', {exact: true})).toBeVisible();
    await expect(budget).toContainText('Everything still works for everyone');
    await expect(budget).toContainText('Since');
    api.ctl.budget = {state: 'paused_free', since: hoursAgo(1), day_percent: 97};
    await page.reload();
    await expect(budget.getByText('Free usage paused', {exact: true})).toBeVisible();
    await expect(budget).toContainText('free answers are paused to protect the budget');
    await expect(budget.getByRole('meter', {name: /^Today/})).toHaveAttribute('aria-valuenow', '97');
  });

  test('a meter past its cap fills the bar and keeps the real number in text', async ({page}) => {
    await open(page, {budget: {state: 'paused_free', month_percent: 130}});
    const meter = block(page, 'Budget').getByRole('meter', {name: /^This month/});
    await expect(meter).toHaveAttribute('aria-valuetext', '130% of the monthly cap');
    const width = await meter.locator('i').first().evaluate(el => (el as HTMLElement).style.width);
    expect(width).toBe('100%');
  });

  test('no budget configured says so, shows no meters, and nothing can be changed here', async ({page}) => {
    await open(page, {budget: {configured: false}});
    const budget = block(page, 'Budget');
    await expect(budget).toContainText('No budget is configured and nothing is paused');
    await expect(budget.getByRole('meter')).toHaveCount(0);
    await expect(budget.getByRole('button')).toHaveCount(0);
  });

  test('the state is read-only: the screen says the cap is changed in settings', async ({page}) => {
    await open(page);
    const budget = block(page, 'Budget');
    await expect(budget).toContainText('The cap is changed in the server settings');
    await expect(budget.getByRole('button')).toHaveCount(0);
    await expect(budget.getByRole('textbox')).toHaveCount(0);
  });
});

test.describe('Kill switches', () => {
  test('lists the switches that are on with scope, reason, who and when, and says when none are', async ({page}) => {
    await open(page, {startSwitches: [SWITCH,
      {scope_kind: 'plan', scope_id: 'plus', label: 'Plus', reason: 'abuse', changed_by: ADMIN, changed_at: hoursAgo(5)},
      {scope_kind: 'feature', scope_id: 'ocr_image', label: 'OCR', reason: 'bill', changed_by: ADMIN, changed_at: hoursAgo(6)},
      {scope_kind: 'user', scope_id: 'u-mem', label: 'member@example.org', reason: 'scraping', changed_by: ADMIN, changed_at: hoursAgo(7)}]});
    const list = block(page, 'Kill switches').getByRole('list', {name: 'Switches that are on'});
    await expect(list.getByRole('listitem')).toHaveCount(4);
    const first = list.getByRole('listitem').first();
    await expect(first).toContainText('All free usage');
    await expect(first).toContainText('spend spike');
    await expect(first).toContainText(ADMIN);
    for (const text of ['Plan: Plus', 'Feature: OCR', 'Person: member@example.org']) await expect(list).toContainText(text);
  });

  test('empty: "No switches are on."', async ({page}) => {
    await open(page);
    await expect(block(page, 'Kill switches')).toContainText('No switches are on.');
  });

  test('"All free usage": a confirmation says what stops, sends once with an operation id, and the switch appears from the server answer', async ({page}) => {
    const api = await open(page, {switchPut: 'slow'});
    const form = addForm(page);
    await form.getByLabel('What to switch off').selectOption('all_free');
    await expect(form.getByLabel('Plan')).toHaveCount(0);                                   // no second control for this scope
    await form.getByLabel('Reason').fill('  spend spike  ');
    await form.getByRole('button', {name: 'Switch off'}).click();
    await expect(dialog(page)).toContainText('Everyone on the Free plan is refused anything that costs money');
    await expect(dialog(page)).toContainText('spend spike');
    expect(api.puts('/admin/safety/switch')).toHaveLength(0);                               // nothing is sent before the confirmation
    await dialog(page).getByRole('button', {name: 'Switch off'}).dblclick();                // a double click
    await expect(dialog(page).getByRole('button', {name: 'Saving…'})).toBeDisabled();
    await expect(page.getByRole('status').filter({hasText: 'Switched off: All free usage.'})).toBeVisible();
    await expect(dialog(page)).toHaveCount(0);
    const sent = api.puts('/admin/safety/switch');
    expect(sent).toHaveLength(1);
    expect(sent[0].body).toMatchObject({scope_kind: 'all_free', on: true, reason: 'spend spike'});
    expect(sent[0].body.operation_id).toMatch(/^[0-9a-f-]{36}$/);
    expect(sent[0].body.scope_id).toBeUndefined();
    await expect(block(page, 'Kill switches').getByRole('list', {name: 'Switches that are on'})).toContainText('All free usage');
    await expect(form.getByLabel('Reason')).toHaveValue('');                                // the form is ready for the next one
  });

  test('a plan, a feature and one person each send the field their scope needs', async ({page}) => {
    const api = await open(page);
    const form = addForm(page);
    await form.getByLabel('What to switch off').selectOption('plan');
    await form.getByLabel('Plan').selectOption('plus');
    await form.getByLabel('Reason').fill('plan abuse');
    await form.getByRole('button', {name: 'Switch off'}).click();
    await expect(dialog(page)).toContainText('Everyone on the Plus plan');
    await dialog(page).getByRole('button', {name: 'Switch off'}).click();
    await expect(block(page, 'Kill switches')).toContainText('Plan: Plus');

    await form.getByLabel('What to switch off').selectOption('feature');
    await form.getByLabel('Feature').selectOption('ocr_image');
    await form.getByLabel('Reason').fill('provider outage');
    await form.getByRole('button', {name: 'Switch off'}).click();
    await expect(dialog(page)).toContainText('OCR stops for everyone');
    await dialog(page).getByRole('button', {name: 'Switch off'}).click();
    await expect(block(page, 'Kill switches')).toContainText('Feature: OCR');

    await form.getByLabel('What to switch off').selectOption('user');
    await form.getByLabel("Person's email").fill(' Member@Example.org ');
    await form.getByLabel('Reason').fill('scraping');
    await form.getByRole('button', {name: 'Switch off'}).click();
    await expect(dialog(page)).toContainText('Blocks their paid calls only; they can still sign in and read their documents. To block the account completely use Users → Suspend.');
    await dialog(page).getByRole('button', {name: 'Switch off'}).click();
    await expect(block(page, 'Kill switches')).toContainText('Person: member@example.org');
    expect(api.puts('/admin/safety/switch').map(r => ({...r.body, operation_id: undefined}))).toEqual([
      {scope_kind: 'plan', scope_id: 'plus', on: true, reason: 'plan abuse'},
      {scope_kind: 'feature', scope_id: 'ocr_image', on: true, reason: 'provider outage'},
      {scope_kind: 'user', email: 'member@example.org', on: true, reason: 'scraping'}]);
    expect(new Set(api.puts('/admin/safety/switch').map(r => r.body.operation_id)).size).toBe(3);   // a new submission, a new id
  });

  test('the same state again changes nothing: the list keeps one switch', async ({page}) => {
    await open(page, {startSwitches: [SWITCH]});
    const form = addForm(page);
    await form.getByLabel('Reason').fill('again');
    await form.getByRole('button', {name: 'Switch off'}).click();
    await dialog(page).getByRole('button', {name: 'Switch off'}).click();
    await expect(page.getByRole('status').filter({hasText: 'Switched off'})).toBeVisible();
    await expect(block(page, 'Kill switches').getByRole('list', {name: 'Switches that are on'}).getByRole('listitem')).toHaveCount(1);
  });

  test('cancelling the confirmation sends nothing and keeps what was typed', async ({page}) => {
    const api = await open(page);
    const form = addForm(page);
    await form.getByLabel('Reason').fill('think again');
    await form.getByRole('button', {name: 'Switch off'}).click();
    await dialog(page).getByRole('button', {name: 'Cancel'}).click();
    await expect(dialog(page)).toHaveCount(0);
    await expect(form.getByLabel('Reason')).toHaveValue('think again');
    expect(api.puts('/admin/safety/switch')).toHaveLength(0);
  });

  test('the form refuses a missing target and a short reason before anything is sent', async ({page}) => {
    const api = await open(page);
    const form = addForm(page);
    await form.getByLabel('What to switch off').selectOption('user');
    await form.getByLabel('Reason').fill('ab');
    await form.getByRole('button', {name: 'Switch off'}).click();
    await expect(form.getByRole('alert').filter({hasText: "Enter the person's email address."})).toBeVisible();
    await expect(form.getByRole('alert').filter({hasText: 'Give a reason of 3 to 300 characters.'})).toBeVisible();
    await expect(form.getByLabel("Person's email")).toHaveAttribute('aria-invalid', 'true');
    await expect(form.getByLabel('Reason')).toHaveAttribute('aria-invalid', 'true');
    await expect(dialog(page)).toHaveCount(0);
    expect(api.puts('/admin/safety/switch')).toHaveLength(0);
  });

  test('an unknown person (404) is shown at the email field, and the form stays as typed', async ({page}) => {
    const api = await open(page);
    const form = addForm(page);
    await form.getByLabel('What to switch off').selectOption('user');
    await form.getByLabel("Person's email").fill('nobody@example.org');
    await form.getByLabel('Reason').fill('check');
    await form.getByRole('button', {name: 'Switch off'}).click();
    await dialog(page).getByRole('button', {name: 'Switch off'}).click();
    await expect(dialog(page)).toHaveCount(0);
    await expect(form.getByRole('alert')).toHaveText('No account with that email address.');
    await expect(form.getByLabel("Person's email")).toHaveAttribute('aria-invalid', 'true');
    await expect(form.getByLabel("Person's email")).toHaveAttribute('aria-describedby', /./);
    await expect(form.getByLabel('Reason')).toHaveValue('check');
    expect(api.puts('/admin/safety/switch')).toHaveLength(1);
    await form.getByLabel("Person's email").fill('member@example.org');                     // typing clears the refusal
    await expect(form.getByRole('alert')).toHaveCount(0);
  });

  test('a refused reason (422) is shown at the reason field', async ({page}) => {
    await open(page, {switchPut: 'reason-422'});
    const form = addForm(page);
    await form.getByLabel('Reason').fill('abc');
    await form.getByRole('button', {name: 'Switch off'}).click();
    await dialog(page).getByRole('button', {name: 'Switch off'}).click();
    await expect(form.getByRole('alert')).toHaveText('a reason of 3 to 300 characters is required');
    await expect(form.getByLabel('Reason')).toHaveAttribute('aria-invalid', 'true');
  });

  test('a server error keeps the dialog with Try again, and the retry carries the same operation id', async ({page}) => {
    const api = await open(page, {switchPut: 'fail-once'});
    const form = addForm(page);
    await form.getByLabel('Reason').fill('spend spike');
    await form.getByRole('button', {name: 'Switch off'}).click();
    await dialog(page).getByRole('button', {name: 'Switch off'}).click();
    await expect(dialog(page).getByRole('alert')).toHaveText('Internal server error');
    await dialog(page).getByRole('button', {name: 'Try again'}).click();
    await expect(page.getByRole('status').filter({hasText: 'Switched off: All free usage.'})).toBeVisible();
    const sent = api.puts('/admin/safety/switch');
    expect(sent).toHaveLength(2);                                                           // one failed try, one that worked
    expect(sent[1].body.operation_id).toBe(sent[0].body.operation_id);
  });

  test('while one form is sending, only that form is disabled', async ({page}) => {
    await open(page, {startSwitches: [SWITCH], switchPut: 'slow', keyPut: 'ok'});
    const form = addForm(page);
    await form.getByLabel('Reason').fill('another');
    await form.getByLabel('What to switch off').selectOption('feature');
    await form.getByLabel('Feature').selectOption('question');
    await form.getByRole('button', {name: 'Switch off'}).click();
    await dialog(page).getByRole('button', {name: 'Switch off'}).click();
    await expect(dialog(page).getByRole('button', {name: 'Saving…'})).toBeDisabled();
    await expect(keyForm(page).getByRole('button', {name: 'Record rotation'})).toBeEnabled();      // the other forms are not held
    await expect(keyForm(page).getByLabel('Key')).toBeEnabled();
    await expect(page.getByRole('status').filter({hasText: 'Switched off: Feature: Questions.'})).toBeVisible();
    await expect(form.getByLabel('Reason')).toBeEnabled();
  });

  test('add form controls are disabled while its request is in flight', async ({page}) => {
    await open(page, {switchPut: 'slow'});
    const form = addForm(page);
    await form.getByLabel('Reason').fill('slow one');
    await form.getByRole('button', {name: 'Switch off'}).click();
    await dialog(page).getByRole('button', {name: 'Switch off'}).click();
    await expect(form.getByLabel('Reason')).toBeDisabled();
    await expect(form.getByLabel('What to switch off')).toBeDisabled();
    await expect(form.getByRole('button', {name: 'Switch off'})).toBeDisabled();
    await expect(page.getByRole('status').filter({hasText: 'Switched off'})).toBeVisible();
  });

  test('"Switch back on" asks for a reason, sends once, and removes the switch', async ({page}) => {
    const api = await open(page, {startSwitches: [SWITCH, {scope_kind: 'feature', scope_id: 'ocr_image', label: 'OCR', reason: 'bill', changed_by: ADMIN, changed_at: hoursAgo(6)}], switchPut: 'slow'});
    const list = block(page, 'Kill switches').getByRole('list', {name: 'Switches that are on'});
    await list.getByRole('button', {name: 'Switch back on: All free usage'}).click();
    await expect(dialog(page)).toContainText('Free usage works again for everyone on the Free plan.');
    const confirm = dialog(page).getByRole('button', {name: 'Switch back on'});
    await expect(confirm).toBeDisabled();                                                   // a reason is required
    await dialog(page).getByLabel(/Reason/).fill('ab');
    await expect(confirm).toBeDisabled();                                                   // 3 characters at least
    await dialog(page).getByLabel(/Reason/).fill('spike is over');
    await confirm.dblclick();
    await expect(page.getByRole('status').filter({hasText: 'Switched back on: All free usage.'})).toBeVisible();
    const sent = api.puts('/admin/safety/switch');
    expect(sent).toHaveLength(1);
    expect(sent[0].body).toMatchObject({scope_kind: 'all_free', on: false, reason: 'spike is over'});
    await expect(list.getByRole('listitem')).toHaveCount(1);
    await expect(list).toContainText('Feature: OCR');
  });

  test('a switch back on that fails shows the error with Try again and reuses the operation id', async ({page}) => {
    const api = await open(page, {startSwitches: [SWITCH], switchPut: 'fail-once'});
    await block(page, 'Kill switches').getByRole('button', {name: /Switch back on/}).click();
    await dialog(page).getByLabel(/Reason/).fill('all clear');
    await dialog(page).getByRole('button', {name: 'Switch back on'}).click();
    await expect(dialog(page).getByRole('alert')).toHaveText('Internal server error');
    await dialog(page).getByRole('button', {name: 'Try again'}).click();
    await expect(block(page, 'Kill switches')).toContainText('No switches are on.');
    const sent = api.puts('/admin/safety/switch');
    expect(sent).toHaveLength(2);
    expect(sent[1].body.operation_id).toBe(sent[0].body.operation_id);
  });
});

test.describe('Keys', () => {
  test('a table of each key with its last rotated date, its age and an Overdue marker', async ({page}) => {
    await open(page);
    const table = block(page, 'Keys').getByRole('table', {name: 'Key rotation dates'});
    const azure = table.getByRole('row', {name: /Azure OpenAI key/});
    await expect(azure).toContainText('1 Nov 2026');
    await expect(azure).toContainText('21 days');
    await expect(azure).not.toContainText('Overdue');
    await expect(table.getByRole('row', {name: /Cloudflare key/})).toContainText('Never recorded');
    await expect(table.getByRole('row', {name: /Cloudflare key/})).toContainText('Overdue');
    await expect(table.getByRole('row', {name: /Email service key/})).toContainText('174 days');
    await expect(table.getByRole('row', {name: /Email service key/}).getByText('Overdue')).toBeVisible();
    await expect(block(page, 'Keys')).toContainText('Citely never sees the key itself');
    await expect(block(page, 'Keys')).toContainText('only records the date');
  });

  test('records a rotation: the row updates from the server answer and is no longer overdue', async ({page}) => {
    const api = await open(page, {keyPut: 'slow'});
    const form = keyForm(page);
    await form.getByLabel('Key').selectOption('cloudflare');
    await form.getByLabel('Date rotated').fill('2026-11-20');
    await form.getByLabel('Reason').fill('quarterly rotation');
    await form.getByRole('button', {name: 'Record rotation'}).dblclick();
    await expect(form.getByRole('button', {name: 'Recording…'})).toBeDisabled();
    await expect(page.getByRole('status').filter({hasText: 'Recorded: Cloudflare key rotated on 20 Nov 2026.'})).toBeVisible();
    const sent = api.puts('/admin/safety/key');
    expect(sent).toHaveLength(1);
    expect(sent[0].body).toMatchObject({name: 'cloudflare', rotated_on: '2026-11-20', reason: 'quarterly rotation'});
    expect(sent[0].body.operation_id).toMatch(/^[0-9a-f-]{36}$/);
    const row = block(page, 'Keys').getByRole('row', {name: /Cloudflare key/});
    await expect(row).toContainText('20 Nov 2026');
    await expect(row).not.toContainText('Overdue');
  });

  test('a date in the future is refused on the spot; the date box cannot pick one', async ({page}) => {
    const api = await open(page);
    const form = keyForm(page);
    const max = await form.getByLabel('Date rotated').getAttribute('max');
    expect(max).toMatch(/^\d{4}-\d{2}-\d{2}$/);
    await form.getByLabel('Date rotated').fill('2999-01-01');
    await form.getByLabel('Reason').fill('typo');
    await form.getByRole('button', {name: 'Record rotation'}).click();
    await expect(form.getByRole('alert')).toHaveText('The date cannot be in the future.');
    await expect(form.getByLabel('Date rotated')).toHaveAttribute('aria-invalid', 'true');
    expect(api.puts('/admin/safety/key')).toHaveLength(0);
  });

  test('a date the server refuses is shown at the date field', async ({page}) => {
    await open(page, {keyPut: 'date-422'});
    const form = keyForm(page);
    await form.getByLabel('Date rotated').fill('2026-11-20');
    await form.getByLabel('Reason').fill('test');
    await form.getByRole('button', {name: 'Record rotation'}).click();
    await expect(form.getByRole('alert')).toHaveText('The date cannot be in the future.');
    await expect(form.getByLabel('Date rotated')).toHaveAttribute('aria-invalid', 'true');
  });

  test('a failure shows an error, and trying again reuses the operation id', async ({page}) => {
    const api = await open(page, {keyPut: 'fail-once'});
    const form = keyForm(page);
    await form.getByLabel('Date rotated').fill('2026-11-20');
    await form.getByLabel('Reason').fill('rotated');
    await form.getByRole('button', {name: 'Record rotation'}).click();
    await expect(form.getByRole('alert')).toHaveText('Internal server error');
    await form.getByRole('button', {name: 'Record rotation'}).click();
    await expect(page.getByRole('status').filter({hasText: 'Recorded:'})).toBeVisible();
    const sent = api.puts('/admin/safety/key');
    expect(sent).toHaveLength(2);
    expect(sent[1].body.operation_id).toBe(sent[0].body.operation_id);
  });
});

test.describe('Overview banner', () => {
  const banner = (page: Page) => page.getByRole('main').getByRole('region', {name: 'Safety notice'});
  const overview = async (page: Page, api: Partial<Control>) => { const mock = await adminApi(page, api); await signedIn(page); await page.goto('admin/#this/overview'); return mock; };

  test('nothing when the budget is open and no switch is on', async ({page}) => {
    await overview(page, {});
    await expect(page.getByText('people waiting for a decision')).toBeVisible();
    await expect(banner(page)).toHaveCount(0);
  });

  test('a switch that is on shows a calm banner linking to Safety', async ({page}) => {
    await overview(page, {startSwitches: [SWITCH]});
    await expect(banner(page)).toContainText('1 switch is on');
    await banner(page).getByRole('button', {name: 'Open Safety'}).click();
    await expect(page.getByRole('heading', {name: 'Safety', exact: true})).toBeVisible();
    expect(new URL(page.url()).hash).toBe('#this/safety');
  });

  test('a warning or a pause shows the banner too', async ({page}) => {
    await overview(page, {budget: {state: 'paused_free'}});
    await expect(banner(page)).toContainText('Free usage is paused to protect the budget');
  });

  test('an unconfigured budget with no switches shows nothing', async ({page}) => {
    await overview(page, {budget: {configured: false, state: 'open'}});
    await expect(page.getByText('people waiting for a decision')).toBeVisible();
    await expect(banner(page)).toHaveCount(0);
  });

  test('a failed safety request leaves Overview whole and shows no error there', async ({page}) => {
    const api = await overview(page, {safety: 'error'});
    await expect(page.getByText('people waiting for a decision')).toBeVisible();
    await expect(page.getByRole('heading', {name: /Questions, last/})).toBeVisible();
    expect(api.count('GET', '/admin/safety')).toBeGreaterThan(0);
    await expect(banner(page)).toHaveCount(0);
    await expect(page.getByRole('main').getByRole('alert')).toHaveCount(0);
    await expect(page.getByRole('main')).not.toContainText('safety numbers are busy');
  });
});

test.describe('Send test alert', () => {
  const card = (page: Page) => page.getByRole('region', {name: 'Alert emails'});

  test('shows where alerts go, sends one test alert and shows it accepted, then sent', async ({page}) => {
    const api = await open(page);
    await expect(card(page)).toContainText('c••••@gmail.com');
    await expect(card(page)).not.toContainText(ADMIN);
    await card(page).getByRole('button', {name: 'Send test alert'}).click();
    await expect(card(page).getByRole('status')).toContainText('Accepted by the email service');
    await expect(card(page).getByRole('status')).toContainText('Sent to c••••@gmail.com', {timeout: 10_000});
    await expect(card(page).getByRole('status')).toContainText('Spam folder');
    expect(api.log.filter(r => r.path === '/admin/notifications/test-alert' && r.method === 'POST')).toHaveLength(1);
    expect(api.log.filter(r => r.path === '/admin/notifications/test' && r.method === 'POST')).toHaveLength(0);   // the other test button was not used
    expect(api.log.some(r => r.path === '/admin/notifications' && r.query === '?test_id=al1')).toBe(true);
  });

  test('a double click sends one test alert', async ({page}) => {
    const api = await open(page);
    await card(page).getByRole('button', {name: 'Send test alert'}).dblclick();
    await expect(card(page).getByRole('status')).toContainText('Accepted by the email service');
    expect(api.log.filter(r => r.path === '/admin/notifications/test-alert' && r.method === 'POST')).toHaveLength(1);
  });

  test('a refusal by the email service is shown with its reason', async ({page}) => {
    await open(page, {alertTest: 'refused'});
    await card(page).getByRole('button', {name: 'Send test alert'}).click();
    await expect(card(page).getByRole('status')).toContainText('Not sent: Refused by the email service');
    await expect(card(page).getByRole('status')).toContainText('DomainNotLinked');
    await expect(card(page).getByRole('button', {name: 'Send test alert'})).toBeEnabled();                        // the owner can try again
  });

  test('a send that fails later says why', async ({page}) => {
    await open(page, {alertTest: 'failed'});
    await card(page).getByRole('button', {name: 'Send test alert'}).click();
    await expect(card(page).getByRole('status')).toContainText('EmailDroppedAllRecipientsSuppressed', {timeout: 10_000});
  });

  test('a server without the notifications page shows no alert card and the rest of Safety still works', async ({page}) => {
    await open(page, {notices: 'absent'});
    await expect(page.getByRole('button', {name: 'Send test alert'})).toHaveCount(0);
    await expect(page.getByText('Not Found')).toHaveCount(0);
    await expect(block(page, 'Kill switches')).toBeVisible();
  });
});

test.describe('Activity: Audit', () => {
  test('the Audit chip asks for the audit group and shows who and why on each row', async ({page}) => {
    const api = await adminApi(page);
    await signedIn(page);
    await page.goto('admin/#this/activity');
    const chip = page.getByRole('button', {name: 'Audit', exact: true});
    await expect(chip).toHaveAttribute('aria-pressed', 'false');
    await chip.click();
    await expect(chip).toHaveAttribute('aria-pressed', 'true');
    await expect.poll(() => api.log.filter(r => r.path === '/admin/events').pop()!.query).toContain('group=audit');
    expect(api.log.filter(r => r.path === '/admin/events').pop()!.query).not.toContain('type=');
    const feed = page.locator('.adm-feed');
    await expect(feed).toContainText('Switch changed');
    await expect(feed).toContainText('by: ' + ADMIN);
    await expect(feed).toContainText('reason: spend spike');
    await expect(feed).toContainText('Key rotated');
    await expect(feed).toContainText('reason: quarterly');
    await expect(feed).not.toContainText('Signed in');
    await expect(feed).not.toContainText('[object Object]');
  });
});

test.describe('Keyboard, focus and accessibility', () => {
  test('the confirmation traps Tab, closes on Escape and gives focus back to the button that opened it', async ({page}) => {
    await open(page);
    const form = addForm(page);
    await form.getByLabel('Reason').fill('spend spike');
    const trigger = form.getByRole('button', {name: 'Switch off'});
    await trigger.focus();
    await page.keyboard.press('Enter');
    await expect(dialog(page)).toBeVisible();
    await expect(dialog(page).getByRole('button', {name: 'Cancel'})).toBeFocused();           // the safe choice has focus first
    await expect(dialog(page)).toHaveAttribute('aria-modal', 'true');
    const inside = () => page.evaluate(() => !!document.activeElement?.closest('[role="dialog"]'));
    for (let i = 0; i < 6; i++) { await page.keyboard.press('Tab'); expect(await inside()).toBe(true); }
    for (let i = 0; i < 6; i++) { await page.keyboard.press('Shift+Tab'); expect(await inside()).toBe(true); }
    await page.keyboard.press('Escape');
    await expect(dialog(page)).toHaveCount(0);
    await expect(trigger).toBeFocused();
  });

  test('the switch-back-on dialog opens on its reason box, and focus returns to the row button', async ({page}) => {
    await open(page, {startSwitches: [SWITCH]});
    const button = block(page, 'Kill switches').getByRole('button', {name: 'Switch back on: All free usage'});
    await button.click();
    await expect(dialog(page).getByLabel(/Reason/)).toBeFocused();
    await dialog(page).getByRole('button', {name: 'Cancel'}).click();
    await expect(button).toBeFocused();
  });

  test('every control has a label, the saved message is a live status and errors are alerts', async ({page}) => {
    await open(page);
    const form = addForm(page);
    for (const label of ['What to switch off', 'Reason']) await expect(form.getByLabel(label)).toHaveCount(1);
    for (const label of ['Key', 'Date rotated', 'Reason']) await expect(keyForm(page).getByLabel(label)).toHaveCount(1);
    await form.getByLabel('Reason').fill('live check');
    await form.getByRole('button', {name: 'Switch off'}).click();
    await dialog(page).getByRole('button', {name: 'Switch off'}).click();
    await expect(page.getByRole('status').filter({hasText: 'Switched off'})).toBeVisible();
    await expect(page.getByRole('main').getByRole('alert')).toHaveCount(0);
  });

  test('the form works with the keyboard alone', async ({page}) => {
    const api = await open(page);
    await addForm(page).getByLabel('What to switch off').focus();
    await page.keyboard.press('Tab');                                                          // all_free has no second control: the reason is next
    await expect(addForm(page).getByLabel('Reason')).toBeFocused();
    await page.keyboard.type('keyboard only');
    await page.keyboard.press('Tab');
    await page.keyboard.press('Enter');
    await expect(dialog(page)).toBeVisible();
    await dialog(page).getByRole('button', {name: 'Switch off'}).focus();
    await page.keyboard.press('Enter');
    await expect(page.getByRole('status').filter({hasText: 'Switched off'})).toBeVisible();
    expect(api.puts('/admin/safety/switch')[0].body.reason).toBe('keyboard only');
  });
});

test.describe('Layout', () => {
  test('on a phone nothing scrolls sideways and every block is reachable', async ({page}) => {
    await page.setViewportSize({width: 390, height: 800});
    await open(page, {startSwitches: [SWITCH, {scope_kind: 'user', scope_id: 'u-mem', label: 'a-very-long-address-for-a-person@example-organisation.example.org', reason: 'a reason that is long enough to wrap onto several lines on a narrow screen', changed_by: ADMIN, changed_at: hoursAgo(7)}]});
    await expect(block(page, 'Keys')).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
    await addForm(page).getByLabel('Reason').fill('phone');
    await addForm(page).getByRole('button', {name: 'Switch off'}).click();
    const box = await dialog(page).boundingBox();
    expect(box!.x).toBeGreaterThanOrEqual(0);
    expect(box!.x + box!.width).toBeLessThanOrEqual(390);
  });

  test('works in the dark theme: the pill, the meters and the dialog are visible', async ({page}) => {
    await open(page, {budget: {state: 'warning'}});
    const lightBg = await page.locator('.adm').evaluate(el => getComputedStyle(el).backgroundColor);
    await page.evaluate(() => document.documentElement.setAttribute('data-theme', 'dark'));
    await expect.poll(() => page.locator('.adm').evaluate(el => getComputedStyle(el).backgroundColor)).not.toBe(lightBg);
    await expect(block(page, 'Budget').getByText('Warning', {exact: true})).toBeVisible();
    await expect(block(page, 'Budget').getByRole('meter', {name: /^Today/})).toBeVisible();
    await addForm(page).getByLabel('Reason').fill('dark');
    await addForm(page).getByRole('button', {name: 'Switch off'}).click();
    await expect(dialog(page)).toBeVisible();
  });
});
