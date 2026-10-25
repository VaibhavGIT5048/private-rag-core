import {test,expect} from '@playwright/test';
import {mockApi,signedIn} from './mock-api';
test.beforeEach(async({page})=>{await signedIn(page)});

// The server tags each upload ("Category › Subcategory"); the workspace shows it instead of "Uncategorized".
const ready=async(page:any)=>{await expect(page.locator('#file-search')).toBeVisible();await expect(page.locator('[data-citely-loader]')).toHaveCount(0)};

test('an upload shows the category the server tagged it with, and keeps it',async({page})=>{
 const api=await mockApi(page,{categories:{'JD - Intern, SDET.pdf':'Career & placements › Job description'}});
 await page.goto('studio.html');await ready(page);
 await page.locator('[data-upload]').first().click();
 await page.locator('#upload-input').setInputFiles({name:'JD - Intern, SDET.pdf',mimeType:'application/pdf',buffer:Buffer.from('%PDF-1.4 job description')});
 const row=page.locator('[data-file-id]').filter({hasText:'JD - Intern, SDET.pdf'});await expect(row.locator('.status')).toHaveText('Ready',{timeout:15000});
 await expect(row.locator('[data-category-doc]')).toHaveText('Career & placements › Job description');
 await expect.poll(()=>api.records.get('catalog')!.value.orgs[0].spaces[0].docs.find((d:any)=>d.name==='JD - Intern, SDET.pdf')).toMatchObject({category:'Career & placements › Job description',categorySource:'auto'});
 await page.reload();await ready(page);await expect(row.locator('[data-category-doc]')).toHaveText('Career & placements › Job description');
});

test('files uploaded before tagging pick up their category, in every workspace, without touching one set by hand',async({page})=>{
 const api=await mockApi(page,{categories:{'Alpha report.txt':'Education › Maths','Beta report.txt':'Education › Physics'}});
 const catalog=api.records.get('catalog')!.value;
 catalog.orgs[0].spaces[0].docs[1].category='My physics';                    // set by hand earlier
 catalog.orgs.push({id:'acme',name:'Acme',spaces:[{id:'acme-ws',name:'Organization workspace',folders:[],docs:[{id:'doc1',name:'Alpha report.txt',status:'Ready',folder:null}]}]});
 await page.goto('studio.html');await ready(page);
 await expect(page.locator('[data-category-doc="doc1"]')).toHaveText('Education › Maths');
 await expect(page.locator('[data-category-doc="doc2"]')).toHaveText('My physics');
 await expect.poll(()=>api.records.get('catalog')!.value.orgs[1].spaces[0].docs[0].category).toBe('Education › Maths');
});

test('a category changed or cleared by hand is never replaced by the automatic one',async({page})=>{
 const api=await mockApi(page,{categories:{'Alpha report.txt':'Education › Maths'}});
 await page.goto('studio.html');await ready(page);
 await expect(page.locator('[data-category-doc="doc1"]')).toHaveText('Education › Maths');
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
