import {test,expect,Page} from '@playwright/test';
import {mockApi,signedIn} from './mock-api';
// Issues 4 and 7 (#10–#12, #16–#18) with the owner's decisions 8, 9 and 12.
test.beforeEach(async({page})=>{await signedIn(page)});
const open=async(page:Page)=>{await mockApi(page);await page.goto('studio.html?space=org');await expect(page.locator('#file-search')).toBeVisible();await expect(page.locator('[data-citely-loader]')).toHaveCount(0)};
const foot=(page:Page)=>page.locator('.lx-side-foot [data-menu="avatar"]');
const toSettings=async(page:Page)=>{await foot(page).click();await page.locator('.lx-account-menu [data-view="settings"]').click()};

test('Settings leaves the sidebar and is the first item of the profile menu',async({page})=>{
 await open(page);
 await expect(page.locator('.lx-tabs [data-view="settings"]')).toHaveCount(0);
 await foot(page).click();
 await expect(page.locator('.lx-account-menu [role="menuitem"]').first()).toContainText('Settings');
 await page.locator('.lx-account-menu [data-view="settings"]').click();
 await expect(page.getByRole('heading',{name:'Settings',exact:true})).toBeVisible();
 await expect(page.locator('.wtop .crumb')).toContainText('Settings');
});

test('the profile picture is larger and has no outer ring',async({page})=>{
 await open(page);
 const a=foot(page).locator('.lx-avatar'),b=(await a.boundingBox())!;
 expect(Math.round(b.width)).toBe(44);expect(Math.round(b.height)).toBe(44);
 const pic=(await a.locator(':scope > *').first().boundingBox())!;
 expect(Math.abs(pic.width-b.width)).toBeLessThanOrEqual(1);
 expect(await a.evaluate(e=>[getComputedStyle(e).boxShadow,getComputedStyle(e).borderTopWidth,getComputedStyle(e).paddingTop])).toEqual(['none','0px','0px']);
});

test('a click opens the menu; press-and-hold shows a large read-only picture',async({page})=>{
 await open(page);
 const a=foot(page).locator('.lx-avatar'),b=(await a.boundingBox())!;
 await page.mouse.move(b.x+b.width/2,b.y+b.height/2);await page.mouse.down();await page.waitForTimeout(650);await page.mouse.up();
 const m=page.locator('#modal');await expect(m.locator('.avatar-peek')).toBeVisible();
 expect((await m.locator('.avatar-peek').boundingBox())!.width).toBeGreaterThanOrEqual(200);
 await expect(page.locator('.lx-account-menu')).toHaveCount(0);
 await m.getByRole('button',{name:'Edit avatar'}).click();
 await expect(page.getByRole('heading',{name:'Settings',exact:true})).toBeVisible();
 await foot(page).click();await expect(page.locator('.lx-account-menu')).toBeVisible();await expect(m).not.toBeVisible();
});

test('Data & privacy: three aligned buttons that never overlap; no credits section',async({page})=>{
 await open(page);await toSettings(page);await page.locator('[data-settings-tab="Data & privacy"]').click();
 const acts=page.locator('.privacy-acts > *');await expect(acts).toHaveCount(3);
 await expect(acts.last()).toHaveText(/Privacy policy/);await expect(acts.last()).toHaveAttribute('href',/privacy/);
 const boxes=await acts.evaluateAll(es=>es.map(e=>{const r=e.getBoundingClientRect();return {l:r.left,r:r.right,t:r.top,h:r.height,btn:e.classList.contains('btn')}}));
 for(const x of boxes){expect(x.btn).toBe(true);expect(x.h).toBe(36);expect(Math.abs(x.t-boxes[0].t)).toBeLessThanOrEqual(1)}
 for(let i=1;i<3;i++)expect(boxes[i].l-boxes[i-1].r).toBeGreaterThanOrEqual(8);
 for(const d of await page.locator('.privacy-acts > * svg').evaluateAll(es=>es.map(s=>{const a=s.getBoundingClientRect(),p=s.parentElement!.getBoundingClientRect();return Math.abs((a.top+a.height/2)-(p.top+p.height/2))})))expect(d).toBeLessThanOrEqual(1);
 await expect(page.locator('main')).not.toContainText('Open-source credits');
});

test('saved portrait artwork fills the account card and the long-press picture', async ({page}) => {
 const api = await mockApi(page);
 api.records.get('catalog')!.value.profile = {avatar: {theme: 'micah', skin: 1, hairColor: 1, bg: 1, parts: {}}};
 await page.goto('studio.html?space=org');
 const button = foot(page);
 await button.click();
 const portrait = page.locator('.lx-account-card .rd-avatar');
 async function fits(frame: typeof portrait, minWidth: number) {
  const box = (await frame.boundingBox())!;
  const image = (await frame.locator(':scope > svg').boundingBox())!;
  expect(box.width).toBeGreaterThanOrEqual(minWidth);
  expect(Math.abs(image.width - box.width)).toBeLessThan(1);
  expect(Math.abs(image.height - box.height)).toBeLessThan(1);
 }
 await fits(portrait, 44);
 await expect(page.locator('.lx-account-card small')).toBeVisible();
 await expect(button.locator('small')).toHaveCount(0);
 await page.locator('[data-close-menus]').click({position:{x:800,y:80}});
 const box = (await button.locator('.lx-avatar').boundingBox())!;
 await page.mouse.move(box.x + box.width/2, box.y + box.height/2);
 await page.mouse.down();
 try { await expect(page.locator('.avatar-peek')).toBeVisible(); } finally { await page.mouse.up(); }
 await fits(page.locator('.avatar-peek .rd-avatar'), 240);
});

test('refresh keeps the personal settings section',async({page})=>{
 await open(page);await toSettings(page);await page.locator('[data-settings-tab="Appearance"]').click();
 await page.reload();await expect(page.locator('[data-settings-tab="Appearance"]')).toHaveAttribute('aria-selected','true');
});
