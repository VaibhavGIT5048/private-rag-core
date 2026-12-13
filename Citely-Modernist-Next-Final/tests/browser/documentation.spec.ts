import {test,expect} from '@playwright/test';
const base=()=>new URL(test.info().project.use.baseURL!).pathname;
test('workspace CTA enters the existing authenticated workspace',async({page})=>{
 await page.goto('');await expect(page.getByRole('link',{name:'Explore the workspace'})).toHaveAttribute('href',base()+'home/');
});
test('documentation search, guides and theme work on mobile',async({page})=>{
 await page.setViewportSize({width:390,height:844});await page.goto('documentation/');
 await expect(page.getByRole('heading',{name:'Understand the product. Follow the evidence.'})).toBeVisible();
 await expect(page.locator('.poster-piece')).toHaveCount(16);
 await page.getByRole('textbox',{name:'Search documentation'}).fill('ingestion');
 await page.locator('aside').getByRole('link',{name:'Documents & ingestion'}).click();
 await expect(page).toHaveURL(/documentation\/ingestion-pipeline\/$/);
 await expect(page.getByRole('heading',{name:'Documents & ingestion',exact:true})).toBeVisible();
 await page.getByRole('button',{name:'Switch to dark mode'}).click();await expect(page.locator('html')).toHaveAttribute('data-theme','dark');
});
test('all supplied posters load uncropped and open a keyboard-dismissable lightbox',async({page})=>{
 await page.goto('blog/');const posters=page.locator('.poster-piece img');await expect(posters).toHaveCount(16);
 for(const poster of await posters.all()){
  await poster.scrollIntoViewIfNeeded();await expect.poll(()=>poster.evaluate((img:HTMLImageElement)=>img.naturalWidth>0&&Math.abs(img.getBoundingClientRect().width/img.getBoundingClientRect().height-.8)<.01)).toBe(true);
 }
 await page.locator('.poster-piece').first().click();await expect(page.getByRole('dialog')).toBeVisible();
 await page.getByRole('button',{name:'Next poster'}).click();await expect(page.getByRole('dialog')).toContainText('Day 2');
 await page.keyboard.press('Escape');await expect(page.getByRole('dialog')).toHaveCount(0);
});
test('full demo retains a same-tab route back to Citely',async({page})=>{
 await page.addInitScript(()=>{try{localStorage.setItem('citely.tutorial.seen','1')}catch{}});await page.goto('demo.html');await page.locator('[data-menu="avatar"]').click();
 await expect(page.getByRole('link',{name:'Back to Citely'})).toHaveAttribute('href',base());
});
test('landing walks the demo to the cited passage and links the signed-in workspace',async({page})=>{
 await page.goto('');
 const demo = page.locator('.guided-demo');
 for (const name of ['Upload files','Customer research memo.docx','Open Customer research memo.docx','Customer findings','Open citation 1']) await demo.getByRole('button',{name,exact:true}).click();
 await expect(demo).toHaveAttribute('data-step','done');
 await expect(page.locator('.preview-open')).toHaveAttribute('href',base()+'home/');
});

test('the journal puts searchable guides before the posters', async ({page})=>{
  await page.goto('blog/');
  const search = page.getByRole('textbox',{name:'Search articles'});
  await search.fill('organization');
  await expect(page.locator('.poster-exhibition')).toHaveCount(0);
  await expect(page.locator('.article-card').first().locator('img')).toBeVisible();
  await page.locator('.article-card').first().click();
  await expect(page).toHaveURL(/blog\/organizations\/$/);
});

test('the story pictures name their files: the cash model and the Riverside budget', async ({page})=>{
  await page.goto('');
  await expect(page.locator('.story-scene[data-scene="calculations"] img.theme-light')).toHaveAttribute('alt', /Cash flow model\.xlsx/);
  await expect(page.locator('.story-scene[data-scene="team"] img.theme-light')).toHaveAttribute('alt', /\$310/);
});
