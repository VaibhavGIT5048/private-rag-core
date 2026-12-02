import {test,expect} from '@playwright/test';
import {mockApi,signedIn} from './mock-api';
test.beforeEach(async({page})=>{await signedIn(page)});

test('categories persist, filter and sort independently of collections',async({page})=>{
 const api=await mockApi(page);
 await page.goto('studio.html');await expect(page.locator('#file-search')).toBeVisible();await expect(page.locator('[data-citely-loader]')).toHaveCount(0);
 await expect(page.getByRole('heading',{name:'My workspace / Overview',level:1})).toBeVisible();
 for(const [id,category] of [['doc1','Zoology'],['doc2','Biology']]){
  await page.locator(`[data-category-doc="${id}"]`).click();await page.locator('#category-name').fill(category);await page.getByRole('button',{name:'Save category',exact:true}).click();await expect(page.locator('#modal')).not.toBeVisible();
 }
 await page.locator('#source-sort').selectOption('category');
 await expect(page.locator('[data-file-id]').first()).toHaveAttribute('data-file-id','doc2');
 await page.locator('#source-category').selectOption('Zoology');await expect(page.locator('[data-file-id]')).toHaveCount(1);await expect(page.locator('[data-file-id]')).toHaveAttribute('data-file-id','doc1');
 await page.reload();await expect(page.locator('[data-citely-loader]')).toHaveCount(0);await expect(page.locator('[data-category-doc="doc1"]')).toHaveText('Zoology');
 expect(api.records.get('catalog')!.value.orgs[0].spaces[0].docs[1].category).toBe('Biology');
 await page.locator('#source-type').selectOption('TXT');await page.locator('#file-search').fill('Beta');await expect(page.locator('[data-file-id]')).toHaveCount(1);
 await page.locator('[data-clear-filters]').click();await expect(page.locator('[data-file-id]')).toHaveCount(2);
});

test('folders keep chats while collections group sources without moving them',async({page})=>{
 const api=await mockApi(page);const w=()=>api.records.get('catalog')!.value.orgs[0].spaces[0];
 await page.goto('studio.html');await expect(page.locator('[data-citely-loader]')).toHaveCount(0);
 await page.locator('[data-select="doc1"]').check();await page.locator('[data-group]').click();await page.locator('#folder-name').fill('Retrieval & reasoning');await page.getByRole('button',{name:'Create folder',exact:true}).click();await expect(page.locator('#modal')).not.toBeVisible();
 const folder=w().folders[0];
 for(const name of ['Reading list','Background']){
  await page.locator('[data-view="home"]').click();await page.locator('[data-select="doc1"]').check();await page.locator('[data-add-collection]').click();
  if(name==='Background')await page.locator('#create-another-collection').click();
  await page.locator('#collection-name').fill(name);await page.getByRole('button',{name:'Create collection',exact:true}).click();await expect(page.locator('#modal')).not.toBeVisible();
 }
 expect(w().collections.map((c:any)=>c.documentIds)).toEqual([['doc1'],['doc1']]);expect(w().docs[0].folder).toBe(folder.id);
 await page.reload();await expect(page.locator('.lx-shell')).toBeVisible();   /* #76 a refresh stays on its page */ await page.locator('[data-view="collections"]').click();await page.locator('[data-collection]').filter({hasText:'Reading list'}).click();await expect(page.locator('[data-file-id]')).toHaveCount(1);
 await page.locator('[data-edit-collection]').click();await page.locator('input[name="collection-source"][value="doc2"]').check();await page.getByRole('button',{name:'Save sources'}).click();await expect(page.locator('#modal')).not.toBeVisible();await expect(page.locator('[data-file-id]')).toHaveCount(2);
 await page.locator('[data-delete-collection]').click();await page.locator('#remove-collection-form button').click();await expect(page.locator('#modal')).not.toBeVisible();expect(w().collections).toHaveLength(1);expect(w().docs).toHaveLength(2);expect(w().folders[0].id).toBe(folder.id);expect(w().docs[0].folder).toBe(folder.id);
 await page.locator(`.lx-place[data-folder="${folder.id}"]`).click();await page.getByRole('button',{name:'Chat with folder',exact:true}).click();await expect(page.locator('.doc-title span:last-child')).toContainText('Retrieval & reasoning');
});

test('profile and appearance settings save and survive reload',async({page})=>{
 const api=await mockApi(page);await page.goto('studio.html');await expect(page.locator('#file-search')).toBeVisible();await page.locator('[data-menu="avatar"]').first().click();await page.locator('[data-view="settings"]').first().click();
 await expect(page.getByRole('heading',{name:'Settings',exact:true})).toBeVisible();await expect(page.getByLabel('Email',{exact:true})).toBeDisabled();
 await page.getByLabel('Display name',{exact:true}).fill('Researcher');await page.getByLabel('Workspace name',{exact:true}).fill('My research desk');await page.getByRole('button',{name:'Save changes',exact:true}).click();await expect(page.locator('#toast')).toHaveText('Settings saved.');
 await page.locator('[data-settings-tab="Appearance"]').click();await page.locator('[data-theme-choice="dark"]').click();await page.getByRole('switch',{name:'Compact rows'}).click();await expect.poll(()=>api.records.get('catalog')!.value.profile.compact).toBe(true);
 await page.reload();await expect(page.getByRole('heading',{name:'Settings',exact:true})).toBeVisible();   await expect(page.getByRole('tab',{name:'Appearance'})).toHaveAttribute('aria-selected','true');await page.getByRole('tab',{name:'Profile'}).click();await expect(page.getByLabel('Display name',{exact:true})).toHaveValue('Researcher');await expect(page.getByLabel('Workspace name',{exact:true})).toHaveValue('My research desk');await expect(page.locator('.lx-shell')).toHaveClass(/compact-library/);
 await page.screenshot({path:'/tmp/citely-refined-settings.png',fullPage:true});
 for(const tab of ['Notifications','Data & privacy','Billing']){await page.locator(`[data-settings-tab="${tab}"]`).click();await expect(page.locator('.settings-page .panel')).toBeVisible()}
});

test('allowance includes storage and the toolbar and sidebar control stay compact',async({page})=>{
 await mockApi(page,{usage:{limited:true,uploads:{limit:3,used:1,remaining:2},questions:{limit:5,used:0,remaining:5},max_upload_mb:10,max_pages:30,storage:{used_bytes:10485760,reserved_bytes:1048576,limit_bytes:268435456,remaining_bytes:256901120,enabled:true}}});await page.goto('studio.html');
 const panel=page.locator('.allowance-panel');await expect(panel).toContainText('10.0 MB');await expect(panel).toContainText('256.0 MB');await expect(panel).toContainText('1.0 MB uploading');
 expect((await panel.boundingBox())!.height).toBeLessThan(230);expect((await page.locator('.lx-toolbar').boundingBox())!.height).toBeLessThan(65);
 await expect(page.locator('.original-brand-row [data-toggle-side]')).toHaveCount(0);
 await page.keyboard.press('Control+Backslash');await expect(page.locator('.lx-shell')).toHaveClass(/side-collapsed/);await page.keyboard.press('Control+Backslash');await expect(page.locator('.lx-shell')).not.toHaveClass(/side-collapsed/);
 await expect(page.locator('.lx-top .lx-side-toggle')).toBeHidden();       // on a desktop the control sits on the sidebar's edge (sidebar-edge.spec.ts)
 await expect(page.locator('.side-edge [data-toggle-side]')).toHaveCount(1);
 await page.screenshot({path:'/tmp/citely-refined-overview.png',fullPage:true});
});

test('failed category save reports error and rolls back',async({page})=>{
 const api=await mockApi(page);await page.goto('studio.html');await expect(page.locator('#file-search')).toBeVisible();await expect(page.locator('[data-citely-loader]')).toHaveCount(0);
 await page.route(/127\.0\.0\.1:8000\/state\/catalog/,r=>r.request().method()==='PUT'?r.fulfill({status:422,json:{detail:'Could not save category.'}}):r.fallback());
 await page.locator('[data-category-doc="doc1"]').click();await page.locator('#category-name').fill('Biology');await page.getByRole('button',{name:'Save category',exact:true}).click();await expect(page.locator('#category-error')).toHaveText('Could not save category.');
 expect(api.records.get('catalog')!.value.orgs[0].spaces[0].docs[0].category).toBeUndefined();await page.getByRole('button',{name:'Close',exact:true}).click();await expect(page.locator('[data-category-doc="doc1"]')).toHaveText('Uncategorized');
});

for(const width of [320,390,768,1440,1920,2560])test(`workspace navigation and layout at ${width}px`,async({page})=>{
 await page.setViewportSize({width,height:1000});const api=await mockApi(page);const w=api.records.get('catalog')!.value.orgs[0].spaces[0];w.folders=[{id:'retrieval',name:'Retrieval & reasoning'},{id:'language',name:'Language models'},{id:'product',name:'Product research'}];w.docs[0].folder='retrieval';
 await page.goto('studio.html');await expect(page.locator('#file-search')).toBeVisible();
 if(width<760)await page.locator('.original-mobile-toggle').click();
 await page.locator('[data-view="citations"]').click();await expect(page.locator('.cites-empty')).toContainText('No kept citations yet');
 // Team belongs to organizations only: the personal sidebar has none (personal-nav.spec.ts)
 await expect(page.locator('[data-view="team"]')).toHaveCount(0);
 // the Soon page leaves the phone's side drawer shut, so only open it when it is
 if(width<760&&!(await page.locator('[data-view="overview"]').first().isVisible()))await page.locator('.original-mobile-toggle').click();await page.locator('[data-view="overview"]').click();
 expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);
 await page.screenshot({path:`/tmp/citely-workspace-${width}.png`,fullPage:true});
 if(width<760)await page.locator('.original-mobile-toggle').click();await page.locator('[data-view="home"]').click();await expect(page.locator('[data-category-doc="doc1"]')).toBeVisible();await page.screenshot({path:`/tmp/citely-library-${width}.png`,fullPage:true});await expect(page.locator('[data-new-folder]')).toBeVisible();
 if(width<760)await page.locator('.original-mobile-toggle').click();await page.locator('[data-menu="avatar"]').first().click();await page.locator('[data-view="settings"]').first().click();await expect(page.locator('#profile-form')).toBeVisible();expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);
});

test('uploading into a collection retains membership when the server assigns its file id',async({page})=>{
 const api=await mockApi(page);const workspace=()=>api.records.get('catalog')!.value.orgs[0].spaces[0];workspace().collections=[{id:'reading',name:'Reading list',documentIds:[]}];
 await page.goto('studio.html');await expect(page.locator('#file-search')).toBeVisible();await expect(page.locator('[data-citely-loader]')).toHaveCount(0);
 await page.locator('[data-view="collections"]').click();await page.locator('[data-collection="reading"]').click();await page.locator('[data-upload]').first().click();
 await page.locator('#upload-input').setInputFiles({name:'Collection source.txt',mimeType:'text/plain',buffer:Buffer.from('Research source for a collection.')});
 const row=page.locator('[data-file-id]').filter({hasText:'Collection source.txt'});await expect(row.locator('.status')).toHaveText('Ready',{timeout:15000});
 await expect.poll(()=>workspace().collections[0].documentIds[0]).toBe(await row.getAttribute('data-file-id'));
 expect(workspace().docs.find((d:any)=>d.name==='Collection source.txt').folder).toBeNull();
 await page.reload();await expect(page.locator('.lx-shell')).toBeVisible();   await expect(page.locator('.lx-title')).toContainText('Reading list');await expect(row).toHaveCount(1);
 await page.route('**/documents/'+await row.getAttribute('data-file-id'),route=>route.request().method()==='DELETE'?route.fulfill({status:200,json:{deleted:true}}):route.fallback());
 await row.locator('[data-delete-doc]').click();await page.locator('#delete-confirm').click();await expect(page.locator('#modal')).not.toBeVisible();expect(workspace().collections[0].documentIds).toEqual([]);
});

test('refresh keeps the page and notes tab in a personal document conversation',async({page})=>{
 const api=await mockApi(page);
 api.records.get('catalog')!.value.orgs[0].spaces[0].docs[0].pages=3;
 await page.route(/\/documents$/,route=>route.fulfill({json:[{id:'doc1',filename:'Alpha report.txt',pages:3,ingested_at:'2026-10-01'}]}));
 await page.goto('studio.html?desk=doc1&space=org');
 await page.locator('[data-page="1"]').click();
 await expect(page.locator('.page-control')).toContainText('2 / 3');
 await page.locator('[data-dx-tab="hls"]').click();
 await page.reload();await expect(page.locator('.page-control')).toContainText('2 / 3');
 await expect(page.locator('[data-dx-tab="hls"]')).toHaveAttribute('aria-selected','true');
});
