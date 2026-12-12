import {test,expect} from '@playwright/test';
test('journal search and category filtering use real routes',async({page})=>{
 const {articles}=await import('../../components/original-plus/data.mjs');
 await page.goto('blog/');await expect(page.locator('.article-card')).toHaveCount(articles.length);
 await page.getByRole('textbox',{name:'Search articles'}).fill('starting point');await expect(page.locator('.article-card')).toHaveCount(1);
 await page.locator('.article-card').click();await expect(page).toHaveURL(/blog\/verify-ai-answers\/$/);
 await expect(page.locator('article').getByRole('link',{name:'Sign in'})).toHaveAttribute('href',/signin\/$/);
 await page.goto('blog/?category=Guides');await expect(page.locator('.tabs button.active')).toHaveText('Guides');
});
test('mobile journal stays within the viewport',async({page})=>{
 await page.setViewportSize({width:390,height:900});await page.goto('blog/');
 const overflow=await page.evaluate(()=>Array.from(document.querySelectorAll('.original-plus *')).filter(el=>el.getBoundingClientRect().right>innerWidth+1).map(el=>({tag:el.tagName,cls:el.className,width:el.getBoundingClientRect().width,right:el.getBoundingClientRect().right})));expect(overflow).toEqual([]);
});
test('every supplied public route renders and internal links resolve',async({page,baseURL})=>{
 const {publicRoutes}=await import('../../components/original-plus/data.mjs');
 const errors:string[]=[];page.on('pageerror',error=>errors.push(error.message));
 const links=new Set<string>();const prefix=new URL(baseURL!).pathname;
 for(const route of publicRoutes){
  const response=await page.goto(new URL(route.replace(/^\//,''),baseURL!).href);expect(response?.status(),route).toBe(200);
  for(const href of await page.locator('a[href]').evaluateAll(nodes=>nodes.map(n=>(n as HTMLAnchorElement).href))){const url=new URL(href);if(url.origin===new URL(baseURL!).origin&&url.pathname.startsWith(prefix))links.add(url.origin+url.pathname);}
 }
 for(const url of links)expect((await page.request.get(url)).status(),url).toBe(200);
 expect(errors).toEqual([]);
});
