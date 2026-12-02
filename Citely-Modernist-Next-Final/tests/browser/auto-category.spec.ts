import {test,expect} from '@playwright/test';
import {mockApi,signedIn} from './mock-api';
test.beforeEach(async({page})=>{await signedIn(page)});

// The server tags each upload ("Category › Subcategory"); the workspace shows it instead of "Uncategorized".
const ready=async(page:any)=>{await expect(page.locator('#file-search')).toBeVisible();await expect(page.locator('[data-citely-loader]')).toHaveCount(0)};
const cell=(row:any)=>row.locator('[data-category-doc] > *');   // the category line, then the subcategory line
const upload=async(page:any,name:string)=>{await page.locator('[data-upload]').first().click();await page.locator('#upload-input').setInputFiles({name,mimeType:'application/pdf',buffer:Buffer.from('%PDF-1.4 '+name)})};

test('an upload shows the category the server tagged it with, and keeps it',async({page})=>{
 const api=await mockApi(page,{categories:{'JD - Intern, SDET.pdf':'Career & placements › Job description'}});
 await page.goto('studio.html');await ready(page);
 await page.locator('[data-upload]').first().click();
 await page.locator('#upload-input').setInputFiles({name:'JD - Intern, SDET.pdf',mimeType:'application/pdf',buffer:Buffer.from('%PDF-1.4 job description')});
 const row=page.locator('[data-file-id]').filter({hasText:'JD - Intern, SDET.pdf'});await expect(row.locator('.status')).toHaveText('Ready',{timeout:15000});
 await expect(cell(row)).toHaveText(['Career & placements','Job description']);
 await expect.poll(()=>api.records.get('catalog')!.value.orgs[0].spaces[0].docs.find((d:any)=>d.name==='JD - Intern, SDET.pdf')).toMatchObject({category:'Career & placements › Job description',categorySource:'auto'});
 await page.reload();await ready(page);await expect(cell(row)).toHaveText(['Career & placements','Job description']);
});

test('files uploaded before tagging pick up their category, in every workspace, without touching one set by hand',async({page})=>{
 const api=await mockApi(page,{categories:{'Alpha report.txt':'Education › Maths','Beta report.txt':'Education › Physics'}});
 const catalog=api.records.get('catalog')!.value;
 catalog.orgs[0].spaces[0].docs[1].category='My physics';                    // set by hand earlier
 catalog.orgs.push({id:'acme',name:'Acme',spaces:[{id:'acme-ws',name:'Organization workspace',folders:[],docs:[{id:'doc1',name:'Alpha report.txt',status:'Ready',folder:null}]}]});
 await page.goto('studio.html');await ready(page);
 await expect(page.locator('[data-category-doc="doc1"]')).toHaveText(/^Education\s*Maths$/);
 await expect(page.locator('[data-category-doc="doc2"]')).toHaveText('My physics');
 await expect.poll(()=>api.records.get('catalog')!.value.orgs[1].spaces[0].docs[0].category).toBe('Education › Maths');
});

test('a category changed or cleared by hand is never replaced by the automatic one',async({page})=>{
 const api=await mockApi(page,{categories:{'Alpha report.txt':'Education › Maths'}});
 await page.goto('studio.html');await ready(page);
 await expect(page.locator('[data-category-doc="doc1"]')).toHaveText(/^Education\s*Maths$/);
 await page.locator('[data-category-doc="doc1"]').click();await page.locator('#category-name').fill('');await page.getByRole('button',{name:'Save category',exact:true}).click();await expect(page.locator('#modal')).not.toBeVisible();
 await expect(page.locator('[data-category-doc="doc1"]')).toHaveText('Uncategorized');
 await page.reload();await ready(page);
 await expect(page.locator('[data-category-doc="doc1"]')).toHaveText('Uncategorized');
 expect(api.records.get('catalog')!.value.orgs[0].spaces[0].docs[0]).toMatchObject({category:'',categorySource:'user'});
});

test('the category filter offers each category on its own as well as each subcategory',async({page})=>{
 await mockApi(page,{categories:{'Alpha report.txt':'Education › Maths','Beta report.txt':'Education › Physics'}});
 await page.goto('studio.html');await ready(page);
 await expect(page.locator('#source-category option')).toHaveText(['All categories','Education','Education › Maths','Education › Physics']);
 await page.locator('#source-category').selectOption('Education');await expect(page.locator('[data-file-id]')).toHaveCount(2);
 await page.locator('#source-category').selectOption('Education › Physics');await expect(page.locator('[data-file-id]')).toHaveCount(1);
 await expect(page.locator('[data-file-id]')).toHaveAttribute('data-file-id','doc2');
});

test('an upload that is still processing shows a category loader, never Unfiled or Uncategorized, then its tag',async({page})=>{
 await mockApi(page,{jobRunningPolls:1,categories:{'Placement guide.pdf':'Career & placements › Placement material'}});
 await page.goto('studio.html');await ready(page);await upload(page,'Placement guide.pdf');
 const row=page.locator('[data-file-id]').filter({hasText:'Placement guide.pdf'}),status=row.locator('.status');
 for(const state of ['Queued','Processing']){
  await expect(status).toHaveText(state,{timeout:10000});
  await expect(row.locator('[data-category-doc].loading')).toHaveCount(1);
  await expect(row.locator('[data-category-doc]')).toHaveAttribute('aria-label','Categorizing… Set category for Placement guide.pdf');
  await expect(row.locator('.lx-type')).not.toContainText(/Unfiled|Uncategorized/);
 }
 await expect(status).toHaveText('Ready',{timeout:15000});
 await expect(row.locator('.loading')).toHaveCount(0);
 await expect(cell(row)).toHaveText(['Career & placements','Placement material']);
});

test('a ready file the server could not tag shows Uncategorized, not a loader that never ends',async({page})=>{
 await mockApi(page);
 await page.goto('studio.html');await ready(page);await upload(page,'Untaggable.pdf');
 const row=page.locator('[data-file-id]').filter({hasText:'Untaggable.pdf'});
 await expect(row.locator('.status')).toHaveText('Ready',{timeout:15000});
 await expect(row.locator('.loading')).toHaveCount(0);await expect(cell(row)).toHaveText(['Uncategorized']);
});

test('the category column is headed Category and shows no folder name',async({page})=>{
 const api=await mockApi(page,{categories:{'Alpha report.txt':'Education › Maths'}});
 const w=api.records.get('catalog')!.value.orgs[0].spaces[0];w.folders=[{id:'f1',name:'Thesis drafts'}];w.docs[0].folder='f1';
 await page.goto('studio.html');await ready(page);
 await expect(page.locator('.lx-head')).toContainText('Category');await expect(page.locator('.lx-head')).not.toContainText('Folder / category');
 await expect(page.locator('.lx-main .lx-type').filter({hasText:'Thesis drafts'})).toHaveCount(0);   // the folder's own row (#52) names itself once, not as a category
 await page.locator('.lx-folders [data-folder="f1"]').click();
 const row=page.locator('[data-file-id="doc1"]');await expect(row).toBeVisible();
 await expect(row.locator('.lx-type')).toHaveText(/^Education\s*Maths$/);
 await expect(page.locator('.lx-type').filter({hasText:/Thesis drafts|Unfiled/})).toHaveCount(0);
 await page.locator('[data-view="home"]').click();await expect(page.locator('[data-file-id="doc2"] .lx-type')).toHaveText('Uncategorized');
 await expect(page.locator('[data-file-id] .lx-type').filter({hasText:'Unfiled'})).toHaveCount(0);
});

test('the subcategory sits on its own line under the category; a hand-typed category is one line',async({page})=>{
 await mockApi(page,{categories:{'Alpha report.txt':'Education › Maths','Beta report.txt':'My physics'}});
 await page.goto('studio.html');await ready(page);
 const two=page.locator('[data-file-id="doc1"] [data-category-doc]'),one=page.locator('[data-file-id="doc2"] [data-category-doc]');
 const main=(await two.locator('.cat-main').boundingBox())!,sub=(await two.locator('.cat-sub').boundingBox())!;
 expect(sub.y).toBeGreaterThanOrEqual(main.y+main.height-1);expect(Math.abs(sub.x-main.x)).toBeLessThan(2);
 await expect(one.locator('.cat-sub')).toHaveCount(0);await expect(one).toHaveText('My physics');
 await two.click();await expect(page.locator('#category-name')).toHaveValue('Education › Maths');   // the stored value is unchanged
});

test('long categories never push the file list sideways on a phone',async({page})=>{
 await page.setViewportSize({width:390,height:844});
 await mockApi(page,{jobRunningPolls:1,categories:{'Alpha report.txt':'Government & public administration › Intergovernmental relations and policy','Beta report.txt':'Supercalifragilisticexpialidocious_category_without_any_spaces'}});
 await page.goto('studio.html');await ready(page);
 const overflow=()=>page.evaluate(()=>document.documentElement.scrollWidth-document.documentElement.clientWidth);
 await expect(page.locator('[data-file-id="doc1"] .cat-sub')).toBeVisible();expect(await overflow()).toBeLessThanOrEqual(0);
 await upload(page,'Placement guide.pdf');await expect(page.locator('[data-file-id] .loading')).toHaveCount(1);expect(await overflow()).toBeLessThanOrEqual(0);
 for(const id of ['doc1','doc2']){const box=(await page.locator(`[data-file-id="${id}"] [data-category-doc]`).boundingBox())!;expect(box.x+box.width).toBeLessThanOrEqual(390)}
});

test('a document whose categorization failed says so and can still be categorized by hand; one with nothing that fits stays Uncategorized',async({page})=>{
 const api=await mockApi(page,{categoryStates:{'Alpha report.txt':'failed','Beta report.txt':'uncategorized'}});
 await page.goto('studio.html');await ready(page);
 await expect(page.locator('[data-category-doc="doc1"]')).toHaveText(/Categorization failed\s*Retry available/);
 await expect(page.locator('[data-category-doc="doc2"]')).toHaveText('Uncategorized');
 await page.locator('[data-category-doc="doc1"]').click();await page.locator('#category-name').fill('Mine');await page.getByRole('button',{name:'Save category',exact:true}).click();await expect(page.locator('#modal')).not.toBeVisible();
 await expect(page.locator('[data-category-doc="doc1"]')).toHaveText('Mine');            // a hand-set category replaces the notice
 expect(JSON.stringify(api.records.get('catalog')!.value)).not.toContain('failed');        // the server's state is shown, never saved in the workspace record
});
