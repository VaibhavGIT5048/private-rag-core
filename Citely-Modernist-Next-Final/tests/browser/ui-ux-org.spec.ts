import {test,expect,Page} from '@playwright/test';
import {mockApi,signedIn} from './mock-api';
import {orgApi,studyGroup} from './org-mock';
// UI/UX Phase 1, Issue 27 (#57-#59): the organization library like the personal one.
test.beforeEach(async({page})=>{await signedIn(page)});
const inOrg=async(page:Page)=>{await mockApi(page);await orgApi(page,{orgs:[studyGroup('owner')]});await page.goto('studio.html?space=org&org=org-sg');await expect(page.locator('.org-page[data-org-page="library"], [data-org-page="library"]').first()).toBeVisible()};

test('organization library: no hero, the breadcrumb is the title, facts stay as quiet text',async({page})=>{
 await inOrg(page);
 await expect(page.locator('.original-workspace-heading')).toHaveCount(0);
 await expect(page.getByRole('heading',{level:1})).toContainText('Library');
 await expect(page.locator('.results-line .org-chip.owner')).toHaveText('You are the owner');
 await expect(page.locator('.results-line .org-chip').first()).toContainText('documents');
});

test('organization library: New folder and Upload sit in the quick-action bar',async({page})=>{
 await inOrg(page);
 const bar=page.locator('.tools.lx-toolbar .lx-bar-actions');
 await expect(bar.locator('[data-new-folder]')).toBeVisible();await expect(bar.locator('[data-org-upload]')).toBeVisible();
});

test('organization library: Status and Actions headings line up with their cells',async({page})=>{
 await inOrg(page);
 const head=page.locator('.lx-head');const cells=page.locator('.trow.lx-item').first();
 const hs=(await head.locator(':scope > span').allInnerTexts()).map(t=>t.trim().toUpperCase());
 const statusH=head.locator(':scope > span').nth(hs.findIndex(t=>t.startsWith('STATUS')));
 const statusC=cells.locator('.status, .st').first(),actionsH=head.locator('.lx-head-actions'),actionsC=cells.locator('.row-actions, .racts').first();
 expect(Math.abs((await statusH.boundingBox())!.x-(await statusC.boundingBox())!.x)).toBeLessThanOrEqual(2);
 const ah=(await actionsH.boundingBox())!,ac=(await actionsC.boundingBox())!;
 expect(Math.abs((ah.x+ah.width)-(ac.x+ac.width))).toBeLessThanOrEqual(2);
});
