import {test, expect, Page} from '@playwright/test';
import {mockApi, signedIn} from './mock-api';

// The conversation has the saved design's layout: from 768 px up the chat, the document and the notes sit side by side and fill the window
// (nothing left empty beside the document); on a phone the three are tabs (Ask, Document, Notes), one at a time. The page never scrolls sideways.
const visible = (page: Page, sel: string) => page.evaluate(s => { const e = document.querySelector(s); if (!e) return null; const b = e.getBoundingClientRect(); return b.width > 0 && b.height > 0 && getComputedStyle(e).visibility !== 'hidden' ? {left: Math.round(b.left), right: Math.round(b.right), width: Math.round(b.width)} : null; }, sel);

async function open(page: Page, width: number) {
  await signedIn(page);
  await mockApi(page);
  await page.setViewportSize({width, height: 760});
  await page.goto('studio.html?desk=doc1&space=org');
  await expect(page.locator('.pdesk')).toBeVisible();
  await expect(page.locator('.dx-doc')).toBeAttached();
}
const WIDTHS = [2560, 1920, 1470, 1300, 1201, 1176, 1100, 1000, 900, 861, 800, 768, 767, 700, 601, 500, 390];
for (const width of WIDTHS) {
  test(`${width}px: the panels fill the window and the page never scrolls sideways`, async ({page}) => {
    await open(page, width);
    expect(await page.evaluate(() => document.documentElement.scrollWidth > innerWidth + 1), 'page scrolls sideways').toBe(false);
    if (width >= 768) {
      const [chat, doc, notes] = [await visible(page, '.dx-chat'), await visible(page, '.dx-doc'), await visible(page, '.dx-notes')];
      expect(chat && doc && notes, 'all three panels are shown').toBeTruthy();
      expect(doc!.left).toBeGreaterThanOrEqual(chat!.right - 1);
      expect(notes!.left).toBeGreaterThanOrEqual(doc!.right - 1);
      expect(width - notes!.right, 'strip right of the notes').toBeLessThanOrEqual(2);
      await expect(page.locator('.ptabs')).toBeHidden();
    } else {
      await expect(page.locator('.ptabs')).toBeVisible();
      for (const [tab, panel] of [['chat', '.dx-chat'], ['doc', '.dx-doc'], ['notes', '.dx-notes']] as const) {
        await page.locator(`[data-pane-tab="${tab}"]`).click();
        await expect(page.locator(`[data-pane-tab="${tab}"]`)).toHaveAttribute('aria-selected', 'true');
        expect(await visible(page, panel), `${tab} panel is shown`).toBeTruthy();
        for (const other of ['.dx-chat', '.dx-doc', '.dx-notes'].filter(x => x !== panel)) expect(await visible(page, other), `${other} is hidden while ${tab} shows`).toBeNull();
        expect(await page.evaluate(() => document.documentElement.scrollWidth > innerWidth + 1)).toBe(false);
      }
    }
  });
}
