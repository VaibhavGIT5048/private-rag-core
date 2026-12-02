import {test,expect,Page} from '@playwright/test';
import {mockApi,signedIn} from './mock-api';
// UI/UX Phase 1, Issue 17 (#14, #37), decision 1 and Epic 04 T4.2.2/T4.2.3: the saved-citations workspace.
test.beforeEach(async({page})=>{await signedIn(page)});
const kept=(id:string,doc:string,page:number,quote:string,start:number)=>({id,kind:'citation',document_id:doc,conversation_id:'org:'+doc,workspace_id:'org',citation_id:'c-'+id,page_number:page,quote,page_char_start:start,page_char_end:start+quote.length,extraction_version:'v1',created_at:'2026-11-30T10:00:00Z'});
const open=async(page:Page)=>{
 const api=await mockApi(page,{annotations:{'org:doc1':[kept('k1','doc1',1,'Page text',0)],'org:doc2':[kept('k2','doc2',1,'text of doc2',5)]}});
 await page.goto('studio.html?space=org');await expect(page.locator('[data-citely-loader]')).toHaveCount(0);
 await page.locator('[data-view="citations"]').click();return api;
};

test('lists every kept citation in the workspace with its file, and shows the selected one in its page',async({page})=>{
 await open(page);
 await expect(page.getByRole('heading',{level:1})).toHaveText('My workspace / Citations');
 const items=page.locator('.cites-list [data-cite-item]');await expect(items).toHaveCount(2);
 await expect(items.first()).toContainText('Alpha report.txt');await expect(items.first()).toContainText('Page 1');
 await items.nth(1).click();
 const source=page.locator('.cites-source');
 await expect(source.locator('mark.cite-flash')).toHaveText('text of doc2');
 await expect(source).toContainText('Beta report.txt');
 await expect(source.getByRole('button',{name:'Open in document'})).toBeVisible();
});

test('bibliography: missing authors and dates are flagged, kept missing in IEEE, and the fields are saved',async({page})=>{
 const api=await open(page);
 await page.locator('.cites-list [data-cite-item]').first().click();
 const bib=page.locator('.cites-bib');
 await expect(bib.locator('.bib-missing')).toContainText(['Author','Year']);
 await expect(bib.locator('.bib-preview')).toContainText('"Alpha report," n.d.');
 await bib.getByLabel('Authors').fill('Ada Lovelace; Charles Babbage');await bib.getByLabel('Year').fill('1843');await bib.getByLabel('Title').fill('Notes on the Engine');
 await expect(bib.locator('.bib-preview')).toContainText('A. Lovelace and C. Babbage, "Notes on the Engine," 1843, p. 1.');
 await bib.getByLabel('Format').selectOption('bibtex');await expect(bib.locator('.bib-preview')).toContainText('author = {Ada Lovelace and Charles Babbage}');
 await bib.getByRole('button',{name:'Save details'}).click();
 await expect.poll(()=>api.records.get('bib:doc1')?.value?.year).toBe('1843');
});

test('Open in document opens the conversation at that passage',async({page})=>{
 await open(page);
 await page.locator('.cites-list [data-cite-item]').first().click();
 await page.locator('.cites-source').getByRole('button',{name:'Open in document'}).click();
 await expect(page.locator('.doc-title')).toContainText('Alpha report.txt');
 await expect(page.locator('#paper-viewport .current-citation')).toHaveText('Page text');
});

test('no kept citations: a clear empty state with what to do',async({page})=>{
 await mockApi(page);await page.goto('studio.html?space=org');await expect(page.locator('[data-citely-loader]')).toHaveCount(0);
 await page.locator('[data-view="citations"]').click();
 await expect(page.locator('.cites-empty')).toContainText('Keep citations');
});
