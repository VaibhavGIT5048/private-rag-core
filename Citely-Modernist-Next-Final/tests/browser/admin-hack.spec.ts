import {test, expect, Page} from '@playwright/test';

/** The hack environment is deleted whole from the admin console. The browser
 *  holds no cloud credentials, so the console only offers a link to the GitHub
 *  workflow that does it (and asks for the name to be typed there). The link is
 *  there only for the hack environment, and only when the build supplied it. */

const DELETE_URL = 'https://github.com/example-org/citely/actions/workflows/delete-hack-env.yml';
const ENVS = [{id: 'prod', name: 'Prod', site: 'https://citely.example', api: 'http://127.0.0.1:8000'},
  {id: 'dev', name: 'Dev', site: 'https://dev.citely.example', api: 'http://127.0.0.1:8001'},
  {id: 'hack', name: 'Hack', site: 'https://hack.citely.example', api: 'http://127.0.0.1:8002'}];

async function consoleWith(page: Page, deleteUrl: string) {
  await page.addInitScript(([envs, url]) => { (window as any).process = {env: {NEXT_PUBLIC_ADMIN_ENVS: envs, NEXT_PUBLIC_DELETE_HACK_URL: url}}; }, [JSON.stringify(ENVS), deleteUrl]);
  await page.route(/127\.0\.0\.1:800[012]/, route => route.fulfill({status: 404, contentType: 'application/json', headers: {'access-control-allow-origin': '*'}, body: '{"detail":"Not Found"}'}));
  await page.goto('admin/#all');
}
const card = (page: Page, name: string) => page.locator('section.adm-env').filter({has: page.getByRole('heading', {name, exact: true})});

test('the Hack environment card offers Delete environment, which opens the confirmation workflow', async ({page}) => {
  await consoleWith(page, DELETE_URL);
  await expect(card(page, 'Hack')).toBeVisible();
  const link = card(page, 'Hack').getByRole('link', {name: 'Delete environment'});
  await expect(link).toHaveAttribute('href', DELETE_URL);
  await expect(link).toHaveAttribute('target', '_blank');
  await expect(page.getByRole('link', {name: 'Delete environment'})).toHaveCount(1);          // never on Prod or Dev
  await expect(card(page, 'Prod').getByRole('link', {name: 'Delete environment'})).toHaveCount(0);
  await expect(card(page, 'Dev').getByRole('link', {name: 'Delete environment'})).toHaveCount(0);
});

test('without the workflow address in the build there is no delete control at all', async ({page}) => {
  await consoleWith(page, '');
  await expect(card(page, 'Hack')).toBeVisible();
  await expect(page.getByRole('link', {name: /Delete/})).toHaveCount(0);
});
