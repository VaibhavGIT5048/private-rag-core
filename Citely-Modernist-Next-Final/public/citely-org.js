// Personal organizations in the workspace page (Story A; docs/EPIC3-ORG-STORY-A-DESIGN.md, section 10).
// The server owns every fact: roles, the actions map with its reasons, seats, invitations. This file draws what the API answers,
// sends one request per deliberate action, and re-reads after every change. It loads before citely.js and shares its global scope
// (esc, $, $$, toast, modal, ico, logo, render, menu...); everything here runs only after citely.js has started.
const ORG={active:false,id:null,list:[],invites:[],failed:false,tab:'library',view:'general',reading:null,readText:null,
  lib:null,libState:'idle',members:null,memState:'idle',allow:null,uploads:[],inviteMsg:null,busy:new Set()};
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
async function orgRead(fn){let last;for(let i=0;i<3;i++){try{return await fn()}catch(e){last=e;if(e?.status&&e.status<500)throw e;if(i<2)await orgWait(250*(i+1))}}throw last}
// One action at a time per key: a double click or a second tab of the same flow is ignored while the first is on its way.
async function orgOnce(key,fn){if(ORG.busy.has(key))return;ORG.busy.add(key);try{return await fn()}finally{ORG.busy.delete(key)}}
function orgSetUrl(id){try{const u=new URL(location.href);id?u.searchParams.set('org',id):u.searchParams.delete('org');history.replaceState(history.state,'',u)}catch{}}

async function orgLoad(){
  // The demo has no server, and an older server has no organization routes (404): neither has organizations to show.
  if(window.CitelyAPI.demo){ORG.list=[];ORG.invites=[];ORG.failed=false;return}
  try{const r=await orgRead(()=>orgApi().workspaces());ORG.list=(r.workspaces||[]).filter(w=>w.kind==='org');ORG.invites=r.invitations||[];ORG.failed=false}
  catch(e){ORG.list=[];ORG.invites=[];ORG.failed=e?.status!==404}
}
async function orgLoadLibrary(){
  ORG.libState='loading';
  try{const r=await orgRead(()=>orgApi().library(ORG.id));ORG.lib=r.documents||[];ORG.libState='ready'}
  catch(e){if(await orgGone(e))return;ORG.libState='failed'}
}
async function orgLoadAllow(){try{ORG.allow=await window.CitelyAPI.allowance(ORG.id)}catch{ORG.allow=null}}
async function orgLoadMembers(){
  ORG.memState='loading';
  try{ORG.members=await orgRead(()=>orgApi().members(ORG.id));ORG.memState='ready'}
  catch(e){if(await orgGone(e))return;ORG.memState='failed'}
}
// A 404 on an organization route means it is closed or this person was removed: back to Personal, with the reason.
async function orgGone(e){
  if(e?.status!==404)return false;
  const name=curOrg()?.name||'That organization';
  orgLeaveView();await orgLoad();render();toast(`${name} is no longer available to you.`);return true;
}
function orgLeaveView(){ORG.active=false;ORG.id=null;ORG.reading=null;ORG.lib=null;ORG.members=null;ORG.allow=null;ORG.uploads=[];orgSetUrl(null);menu=null}
async function orgEnter(id){
  Object.assign(ORG,{active:true,id,tab:'library',view:'general',reading:null,readText:null,lib:null,members:null,allow:null,uploads:[],inviteMsg:null,libState:'loading',memState:'idle'});
  orgSetUrl(id);
  if(orgSuspended())return;     // a suspended organization answers nothing but Leave
  await Promise.all([orgLoadLibrary(),orgLoadAllow()]);
}
// The workspace never waits for this list: it is read after the first draw, and the page is redrawn only if there is something to show.
const orgShown=()=>{if(ORG.list.length||ORG.invites.length||ORG.failed)render()};
async function orgBoot(){
  if(!window.CitelyAPI.orgs)return;
  await orgLoad();
  const want=new URLSearchParams(location.search).get('org');
  if(!want)return;
  if(ORG.list.some(o=>o.id===want))await orgEnter(want);
  else if(!ORG.failed){orgSetUrl(null);toast('That organization is no longer available to you.')}
}
// A page change the person asked for: the Citely loader over the work, the new page drawn behind it, then the loader lifts.
async function orgPageChange(work){
  const loader=window.CitelyAPI.loader?.show?.('workspace');
  try{await work();menu=null;render();loader?.ready()}catch(e){loader?.cancel();throw e}
}

// ---- the switcher ----
function orgMenuHTML(){
  if(!window.CitelyAPI.orgs)return '';
  const rows=ORG.list.map(o=>`<button class="lx-mi" role="menuitem" data-org-switch="${esc(o.id)}"><span class="lx-ws-avatar small">${esc(initials(o.name))}</span><span class="lx-mi-text"><strong>${esc(o.name)}</strong><small>Organization · ${esc(orgKit().roleWord(o.role))}</small></span>${ORG.active&&ORG.id===o.id?`<span class="lx-current" aria-label="Current">${ico('check')}</span>`:''}</button>`).join('');
  const invites=ORG.invites.map(i=>`<div class="org-invite"><span class="lx-ws-avatar small">${esc(initials(i.org_name))}</span><span class="lx-mi-text"><strong>${esc(i.org_name)}</strong><small>Invited by ${esc(i.invited_by_name||i.invited_by||'someone')} · ${esc(orgKit().expiresText(i.expires_at))}</small></span><span class="org-invite-actions"><button class="button primary" data-inv-accept="${esc(i.id)}">Accept</button><button class="button" data-inv-decline="${esc(i.id)}">Decline</button></span></div>`).join('');
  const failed=ORG.failed?`<div class="org-load-failed" role="alert"><span>Your organizations could not be loaded.</span><button class="text-button" data-orgs-retry>Try again</button></div>`:'';
  return `<div class="lx-menu-rule"></div><div class="lx-menu-group org-menu">${ORG.list.length||invites||ORG.failed?'<div class="lx-menu-label"><span>Organizations</span></div>':''}${rows}${invites}${failed}</div>`;
}

// ---- the page ----
function orgShellHTML(){
  const me={...directory[0],name:displayName()},o=curOrg()||{name:'Organization',role:'reader'};
  const nav=[['library','Library','file'],['settings','Settings','settings']];
  const orgNav=`<nav class="lx-tabs org-tabs" aria-label="Sections">${nav.map(([v,n,i])=>`<button data-org-tab="${v}" class="lx-tab ${ORG.tab===v?'active':''}" ${ORG.tab===v?'aria-current="page"':''}>${originalIcon(i)}<span>${n}</span>${v==='library'&&ORG.lib?`<small>${ORG.lib.length}</small>`:''}</button>`).join('')}</nav>`;
  return `<div class="lx-shell org-mode${menu?' menu-open':''}${sideCollapsed?' side-collapsed':''}"><aside class="lx-side" data-key="side" aria-label="Organization">
 <div class="original-brand-row"><a class="brand lx-brand" href="${window.CitelyAPI.asset('/')}" aria-label="Citely website">${logo()}</a></div>
 <div class="lx-ws"><button class="lx-ws-btn" data-menu="ws" aria-haspopup="true" aria-expanded="${menu==='ws'}"><span class="lx-ws-avatar">${esc(initials(o.name))}</span><span class="lx-ws-text"><strong>${esc(o.name)}</strong><small>Organization · ${esc(orgKit().roleWord(o.role))}</small></span>${chevron}</button>${menu==='ws'?wsMenuHTML():''}</div>
 ${sideCollapsed||orgSuspended()?'':orgNav}
 <div class="lx-side-foot"><a href="${window.CitelyAPI.asset('/documentation/')}" class="lx-place">${ico('file')}<span>Field guide ↗</span></a><div class="lx-account"><button class="lx-avatar-btn" data-menu="avatar" aria-haspopup="true" aria-expanded="${menu==='avatar'}" aria-label="Account and appearance"><span class="lx-avatar">${esc(initials(me.name))}</span><span><strong>${esc(me.name)}</strong><small>${esc(me.email)}</small></span></button>${menu==='avatar'?avatarMenuHTML().replace(/<button class="lx-mi" role="menuitem" data-manage>.*?<\/button>/,''):''}</div></div></aside>
 <button class="icon-button lx-side-toggle" data-toggle-side aria-label="${sideCollapsed?'Show':'Hide'} the sidebar" aria-expanded="${!sideCollapsed}">${lxIcon('panel')}</button><div class="original-main-shell"><header class="lx-top" data-key="top"><button class="icon-button original-mobile-toggle" data-toggle-side aria-label="${sideCollapsed?'Show':'Hide'} the sidebar">${lxIcon('panel')}</button><a class="brand original-compact-brand" href="${window.CitelyAPI.asset('/')}" aria-label="Citely website">${logo()}</a><span class="original-breadcrumb">Citely Original+ <span class="muted">/ ${ORG.reading?'File':ORG.tab==='settings'?'Settings':'Library'}</span></span><span class="original-top-status"><i></i>Billed to ${esc(o.name)}</span>${modeButton()}</header><main class="lx-main" data-key="org-${ORG.tab}-${ORG.view}-${ORG.reading||''}">${sideCollapsed&&!orgSuspended()?orgNav:''}${orgMainHTML()}</main></div></div>`;
}
function orgSuspendedHTML(){
  const o=curOrg();
  return `<section class="org-page org-suspended" data-org-page="suspended"><header class="original-workspace-heading"><div><span class="eyebrow">ORGANIZATION</span><h1>${esc(o.name)} is suspended</h1><p class="ws-lede">Citely has suspended this organization, so its files cannot be opened for now. You can leave it, or wait for the suspension to be lifted. Questions? Write to <a href="mailto:hello@citelyapp.tech">hello@citelyapp.tech</a>.</p></div></header>${orgCan('leave_organization').allowed&&!orgIsOwner()?'<div class="org-leave"><button class="button danger" data-org-leave>Leave organization</button></div>':''}</section>`;
}
function orgMainHTML(){
  if(orgSuspended())return orgSuspendedHTML();
  if(ORG.reading)return orgReaderHTML();
  if(ORG.tab==='settings')return orgSettingsHTML();
  if(ORG.libState==='failed')return `<section class="org-page" data-org-page="library"><div class="org-failed" role="alert"><p>The library could not be loaded.</p><button class="button" data-org-retry>Try again</button></div></section>`;
  return orgLibraryHTML();
}
const orgDate=iso=>{const t=Date.parse(iso);return Number.isNaN(t)?'':new Date(t).toLocaleDateString([],{day:'numeric',month:'short',year:'numeric'})};
function orgAvatar(by){const k=orgKit();return `<span class="org-av" style="--c:${k.colourOf(by?.id)}" aria-hidden="true">${by&&!by.former&&(by.name||by.email)?esc(k.initialsOf(by.name||by.email)):'–'}</span>`}
function orgLimit(key){return ORG.allow?.[key]?.limit}
function orgUploadBlock(){
  const up=orgCan('upload');if(!up.allowed)return up.reason||'Only editors and the owner can upload.';
  const lim=orgLimit('documents');if(lim&&(ORG.lib||[]).length+ORG.uploads.filter(u=>u.state==='reading').length>=lim)return `This organization holds ${lim} documents. Delete one to add another.`;
  return null;
}
function orgUploadHTML(){
  const why=orgUploadBlock();
  return why?`<button class="button primary org-upload-locked" type="button" aria-disabled="true" aria-describedby="org-upload-why">${ico('upload')}Upload files</button><p class="blocked-note" id="org-upload-why" role="status">${ico('lock')}<span>${esc(why)}</span></p>`
    :`<button class="button primary" type="button" data-org-upload>${ico('upload')}Upload files</button>`;
}
function orgDeleteLock(d){return orgKit().deleteLock(orgCan('delete_document'),d,directory[0].id)}
function orgRowsHTML(withViewed){
  const k=orgKit(),owner=orgIsOwner(),viewed=withViewed&&owner;
  const head=`<div class="org-row org-head" role="row"><span>File</span><span>Uploaded by</span><span>Added</span><span>Status</span>${viewed?'<span>Last viewed (only you see this)</span>':''}<span></span></div>`;
  const up=ORG.uploads.map(u=>`<div class="org-row uploading${u.state==='failed'?' failed':''}" style="--i:0"><span class="org-file"><span class="org-name">${esc(u.name)}</span></span><span class="org-by">You</span><span></span><span class="status">${u.state==='failed'?esc(u.error||'Failed'):'Reading'}</span>${viewed?'<span></span>':''}<span></span></div>`).join('');
  const rows=(ORG.lib||[]).map((d,i)=>{
    const lock=orgDeleteLock(d),by=d.uploaded_by||{};
    return `<div class="org-row" data-doc-id="${esc(d.id)}" style="--i:${i+1}"><span class="org-file">${orgAvatar(by)}<button class="text-button org-name" data-org-open="${esc(d.id)}">${esc(d.filename)}</button></span><span class="org-by">${by.former||!by.email?'Former member':orgPersonHTML(by.name,by.email)}</span><span class="org-date">${esc(orgDate(d.ingested_at))}</span><span class="status">Ready</span>${viewed?`<span class="org-viewed">${esc(k.viewedText(d.last_viewed_at,d.last_viewer_name||d.last_viewer))}</span>`:''}<span class="org-act">${lock.allowed?`<button class="text-button danger" data-org-delete="${esc(d.id)}" aria-label="Delete ${esc(d.filename)}">${ico('trash')}Delete</button>`:`<span class="row-lock">${ico('lock')}<span>${esc(lock.reason)}</span></span>`}</span></div>`}).join('');
  return head+up+rows;
}
function orgLibraryHTML(){
  const o=curOrg(),del=orgCan('delete_document'),n=(ORG.lib||[]).length,lim=orgLimit('documents');
  const note=del.allowed?(del.reason||'You can delete any file.'):(del.reason||'');
  const empty=!n&&!ORG.uploads.length;
  const body=empty?`<div class="org-empty"><h2>No documents yet</h2><p>${orgCan('upload').allowed?'Upload the first file to share it with everyone here.':'Nothing has been uploaded yet.'}</p>${orgCan('upload').allowed&&!orgUploadBlock()?`<button class="button primary" data-org-upload>${ico('upload')}Upload files</button>`:''}</div>`:`<div class="org-table" data-cols="${orgIsOwner()?6:5}" role="table">${orgRowsHTML(true)}</div>`;
  return `<section class="org-page" data-org-page="library"><header class="original-workspace-heading"><div><span class="eyebrow">ORGANIZATION</span><h1>${esc(o.name)} library</h1><p class="ws-lede">Everyone here can read these files. ${esc(note)} Asking and the group chat come next.</p></div><div class="original-heading-actions">${orgUploadHTML()}</div></header>
 <div class="org-chips"><span class="org-chip">${lim?`${n} of ${lim} documents`:`${n} ${n===1?'document':'documents'}`}</span>${orgIsOwner()?'<span class="org-chip owner">You are the owner</span>':`<span class="org-chip">${esc(orgKit().roleWord(o.role))}</span>`}</div>
 <div class="org-panel">${body}</div><input type="file" id="org-upload-input" hidden multiple accept=".pdf,.doc,.docx,.ppt,.pptx,.xls,.xlsx,.csv,.txt,.md"></section>`;
}
function orgReaderHTML(){
  const d=(ORG.lib||[]).find(x=>x.id===ORG.reading);
  const text=ORG.readText==null?'<p class="org-reading">Opening…</p>':ORG.readText.failed?`<p class="form-error" role="alert">${esc(ORG.readText.failed)}</p>`:ORG.readText.pages.map(p=>`<section class="org-pg"><h3>Page ${esc(p.page)}</h3><p>${esc(p.text)}</p></section>`).join('');
  return `<section class="org-page" data-org-page="file"><header class="original-workspace-heading"><div><button class="text-button desk-back-home" data-org-back>${ico('back')}Back to library</button><h1>${esc(d?.filename||'File')}</h1><p class="org-no-ask">Asking and the group chat come next. For now you can read this file.</p></div></header><div class="org-panel org-reader"><div id="paper-viewport" tabindex="0" aria-label="${esc(d?.filename||'File')}">${text}</div></div></section>`;
}

// ---- settings ----
function orgSettingsHTML(){
  const views=[['general','General'],['profile','Profile'],['members','Members'],['documents','Documents'],['limits','Limits']];
  const page={general:orgGeneralHTML,profile:orgProfileHTML,members:orgMembersHTML,documents:orgDocumentsHTML,limits:orgLimitsHTML}[ORG.view]();
  return `<div class="org-settings"><nav class="set-nav" aria-label="Organization settings">${views.map(([v,n])=>`<button data-org-view="${v}" class="${ORG.view===v?'active':''}" ${ORG.view===v?'aria-current="page"':''}>${n}</button>`).join('')}</nav><section class="org-page" data-org-page="${ORG.view}">${page}</section></div>`;
}
function orgLimitsListHTML(){
  const a=ORG.allow;if(!a)return `<p class="org-muted">The limits could not be read right now.</p>`;
  const line=(n,v)=>v?`<div class="org-limit"><span>${n}</span><strong>${v}</strong></div>`:'';
  const pair=(x,u='')=>x&&x.limit!=null?`${x.used??0}${u} of ${x.limit}${u}`:'';
  return `<div class="plan-limits">${line('Documents',pair(a.documents))}${line('Pages',pair(a.pages))}${line('Storage',a.storage?`${a.storage.used_mb} MB of ${a.storage.limit_mb} MB`:'')}${line('Members',pair(a.members))}</div>`;
}
function orgGeneralHTML(){
  const o=curOrg(),owner=orgIsOwner();
  const lock=`<p class="org-general-lock" role="status">${ico('lock')}<span>${esc(orgCan('manage_workspace').reason||'Only the owner can do this.')}</span></p>`;
  return `<h2>General</h2><form id="org-rename-form" class="org-form"><label class="field" for="org-rename-input">Organization name</label><div class="org-inline"><input id="org-rename-input" maxlength="40" value="${esc(o.name)}" ${owner?'':'disabled'}><button class="button primary" data-org-rename type="submit" ${owner?'':'disabled'}>Save name</button></div>${owner?'':lock}<p class="form-error" id="org-rename-error" role="alert"></p></form>
 <h3>Limits</h3>${orgLimitsListHTML()}
 <h3>Delete this organization</h3>${owner?`<p class="org-muted">This removes the organization, every file in it and every membership. It cannot be undone.</p><button class="button danger" data-org-delete-open>Delete organization</button>`:lock}`;
}
function orgProfileHTML(){
  const me=directory[0];
  return `<h2>Profile</h2><form id="org-profile-form" class="org-form" novalidate><label class="field" for="org-profile-name">Your name</label><div class="org-inline"><input id="org-profile-name" maxlength="60" autocomplete="name" placeholder="Shown to the people in your organization" value="${esc(me.hasName?me.name:'')}"><button class="button primary" type="submit">Save name</button></div><label class="field" for="org-profile-email">Email</label><input id="org-profile-email" value="${esc(me.email)}" disabled aria-describedby="org-profile-email-why"><p class="org-members-lock" id="org-profile-email-why">${ico('lock')}<span>Your email comes from how you sign in and cannot be changed here.</span></p><p class="form-error" id="org-profile-error" role="alert"></p></form><p class="org-muted">Everyone in your organization sees your name with your email below it. It is the same name everywhere in Citely.</p>`;
}
function orgDocumentsHTML(){return `<h2>Documents</h2>${(ORG.lib||[]).length?`<div class="org-panel"><div class="org-table" data-cols="5" role="table">${orgRowsHTML(false)}</div></div>`:'<p class="org-muted">No documents yet.</p>'}`}
function orgLimitsHTML(){return `<h2>Limits</h2>${orgLimitsListHTML()}<p class="org-muted">Questions inside an organization come with the shared workspace. Until then, asking happens in your own workspace, and files here cost nothing from your own allowance.</p>`}
function orgMembersHTML(){
  const m=ORG.members,owner=orgIsOwner(),me=directory[0].id,k=orgKit();
  if(ORG.memState==='failed')return `<h2>Members</h2><div class="org-failed" role="alert"><p>The members could not be loaded.</p><button class="button" data-org-members-retry>Try again</button></div>`;
  if(!m)return `<h2>Members</h2><p class="org-reading">Loading…</p>`;
  const people=m.members.map(x=>{
    const you=x.id===me,role=x.role==='owner'?`<span class="org-chip">Owner</span>`:`<select data-role-of="${esc(x.id)}" aria-label="Role of ${esc(x.email)}" ${owner?'':'disabled'}><option value="editor" ${x.role==='editor'?'selected':''}>Editor</option><option value="reader" ${x.role!=='editor'?'selected':''}>Read-only</option></select>`;
    return `<div class="mem-row" data-member="${esc(x.id)}"><span class="org-av" style="--c:${k.colourOf(x.id)}" aria-hidden="true">${esc(k.initialsOf(x.name||x.email))}</span><span class="mem-who">${orgPersonHTML(x.name,x.email,you?' (you)':'')}<small>Joined ${esc(orgDate(x.joined_at))}</small></span>${role}${owner&&x.role!=='owner'?`<button class="text-button danger" data-remove-member="${esc(x.id)}">Remove</button>`:'<span></span>'}</div>`}).join('');
  const invs=(m.invitations||[]).map(i=>`<div class="mem-row" data-invitation="${esc(i.id)}"><span class="org-av held" aria-hidden="true">…</span><span class="mem-who"><strong>${esc(i.email)}</strong><small>Invited as ${i.role==='editor'?'editor':'read-only'} · ${esc(k.expiresText(i.expires_at))}</small></span><span class="org-chip">Invited</span><span class="mem-act"><button class="text-button" data-resend="${esc(i.id)}">Send again</button><button class="text-button danger" data-revoke="${esc(i.id)}">Revoke</button></span></div>`).join('');
  let top='',form='';
  if(owner&&m.seats){
    const s=m.seats;
    top=`<p class="seat-line">${s.used} of ${s.limit} places used</p><div class="seat-bar" aria-hidden="true">${k.seatCells(s).map(c=>`<i class="${c}"></i>`).join('')}</div>`;
    form=s.used>=s.limit?`<p class="org-invite-full">All ${s.limit} places are in use (${s.members} ${s.members===1?'member':'members'}, ${s.invitations} ${s.invitations===1?'invitation':'invitations'}). Revoke an invitation or remove someone to invite again.</p>`
      :`<form id="org-invite-form" class="org-form" novalidate><label class="field" for="org-invite-email">Invite by email</label><div class="org-inline"><input id="org-invite-email" type="email" autocomplete="off" placeholder="name@example.com" ${ORG.inviteMsg?'aria-invalid="true" aria-describedby="org-invite-msg"':''}><select id="org-invite-role" aria-label="Role"><option value="editor">Editor</option><option value="reader">Read-only</option></select><button class="button primary" type="submit">Send invitation</button></div><p class="form-error" id="org-invite-msg" role="alert">${esc(ORG.inviteMsg||'')}</p></form>`;
  }
  const lock=owner?'':`<p class="org-members-lock" role="status">${ico('lock')}<span>Only the owner can do this.</span></p>`;
  return `<h2>Members</h2>${top}${lock}${form}<div class="org-panel org-members">${people}${invs}</div>${owner?'':`<div class="org-leave"><button class="button danger" data-org-leave>Leave organization</button></div>`}`;
}

// ---- actions ----
function orgFail(e){toast(e?.message||'That did not work. Try again.')}
async function orgRefreshMembers(){await orgLoadMembers();render()}
function orgCreateModal(keep={}){
  const m=$('#modal');
  modal('Create an organization',`<form id="org-create-form" novalidate><p class="modal-description">An organization is a shared library for you and up to 5 people you invite. You will be its owner.</p><label class="field" for="org-name-input">Name</label><input id="org-name-input" maxlength="40" autocomplete="off" required value="${esc(keep.name||'')}" ${keep.error?'aria-invalid="true" aria-describedby="org-create-error"':''}><p class="form-error" id="org-create-error" role="alert">${esc(keep.error||'')}</p>${keep.upgrade?'<button type="button" class="text-button" data-upgrade="organization">See Plus</button>':''}<button class="button primary" type="submit">Create organization</button></form>`);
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
      modal(o.title,`<p class="modal-description">${esc(o.text)}</p>`);
      await orgLoad();render();
    }});
}
async function orgDecline(id){
  const inv=ORG.invites.find(i=>i.id===id);if(!inv)return;
  await orgOnce('decline',async()=>{
    try{await orgApi().decline(id);menu=null;await orgLoad();render();toast(`Invitation to ${inv.org_name} declined.`)}
    catch(e){orgFail(e)}});
}
async function orgOpen(id){
  ORG.reading=id;ORG.readText=null;render();
  try{const pages=await window.CitelyAPI.loadPages(id);if(ORG.reading===id){ORG.readText={pages};render()}}
  catch(e){if(await orgGone(e))return;if(ORG.reading===id){ORG.readText={failed:e?.message||'This file could not be opened.'};render()}}
}
async function orgUpload(files){
  const orgId=ORG.id;
  for(const file of files){
    const u={id:uid(),name:file.name,state:'reading'};ORG.uploads.push(u);render();
    try{
      const ctl=new AbortController();
      const job=await window.CitelyAPI.startUpload(file,ctl.signal,u.id,undefined,undefined,orgId);
      await window.CitelyAPI.pollUpload(job,{signal:ctl.signal,workspace:orgId,interval:1000});
      if(ORG.id!==orgId)return;
      ORG.uploads=ORG.uploads.filter(x=>x!==u);await orgLoadLibrary();await orgLoadAllow();render();toast(`${file.name} is ready.`);
    }catch(e){
      if(ORG.id!==orgId)return;
      if(await orgGone(e))return;
      u.state='failed';u.error=e?.message||'Failed';render();toast(u.error);
      setTimeout(()=>{ORG.uploads=ORG.uploads.filter(x=>x!==u);if(ORG.id===orgId)render()},6000);
    }
  }
}
function orgDeleteDocModal(id){
  const d=(ORG.lib||[]).find(x=>x.id===id);if(!d)return;
  modal('Delete this file?',`<p class="modal-description">${esc(d.filename)} will be removed for everyone in ${esc(curOrg().name)}. This cannot be undone.</p><button class="button danger" id="org-doc-delete-confirm">Delete file</button>`);
  $('#org-doc-delete-confirm').onclick=()=>orgOnce('delete-'+id,async()=>{
    try{await window.CitelyAPI.deleteDocument(id);$('#modal').close();await orgLoadLibrary();await orgLoadAllow();render();toast('File deleted.')}
    catch(e){$('#modal').close();if(await orgGone(e))return;orgFail(e);await orgLoadLibrary();render()}});
}
function orgRemoveModal(userId){
  const x=ORG.members?.members.find(m=>m.id===userId);if(!x)return;
  modal('Remove this person?',`<p class="modal-description">${esc(x.email)} loses access to ${esc(curOrg().name)} at once. Their files stay in the library as “Former member”.</p><button class="button danger" id="org-remove-confirm">Remove</button>`);
  $('#org-remove-confirm').onclick=()=>orgOnce('remove-'+userId,async()=>{
    try{await orgApi().removeMember(ORG.id,userId);$('#modal').close();await orgLoadMembers();await orgLoadAllow();render();toast(`${x.email} was removed.`)}
    catch(e){$('#modal').close();if(await orgGone(e))return;orgFail(e);await orgRefreshMembers()}});
}
function orgLeaveModal(){
  const o=curOrg();
  modal('Leave this organization?',`<p class="modal-description">You lose access to ${esc(o.name)} at once. The owner can invite you again.</p><p class="form-error" id="org-leave-error" role="alert"></p><button class="button danger" id="org-leave-confirm">Leave organization</button>`);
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
  modal('Delete this organization?',`<p class="modal-description">This removes ${esc(o.name)}, every file in it and every membership. It cannot be undone. Type the name to confirm.</p><label class="field" for="org-delete-input">Organization name</label><input id="org-delete-input" autocomplete="off" placeholder="${esc(o.name)}"><p class="form-error" id="org-delete-error" role="alert"></p><button class="button danger" id="org-delete-confirm" disabled>Delete organization</button>`);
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
  $$('[data-switch]').forEach(b=>b.onclick=()=>void orgOnce('switch',()=>orgPageChange(async()=>{orgLeaveView();currentSpace=b.dataset.switch||currentSpace;collectionId=null;folderId=null;filePlace='all';selection.clear();query='';view='home'})));
  $$('[data-org-tab]').forEach(b=>b.onclick=()=>{ORG.tab=b.dataset.orgTab;ORG.reading=null;if(ORG.tab==='settings'&&ORG.view==='members'&&!ORG.members)void orgLoadMembers().then(render);render()});
  $$('[data-org-view]').forEach(b=>b.onclick=async()=>{ORG.view=b.dataset.orgView;render();if(ORG.view==='members'){await orgLoadMembers();render()}});
  $$('[data-org-retry]').forEach(b=>b.onclick=()=>void orgOnce('library',async()=>{ORG.libState='loading';await Promise.all([orgLoadLibrary(),orgLoadAllow()]);render()}));
  $$('[data-org-members-retry]').forEach(b=>b.onclick=()=>void orgRefreshMembers());
  $$('[data-org-upload]').forEach(b=>b.onclick=()=>$('#org-upload-input')?.click());
  const input=$('#org-upload-input');if(input)input.onchange=()=>{const files=[...input.files];input.value='';if(files.length)void orgUpload(files)};
  $$('[data-org-open]').forEach(b=>b.onclick=()=>void orgOpen(b.dataset.orgOpen));
  $$('[data-org-back]').forEach(b=>b.onclick=()=>{ORG.reading=null;ORG.readText=null;render()});
  $$('[data-org-delete]').forEach(b=>b.onclick=()=>orgDeleteDocModal(b.dataset.orgDelete));
  $$('[data-remove-member]').forEach(b=>b.onclick=()=>orgRemoveModal(b.dataset.removeMember));
  $$('[data-org-leave]').forEach(b=>b.onclick=orgLeaveModal);
  $$('[data-org-delete-open]').forEach(b=>b.onclick=orgDeleteOrgModal);
  $$('select[data-role-of]').forEach(s=>s.onchange=()=>{
    const userId=s.dataset.roleOf,x=ORG.members.members.find(m=>m.id===userId),role=s.value;
    void orgOnce('role-'+userId,async()=>{
      try{await orgApi().setRole(ORG.id,userId,role);toast(`${x.email} is now ${role==='editor'?'an editor':'read-only'}.`)}
      catch(e){if(await orgGone(e))return;orgFail(e)}
      await orgRefreshMembers()});
  });
  $$('[data-resend]').forEach(b=>b.onclick=()=>{
    const inv=ORG.members.invitations.find(i=>i.id===b.dataset.resend);
    void orgOnce('resend-'+b.dataset.resend,async()=>{try{await orgApi().resend(ORG.id,inv.id);toast(`Invitation sent again to ${inv.email}.`)}catch(e){if(await orgGone(e))return;orgFail(e)}});
  });
  $$('[data-revoke]').forEach(b=>b.onclick=()=>{
    const inv=ORG.members.invitations.find(i=>i.id===b.dataset.revoke);
    void orgOnce('revoke-'+inv.id,async()=>{try{await orgApi().revoke(ORG.id,inv.id);await orgLoadMembers();render();toast(`Invitation to ${inv.email} revoked.`)}catch(e){if(await orgGone(e))return;orgFail(e)}});
  });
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
  const invite=$('#org-invite-form');
  if(invite)invite.onsubmit=e=>{e.preventDefault();
    const email=$('#org-invite-email').value.trim(),role=$('#org-invite-role').value;
    void orgOnce('invite',async()=>{
      try{
        const r=await orgApi().invite(ORG.id,email,role);
        ORG.inviteMsg=null;await orgLoadMembers();render();
        toast(r?.emailed===false?`Invitation saved for ${email}, but the email could not be sent. Use Send again.`:`Invitation sent to ${email}. It holds a place for 7 days.`);
      }catch(err){
        if(await orgGone(err))return;
        ORG.inviteMsg=err?.message||'That did not work. Try again.';render();
        const f=$('#org-invite-email');if(f){f.value=email;f.focus()}
      }});
  };
}
