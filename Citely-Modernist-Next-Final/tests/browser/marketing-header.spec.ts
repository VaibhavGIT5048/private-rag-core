import {test,expect} from '@playwright/test';
for(const width of [1440,768,390,320]) test(`Original+ navigation and theme at ${width}px`,async({page,baseURL})=>{
 await page.setViewportSize({width,height:900});
 for(const route of ['', 'blog/','about/','documentation/','features/source-citations/']){
  await page.goto(new URL(route,baseURL!).href);
  const header=page.locator('.public-nav'); await expect(header).toHaveCount(1);
  await expect(header.getByRole('link',{name:'Sign up',exact:true})).toBeInViewport();
  const before=await page.locator('html').getAttribute('data-theme');
  await header.locator('.mode-switch').click();
  await expect(page.locator('html')).toHaveAttribute('data-theme',before==='dark'?'light':'dark');
  await page.reload();await expect(page.locator('html')).toHaveAttribute('data-theme',before==='dark'?'light':'dark');
  if(await header.getByRole('button',{name:'Toggle navigation'}).isVisible())await header.getByRole('button',{name:'Toggle navigation'}).click();
  await expect(header.getByRole('link',{name:'Journal',exact:true})).toBeVisible();
  expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1)).toBe(true);
 }
 await page.locator('.public-nav').getByRole('link',{name:'Journal',exact:true}).click();await expect(page).toHaveURL(/\/blog\/$/);
});
