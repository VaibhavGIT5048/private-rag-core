import {test, expect, Page} from '@playwright/test';
import {mockApi, signedIn} from './mock-api';

// The document view has a chat column, the document, and a Notes column. Up to 1200px wide (which a zoomed-in
// browser reaches: at 125% a 1470px window is 1176px to the page) Notes is a drawer that slides over the
// document, and the document must fill the window whenever the drawer is closed. A rule that kept the drawer in
// the layout left a 340px empty strip beside the document.
const TOGGLE = '[data-dx-panel=right]';
const edges = (page: Page) => page.evaluate(() => {
  const r = (s: string) => { const b = document.querySelector(s)!.getBoundingClientRect(); return {left: Math.round(b.left), right: Math.round(b.right), width: Math.round(b.width)}; };
  return {window: innerWidth, doc: r('.dx-doc'), notes: r('.dx-notes'), chat: document.querySelector('.dx-chat') ? r('.dx-chat') : null,
          rail: document.querySelector('.dx-rail') ? r('.dx-rail') : null, pageScrollsSideways: document.documentElement.scrollWidth > innerWidth + 1};
});

async function open(page: Page, width: number) {
  await signedIn(page);
  await mockApi(page);
  await page.setViewportSize({width, height: 760});
  await page.goto('studio.html?desk=doc1&space=org');
  await expect(page.locator('.dx-shell')).toBeVisible();
  await expect(page.locator('.dx-doc')).toBeVisible();
}

// Zooming in makes the page narrower in CSS pixels (125% turns 1470 into 1176, 200% into 735), zooming out makes it
// wider; phones and big monitors sit at the ends. Both panels have a narrow mode: Notes up to 1200, chat up to 860.
const WIDTHS = [2560, 1920, 1470, 1300, 1201, 1200, 1176, 1100, 1000, 900, 861, 860, 800, 700, 601, 600, 500, 390];
const gapRight = async (page: Page) => { const e = await edges(page); return e.window - e.doc.right; };
const gapLeft = async (page: Page) => { const e = await edges(page); return e.doc.left - (e.rail?.right ?? 0); };

for (const width of WIDTHS) {
  const notesDrawer = width <= 1200, chatDrawer = width <= 860;
  test(`${width}px: nothing is left empty beside the document, and the page never scrolls sideways`, async ({page}) => {
    await open(page, width);
    // Both drawers start closed, so the document spans from the icon rail to the window edge.
    let e = await edges(page);
    expect(e.pageScrollsSideways, 'page scrolls sideways').toBe(false);
    if (notesDrawer) expect(e.window - e.doc.right, 'strip right of the document, Notes drawer closed').toBeLessThanOrEqual(2);
    if (chatDrawer) expect(await gapLeft(page), 'strip left of the document, chat drawer closed').toBeLessThanOrEqual(2);

    if (notesDrawer) {
      const closedWidth = e.doc.width;
      await page.locator(TOGGLE).first().click();
      await expect.poll(async () => (await edges(page)).notes.right).toBeLessThanOrEqual(width + 1);
      e = await edges(page);
      expect(e.notes.left, 'drawer starts inside the window').toBeGreaterThanOrEqual(-1);
      expect(e.doc.width, 'the open drawer does not squeeze the document').toBe(closedWidth);
      expect(e.pageScrollsSideways, 'page scrolls sideways with the drawer open').toBe(false);
      await page.locator(TOGGLE).first().click();
      await expect.poll(() => gapRight(page)).toBeLessThanOrEqual(2);
    } else {
      expect((await edges(page)).notes.width, 'Notes is a column here').toBeGreaterThan(250);
      await page.locator(TOGGLE).first().click();                              // hide it: the document takes the space
      await expect.poll(() => gapRight(page)).toBeLessThanOrEqual(2);
      await page.locator(TOGGLE).first().click();                              // show it again
      await expect.poll(async () => (await edges(page)).notes.width).toBeGreaterThan(250);
    }
    // A button's hover tooltip can poke past the window edge while the pointer rests on it; that is not layout.
    await page.mouse.move(2, 400);
    await page.evaluate(() => (document.activeElement as HTMLElement | null)?.blur());
    await expect.poll(async () => (await edges(page)).pageScrollsSideways, 'page scrolls sideways at the end').toBe(false);
  });
}

test('a Notes width saved from a wide window does not leave a strip in a narrow one', async ({page}) => {
  await page.addInitScript(() => localStorage.setItem('citely-dx-w-right', '425'));
  await open(page, 1176);
  const e = await edges(page);
  expect(e.window - e.doc.right).toBeLessThanOrEqual(2);
});
