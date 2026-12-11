// Personal organizations in the workspace page (Story A; docs/EPIC3-ORG-STORY-A-DESIGN.md, section 10).
// The server owns every fact: roles, the actions map with its reasons, seats, invitations. This file draws what the API answers,
// sends one request per deliberate action, and re-reads after every change. It loads before citely.js and shares its global scope
// (esc, $, $$, toast, modal, ico, logo, render, menu...); everything here runs only after citely.js has started.
const ORG={active:false,id:null,list:[],invites:[],failed:false,view:'general',reading:null,readText:null,
  ui:null,catalog:null,lib:null,libState:'idle',members:null,memState:'idle',allow:null,uploads:new Map(),inviteMsg:null,busy:new Set()};
const orgApi=()=>window.CitelyAPI.orgs, orgKit=()=>window.CitelyAPI.orgKit;
const curOrg=()=>ORG.list.find(o=>o.id===ORG.id);
const orgCan=a=>curOrg()?.actions?.[a]||{allowed:false,reason:null};
const orgIsOwner=()=>curOrg()?.role==='owner';
const orgSuspended=()=>curOrg()?.state==='suspended';
const orgArticle=r=>r==='editor'?'an editor':r==='owner'?'the owner':'a read-only member';
const orgWait=ms=>new Promise(r=>setTimeout(r,ms));
// The account's name is saved once on the server; the page shows what it answered (a cleared name falls back to the email's first part).
const orgApplyName=r=>{directory[0].hasName=!!r.name;directory[0].name=r.name||directory[0].email.split('@')[0]};
const orgWho=(name,email)=>orgKit().personLabel(name,email);
const orgPersonHTML=(name,email,extra='')=>{const w=orgWho(name,email);return `<strong>${esc(w.title)}${extra}</strong>${w.sub?`<small>${esc(w.sub)}</small>`:''}`};
// A read is tried up to three times when the server answers 5xx or nothing; a 4xx is an answer and is never repeated.
async function orgRead(fn,signal){let last;for(let i=0;i<3;i++){signal?.throwIfAborted();try{return await fn()}catch(e){last=e;if(signal?.aborted||e?.status&&e.status<500)throw e;if(i<2)await orgWait(250*(i+1))}}throw last}
// One action at a time per key: a double click or a second tab of the same flow is ignored while the first is on its way.
async function orgOnce(key,fn){if(ORG.busy.has(key))return;ORG.busy.add(key);try{return await fn()}finally{ORG.busy.delete(key)}}
function orgSetUrl(id){try{const u=new URL(location.href);id?u.searchParams.set('org',id):u.searchParams.delete('org');history.replaceState(history.state,'',u)}catch{}}
// History (#76 keeps library views in place): opening a file and changing workspace are steps, so Back undoes them.
// One new entry per step, holding where the step lands; the render after it fills in the rest of the address in place.
function orgPushPlace(org,file){try{const u=new URL(location.href);for(const [k,v] of [['org',org],['file',file]])v?u.searchParams.set(k,v):u.searchParams.delete(k);
  if(!org)for(const k of ['view','section','folder','collection','place'])u.searchParams.delete(k);
  if(u.href!==location.href)history.pushState({org:org||null,file:file||null,space:currentSpace},'',u)}catch{}}
// Back and Forward into an organization's address (citely.js routes here). Each step takes a number; a slower read from an
// earlier step that finishes later sees it is stale and draws nothing, so the page ends where the last step asked.
let orgNav=0;
async function orgFollowUrl(){
  const p=new URLSearchParams(location.search),org=p.get('org'),file=p.get('file'),mine=++orgNav;
  if(!ORG.list.some(o=>o.id===org)){orgSetUrl(ORG.active?ORG.id:null);toast('That organization is no longer available to you.');return}
  if(!ORG.active||ORG.id!==org){
    if(deskId){closeModal();resetDeskState();deskId=null}
    await orgEnter(org);
    if(mine!==orgNav)return;
  }
  if(file&&ORG.reading!==file){render();if(mine===orgNav)await orgOpen(file,{push:false});return}
  if(!file&&ORG.reading){OrgDesk.leave(true);ORG.reading=null;ORG.readText=null;ORG.ui.view='home';void orgLoadLibrary({loading:false}).then(()=>{if(mine===orgNav)render()})}
  menu=null;render();
}

async function orgLoad(){
  // The demo has no server, and an older server has no organization routes (404): neither has organizations to show.
  if(window.CitelyAPI.demo){ORG.list=[];ORG.invites=[];ORG.failed=false;return}
  try{const r=await orgRead(()=>orgApi().workspaces());ORG.list=(r.workspaces||[]).filter(w=>w.kind==='org');ORG.invites=r.invitations||[];ORG.failed=false}
  catch(e){ORG.list=[];ORG.invites=[];ORG.failed=e?.status!==404}
}
function orgUploads(id=ORG.id){
  if(!ORG.uploads.has(id))ORG.uploads.set(id,[]);
  return ORG.uploads.get(id);
}
// Files other members (or this person in another tab) are adding: the server lists live upload jobs with the library, so
// they show as "Reading" rows before they are ready. This tab's own uploads are already rows above, so their jobs are skipped.
function orgRemoteUploads(){
  const mine=new Set(orgUploads().map(u=>u.job?.job_id).filter(Boolean));
  return (ORG.remoteUploads||[]).filter(u=>!mine.has(u.id)).map(u=>({id:'upload-'+u.id,name:u.filename,status:'Reading',folder:null,orgId:ORG.id,remote:true,
    activity:{uploaded_by:{...u.uploaded_by,former:false}},uploadNote:`Being added by ${orgWho(u.uploaded_by?.name,u.uploaded_by?.email).title}`}));
}
const emptyOrgSpace={id:'org',name:'',docs:[],folders:[],collections:[]};
function orgSpace(){
  const w=ORG.catalog?.orgs[0]?.spaces[0]||emptyOrgSpace;
  return {...w,name:curOrg()?.name||'',docs:[...w.docs,...orgUploads(),...orgRemoteUploads()]};
}
function orgLoadLibrary(options){
  const id=ORG.id,ui=ORG.ui;
  if(!ui)return Promise.resolve(false);
  const previous=ui.catalogReads||Promise.resolve();
  const next=previous.then(()=>ORG.ui===ui&&orgFetchLibrary(id,ui,options));
  ui.catalogReads=next;
  return next;
}
async function orgFetchLibrary(id,ui,{loading=true,background=false}={}){
  const {signal}=ui.controller;
  if(loading)ORG.libState='loading';
  try{
    const [r,reply,details]=await orgRead(()=>Promise.all([
      orgApi().library(id,signal),window.CitelyAPI.catalog(id,signal),window.CitelyAPI.documents(id,signal)
    ]),signal);
    if(ORG.ui!==ui)return false;
    ORG.inactivity=r.inactivity||null;   // the server's warning (deadline, and whether this member holds Keep, Export and Delete now)
    if(reply.mode!=='server')throw Error('The organization catalog could not be read.');
    const docs=new Map((r.documents||[]).map(d=>[d.id,d]));
    const metadata=new Map(details.map(d=>[d.id,d]));
    for(const w of reply.catalog.orgs.flatMap(o=>o.spaces)){
      w.docs=w.docs.filter(d=>docs.has(d.id)).map(d=>{
        const info=metadata.get(d.id)||{};
        originalInfo.set(d.id,{has:!!info.has_original,compatible:info.original_compatible!==false});
        categoryStates.set(d.id,info.category_state);
        return {...d,orgId:id,activity:docs.get(d.id)};
      });
    }
    ORG.catalog=reply.catalog;ORG.lib=r.documents||[];ORG.remoteUploads=r.uploading||[];ORG.libState='ready';
    orgFastLibrary();
    return true;
  }catch(e){
    if(ORG.ui!==ui)return false;
    if(await orgGone(e))return false;
    if(background&&ORG.lib)return false;   // a live re-read that fails keeps the library on screen
    ORG.libState='failed';
    return false;
  }
}
async function orgLoadAllow(){
  const id=ORG.id,ui=ORG.ui;
  try{const allowance=await window.CitelyAPI.allowance(id,ui?.controller.signal);if(ORG.ui===ui)ORG.allow=allowance}
  catch{if(ORG.ui===ui)ORG.allow=null}
}
// A background re-read (#73) keeps the last good list when it fails; only a first read with nothing to show says it failed.
async function orgLoadMembers({background=false}={}){
  if(!background)ORG.memState='loading';
  try{ORG.members=await orgRead(()=>orgApi().members(ORG.id));ORG.memState='ready'}
  catch(e){if(await orgGone(e))return;if(!(background&&ORG.members))ORG.memState='failed'}
}
// A 404 on an organization route means it is closed or this person was removed: back to Personal, with the reason.
async function orgGone(e){
  if(e?.status!==404)return false;
  if(!ORG.active)return true;                          // another read already took us back and said why
  const name=curOrg()?.name||'That organization';
  orgLeaveView();await orgLoad();render();toast(`${name} is no longer available to you.`);return true;
}
function orgLeaveView(){OrgDesk.leave();ORG.ui?.controller.abort();ORG.active=false;ORG.id=null;ORG.reading=null;ORG.ui=null;ORG.catalog=null;ORG.lib=null;ORG.remoteUploads=[];ORG.members=null;ORG.allow=null;orgSetUrl(null);menu=null}
async function orgEnter(id){
  ORG.ui?.controller.abort();
  Object.assign(ORG,{active:true,id,view:'general',reading:null,readText:null,ui:{...makeLibraryUI(),view:'home',controller:new AbortController()},catalog:null,lib:null,remoteUploads:[],members:null,allow:null,inviteMsg:null,libState:'loading',memState:'idle'});
  if(matchMedia('(max-width:760px)').matches)sideCollapsed=true;
  orgSetUrl(id);
  if(orgSuspended())return;     // a suspended organization answers nothing but Leave
  await Promise.all([orgLoadLibrary(),orgLoadAllow()]);
}
// The workspace never waits for this list: it is read after the first draw, and the page is redrawn only if there is something to show.
const orgShown=()=>{if(ORG.list.length||ORG.invites.length||ORG.failed)render()};
async function orgBoot(){
  if(!window.CitelyAPI.orgs)return;
  orgStartLive();
  await orgLoad();
  const want=new URLSearchParams(location.search).get('org');
  if(!want)return;
  if(ORG.list.some(o=>o.id===want)){
    await orgEnter(want);
    if(ORG.id!==want||orgSuspended())return;
    restoreLibraryLocation();
    if(ORG.ui.view==='team')selectLibraryView('team');
    const file=params.get('file');
    if(file)await orgOpen(file,{push:false}); // orgOpen also verifies current workspace membership of the file.
  }
  else if(!ORG.failed){orgSetUrl(null);toast('That organization is no longer available to you.')}
}
// A page change the person asked for: the Citely loader over the work, the new page drawn behind it, then the loader lifts.
async function orgPageChange(work){
  const loader=window.CitelyAPI.loader?.show?.('workspace');
  try{await work();menu=null;render();loader?.ready()}catch(e){loader?.cancel();throw e}
}

// ---- the switcher ----
// An uploaded logo is a protected image: fetched once per organization and version with the session, then drawn from a blob address (the CSP allows blob: images).
const logoUrls=new Map();
function hydrateLogos(){
  $$('[data-org-logo]:not([data-logo-state]),[data-invite-logo]:not([data-logo-state])').forEach(el=>{
    const invite=el.dataset.inviteLogo,id=invite||el.dataset.orgLogo,key=(invite?'i:':'o:')+id+':'+el.dataset.logoV;
    const show=url=>{el.style.backgroundImage=`url("${url}")`;el.style.backgroundSize='cover';el.style.backgroundPosition='center';el.textContent='';el.dataset.logoState='done'};
    if(logoUrls.has(key))return show(logoUrls.get(key));
    el.dataset.logoState='loading';
    (invite?orgApi().invitationLogo(id):orgApi().logo(id)).then(blob=>{const url=URL.createObjectURL(blob);logoUrls.set(key,url);show(url)}).catch(()=>{el.dataset.logoState='failed'});   // the initials stay as the visible fallback
  });
}
function orgMenuHTML(){
  if(!window.CitelyAPI.orgs)return '';
  const rows=ORG.list.map(o=>`<button class="mi lx-mi" role="menuitem" data-org-switch="${esc(o.id)}">${RD.orgIcon(o.icon,30,o.name,o.id)}<span class="t lx-mi-text"><strong>${esc(o.name)}</strong><small>Organization · ${esc(orgKit().roleWord(o.role))}</small></span>${ORG.active&&ORG.id===o.id?`<span class="lx-current" aria-label="Current">${RD.ico('check','i i-sm')}</span>`:''}</button>`).join('');
  const invites=ORG.invites.map(i=>`<div class="inv org-invite"><div class="ncard-head">${RD.orgIcon(i.icon,30,i.org_name,'',i.id)}<div class="nm"><strong>${esc(i.org_name)}</strong><small>Invited by ${esc(i.invited_by_name||i.invited_by||'someone')} · ${esc(orgKit().expiresText(i.expires_at))}</small></div></div><div class="row org-invite-actions"><button class="btn sm primary" data-inv-accept="${esc(i.id)}">Accept</button><button class="btn sm" data-inv-decline="${esc(i.id)}">Decline</button></div></div>`).join('');
  const failed=ORG.failed?`<div class="org-load-failed" role="alert"><span>Your organizations could not be loaded.</span><button class="text-button" data-orgs-retry>Try again</button></div>`:'';
  return `<hr class="lx-menu-rule"><div class="lx-menu-group org-menu">${ORG.list.length||invites||ORG.failed?'<div class="lbl lx-menu-label"><span>Organizations</span></div>':''}${rows}${invites}${failed}</div>`;
}

// ---- the page ----
function orgSuspendedHTML(){
  const o=curOrg();
  return `<section class="org-page org-suspended" data-org-page="suspended"><header class="original-workspace-heading"><div><span class="eyebrow">ORGANIZATION</span><h1>${esc(o.name)} is suspended</h1><p class="ws-lede">Citely has suspended this organization, so its files cannot be opened for now. You can leave it, or wait for the suspension to be lifted. Questions? Write to <a href="mailto:hello@citelyapp.tech">hello@citelyapp.tech</a>.</p></div></header>${orgCan('leave_organization').allowed&&!orgIsOwner()?'<div class="org-leave"><button class="button danger" data-org-leave>Leave organization</button></div>':''}</section>`;
}
function orgMainHTML(){
  const {view}=ORG.ui;
  if(orgSuspended())return orgSuspendedHTML();
  if(ORG.reading)return orgReaderHTML();
  if(view==='team')return orgTeamHTML();
  if(view==='settings')return orgSettingsHTML();
  // #66 kept citations come from the group chat, which editors and the owner use
  if(view==='citations')return curOrg().role==='reader'?'<div class="cites"><div class="cites-empty"><h3>No citations here</h3><p>Kept citations come from the group chat, which editors and the owner use.</p></div></div>':citationsPageHTML();
  if(ORG.libState==='failed')return `<section class="org-page" data-org-page="library"><div class="org-failed" role="alert"><p>The library could not be loaded.</p><button class="button" data-org-retry>Try again</button></div></section>`;
  if(ORG.libState==='loading')return '<p class="org-muted" role="status">Loading library…</p>';
  const page=view==='home'?'library':view;
  const content=view==='overview'?overviewHTML():view==='folders'?foldersHTML():view==='collections'?collectionsHTML():filesHTML();
  return `${OrgExports.bannerHTML()}<section class="org-page org-library-page" data-org-page="${page}">${content}</section>`;
}
const orgDate=iso=>{const t=Date.parse(iso);return Number.isNaN(t)?'':new Date(t).toLocaleDateString([],{day:'numeric',month:'short',year:'numeric'})};
function orgAvatar(by,size=''){const k=orgKit();
  if(by&&!by.former&&by.avatar&&!by.avatar.initials&&window.RDAV?.valid(by.avatar))return `<span class="av pic org-av ${size}" aria-hidden="true">${RDAV.avatarHTML(by.avatar,size==='sm'?22:28,by.name||by.email||'')}</span>`;   // the saved picture; initials only when none is saved
  return orgAvatarClass(RD.personAv(k.colourOf(by?.id),by&&!by.former&&(by.name||by.email)?k.initialsOf(by.name||by.email):'–',size,!by||by.former||!(by.name||by.email)))}
const orgAvatarClass=html=>html.replace('class="av ','class="av org-av ')
function orgLimit(key){return ORG.allow?.[key]?.limit}
function orgUploadBlock(){
  const up=orgCan('upload');if(!up.allowed)return up.reason||'Only editors and the owner can upload.';
  const lim=orgLimit('documents');if(lim&&(ORG.lib||[]).length+orgUploads().filter(u=>u.status==='Queued'||u.status==='Reading').length>=lim)return `This organization holds ${lim} documents. Delete one to add another.`;
  return uploadBlock(ORG.allow)?.text||null;
}
function orgUploadHTML(){
  const why=orgUploadBlock();
  return why?`<button class="btn primary org-upload-locked" type="button" aria-disabled="true" aria-describedby="org-upload-why">${RD.ico('upload')}Upload files</button><p class="blocked-note" id="org-upload-why" role="status">${RD.ico('lock')}<span>${esc(why)}</span></p>`
    :`<button class="btn primary" type="button" data-org-upload>${RD.ico('upload')}Upload files</button>`;
}
function orgDeleteLock(d){return orgKit().deleteLock(orgCan('delete_document'),d,directory[0].id)}
function orgDocumentRows(){
  const uploading=[...orgUploads(),...orgRemoteUploads()].map(u=>`<tr class="org-row uploading"><td colspan="3">${esc(u.name)}${u.uploadNote?`<small>${esc(u.uploadNote)}</small>`:''}</td><td colspan="2">${u.status==='Failed'?esc(u.uploadError||'Failed'):'Reading'}</td></tr>`).join('');
  return uploading+(ORG.lib||[]).map(d=>{
    const lock=orgDeleteLock(d),by=d.uploaded_by||{},[type,color]=kindOf(d.filename);
    return `<tr class="org-row" data-doc-id="${esc(d.id)}">
      <td class="org-file"><span class="ext" style="background:${color}">${esc(type)}</span><button type="button" class="text-button org-name" data-org-open="${esc(d.id)}">${esc(d.filename)}</button></td>
      <td class="org-by">${by.former?'Former member':orgPersonHTML(by.name,by.email)}</td>
      <td class="org-date">${esc(orgDate(d.ingested_at))}</td><td><span class="tag">Ready</span></td>
      <td class="org-act">${lock.allowed?`<button type="button" class="btn sm danger" data-org-delete="${esc(d.id)}" aria-label="Delete ${esc(d.filename)}">${RD.ico('trash','i i-sm')}Delete</button>`:`<span class="row-lock">${RD.ico('lock','i i-sm')}${esc(lock.reason)}</span>`}</td></tr>`;
  }).join('');
}
function orgArrangeAttrs(){
  return ORG.active&&!orgCan('organize').allowed?'disabled aria-describedby="org-organize-why"':'';
}
function orgArrangeNote(){
  return orgArrangeAttrs()?`<p class="blocked-note" id="org-organize-why" role="status">${ico('lock')}<span>${esc(orgCan('organize').reason)}</span></p>`:'';
}
function orgBulkDeleteAttrs(selection){
  if(!ORG.active)return '';
  const blocked=orgSpace().docs.filter(d=>selection.has(d.id)).map(d=>orgDeleteLock(d.activity||{}));
  return blocked.length&&blocked.every(d=>!d.allowed)?`disabled title="${esc(blocked[0].reason)}"`:'';
}
function orgColumnsHTML(d){
  const owner=orgCan('view_activity').allowed;
  if(!d)return `<span>Category</span><span>Uploaded by</span>${owner?'<span>Last viewed (only you)</span>':'<span></span>'}<span>Status</span>`;
  const a=d.activity,by=a?.uploaded_by;
  return `<span class="cat lx-type original-source-labels">${categoryHTML(d)}</span><span class="fcell org-by">${by?orgAvatar(by,'sm'):''}<span class="t org-uploader">${by?(by.former?'<strong>Former member</strong>':orgPersonHTML(by.name,by.email)):'<strong>—</strong>'}</span></span>${owner?`<span class="cat org-viewed"><strong>${esc(a?orgKit().viewedText(a.last_viewed_at,a.last_viewer_name||a.last_viewer):'—')}</strong></span>`:'<span></span>'}`;
}
function orgRowDeleteHTML(d){
  if(d.status!=='Ready')return '';
  const lock=orgDeleteLock(d.activity||{});
  return lock.allowed?`<button class="ibtn sm icon-button row-delete" data-org-delete="${esc(d.id)}" aria-label="Delete ${esc(d.name)}" title="Delete ${esc(d.name)}">${RD.ico('trash')}</button>`:`<span class="row-lock">${RD.ico('lock','i i-sm')}<span>${esc(lock.reason)}</span></span>`;
}
function orgQuestionUsageHTML(rowClass){
  const a=ORG.allow;
  if(a?.scope!=='member'||!a.organization)return '';
  return [['Your questions',a.questions],['Organization questions',a.organization.questions]].flatMap(([label,windows])=>
    [[windows?.five_hour?'5-hour limit':'today',windows?.five_hour||windows?.day],['this week',windows?.week]].map(([period,meter])=>{
      if(!meter)return '';
      const used=meterPct(meter.used_percent);
      const value=pctText(used);
      return value?`<div class="${rowClass}"><span>${label} ${period}</span> <strong>${value}</strong></div>`:'';
    })).join('');
}
// The library's facts as quiet text in its results line (#57): documents against the limit, your role, and the delete rule.
function orgFactsHTML(){
  const o=curOrg(),del=orgCan('delete_document'),n=(ORG.lib||[]).length,lim=orgLimit('documents');
  const note=del.allowed?(del.reason||'You can delete any file.'):(del.reason||'');
  return `<span class="org-chip">${lim?`${n} of ${lim} documents`:`${n} ${n===1?'document':'documents'}`}</span><span class="org-chip owner">${orgIsOwner()?'You are the owner':esc(orgKit().roleWord(o.role))}</span>${note?`<small class="ws-lede">${esc(note)}</small>`:''}`;
}
function orgEmptyHTML(){
  return `<div class="empty lx-empty org-empty"><span class="eglyph">${RD.ico('doc')}</span><h3>No documents yet</h3><p>${orgCan('upload').allowed?'Upload the first file to share it with everyone here.':'Nothing has been uploaded yet.'}</p>${orgUploadBlock()?'':'<button class="btn primary" data-org-upload>Upload files</button>'}</div>`;
}
function orgReaderHTML(){
  const d=(ORG.lib||[]).find(x=>x.id===ORG.reading);
  const text=ORG.readText==null?'<p class="org-reading">Opening…</p>':ORG.readText.failed?`<p class="form-error" role="alert">${esc(ORG.readText.failed)}</p>`:ORG.readText.pages.map(p=>`<section class="org-pg"><h3>Page ${esc(p.page)}</h3><p>${esc(p.text)}</p></section>`).join('');
  return `<section class="org-page" data-org-page="file"><header class="original-workspace-heading"><div><button class="text-button desk-back-home" data-org-back>${ico('back')}Back to library</button><h1>${esc(d?.filename||'File')}</h1><p class="org-no-ask">Use the group chat beside this document to ask @citely or read notes.</p></div></header><div class="org-panel org-reader"><div id="paper-viewport" tabindex="0" aria-label="${esc(d?.filename||'File')}">${text}</div></div></section>`;
}

// ---- settings ----
function orgSettingsHTML(){
  const views=[['general','General'],['profile','Profile'],['documents','Documents'],['limits','Limits']];
  const page={general:orgGeneralHTML,profile:orgProfileHTML,documents:orgDocumentsHTML,limits:orgLimitsHTML}[ORG.view]();
  const lede={general:'Name, icon, limits and deletion.',profile:'Your profile is the same in every organization.',documents:'Every file in this organization.',limits:'What this organization can hold and ask.'}[ORG.view];
  return `<div class="original-content settings-page"><header class="whead"><div><span class="eyebrow">ORGANIZATION</span><h1>Settings</h1><p>${lede}</p></div></header><div class="set-grid" style="padding:0;background:transparent"><nav class="set-nav" aria-label="Organization settings">${views.map(([v,n])=>`<button data-org-view="${v}" class="${ORG.view===v?'active':''}" ${ORG.view===v?'aria-current="page"':''}>${n}</button>`).join('')}</nav><div class="set-main"><section class="org-page" data-org-page="${ORG.view}">${page}</section></div></div></div>`;
}
function orgLimitsListHTML(){
  const a=ORG.allow;if(!a)return `<p class="org-muted">The limits could not be read right now.</p>`;
  const line=(n,v)=>v?`<div class="org-limit lrow"><span>${n}</span><strong>${v}</strong></div>`:'';
  const pair=(x,u='')=>x&&x.limit!=null?`${x.used??0}${u} of ${x.limit}${u}`:'';
  return `<div class="limits plan-limits">${orgQuestionUsageHTML('org-limit lrow')}${line('Documents',pair(a.documents))}${line('Pages',pair(a.pages))}${line('Storage',a.storage?`${a.storage.used_mb} MB of ${a.storage.limit_mb} MB`:'')}${line('Members',pair(a.members))}</div>`;
}
// The organization icon picker (saved design): icons from the Lucide sets, initials on a colour, or an uploaded logo. Every change is one server call; the server checks it again.
const orgIconUi={tab:'icons',set:'Study'};
function orgIconPickerHTML(){
  const o=curOrg(),ic=o.icon||{kind:'mono',color:0},sets=Object.keys(window.RD_ORG_ICONS||{}).filter(k=>k!=='Tools'),set=sets.includes(orgIconUi.set)?orgIconUi.set:sets[0];
  const colours=`<div class="swatches" role="radiogroup" aria-label="Colour">${RD.ORG_COLORS.map((c,i)=>`<button type="button" class="swatch" role="radio" aria-checked="${ic.color===i}" aria-label="Colour ${i+1}" data-oi="color" data-i="${i}" style="--sw:${c}"></button>`).join('')}</div>`;
  const tab=orgIconUi.tab;
  const body=tab==='icons'?`<div class="av-chips" role="tablist" aria-label="Kind of organization">${sets.map(k=>`<button type="button" role="tab" aria-selected="${k===set}" data-oi="set" data-v="${k}">${k}</button>`).join('')}</div><div class="oi-grid">${(window.RD_ORG_ICONS[set]||[]).map(([n,inner])=>`<button type="button" class="oi-tile" aria-pressed="${ic.kind==='icon'&&ic.name===n}" aria-label="${esc(n.replace(/-/g,' '))}" data-oi="icon" data-v="${esc(n)}"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${inner}</svg></button>`).join('')}</div><div class="av-row"><span class="av-lbl">Colour</span>${colours}</div>`
    :tab==='initials'?`<p class="oi-hint">The first letters of ${esc(o.name)} on a colour.</p><div class="av-row"><span class="av-lbl">Colour</span>${colours}</div><div><button type="button" class="btn sm" data-oi="use-initials" aria-pressed="${ic.kind==='mono'}">Use initials</button></div>`
    :`<div class="dz oi-dz"><span class="dzi">${RD.ico('upload')}</span><strong>Upload a logo</strong><small>PNG, JPEG or WebP · up to 1 MB · square works best</small><button type="button" class="btn sm primary" data-oi="pick">${RD.ico('plus')}Choose image</button><input type="file" id="oi-in" accept="image/png,image/jpeg,image/webp" hidden></div><span class="errmsg" id="oi-err" role="alert" hidden>${RD.ico('alert','i i-sm')}<span></span></span>${ic.kind==='photo'?`<div><button type="button" class="btn sm danger" data-oi="remove-photo">${RD.ico('trash')}Remove logo</button></div>`:''}`;
  return `<div class="oipick"><div class="av-preview"><div class="oi-big">${RD.orgIcon(ic,120,o.name,o.id)}</div><small class="oi-cap">${ic.kind==='photo'?'Your logo':ic.kind==='icon'?esc(ic.name.replace(/-/g,' ')):'Initials'}</small></div><div class="av-side"><div class="tabs" role="tablist">${[['icons','Icons'],['initials','Initials'],['upload','Upload']].map(([k,n])=>`<button type="button" role="tab" aria-selected="${tab===k}" data-oi="tab" data-v="${k}">${n}</button>`).join('')}</div>${body}</div></div>`;
}
function orgGeneralHTML(){
  const o=curOrg(),owner=orgIsOwner();
  const lock=`<p class="org-general-lock" role="status">${RD.ico('lock')}<span>${esc(orgCan('manage_workspace').reason||'Only the owner can do this.')}</span></p>`;
  const name=`<div class="card"><h4>Organization name</h4><form id="org-rename-form" class="field" novalidate><div class="inline org-inline"><div class="input"><input id="org-rename-input" maxlength="40" aria-label="Organization name" value="${esc(o.name)}" ${owner?'':'disabled'}></div><button class="btn primary" data-org-rename type="submit" ${owner?'':'disabled'}>Save name</button></div>${owner?'':lock}<p class="form-error" id="org-rename-error" role="alert"></p></form></div>`;
  const icon=`<div class="card"><h4>Organization icon</h4><p>Shown in the switcher and on invitations.${owner?'':' Only the owner can change it.'}</p>${owner?orgIconPickerHTML():RD.orgIcon(o.icon,64,o.name,o.id)}</div>`;
  const limits=`<div class="card"><h4>Limits</h4>${orgLimitsListHTML()}</div>`;
  const end=owner?`<div class="card"><h4>Delete this organization</h4><p>This removes the organization, every file in it and every membership. It can’t be undone.</p><div><button class="btn danger" data-org-delete-open>${RD.ico('trash')}Delete organization</button></div></div>`
    :`<div class="card"><h4>Leave this organization</h4><p>You lose access to its library, chat and notes. The owner can invite you again.</p><div><button class="btn danger" data-org-leave>${RD.ico('trash')}Leave organization</button></div></div>`;
  return name+icon+limits+(owner?OrgExports.cardHTML(o.id):'')+end;
}
function orgProfileHTML(){
  const me=directory[0];
  return `<div class="card"><h4>Avatar</h4>${RDAV.pickerHTML(catalog.profile?.avatar,me.name)}</div><div class="card"><form id="org-profile-form" class="field" novalidate><h4>Your name</h4><p>The same name everywhere in Citely.</p><div class="inline org-inline"><div class="input"><input id="org-profile-name" maxlength="60" autocomplete="name" aria-label="Your name" placeholder="Shown to the people in your organization" value="${esc(me.hasName?me.name:'')}"></div><button class="btn primary" type="submit">Save name</button></div><p class="form-error" id="org-profile-error" role="alert"></p><h4 style="margin-top:6px">Email</h4><div class="inline"><div class="input" style="background:var(--hover)"><input id="org-profile-email" value="${esc(me.email)}" disabled aria-label="Email" aria-describedby="org-profile-email-why"></div><span class="ro" id="org-profile-email-why">${RD.ico('lock','i i-sm')}Comes from how you sign in</span></div></form></div>`;
}
function orgDocumentsHTML(){return `<h2 id="org-documents-title">Documents</h2>${(ORG.lib||[]).length||orgUploads().length?`<div class="panel org-documents"><table aria-labelledby="org-documents-title"><thead><tr class="org-head"><th scope="col">File</th><th scope="col">Uploaded by</th><th scope="col">Added</th><th scope="col">Status</th><th scope="col" aria-label="Actions"></th></tr></thead><tbody>${orgDocumentRows()}</tbody></table></div>`:'<p class="org-muted">No documents yet.</p>'}`}
function orgLimitsHTML(){return `<h2>Limits</h2>${orgLimitsListHTML()}<p class="org-muted">Questions inside an organization come with the shared workspace. Asking @citely in a group chat counts toward your own question allowance and the organization’s shared limits, while files here cost nothing from your own allowance.</p>`}
// ---- the Team page (P7) ----
// What the server answers is all it draws: email addresses arrive only for the owner.
const orgPersonName=x=>x.name||x.email||'Unnamed member';
// Owner decision b (2026-11-30): someone with no name is asked for one, here and on the library page, until they add it or say
// "Not now" (for this visit only). Saving goes through the same /me/name as the Profile form.
function orgNameAskHTML(){
  if(directory[0].hasName||ORG.nameLater)return '';
  return `<form class="callout name-ask" data-name-ask novalidate>${RD.ico('users','i i-sm')}<div class="t"><strong>What should your team call you?</strong><small>Teammates see your name instead of “Unnamed member”.</small><div class="inline org-inline"><div class="input"><input name="name" maxlength="60" autocomplete="name" aria-label="Your name"></div><button class="btn primary" type="submit">Save name</button><button class="btn ghost" type="button" data-name-later>Not now</button></div><p class="form-error" role="alert"></p></div></form>`;
}
function bindNameAsk(){
  $$('[data-name-later]').forEach(b=>b.onclick=()=>{ORG.nameLater=true;render()});
  $$('[data-name-ask]').forEach(f=>f.onsubmit=e=>{e.preventDefault();
    const name=f.elements.name.value.trim(),err=f.querySelector('.form-error');
    if(!name){err.textContent='Enter your name.';f.elements.name.setAttribute('aria-invalid','true');return}
    void orgOnce('name',async()=>{
      try{orgApplyName(await orgApi().setMyName(name));await Promise.all([orgLoadLibrary({loading:false}),ORG.members?orgLoadMembers():null]);render();toast('Name saved.')}
      catch(e){err.textContent=e?.message||'That did not work. Try again.'}});
  });
}
const ORG_ROLE_NOTE={owner:'You are the owner. You can invite people, change roles and remove members.',editor:'You are an editor. You can add files, ask Citely, keep notes and highlight. Only the owner manages members.',reader:'You are a read-only member. You can read files and watch highlights. Only the owner manages members.'};
function orgRoleControl(x,owner){
  if(!owner&&x.role!=='owner')return `<span class="tag grey mem-role">${x.role==='editor'?'Editor':'Read-only'}</span>`;
  return x.role==='owner'?'<span class="tag grey org-chip">Owner</span>':`<select class="rolesel" data-role-of="${esc(x.id)}" aria-label="Role of ${esc(orgPersonName(x))}"><option value="editor" ${x.role==='editor'?'selected':''}>Editor</option><option value="reader" ${x.role!=='editor'?'selected':''}>Read-only</option></select>`;
}
// A member's picture (#78): the avatar they saved, else initials on their colour.
function orgMemberAv(x,size=''){
  const px={lg:36,xl:112}[size]||28;
  if(x.avatar&&!x.avatar.initials&&RDAV.valid(x.avatar))return `<span class="av pic ${size}" aria-hidden="true">${RDAV.avatarHTML(x.avatar,px,orgPersonName(x))}</span>`;
  return size==='xl'?`<span class="av pic xl" aria-hidden="true">${RDAV.avatarHTML(null,px,orgPersonName(x))}</span>`:RD.personAv(orgKit().colourOf(x.id),orgKit().initialsOf(orgPersonName(x)),size);
}
// Team (#80-#85): no hero, the crumb is the title. One quick-action bar like the Library's: member search, places left, cards or
// list, and Invite members (+). The search and the layout are screen state only; the members are the server's.
function orgTeamHTML(){
  const m=ORG.members,owner=orgIsOwner(),me=directory[0].id,k=orgKit(),ui=ORG.teamUI||={query:'',layout:'cards'};
  const page=body=>`<div class="original-content"><section class="org-page team-page" data-org-page="members">${body}</section></div>`;
  if(ORG.memState==='failed')return page('<div class="card"><div class="org-failed" role="alert"><p>The members could not be loaded.</p><button class="btn" data-org-members-retry>Try again</button></div></div>');
  if(!m)return page('<div class="card"><p class="org-reading" role="status">Loading…</p></div>');
  const invitations=m.invitations||[],count=(n,one)=>`${n} ${one}${n===1?'':'s'}`,q=ui.query.trim().toLowerCase(),hit=(...xs)=>!q||xs.some(x=>(x||'').toLowerCase().includes(q));
  // A card rises in the first time it is drawn on this visit (a new member, an accepted invitation), never again on a redraw.
  const seen=ORG.teamSeen||=new Set(),arrives=key=>seen.has(key)?'':(seen.add(key),' enter');
  const shownMembers=m.members.filter(x=>hit(orgPersonName(x),x.email)),shownInvs=invitations.filter(v=>hit(v.email));
  const people=shownMembers.map((x,i)=>{
    const you=x.id===me,shown=orgPersonName(x);
    return `<article class="mem-card mem-row${arrives('m'+x.id)}" data-member="${esc(x.id)}" style="--i:${i}">${orgMemberAv(x)}<div class="t mem-who"><strong>${esc(shown)}${you?' (you)':''}</strong>${x.name&&x.email?`<small>${esc(x.email)}</small>`:''}<small>Joined ${esc(orgDate(x.joined_at))}</small></div><div class="mem-acts">${orgRoleControl(x,owner)}<button class="btn sm ghost" type="button" data-person="${esc(x.id)}" aria-label="Details of ${esc(shown)}">Details</button>${owner&&x.role!=='owner'?`<button class="btn sm danger" data-remove-member="${esc(x.id)}">Remove</button>`:''}</div></article>`}).join('');
  const invs=shownInvs.map((v,j)=>`<article class="mem-card mem-row pending${arrives('i'+v.id)}" data-invitation="${esc(v.id)}" style="--i:${shownMembers.length+j}"><span class="av former">…</span><div class="t"><strong>${esc(v.email)}</strong><small>Invited as ${v.role==='editor'?'editor':'read-only'} · ${esc(k.expiresText(v.expires_at))}</small></div><div class="mem-acts"><span class="tag amber">Pending</span><button class="btn sm ghost" data-resend="${esc(v.id)}">${RD.ico('refresh')}Send again</button><button class="btn sm danger" data-revoke="${esc(v.id)}">Revoke</button></div></article>`).join('');
  const s=owner?m.seats:null,left=s?Math.max(0,s.limit-s.used):0;
  const layoutBtn=(v,icon,label)=>`<button type="button" data-team-layout="${v}" aria-pressed="${ui.layout===v}" aria-label="${label}" title="${label}">${RD.ico(icon,'i i-sm')}</button>`;
  const bar=`<div class="team-bar" role="toolbar" aria-label="Members"><label class="search team-search">${RD.ico('search')}<input id="team-search" type="search" value="${esc(ui.query)}" placeholder="Search members" aria-label="Search members" autocomplete="off"></label>${s?`<span class="team-left" title="${s.used} of ${s.limit} places used (${count(s.members,'member')}, ${count(s.invitations,'invitation')})">${left} of ${s.limit} places left</span>`:''}<div class="seg team-layout" role="group" aria-label="Show members as">${layoutBtn('cards','grid','Cards')}${layoutBtn('list','list','List')}</div>${owner?`<button type="button" class="btn primary" data-invite-open ${left?'':'disabled aria-describedby="team-full"'}>${RD.ico('plus')}Invite members</button>`:''}</div>`;
  const full=s&&!left?`<p class="team-full" id="team-full">${RD.ico('info','i i-sm')}All ${s.limit} places are in use. Revoke an invitation or remove someone to invite again.</p>`:'';
  const mine=m.members.find(x=>x.id===me)?.role||(owner?'owner':'reader');
  const alone=owner&&m.members.length===1&&!invitations.length?'<p class="team-alone">It is only you so far. Invite someone to work together.</p>':'';
  const none=q&&!shownMembers.length&&!shownInvs.length?`<p class="pop-empty team-none">No member matches “${esc(ui.query)}”.</p>`:'';
  return page(`${orgNameAskHTML()}${bar}${full}<p class="team-counts">${count(m.members.length,'member')}${owner&&invitations.length?` · ${count(invitations.length,'invitation')} pending`:''} · <span class="team-role">${ORG_ROLE_NOTE[mine]||ORG_ROLE_NOTE.reader}</span></p>${alone}${none}<div class="team-grid org-members${ui.layout==='list'?' as-list':''}">${people}${invs}</div>${owner?'':`<div class="org-leave"><button class="btn danger" data-org-leave>${RD.ico('trash')}Leave organization</button></div>`}`);
}
// Invite members (#84): the form that used to sit on the page, in a dialog opened from the bar.
function orgInviteModal(){
  orgModal('Invite members',`<div class="rd"><form id="org-invite-form" class="field" novalidate><p class="modal-description">They get an email and appear here as pending. An invitation holds a place for 7 days.</p><div class="inline org-inline"><div class="input"><input id="org-invite-email" type="email" autocomplete="off" aria-label="Email to invite" placeholder="name@example.com" aria-describedby="org-invite-msg"></div><select class="rolesel" id="org-invite-role" aria-label="Role"><option value="editor">Editor</option><option value="reader">Read-only</option></select></div><p class="form-error" id="org-invite-msg" role="alert"></p><div class="leave-acts"><button type="button" class="btn" data-close>Cancel</button><button type="submit" class="btn primary">${RD.ico('send')}Send invitation</button></div></form></div>`);
  $('#org-invite-email')?.focus();
  $('#modal [data-close]')?.addEventListener('click',()=>$('#modal').close());
  $('#org-invite-form').onsubmit=e=>{e.preventDefault();
    const email=$('#org-invite-email').value.trim(),role=$('#org-invite-role').value,msg=$('#org-invite-msg');msg.textContent='';
    if(!email){msg.textContent='Enter an email address.';return}
    void orgOnce('invite',async()=>{
      try{
        const r=await orgApi().invite(ORG.id,email,role);
        $('#modal').close();await orgLoadMembers();render();
        toast(r?.emailed===false?`Invitation saved for ${email}, but the email could not be sent. Use Send again.`:`Invitation sent to ${email}. It holds a place for 7 days.`);
      }catch(err){
        if(await orgGone(err))return;
        const f=$('#org-invite-msg');if(f){f.textContent=err?.message||'That did not work. Try again.';$('#org-invite-email')?.setAttribute('aria-invalid','true');$('#org-invite-email')?.focus()}
      }});
  };
}
function orgPersonModal(userId){
  const x=ORG.members?.members.find(m=>m.id===userId);if(!x)return;
  let n=0;const row=(k,v)=>`<div class="lrow" style="--i:${n++}"><span>${k}</span><strong>${esc(v)}</strong></div>`;
  // #77 a profile view: the large picture on top, then the details.
  orgModal(esc(orgPersonName(x)),`<div class="rd"><div class="person-hero">${orgMemberAv(x,'xl')}<strong>${esc(orgPersonName(x))}</strong><small>${x.role==='owner'?'Owner':x.role==='editor'?'Editor':'Read-only'}</small></div><div class="limits person-panel">${row('Name',x.name||'Not set')}${x.email?row('Email',x.email):''}${row('Role',x.role==='owner'?'Owner':x.role==='editor'?'Editor':'Read-only')}${row('Joined',orgDate(x.joined_at))}</div></div>`);
}
// Every role change is confirmed first; closing the question leaves the person as they were.
function orgRoleModal(userId,role){
  const x=ORG.members?.members.find(m=>m.id===userId);if(!x)return;
  const who=x.email||orgPersonName(x),as=role==='editor'?'an editor':'read-only';
  orgModal('Change this role?',`<p class="modal-description">Make ${esc(who)} ${as}? It takes effect at once, including on a desk they have open.</p><div class="leave-acts"><button type="button" class="btn" data-close>Cancel</button><button type="button" class="btn primary" id="org-role-confirm">Change role</button></div>`);
  $('#modal [data-close]')?.addEventListener('click',()=>$('#modal').close());   // #74 a clear button, with a way out
  $('#org-role-confirm').onclick=()=>orgOnce('role-'+userId,async()=>{
    try{await orgApi().setRole(ORG.id,userId,role);$('#modal').close();toast(`${who} is now ${as}.`)}
    catch(e){$('#modal').close();if(await orgGone(e))return;orgFail(e)}
    await orgRefreshMembers()});
}

// ---- actions ----
function orgModal(title,body){
  modal(title,body);
  $('#modal').classList.add('org-dialog');
}
function orgFail(e){toast(e?.message||'That did not work. Try again.')}
async function orgRefreshMembers(){await orgLoadMembers();render()}
function orgCreateModal(keep={}){
  const m=$('#modal');
  orgModal('Create an organization',`<form id="org-create-form" novalidate><p class="modal-description">An organization is a shared library for you and up to 5 people you invite. You will be its owner.</p><label class="field" for="org-name-input">Name</label><input id="org-name-input" maxlength="40" autocomplete="off" required value="${esc(keep.name||'')}" ${keep.error?'aria-invalid="true" aria-describedby="org-create-error"':''}><p class="form-error" id="org-create-error" role="alert">${esc(keep.error||'')}</p>${keep.upgrade?'<button type="button" class="text-button" data-upgrade="organization">See Plus</button>':''}<button class="button primary" type="submit">Create organization</button></form>`);
  m.addEventListener('close',()=>$('[data-menu="ws"]')?.focus(),{once:true});
  $('#org-name-input').focus();
  $('#org-create-form').onsubmit=async e=>{e.preventDefault();
    const name=$('#org-name-input').value.trim();
    if(!name){orgCreateModal({name:'',error:'Give your organization a name.'});return}
    await orgOnce('create',async()=>{
      m.onclose=null;m.close();
      const loader=window.CitelyAPI.loader?.show?.('workspace');
      try{
        const made=await orgApi().create(name);
        await orgLoad();await orgEnter(made.id);menu=null;render();loader?.ready();toast(`${name} is ready. You are the owner.`);
      }catch(err){
        loader?.cancel();
        const text={already_owner:'You already own an organization. Delete it to create another, or see Plus (coming soon).',not_approved:'Creating an organization needs an approved account. Citely reviews new accounts; you can keep using your own workspace meanwhile.'}[err?.code]||err?.message||'That did not work. Try again.';
        orgCreateModal({name,error:text,upgrade:err?.code==='already_owner'});
      }});
  };
}
async function orgAccept(id){
  const inv=ORG.invites.find(i=>i.id===id);if(!inv)return;
  await orgOnce('accept',async()=>{
    const loader=window.CitelyAPI.loader?.show?.('workspace');
    try{
      const r=await orgApi().accept(id);
      await orgLoad();await orgEnter(r.org_id);menu=null;render();loader?.ready();toast(`You joined ${inv.org_name} as ${orgArticle(inv.role)}.`);
    }catch(e){
      loader?.cancel();menu=null;
      const o=orgKit().invitationOutcome(e?.code,e?.message);
      orgModal(o.title,`<p class="modal-description">${esc(o.text)}</p>`);
      await orgLoad();render();
    }});
}
async function orgDecline(id){
  const inv=ORG.invites.find(i=>i.id===id);if(!inv)return;
  await orgOnce('decline',async()=>{
    try{await orgApi().decline(id);menu=null;await orgLoad();render();toast(`Invitation to ${inv.org_name} declined.`)}
    catch(e){orgFail(e)}});
}
async function orgOpen(id,{push=true}={}){
  citesView.status='idle';   // kept citations can change on the desk: the page reads them again next time
  if(!ORG.lib?.some(d=>d.id===id))return;
  if(push&&ORG.reading!==id)orgPushPlace(ORG.id,id);
  const ui=ORG.ui,view={id};
  noteOpened(id);ORG.reading=id;ORG.readText=null;ORG.readerRequest=view;
  void ui;await OrgDesk.open(id);   // the shared desk (public/citely-org-desk.js): history, notes, highlights and the live channel
}
const ORG_UPLOADS_AT_ONCE=3;
async function orgUpload(files){
  const blocked=orgUploadBlock();
  if(blocked){toast(blocked);return}
  const {folderId:folder,collectionId:collection}=ORG.ui;
  const workspace=ORG.id,spaceId=orgSpace().id,uploads=orgUploads(workspace);
  const queued=files.map(file=>({id:uid(),name:file.name,status:'Queued',file,folder,collection,spaceId,orgId:workspace,job:null,uploadError:null}));
  uploads.push(...queued);render();
  // Three at a time: the server reads files on its own few workers and queues the rest, so more would only wait there; one at a time (the
  // old way) made a batch of ten take ten times as long. Each place takes the next file as soon as its file is done or has failed.
  const waiting=[...queued];
  await Promise.all(Array.from({length:Math.min(ORG_UPLOADS_AT_ONCE,waiting.length)},async()=>{for(let next;(next=waiting.shift());)await orgRunUpload(next)}));
}
async function orgRunUpload(upload){
  const workspace=upload.orgId,active=()=>ORG.id===workspace;
  return orgOnce('upload-'+upload.id,async()=>{
    upload.status='Reading';upload.uploadError=null;if(active())render();
    try{
      const signal=new AbortController().signal;
      if(!upload.job){
        upload.job=upload.file.sampleId
          ?await window.CitelyAPI.startSample(upload.file.sampleId,signal,upload.id,undefined,workspace,upload.collection?[upload.collection]:[])
          :await window.CitelyAPI.startUpload(upload.file,signal,upload.id,undefined,{spaceId:upload.spaceId,folderId:upload.folder,collectionIds:upload.collection?[upload.collection]:[]},workspace);
      }
      const result=await window.CitelyAPI.pollUpload(upload.job,{signal,workspace,interval:1000,
        onStatus:job=>{if(job.status==='failed')upload.job=null}});
      if(upload.file.sampleId&&upload.folder)await window.CitelyAPI.moveDocuments(upload.spaceId,upload.folder,[result.document_id],workspace);
      const uploads=orgUploads(workspace);
      uploads.splice(uploads.indexOf(upload),1);
      if(active()){
        await Promise.all([orgLoadLibrary({loading:false}),orgLoadAllow()]);
        if(active()){render();toast(`${upload.name} is ready.`)}
      }
    }catch(e){
      upload.status='Failed';upload.uploadError=e?.message||'Upload failed. Try again.';
      if(!active())return;
      if(e?.status===404){await orgLoadLibrary({loading:false});if(!active())return}
      render();toast(upload.uploadError);
    }
  });
}
function orgRetryUpload(id){
  const upload=orgUploads().find(u=>u.id===id);
  if(upload)void orgRunUpload(upload);
}
function orgDeleteDocsModal(ids){
  const docs=(ORG.lib||[]).filter(d=>ids.includes(d.id)),allowed=docs.filter(d=>orgDeleteLock(d).allowed);
  if(!allowed.length)return;
  const id=ORG.id,ui=ORG.ui,single=allowed.length===1;
  const locked=docs.filter(d=>!orgDeleteLock(d).allowed);
  modal(single?'Delete this file?':`Delete ${allowed.length} files?`,`<p class="modal-description">${single?esc(allowed[0].filename):'These files'} will be removed for everyone in ${esc(curOrg().name)}. This cannot be undone.</p>${single?'':`<ul class="delete-list">${allowed.map(d=>`<li>${esc(d.filename)}</li>`).join('')}</ul>`}${locked.length?`<p class="row-lock">${ico('lock')}<span>${locked.length} selected ${locked.length===1?'file stays':'files stay'}. ${esc(orgDeleteLock(locked[0]).reason)}</span></p>`:''}<p class="form-error" id="org-doc-delete-error" role="alert"></p><div class="inline-actions"><button class="button" type="button" data-org-delete-cancel>Cancel</button><button class="button danger" id="org-doc-delete-confirm">${single?'Delete file':'Delete files'}</button></div>`);
  const confirm=$('#org-doc-delete-confirm'),error=$('#org-doc-delete-error');
  $('[data-org-delete-cancel]').onclick=()=>$('#modal').close();
  confirm.onclick=()=>orgOnce('delete-docs:'+id,async()=>{
    confirm.disabled=true;
    const failed=[];let removed=0;
    for(const d of allowed){
      try{await window.CitelyAPI.deleteDocument(d.id,id);ui.selection.delete(d.id);removed++}
      catch(e){failed.push(`${d.filename}: ${e?.message||'Could not be deleted'}`)}
    }
    if(ORG.ui!==ui)return;
    await Promise.all([orgLoadLibrary({loading:false}),orgLoadAllow()]);
    if(ORG.ui!==ui){$('#modal').close();return}
    if(!failed.length){$('#modal').close();render();toast(removed===1?'File deleted.':`${removed} files deleted.`);return}
    confirm.disabled=false;error.textContent=failed.join(' · ');render();
    const remaining=new Set((ORG.lib||[]).map(d=>d.id));
    for(let i=allowed.length-1;i>=0;i--)if(!remaining.has(allowed[i].id))allowed.splice(i,1);
    if(!allowed.length)confirm.disabled=true;
  });
}
function orgRemoveModal(userId){
  const x=ORG.members?.members.find(m=>m.id===userId);if(!x)return;
  orgModal('Remove this person?',`<p class="modal-description">${esc(x.email||orgPersonName(x))} loses access to ${esc(curOrg().name)} at once. Their files stay in the library as “Former member”.</p><button class="button danger" id="org-remove-confirm">Remove</button>`);
  $('#org-remove-confirm').onclick=()=>orgOnce('remove-'+userId,async()=>{
    try{await orgApi().removeMember(ORG.id,userId);$('#modal').close();await orgLoadMembers();await orgLoadAllow();render();toast(`${x.email||orgPersonName(x)} was removed.`)}
    catch(e){$('#modal').close();if(await orgGone(e))return;orgFail(e);await orgRefreshMembers()}});
}
function orgLeaveModal(){
  const o=curOrg();
  orgModal('Leave this organization?',`<p class="modal-description">You lose access to ${esc(o.name)} at once. The owner can invite you again.</p><p class="form-error" id="org-leave-error" role="alert"></p><button class="button danger" id="org-leave-confirm">Leave organization</button>`);
  $('#org-leave-confirm').onclick=()=>orgOnce('leave',async()=>{
    $('#modal').close();
    const loader=window.CitelyAPI.loader?.show?.('workspace');
    try{await orgApi().leave(o.id);orgLeaveView();await orgLoad();render();loader?.ready();toast(`You left ${o.name}.`)}
    catch(e){loader?.cancel();orgLeaveModalError(o,e)}});
}
function orgLeaveModalError(o,e){
  if(e?.status===404){void orgGone(e);return}
  orgLeaveModal();$('#org-leave-error').textContent=e?.message||'That did not work. Try again.';
}
function orgDeleteOrgModal(){
  const o=curOrg();
  orgModal('Delete this organization?',`<p class="modal-description">This removes ${esc(o.name)}, every file in it and every membership. It cannot be undone. Type the name to confirm.</p><label class="field" for="org-delete-input">Organization name</label><input id="org-delete-input" autocomplete="off" placeholder="${esc(o.name)}"><p class="form-error" id="org-delete-error" role="alert"></p><button class="button danger" id="org-delete-confirm" disabled>Delete organization</button>`);
  const input=$('#org-delete-input'),go=$('#org-delete-confirm');
  input.oninput=()=>{go.disabled=input.value!==o.name};
  go.onclick=()=>orgOnce('delete-org',async()=>{
    $('#modal').close();
    const loader=window.CitelyAPI.loader?.show?.('workspace');
    try{await orgApi().remove(o.id,input.value);orgLeaveView();await orgLoad();render();loader?.ready();toast(`${o.name} was deleted. You can create another organization.`)}
    catch(e){loader?.cancel();if(await orgGone(e))return;orgDeleteOrgModal();$('#org-delete-error').textContent=e?.message||'That did not work. Try again.'}});
}

// ---- binding ----
function bindOrg(){
  $$('[data-org-switch]').forEach(b=>b.onclick=()=>{
    const id=b.dataset.orgSwitch;if(ORG.active&&ORG.id===id){menu=null;render();return}
    orgNav++;orgPushPlace(id,null);
    void orgOnce('switch',()=>orgPageChange(()=>orgEnter(id)).catch(orgFail));
  });
  $$('[data-inv-accept]').forEach(b=>b.onclick=()=>void orgAccept(b.dataset.invAccept));
  $$('[data-inv-decline]').forEach(b=>b.onclick=()=>void orgDecline(b.dataset.invDecline));
  $$('[data-orgs-retry]').forEach(b=>b.onclick=()=>void orgOnce('reload',async()=>{await orgLoad();menu=null;render()}));
  if(!ORG.active)return;
  $$('[data-toggle-side]').forEach(b=>b.onclick=toggleSide);
  $$('[data-menu]').forEach(b=>b.onclick=()=>{menu=menu===b.dataset.menu?null:b.dataset.menu;render()});
  $$('[data-close-menus]').forEach(b=>b.onclick=()=>{menu=null;render()});
  $$('[data-theme-choice]').forEach(b=>b.onclick=()=>setThemeChoice(b.dataset.themeChoice));
  $$('[data-create-org]').forEach(b=>b.onclick=()=>{menu=null;render();orgCreateModal()});
  $$('[data-newspace]').forEach(b=>b.onclick=()=>{const id=b.dataset.newspace;menu=null;orgLeaveView();render();workspaceForm('create',id)});
  $$('[data-switch]').forEach(b=>b.onclick=()=>void orgOnce('switch',()=>orgPageChange(async()=>{if(ORG.active){orgNav++;orgPushPlace(null,null)}orgLeaveView();currentSpace=b.dataset.switch||currentSpace;Object.assign(personalLibraryUI,{collectionId:null,folderId:null,filePlace:'all',query:'',view:'home'});personalLibraryUI.selection.clear()})));
  $$('[data-org-view]').forEach(b=>b.onclick=()=>{ORG.view=b.dataset.orgView;render()});
  $$('[data-org-retry]').forEach(b=>b.onclick=()=>void orgOnce('library',async()=>{ORG.libState='loading';await Promise.all([orgLoadLibrary(),orgLoadAllow()]);render()}));
  $$('[data-org-members-retry]').forEach(b=>b.onclick=()=>void orgRefreshMembers());
  $$('[data-org-upload]').forEach(b=>b.onclick=uploadModal);
  $$('[data-org-open]').forEach(b=>b.onclick=()=>void orgOpen(b.dataset.orgOpen));
  $$('[data-org-back]').forEach(b=>b.onclick=()=>{OrgDesk.leave();ORG.reading=null;ORG.readText=null;render();void orgLoadLibrary({loading:false}).then(render)});
  $$('[data-org-delete]').forEach(b=>b.onclick=()=>orgDeleteDocsModal([b.dataset.orgDelete]));
  $$('[data-remove-member]').forEach(b=>b.onclick=()=>orgRemoveModal(b.dataset.removeMember));
  $$('[data-org-leave]').forEach(b=>b.onclick=orgLeaveModal);
  $$('[data-org-delete-open]').forEach(b=>b.onclick=orgDeleteOrgModal);
  $$('select[data-role-of]').forEach(s=>s.onchange=()=>{const role=s.value;
    s.value=ORG.members?.members.find(m=>m.id===s.dataset.roleOf)?.role==='editor'?'editor':'reader';   // nothing has changed until it is confirmed
    orgRoleModal(s.dataset.roleOf,role)});
  $$('[data-person]').forEach(b=>b.onclick=()=>orgPersonModal(b.dataset.person));
  bindNameAsk();
  $$('[data-resend]').forEach(b=>b.onclick=()=>{
    const inv=ORG.members.invitations.find(i=>i.id===b.dataset.resend);
    void orgOnce('resend-'+b.dataset.resend,async()=>{try{await orgApi().resend(ORG.id,inv.id);toast(`Invitation sent again to ${inv.email}.`)}catch(e){if(await orgGone(e))return;orgFail(e)}});
  });
  $$('[data-revoke]').forEach(b=>b.onclick=()=>{
    const inv=ORG.members.invitations.find(i=>i.id===b.dataset.revoke);
    void orgOnce('revoke-'+inv.id,async()=>{try{await orgApi().revoke(ORG.id,inv.id);await orgLoadMembers();render();toast(`Invitation to ${inv.email} revoked.`)}catch(e){if(await orgGone(e))return;orgFail(e)}});
  });
  // The icon picker: each pick is one server call, then the list is read again so every place that draws the icon follows.
  const oiError=m=>{const e=$('#oi-err');if(e){e.hidden=!m;if(m)e.querySelector('span:last-child').textContent=m}};
  const oiSave=(label,call)=>void orgOnce('icon',async()=>{try{await call();await orgLoad();render();toast(label)}catch(e){if(await orgGone(e))return;orgIconUi.tab==='upload'?(render(),oiError(e?.message||'That did not work. Try again.')):orgFail(e)}});
  $$('[data-oi]').forEach(b=>b.onclick=()=>{
    const k=b.dataset.oi,ic=curOrg().icon||{kind:'mono',color:0},color=Number.isInteger(ic.color)?ic.color:0;
    if(k==='tab'){orgIconUi.tab=b.dataset.v;render();return}
    if(k==='set'){orgIconUi.set=b.dataset.v;render();return}
    if(k==='icon')return oiSave('Organization icon updated.',()=>orgApi().setIcon(ORG.id,{kind:'icon',set:orgIconUi.set,name:b.dataset.v,color}));
    if(k==='color'){const i=+b.dataset.i;return oiSave('Colour updated.',()=>orgApi().setIcon(ORG.id,ic.kind==='icon'?{kind:'icon',set:ic.set,name:ic.name,color:i}:{kind:'mono',color:i}))}
    if(k==='use-initials')return oiSave('Organization icon updated.',()=>orgApi().setIcon(ORG.id,{kind:'mono',color}));
    if(k==='remove-photo')return oiSave('Logo removed.',()=>orgApi().removeLogo(ORG.id));
    if(k==='pick')$('#oi-in').click();
  });
  const logoIn=$('#oi-in');
  if(logoIn)logoIn.onchange=()=>{
    const f=logoIn.files[0];logoIn.value='';if(!f)return;
    if(!['image/png','image/jpeg','image/webp'].includes(f.type))return oiError('Use a PNG, JPEG or WebP image.');
    if(f.size>1024*1024)return oiError('The logo can be up to 1 MB.');
    oiError('');oiSave('Logo saved.',()=>orgApi().uploadLogo(ORG.id,f));
  };
  const rename=$('#org-rename-form');
  if(rename)rename.onsubmit=e=>{e.preventDefault();
    const name=$('#org-rename-input').value.trim(),err=$('#org-rename-error');err.textContent='';
    if(!name){err.textContent='Give your organization a name.';return}
    void orgOnce('rename',async()=>{try{await orgApi().rename(ORG.id,name);await orgLoad();render();toast('Name saved.')}catch(e){if(await orgGone(e))return;$('#org-rename-error').textContent=e?.message||'That did not work. Try again.'}});
  };
  const profile=$('#org-profile-form');
  if(profile)profile.onsubmit=e=>{e.preventDefault();
    const name=$('#org-profile-name').value;
    void orgOnce('profile',async()=>{
      try{orgApplyName(await orgApi().setMyName(name));await Promise.all([orgLoadLibrary(),ORG.members?orgLoadMembers():null]);render();toast('Name saved.')}
      catch(err){$('#org-profile-error').textContent=err?.message||'That did not work. Try again.';$('#org-profile-name').setAttribute('aria-invalid','true')}});
  };
  $$('[data-invite-open]').forEach(b=>b.onclick=orgInviteModal);
  const teamSearch=$('#team-search');
  if(teamSearch)teamSearch.oninput=()=>{ORG.teamUI.query=teamSearch.value;const at=teamSearch.selectionStart;render();const t=$('#team-search');if(t){t.focus();t.setSelectionRange(at,at)}};
  $$('[data-team-layout]').forEach(b=>b.onclick=()=>{ORG.teamUI.layout=b.dataset.teamLayout;render()});

}

// #73 #91 #92 Team is live without a refresh: while it is on screen, the members are read again every 10 seconds and when the window
// gets focus. One read at a time; an unchanged list is not redrawn (a redraw would cut an entrance short), and the search keeps focus.
// shortcut: polling, not a push channel; upgrade to an organization-wide live channel if 10 seconds ever feels slow.
const TEAM_EVERY_MS=10000;let teamReading=false;
async function orgTeamTick(){
  if(teamReading||!ORG.active||ORG.ui?.view!=='team'||ORG.reading||document.visibilityState!=='visible'||!ORG.members)return;
  teamReading=true;const id=ORG.id,had=JSON.stringify(ORG.members);
  try{await orgLoadMembers({background:true})}finally{teamReading=false}
  if(!ORG.active||ORG.id!==id||ORG.ui?.view!=='team'||JSON.stringify(ORG.members)===had)return;
  const typing=document.activeElement?.id==='team-search',at=typing?document.activeElement.selectionStart:0;
  render();
  if(typing){const t=$('#team-search');if(t){t.focus();t.setSelectionRange(at,at)}}
}

// #87 #88 An invitation sent, withdrawn or expired shows without a refresh: while the workspace pages are on screen it is read
// again every 10 seconds and on focus. A read that fails keeps what is shown. Same shortcut as the Team re-read above.
let inviteReading=false;
async function orgInviteTick(){
  if(inviteReading||document.visibilityState!=='visible'||deskId||!window.CitelyAPI.orgs||window.CitelyAPI.demo||OrgDesk.active()||!document.querySelector('.lx-shell'))return;
  inviteReading=true;
  try{
    const next=(await orgApi().workspaces()).invitations||[];
    if(JSON.stringify(next)!==JSON.stringify(ORG.invites)){ORG.invites=next;if(!deskId&&!OrgDesk.active())render()}
  }catch{/* kept: the next tick reads again */}
  finally{inviteReading=false}
}

// Files other members add or delete (and the folders and collections) show without a refresh: while a library page of the
// organization is on screen it is read again every 10 seconds and on focus. Reads queue behind the person's own changes
// (orgLoadLibrary), an unchanged library is not redrawn, and a drag in progress is left alone.
// shortcut: the same polling as Team, not a push channel; upgrade both together if 10 seconds ever feels slow.
const LIBRARY_VIEWS=['home','overview','folders','collections'];
let libraryReading=false;
const libraryShown=()=>ORG.active&&LIBRARY_VIEWS.includes(ORG.ui?.view)&&!ORG.reading&&ORG.libState==='ready'&&!deskId&&!OrgDesk.active()&&document.visibilityState==='visible';
async function orgLibraryTick(){
  if(libraryReading||!libraryShown()||dragDocs?.length)return;
  libraryReading=true;
  const id=ORG.id,seen=()=>JSON.stringify([ORG.lib,ORG.catalog,ORG.inactivity,ORG.remoteUploads]),had=seen();
  try{await orgLoadLibrary({loading:false,background:true})}finally{libraryReading=false}
  if(ORG.id!==id||!libraryShown()||dragDocs?.length||seen()===had)return;
  render();
}

// While another member's upload is being read, the library is read every 3 seconds instead of 10, so the file turns Ready
// soon after it is. One timer; it stops by itself once nothing is uploading or the library is not on screen (the tick then
// reads nothing), and the 10-second clock below picks up again from there.
let orgLiveClock=null;   // the shared presence clock below; the fast read asks it whether anyone is here
const UPLOAD_EVERY_MS=3000;let fastLibrary=0;
function orgFastLibrary(){
  clearTimeout(fastLibrary);fastLibrary=0;
  if(!ORG.active||!(ORG.remoteUploads||[]).length)return;
  if(orgLiveClock&&!orgLiveClock.present())return;   // nobody here (10 minutes without input): a job that never ends must not keep an idle tab reading; input restarts the reads
  fastLibrary=setTimeout(()=>{fastLibrary=0;void orgLibraryTick()},UPLOAD_EVERY_MS);
}
// The three live reads above share one clock, and only while someone is here: the same rule that lets the server sleep
// (lib/presence.mjs: the tab is visible and there was input in the last 10 minutes). Coming back to the window reads at once.
const orgLiveTick=()=>{void orgTeamTick();void orgInviteTick();void orgLibraryTick();void window.refreshProfile?.(false)};
function orgStartLive(){
  if(orgLiveClock||!window.CitelyAPI.whilePresent)return;
  let starting=true;   // the clock runs once as it starts: the page is only now loading the same data, so that run is skipped
  orgLiveClock=window.CitelyAPI.whilePresent({run:()=>{if(!starting)orgLiveTick()},intervalMs:TEAM_EVERY_MS,runOnShow:true});
  starting=false;
  window.addEventListener('focus',orgLiveTick);
}
