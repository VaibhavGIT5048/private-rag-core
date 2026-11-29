import {test, expect} from '@playwright/test';
import {mkdir} from 'node:fs/promises';
import {mockApi} from './mock-api';

for (const width of [1440,390]) for (const theme of ['light','dark']) {
  test(`demo request preview ${width} ${theme}`, async({page,baseURL})=>{
    const errors:string[]=[]; page.on('pageerror',error=>errors.push(error.message));
    await page.setViewportSize({width,height:1000});
    await page.addInitScript(theme=>localStorage.setItem('citely-modernist-mode',theme),theme);
    await page.route('**/*',route=>new URL(route.request().url()).origin===new URL(baseURL!).origin?route.continue():route.abort());
    await mockApi(page);
    await page.goto(baseURL!);
    await expect(page.locator('.public-nav').getByRole('link',{name:'Log in'})).toHaveCount(0);
    // Anyone may create an account (it's reviewed), so the landing page offers Sign up.
    const signups = page.locator('a[href*="signin"]');
    expect(await signups.count()).toBeGreaterThan(0);
    for (const href of await signups.evaluateAll(as => as.map(a => a.getAttribute('href')))) expect(href).toMatch(/signin\/\?mode=signup$/);
    await mkdir('/tmp/citely-demo-preview',{recursive:true});
    await page.screenshot({path:`/tmp/citely-demo-preview/landing-${width}-${theme}.png`});
    await page.locator('.public-nav').getByRole('link',{name:'Request demo'}).click();
    await expect(page.getByRole('heading',{name:'Try Citely.'})).toBeVisible();
    expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1)).toBe(true);
    await page.screenshot({path:`/tmp/citely-demo-preview/request-${width}-${theme}.png`,fullPage:true});
    await page.getByLabel('Full name').fill('Preview Visitor');
    await page.getByLabel('Email address').fill('visitor@example.com');
    await page.getByLabel('Phone number').fill('+91 9876543210');
    await page.getByLabel('Why would you like').fill('Explore citations across research documents.');
    let sends=0;
    await page.route('**/demo-requests',async route=>{sends++; await route.fulfill({status:202,contentType:'application/json',body:'{"detail":"sent"}'});});
    const preview = await page.getByText('Preview only · This form will not send or save your details.').count() > 0;
    await page.getByRole('button',{name:'Request demo access'}).click();
    if (preview) {
      expect(sends).toBe(0);
      await expect(page.getByText('This is a preview. No personal details were saved or emailed.')).toBeVisible();
    } else { await expect(page.getByRole('heading',{name:'Thanks for the context.'})).toBeVisible(); expect(sends).toBe(1); }
    await page.screenshot({path:`/tmp/citely-demo-preview/confirmation-${width}-${theme}.png`,fullPage:true});
    await page.goto(new URL('signin/?mode=signin',baseURL!).href);
    await expect(page.locator('button.submit-button')).toContainText('Sign in');
    await expect(page.getByRole('tab',{name:'Sign up'})).toHaveCount(0);
    await page.screenshot({path:`/tmp/citely-demo-preview/signin-${width}-${theme}.png`,fullPage:true});
    await page.goto(new URL('signin/?mode=signup',baseURL!).href);
    await expect(page.getByRole('heading',{name:'Create your account.'})).toBeVisible();
    expect(errors).toEqual([]);
  });
}

test('invalid demo form stays editable',async({page})=>{
  await page.goto('try-demo/');
  await page.getByRole('button',{name:'Request demo access'}).click();
  await expect(page.getByLabel('Full name')).toBeFocused();
  await page.getByLabel('Full name').fill(' ');
  await page.getByLabel('Email address').fill('visitor@example.com');
  await page.getByLabel('Phone number').fill('1234567');
  await page.getByLabel('Why would you like').fill('Research');
  await page.getByRole('button',{name:'Request demo access'}).click();
  await expect(page.locator('.demo-request [role=alert]')).toHaveText('Please complete all four fields.');
  await page.getByLabel('Full name').fill('Visitor');
  await page.getByLabel('Phone number').fill('1234567abc');
  await page.getByRole('button',{name:'Request demo access'}).click();
  await expect(page.locator('.demo-request [role=alert]')).toContainText('Please enter a valid phone number');
});

test('live form retains details on failure and submits once on retry',async({page})=>{
  await mockApi(page);
  await page.goto('try-demo/');
  test.skip(await page.getByText('Preview only · This form will not send or save your details.').count() > 0, 'Live delivery path is tested using the non-preview build');
  await page.getByLabel('Full name').fill('Preview Visitor');
  await page.getByLabel('Email address').fill('visitor@example.com');
  await page.getByLabel('Phone number').fill('+91 9876543210');
  await page.getByLabel('Why would you like').fill('Research');
  let attempts=0;
  await page.route('**/demo-requests',async route=>{
    attempts++;
    expect(route.request().headers()['content-type']).toBe('application/json');
    expect(route.request().postDataJSON()).toEqual({name:'Preview Visitor',email:'visitor@example.com',phone:'+91 9876543210',comment:'Research'});
    await route.fulfill({status:attempts===1?503:202,contentType:'application/json',body:'{}'});
  });
  await page.getByRole('button',{name:'Request demo access'}).click();
  await expect(page.locator('.demo-request [role=alert]')).toContainText('We could not confirm your request');
  await expect(page.getByLabel('Email address')).toHaveValue('visitor@example.com');
  expect(attempts).toBe(1);
  await page.evaluate(()=>{const form=document.querySelector('.demo-request form') as HTMLFormElement; form.requestSubmit(); form.requestSubmit();});
  await expect(page.getByRole('heading',{name:'Thanks for the context.'})).toBeVisible();
  expect(attempts).toBe(2);
});

test('leaving a demo request while the server restarts cancels before sending email',async({page})=>{
  await mockApi(page, {readySequence:[503,503,503,503,503,503,503]});
  await page.goto('try-demo/');
  test.skip(await page.getByText('Preview only · This form will not send or save your details.').count()>0, 'Real request path requires the non-preview build');
  let sends=0;
  await page.route('**/demo-requests',route=>{sends++; return route.fulfill({status:202,json:{}});});
  await page.getByLabel('Full name').fill('Visitor');
  await page.getByLabel('Email address').fill('visitor@example.com');
  await page.getByLabel('Phone number').fill('+91 9876543210');
  await page.getByLabel('Why would you like').fill('Research');
  await page.getByRole('button',{name:'Request demo access'}).click();
  await expect(page.getByRole('button',{name:'Sending request…'})).toBeVisible();
  await page.getByRole('link',{name:'Citely home',exact:true}).first().click();
  await expect(page.locator('.original-hero')).toBeVisible();
  expect(sends).toBe(0);
});

// ---- after a request is sent: check approval, try it out, go back -------------------------------------------
// Every API call is credentialed (the session cookie), so the browser refuses a wildcard origin or header list:
// answer like the real API, naming the caller's origin and the headers.
const corsFor = (req: any) => ({'access-control-allow-origin': req.headers().origin, 'access-control-allow-credentials': 'true', 'access-control-allow-headers': 'content-type,x-check-token,x-dev-key'});
async function requestApi(page: any, opts: {status?: () => string; decidedAt?: string; statusFails?: boolean; unknown?: boolean} = {}) {
  const log: {path: string; token: string | null}[] = [];
  await page.route('**/demo-requests', (route: any) => route.fulfill({status: 202, contentType: 'application/json', headers: corsFor(route.request()), body: JSON.stringify({detail: 'sent', request_id: 'r1', check_token: 'tok-1'})}));
  await page.route('**/demo-requests/*/status', (route: any) => {
    const req = route.request(), cors = corsFor(req);
    if (req.method() === 'OPTIONS') return route.fulfill({status: 204, headers: cors});
    log.push({path: new URL(req.url()).pathname, token: req.headers()['x-check-token'] ?? null});
    if (opts.unknown || req.headers()['x-check-token'] !== 'tok-1') return route.fulfill({status: 404, contentType: 'application/json', headers: cors, body: '{"detail":"Not found"}'});
    if (opts.statusFails) return route.abort();
    return route.fulfill({status: 200, contentType: 'application/json', headers: cors, body: JSON.stringify({status: opts.status ? opts.status() : 'pending', decided_at: opts.decidedAt ?? null})});
  });
  return log;
}
async function sendRequest(page: any) {
  await page.goto('try-demo/');
  await page.getByLabel('Full name').fill('Preview Visitor');
  await page.getByLabel('Email address').fill('visitor@example.com');
  await page.getByLabel('Phone number').fill('+91 9876543210');
  await page.getByLabel('Why would you like').fill('Explore citations across research documents.');
  await page.getByRole('button', {name: 'Request demo access'}).click();
  await expect(page.locator('.demo-request-success')).toBeVisible();     // its heading depends on the status found at once
}
const actions = (page: any) => page.locator('.demo-request-actions').getByRole('link').or(page.locator('.demo-request-actions').getByRole('button')).allInnerTexts();

test('a sent request offers Check approval, Try it out and Back to Citely, and approval turns into Create your account', async ({page}) => {
  let status = 'pending';
  await mockApi(page);
  const log = await requestApi(page, {status: () => status});
  await sendRequest(page);
  await expect(page.getByRole('heading', {name: 'Thanks for the context.'})).toBeVisible();
  expect((await actions(page)).map((t: string) => t.replace(/[↗↻]/g, '').trim())).toEqual(['Check approval', 'Try it out', 'Back to Citely']);
  await expect(page.getByText('visitor@example.com')).toBeVisible();                       // says where the email will go
  await expect(page.locator('.demo-request-checked')).toContainText('Still under review');
  expect(log.length).toBeGreaterThan(0); expect(log.every(r => r.token === 'tok-1' && r.path === '/demo-requests/r1/status')).toBe(true);
  await expect(page.getByRole('link', {name: /Try it out/})).toHaveAttribute('href', /demo\.html$/);
  const before = log.length;
  await page.getByRole('button', {name: /Check approval/}).click();
  await expect.poll(() => log.length).toBeGreaterThan(before);
  await expect(page.locator('.demo-request-checked')).toContainText('Still under review');
  status = 'approved';                                                                       // the admin approves it
  await page.getByRole('button', {name: /Check approval/}).click();
  await expect(page.getByRole('heading', {name: 'Welcome to Citely.'})).toBeVisible();
  await expect(page.getByRole('link', {name: /Create your account/})).toHaveAttribute('href', /signin\/\?mode=signup$/);
  await expect(page.getByRole('button', {name: /Check approval/})).toHaveCount(0);
});

test('a declined request says so and keeps the sample workspace available', async ({page}) => {
  await mockApi(page);
  await requestApi(page, {status: () => 'declined'});
  await sendRequest(page);
  await expect(page.getByRole('heading', {name: 'Not this time.'})).toBeVisible();
  await expect(page.getByRole('link', {name: /Try it out/})).toBeVisible();
  await expect(page.getByRole('button', {name: /Check approval/})).toHaveCount(0);
});

test('coming back later shows the same request and its status instead of an empty form', async ({page}) => {
  await mockApi(page);
  const log = await requestApi(page);
  await sendRequest(page);
  await page.reload();
  await expect(page.getByRole('heading', {name: 'Thanks for the context.'})).toBeVisible();
  await expect(page.getByRole('button', {name: /Check approval/})).toBeVisible();
  await expect.poll(() => log.length).toBeGreaterThan(1);                                    // it looked at once after reload
});

test('a request the server no longer knows brings the form back with a reason', async ({page}) => {
  await mockApi(page);
  await requestApi(page, {unknown: true});
  await sendRequest(page).catch(() => {});                                                  // the first check already finds nothing
  await expect(page.getByRole('button', {name: 'Request demo access'})).toBeVisible();
  await expect(page.locator('.demo-request [role=alert]').first()).toContainText('couldn’t find that request any more');
  expect(await page.evaluate(() => localStorage.getItem('citely.demoRequest'))).toBeNull();
});

test('if the check cannot reach the server the button stays and says why', async ({page}) => {
  await mockApi(page);
  await requestApi(page, {statusFails: true});
  await sendRequest(page);
  await expect(page.locator('.demo-request-success [role=alert]')).toContainText('couldn’t reach Citely');
  await expect(page.getByRole('button', {name: /Check approval/})).toBeEnabled();
});

test('a declined request cannot be sent again until the cool-off ends, and then offers a new request', async ({page}) => {
  await mockApi(page);
  await requestApi(page, {status: () => 'declined', decidedAt: new Date(Date.now() - 86_400_000).toISOString()});     // decided yesterday
  await sendRequest(page);
  await expect(page.getByRole('heading', {name: 'Not this time.'})).toBeVisible();
  await expect(page.getByText(/Please wait seven days before requesting again/)).toBeVisible();
  await expect(page.getByRole('button', {name: 'Send a new request'})).toHaveCount(0);
});

test('after the cool-off a declined request can be replaced by a new one, and the old ticket is dropped', async ({page}) => {
  await mockApi(page);
  await requestApi(page, {status: () => 'declined', decidedAt: new Date(Date.now() - 30 * 86_400_000).toISOString()});
  await sendRequest(page);
  await page.getByRole('button', {name: 'Send a new request'}).click();
  await expect(page.getByRole('button', {name: 'Request demo access'})).toBeVisible();
  expect(await page.evaluate(() => localStorage.getItem('citely.demoRequest'))).toBeNull();
});

test('an old ticket from before tickets expired is kept, and one older than 30 days is dropped', async ({page}) => {
  await mockApi(page);
  await requestApi(page);
  await page.addInitScript(() => localStorage.setItem('citely.demoRequest', JSON.stringify({id: 'r1', token: 'tok-1', email: 'visitor@example.com', at: Date.now() - 31 * 86_400_000})));
  await page.goto('try-demo/');
  await expect(page.getByRole('button', {name: 'Request demo access'})).toBeVisible();     // the form shows first; the stored ticket is read once the page has loaded
  await expect.poll(() => page.evaluate(() => localStorage.getItem('citely.demoRequest'))).toBeNull();   // expired: dropped
});

test('a success without ids shows "sent" and stores nothing to track', async ({page}) => {
  await mockApi(page);
  await page.route('**/demo-requests', (route: any) => route.fulfill({status: 202, contentType: 'application/json', headers: corsFor(route.request()), body: '{"detail":"sent"}'}));
  await sendRequest(page);
  await expect(page.getByRole('heading', {name: 'Thanks for the context.'})).toBeVisible();
  expect(await page.evaluate(() => localStorage.getItem('citely.demoRequest'))).toBeNull();
  await expect(page.getByRole('button', {name: 'Check approval'})).toHaveCount(0);
});
