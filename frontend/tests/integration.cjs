// Browser contract checks use intercepted responses, never production sample data.
// PLAYWRIGHT_MODULE=/path/to/playwright node frontend/tests/integration.cjs
const {chromium}=require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const assert=require('node:assert/strict');
const base=process.env.PREVIEW_URL || 'http://127.0.0.1:4173/private-rag-core/dev';
const output=process.env.SCREENSHOT_DIR || 'docs/citely-screenshots';
const fs=require('node:fs');fs.mkdirSync(output,{recursive:true});
(async()=>{
 const browser=await chromium.launch({headless:true});
 const context=await browser.newContext({viewport:{width:1440,height:1000},colorScheme:'dark',reducedMotion:'reduce'});
 const page=await context.newPage();page.setDefaultTimeout(12000);page.on('console',m=>{if(m.type()==='error')console.error(m.text())});page.on('response',r=>{if(r.url().includes('/query'))console.log('query',r.status())});const errors=[];page.on('pageerror',e=>errors.push(e.message));
 const docs=[{id:'annual',filename:'Annual report 2025.pdf',pages:24,ingested_at:'2026-09-19T00:00:00Z'},{id:'cashflow',filename:'Cash flow statement.pdf',pages:12,ingested_at:'2026-09-19T00:00:00Z'}];
 const catalog={orgs:[{id:'acme',name:'Acme organization',spaces:[{id:'org',name:'Organization workspace',folders:[{id:'finance',name:'Finance report'}],docs:docs.map(d=>({id:d.id,name:d.filename,pages:d.pages,status:'Ready',folder:'finance',size:'2.4 MB',added:'Today'}))}]}]};
 const records=new Map([['catalog',{value:catalog,revision:1}]]);let queries=[];let authCalls=[];
 const token='e30.'+Buffer.from(JSON.stringify({exp:Math.floor(Date.now()/1000)+3600})).toString('base64url')+'.test';
 await context.route('https://rag-api-staging.*/**',async route=>{
  const req=route.request(),u=new URL(req.url()),path=decodeURIComponent(u.pathname);let data={};let status=200;
  if(path.startsWith('/auth/')){authCalls.push(path);data=path==='/auth/login'||path==='/auth/verify-otp'?{access_token:token,user_id:'test-owner',email:'review@example.com',privacy_policy_accepted:true}:{detail:'OK'};}
  else if(path==='/health')data={status:'ok'};
  else if(path.startsWith('/state/')){const key=path.slice(7);const old=records.get(key)||{value:null,revision:0};if(req.method()==='PUT'){const body=req.postDataJSON();if(body.revision!==old.revision){status=409;data={detail:'A newer version was saved elsewhere.'}}else{data={revision:old.revision+1,updated:new Date().toISOString()};records.set(key,{...data,value:body.value});}}else data=old;}
  else if(path==='/documents')data=docs;
  else if(path.endsWith('/history'))data=[];
  else if(path.endsWith('/pages'))data=Array.from({length:24},(_,i)=>({page:i+1,text:'Revenue increased by 24%, driven primarily by expansion within enterprise accounts. Enterprise customers represented 62% of total revenue.'}));
  else if(path==='/query'){const body=req.postDataJSON();queries.push(body);data={answer:'Revenue increased by 24%, supported by enterprise expansion.',sources:[{document_id:body.document_ids?.[0]||body.document_id,page:4,content:'Revenue increased by 24%',source:'Annual report 2025.pdf',chunk_id:1}],model:'test',request_id:'test'};}
  else if(path==='/ingest/async')data={job_id:'upload-1',status:'queued'};
  else if(path==='/ingest/jobs/upload-1'){const d={id:'uploaded',filename:'upload.txt',pages:1,ingested_at:new Date().toISOString()};if(!docs.some(x=>x.id===d.id))docs.push(d);data={status:'succeeded',result:{document_id:'uploaded',pages:1}};}
  else if(path!='/warmup')throw Error('Unexpected endpoint '+path);
  await route.fulfill({status,contentType:'application/json',body:JSON.stringify(data)});
 });
 async function go(path){await page.goto(base+path);await page.waitForTimeout(350);}
 async function shot(name){await page.screenshot({path:`${output}/${name}.png`,fullPage:true});assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth+1),false,`${name} overflows`);}
 for(const width of [1440,390]){
  await page.setViewportSize({width,height:1000});
  await go('/');await shot(`landing-${width}`);assert.equal(await page.locator('.site-header').count(),1);assert.equal(await page.locator('.connectivity').count(),0);
  await go('/signin/?mode=signin');await shot(`login-${width}`);await page.getByText('Back to better thinking.').waitFor();assert.equal(await page.locator('.site-header').count(),0);
  await go('/signin/?mode=signup');await shot(`signup-${width}`);await page.locator('#full-name').waitFor();
 }
 await page.setViewportSize({width:1440,height:1000});
 await page.locator('#full-name').fill('Review User');await page.locator('#email').fill('review@example.com');await page.locator('#password').fill('Test-password-123');await page.getByRole('button',{name:'Create account'}).click();await page.waitForURL('**/verify-email/**');
 await page.locator('#code').fill('123456');await page.getByRole('button',{name:'Verify and continue'}).click();await page.waitForURL('**/studio.html');await page.locator('.finder').waitFor();
 assert.equal(records.get('profile').value.name,'Review User');
 await shot('workspace-1440');
 await page.getByRole('button',{name:'New folder',exact:true}).click();await page.locator('#folder-name').fill('Research');await page.getByRole('button',{name:'Create folder',exact:true}).click();await page.getByRole('dialog').waitFor({state:'hidden'});assert.ok(records.get('catalog').value.orgs[0].spaces[0].folders.some(f=>f.name==='Research'));
 await page.locator('#file-search').fill('Annual');assert.equal(await page.locator('.file-row:not(.folder-row)').count(),1);await page.locator('#file-search').fill('');
 await page.getByRole('button',{name:'Grid view',exact:true}).click();assert.ok(await page.locator('.file-collection.grid').count());
 await page.locator('[data-upload]').first().click();await page.locator('#upload-input').setInputFiles({name:'upload.txt',mimeType:'text/plain',buffer:Buffer.from('A document for upload validation.')});await page.locator('[data-open="uploaded"]').first().waitFor({timeout:10000});await page.waitForFunction(()=>document.querySelector('[data-open="uploaded"]')?.closest('.file-row')?.textContent.includes('Ready'));
 await go('/studio.html?desk=annual&space=org');await page.locator('#message-input').fill('Summarize this report');await page.getByRole('button',{name:'Send message',exact:true}).click();await page.locator('.message.assistant').waitFor().catch(async e=>{console.log(await page.locator('#toast').textContent(),await page.locator('#messages').innerHTML());throw e;});await shot('document-chat-1440');
 await page.locator('#notes-editor').fill('Evidence to revisit.');await page.locator('#keep-citations').click();await page.locator('#save-changes').click();await page.waitForFunction(()=>document.querySelector('#save-state')?.textContent==='All changes saved');
 await page.reload();await page.locator('#notes-editor').waitFor();assert.equal(await page.locator('#notes-editor').inputValue(),'Evidence to revisit.');assert.ok(await page.locator('.highlight-card').count());
 await page.locator('[data-cite-message]').first().click();assert.equal(await page.evaluate(()=>currentPage),4);
 await page.locator('[data-page="1"]').click();assert.equal(await page.evaluate(()=>currentPage),5);
 await page.locator('[data-share]').first().click();await page.getByText('Public links and email sharing',{exact:false}).waitFor();await page.locator('[data-close]').click();
 await go('/studio.html?desk=finance&space=org');await page.locator('#message-input').fill('Compare these files');await page.getByRole('button',{name:'Send message',exact:true}).click();await page.locator('.message.assistant').waitFor().catch(async e=>{console.log(await page.locator('#toast').textContent(),await page.locator('#messages').innerHTML());throw e;});assert.deepEqual(queries.at(-1).document_ids,['cashflow']);await shot('folder-chat-1440');
 for(const [name,path] of [['workspace','/studio.html'],['document-chat','/studio.html?desk=annual&space=org'],['folder-chat','/studio.html?desk=finance&space=org']]){await page.setViewportSize({width:390,height:844});await go(path);await page.locator('.library-shell,.desk-shell').waitFor();await shot(`${name}-390`);}
 await page.locator('button[data-mode]').first().click();await go('/signin/');assert.equal(await page.locator('html').getAttribute('data-theme'),'light');await shot('login-light');
 for(const path of ['/verify-email/?email=review@example.com','/forgot-password/','/reset-password/?email=review@example.com&token=valid-test-reset-token','/privacy/']){await go(path);assert.ok(await page.locator('h1').count());}
 await go('/studio.html');await page.locator('[data-workspaces]').click();await page.locator('#account-signout').click();await page.waitForURL('**/signin/');assert.equal(await page.evaluate(()=>localStorage.getItem('rag.jwt')),null);
 await go('/studio.html');await page.waitForURL('**/signin/');
 await page.locator('#email').fill('review@example.com');await page.locator('#password').fill('Test-password-123');await page.locator('button[type=submit]').click();await page.waitForURL('**/studio.html');
 await go('/forgot-password/');await page.locator('#email').fill('review@example.com');await page.getByRole('button',{name:'Send reset link'}).click();await page.getByText('If an account can receive a reset email',{exact:false}).waitFor();
 await go('/reset-password/?email=review@example.com&token=valid-test-reset-token');await page.locator('#password').fill('Another-password-123');await page.locator('#confirm-password').fill('Another-password-123');await page.getByRole('button',{name:'Reset password',exact:true}).click();await page.waitForURL('**/signin/');
 for(const expected of ['/auth/signup','/auth/verify-otp','/auth/login','/auth/request-password-reset','/auth/reset-password'])assert.ok(authCalls.includes(expected));
 assert.deepEqual(errors,[]);console.log(JSON.stringify({result:'passed',authCalls,queries:queries.length,screenshots:fs.readdirSync(output).length,pageErrors:errors},null,2));await browser.close();
})().catch(e=>{console.error(e);process.exit(1)});
