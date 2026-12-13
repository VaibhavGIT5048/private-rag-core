import {test,expect,Page} from '@playwright/test';
import {mockApi,signedIn} from './mock-api';
// Owner, 2026-12-01: every kept citation shows its file and its folder as tags, and a tag (or the filter) shows only that file's or
// folder's citations. The tags come from the library the page already has (one owner: the catalog); nothing new is stored.
test.beforeEach(async({page})=>{await signedIn(page)});
const kept=(id:string,doc:string,quote:string)=>({id,kind:'citation',document_id:doc,conversation_id:'org:'+doc,workspace_id:'org',citation_id:'c-'+id,page_number:1,quote,page_char_start:0,page_char_end:quote.length,extraction_version:'v1',created_at:'2026-11-30T10:00:00Z'});
const open=async(page:Page)=>{
 const api=await mockApi(page,{annotations:{'org:doc1':[kept('k1','doc1','Page text'),kept('k3','doc1','Page')],'org:doc2':[kept('k2','doc2','text')]}});
 const space=api.records.get('catalog')!.value.orgs[0].spaces[0];space.folders.push({id:'f-inv',name:'Invoices'});space.docs.find((d:any)=>d.id==='doc1').folder='f-inv';
 await page.goto('studio.html?space=org');await expect(page.locator('[data-citely-loader]')).toHaveCount(0);
 await page.locator('[data-view="citations"]').click();return api;
};
const items=(page:Page)=>page.locator('.cites-list [data-cite-item]');

test('each kept citation shows its file and folder as tags',async({page})=>{
 await open(page);
 const inFolder=items(page).filter({hasText:'Page text'});
 await expect(inFolder.locator('.cite-tag.file')).toHaveText('Alpha report.txt');
 await expect(inFolder.locator('.cite-tag.folder')).toHaveText('Invoices');
 const loose=items(page).filter({hasText:/^“text”/});
 await expect(loose.locator('.cite-tag.file')).toHaveText('Beta report.txt');
 await expect(loose.locator('.cite-tag.folder')).toHaveCount(0);                          // a file in no folder has no folder tag
});

test('a tag shows only that folder’s or file’s citations, and the filter can be cleared',async({page})=>{
 await open(page);
 await items(page).filter({hasText:'Page text'}).locator('.cite-tag.folder').click();
 await expect(items(page)).toHaveCount(2);
 await expect(page.locator('.cites-filter .cite-tag.on')).toHaveText('Folder: Invoices');
 await page.getByRole('button',{name:'Show all kept citations'}).click();
 await expect(items(page)).toHaveCount(3);
 await page.getByLabel('Show kept citations from').selectOption({label:'File: Beta report.txt'});
 await expect(items(page)).toHaveCount(1);
 await expect(items(page).first()).toContainText('text');
 await expect(page.locator('.cites-count')).toHaveText('1 of 3');
});

test('in a document’s Citations tab the tags are there too, and one opens the Citations page filtered by it',async({page})=>{
 await mockApi(page,{annotations:{'org:doc1':[kept('k1','doc1','Page text')]}}).then(api=>{const s=api.records.get('catalog')!.value.orgs[0].spaces[0];s.folders.push({id:'f-inv',name:'Invoices'});s.docs.find((d:any)=>d.id==='doc1').folder='f-inv'});
 await page.goto('studio.html?space=org');await expect(page.locator('[data-citely-loader]')).toHaveCount(0);
 await page.locator('button.lx-name[data-open="doc1"]').click();
 await page.getByRole('tab',{name:/Citations/}).click();
 const card=page.locator('.kept-citation').first();
 await expect(card.locator('.cite-tag.file')).toHaveText('Alpha report.txt');
 await card.locator('.cite-tag.folder').click();
 await expect(page.locator('.cites-filter .cite-tag.on')).toHaveText('Folder: Invoices');
 await expect(items(page)).toHaveCount(1);
});

test('the filter looks like a control and the search icon sits beside the text, not on it',async({page})=>{
 await open(page);
 const select=page.getByLabel('Show kept citations from');
 expect(await select.evaluate(el=>getComputedStyle(el).borderTopStyle)).toBe('solid');
 const icon=await page.locator('.cites-list .search svg').boundingBox(),input=await page.locator('#cites-search').boundingBox();
 expect(icon!.x+icon!.width).toBeLessThanOrEqual(input!.x+1);
});

// CI, 2026-12-13: a click on a citation in the list can land on its tag. It filtered the list but left another citation selected, so
// "Open in document" opened the wrong passage. A tag inside a citation filters and selects that citation.
test('clicking the tag of a citation that is not selected filters by it and selects that citation',async({page})=>{
 await open(page);
 const first=items(page).first(),other=items(page).filter({hasText:/^“Page”/});
 await expect(first).toHaveAttribute('aria-selected','true');
 await expect(other).toHaveAttribute('aria-selected','false');
 await other.locator('.cite-tag.file').click();
 await expect(page.locator('.cites-filter .cite-tag.on')).toHaveText('File: Alpha report.txt');
 await expect(other).toHaveAttribute('aria-selected','true');
 await expect(page.locator('.cites-source')).toContainText('Page');
});
