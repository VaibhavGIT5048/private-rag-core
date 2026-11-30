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
