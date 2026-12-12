import {test,expect} from '@playwright/test';
for(const width of [1440,390])test(`Original+ film plays on request with captions at ${width}px`,async({page})=>{
 await page.setViewportSize({width,height:900});await page.goto('');const video=page.locator('#film video');await video.scrollIntoViewIfNeeded();
 await expect.poll(()=>video.evaluate((v:HTMLVideoElement)=>v.readyState)).toBeGreaterThanOrEqual(1);
 expect(await video.evaluate((v:HTMLVideoElement)=>v.duration)).toBeCloseTo(90,0);
 expect(await video.evaluate((v:HTMLVideoElement)=>({paused:v.paused,muted:v.muted,autoplay:v.autoplay,controls:v.controls,inline:v.playsInline}))).toEqual({paused:true,muted:false,autoplay:false,controls:true,inline:true});
 await expect(video.locator('track')).toHaveAttribute('src',/original\/citely-captions.vtt$/);
 await page.getByRole('button',{name:'Play film',exact:true}).click();await expect.poll(()=>video.evaluate((v:HTMLVideoElement)=>v.currentTime)).toBeGreaterThan(.1);
 await page.getByRole('button',{name:'Pause film',exact:true}).click();expect(await video.evaluate((v:HTMLVideoElement)=>v.paused)).toBe(true);
 await page.getByText('Read the visual description',{exact:true}).click();await expect(page.locator('.film-transcript')).toContainText('Riverside');
});

test('a missing film leaves a description and usable account links',async({page})=>{
  await page.route('**/citely-product-demo.mp4', route=>route.abort());
  await page.goto('');
  await expect(page.getByText('Playback failed.',{exact:false})).toBeVisible();
  await page.getByText('Read the visual description').click();
  await expect(page.locator('.film-transcript p')).toBeVisible();
  await page.locator('.public-nav').getByRole('link',{name:'Sign up'}).click();
  await expect(page).toHaveURL(/signin\/\?mode=signup$/);
});
