// Re-render demo frames from current, fictional product screenshots. Preserve the
// existing 45-second narration/music and caption timing; never patch old frames.
// Requires ffmpeg on PATH. Run capture-product-screenshots and build-demo-poster first.
import {chromium} from '@playwright/test';
import {readFile,writeFile,mkdtemp,copyFile,rm} from 'node:fs/promises';
import {tmpdir} from 'node:os';
import {join} from 'node:path';
import {fileURLToPath} from 'node:url';
import {spawnSync} from 'node:child_process';
const root=fileURLToPath(new URL('../public/',import.meta.url));
const scratch=await mkdtemp(join(tmpdir(),'citely-brand-film-'));
const seconds=s=>s.split(':').reduce((n,v)=>n*60+Number(v),0);
const vtt=await readFile(join(root,'citely-captions.vtt'),'utf8');
const captions=[...vtt.matchAll(/(\d\d:\d\d:\d\d\.\d+) --> (\d\d:\d\d:\d\d\.\d+)\n([^\n]+)/g)].map(m=>({start:seconds(m[1]),end:seconds(m[2]),text:m[3]}));
const scenes=[{start:0,file:'citely-demo-poster.jpg'},{start:11.8,file:'screenshots/library-dark.jpg'},{start:17.78,file:'screenshots/document-chat-dark.jpg'},{start:24.18,file:'screenshots/source-citation-dark.jpg'},{start:29.18,file:'screenshots/workspace-dark.jpg'},{start:34.82,file:'citely-demo-poster.jpg'}];
const images=new Map(await Promise.all(scenes.map(async s=>[s.file,'data:image/jpeg;base64,'+(await readFile(join(root,s.file))).toString('base64')])));
const boundaries=[...new Set([0,45,...scenes.map(s=>s.start),...captions.flatMap(c=>[c.start,c.end])])].sort((a,b)=>a-b);
const browser=await chromium.launch();
try{
  const page=await browser.newPage({viewport:{width:1920,height:1080},deviceScaleFactor:1});
  await page.setContent('<style>body{margin:0;background:#20201e}img{width:1920px;height:1080px;object-fit:contain}.caption{position:absolute;bottom:28px;left:50%;transform:translateX(-50%);padding:12px 24px;background:#111e;color:white;font:30px Arial,sans-serif;white-space:nowrap}.caption:empty{display:none}</style><img alt="Citely product preview"><div class="caption"></div>');
  let concat='';
  for(let i=0;i<boundaries.length-1;i++){
    const t=boundaries[i],scene=scenes.filter(s=>s.start<=t).at(-1),caption=captions.find(c=>c.start<=t&&t<c.end)?.text||'';
    await page.evaluate(({src,caption})=>{document.querySelector('img').src=src;document.querySelector('.caption').textContent=caption},{src:images.get(scene.file),caption});
    await page.locator('img').evaluate(el=>el.decode());
    await page.screenshot({path:join(scratch,`frame-${i}.png`)});
    concat+=`file 'frame-${i}.png'\nduration ${(boundaries[i+1]-t).toFixed(3)}\n`;
  }
  concat+=`file 'frame-${boundaries.length-2}.png'\n`;
  await writeFile(join(scratch,'frames.txt'),concat);
  const result=spawnSync('ffmpeg',['-y','-hide_banner','-loglevel','error','-f','concat','-safe','0','-i',join(scratch,'frames.txt'),'-i',join(root,'citely-product-demo.mp4'),'-map','0:v:0','-map','1:a:0','-c:v','libx264','-preset','medium','-crf','22','-pix_fmt','yuv420p','-r','30','-c:a','copy','-t','45','-movflags','+faststart',join(scratch,'demo.mp4')],{stdio:'inherit'});
  if(result.status!==0)throw Error('ffmpeg failed; existing demo was not replaced');
  await copyFile(join(scratch,'demo.mp4'),join(root,'citely-product-demo.mp4'));
}finally{await browser.close();await rm(scratch,{recursive:true,force:true});}
