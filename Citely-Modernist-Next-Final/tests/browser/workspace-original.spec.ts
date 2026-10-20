import {test,expect} from '@playwright/test';
import {mockApi,signedIn} from './mock-api';
test.beforeEach(async({page})=>{await signedIn(page)});

test('categories persist, filter and sort independently of collections',async({page})=>{
 const api=await mockApi(page);
 await page.goto('studio.html');await expect(page.locator('#file-search')).toBeVisible();await expect(page.locator('#connecting-pill')).toHaveCount(0);
 await expect(page.getByRole('heading',{name:'Research starts here.'})).toBeVisible();
 for(const [id,category] of [['doc1','Zoology'],['doc2','Biology']]){
  await page.locator(`[data-category-doc="${id}"]`).click();await page.locator('#category-name').fill(category);await page.getByRole('button',{name:'Save category',exact:true}).click();await expect(page.locator('#modal')).not.toBeVisible();
 }
 await page.locator('#source-sort').selectOption('category');
 await expect(page.locator('[data-file-id]').first()).toHaveAttribute('data-file-id','doc2');
 await page.locator('#source-category').selectOption('Zoology');await expect(page.locator('[data-file-id]')).toHaveCount(1);await expect(page.locator('[data-file-id]')).toHaveAttribute('data-file-id','doc1');
 await page.reload();await expect(page.locator('#connecting-pill')).toHaveCount(0);await expect(page.locator('[data-category-doc="doc1"]')).toHaveText('Zoology');
 expect(api.records.get('catalog')!.value.orgs[0].spaces[0].docs[1].category).toBe('Biology');
 await page.locator('#source-type').selectOption('TXT');await page.locator('#file-search').fill('Beta');await expect(page.locator('[data-file-id]')).toHaveCount(1);
 await page.locator('[data-clear-filters]').click();await expect(page.locator('[data-file-id]')).toHaveCount(2);
});

test('collections use saved sources and preserve them when removed',async({page})=>{
 const api=await mockApi(page);await page.goto('studio.html');await expect(page.locator('#file-search')).toBeVisible();await expect(page.locator('#connecting-pill')).toHaveCount(0);
 await page.locator('[data-select="doc1"]').check();await page.locator('[data-group]').click();await page.locator('#folder-name').fill('Retrieval & reasoning');await page.getByRole('button',{name:'Create collection',exact:true}).click();await expect(page.locator('#modal')).not.toBeVisible();
 const collection=api.records.get('catalog')!.value.orgs[0].spaces[0].folders[0];
 await page.locator('[data-view="collections"]').click();await page.locator('.original-collection-card').click();await expect(page.locator('[data-file-id]')).toHaveCount(1);
 await page.getByRole('button',{name:'Chat with collection',exact:true}).click();await expect(page.locator('.desk-identity strong')).toContainText('Retrieval & reasoning');
 await page.getByRole('link',{name:'Back to Home',exact:true}).click();await page.locator(`.lx-place[data-folder="${collection.id}"]`).click();await page.locator('[data-delete-folder]').click();await page.locator('#delete-confirm').click();await expect(page.locator('#modal')).not.toBeVisible();
 await expect(page.locator('[data-file-id]')).toHaveCount(2);expect(api.records.get('catalog')!.value.orgs[0].spaces[0].folders).toEqual([]);
});

test('failed category save reports error and rolls back',async({page})=>{
 const api=await mockApi(page);await page.goto('studio.html');await expect(page.locator('#file-search')).toBeVisible();await expect(page.locator('#connecting-pill')).toHaveCount(0);
 await page.route(/127\.0\.0\.1:8000\/state\/catalog/,r=>r.request().method()==='PUT'?r.fulfill({status:422,json:{detail:'Could not save category.'}}):r.fallback());
 await page.locator('[data-category-doc="doc1"]').click();await page.locator('#category-name').fill('Biology');await page.getByRole('button',{name:'Save category',exact:true}).click();await expect(page.locator('#category-error')).toHaveText('Could not save category.');
 expect(api.records.get('catalog')!.value.orgs[0].spaces[0].docs[0].category).toBeUndefined();await page.getByRole('button',{name:'Close',exact:true}).click();await expect(page.locator('[data-category-doc="doc1"]')).toHaveText('Uncategorized');
});

for(const width of [320,390,768,1440,1920,2560])test(`workspace navigation and layout at ${width}px`,async({page})=>{
 await page.setViewportSize({width,height:1000});const api=await mockApi(page);const w=api.records.get('catalog')!.value.orgs[0].spaces[0];w.folders=[{id:'retrieval',name:'Retrieval & reasoning'},{id:'language',name:'Language models'},{id:'product',name:'Product research'}];w.docs[0].folder='retrieval';
 await page.goto('studio.html');await expect(page.locator('#file-search')).toBeVisible();
 for(const name of ['team','citations']){
  if(width<760)await page.locator('.original-mobile-toggle').click();
  await page.locator(`[data-view="${name}"]`).click();await expect(page.locator('.original-empty')).toContainText('Coming soon');
 }
 if(width<760)await page.locator('.original-mobile-toggle').click();await page.locator('[data-view="overview"]').click();
 expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);
 await page.locator('button[data-mode]').click();await page.screenshot({path:`/tmp/citely-workspace-${width}.png`,fullPage:true});
 if(width<760)await page.locator('.original-mobile-toggle').click();await page.locator('[data-view="home"]').click();await expect(page.locator('[data-category-doc="doc1"]')).toBeVisible();await page.screenshot({path:`/tmp/citely-library-${width}.png`,fullPage:true});await expect(page.locator('[data-new-folder]')).toBeVisible();
});
