import {test,expect} from '@playwright/test';
for(const width of [1440,390])test(`Original+ film plays on request with captions at ${width}px`,async({page})=>{
 await page.setViewportSize({width,height:900});await page.goto('');const video=page.locator('#film video');await video.scrollIntoViewIfNeeded();
 await expect.poll(()=>video.evaluate((v:HTMLVideoElement)=>v.readyState)).toBeGreaterThanOrEqual(1);
 expect(await video.evaluate((v:HTMLVideoElement)=>v.duration)).toBeCloseTo(82,0);
 expect(await video.evaluate((v:HTMLVideoElement)=>({paused:v.paused,muted:v.muted,autoplay:v.autoplay,controls:v.controls,inline:v.playsInline}))).toEqual({paused:true,muted:false,autoplay:false,controls:true,inline:true});
 await expect(video.locator('track')).toHaveAttribute('src',/original\/citely-captions.vtt$/);
 await page.getByRole('button',{name:'Play film',exact:true}).click();await expect.poll(()=>video.evaluate((v:HTMLVideoElement)=>v.currentTime)).toBeGreaterThan(.1);
 await page.getByRole('button',{name:'Pause film',exact:true}).click();expect(await video.evaluate((v:HTMLVideoElement)=>v.paused)).toBe(true);
 await page.getByText('Read the video transcript',{exact:true}).click();await expect(page.locator('.film-transcript')).toContainText('Every answer comes with its sources');
});
