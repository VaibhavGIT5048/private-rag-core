import {test,expect} from '@playwright/test';
import {mockApi,signedIn} from './mock-api';
// UI/UX Phase 1, Issue 8 (#19, #20). Dimensional slots: buddy Z1 = 44; lead gap S5 = 10; the name row is centred on the
// buddy's middle line; stack gap S3 = 8; the answer FILLs the row from the buddy's left edge (no margin column).
test.beforeEach(async({page})=>{await signedIn(page)});
test('the buddy and "Citely Assistant" share one centre line; the answer starts at the buddy and fills the width',async({page})=>{
 await mockApi(page);await page.goto('studio.html?space=org&desk=doc1');
 await expect(page.locator('[data-citely-loader]')).toHaveCount(0);await expect(page.locator('#paper-viewport')).toContainText('Page text of doc1');await expect(page.locator('#highlight-tool, [data-dx-pop="tools"]').first()).toBeVisible();await page.waitForTimeout(1500);
 const msg=page.locator('.m.citely').first();await expect(msg.locator('.chat-buddy')).toBeVisible();
 const b=(await msg.locator('.chat-buddy').boundingBox())!,who=(await msg.locator('.who').boundingBox())!,bubble=(await msg.locator('.bubble').boundingBox())!,list=(await page.locator('#messages').boundingBox())!;
 expect(Math.round(b.width)).toBe(44);expect(Math.round(b.height)).toBe(44);
 expect(Math.abs((who.y+who.height/2)-(b.y+b.height/2))).toBeLessThanOrEqual(1);
 expect(Math.abs(who.x-(b.x+b.width+10))).toBeLessThanOrEqual(1);
 expect(Math.abs(bubble.x-b.x)).toBeLessThanOrEqual(1);
 expect(Math.abs(bubble.y-(b.y+b.height+8))).toBeLessThanOrEqual(1);
 expect(bubble.x+bubble.width).toBeGreaterThanOrEqual(list.x+list.width-40);
});

// Issues 10, 13, 20, 22, 23 (#25–#29, #40, #45–#49): the chat screen's chrome.
const desk=async(page:any,id='doc1')=>{await mockApi(page);await page.goto(`studio.html?space=org&desk=${id}`);await expect(page.locator('[data-citely-loader]')).toHaveCount(0);await expect(page.locator('#paper-viewport')).toContainText(`Page text of ${id}`);await page.waitForTimeout(800)};

test('prompt chips: only "Explain this page"; the limit line is readable; the file name always shows',async({page})=>{
 await desk(page);
 await expect(page.locator('.prompt-suggestions button')).toHaveText([/^Explain this page$/]);
 await expect(page.locator('.dx-doc .dbar .dx-file .dx-fn')).toHaveText('Alpha report.txt');
 const why=page.locator('#q-why');if(await why.count())expect(parseFloat(await why.evaluate(e=>getComputedStyle(e).fontSize))).toBeGreaterThanOrEqual(13);
});

test('the rail logo is the original mark (black or white with the orange square), not a link; no folders button; a field guide button says Coming soon',async({page})=>{
 await desk(page);
 const rail=page.locator('.dx-rail');
 await expect(rail.locator('a.rail-brand')).toHaveCount(0);
 // the mark takes the text colour (black in light, white in dark) and keeps its orange square
 const mark=()=>rail.locator('.rail-brand').evaluate(e=>({body:getComputedStyle(e.querySelector('path')!).fill,square:getComputedStyle(e.querySelector('rect')!).fill}));
 expect(await mark()).toEqual({body:'rgb(22, 22, 22)',square:'rgb(235, 80, 61)'});
 await page.evaluate(()=>(window as any).setThemeChoice('dark'));
 await expect.poll(mark).toEqual({body:'rgb(237, 237, 234)',square:'rgb(235, 80, 61)'});
 await expect(rail.locator('[data-dx-home="folders"]')).toHaveCount(0);
 await rail.locator('[data-field-guide]').click();
 await expect(page.locator('#modal')).toContainText('Coming soon');
});

test('the gear opens quick settings over the chat; theme changes there; the chat stays open',async({page})=>{
 await desk(page);const url=page.url();
 await page.locator('.dx-rail [data-quick-settings]').click();
 const m=page.locator('#modal');await expect(m).toBeVisible();await expect(m.getByRole('heading',{name:'Quick settings'})).toBeVisible();
 await m.locator('[data-quick-theme="dark"]').click();
 await expect(page.locator('body')).toHaveAttribute('data-mode','dark');
 expect(page.url()).toBe(url);await expect(page.locator('#message-input')).toBeAttached();
});

test('the account menu has Settings on top and shows the saved avatar, not bare initials',async({page})=>{
 await desk(page);
 await expect(page.locator('.dx-rail .dx-avatar .lx-avatar')).toHaveCount(1);
 await page.locator('.dx-rail .dx-avatar').click();
 const items=page.locator('#dx-pop-account [role="menuitem"]');
 await expect(items.first()).toContainText('Settings');
 await expect(page.locator('#dx-pop-account .lx-avatar')).toHaveCount(1);
 await items.first().click();await expect(page.locator('#modal').getByRole('heading',{name:'Quick settings'})).toBeVisible();
});

test('leaving with unsaved changes asks in the app, never with the browser dialog',async({page})=>{
 let native=0;page.on('dialog',d=>{native++;void d.dismiss()});
 await desk(page);
 await page.locator('#message-input').fill('A question I have not sent yet');
 await page.locator('.dx-doc [data-page="1"]').click().catch(()=>{});
 await page.evaluate(()=>{(window as any).dirty=true});
 await page.evaluate('dirty=true;render()');
 await page.locator('.desk-back-home').click();
 const m=page.locator('#modal');await expect(m).toContainText('unsaved changes');
 await m.getByRole('button',{name:'Stay'}).click();await expect(m).not.toBeVisible();await expect(page.locator('#message-input')).toBeVisible();
 await page.locator('.desk-back-home').click();await m.getByRole('button',{name:'Leave without saving'}).click();
 await expect(page.locator('#file-search').first()).toBeVisible();
 expect(native).toBe(0);
});

// Issue 10 (#23, #24): each pane edge shows a collapse pill on hover and can be dragged to resize; the document keeps at
// least 360 px; sizes are remembered; the edge works from the keyboard too.
test('pane edges: hover pill collapses and reopens; drag resizes and is remembered; keyboard resizes',async({page})=>{
 await desk(page);
 const chat=page.locator('.dx-chat'),edge=page.locator('.dx-edge[data-edge="left"]'),pill=edge.locator('.dx-edge-pill');
 const w0=(await chat.boundingBox())!.width;expect(Math.round(w0)).toBe(400);
 await edge.hover();await expect.poll(()=>pill.evaluate(e=>getComputedStyle(e).opacity)).toBe('1');
 await pill.click();await expect.poll(async()=>Math.round((await chat.boundingBox())?.width??0)).toBeLessThanOrEqual(1);
 await edge.hover();await pill.click();await expect.poll(async()=>Math.round((await chat.boundingBox())!.width)).toBe(400);
 const e=(await edge.boundingBox())!;
 await page.mouse.move(e.x+e.width/2,e.y+e.height*0.85);await page.mouse.down();await page.mouse.move(e.x+e.width/2+120,e.y+e.height*0.85,{steps:6});await page.mouse.up();
 await expect.poll(async()=>Math.round((await chat.boundingBox())!.width)).toBe(520);
 await page.reload();await expect(page.locator('#paper-viewport')).toContainText('Page text of doc1');
 expect(Math.round((await page.locator('.dx-chat').boundingBox())!.width)).toBe(520);
 await page.locator('.dx-edge[data-edge="left"]').focus();await page.keyboard.press('ArrowLeft');
 await expect.poll(async()=>Math.round((await page.locator('.dx-chat').boundingBox())!.width)).toBe(504);
 const right=page.locator('.dx-edge[data-edge="right"]'),r=(await right.boundingBox())!;
 await page.mouse.move(r.x+r.width/2,r.y+r.height*0.85);await page.mouse.down();await page.mouse.move(r.x-900,r.y+r.height*0.85,{steps:8});await page.mouse.up();
 expect(Math.round((await page.locator('.dx-doc').boundingBox())!.width)).toBeGreaterThanOrEqual(360);
});
