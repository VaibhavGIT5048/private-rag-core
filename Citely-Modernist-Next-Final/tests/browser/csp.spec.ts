import {test, expect, Page} from '@playwright/test';
import {mockApi, signedIn} from './mock-api';

// The workspace page refuses inline script and eval (lib/csp.mjs, added to out/studio.html by scripts/add-csp.mjs).
// This checks the policy is really there, really enforced, and that opening the workspace trips none of it.
async function watchViolations(page: Page) {
  await page.addInitScript(() => {
    (window as any).__violations = [];
    document.addEventListener('securitypolicyviolation', e => (window as any).__violations.push(`${e.violatedDirective} ${e.blockedURI}`));
  });
}
const violations = (page: Page) => page.evaluate(() => (window as any).__violations as string[]);

test('the workspace page carries a policy that allows no inline script', async ({page}) => {
  await signedIn(page);
  await mockApi(page);
  await page.goto('studio.html?desk=doc1&space=org');
  const policy = await page.locator('meta[http-equiv="Content-Security-Policy"]').getAttribute('content');
  expect(policy).toContain("script-src 'self'");
  expect(policy).not.toMatch(/script-src[^;]*unsafe-(inline|eval)/);
  expect(policy).toContain("object-src 'none'");
  expect(policy).toContain('connect-src \'self\' http://127.0.0.1:8000');
});

// (eval is not tried here: page.evaluate runs through the debugger, which the page's eval rule does not cover.
// That the policy has no 'unsafe-eval' is checked in tests/csp.test.mjs.)
test('markup that reaches the page cannot run script: it is blocked and reported', async ({page}) => {
  await watchViolations(page);
  await signedIn(page);
  await mockApi(page);
  await page.goto('studio.html?desk=doc1&space=org');
  await expect(page.locator('.dx-shell')).toBeVisible();
  await page.evaluate(() => {
    const host = document.createElement('div');
    host.innerHTML = '<img src="x" onerror="window.__breach=1">';
    document.body.appendChild(host);
    const s = document.createElement('script'); s.textContent = 'window.__breach=1'; document.body.appendChild(s);
  });
  await page.waitForTimeout(400);
  expect(await page.evaluate(() => (window as any).__breach)).toBeUndefined();
  expect((await violations(page)).length).toBeGreaterThan(0);        // the policy did the blocking
});

test('opening the workspace and a document trips no policy violation', async ({page}) => {
  await watchViolations(page);
  const errors: string[] = []; page.on('pageerror', e => errors.push(e.message));
  await signedIn(page);
  await mockApi(page);
  await page.goto('studio.html?desk=doc1&space=org');
  await expect(page.locator('.dx-shell')).toBeVisible();
  await expect(page.locator('.dx-doc')).toBeVisible();
  await page.waitForTimeout(500);
  expect(await violations(page)).toEqual([]);
  expect(errors).toEqual([]);
});
