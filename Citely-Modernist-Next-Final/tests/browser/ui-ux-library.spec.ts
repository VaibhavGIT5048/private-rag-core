import {test,expect,Page} from '@playwright/test';
import {mockApi,signedIn} from './mock-api';
// UI/UX Phase 1, Issues 1–3 (#1–#9): Library, Overview, Folders and Collections lose the hero block;
// the breadcrumb is the page title; New folder and Upload live in the quick-action bar; grid cards keep their gaps.
test.beforeEach(async({page})=>{await signedIn(page)});

async function open(page:Page,view:string){
 await mockApi(page);await page.goto('studio.html');await expect(page.locator('[data-citely-loader]')).toHaveCount(0);
 await page.locator(`[data-view="${view}"]`).first().click();
}
const box=async(page:Page,sel:string)=>(await page.locator(sel).first().boundingBox())!;

for(const [view,crumb] of [['home','Library'],['overview','Overview'],['folders','Folders'],['collections','Collections']] as const){
 test(`${view}: no hero block, the breadcrumb is the page heading`,async({page})=>{
  await open(page,view);
  await expect(page.locator('.original-workspace-heading')).toHaveCount(0);
  const h1=page.getByRole('heading',{level:1});
  await expect(h1).toHaveCount(1);await expect(h1).toHaveText(`My workspace / ${crumb}`);
  expect(parseFloat(await h1.evaluate(e=>getComputedStyle(e).fontSize))).toBeGreaterThanOrEqual(18);
 });
}

for(const view of ['home','overview'] as const){
 test(`${view}: New folder and Upload sit in one aligned quick-action bar`,async({page})=>{
  await open(page,view);
  const bar=page.locator('.tools.lx-toolbar');
  await expect(bar.locator('[data-new-folder]')).toBeVisible();await expect(bar.locator('[data-upload]')).toBeVisible();
  // one row at 1440 px: every control shares the bar's vertical centre and the 36 px control height
  const controls=bar.locator(':scope > label, :scope > button, :scope > .vtoggle, :scope > .lx-bar-actions > *');
  const boxes=await controls.evaluateAll(es=>es.map(e=>{const r=e.getBoundingClientRect();return {c:r.top+r.height/2,h:r.height}}));
  expect(boxes.length).toBeGreaterThan(6);
  for(const b of boxes)expect(Math.abs(b.c-boxes[0].c)).toBeLessThanOrEqual(1);
  for(const b of boxes.filter(b=>b.h>30))expect(b.h).toBe(36);
  // search and category fill the row: the last control ends at the bar's inner right edge
  const bb=await box(page,'.tools.lx-toolbar'),last=await controls.last().boundingBox();
  expect(bb.x+bb.width-(last!.x+last!.width)).toBeLessThanOrEqual(13);
  expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);
 });
}

test('Clear filters stays quiet until a filter is set',async({page})=>{
 await open(page,'home');
 const clear=page.locator('[data-clear-filters]');
 await expect(clear).toHaveAttribute('aria-disabled','true');
 await page.locator('#source-type').selectOption('TXT');
 await expect(clear).not.toHaveAttribute('aria-disabled','true');
 await clear.click();await expect(clear).toHaveAttribute('aria-disabled','true');
});

test('Library root no longer repeats "Your library" in the results line',async({page})=>{
 await open(page,'home');
 await expect(page.locator('.results-line')).toContainText('2 sources');
 await expect(page.locator('.results-line')).not.toContainText('Your library');
});

test('grid view: cards keep a 16 px gap and the footer never collides',async({page})=>{
 await open(page,'home');await page.locator('[data-fileview="grid"]').click();
 const cards=await page.locator('.gcard').evaluateAll(es=>es.map(e=>e.getBoundingClientRect().toJSON()));
 expect(cards.length).toBe(2);
 expect(cards[1].left-cards[0].right).toBeGreaterThanOrEqual(16);
 for(const c of await page.locator('.gcard .gfoot').evaluateAll(fs=>fs.map(f=>{const s=f.querySelector('.st')!.getBoundingClientRect(),a=f.querySelector('.racts')!.getBoundingClientRect();return a.left-s.right})))
  expect(c).toBeGreaterThanOrEqual(8);
});
