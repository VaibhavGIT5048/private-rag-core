'use strict';
const $=s=>document.querySelector(s), $$=s=>[...document.querySelectorAll(s)];
const esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const clone=v=>JSON.parse(JSON.stringify(v)), uid=()=>crypto.randomUUID?crypto.randomUUID():Array.from(crypto.getRandomValues(new Uint8Array(16)),b=>b.toString(16).padStart(2,'0')).join(''), clock=()=>new Date().toLocaleTimeString([],{hour:'2-digit',minute:'2-digit'});
const theme='modernist';
const paths={file:'M6 3h8l4 4v14H6z M14 3v5h4 M9 12h6 M9 16h4',folder:'M3 6h7l2 3h9v12H3z M3 6V4h6l3 3',grid:'M3 3h7v7H3z M14 3h7v7h-7z M3 14h7v7H3z M14 14h7v7h-7z',list:'M8 6h13M8 12h13M8 18h13M3 6h1M3 12h1M3 18h1',chat:'M3 4h18v13H8l-5 4z',arrow:'M5 12h14M13 6l6 6-6 6',upload:'M12 17V3M6 9l6-6 6 6M4 17v4h16v-4',search:'M10 17a7 7 0 1 0 0-14 7 7 0 0 0 0 14M15 15l6 6',plus:'M12 4v16M4 12h16',sun:'M12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8 M12 2v2M12 20v2M2 12h2M20 12h2M5 5l1 1M18 18l1 1M5 19l1-1M18 6l1-1',note:'M5 3h14v18H5zM8 8h8M8 12h8M8 16h5',team:'M8 11a4 4 0 1 0 0-8 4 4 0 0 0 0 8M2 21v-3a6 6 0 0 1 12 0v3M16 4a4 4 0 0 1 0 8M18 15a5 5 0 0 1 4 5',save:'M4 3h14l3 3v15H3V3z M7 3v6h10V3M7 21v-8h10v8',download:'M12 3v13M7 11l5 5 5-5M3 18v3h18v-3',share:'M9 12l6-6M9 12l6 6M18 3a3 3 0 1 0 0 6 3 3 0 0 0 0-6M6 9a3 3 0 1 0 0 6 3 3 0 0 0 0-6M18 15a3 3 0 1 0 0 6 3 3 0 0 0 0-6',highlighter:'m5 16 9-12 6 5-9 12-6-5z M3 21h9',check:'m4 12 5 5L20 6',copy:'M8 8h13v13H8zM16 8V3H3v13h5',more:'M5 11v2M12 11v2M19 11v2',back:'M19 12H5M11 6l-6 6 6 6',close:'m5 5 14 14M19 5 5 19',trash:'M4 7h16 M9 7V4h6v3 M6 7l1 13h10l1-13 M10 11v6 M14 11v6'};
function ico(n){return `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="${paths[n]||paths.file}"/></svg>`}
function logo(){return `<div class="source-point" role="img" aria-label="Citely"><img class="source-point-light" src="${esc(window.CitelyAPI.asset('/branding/citely-02-evidence-accent.svg'))}" width="674" height="256" alt=""><img class="source-point-dark" src="${esc(window.CitelyAPI.asset('/branding/citely-03-night.svg'))}" width="674" height="256" alt=""></div>`}
const initialCatalog={orgs:[{id:'personal',name:'Personal',spaces:[{id:'org',name:'My workspace',docs:[],folders:[]}]}]};
let directory=[];
const pageCache=window.CitelyAPI.pages;
const R=window.CitelyAPI.ranges;
let savedAnnotations=[],annotationsReady=false,annotationError='',annotationBusy=false;
let noteBase={revision:0,content:''},notesReady=false,noteError='',activeCitationId=null,activeMessageId=null;
// When the open citation was opened, and a counter that flips the flash
// animation on each click so it replays (see annotations.css).
let citationFlashAt=-Infinity,citationFlashes=0,flashTimer=0;const FLASH_MS=3500;
function flashCitation(){
 citationFlashAt=performance.now();citationFlashes++;clearTimeout(flashTimer);
 flashTimer=setTimeout(()=>{const paper=$('#paper');if(paper)paper.classList.add('flash-done')},FLASH_MS);
}
function flashAttrs(){const elapsed=Math.round(performance.now()-citationFlashAt);return ` data-flash="${citationFlashes}" style="--flash-delay:-${Math.max(0,elapsed)}ms`+'"'}
function flashClass(){return performance.now()-citationFlashAt>FLASH_MS?' flash-done':citationFlashes%2?' flash-b':''}
const pageErrors=new Map(),pageLoading=new Set(),pageRequests=new Map();
let statusMessage='',citationNavigation=0,chatBase='';
const warnedCitations=new Set();
// Originals rendered as documents. Keyed by document id: a rendered original is
// document-level state, valid in any conversation that shows that document.
const originalInfo=new Map(),viewerRoots=new Map(),viewerLoads=new Map(),viewerFailed=new Set(),viewerPage=new Map(),viewerKinds=new Map(),viewerModules={},viewerRevealed=new Map();
// Original-file info arrives with the document list at boot. A document added
// later in the session (an upload) is looked up once, on demand.
const originalInfoAsked=new Set();let originalInfoRefresh=null;
function refreshOriginalInfo(){
 return originalInfoRefresh||=(async()=>{
  try{for(const d of await window.CitelyAPI.documents())originalInfo.set(d.id,{has:!!d.has_original,compatible:d.original_compatible!==false})}catch{}
  finally{originalInfoRefresh=null;render()}
 })();
}
const params=new URLSearchParams(location.search);
let dark=false, catalog=null, currentSpace=params.get('space')||'org',folderId=null,view='home',fileView='list',query='',selection=new Set(),deskId=params.get('desk'),desk=null,work=null,annotationRecords={},activeDocId=null,currentPage=4,zoom=100,landscape=false,dirty=false,dirtyAnn=new Set(),busy=false,mobilePane='document',highlightTool=false,tempCitations=[],docFilter='all',tabScroll=0,chatScroll=null,guest=null,signedIn=true,draft='',storageVersions=new Map();
try{dark=(localStorage.getItem('citely-'+theme+'-mode')||(matchMedia('(prefers-color-scheme: dark)').matches?'dark':'light'))==='dark'}catch{}
// The embedded demo follows the website theme without changing product sessions.
if(window.CitelyAPI.demo)window.addEventListener('message',e=>{if(e.origin!==location.origin||e.source!==parent||e.data?.type!=='citely-demo-theme'||!['light','dark'].includes(e.data.theme))return;dark=e.data.theme==='dark';if(catalog)render();});
function space(){for(const o of catalog.orgs){const w=o.spaces.find(s=>s.id===currentSpace);if(w)return w}return catalog.orgs[0].spaces[0]}
function organization(){return catalog.orgs.find(o=>o.spaces.some(w=>w.id===space().id))}
function allSpaces(){return catalog.orgs.flatMap(o=>o.spaces.map(w=>({...w,orgName:o.name})))}
function doc(id){return allSpaces().flatMap(w=>w.docs).find(d=>d.id===id)}
function scopeDocs(){return desk?.type==='folder'?space().docs.filter(d=>d.folder===desk.id):[doc(desk?.id)].filter(Boolean)}
function activeDoc(){if(!activeDocId)return scopeDocs()[0];return doc(activeDocId)||{id:activeDocId,name:tempCitations.find(c=>c.docId===activeDocId)?.source||'Document',pages:Math.max(currentPage,...(pageCache.get(activeDocId)||[]).map(p=>p.page))}}
function initials(n){return n.split(' ').slice(0,2).map(n=>n[0]||'').join('').toUpperCase()}
let toastTimer,editRevision=0,unreadMessages=false;
// Instant open: while the server wakes, the workspace is shown from the copy
// kept on this device (lib/snapshot.mjs). `connecting` holds every action
// that needs the server until boot() has loaded the real data.
// Demo allowance from /me/usage ({limited:false} for the admin or when off).
// The server enforces it; this only explains it and avoids pointless requests.
let usageInfo={limited:false};
async function refreshUsage(){try{const next=await window.CitelyAPI.usage();const changed=JSON.stringify(next)!==JSON.stringify(usageInfo);usageInfo=next;if(changed)render()}catch{}}
function allowance(kind){return usageInfo.limited?usageInfo[kind]:null}
function limitText(kind){const a=allowance(kind);if(!a)return '';const noun=kind==='questions'?'questions':'document uploads';
 return a.used>=a.limit?`You've used all ${a.limit} ${noun} in this demo. Thank you for trying Citely!`:`The live demo has reached today's ${kind==='questions'?'question':'upload'} limit. Please try again tomorrow, or explore the guided demo.`}
function usageNote(kind){const a=allowance(kind);if(!a)return '';return a.remaining>0?`${a.remaining} of ${a.limit} demo ${kind} left`:limitText(kind)}
const outOf=kind=>{const a=allowance(kind);return !!a&&a.remaining<=0};
// The upload allowance as a meter: a bar of the account's uploads plus the
// per-file limits, or the thank-you once they're used up.
function uploadMeter(){const a=allowance('uploads');if(!a)return '';
 const used=Math.min(a.used,a.limit),bar=Array.from({length:a.limit},(_,i)=>`<i class="${i<used?'used':''}"></i>`).join('');
 return `<div class="usage-meter${a.remaining<=0?' exhausted':''}" role="status" aria-label="${esc(usageNote('uploads'))}"><span class="usage-bar" aria-hidden="true">${bar}</span><span>${a.remaining>0?`<strong>${a.remaining} of ${a.limit}</strong> demo uploads left · up to ${usageInfo.max_upload_mb} MB and ${usageInfo.max_pages} pages each`:esc(limitText('uploads'))}</span></div>`}
let connecting=false,connectingSince=0,connectError='',connectTicker=0,snapshotTimer=0,lastSnapshotDesk=null,signedOut=false;
const SERVER_ACTIONS='[data-upload],[data-new-folder],[data-group],[data-move],[data-bulk-delete],[data-delete-doc],[data-delete-conversation],[data-rename],[data-manage],[data-retry],[data-retry-page],[data-share],[data-share-notes],[data-export],[data-collaborate],[data-more],[data-citation],[data-annotation],[data-delete-annotation],#save-changes,#keep-citations,#highlight-tool,#notes-history,[data-prompt]';
function connectingText(){return connectError?'Could not reach the server: '+connectError:window.CitelyAPI.wakingMessage(Date.now()-connectingSince)}
function holdForServer(){toast('Connecting to the server… this will work as soon as it is ready.')}
document.addEventListener('click',e=>{if(!window.CitelyAPI.demo)return;if(e.target.closest?.('[data-share],[data-share-notes],[data-collaborate],#more-team,#more-share,[data-manage],[data-workspaces],[data-view="team"]')){e.preventDefault();e.stopImmediatePropagation();modal('Your private workspace',`<p class="modal-description">Sharing, invitations and account management are available in the full product. This demo stays private in your browser tab and sends nothing to other people.</p><p class="fine-print">You can explore files, folders, conversations, original documents, highlights, notes and exports here.</p>`);}},true);
document.addEventListener('click',e=>{if(connecting&&e.target.closest?.(SERVER_ACTIONS)){e.preventDefault();e.stopImmediatePropagation();holdForServer()}},true);
function snapshotNow(){
 if(signedOut||connecting||!catalog||!directory[0])return;
 if(deskId&&desk&&work)lastSnapshotDesk={space:currentSpace,id:deskId,type:desk.type,name:desk.name,work:{...chatSnapshot(),notes:work.notes}};
 window.CitelyAPI.snapshot.save({savedAt:Date.now(),user:directory[0],catalog,
  documents:[...originalInfo].map(([id,o])=>({id,has_original:o.has,original_compatible:o.compatible})),desk:lastSnapshotDesk});
}
function scheduleSnapshot(){clearTimeout(snapshotTimer);snapshotTimer=setTimeout(snapshotNow,1500)}
window.addEventListener('pagehide',()=>{clearTimeout(snapshotTimer);snapshotNow()});
// Signing out removes the copy (lib/adapter.ts); never write it back afterwards.
window.addEventListener('rag:signed-out',()=>{signedOut=true;clearTimeout(snapshotTimer)});
/** Shows the workspace from this device's copy, if there is one, while the
 *  server wakes. Returns false (and leaves the boot screen) when there isn't. */
async function restoreSnapshot(){
 const user=await window.CitelyAPI.sessionUser();if(!user)return false;
 const snap=window.CitelyAPI.snapshot.load(user.id);if(!snap)return false;
 directory=[snap.user];catalog=snap.catalog;lastSnapshotDesk=snap.desk||null;
 for(const d of snap.documents||[])originalInfo.set(d.id,{has:!!d.has_original,compatible:d.original_compatible!==false});
 if(!allSpaces().some(w=>w.id===currentSpace))currentSpace=allSpaces()[0].id;
 if(deskId){
  const cached=lastSnapshotDesk&&lastSnapshotDesk.id===deskId&&lastSnapshotDesk.space===currentSpace?lastSnapshotDesk:null;
  if(!cached||!(space().folders.some(f=>f.id===deskId)||doc(deskId)))return false;   // that conversation isn't saved here
  showCachedDesk(cached);
 }
 connecting=true;connectingSince=Date.now();render();
 connectTicker=setInterval(()=>{const pill=$('#connecting-pill span');if(pill)pill.textContent=connectingText()},1000);
 return true;
}
function showCachedDesk(cached){
 desk={type:cached.type,id:cached.id,name:cached.name};work=clone(cached.work);work.notes ||= '';
 work.messages=(work.messages||[]).map(m=>({...m,citations:mapCitations(m.citations||[],desk.id)}));
 chatBase=JSON.stringify(chatSnapshot());annotationRecords={};
 const last=work.messages.filter(m=>m.role==='assistant').at(-1);tempCitations=last?.citations||[];activeMessageId=last?.id||null;
 activeDocId=tempCitations[0]?.docId||scopeDocs()[0]?.id;currentPage=tempCitations[0]?.page||1;docFilter=tempCitations.length?'cited':'all';
}
function connected(){connecting=false;connectError='';clearInterval(connectTicker)}
// Library history follows locations, not changes to a file or theme.
let libraryHistory=[],libraryHistoryIndex=-1;
const fileScrollPositions=new Map();
function syncLibraryHistory(){
 const next={space:currentSpace,folder:folderId,view};
 if(JSON.stringify(next)===JSON.stringify(libraryHistory[libraryHistoryIndex]))return;
 libraryHistory=libraryHistory.slice(0,libraryHistoryIndex+1);
 libraryHistory.push(next);libraryHistoryIndex=libraryHistory.length-1;
}
function travelLibrary(direction){
 const index=libraryHistoryIndex+direction,state=libraryHistory[index];
 if(!state)return;
 libraryHistoryIndex=index;currentSpace=state.space;folderId=state.folder;view=state.view;
 query='';selection.clear();render();
}
function historyButtons(){return `<div class="history-buttons" role="group" aria-label="Navigation history"><button class="icon-button" data-history="-1" aria-label="Go back" title="Go back" ${libraryHistoryIndex<=0?'disabled':''}>${ico('back')}</button><button class="icon-button" data-history="1" aria-label="Go forward" title="Go forward" ${libraryHistoryIndex>=libraryHistory.length-1?'disabled':''}>${ico('arrow')}</button></div>`}

function toast(t){$('#toast').textContent=t;$('#toast').classList.add('show');clearTimeout(toastTimer);toastTimer=setTimeout(()=>$('#toast').classList.remove('show'),3500)}
function modal(title,body){const m=$('#modal');m.innerHTML=`<header><h2 id="modal-title">${esc(title)}</h2><button class="icon-button" data-close aria-label="Close">${ico('close')}</button></header>${body}`;m.setAttribute('aria-labelledby','modal-title');m.dataset.theme=theme;m.dataset.dark=dark;m.querySelector('[data-close]').onclick=()=>m.close();if(!m.open)m.showModal();m.onclick=e=>{if(e.target===m)m.close()}}
function fail(e){console.error(e);toast(e.message||'Something went wrong. Please try again.')}
async function readRecord(key){const data=await window.CitelyAPI.read(key);storageVersions.set(key,data.revision);return data.value}
async function writeRecord(key,value){const data=await window.CitelyAPI.write(key,value,storageVersions.get(key)||0);storageVersions.set(key,data.revision);return data}
let catalogWrites=Promise.resolve();
function saveCatalog(){const save=catalogWrites.catch(()=>{}).then(()=>writeRecord('catalog',clone(catalog)));catalogWrites=save;return save}
// A dialog that changes the catalog. One submission at a time, with the button
// saying what is happening. A failed save may still have landed (the response
// was lost while the server woke), so the server copy is checked before an
// error is shown: if the change is there, the dialog completes normally.
async function catalogChange(form,{busyLabel,apply,landed,done,showError}){
 if(form.dataset.busy)return;form.dataset.busy='1';
 const button=form.querySelector('button.primary,button[type=submit],button:not([type])'),label=button?.textContent;
 if(button){button.disabled=true;button.textContent=busyLabel}
 const before=clone(catalog),snapshot=apply();
 try{await saveCatalog();done()}
 catch(e){
  let onServer=false;try{const fresh=await window.CitelyAPI.read('catalog');onServer=!!fresh.value&&landed(fresh.value,snapshot);if(onServer)storageVersions.set('catalog',fresh.revision)}catch{}
  if(onServer){done();return}
  catalog=before;showError(e.message);
 }finally{delete form.dataset.busy;if(button&&button.isConnected){button.disabled=false;button.textContent=label}}
}
const spaceIn=(c,id)=>c.orgs.flatMap(o=>o.spaces).find(w=>w.id===id);
function annotations(id){return {...(annotationRecords[id]||{layout:'portrait',zoom:100}),marks:savedAnnotations.filter(a=>a.document_id===id).map(a=>({...a,page:a.page_number}))}}
function newWork(){return {notes:'',members:[directory[0]],invites:[],access:'private',messages:[]}}
async function boot(){const restored=await restoreSnapshot();try{const user=await window.CitelyAPI.init();directory=[{id:user.id,name:user.name,email:user.email}];const documentsPending=window.CitelyAPI.documents();documentsPending.catch(()=>{});catalog=await readRecord('catalog');if(!catalog){catalog=clone(initialCatalog);try{await saveCatalog()}catch(e){catalog=await readRecord('catalog');if(!catalog)throw e}}if(!allSpaces().some(w=>w.id===currentSpace))currentSpace=allSpaces()[0].id;await syncDocuments(documentsPending);connected();void refreshUsage();if(deskId)await loadDesk();render();snapshotNow()}catch(e){if(restored&&connecting){connectError=e.message;render();return}$('#root').innerHTML=`<div class="boot">${logo()}<span>${esc(e.message)}</span><button class="button" onclick="location.reload()">Retry</button></div>`}}
async function loadDesk(){
 // Opening another conversation while this one is still loading must not let
 // this load finish into it: every continuation checks it is still current.
 const epoch=deskEpoch,stale=()=>epoch!==deskEpoch;
 const f=space().folders.find(f=>f.id===deskId),d=doc(deskId);
 if(!f&&!d){deskId=null;history.replaceState(null,'',window.CitelyAPI.asset('/studio.html'));toast('This item is no longer available.');return}
 desk={type:f?'folder':'file',id:deskId,name:f?.name||d.name};
 const record=await readRecord(workKey());if(stale())return;work=record;
 if(!work){work=newWork();if(desk.type==='file'){const history=await window.CitelyAPI.history(desk.id);if(stale())return;work.messages=history.flatMap(t=>[{id:t.id+'-question',role:'user',name:directory[0].name,text:t.question,time:new Date(t.created_at).toLocaleTimeString(),citations:[]},{id:t.id,role:'assistant',name:'Citely',text:t.answer,time:new Date(t.created_at).toLocaleTimeString(),citations:mapCitations(t.sources,desk.id)}]);}}
 work.notes ||= '';work.messages.forEach(m=>{m.id ||= uid();m.citations=mapCitations(m.citations||[],desk.id)});
 chatBase=JSON.stringify(chatSnapshot());annotationRecords={};
 const last=work.messages.filter(m=>m.role==='assistant').at(-1);tempCitations=last?.citations||[];activeMessageId=last?.id||null;
 activeDocId=tempCitations[0]?.docId||scopeDocs()[0]?.id;currentPage=tempCitations[0]?.page||1;setActiveView();docFilter=tempCitations.length?'cited':'all';
 render();
 await Promise.allSettled([loadNotes(),loadAnnotations(),...[...new Set([...scopeDocs().map(d=>d.id),...tempCitations.map(c=>c.docId)])].map(async id=>{const d={id};try{const view=await readRecord('view:'+d.id);if(stale())return;annotationRecords[d.id]=view||{layout:'portrait',zoom:100}}catch(e){if(!stale())notifyStatus(e.message)}await loadPageText(d.id)})]);if(stale())return;setActiveView();render();
}
function setActiveView(){const a=annotations(activeDocId);landscape=a.layout==='landscape';zoom=a.zoom||100;currentPage=Math.min(currentPage,activeDoc()?.pages||1)}
function modeButton(){return `<button class="icon-button appearance" data-mode title="Switch to ${dark?'light':'dark'} mode" aria-label="Switch to ${dark?'light':'dark'} mode">${ico('sun')}</button>`}
function background(){return '<div class="art-background" aria-hidden="true"><i></i><i></i><i></i><div class="grid-lines"></div></div>'}
function render(){if(!catalog)return;
 // Re-rendering replaces the whole workspace, which used to drop keyboard
 // focus: typing in the notes or question box while something loaded in the
 // background lost keystrokes. Remember the focused field and caret, restore
 // them below.
 const focused=document.activeElement,focusId=focused?.id&&$('#root')?.contains(focused)?focused.id:null;
 const caret=focusId&&typeof focused.selectionStart==='number'?[focused.selectionStart,focused.selectionEnd,focused.scrollTop]:null;
 const viewerFocus=focused?.closest?.('[data-original-host]')?.dataset.documentId;
 renderNow();
 if(viewerFocus&&document.activeElement===document.body)viewerModule(viewerFocus)?.restoreFocus?.(viewerRoots.get(viewerFocus));
 if(focusId){const el=document.getElementById(focusId);if(el&&el!==document.activeElement&&!el.disabled){el.focus({preventScroll:true});if(caret&&el.setSelectionRange){try{el.setSelectionRange(caret[0],caret[1]);el.scrollTop=caret[2]}catch{}}}}
}
function renderNow(){syncUploadScope();if(!deskId&&!guest)syncLibraryHistory();const oldFiles=$('#file-items');if(oldFiles)fileScrollPositions.set(oldFiles.dataset.scrollKey,oldFiles.scrollTop);const old=$('#messages');if(old)chatScroll=old.scrollTop;document.body.dataset.theme=theme;document.body.dataset.mode=dark?'dark':'light';document.body.className=deskId?'desk-body':!guest&&view==='home'?'library-files':'';$('#root').innerHTML=background()+(deskId&&desk?deskHTML():libraryHTML())+(connecting?`<div class="connecting-pill" id="connecting-pill" role="status"><span>${esc(connectingText())}</span>${connectError?'<button class="text-button" onclick="location.reload()">Retry</button>':''}</div>`:'');if(!connecting)scheduleSnapshot();if(deskId&&desk){paintPageText();mountOriginal();$('#notes-editor').value=work.notes;}bindCommon();if(deskId&&desk)bindDesk();else bindLibrary();const files=$('#file-items');if(files)files.scrollTop=fileScrollPositions.get(files.dataset.scrollKey)||0}
function libraryHTML(){const o=organization(),w=space();return `<div class="library-shell"><aside class="library-nav"><a class="brand" href="${window.CitelyAPI.asset('/')}" aria-label="Citely website">${logo()}</a><button class="workspace-button" data-workspaces><span class="workspace-avatar">${esc(initials(o.name))}</span><span><small>${esc(o.name)}</small><strong>${esc(w.name)}</strong></span><b>⌄</b></button><nav>${[['home','folder','Files'],['overview','grid','Overview'],['team','team','Team']].map(([v,i,n])=>`<button data-view="${v}" class="${view===v?'active':''}">${ico(i)}<span>${n}</span></button>`).join('')}</nav><div class="nav-bottom"><button class="avatar" data-logout title="Sign out" aria-label="Sign out">${esc(initials(directory[0].name))}</button><div><strong>${esc(directory[0].name)}</strong><small>${esc(directory[0].email)}</small></div>${modeButton()}</div></aside><main class="library-main"><header class="library-top"><div>${view!=='home'?historyButtons():''}<span>${esc(o.name)}</span><b>/</b><strong>${esc(w.name)}</strong></div><div class="toolbar-actions">${modeButton()}<button class="button quiet" data-manage>${ico('copy')}<span>Copy / export workspace</span></button></div></header>${view==='overview'?overviewHTML():view==='team'?teamHTML():filesHTML()}</main></div>`}
function filesHTML(){const w=space(),f=w.folders.find(f=>f.id===folderId);return `<div class="library-content"><div class="library-title"><div><span class="eyebrow">THE KNOWLEDGE INDEX</span><h1>${f?esc(f.name):'Think clearly.'}</h1><p>${f?'One folder. Multiple sources. A connected conversation.':'Files, conversations, and the notes worth keeping.'}</p></div><div class="title-side"><div class="title-actions">${f?`<button class="button primary" data-open="${f.id}">${ico('chat')}Chat with folder →</button>`:`<button class="button" data-new-folder>${ico('plus')}New folder</button>`}<button class="button ${f?'':'primary'}" data-upload ${outOf('uploads')?'data-exhausted':''}>${ico('upload')}Upload</button></div>${uploadMeter()}</div></div>${!f?`<div class="workspace-summary"><div class="summary-label">01 / WORKING COLLECTION</div><strong>${w.docs.length}<span> documents</span></strong><strong>${w.folders.length}<span> ${w.folders.length===1?'folder':'folders'}</span></strong><p>Start with a source.<br>Leave with an answer.</p><button class="text-button" data-tour>See the workflow ${ico('arrow')}</button></div>`:''}<div class="finder"><div class="finder-toolbar"><div class="finder-location">${historyButtons()}<div class="breadcrumb"><button data-root-folder>${ico('folder')}All files</button>${f?`<span>/</span><strong>${esc(f.name)}</strong>`:''}</div></div><div class="finder-controls"><label class="search">${ico('search')}<input id="file-search" value="${esc(query)}" placeholder="Find a file…" aria-label="Search files"></label><div class="view-switch" role="group" aria-label="File view"><button data-fileview="list" class="${fileView==='list'?'active':''}" aria-label="List view">${ico('list')}</button><button data-fileview="grid" class="${fileView==='grid'?'active':''}" aria-label="Grid view">${ico('grid')}</button></div></div></div><div class="selection-bar ${selection.size?'has-selection':''}"><label><input type="checkbox" id="select-all" ${visibleDocs().length&&visibleDocs().every(d=>selection.has(d.id))?'checked':''}>${selection.size?selection.size+' selected':'Select files'}</label><div>${selection.size?`<button class="text-button" data-group>${ico('folder')}New folder with selection</button><button class="text-button" data-move>Move to folder</button><button class="text-button destructive" data-bulk-delete>${ico('trash')}Delete</button><button class="text-button" data-clear>Clear</button>`:'<span class="muted">Open a file or folder to chat</span>'}</div></div><div id="file-items" role="region" aria-label="Files and folders" tabindex="0" data-scroll-key="${esc(currentSpace+':'+(folderId||'root'))}">${itemsHTML()}</div><footer class="finder-footer"><span>${f?w.docs.filter(d=>d.folder===f.id).length:w.docs.length} documents ${f?'in this folder':'in workspace'}</span><span>Your documents · saved notes & annotations</span></footer></div><div class="library-caption"><span>CITELY — GROUNDED ANSWERS, CITED.</span><button class="text-button" data-rename>Rename workspace</button></div></div>`}
function visibleDocs(){return space().docs.filter(d=>(query?true:d.folder===folderId)&&d.name.toLowerCase().includes(query.toLowerCase()))}
function visibleFolders(){return folderId?[]:space().folders.filter(f=>f.name.toLowerCase().includes(query.toLowerCase()))}
function itemsHTML(){const ds=visibleDocs(),fs=visibleFolders();if(!ds.length&&!fs.length)return `<div class="empty"><span>${ico('folder')}</span><h3>${query?'No matching files':'A little room to think.'}</h3><p>${query?'Try another name.':'Upload documents or move files into this folder.'}</p><button class="button" data-upload>Add a document</button></div>`;return `<div class="file-collection ${fileView}">${fileView==='list'?'<div class="file-head"><span></span><span>Name</span><span>Type / size</span><span>Status</span><span></span></div>':''}${fs.map((f,index)=>`<div class="file-row folder-row" style="--i:${Math.min(index,8)}"><span class="row-check"></span><button class="file-name" data-folder="${f.id}"><span class="file-symbol folder">${ico('folder')}</span><span><strong>${esc(f.name)}</strong><small>${space().docs.filter(d=>d.folder===f.id).length} documents · connected sources</small></span></button><span class="file-meta">Folder</span><span class="status">Collection</span><button class="row-action" data-open="${f.id}" ${!space().docs.some(d=>d.folder===f.id)?'disabled':''}>Chat with folder →</button></div>`).join('')}${ds.map((d,index)=>`<div data-file-id="${esc(d.id)}" class="file-row ${selection.has(d.id)?'selected':''}" style="--i:${Math.min(fs.length+index,8)}"><label class="row-check"><input type="checkbox" aria-label="Select ${esc(d.name)}" data-select="${d.id}" ${selection.has(d.id)?'checked':''}></label><button class="file-name" data-open="${d.id}"><span class="file-symbol">${ico('file')}</span><span><strong>${esc(d.name)}</strong><small>${d.pages} pages · ${d.added||'Today'}</small></span></button><span class="file-meta">${esc(d.name.split('.').pop().toUpperCase())} · ${esc(d.size)}</span><span class="status ${d.status==='Ready'?'ready':d.status==='Failed'?'failed':'processing'}">${esc(d.status)}${d.uploadError?`<small role="status">${esc(d.uploadError)}</small>`:d.uploadNote?`<small role="status">${esc(d.uploadNote)}</small>`:''}</span><span class="row-actions"><button class="row-action" ${d.status==='Failed'||d.uploadError?`data-retry="${d.id}"`:`data-open="${d.id}"`} ${!['Ready','Failed'].includes(d.status)&&!d.uploadError?'disabled':''}>${d.uploadError?'Retry status':d.status==='Ready'?'Open chat →':d.status==='Failed'?'Retry upload':'Preparing…'}</button><button class="icon-button row-delete" data-delete-doc="${d.id}" aria-label="Delete ${esc(d.name)}" title="Delete ${esc(d.name)}">${ico('trash')}</button></span></div>`).join('')}</div>`}
function overviewHTML(){return `<div class="overview-content"><section class="overview-hero"><div><span class="eyebrow">KNOWLEDGE, WITH A POINT OF VIEW.</span><h1>Less searching.<br>More <em>understanding.</em></h1><p>A document is a starting point. Connect your files, ask better questions, and keep the evidence close.</p><div class="inline-actions"><button class="button primary" data-view="home">Open your files ${ico('arrow')}</button><button class="button" data-tour>▷ Watch the workflow</button></div></div><div class="editorial-sample"><div class="sample-top">CITELY / SOURCE 01<span>04</span></div><h2>What changed<br>this year?</h2><div class="sample-answer">Revenue grew <strong>24%</strong>, driven by enterprise expansion.<sup>1</sup></div><div class="sample-source">ANNUAL REPORT · PAGE 4<br><mark>Enterprise customers represented 62% of total revenue.</mark></div><button class="text-button" data-open="${space().folders[0]?.id||space().docs[0]?.id||''}">Explore a conversation ↗</button></div></section><section class="workflow-strip">${[['01','Collect','Bring related files into a folder.'],['02','Converse','Ask across the whole collection.'],['03','Keep','Save notes and the passages that matter.']].map(([n,h,t])=>`<div><span>${n}</span><h3>${h}</h3><p>${t}</p></div>`).join('')}</section><section class="faq"><div><span class="eyebrow">A FEW GOOD QUESTIONS</span><h2>Clarity starts here.</h2></div><div>${[['How does a folder chat work?','Ask a question across the files in a folder. Cited files appear in the source strip. Selecting a citation opens its file and passage in the central preview.'],['What does Save changes keep?','Notes, chat messages, and annotations are saved to your account. Original PDF bytes are not retained by the backend.'],['Can I take my work elsewhere?','Copy a workspace or export its documents’ metadata, folders, chats, notes, and annotations as a JSON bundle. Exports do not include original PDF bytes.'],['Are these real AI answers?','Answers are generated from your uploaded sources and include citations. The viewer shows the extracted source text.'],['How does sharing work here?','Your work is private. Shared-user permissions and public links are not supported yet; export a copy to share yourself.']].map(([q,a])=>`<details><summary>${q}</summary><p>${a}</p></details>`).join('')}</div></section></div>`}
function teamHTML(){return `<div class="library-content"><div class="library-title"><div><span class="eyebrow">SHARED THINKING</span><h1>Better, together.</h1><p>Your connected conversations in one place.</p></div></div><div class="team-introduction"><div class="avatars">${directory.slice(0,3).map(u=>`<span>${esc(initials(u.name))}</span>`).join('')}</div><div><h2>Bring people into the conversation.</h2><p>Open a file or folder chat, then choose Collaborate in the top toolbar.</p></div></div><div class="team-conversations">${space().folders.map(f=>`<button data-open="${f.id}"><span class="file-symbol folder">${ico('folder')}</span><strong>${esc(f.name)}</strong><span>Open shared workspace ↗</span></button>`).join('')}${space().docs.filter(d=>!d.folder).map(d=>`<button data-open="${d.id}"><span class="file-symbol">${ico('file')}</span><strong>${esc(d.name)}</strong><span>Open conversation ↗</span></button>`).join('')}</div><p class="fine-print">Team invitations and shared-user permissions are not supported by the current backend.</p></div>`}
function workKey(){return 'chat:'+currentSpace+':'+desk.id}
function deskHTML(){return `<div class="desk-shell"><header class="desk-header"><a class="desk-back-home" href="${window.CitelyAPI.asset('/studio.html')}?space=${encodeURIComponent(currentSpace)}" aria-label="Back to Home" title="Back to Home">${ico('back')}<span>Back to Home</span></a><div class="desk-identity"><small>${esc(space().name)} / ${desk.type==='folder'?'Folder conversation':'Document conversation'}</small><strong>${esc(desk.name)}</strong></div><div class="desk-actions"><span class="save-state" id="save-state" role="status" aria-live="polite">${busy?'Saving…':dirty?'Unsaved changes':'All changes saved'}</span><button class="button primary" id="save-changes" aria-label="Save changes" ${busy?'disabled':''}>${ico('save')}<span>${busy?'Saving…':'Save changes'}</span></button><div class="wide-actions"><button class="button" data-collaborate>${ico('team')}Collaborate</button><button class="button" data-export>${ico('download')}Export</button><button class="button" data-share>${ico('share')}Share</button><button class="button destructive" data-delete-conversation aria-label="Delete this conversation">${ico('trash')}Delete</button></div><button class="button compact-more" data-more>${ico('more')}More</button>${modeButton()}</div></header><div class="desk-mobile-tabs"><button data-pane="chat" class="${mobilePane==='chat'?'active':''}">${ico('chat')}Chat</button><button data-pane="document" class="${mobilePane==='document'?'active':''}">${ico('file')}Document</button><button data-pane="notes" class="${mobilePane==='notes'?'active':''}">${ico('note')}Notes</button></div><div class="desk-panes" data-pane="${mobilePane}"><section class="conversation-pane"><div class="pane-heading"><div><span class="eyebrow">01 / CONVERSATION</span><h2>${desk.type==='folder'?'Ask the collection':'Ask this document'}</h2></div><span class="avatars small" title="${work.members.map(u=>esc(u.name)).join(', ')}">${work.members.map(u=>`<span>${esc(initials(u.name))}</span>`).join('')}</span></div><div class="message-region"><div class="messages" id="messages" role="log" aria-label="Chat messages" aria-live="polite"><div class="conversation-date">${scopeDocs().length} ${scopeDocs().length===1?'source':'sources'} · Grounded answers</div>${work.messages.map(messageHTML).join('')}</div><button class="new-messages" id="new-messages" ${unreadMessages?'':'hidden'}>↓ New messages</button></div><form id="chat-form" class="composer"><div class="prompt-suggestions">${window.CitelyAPI.demo?window.CitelyAPI.demo.prompts(scopeDocs().map(d=>d.id)).map(p=>`<button type="button" data-prompt="${esc(p.question)}">${esc(p.label)}</button>`).join(''):'<button type="button" data-prompt="Summarize the key financial takeaways.">Key takeaways</button><button type="button" data-prompt="What are the main risks?">Main risks</button>'}</div><div class="composer-box"><textarea id="message-input" aria-label="Message Citely" ${outOf('questions')?'disabled':''} placeholder="${outOf('questions')?esc(limitText('questions')):connecting?'Connecting to the server… you can type, and send once it is ready':`Ask a question about ${desk.type==='folder'?'these files':'this document'}…`}" rows="2">${esc(draft)}</textarea><div><span>${ico(desk.type==='folder'?'folder':'file')}${scopeDocs().length} ${scopeDocs().length===1?'source':'sources'} connected</span><button aria-label="Send message" type="submit" ${outOf('questions')?'disabled':''}>↑</button></div></div><small>${usageInfo.limited?`<span class="usage-note${outOf('questions')?' exhausted':''}" role="status">${esc(usageNote('questions'))}</span> · `:''}Enter to send · Shift + Enter for a new line</small></form></section><section class="document-pane"><div class="source-strip"><div class="source-strip-label"><strong>Sources <small>${scopeDocs().length}</small></strong><div class="source-filter"><button data-source-filter="cited" class="${docFilter==='cited'?'active':''}" ${!tempCitations.length?'disabled':''}>Cited</button><button data-source-filter="all" class="${docFilter==='all'?'active':''}">All files</button></div></div><div class="source-tabs">${sourceTabs()}</div></div><div class="preview-toolbar"><div class="zoom-control"><button data-zoom="-10" aria-label="Zoom out">−</button><button id="zoom-reset" title="Fit to width">${zoom}%</button><button data-zoom="10" aria-label="Zoom in">+</button></div><div class="orientation-control"><button data-layout="portrait" class="${!landscape?'active':''}">Portrait</button><button data-layout="landscape" class="${landscape?'active':''}">Landscape</button></div><div class="page-control"><button data-page="-1" aria-label="Previous page">‹</button><span>${currentPage} / ${activeDoc()?.pages||1}</span><button data-page="1" aria-label="Next page">›</button></div></div><div class="paper-viewport" id="paper-viewport">${paperHTML()}</div><div class="preview-foot"><span><i class="citation-dot"></i> Blue: opened citation (fades)</span><span><i class="saved-dot"></i> Yellow: saved highlight</span></div></section><aside class="notes-pane"><div class="pane-heading"><div><span class="eyebrow">03 / YOUR THINKING</span><h2>Notes & highlights</h2></div><button class="icon-button" data-share-notes aria-label="Share notes">${ico('share')}</button></div><div class="notes-tools"><button id="highlight-tool" class="${highlightTool?'active':''}">${ico('highlighter')}Highlighter</button><button id="keep-citations" ${!tempCitations.length||annotationBusy||!annotationsReady?'disabled':''}>${ico('plus')}${annotationBusy?'Saving…':'Keep citations'}</button></div><div class="highlight-hint" id="highlight-hint" role="status">${statusMessage?esc(statusMessage):highlightTool?(viewerKind(activeDoc())==='xlsx'?'Select cells in the sheet to add a highlight.':'Select text in the preview to add a highlight.'):'Keep a cited passage, or select text with the highlighter.'}</div><div class="notes-label"><label for="notes-editor">Working notes</label> <button class="text-button" id="notes-history">History</button></div><div class="notes-label" role="status">${notesReady?'Revision '+noteBase.revision:esc(noteError||'Loading notes…')}${noteError?'<button class="text-button" id="retry-notes">Retry</button>':''}</div><textarea id="notes-editor" ${!notesReady?'disabled':''} placeholder="What matters? Capture your thinking here…">${esc(work.notes)}</textarea><div class="saved-highlights"><div class="highlights-heading"><strong>Highlights</strong><span>${savedAnnotations.length}</span></div><div id="highlight-list">${highlightsHTML()}</div></div><footer class="notes-footer"><button class="text-button" data-share-notes>Share notes ↗</button><span>Save changes to keep your edits.</span></footer></aside></div></div>`}
function messageHTML(m,i){return `<article class="message ${m.role==='assistant'?'assistant':m.name===directory[0].name?'own':'peer'}"><div class="message-meta"><strong>${m.role==='assistant'?'<img class="source-point-icon" src="'+esc(window.CitelyAPI.asset('/branding/citely-04-app-tile.svg'))+'" width="256" height="256" alt="" aria-hidden="true"> ':''}${esc(m.name)}</strong><time>${esc(m.time)}</time></div><div class="message-body">${esc(m.text).replace(/\n/g,'<br>')}</div>${m.citations?.length?`<div class="citation-links">${m.citations.some(c=>c.evidence_role==='legacy-context')?'<small>Retrieved sources for this older answer; passage usage was not recorded.</small>':''}${m.citations.map((c,j)=>`<button data-citation="${esc(c.citation_id)}" data-turn="${esc(m.id)}" aria-pressed="${activeMessageId===m.id&&activeCitationId===c.citation_id}" title="${esc(doc(c.docId)?.name||'Source')}"><b>${j+1}</b>${esc((doc(c.docId)?.name||'Source').replace('.pdf',''))} · ${anchorLabel(c.anchor)||'p.'+c.page}${c.quote?`<small class="citation-preview">${esc(c.quote.replace(/\s+/g,' ').slice(0,110))}</small>`:''}${citationUnavailable(c)?'<small>Precise passage location unavailable.</small>':''}</button>`).join('')}</div>`:''}${m.role==='assistant'?`<div class="message-tools"><span>${window.CitelyAPI.demo?'Prepared sample answer':'Grounded answer'}</span><button data-note-answer="${i}" ${!notesReady?'disabled':''}>Add to notes ↗</button></div>`:''}</article>`}

// "Regions A3:F3" or "Slide 4" reads better than a page number.
function anchorLabel(a){return a?.format==='xlsx'?esc(a.sheet_name+' '+a.range):a?.format==='pptx'?'Slide '+(a.slide_index+1):''}
function sourceTabs(){let ds=[...new Map([...scopeDocs(),...tempCitations.map(c=>doc(c.docId)).filter(Boolean)].map(d=>[d.id,d])).values()];if(docFilter==='cited'&&tempCitations.length)ds=ds.filter(d=>tempCitations.some(c=>c.docId===d.id));return ds.map(d=>`<button data-source="${d.id}" class="${activeDocId===d.id?'active':''}">${ico('file')}<span>${esc(d.name)}</span>${tempCitations.some(c=>c.docId===d.id)?'<b>↗</b>':''}</button>`).join('')}
// Which viewer a file's original would open in, if that viewer is enabled.
function viewerFor(d){
 const v=window.CitelyAPI.viewers||{},name=d?.name||'';
 return v.docx&&/\.docx$/i.test(name)?'docx':v.xlsx&&/\.xlsx$/i.test(name)?'xlsx':v.pptx&&/\.pptx$/i.test(name)?'pptx':null;
}
function viewerKind(d){
 if(!d||viewerFailed.has(d.id)||!originalInfo.get(d.id)?.has)return null;
 return viewerFor(d);
}
const viewerModule=id=>viewerModules[viewerKinds.get(id)];
// Spreadsheets and decks address their own units (cells, shapes) and scroll
// themselves; documents are text ranges inside the paper.
const pagedViewer=kind=>kind==='xlsx'||kind==='pptx';
function paperHTML(){
 const d=activeDoc();if(!d)return '<div class="empty"><h3>No source files yet.</h3><p>Add ready files to this folder to begin.</p></div>';
 if(connecting)return `<div class="empty connecting-doc" role="status"><h3>Connecting to the server…</h3><p>${esc(d.name)} will open here as soon as it is ready.</p></div>`;
 const kind=viewerKind(d);
 // Spreadsheets and decks scale themselves (CSS zoom would skew their geometry).
 if(kind)return `<div class="original-paper${kind==='xlsx'?' original-sheet':kind==='pptx'?' original-slides':''}${flashClass()}" id="paper"${flashAttrs().replace('style="',pagedViewer(kind)?'style="':`style="--zoom:${zoom/100};`)}><div class="original-host" data-original-host data-viewer-kind="${kind}" data-document-id="${esc(d.id)}">${viewerRoots.has(d.id)?'':'<p role="status" class="original-status">Opening the original document…</p>'}</div></div>`;
 const page=pageFor(d.id,currentPage);
 let text=page?`<p class="page-text" data-page-text data-document-id="${esc(d.id)}" data-page-number="${currentPage}"></p>`:`<p role="status">${pageLoading.has(d.id)?'Loading page text…':esc(pageErrors.get(d.id)||'Page text unavailable.')} ${pageLoading.has(d.id)?'':`<button class="text-button" data-retry-page="${esc(d.id)}">Retry</button>`}</p>`;
 return `<article class="paper ${landscape?'landscape':''} ${highlightTool?'highlight-enabled':''}${flashClass()}" id="paper"${flashAttrs().replace('style="',`style="--zoom:${zoom/100};`)}><header class="paper-brand"><strong>Citely</strong><span>${esc(d.name.replace('.pdf','').toUpperCase())}</span></header><div class="paper-kicker">${String(currentPage).padStart(2,'0')} / EXTRACTED DOCUMENT TEXT</div><h1>${esc(d.name)}</h1><div class="paper-rule"></div><h3>Extracted document text</h3>${text}<div class="paper-foot"><span>EXTRACTED SOURCE TEXT</span><b>${currentPage}</b></div></article>`;
}
function highlightsHTML(){if(!annotationsReady)return `<p role="status" class="empty-highlights">${esc(annotationError||'Loading annotations…')}${annotationError?'<button class="text-button" id="retry-annotations">Retry</button>':''}</p>`;return savedAnnotations.length?savedAnnotations.map(a=>`<div class="highlight-card"><button data-annotation="${esc(a.id)}"><small>${esc(doc(a.document_id)?.name||'Document')} · ${anchorLabel(a.anchor)||'p.'+a.page_number}</small><q>${esc(a.quote)}</q>${annotationUnavailable(a)?'<small>Highlight belongs to an older extraction or has no precise location.</small>':''}</button><button class="remove-highlight" data-delete-annotation="${esc(a.id)}" aria-label="Delete highlight from ${esc(doc(a.document_id)?.name||'document')}, page ${a.page_number}" ${annotationBusy?'disabled':''}>×</button></div>`).join(''):'<p class="empty-highlights">A good passage is worth keeping.<br>Your highlights will appear here.</p>'}

function markDirty(){editRevision++;dirty=true;const s=$('#save-state');if(s)s.textContent='Unsaved changes'}
async function saveChanges(){
 if(busy)return;busy=true;const revision=editRevision,snapshot=chatSnapshot(),pending=[...dirtyAnn].map(id=>[id,{layout:annotations(id).layout,zoom:annotations(id).zoom}]);render();
 try{
  if(!notesReady)throw Error(noteError||'Wait for notes to finish loading.');
  if(work.notes!==noteBase.content){const saved=await window.CitelyAPI.saveNote(conversationId(),work.notes,noteBase.revision,currentSpace);noteBase=saved;}
  for(const [id,value] of pending){await writeRecord('view:'+id,value);if(annotations(id).layout===value.layout&&annotations(id).zoom===value.zoom)dirtyAnn.delete(id)}
  await writeRecord(workKey(),snapshot);chatBase=JSON.stringify(snapshot);dirty=editRevision!==revision||work.notes!==noteBase.content||dirtyAnn.size>0;notifyStatus(dirty?'Saved. Newer edits are still unsaved.':'All changes saved');
 }catch(e){dirty=true;if(e.status===409&&work.notes!==noteBase.content)await noteConflict();else notifyStatus(e.message)}finally{busy=false;render()}
}


function bindCommon(){if(window.CitelyAPI.demo)$$('a.brand').forEach(a=>a.target='_top');$('[data-logout]')?.addEventListener('click',()=>window.CitelyAPI.logout());$$('button[data-mode]').forEach(b=>b.onclick=()=>{dark=!dark;try{localStorage.setItem('citely-'+theme+'-mode',dark?'dark':'light')}catch{}render()});$$('[data-view]').forEach(b=>b.onclick=()=>{view=b.dataset.view;render()});$$('[data-open]').forEach(b=>b.onclick=()=>openDesk(b.dataset.open));$$('[data-tour]').forEach(b=>b.onclick=()=>tourModal(0));$$('[data-workspaces]').forEach(b=>b.onclick=workspacePicker);$$('[data-upload]').forEach(b=>b.onclick=uploadModal)}
function bindLibrary(){$$('[data-history]').forEach(b=>b.onclick=()=>travelLibrary(Number(b.dataset.history)));$('[data-manage]')?.addEventListener('click',manageWorkspace);if(view!=='home'){return}$('#file-search').oninput=e=>{query=e.target.value;selection.clear();$('#file-items').innerHTML=itemsHTML();$('#file-items').scrollTop=0;bindFileItems()};$$('[data-fileview]').forEach(b=>b.onclick=()=>{fileView=b.dataset.fileview;render()});$('#select-all').onchange=e=>{selection=e.target.checked?new Set(visibleDocs().map(d=>d.id)):new Set();render()};$$('[data-new-folder],[data-group]').forEach(b=>b.onclick=()=>folderModal());$('[data-clear]')?.addEventListener('click',()=>{selection.clear();render()});$('[data-move]')?.addEventListener('click',moveModal);$('[data-bulk-delete]')?.addEventListener('click',()=>confirmDeleteDocuments([...selection]));$('[data-root-folder]').onclick=()=>{folderId=null;selection.clear();query='';render()};$('[data-rename]').onclick=()=>workspaceForm('rename');bindFileItems()}
function bindFileItems(){$$('[data-folder]').forEach(b=>b.onclick=()=>{folderId=b.dataset.folder;query='';selection.clear();render()});$$('[data-select]').forEach(b=>b.onchange=()=>{b.checked?selection.add(b.dataset.select):selection.delete(b.dataset.select);setTimeout(render,0)});$$('[data-open]').forEach(b=>b.onclick=()=>openDesk(b.dataset.open));$$('[data-upload]').forEach(b=>b.onclick=uploadModal);$$('[data-retry]').forEach(b=>b.onclick=()=>retryUpload(b.dataset.retry));$$('[data-delete-doc]').forEach(b=>b.onclick=(e)=>{e.stopPropagation();confirmDeleteDocuments([b.dataset.deleteDoc])})}
// ---- In-page navigation -------------------------------------------------
// Home and conversations swap in place instead of reloading the page (which
// re-ran the whole boot sequence on every click). Leaving a conversation
// in-page is only allowed when nothing it started is still in flight; then no
// late response can land in another view. Otherwise it falls back to a full
// reload — exactly the old behaviour — so data integrity never depends on it.
let leavingConfirmed=false;
// Incremented whenever the conversation view is torn down. A read that
// resolves after its view is gone sees a different epoch and does nothing.
let deskEpoch=0;
const studioUrl=q=>window.CitelyAPI.asset('/studio.html')+q;
const deskUrl=id=>studioUrl('?desk='+encodeURIComponent(id)+'&space='+encodeURIComponent(currentSpace));
function deskIdle(){return window.CitelyAPI.inflightWrites()===0&&!busy&&!annotationBusy}
function resetDeskState(){
 deskEpoch++;
 savedAnnotations=[];annotationsReady=false;annotationError='';annotationBusy=false;
 noteBase={revision:0,content:''};notesReady=false;noteError='';activeCitationId=null;activeMessageId=null;
 statusMessage='';citationNavigation++;chatBase='';warnedCitations.clear();
 desk=null;work=null;annotationRecords={};activeDocId=null;currentPage=4;zoom=100;landscape=false;
 dirty=false;dirtyAnn=new Set();busy=false;mobilePane='document';highlightTool=false;tempCitations=[];
 docFilter='all';tabScroll=0;chatScroll=null;draft='';
}
function closeModal(){const m=$('#modal');if(m?.open)m.close()}
async function enterDesk(id){
 closeModal();resetDeskState();deskId=id;
 // Still waking: show the conversation saved on this device; boot() loads the real one.
 if(connecting){if(lastSnapshotDesk?.id===id)showCachedDesk(lastSnapshotDesk);render();return}
 try{await loadDesk()}catch(e){if(deskId===id){notifyStatus(e.message);toast(e.message)}}
 // Render unless a newer navigation has taken over (deskId is null when the
 // item turned out to be gone and loadDesk fell back to Home).
 if(deskId===id||deskId===null)render();
}
/** Returns false if the user chose to stay. */
function leaveDesk(push=true){
 if(dirty&&!confirm('You have unsaved changes in this conversation. Leave without saving?'))return false;
 const url=studioUrl('?space='+encodeURIComponent(currentSpace));
 if(!deskIdle()){leavingConfirmed=true;location.assign(url);return true}
 if(push)history.pushState({space:currentSpace},'',url);
 closeModal();resetDeskState();deskId=null;view='home';render();return true;
}
window.addEventListener('popstate',()=>{
 const p=new URLSearchParams(location.search),target=p.get('desk');
 if(deskId&&target!==deskId){
  if(dirty&&!confirm('You have unsaved changes in this conversation. Leave without saving?')){history.pushState({desk:deskId,space:currentSpace},'',deskUrl(deskId));return}
  if(!deskIdle()){leavingConfirmed=true;location.reload();return}
  closeModal();resetDeskState();deskId=null;
 }
 currentSpace=p.get('space')||currentSpace;
 if(target&&target!==deskId)void enterDesk(target);else{view='home';render()}
});
async function openDesk(id){if(!id){toast('Upload a document first.');return}if(connecting&&!(lastSnapshotDesk&&lastSnapshotDesk.id===id&&lastSnapshotDesk.space===currentSpace)){holdForServer();return}const d=doc(id);if(d&&d.status!=='Ready'){toast('Wait until this document is ready.');return}const f=space().folders.find(f=>f.id===id);if(f&&!space().docs.some(d=>d.folder===id&&d.status==='Ready')){toast('Add a ready document to this folder first.');return}history.pushState({desk:id,space:currentSpace},'',deskUrl(id));void enterDesk(id)}
function bindDesk(){$('.desk-back-home')?.addEventListener('click',e=>{if(e.button!==0||e.metaKey||e.ctrlKey||e.shiftKey||e.altKey)return;e.preventDefault();leaveDesk()});const m=$('#messages');m.scrollTop=chatScroll===null?m.scrollHeight:chatScroll;m.onscroll=()=>{chatScroll=m.scrollTop;if(m.scrollHeight-m.scrollTop-m.clientHeight<60){unreadMessages=false;$('#new-messages').hidden=true}};$('#new-messages').onclick=()=>{m.scrollTop=m.scrollHeight};$('#chat-form').onsubmit=e=>{e.preventDefault();sendMessage()};$('#message-input').oninput=e=>draft=e.target.value;$('#message-input').onkeydown=e=>{if(e.key==='Enter'&&!e.shiftKey&&!e.isComposing){e.preventDefault();sendMessage()}};$$('[data-prompt]').forEach(b=>b.onclick=()=>{draft=b.dataset.prompt;sendMessage()});$('#notes-editor').oninput=e=>{work.notes=e.target.value;markDirty()};$('#notes-history').onclick=noteHistory;$('#retry-notes')?.addEventListener('click',loadNotes);$('#retry-annotations')?.addEventListener('click',loadAnnotations);$$('[data-retry-page]').forEach(b=>b.onclick=()=>loadPageText(b.dataset.retryPage));$('#save-changes').onclick=saveChanges;$$('[data-citation]').forEach(b=>b.onclick=()=>showCitation(b.dataset.turn,b.dataset.citation));$$('[data-note-answer]').forEach(b=>b.onclick=()=>{const m=work.messages[Number(b.dataset.noteAnswer)];work.notes+=(work.notes?'\n\n':'')+m.text+(m.citations?.length?'\nSources: '+m.citations.map(c=>(doc(c.docId)?.name||'Source')+' p.'+c.page).join('; '):'');markDirty();render();toast('Answer added to notes')});$$('[data-source-filter]').forEach(b=>b.onclick=()=>{docFilter=b.dataset.sourceFilter;if(docFilter==='cited'&&!tempCitations.some(c=>c.docId===activeDocId)&&tempCitations.length){activeDocId=tempCitations[0].docId;setActiveView()}render()});$$('[data-source]').forEach(b=>b.onclick=()=>{activeDocId=b.dataset.source;currentPage=tempCitations.find(c=>c.docId===activeDocId)?.page||1;setActiveView();render()});$$('[data-zoom]').forEach(b=>b.onclick=()=>{zoom=Math.max(50,Math.min(180,zoom+Number(b.dataset.zoom)));updatePreviewSettings()});$('#zoom-reset').onclick=()=>{zoom=100;updatePreviewSettings()};$$('[data-layout]').forEach(b=>b.onclick=()=>{landscape=b.dataset.layout==='landscape';updatePreviewSettings()});$$('[data-page]').forEach(b=>b.onclick=()=>{currentPage=Math.max(1,Math.min(activeDoc()?.pages||1,currentPage+Number(b.dataset.page)));render()});$$('button[data-pane]').forEach(b=>b.onclick=()=>{mobilePane=b.dataset.pane;render()});$('#highlight-tool').onpointerdown=e=>e.preventDefault();$('#highlight-tool').onclick=()=>{highlightTool=!highlightTool;if(highlightTool&&window.getSelection()?.toString()){$('#highlight-tool').classList.add('active');captureHighlight();return}render()};$('#keep-citations').onclick=keepCitations;$('#paper')?.addEventListener('pointerup',captureHighlight);$('#paper')?.addEventListener('keyup',e=>{if(e.key==='Shift')captureHighlight()});$$('[data-delete-annotation]').forEach(b=>b.onclick=()=>deleteHighlight(b.dataset.deleteAnnotation));$$('[data-annotation]').forEach(b=>b.onclick=()=>openAnnotation(b.dataset.annotation));$$('[data-share-notes]').forEach(b=>b.onclick=()=>shareModal('notes'));$$('[data-share]').forEach(b=>b.onclick=()=>shareModal('chat'));$$('[data-export]').forEach(b=>b.onclick=exportChatModal);$$('[data-collaborate]').forEach(b=>b.onclick=collaborateModal);$('[data-more]').onclick=()=>{modal('Conversation actions',`<div class="action-menu"><button id="more-team">${ico('team')}Collaborate</button><button id="more-export">${ico('download')}Export chat & notes</button><button id="more-share">${ico('share')}Share conversation</button><button id="more-delete" class="destructive">${ico('trash')}Delete conversation</button></div>`);$('#more-team').onclick=collaborateModal;$('#more-export').onclick=exportChatModal;$('#more-share').onclick=()=>shareModal('chat');$('#more-delete').onclick=()=>{$('#modal').close();confirmDeleteConversation()}}
$$('[data-delete-conversation]').forEach(b=>b.onclick=confirmDeleteConversation);}
async function sendMessage(){const text=draft.trim();if(!text||busy)return;if(connecting){holdForServer();return}if(outOf('questions')){notifyLimit('questions');return}busy=true;draft='';appendMessage({role:'user',name:directory[0].name,text,time:clock(),citations:[]});markDirty();const input=$('#message-input');input.value='';input.disabled=true;toast('Finding evidence in your sources…');try{const result=await window.CitelyAPI.ask(scopeDocs().filter(d=>d.status==='Ready').map(d=>d.id),text);const c=mapCitations(result.sources,desk.id);appendMessage({role:'assistant',name:'Citely',text:result.answer,time:clock(),citations:c});tempCitations=c;activeMessageId=work.messages.at(-1).id;activeCitationId=null;docFilter=c.length?'cited':'all';if(c.length){activeDocId=c[0].docId;currentPage=c[0].page;setActiveView()}markDirty();const revision=editRevision;const chat=chatSnapshot();await writeRecord(workKey(),chat);chatBase=JSON.stringify(chat);dirty=editRevision!==revision||dirtyAnn.size>0||work.notes!==noteBase.content;toast('Answer saved.');void refreshUsage();}catch(e){draft=text;if(e?.limit){await refreshUsage();notifyLimit(e.limit.startsWith('question')?'questions':'uploads',e.message)}else fail(e)}finally{busy=false;render()}}
function appendMessage(m){m.id ||= uid();const region=$('#messages'),near=region.scrollHeight-region.scrollTop-region.clientHeight<100;work.messages.push(m);region.insertAdjacentHTML('beforeend',messageHTML(m,work.messages.length-1));if(near){region.scrollTop=region.scrollHeight;chatScroll=region.scrollTop}else{unreadMessages=true;$('#new-messages').hidden=false}}
async function showCitation(turnId,citationId){
 const m=work.messages.find(m=>m.id===turnId),c=m?.citations.find(c=>c.citation_id===citationId);if(!c)return;
 const navigation=++citationNavigation;flashCitation();activeMessageId=m.id;activeCitationId=c.citation_id;tempCitations=m.citations;docFilter='cited';activeDocId=c.docId;currentPage=c.page;mobilePane='document';setActiveView();currentPage=c.page;statusMessage='';render();
 if(!pageCache.has(c.docId))await loadPageText(c.docId);
 if(navigation!==citationNavigation)return;
 // A spreadsheet or slide viewer places the citation by its cells or shape
 // (and says so itself if it can't); the text-offset check is for text views.
 const placedByAnchor=c.anchor?.format&&viewerKind(doc(c.docId))===c.anchor.format;
 if(!placedByAnchor&&!R.locatable(pageFor(c.docId,c.page),c)){warnCitation(c);notifyStatus('Precise passage location unavailable.');render();return}
 render();requestAnimationFrame(()=>{if(navigation!==citationNavigation)return;const target=document.getElementById('citation-'+encodeURIComponent(c.citation_id));target?.scrollIntoView({block:'center',behavior:matchMedia('(prefers-reduced-motion: reduce)').matches?'auto':'smooth'});target?.focus({preventScroll:true})});
}

function updatePreviewSettings(){if(!activeDoc())return;annotationRecords[activeDocId]={...annotations(activeDocId),layout:landscape?'landscape':'portrait',zoom};dirtyAnn.add(activeDocId);markDirty();render()}
async function addHighlight(value){if(savedAnnotations.some(a=>R.annotationKey(a)===R.annotationKey(value)))return false;const a=await window.CitelyAPI.createAnnotation(conversationId(),value);if(!savedAnnotations.some(x=>x.id===a.id))savedAnnotations.push(a);return true}

// The part of a citation's anchor an annotation stores; a slide citation must
// be narrowed to one shape or cell (it then has a quote) to be kept as one.
function keptAnchor(a){
 if(a?.format==='xlsx')return {format:'xlsx',sheet_name:a.sheet_name,sheet_index:a.sheet_index,range:a.range};
 if(a?.format==='pptx'&&a.quote)return {format:'pptx',slide_index:a.slide_index,shape_id:a.shape_id,row:a.row??null,col:a.col??null,quote:a.quote,...(Number.isInteger(a.offset)?{offset:a.offset}:{})};
 return null;
}
async function keepCitations(){
 if(annotationBusy||!annotationsReady)return;annotationBusy=true;render();let added=0,existing=0,skipped=0,failed=0;
 try{for(const original of tempCitations){const page=pageFor(original.docId,original.page),c=R.browserCitation(page,original);if(!R.locatable(page,c)){warnCitation(c);skipped++;continue}try{const made=await addHighlight({document_id:c.docId,workspace_id:currentSpace,kind:'citation',citation_id:c.citation_id,page_number:c.page,quote:page.text.slice(c.page_char_start,c.page_char_end),page_char_start:c.page_char_start,page_char_end:c.page_char_end,extraction_version:page.extraction_version,...(keptAnchor(c.anchor)?{anchor:keptAnchor(c.anchor)}:{})});made?added++:existing++}catch(e){failed++;annotationError=e.message}}
 notifyStatus(`${added} citations saved${existing?'; '+existing+' already saved':''}${skipped?'; '+skipped+' unavailable (no precise range)':''}${failed?'; '+failed+' failed: '+annotationError:''}.`);
 }finally{annotationBusy=false;render()}
}

async function captureHighlight(){
 if(!highlightTool||annotationBusy||!annotationsReady)return;const selection=window.getSelection();if(!selection||selection.isCollapsed||!selection.rangeCount)return;
 const range=selection.getRangeAt(0),node=range.startContainer.nodeType===1?range.startContainer:range.startContainer.parentElement,container=node.closest('[data-page-text]');
 const originalHost=node.closest('[data-original-host]');if(originalHost)return captureOriginalHighlight(originalHost.dataset.documentId,range,selection);
 if(!container||!$('#paper-viewport').contains(container)){notifyStatus('Select text within one page.');return}
 const offsets=R.rangeToPageOffsets(container,range),id=container.dataset.documentId,pageNumber=Number(container.dataset.pageNumber),page=pageFor(id,pageNumber);
 if(!page?.extraction_version){notifyStatus('This page has no stable extraction version. Reload the reader before highlighting.');return}
 if(!offsets||page.text.slice(offsets.start,offsets.end)!==offsets.quote){notifyStatus('Select a continuous range within one page. Cross-page selections cannot be saved.');return}
 annotationBusy=true;notifyStatus('Saving highlight…');
 try{await addHighlight({document_id:id,workspace_id:currentSpace,kind:'manual-highlight',page_number:pageNumber,quote:offsets.quote,page_char_start:offsets.start,page_char_end:offsets.end,extraction_version:page.extraction_version});selection.removeAllRanges();annotationBusy=false;notifyStatus('Highlight saved.');render()}catch(e){notifyStatus('Highlight not saved: '+e.message+' Select the passage again to retry.')}finally{annotationBusy=false;$$('[data-delete-annotation]').forEach(b=>b.disabled=false)}
}

function workspacePicker(){modal('Organizations & workspaces',`<p class="modal-description">A separate place for each kind of work.</p><div class="workspace-list">${catalog.orgs.map(o=>`<section><header><strong>${esc(o.name)}</strong><button class="text-button" data-newspace="${o.id}">+ Workspace</button></header>${o.spaces.map(w=>`<button class="workspace-option ${w.id===currentSpace?'chosen':''}" data-switch="${w.id}"><span>${ico('folder')}${esc(w.name)}</span><small>${w.docs.length} files ${w.id===currentSpace?'✓':''}</small></button>`).join('')}</section>`).join('')}</div><button class="button" id="create-org">+ Create organization</button><button class="button" id="account-signout">Sign out</button>`);$$('[data-switch]').forEach(b=>b.onclick=()=>{currentSpace=b.dataset.switch;folderId=null;selection.clear();query='';$('#modal').close();render()});$$('[data-newspace]').forEach(b=>b.onclick=()=>workspaceForm('create',b.dataset.newspace));$('#create-org').onclick=()=>workspaceForm('org');$('#account-signout').onclick=()=>window.CitelyAPI.logout()}
function workspaceForm(type,orgId=organization().id){const o=catalog.orgs.find(o=>o.id===orgId);modal(type==='rename'?'Rename workspace':type==='org'?'Create organization':'Create workspace',`<form id="name-form"><label class="field">${type==='org'?'Organization name':'Workspace name'}<input id="new-name" required maxlength="70" value="${type==='rename'?esc(space().name):''}" placeholder="${type==='org'?'Citely Labs':'Research, Product, or Personal'}"></label><p class="form-error" id="form-error"></p><button class="button primary">${type==='rename'?'Save name':'Create'}</button></form>`);$('#name-form').onsubmit=async e=>{e.preventDefault();if(e.target.dataset.busy)return;const name=$('#new-name').value.trim();if(!name)return;const duplicate=type==='org'?catalog.orgs.some(o=>o.name.toLowerCase()===name.toLowerCase()):o.spaces.some(w=>w.name.toLowerCase()===name.toLowerCase()&&(type!=='rename'||w.id!==currentSpace));if(duplicate){$('#form-error').textContent='That name is already used. Choose another.';return}const old=currentSpace;await catalogChange(e.target,{busyLabel:'Saving…',
  apply:()=>{if(type==='rename'){space().name=name;return {id:currentSpace}}const w={id:uid(),name:type==='org'?'Organization workspace':name,docs:[],folders:[]};if(type==='org')catalog.orgs.push({id:uid(),name,spaces:[w]});else o.spaces.push(w);currentSpace=w.id;folderId=null;selection.clear();return w},
  landed:(fresh,w)=>type==='rename'?spaceIn(fresh,w.id)?.name===name:!!spaceIn(fresh,w.id),
  done:()=>{$('#modal').close();render();toast('Workspace saved.')},
  showError:m=>{currentSpace=old;$('#form-error').textContent=m}})}}
function folderModal(){const count=selection.size;modal(count?'New folder with selection':'Create folder',`<form id="folder-form"><label class="field">Folder name<input id="folder-name" required maxlength="70" placeholder="e.g. Finance report"></label><p class="modal-description">${count?`${count} selected files will move into this folder.`:'Group related documents so you can ask questions across them.'}</p><p class="form-error" id="folder-error"></p><button class="button primary">Create folder</button></form>`);$('#folder-form').onsubmit=async e=>{e.preventDefault();if(e.target.dataset.busy)return;const name=$('#folder-name').value.trim();if(!name)return;if(space().folders.some(f=>f.name.toLowerCase()===name.toLowerCase())){$('#folder-error').textContent='A folder with that name already exists.';return}const spaceId=currentSpace;await catalogChange(e.target,{busyLabel:'Creating…',
  apply:()=>{const f={id:uid(),name};space().folders.push(f);space().docs.forEach(d=>{if(selection.has(d.id))d.folder=f.id});return f},
  landed:(fresh,f)=>!!spaceIn(fresh,spaceId)?.folders.some(x=>x.id===f.id),
  done:()=>{selection.clear();folderId=null;$('#modal').close();render();toast('Folder created.')},
  showError:m=>{$('#folder-error').textContent=m}})}}
function moveModal(){modal('Move selected files',`<form id="move-form"><label class="field">Destination<select id="move-target"><option value="">All files (outside folders)</option>${space().folders.map(f=>`<option value="${f.id}">${esc(f.name)}</option>`).join('')}</select></label><p>${selection.size} documents selected.</p><p class="form-error" id="move-error"></p><button class="button primary">Move files</button></form>`);$('#move-form').onsubmit=async e=>{e.preventDefault();if(e.target.dataset.busy)return;const spaceId=currentSpace,f=$('#move-target').value||null,ids=[...selection];await catalogChange(e.target,{busyLabel:'Moving…',
  apply:()=>{space().docs.forEach(d=>{if(selection.has(d.id))d.folder=f})},
  landed:fresh=>ids.every(id=>(spaceIn(fresh,spaceId)?.docs.find(d=>d.id===id)?.folder??null)===f),
  done:()=>{selection.clear();$('#modal').close();render();toast('Files moved.')},
  showError:m=>{$('#move-error').textContent=m}})}}
function confirmDeleteDocuments(ids){
 const docs=ids.map(id=>doc(id)).filter(Boolean);if(!docs.length)return;
 const list=docs.length>1?'<ul class="delete-list">'+docs.map(d=>`<li>${esc(d.name)}</li>`).join('')+'</ul>':'';
 modal(docs.length>1?`Delete ${docs.length} documents?`:`Delete "${esc(docs[0].name)}"?`,`<p class="modal-description">This permanently deletes ${docs.length>1?'these documents':'this document'}, ${docs.length>1?'their':'its'} extracted text, search index, saved highlights, and conversation history. This cannot be undone.</p>${list}<p class="form-error" id="delete-error"></p><div class="inline-actions"><button class="button" id="delete-cancel">Cancel</button><button class="button primary destructive" id="delete-confirm">${docs.length>1?'Delete documents':'Delete document'}</button></div>`);
 $('#delete-cancel').onclick=()=>$('#modal').close();
 $('#delete-confirm').onclick=()=>deleteDocumentsNow(ids);
}
async function deleteDocumentsNow(ids){
 const confirmButton=$('#delete-confirm'),cancelButton=$('#delete-cancel');
 confirmButton.disabled=true;cancelButton.disabled=true;confirmButton.textContent='Deleting…';
 const succeeded=[],failed=[];
 for(const id of ids){try{await window.CitelyAPI.deleteDocument(id);succeeded.push(id)}catch(e){failed.push([id,e.message])}}
 if(succeeded.length){
  for(const w of catalog.orgs.flatMap(o=>o.spaces))w.docs=w.docs.filter(d=>!succeeded.includes(d.id));
  for(const id of succeeded)selection.delete(id);
  try{await saveCatalog()}catch(e){failed.push(['catalog',e.message])}
 }
 if(failed.length&&!succeeded.length){confirmButton.disabled=false;cancelButton.disabled=false;confirmButton.textContent=ids.length>1?'Delete documents':'Delete document';$('#delete-error').textContent=failed.map(([id,msg])=>(doc(id)?.name||id)+': '+msg).join('; ');return}
 $('#modal').close();render();
 if(failed.length)toast(`${succeeded.length} deleted. ${failed.length} could not be deleted: `+failed.map(([id,msg])=>(doc(id)?.name||id)+' — '+msg).join('; '));
 else toast(succeeded.length>1?`${succeeded.length} documents deleted.`:'Document deleted.');
}
function uploadModal(){if(window.CitelyAPI.demo)return demoUploadModal();if(outOf('uploads')){notifyLimit('uploads');return}modal('Add documents',`<p class="modal-description">Upload your sources to index them for grounded answers.</p>${uploadMeter()}<label class="upload-picker">${ico('upload')}<strong>Choose documents</strong><input type="file" multiple accept=".pdf,.txt,.md,.csv,.json,.docx,.pptx,.xlsx,.png,.jpg,.jpeg,.webp" id="upload-input"></label><p class="form-error" id="upload-error"></p>`);$('#upload-input').onchange=e=>addDocuments([...e.target.files])}
function demoUploadModal(){
 const choices=window.CitelyAPI.demo.choices();
 modal('Add documents',`<p class="modal-description">Try the upload workflow with a prepared original file. Processing is simulated locally; no personal files are uploaded.</p><div class="demo-upload-list">${choices.map(d=>`<button class="button" data-sample-file="${esc(d.id)}">${ico('file')}<span>${esc(d.name)}</span>${ico('plus')}</button>`).join('')||'<p>All sample files are in your library. Delete one or reset the demo to try again.</p>'}</div><p id="upload-error" class="form-error" role="status"></p>`);
 $$('[data-sample-file]').forEach(b=>b.onclick=async()=>{b.disabled=true;try{const file=await window.CitelyAPI.demo.file(b.dataset.sampleFile);await addDocuments([file])}catch(e){$('#upload-error').textContent=e.message;b.disabled=false}});
}
function notifyLimit(kind,message){const text=message||limitText(kind);toast(text);statusMessage=text;const hint=$('#highlight-hint');if(hint)hint.textContent=text}
async function addDocuments(files){const left=allowance('uploads');if(left){if(left.remaining<=0){notifyLimit('uploads');return}if(files.length>left.remaining){toast(`You can upload ${left.remaining} more ${left.remaining===1?'document':'documents'} in this demo, so only the first ${left.remaining===1?'one':left.remaining} will be added.`);files=[...files].slice(0,left.remaining)}}const target=space(),folder=folderId;$('#modal').close();for(const file of files){const d={id:uid(),name:file.name,size:(file.size/1048576).toFixed(1)+' MB',pages:0,kind:'document',folder,status:'Queued',added:'Just now'};target.docs.push(d);window.CitelyAPI.pendingFiles.set(d.id,file);patchUploadRow(d,target.id);void processUpload(d,file,target.id);}}
async function bundleFor(w){const records={};const ids=[...w.docs.map(d=>d.id),...w.folders.map(f=>f.id)];await Promise.all(ids.map(async id=>{const v=await readRecord('chat:'+w.id+':'+id);if(v){const note=await window.CitelyAPI.note(w.id+':'+id);records['chat:'+id]={...v,notes:note.content,annotations:await window.CitelyAPI.annotations(w.id+':'+id)}}}));await Promise.all(w.docs.map(async d=>{const v=await readRecord('annotation:'+d.id);if(v)records['annotation:'+d.id]=v}));return {format:'citely-workspace-v1',exportedAt:new Date().toISOString(),workspace:clone(w),records,notice:'Contains document metadata, notes, conversations, and annotations. Original PDF bytes are not included.'}}
function download(name,text,type='text/plain'){const u=URL.createObjectURL(new Blob([text],{type})),a=document.createElement('a');a.href=u;a.download=name;a.click();setTimeout(()=>URL.revokeObjectURL(u),1000)}
function manageWorkspace(){modal('Copy or export workspace',`<p class="modal-description">Keep your folder structure, conversations, notes, and saved highlights. Exports remain private until you share them.</p><div class="action-menu"><button id="copy-workspace">${ico('copy')}Copy to another workspace</button><button id="export-workspace">${ico('download')}Download workspace bundle (.json)</button><label class="import-action">${ico('upload')}Import a workspace bundle<input type="file" id="import-workspace" accept="application/json,.json"></label></div><p class="fine-print">The bundle contains document metadata, not original PDF files. Team membership and sharing access are not copied.</p><p id="bundle-status" class="modal-description" role="status"></p>`);$('#copy-workspace').onclick=()=>copyModal();$('#export-workspace').onclick=async()=>{const b=$('#export-workspace');b.disabled=true;$('#bundle-status').textContent='Preparing your workspace…';try{const bundle=await bundleFor(space());download('citely-workspace.json',JSON.stringify(bundle,null,2),'application/json');$('#bundle-status').textContent='Workspace exported.'}catch(e){$('#bundle-status').textContent=e.message}finally{b.disabled=false}};$('#import-workspace').onchange=async e=>{const f=e.target.files[0];if(!f)return;try{if(f.size>5000000)throw Error('This bundle is too large. Maximum 5 MB.');const bundle=JSON.parse(await f.text());validateBundle(bundle);copyModal(bundle)}catch(e){$('#bundle-status').textContent=e.message}}}
function validateBundle(b){if(b?.format!=='citely-workspace-v1'||!b.workspace||!Array.isArray(b.workspace.docs)||!Array.isArray(b.workspace.folders)||b.workspace.docs.length>200||b.workspace.folders.length>100||typeof b.workspace.name!=='string'||typeof b.records!=='object')throw Error('This is not a supported Citely workspace bundle.');if(!b.workspace.docs.every(d=>typeof d.id==='string'&&typeof d.name==='string'&&Number.isInteger(d.pages)&&d.pages>0)||!b.workspace.folders.every(f=>typeof f.id==='string'&&typeof f.name==='string'))throw Error('The bundle contains invalid files or folders.');for(const [key,v] of Object.entries(b.records)){if(key.startsWith('chat:')&&(!Array.isArray(v.messages)||typeof v.notes!=='string'||!v.messages.every(m=>typeof m.text==='string'&&typeof m.name==='string'&&Array.isArray(m.citations))))throw Error('The bundle contains invalid conversations.');if(key.startsWith('annotation:')&&(!Array.isArray(v.marks)||!v.marks.every(m=>typeof m.quote==='string'&&typeof m.passage==='string'&&Number.isInteger(m.page))))throw Error('The bundle contains invalid annotations.')}}
function copyModal(imported=null){modal(imported?'Import workspace':'Copy workspace',`<form id="copy-form"><label class="field">Destination<select id="copy-destination"><option value="new">Create a new workspace</option>${allSpaces().filter(w=>w.id!==currentSpace||imported).map(w=>`<option value="${w.id}">${esc(w.orgName)} / ${esc(w.name)}</option>`).join('')}</select></label><label class="field" id="copy-name-field">New workspace name<input id="copy-name" maxlength="70" value="${esc((imported?.workspace.name||space().name)+' — copy')}"></label><p class="modal-description">${imported?'Import':'Copy'} files and folders with new identities. Source highlights remain shared across your workspaces.</p><p id="copy-status" role="status" class="form-error"></p><button class="button primary" id="copy-submit">${imported?'Import':'Copy'} workspace</button></form>`);$('#copy-destination').onchange=e=>$('#copy-name-field').hidden=e.target.value!=='new';$('#copy-form').onsubmit=async e=>{e.preventDefault();const target=$('#copy-destination').value,name=$('#copy-name').value.trim();if(target==='new'&&!name)return;$('#copy-submit').disabled=true;$('#copy-status').textContent='Preparing the copy…';try{const bundle=imported||await bundleFor(space());validateBundle(bundle);const w=await copyBundle(bundle,target,name);$('#modal').close();currentSpace=w.id;folderId=null;selection.clear();query='';render();toast('Workspace copied. Source highlights remain shared.')}catch(e){$('#copy-status').textContent=e.message;$('#copy-submit').disabled=false}}}
async function copyBundle(bundle,target,name){const before=clone(catalog);const fresh=await readRecord('catalog');if(fresh)catalog=fresh;let destination=target==='new'?{id:uid(),name,docs:[],folders:[]}:allSpaces().find(w=>w.id===target);if(!destination)throw Error('The destination workspace no longer exists.');if(target==='new'){if(organization().spaces.some(w=>w.name.toLowerCase()===name.toLowerCase()))throw Error('A workspace with that name already exists.');organization().spaces.push(destination)}else destination=catalog.orgs.flatMap(o=>o.spaces).find(w=>w.id===target);const owned=new Set((await window.CitelyAPI.documents()).map(d=>d.id));if(bundle.workspace.docs.some(d=>!owned.has(d.id)))throw Error('Upload the original documents to this account before importing their workspace.');const map=new Map([...bundle.workspace.docs.map(x=>[x.id,x.id]),...bundle.workspace.folders.map(x=>[x.id,uid()])]);const newFolders=bundle.workspace.folders.map(f=>({...clone(f),id:map.get(f.id),name:destination.folders.some(a=>a.name===f.name)?f.name+' — copy':f.name}));const newDocs=bundle.workspace.docs.map(d=>({...clone(d),id:map.get(d.id),folder:map.get(d.folder)||null}));try{for(const [key,v] of Object.entries(bundle.records)){const id=key.slice(key.indexOf(':')+1),newId=map.get(id);if(!newId)continue;const value=clone(v);if(key.startsWith('chat:')){value.members=[directory[0]];value.invites=[];value.access='private';value.messages.forEach(m=>{m.citations=(m.citations||[]).map(c=>({...c,docId:map.get(c.docId)})).filter(c=>c.docId)});await writeRecord('chat:'+destination.id+':'+newId,value)}else if(key.startsWith('annotation:')){if(await readRecord('annotation:'+newId))continue;value.marks.forEach(m=>m.id=uid());await writeRecord('annotation:'+newId,value)}}destination.folders.push(...newFolders);destination.docs.push(...newDocs);await saveCatalog();return destination}catch(e){catalog=before;throw e}}
function confirmDeleteConversation(){
 const scope=desk.type==='folder'?'folder conversation':'document conversation',subject=esc(desk.name);
 const otherNote=desk.type==='file'?'':' Highlights kept in other conversations on the same documents are not affected.';
 modal('Delete this conversation?',`<p class="modal-description">This permanently deletes the chat messages, notes, and highlights kept in this ${scope} for <strong>${subject}</strong>.${otherNote} The source ${desk.type==='folder'?'documents remain':'document remains'} in your files. This cannot be undone.</p><p class="form-error" id="delete-conv-error"></p><div class="inline-actions"><button class="button" id="delete-conv-cancel">Cancel</button><button class="button primary destructive" id="delete-conv-confirm">Delete conversation</button></div>`);
 $('#delete-conv-cancel').onclick=()=>$('#modal').close();
 $('#delete-conv-confirm').onclick=deleteConversationNow;
}
async function deleteConversationNow(){
 const confirmButton=$('#delete-conv-confirm'),cancelButton=$('#delete-conv-cancel');
 confirmButton.disabled=true;cancelButton.disabled=true;confirmButton.textContent='Deleting…';
 try{
  await window.CitelyAPI.deleteConversation(currentSpace,desk.id,desk.type);
  dirty=false;
  location.assign(window.CitelyAPI.asset('/studio.html')+'?space='+encodeURIComponent(currentSpace));
 }catch(e){
  confirmButton.disabled=false;cancelButton.disabled=false;confirmButton.textContent='Delete conversation';
  $('#delete-conv-error').textContent=e.message;
 }
}
function collaborateModal(){modal('People in this conversation',`<p class="modal-description">This conversation is private to your account.</p><div class="people"><span class="avatar">${esc(initials(directory[0].name))}</span><strong>${esc(directory[0].email)}</strong></div><p class="fine-print">Invitations and shared-user permissions are not available on the current backend.</p>`)}
function exportChatModal(){modal('Export this working session',`<p class="modal-description">Take your conversation and notes with you.</p><div class="action-menu"><button id="export-transcript">${ico('chat')}Chat transcript (.md)</button><button id="export-notes">${ico('note')}Notes & highlights (.md)</button><button id="export-session">${ico('download')}Full session (.json)</button></div><p class="fine-print">Exports include unsaved edits. PDF bytes are not included.</p>`);$('#export-transcript').onclick=()=>download('citely-chat.md','# '+desk.name+'\n\n'+work.messages.map(m=>'## '+m.name+' · '+m.time+'\n'+m.text+'\n'+(m.citations||[]).map(c=>'['+(doc(c.docId)?.name||'Source')+'] Page '+c.page).join('\n')).join('\n\n'));$('#export-notes').onclick=()=>download('citely-notes.md',notesText());$('#export-session').onclick=()=>download('citely-session.json',JSON.stringify({title:desk.name,work,annotations:savedAnnotations,sources:scopeDocs(),notice:'Original PDF bytes are not retained by the backend.'},null,2),'application/json')}
function notesText(){return '# '+desk.name+' — Notes\n\n'+work.notes+'\n\n## Saved passages\n'+scopeDocs().map(d=>[d.id,annotations(d.id)]).flatMap(([id,a])=>a.marks.map(m=>'\n> '+m.quote+'\n\n'+(doc(id)?.name||'Source')+' · page '+m.page)).join('\n')}
let sharingType='chat',sharingAccess='private';
function shareModal(type){modal(type==='notes'?'Share notes':'Share conversation',`<p class="modal-description">Public links and email sharing are not available on the current backend. You can export a copy to share yourself.</p><button class="button primary" id="share-export">Export chat & notes</button>`);$('#share-export').onclick=exportChatModal}
function tourModal(step){const steps=[['Collect your sources','Select related documents and choose New folder with selection.'],['Ask across the collection','Open the folder’s chat workspace. Only cited files appear in the source strip.'],['Keep the good parts','Add an answer to notes, keep a highlighted passage, and save changes.']];modal('From files to understanding',`<div class="tour-slide"><span>0${step+1} / 03</span><h2>${steps[step][0]}</h2><p>${steps[step][1]}</p><div class="tour-progress">${steps.map((_,i)=>`<i class="${i===step?'active':''}"></i>`).join('')}</div></div><button class="button primary" id="tour-next">${step===2?'Explore your files':'Next step →'}</button><p class="fine-print">Collect sources, ask questions, and save the evidence.</p>`);$('#tour-next').onclick=()=>{if(step<2)tourModal(step+1);else{$('#modal').close();view='home';render()}}}
window.addEventListener('beforeunload',e=>{if(dirty&&!leavingConfirmed){e.preventDefault();e.returnValue=''}});
window.addEventListener('keydown',e=>{if((e.metaKey||e.ctrlKey)&&e.key.toLowerCase()==='s'&&deskId&&!guest){e.preventDefault();saveChanges()}if((e.metaKey||e.ctrlKey)&&e.key.toLowerCase()==='a'&&!deskId&&view==='home'&&!['INPUT','TEXTAREA'].includes(document.activeElement?.tagName)&&!$('#modal').open){e.preventDefault();selection=new Set(visibleDocs().map(d=>d.id));render()}});
function mapCitations(sources,fallback){return R.uniqueCitations(sources.map((c,i)=>({...c,evidence_role:c.evidence_role||'legacy-context',offset_unit:c.offset_unit||'codepoint',docId:c.document_id||c.docId||fallback,page:Number(c.page)||Number(c.page_number)||1,citation_id:c.citation_id||'legacy-'+(c.document_id||c.docId||fallback)+'-'+(c.page||1)+'-'+(c.chunk_id??i)})));}

async function syncDocuments(pending){const documents=await (pending||window.CitelyAPI.documents()),owned=new Map(documents.map(d=>[d.id,d])),seen=new Set();for(const d of documents)originalInfo.set(d.id,{has:!!d.has_original,compatible:d.original_compatible!==false});for(const w of catalog.orgs.flatMap(o=>o.spaces)){w.docs=w.docs.filter(d=>owned.has(d.id)||d.jobId);for(const d of w.docs){const real=owned.get(d.id);if(!real)continue;Object.assign(d,{name:real.filename,pages:real.pages||1,status:'Ready'});seen.add(d.id)}}const target=space();for(const d of documents){if(!seen.has(d.id))target.docs.push({id:d.id,name:d.filename,pages:d.pages||1,size:'—',kind:'document',status:'Ready',folder:null,added:new Date(d.ingested_at).toLocaleDateString()});}await saveCatalog();}
const uploadControllers=new Map();let uploadSpace=null,uploadsStopped=false;
function stopUploadChecks(){uploadsStopped=true;for(const c of uploadControllers.values())c.abort();uploadControllers.clear()}
window.addEventListener('pagehide',stopUploadChecks);window.addEventListener('rag:signed-out',stopUploadChecks);
function syncUploadScope(){
 if(uploadSpace===currentSpace||uploadsStopped)return;
 for(const c of uploadControllers.values())c.abort();uploadControllers.clear();uploadSpace=currentSpace;
 queueMicrotask(()=>{if(uploadsStopped)return;for(const d of space().docs){if(d.jobId&&['Queued','Processing'].includes(d.status)&&!d.uploadError)void processUpload(d,null,currentSpace)}});
}
function patchUploadRow(d,spaceId,previousId=d.id){
 if(uploadsStopped||currentSpace!==spaceId||deskId||view!=='home')return;
 const host=$('#file-items');if(!host)return;
 const old=host.querySelector('[data-file-id="'+CSS.escape(previousId)+'"]');
 const template=document.createElement('template');template.innerHTML=itemsHTML();
 const fresh=template.content.querySelector('[data-file-id="'+CSS.escape(d.id)+'"]');
 if(old&&fresh){
  old.dataset.fileId=d.id;
  old.querySelector('.status').replaceWith(fresh.querySelector('.status'));
  old.querySelector('.row-actions').replaceWith(fresh.querySelector('.row-actions'));
  old.querySelector('.file-name small').textContent=fresh.querySelector('.file-name small').textContent;
  old.querySelector('[data-open]').dataset.open=d.id;old.querySelector('[data-select]').dataset.select=d.id;
 }else if(fresh){let collection=host.querySelector('.file-collection');if(!collection){host.replaceChildren(template.content);}else collection.append(fresh);}
 if(previousId!==d.id&&selection.delete(previousId))selection.add(d.id);
 const count=$('.workspace-summary>strong');if(count)count.innerHTML=space().docs.length+'<span> documents</span>';
 const footer=$('.finder-footer>span');if(footer)footer.textContent=(folderId?space().docs.filter(x=>x.folder===folderId).length:space().docs.length)+' documents '+(folderId?'in this folder':'in workspace');
 bindFileItems();
 let live=$('#upload-status-live');if(!live){live=document.createElement('span');live.id='upload-status-live';live.setAttribute('role','status');live.setAttribute('aria-live','polite');live.className='upload-announcement';document.body.append(live);}
 live.textContent=d.name+': '+(d.uploadError||d.uploadNote||d.status);
}
async function processUpload(d,file,spaceId=currentSpace){
 if(uploadControllers.has(d.id)||uploadsStopped||spaceId!==currentSpace)return;
 const key=d.id,controller=new AbortController();uploadControllers.set(key,controller);d.uploadError='';
 const active=()=>!controller.signal.aborted&&!uploadsStopped&&currentSpace===spaceId;
 try{
  // The row's own id doubles as the upload's id, so a resend after a timeout
  // finds the job the server already has instead of ingesting twice.
  let job=d.jobId?{job_id:d.jobId,status:d.status==='Processing'?'running':'queued'}:await window.CitelyAPI.startUpload(file,controller.signal,d.id,note=>{if(active()){d.uploadNote=note;patchUploadRow(d,spaceId)}});
  delete d.uploadNote;
  if(!active())return;
  d.jobId=job.job_id;await saveCatalog();
  const result=await window.CitelyAPI.pollUpload(job,{signal:controller.signal,
   onStatus:job=>{if(!active())return;d.status=job.status==='queued'?'Queued':job.status==='failed'?'Failed':job.status==='succeeded'?'Ready':'Processing';patchUploadRow(d,spaceId);},
   onError:message=>{if(active()){d.uploadError=message;patchUploadRow(d,spaceId);}}});
  if(!active())return;
  window.CitelyAPI.pendingFiles.delete(key);Object.assign(d,{id:result.document_id,pages:result.pages,status:'Ready',uploadError:''});delete d.jobId;
  patchUploadRow(d,spaceId,key);await saveCatalog();void refreshUsage();if(viewerFor(d))void refreshOriginalInfo();if(active())toast('Document ready to chat.');
 }catch(e){void refreshUsage();if(active()){delete d.uploadNote;if(!d.jobId)d.status='Failed';d.uploadError=e.message;patchUploadRow(d,spaceId);try{await saveCatalog()}catch(saveError){d.uploadError+=' '+saveError.message;patchUploadRow(d,spaceId)}}}
 finally{if(uploadControllers.get(key)===controller)uploadControllers.delete(key);}
}
async function retryUpload(id){const d=doc(id),file=window.CitelyAPI.pendingFiles.get(id);if(!d)return;if(!d.jobId&&!file){uploadModal();return}if(d.status==='Failed')delete d.jobId;await processUpload(d,file)}
function conversationId(){return currentSpace+':'+desk.id}
function chatSnapshot(){const {notes,...chat}=work;return chat}
function paintPageText(){const container=$('[data-page-text]'),d=activeDoc(),page=d&&pageFor(d.id,currentPage);if(container&&page)R.paintRanges(container,page,tempCitations.filter(c=>c.docId===d.id&&c.page===currentPage&&(c.evidence_role==='cited'||c.citation_id===activeCitationId)),savedAnnotations.filter(a=>a.document_id===d.id&&a.page_number===currentPage),activeCitationId)}
function mountOriginal(){
 const shown=deskId&&activeDoc();
 if(shown&&viewerFor(shown)&&!originalInfo.has(shown.id)&&!originalInfoAsked.has(shown.id)){originalInfoAsked.add(shown.id);void refreshOriginalInfo()}
 const host=$('[data-original-host]');if(!host)return;
 const id=host.dataset.documentId,kind=host.dataset.viewerKind,root=viewerRoots.get(id);
 if(root){
  if(root.parentNode!==host){host.replaceChildren(root);viewerModule(id)?.attached?.(root)}
  if(pagedViewer(kind))viewerModule(id).setZoom(root,zoom/100);
  paintOriginal(id);scrollOriginalToPage(id,root);return;
 }
 if(viewerLoads.has(id))return;
 const epoch=deskEpoch;
 viewerLoads.set(id,(async()=>{
  try{
   const [mod,data]=await Promise.all([window.CitelyAPI.loadViewer(kind),window.CitelyAPI.originalFile(id)]);
   viewerModules[kind]=mod;viewerKinds.set(id,kind);
   const made=await mod.render(data);viewerRoots.set(id,made);
   if(pagedViewer(kind))bindPagedViewer(id,made);
   // Keep a few rendered originals for quick switching; drop the oldest.
   while(viewerRoots.size>3){const oldest=viewerRoots.keys().next().value;viewerModule(oldest)?.destroy?.(viewerRoots.get(oldest));viewerRoots.delete(oldest);viewerPage.delete(oldest);viewerRevealed.delete(oldest)}
  }catch(e){if(!e?.isCancelled){viewerFailed.add(id);if(epoch===deskEpoch)notifyStatus('The original could not be displayed, so the extracted text is shown.')}}
  finally{viewerLoads.delete(id);if(epoch===deskEpoch)render()}
 })());
}
// Paged viewers report page (sheet/slide) changes; the spreadsheet viewer
// also reports finished cell selections.
function bindPagedViewer(id,root){
 root.addEventListener('viewer-page',e=>{if(activeDoc()?.id!==id)return;currentPage=e.detail.index+1;viewerPage.set(id,currentPage);const label=$('.page-control span');if(label)label.textContent=`${currentPage} / ${activeDoc()?.pages||1}`});
 root.addEventListener('viewer-select',e=>{if(highlightTool&&e.detail)void captureCellHighlight(id,root,e.detail)});
}
// A cell or shape anchor counts only against the extraction it was made on.
function anchorTarget(id,item){
 const a=item.anchor;if(!a||a.format!==viewerKinds.get(id))return null;
 const page=pageFor(id,item.page??item.page_number);
 if(!page?.extraction_version||item.extraction_version!==page.extraction_version)return null;
 return {...a};
}
function paintPaged(id,root,mod){
 const targets=[],actives=[];let activeMissing=false;
 const add=(item,classes,active)=>{const t=anchorTarget(id,item);if(!t){if(active)activeMissing=true;return}targets.push({...t,classes,active});actives.push(active)};
 for(const c of tempCitations.filter(c=>c.docId===id&&(c.evidence_role==='cited'||c.citation_id===activeCitationId))){const active=c.citation_id===activeCitationId;add(c,active?['citation-range','current-citation']:['citation-range'],active)}
 for(const a of savedAnnotations.filter(a=>a.document_id===id)){const active=activeCitationId==='saved:'+a.id;add(a,active?['permanent-mark','current-citation']:['permanent-mark'],active)}
 const placed=mod.setTargets(root,targets);
 placed.forEach((ok,i)=>{if(!ok&&actives[i])activeMissing=true});
 // Bring the current citation into view once, not on every repaint, so the
 // reader's own scrolling is never undone.
 const active=targets.find((t,i)=>t.active&&placed[i]),key=activeCitationId+'|'+activeMessageId;
 if(active&&viewerRevealed.get(id)!==key){viewerRevealed.set(id,key);mod.reveal(root,active)}
 if(activeMissing)setHint(viewerKinds.get(id)==='pptx'?'This citation could not be placed on the slide, so it cannot be highlighted here.':'This citation has no cell location in this spreadsheet, so it cannot be highlighted here.');
}
async function captureSlideHighlight(id,range,selection){
 const root=viewerRoots.get(id),mod=viewerModule(id);if(!root||!mod)return;
 if(!originalInfo.get(id)?.compatible){notifyStatus('Highlights can only be saved in the extracted text for this document.');return}
 const {anchor,error}=mod.selectionAnchor(root,range);if(error){notifyStatus(error);return}
 const page=pageFor(id,anchor.slide_index+1);
 if(!page?.extraction_version){notifyStatus('This slide is still loading. Select the passage again in a moment.');return}
 annotationBusy=true;notifyStatus('Saving highlight…');
 try{await addHighlight({document_id:id,workspace_id:currentSpace,kind:'manual-highlight',page_number:anchor.slide_index+1,quote:anchor.quote,extraction_version:page.extraction_version,anchor});selection.removeAllRanges();annotationBusy=false;notifyStatus('Highlight saved.');render()}
 catch(e){notifyStatus('Highlight not saved: '+e.message+' Select the passage again to retry.')}
 finally{annotationBusy=false}
}
async function captureCellHighlight(id,root,anchor){
 if(annotationBusy){notifyStatus('Still saving the previous highlight. Select the cells again in a moment.');return}
 if(!annotationsReady)return;
 if(!originalInfo.get(id)?.compatible){notifyStatus('Highlights can only be saved in the extracted text for this document.');return}
 const page=pageFor(id,anchor.sheet_index+1);
 if(!page?.extraction_version){notifyStatus('This sheet is still loading. Select the cells again in a moment.');return}
 if(!anchor.quote){notifyStatus('Select cells that contain values to highlight them.');return}
 annotationBusy=true;notifyStatus('Saving highlight…');
 try{await addHighlight({document_id:id,workspace_id:currentSpace,kind:'manual-highlight',page_number:anchor.sheet_index+1,quote:anchor.quote.slice(0,20000),extraction_version:page.extraction_version,anchor:{format:'xlsx',sheet_name:anchor.sheet_name,sheet_index:anchor.sheet_index,range:anchor.range}});viewerModule(id)?.clearSelection(root,anchor.range);annotationBusy=false;notifyStatus('Highlight saved.');render()}
 catch(e){notifyStatus('Highlight not saved: '+e.message+' Select the cells again to retry.')}
 finally{annotationBusy=false}
}
function paintOriginal(id){
 const root=viewerRoots.get(id),mod=viewerModule(id);if(!root||!mod)return;
 if(pagedViewer(viewerKinds.get(id))){
  if(!originalInfo.get(id)?.compatible){mod.setTargets(root,[]);setHint('Highlights from the extracted text are not shown on this original because it differs from it.');return}
  return paintPaged(id,root,mod);
 }
 mod.clearMarks(root);
 // An original attached despite not matching the stored extraction: its
 // offsets describe other text. Never move highlights onto it.
 if(!originalInfo.get(id)?.compatible){setHint('Highlights from the extracted text are not shown on this original because it differs from it.');return}
 const collected=mod.collectText(root),targets=[];let activeMissing=false;
 const place=(item,classes,active)=>{
  const page=pageFor(id,item.page??item.page_number);if(!page)return;
  const c=R.browserCitation(page,item);
  if(!R.locatable(page,c)){if(active)activeMissing=true;return}
  const anchor=mod.anchorFromRaw(page.text,c.page_char_start,c.page_char_end),hit=anchor&&mod.locate(collected,anchor);
  if(hit?.status==='resolved')targets.push({start:hit.start,end:hit.end,classes,id:active?'citation-'+encodeURIComponent(activeCitationId):undefined});
  else if(active)activeMissing=true;
 };
 for(const c of tempCitations.filter(c=>c.docId===id&&(c.evidence_role==='cited'||c.citation_id===activeCitationId))){const active=c.citation_id===activeCitationId;place(c,active?['citation-range','current-citation']:['citation-range'],active)}
 for(const a of savedAnnotations.filter(a=>a.document_id===id)){const active=activeCitationId==='saved:'+a.id;place(a,active?['permanent-mark','current-citation']:['permanent-mark'],active)}
 mod.paintMarks(root,collected,targets);
 if(activeMissing)setHint('This passage could not be placed precisely in the original. It is highlighted in the extracted text.');
}
function setHint(message){statusMessage=message;const hint=$('#highlight-hint');if(hint)hint.textContent=message}
function scrollOriginalToPage(id,root){
 // Follows the page control only when the page actually changes.
 if(viewerPage.get(id)===currentPage)return;viewerPage.set(id,currentPage);
 const mod=viewerModule(id);
 if(viewerKinds.get(id)==='xlsx'){mod.showSheet(root,currentPage-1);return}
 if(viewerKinds.get(id)==='pptx'){mod.showSlide(root,currentPage-1);return}
 const pages=mod?.pages?.(root)||[];pages[currentPage-1]?.scrollIntoView({block:'start'});
}
async function captureOriginalHighlight(id,range,selection){
 // Spreadsheet highlights come from cell selection (viewer-select), not text;
 // a slide selection becomes a shape anchor.
 if(viewerKinds.get(id)==='xlsx')return;
 if(viewerKinds.get(id)==='pptx')return captureSlideHighlight(id,range,selection);
 const root=viewerRoots.get(id),mod=viewerModule(id);if(!root||!mod)return;
 if(!originalInfo.get(id)?.compatible){notifyStatus('Highlights can only be saved in the extracted text for this document.');return}
 const anchor=mod.selectionAnchor(root,mod.collectText(root),range);
 if(!anchor||anchor.quote.length<3){notifyStatus('Select a longer passage to highlight.');return}
 const pages=(pageCache.get(id)||[]).filter(p=>p.extraction_version);
 const spot=mod.locateOnPages(anchor,pages.map(p=>({page:p.page,text:p.text})));
 if(spot.status!=='resolved'){notifyStatus(spot.status==='ambiguous'?'That passage appears more than once. Select a longer passage so it can be saved precisely.':'That passage could not be matched to the document text, so it was not saved.');return}
 const page=pageFor(id,spot.page);
 annotationBusy=true;notifyStatus('Saving highlight…');
 try{await addHighlight({document_id:id,workspace_id:currentSpace,kind:'manual-highlight',page_number:spot.page,quote:page.text.slice(spot.start,spot.end),page_char_start:spot.start,page_char_end:spot.end,extraction_version:page.extraction_version});selection.removeAllRanges();annotationBusy=false;notifyStatus('Highlight saved.');render()}
 catch(e){notifyStatus('Highlight not saved: '+e.message+' Select the passage again to retry.')}
 finally{annotationBusy=false}
}
function pageFor(id,page){return pageCache.get(id)?.find(p=>p.page===page)}
function notifyStatus(message){statusMessage=message;toast(message);const hint=$('#highlight-hint');if(hint)hint.textContent=message}
function warnCitation(c){if(!window.CitelyAPI.development||warnedCitations.has(c.citation_id))return;warnedCitations.add(c.citation_id);console.warn('Unlocatable citation',{citation_id:c.citation_id,page_char_start:c.page_char_start,page_char_end:c.page_char_end})}
function citationUnavailable(c){const page=pageFor(c.docId,c.page);if(c.anchor?.format&&viewerKind(doc(c.docId))===c.anchor.format)return !!page&&page.extraction_version!==c.extraction_version;if(!page)return !Number.isInteger(c.page_char_start)||!Number.isInteger(c.page_char_end);const missing=!R.locatable(page,c);if(missing)warnCitation(c);return missing}
function annotationUnavailable(a){const page=pageFor(a.document_id,a.page_number);if(a.anchor)return !!page&&page.extraction_version!==a.extraction_version;return page&&!R.locatable(page,a)}
function loadPageText(id){
 if(pageRequests.has(id))return pageRequests.get(id);
 const pending=(async()=>{pageLoading.add(id);pageErrors.delete(id);render();
 try{await window.CitelyAPI.loadPages(id)}catch(e){pageErrors.set(id,e.message);notifyStatus('Page text could not be loaded. Retry in the reader.')}finally{pageLoading.delete(id);pageRequests.delete(id);render()}})();
 pageRequests.set(id,pending);return pending;
}
async function loadAnnotations(){
 const epoch=deskEpoch;annotationsReady=false;annotationError='';render();
 try{const list=await window.CitelyAPI.annotations(conversationId());if(epoch!==deskEpoch)return;savedAnnotations=list;annotationsReady=true}catch(e){if(epoch===deskEpoch)annotationError=e.message}finally{if(epoch===deskEpoch)render()}
}
async function loadNotes(){
 const epoch=deskEpoch;notesReady=false;noteError='';render();
 try{const latest=await window.CitelyAPI.note(conversationId());if(epoch!==deskEpoch)return;noteBase=latest;
 // Preserve legacy notes as a visible, unsaved draft until the user explicitly saves them.
 if(latest.revision||!work.notes)work.notes=latest.content;else dirty=true;
 notesReady=true;
 }catch(e){if(epoch===deskEpoch)noteError=e.message}finally{if(epoch===deskEpoch)render()}
}
async function deleteHighlight(id){
 if(annotationBusy)return;annotationBusy=true;render();
 try{await window.CitelyAPI.deleteAnnotation(id);savedAnnotations=savedAnnotations.filter(a=>a.id!==id);if(activeCitationId==='saved:'+id){activeCitationId=null;tempCitations=[]}notifyStatus('Highlight deleted.')}catch(e){notifyStatus('Highlight was not deleted: '+e.message)}finally{annotationBusy=false;render()}
}
async function openAnnotation(id){
 const a=savedAnnotations.find(a=>a.id===id);if(!a)return;
 flashCitation();activeDocId=a.document_id;currentPage=a.page_number;docFilter='all';mobilePane='document';activeMessageId=null;activeCitationId='saved:'+a.id;
 tempCitations=[{...a,docId:a.document_id,page:a.page_number,citation_id:activeCitationId}];setActiveView();currentPage=a.page_number;render();
 const epoch=deskEpoch;
 if(!pageCache.has(a.document_id))await loadPageText(a.document_id);
 if(epoch!==deskEpoch)return;
 if(annotationUnavailable(a)||(!a.anchor&&!R.locatable(pageFor(a.document_id,a.page_number),a))){notifyStatus('This highlight belongs to an older extraction or its precise passage location is unavailable.');render();return}
 render();requestAnimationFrame(()=>{const target=document.getElementById('citation-'+encodeURIComponent(activeCitationId));target?.scrollIntoView({block:'center'});target?.focus({preventScroll:true})});
}
async function copyNote(text,selector){try{await navigator.clipboard.writeText(text);toast('Copied.')}catch{const el=$(selector);el.focus();el.select();toast('Select and copy this text.')}}
async function noteConflict(){
 let latest;const epoch=deskEpoch;
 try{latest=await window.CitelyAPI.note(conversationId());if(epoch!==deskEpoch)return}catch(e){if(epoch!==deskEpoch)return;modal('Notes conflict',`<p role="alert">Your unsaved text is preserved. The latest revision could not be loaded: ${esc(e.message)}</p><button class="button" id="retry-conflict">Retry</button>`);$('#retry-conflict').onclick=noteConflict;return}
 const local=work.notes;
 modal('Notes conflict',`<p role="alert">409 Conflict: a newer note revision was saved elsewhere. Your unsaved text is preserved.</p><label class="field">Your unsaved version<textarea id="conflict-local" readonly>${esc(local)}</textarea></label><button class="text-button" id="copy-local">Copy your version</button><label class="field">Latest saved version · revision ${latest.revision}<textarea id="conflict-server" readonly>${esc(latest.content)}</textarea></label><button class="text-button" id="copy-server">Copy saved version</button><div class="inline-actions"><button class="button" id="use-server">Reload latest saved version</button><button class="button primary" id="save-local-revision">Save my version as a new revision</button></div><p id="conflict-status" role="status"></p>`);
 $('#copy-local').onclick=()=>copyNote(local,'#conflict-local');$('#copy-server').onclick=()=>copyNote(latest.content,'#conflict-server');
 $('#use-server').onclick=()=>{noteBase=latest;work.notes=latest.content;dirty=dirtyAnn.size>0||JSON.stringify(chatSnapshot())!==chatBase;$('#modal').close();notifyStatus('Loaded saved revision '+latest.revision);render()};
 $('#save-local-revision').onclick=async()=>{const button=$('#save-local-revision');button.disabled=true;$('#conflict-status').textContent='Saving a new revision…';try{const saved=await window.CitelyAPI.saveNote(conversationId(),local,latest.revision,currentSpace);noteBase=saved;if(work.notes===local)work.notes=saved.content;dirty=work.notes!==noteBase.content||dirtyAnn.size>0||JSON.stringify(chatSnapshot())!==chatBase;$('#modal').close();notifyStatus('Saved revision '+saved.revision);render()}catch(e){if(e.status===409)await noteConflict();else{$('#conflict-status').textContent=e.message;button.disabled=false}}};
}
async function noteHistory(){
 const epoch=deskEpoch;modal('Note history','<p role="status">Loading note history…</p>');
 try{const versions=await window.CitelyAPI.noteHistory(conversationId());if(epoch!==deskEpoch)return;
 modal('Note history',`<p class="modal-description">Restoring appends a new revision. Earlier versions remain available.</p><div class="action-menu">${versions.sort((a,b)=>b.revision-a.revision).map(v=>`<button data-note-revision="${v.revision}">Revision ${v.revision} · ${esc(new Date(v.created_at).toLocaleString())}${v.created_by?' · '+esc(v.created_by):''}</button>`).join('')||'<p>No saved revisions yet.</p>'}</div>`);
 $$('[data-note-revision]').forEach(b=>b.onclick=()=>previewNoteRevision(versions.find(v=>v.revision===Number(b.dataset.noteRevision))));
 }catch(e){if(epoch!==deskEpoch)return;modal('Note history',`<p role="alert">${esc(e.message)}</p><button class="button" id="retry-history">Retry</button>`);$('#retry-history').onclick=noteHistory}
}
function previewNoteRevision(version){
 const unsaved=work.notes!==noteBase.content;
 modal('Note revision '+version.revision,`<label class="field">Saved content<textarea readonly id="history-content">${esc(version.content)}</textarea></label>${unsaved?'<p role="alert">You have unsaved notes. Restoring will replace the editor text. Copy your draft first if you want to keep it.</p><button class="text-button" id="copy-draft">Copy unsaved draft</button><label class="field"><input type="checkbox" id="confirm-restore"> I confirm replacing my unsaved notes.</label>':''}<div class="inline-actions"><button class="button" id="back-history">Back to history</button><button class="button primary" id="restore-revision" ${unsaved?'disabled':''}>Restore as a new revision</button></div><p role="status" id="restore-status"></p>`);
 $('#back-history').onclick=noteHistory;$('#copy-draft')?.addEventListener('click',()=>copyNote(work.notes,'#notes-editor'));
 $('#confirm-restore')?.addEventListener('change',e=>$('#restore-revision').disabled=!e.target.checked);
 $('#restore-revision').onclick=async()=>{const b=$('#restore-revision'),draftAtRestore=work.notes;b.disabled=true;$('#restore-status').textContent='Restoring revision…';try{const saved=await window.CitelyAPI.restoreNote(conversationId(),version.revision);noteBase=saved;if(work.notes===draftAtRestore)work.notes=saved.content;dirty=work.notes!==noteBase.content||dirtyAnn.size>0||JSON.stringify(chatSnapshot())!==chatBase;$('#modal').close();notifyStatus('Restored as revision '+saved.revision);render()}catch(e){if(e.status===409)await noteConflict();else{$('#restore-status').textContent=e.message;b.disabled=false}}};
}

boot();
