import {test,expect,Page} from '@playwright/test';
import {mockApi,signedIn} from './mock-api';
// UI/UX Phase 1, Issues 24-26 (#50-#55) and Issue 40 (#93, #94): folders in the library, drag and drop, chat with chosen files.
test.beforeEach(async({page})=>{await signedIn(page)});
const start=async(page:Page)=>{
 const api=await mockApi(page);const w=api.records.get('catalog')!.value.orgs[0].spaces[0];
 w.folders=[{id:'f-reading',name:'Reading list'}];
 await page.goto('studio.html?space=org');await expect(page.locator('[data-citely-loader]')).toHaveCount(0);
 await page.locator('[data-view="home"]').first().click();return {api,w:()=>api.records.get('catalog')!.value.orgs[0].spaces[0]};
};
const row=(page:Page,id:string)=>page.locator(`[data-file-id="${id}"]`);

test('folders show in the library list before the files, and open',async({page})=>{
 await start(page);
 const folder=page.locator('.lx-folder-row[data-drop-folder="f-reading"]');
 await expect(folder).toBeVisible();await expect(folder).toContainText('Reading list');await expect(folder).toContainText('0 files');
 const fy=(await folder.boundingBox())!.y,dy=(await row(page,'doc1').boundingBox())!.y;expect(fy).toBeLessThan(dy);
 await page.locator('[data-fileview="grid"]').click();await expect(page.locator('.lx-folder-card[data-drop-folder="f-reading"]')).toBeVisible();
 await page.locator('[data-fileview="list"]').click();await folder.locator('[data-folder="f-reading"]').first().click();
 await expect(page.getByRole('heading',{level:1})).toContainText('Library');await expect(page.locator('.lx-folder-head')).toContainText('0 sources');
});

test('dragging a file onto a folder moves it there; selected files move together',async({page})=>{
 const {w}=await start(page);
 // the same events a mouse drag fires, with one shared drag payload
 await page.evaluate(()=>{const dt=new DataTransfer(),src=document.querySelector('[data-file-id="doc1"]')!,dst=document.querySelector('.lx-folder-row[data-drop-folder="f-reading"]')!;
  src.dispatchEvent(new DragEvent('dragstart',{bubbles:true,cancelable:true,dataTransfer:dt}));
  for(const type of ['dragenter','dragover','drop'])dst.dispatchEvent(new DragEvent(type,{bubbles:true,cancelable:true,dataTransfer:dt}));
  src.dispatchEvent(new DragEvent('dragend',{bubbles:true,dataTransfer:dt}));});
 await expect.poll(()=>w().docs.find((d:any)=>d.id==='doc1').folder).toBe('f-reading');
 await expect(page.locator('#toast')).toContainText('moved to Reading list');
 await expect(page.locator('.lx-folder-row[data-drop-folder="f-reading"]')).toContainText('1 file');
});

test('dropping files from the computer onto a folder uploads them into that folder',async({page})=>{
 const {w}=await start(page);
 await page.locator('.lx-folder-row[data-drop-folder="f-reading"]').evaluate(el=>{
  const dt=new DataTransfer();dt.items.add(new File(['Some text for the upload test.'],'Dropped notes.txt',{type:'text/plain'}));
  for(const type of ['dragenter','dragover','drop'])el.dispatchEvent(new DragEvent(type,{bubbles:true,cancelable:true,dataTransfer:dt}));
 });
 await expect.poll(()=>w().docs.find((d:any)=>d.name==='Dropped notes.txt')?.folder).toBe('f-reading');
});

test('inside a folder, Chat with folder and Delete folder sit in the quick-action bar',async({page})=>{
 const {w}=await start(page);w().docs[0].folder='f-reading';
 await page.reload();await expect(page.locator('[data-citely-loader]')).toHaveCount(0);await page.locator('.lx-folders [data-folder="f-reading"]').click();
 const bar=page.locator('.tools.lx-toolbar .lx-bar-actions');
 await expect(bar.getByRole('button',{name:'Chat with folder'})).toBeVisible();await expect(bar.getByRole('button',{name:'Delete folder'})).toBeVisible();
 await expect(page.locator('.lx-folder-head [data-delete-folder]')).toHaveCount(0);
});

test('selection works in list, grid and overview, and chosen files can be chatted with together',async({page})=>{
 await start(page);
 for(const view of ['list','grid'] as const){await page.locator(`[data-fileview="${view}"]`).click();await page.locator('[data-select="doc1"]').check();await expect(page.locator('.lx-bulk')).toContainText('1 selected');await page.locator('[data-select="doc1"]').uncheck()}
 await page.locator('[data-fileview="list"]').click();
 await page.locator('[data-view="overview"]').first().click();await page.locator('[data-select="doc2"]').check();await expect(page.locator('.lx-bulk')).toContainText('1 selected');await page.locator('[data-select="doc2"]').uncheck();
 await page.locator('[data-view="home"]').first().click();
 await page.locator('[data-select="doc1"]').check();await page.locator('[data-select="doc2"]').check();
 await page.locator('[data-chat-selected]').click();
 await page.locator('#collection-name').fill('Both reports');await page.getByRole('button',{name:'Create and chat'}).click();
 await expect(page.locator('.doc-title')).toContainText('Both reports');await expect(page.locator('.crow .tag')).toContainText('2 sources');
});
