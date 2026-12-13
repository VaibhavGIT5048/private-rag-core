'use strict';
const $=s=>document.querySelector(s), $$=s=>[...document.querySelectorAll(s)];
const esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const clone=v=>JSON.parse(JSON.stringify(v)), uid=()=>crypto.randomUUID?crypto.randomUUID():Array.from(crypto.getRandomValues(new Uint8Array(16)),b=>b.toString(16).padStart(2,'0')).join(''), clock=()=>new Date().toLocaleTimeString([],{hour:'2-digit',minute:'2-digit'});
const theme='modernist';
const paths={warn:'M12 3 2 20h20z M12 10v4 M12 17h.01',clock:'M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18 M12 7v5l3 2',lock:'M6 11h12v10H6z M9 11V7a3 3 0 0 1 6 0v4',refresh:'M20 12a8 8 0 1 1-2.34-5.66 M20 4v5h-5',info:'M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18 M12 11v6 M12 7.5h.01',file:'M6 3h8l4 4v14H6z M14 3v5h4 M9 12h6 M9 16h4',folder:'M3 6h7l2 3h9v12H3z M3 6V4h6l3 3',grid:'M3 3h7v7H3z M14 3h7v7h-7z M3 14h7v7H3z M14 14h7v7h-7z',list:'M8 6h13M8 12h13M8 18h13M3 6h1M3 12h1M3 18h1',chat:'M3 4h18v13H8l-5 4z',arrow:'M5 12h14M13 6l6 6-6 6',upload:'M12 17V3M6 9l6-6 6 6M4 17v4h16v-4',search:'M10 17a7 7 0 1 0 0-14 7 7 0 0 0 0 14M15 15l6 6',plus:'M12 4v16M4 12h16',sun:'M12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8 M12 2v2M12 20v2M2 12h2M20 12h2M5 5l1 1M18 18l1 1M5 19l1-1M18 6l1-1',note:'M5 3h14v18H5zM8 8h8M8 12h8M8 16h5',team:'M8 11a4 4 0 1 0 0-8 4 4 0 0 0 0 8M2 21v-3a6 6 0 0 1 12 0v3M16 4a4 4 0 0 1 0 8M18 15a5 5 0 0 1 4 5',save:'M4 3h14l3 3v15H3V3z M7 3v6h10V3M7 21v-8h10v8',download:'M12 3v13M7 11l5 5 5-5M3 18v3h18v-3',share:'M9 12l6-6M9 12l6 6M18 3a3 3 0 1 0 0 6 3 3 0 0 0 0-6M6 9a3 3 0 1 0 0 6 3 3 0 0 0 0-6M18 15a3 3 0 1 0 0 6 3 3 0 0 0 0-6',highlighter:'m5 16 9-12 6 5-9 12-6-5z M3 21h9',check:'m4 12 5 5L20 6',copy:'M8 8h13v13H8zM16 8V3H3v13h5',more:'M5 11v2M12 11v2M19 11v2',back:'M19 12H5M11 6l-6 6 6 6',close:'m5 5 14 14M19 5 5 19',trash:'M4 7h16 M9 7V4h6v3 M6 7l1 13h10l1-13 M10 11v6 M14 11v6'};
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
const VIEWER_TIMEOUT_MS=60000;
const categoryStates=new Map();      // the server's category state per document (todo, tagged, uncategorized, failed): shown, never saved
const originalInfo=new Map(),viewerRoots=new Map(),viewerLoads=new Map(),viewerFailed=new Set(),viewerPage=new Map(),viewerKinds=new Map(),viewerModules={},viewerRevealed=new Map();
// Original-file info arrives with the document list at boot. A document added
// later in the session (an upload) is looked up once, on demand.
const originalInfoAsked=new Set();let originalInfoRefresh=null;
function refreshOriginalInfo(){
 return originalInfoRefresh||=(async()=>{
  try{for(const d of await window.CitelyAPI.documents())originalInfo.set(d.id,{has:!!d.has_original,compatible:d.original_compatible!==false})}catch{}
  finally{originalInfoRefresh=null;redrawFallbackThumbs();render()}
 })();
}
function makeLibraryUI(){return {folderId:null,view:'overview',fileView:'list',query:'',selection:new Set(),libraryHistory:[],libraryHistoryIndex:-1,categoryFilter:'',typeFilter:'',sourceSort:'newest',collectionId:null,filePlace:'all'}}
const personalLibraryUI=makeLibraryUI();
const libraryUI=()=>ORG.active?ORG.ui:personalLibraryUI;
const libraryId=()=>ORG.active?ORG.id:currentSpace;
const librarySpace=()=>ORG.active?orgSpace():space();
const params=new URLSearchParams(location.search);
let workspaceLoaded=false; // Background reads can render before boot restores the incoming address.
let dark=false,catalog=null,currentSpace=params.get('space')||'org',deskId=params.get('desk'),desk=null,work=null,annotationRecords={},activeDocId=null,currentPage=4,zoom=100,landscape=false,dirty=false,dirtyAnn=new Set(),busy=false,mobilePane='document',highlightTool=false,tempCitations=[],docFilter='all',tabScroll=0,chatScroll=null,guest=null,signedIn=true,draft='',storageVersions=new Map(),askController=null,legacyMessages=[];
try{dark=(localStorage.getItem('citely-'+theme+'-mode')||(matchMedia('(prefers-color-scheme: dark)').matches?'dark':'light'))==='dark'}catch{}
// The embedded demo follows the website theme without changing product sessions.
if(window.CitelyAPI.demo)window.addEventListener('message',e=>{if(e.origin!==location.origin||e.source!==parent||e.data?.type!=='citely-demo-theme'||!['light','dark'].includes(e.data.theme))return;dark=e.data.theme==='dark';if(catalog)render();});
function space(){for(const o of catalog.orgs){const w=o.spaces.find(s=>s.id===currentSpace);if(w)return w}return catalog.orgs[0].spaces[0]}
function organization(){return catalog.orgs.find(o=>o.spaces.some(w=>w.id===space().id))}
function allSpaces(){return catalog.orgs.flatMap(o=>o.spaces.map(w=>({...w,orgName:o.name})))}
function doc(id){return (ORG.active&&orgSpace().docs.find(d=>d.id===id))||allSpaces().flatMap(w=>w.docs).find(d=>d.id===id)}
function scopeDocs(){if(desk?.type==='collection'){const ids=collections().find(c=>c.id===desk.id)?.documentIds||[];return space().docs.filter(d=>ids.includes(d.id))}return desk?.type==='folder'?space().docs.filter(d=>d.folder===desk.id):[doc(desk?.id)].filter(Boolean)}
function activeDoc(){if(!activeDocId)return scopeDocs()[0];return doc(activeDocId)||{id:activeDocId,name:tempCitations.find(c=>c.docId===activeDocId)?.source||'Document',pages:Math.max(currentPage,...(pageCache.get(activeDocId)||[]).map(p=>p.page))}}
function initials(n){return n.split(' ').slice(0,2).map(n=>n[0]||'').join('').toUpperCase()}
let toastTimer,editRevision=0,unreadMessages=false;
// Demo allowance from /me/usage ({limited:false} for the admin or when off).
// The server enforces it; this only explains it and avoids pointless requests.
// The allowance as the server last said it; {unknown:true} until it has said, or when it could not be asked
// and nothing is known yet. Unknown is shown as unknown, never as unlimited (the server still enforces limits).
const USAGE_UNKNOWN='Usage unknown: your allowance could not be loaded. Limits still apply.';
let usageInfo={unknown:true};
async function readLegacyUsage(){let next;try{next=await window.CitelyAPI.usage()}catch{next=usageInfo.unknown?{unknown:true}:usageInfo}
 const changed=JSON.stringify(next)!==JSON.stringify(usageInfo);usageInfo=next;if(changed)render()}
// ---- Allowance of the workspace (story 3.2, GET /workspace/allowance) ----
// One reducer with named phases, no flags that combine into a state:
//   loading  nothing known yet, a read is under way        ready    the numbers
//   stale    the numbers, but the last read failed         unknown  nothing known and the read failed
//   legacy   an older backend has no such route: the demo panel from /me/usage above keeps working
// Questions are only ever shown as a percentage of today's and this week's limit; held limits as used of limit.
let allow={phase:window.CitelyAPI.allowance?'loading':'legacy',data:null};
function allowReduce(s,ev){
 if(ev.type==='switch')return window.CitelyAPI.allowance?{phase:'loading',data:null}:s;   // the numbers belong to the workspace just left
 if(ev.type==='read')return s.phase==='unknown'?{phase:'loading',data:null}:s;
 if(ev.type==='ok')return {phase:'ready',data:ev.data};
 if(ev.type==='failed')return s.data?{phase:'stale',data:s.data}:{phase:'unknown',data:null};
 if(ev.type==='older')return {phase:'legacy',data:null};
 return s}
let allowAbort=null,allowTimer=0;
function setAllow(ev){if(ev.type==='switch')allowAbort?.abort();const next=allowReduce(allow,ev);if(JSON.stringify(next)===JSON.stringify(allow))return;
 const typing=document.activeElement?.id==='message-input'?document.activeElement.selectionStart:null;
 allow=next;scheduleAllowRead();render();if(typing!==null){const i=$('#message-input');if(i&&!i.disabled){i.focus();i.setSelectionRange(typing,typing)}}}
// A meter at 100% lifts when its reset time passes: read again then, so the box never stays locked on an old answer.
function scheduleAllowRead(){clearTimeout(allowTimer);const q=allow.data?.questions||{};
 const at=Math.min(...['day','week'].map(k=>q[k]&&meterPct(q[k].used_percent)>=100&&q[k].resets_at?Date.parse(q[k].resets_at):Infinity));
 if(at<Infinity)allowTimer=setTimeout(()=>void refreshUsage(),Math.min(Math.max(at-Date.now(),0)+1000,2**31-1))}
// The workspace this page is acting in: a team workspace names itself, the personal one sends nothing.
const workspaceHeader=()=>ORG.active?ORG.id:catalog?space()?.workspace_id||null:null;
// Every workspace-scoped request (asking, uploads and their jobs, documents, conversations) reads it when it is sent.
window.CitelyAPI.useWorkspace?.(workspaceHeader);
// A request about one document acts in the workspace of the space that holds it; a document in no known space is personal.
window.CitelyAPI.useDocumentWorkspace?.(id=>{if(ORG.active&&orgSpace().docs.some(d=>d.id===id))return ORG.id;for(const o of catalog?.orgs||[])for(const w of o.spaces)if(w.docs.some(d=>d.id===id))return w.workspace_id||null;return null});
async function readAllowance(){
 allowAbort?.abort();const ctl=allowAbort=new AbortController();setAllow({type:'read'});
 try{const data=await window.CitelyAPI.allowance(workspaceHeader(),ctl.signal);if(ctl.signal.aborted)return;setAllow({type:'ok',data})}
 catch(e){if(ctl.signal.aborted||e?.isCancelled)return;if(e?.status===404){setAllow({type:'older'});return readLegacyUsage()}setAllow({type:'failed'})}}
const refreshUsage=()=>catalog&&allow.phase!=='legacy'?readAllowance():readLegacyUsage();
document.addEventListener('click',e=>{const up=e.target.closest?.('[data-upgrade]');if(up){upgradeModal(up.dataset.upgrade);return}if(e.target.closest?.('[data-allow-retry]'))void refreshUsage();
 if(e.target.closest?.('[data-dismiss-summary]')){uploadBatch=null;render()}});
// Back to this tab, or a different workspace: the numbers may have changed.
window.addEventListener('focus',()=>void refreshUsage());
document.addEventListener('visibilitychange',()=>{if(!document.hidden)void refreshUsage()});
// Why a new question can't be sent right now, from the server's last refusal. One state, one function that moves it:
//   open    nothing is holding the box          cooldown  a rate limit: counts down from Retry-After, re-opens at zero
//   quota   paid questions are unavailable, saved answers can still be requested
//   locked  the workspace is unavailable
let gate={state:'open'},gateTimer=0;
// The question on its way: one declared machine (public/citely-ask.js). askTo() is its only writer here and says whether the event
// was taken; askController is the request's abort switch, held only while this page's question is being asked.
let ask=CitelyAsk.initial();
const askTo=e=>{const before=ask;ask=CitelyAsk.step(ask,e);return ask!==before};
const isAsking=()=>ask.name==='asking';
const askingNow=id=>ask.name==='asking'&&ask.question.id===id;
function setGate(g){gate=g;clearInterval(gateTimer);gateTimer=0;if(g.until)gateTimer=setInterval(tickGate,g.state==='cooldown'?250:1000)}
function tickGate(){const left=Math.ceil((gate.until-Date.now())/1000);if(left>0){const el=$('#cd');if(el)el.textContent=clockText(left);return}
 setGate({state:'open'});render();void refreshUsage()}
const clockText=s=>s>=3600?`${Math.floor(s/3600)}:${String(Math.floor(s/60)%60).padStart(2,'0')}:${String(s%60).padStart(2,'0')}`:`${Math.floor(s/60)}:${String(s%60).padStart(2,'0')}`;
const WAIT_TEXT={questions_per_hour:'Too many questions this hour.',concurrent:'Too many questions are being answered at once.'};
// A reset time, exact, in the reader's own time zone (owner's decision, 2026-12-01): "today at 01:14 PM" and the time left,
// "in 2 h 14 min" (minutes rounded up, so it is never shorter than the real wait). Every [data-reset-at] on the page counts down.
function waitWords(ms){const m=Math.max(1,Math.ceil(ms/60000)),d=Math.floor(m/1440),h=Math.floor(m%1440/60),n=m%60;
 return 'in '+[d?`${d} day${d===1?'':'s'}`:'',h?`${h} h`:'',n?`${n} min`:''].filter(Boolean).join(' ')}
function resetWhen(iso){const at=new Date(iso),day=x=>new Date(x.getFullYear(),x.getMonth(),x.getDate()).getTime(),days=Math.round((day(at)-day(new Date()))/864e5);
 const clock=at.toLocaleTimeString(undefined,{hour:'2-digit',minute:'2-digit'});
 return `${days===0?'today':days===1?'tomorrow':'on '+at.toLocaleDateString(undefined,days<7?{weekday:'long'}:{weekday:'long',day:'numeric',month:'long'})} at ${clock}`}
function resetPhrase(iso){if(!iso||isNaN(Date.parse(iso)))return '';const ms=Date.parse(iso)-Date.now();return ms>0?`${resetWhen(iso)} (${waitWords(ms)})`:'now'}
const resetHTML=iso=>`<span data-reset-at="${esc(iso)}">${esc(resetPhrase(iso))}</span>`;
setInterval(()=>{for(const el of document.querySelectorAll('[data-reset-at]'))el.textContent=resetPhrase(el.dataset.resetAt)},15000);
// The server's words, with its "It resets in …" (true when it was sent) told again in the reader's time, counting down. HTML.
const timedHTML=(detail,iso)=>{const base=String(detail||'').replace(/\s*It resets in [^.]*\.$/,'');return esc(base)+(iso&&!isNaN(Date.parse(iso))?` It resets ${resetHTML(iso)}.`:'')};
const questionFull=(k,r)=>`You've reached ${k==='five_hour'?'your 5-hour':k==='day'?"today's":"this week's"} question limit.${r.resets_at?` It resets ${resetHTML(r.resets_at)}.`:''}`;
const docsFull=d=>`You have ${d.documents.limit} documents. Delete one to add another, or see Plus (coming soon).`;
function questionBlock(){
 if(gate.state==='cooldown')return {text:(WAIT_TEXT[gate.key]||'Too many requests.')+' Try again soon.'};
 if(gate.state==='locked')return {text:gate.text};
 return null}
// HTML: the words, and the reset time as a live [data-reset-at].
function paidQuestionLimit(){
 if(gate.state==='quota')return timedHTML(gate.text,gate.resetsAt);
 const q=allow.data?.questions;
 for(const k of [q?.five_hour?'five_hour':'day','week']){const r=q?.[k];if(r&&meterPct(r.used_percent)>=100)return questionFull(k,r)}
 return null}
function uploadBlock(d=allow.data){if(!d)return null;const full=a=>a&&a.limit!=null&&a.used>=a.limit;
 if(full(d.documents))return {text:docsFull(d)};
 if(full(d.pages))return {text:'No pages left. Delete a document to make room.'};
 if(d.storage&&d.storage.limit_mb!=null&&d.storage.used_mb>=d.storage.limit_mb)return {text:'Storage is full. Delete a document to free space.'};
 return null}
const blockOf=kind=>kind==='questions'?questionBlock():uploadBlock();
// One handler for what a limit refusal does to a question (the box and the words), for every limit_key of docs/EPIC3-3.2-API.md.
// A refused question: a limit's timing goes to the gate (its own machine); what is left is the notice and the cut answer, for the ask machine.
function refuseQuestion(e,partial){const r=e.refusal,key=r.limitKey,wait=r.retryAfterSeconds,at=r.resetsAt?Date.parse(r.resetsAt):wait>0?Date.now()+wait*1000:NaN;let notice='';
 if((key==='questions_per_hour'||key==='concurrent')&&wait>0)setGate({state:'cooldown',key,until:Date.now()+wait*1000});
 else if(['credits_per_5_hours','credits_per_day','credits_per_week','azure_daily_budget','azure_monthly_budget','azure_unavailable'].includes(key))setGate({state:'quota',text:e.detail,resetsAt:r.resetsAt,until:isNaN(at)?null:at});
 else if(['workspace_suspended','workspace_closed'].includes(key))setGate({state:'locked',text:e.detail,until:isNaN(at)?null:at});
 else notice=key==='in_progress'?'This question is still being answered. Wait for the answer, then ask again.':e.detail;   // questions_per_document and any key the page does not know yet
 // The stopped answer's line stays in the chat, so it names the fixed time, not a wait that would go stale.
 const stoppedDetail=r.resetsAt&&!isNaN(Date.parse(r.resetsAt))?String(e.detail||'').replace(/\s*It resets in [^.]*\.$/,'')+` It resets ${resetWhen(r.resetsAt)}.`:e.detail;
 return {notice,cut:partial?{text:partial,detail:stoppedDetail}:null}}
// What a refused upload says on its row: the page's own words for the document cap, the server's for the rest.
const uploadReason=e=>e.refusal.limitKey==='documents'&&allow.data?.documents?.limit!=null?docsFull(allow.data):e.detail;
function allowance(kind){return usageInfo.limited?usageInfo[kind]:null}
const dailyAllowance=()=>usageInfo?.period==='daily';
function limitText(kind){const b=blockOf(kind);if(b)return b.text;const a=allowance(kind);if(!a)return '';const noun=kind==='questions'?'questions':'document uploads';
 if(a.used>=a.limit&&dailyAllowance())return `You've used today's ${a.limit} ${noun}. They reset tomorrow.`;
 return a.used>=a.limit?`You've used all ${a.limit} ${noun} in this demo. Thank you for trying Citely!`:`The live demo has reached today's ${kind==='questions'?'question':'upload'} limit. Please try again tomorrow, or explore the guided demo.`}
// What the account has but can't use today because the whole site's daily
// limit (shared by everyone) is nearly reached. Shown, so "3 of 5" after a
// reset is explained instead of looking like the reset didn't work.
const heldBack=a=>Math.max(0,a.limit-Math.min(a.used,a.limit)-a.remaining);
const heldNote=a=>heldBack(a)?` · ${heldBack(a)} held back by the live demo's shared daily limit`:'';
function usageNote(kind){if(usageInfo.unknown)return USAGE_UNKNOWN;const a=allowance(kind);if(!a)return '';return a.remaining>0?`${a.remaining} of ${a.limit} demo ${kind} left${dailyAllowance()?' today':''}${heldNote(a)}`:limitText(kind)}
const outOf=kind=>{if(blockOf(kind))return true;if(kind==='questions'&&(allow.data||gate.state==='quota'))return false;const a=allowance(kind);return !!a&&a.remaining<=0};
// The upload allowance as a meter, shown in the Upload dialog: a bar of the
// account's uploads plus the per-file limits, or the note once they're used up.
function allowUploadMeter(d=allow.data){if(!d)return allow.phase==='unknown'?`<div class="usage-meter" role="status">${esc(USAGE_UNKNOWN)}</div>`:'';
 const docs=d.documents,cells=docs.limit==null?'':Array.from({length:docs.limit},(_,i)=>`<i class="${i<docs.used?'used':''}"></i>`).join('');
 const st=d.storage,pct=st.limit_mb?Math.min(100,Math.floor(st.used_mb/st.limit_mb*100)):0;
 return `${docs.limit==null?'':`<div class="usage-meter${docs.used>=docs.limit?' exhausted':''}" role="status"><span class="usage-bar" aria-hidden="true">${cells}</span><span><strong>${docs.used} of ${docs.limit}</strong> documents</span></div>`}${st.limit_mb==null?'':`<div class="store-line${pct>=80?' is-warn':''}"><span><strong>${mbText(st.used_mb)}</strong> of ${mbText(st.limit_mb)} storage used</span><span class="allow-bar" aria-hidden="true"><i style="width:${pct}%"></i></span></div>`}`}
function uploadMeter(){if(allow.phase!=='legacy')return allowUploadMeter();if(usageInfo.unknown)return `<div class="usage-meter" role="status">${esc(USAGE_UNKNOWN)}</div>`;const a=allowance('uploads');if(!a)return '';
 // The bar and the words must say the same thing. remaining is what is really
 // left: the account's own uploads, further limited by the whole site's daily
 // cap (shared by everyone). Boxes the account owns but the daily cap holds
 // back are drawn dashed, and the words say why there are fewer.
 const used=Math.min(a.used,a.limit),free=Math.max(0,Math.min(a.remaining,a.limit-used)),held=Math.max(0,a.limit-used-free);
 const bar=Array.from({length:a.limit},(_,i)=>`<i class="${i<used?'used':i<used+free?'':'capped'}"></i>`).join('');
 const words=a.remaining>0?`<strong>${free} of ${a.limit}</strong> demo uploads left${dailyAllowance()?' today':''}${heldNote(a)} · up to ${usageInfo.max_upload_mb} MB and ${usageInfo.max_pages} pages each`:esc(limitText('uploads'));
 return `<div class="usage-meter${a.remaining<=0?' exhausted':''}" role="status" aria-label="${esc(usageNote('uploads'))}"><span class="usage-bar" aria-hidden="true">${bar}</span><span>${words}</span></div>`}
document.addEventListener('click',e=>{if(!window.CitelyAPI.demo)return;if(e.target.closest?.('#more-team,#more-share,[data-manage],[data-workspaces]')){e.preventDefault();e.stopImmediatePropagation();if(typeof dxClosePop==='function')dxClosePop();modal('Your private workspace',`<p class="modal-description">Sharing, invitations and account management are available in the full product. This demo stays private in your browser tab and sends nothing to other people.</p><p class="fine-print">You can explore files, folders, conversations, original documents, highlights, notes and exports here.</p>`);}},true);
// Library history follows locations, not changes to a file or theme.

const fileScrollPositions=new Map();
function syncLibraryHistory(){
 const next={space:libraryId(),folder:libraryUI().folderId,collection:libraryUI().collectionId,view:libraryUI().view,place:libraryUI().filePlace};
 if(JSON.stringify(next)===JSON.stringify(libraryUI().libraryHistory[libraryUI().libraryHistoryIndex]))return;
 libraryUI().libraryHistory=libraryUI().libraryHistory.slice(0,libraryUI().libraryHistoryIndex+1);
 libraryUI().libraryHistory.push(next);libraryUI().libraryHistoryIndex=libraryUI().libraryHistory.length-1;
}
function travelLibrary(direction){
 const index=libraryUI().libraryHistoryIndex+direction,state=libraryUI().libraryHistory[index];
 if(!state)return;
 libraryUI().libraryHistoryIndex=index;if(!ORG.active)currentSpace=state.space;else{ORG.reading=null;ORG.readText=null}libraryUI().folderId=state.folder;libraryUI().collectionId=state.collection||null;libraryUI().view=state.view;libraryUI().filePlace=state.place||'all';
 libraryUI().query='';libraryUI().selection.clear();render();
}

function toast(t){$('#toast').textContent=t;$('#toast').classList.add('show');clearTimeout(toastTimer);toastTimer=setTimeout(()=>$('#toast').classList.remove('show'),3500)}
function modal(title,body,eyebrow){const m=$('#modal');m.classList.remove('wide');m.classList.toggle('org-dialog',ORG.active);m.classList.add('rd');m.innerHTML=`<div class="dhead"><div>${eyebrow?`<span class="modal-eyebrow">${esc(eyebrow)}</span>`:''}<h2 id="modal-title">${esc(title)}</h2></div><button class="ibtn" data-close aria-label="Close">${RD.ico('close')}</button></div><div class="rd-legacy dbody">${body}</div>`;m.setAttribute('aria-labelledby','modal-title');m.dataset.theme=theme;m.dataset.dark=dark;m.querySelectorAll('[data-close]').forEach(b=>b.onclick=()=>m.close());if(!m.open)m.showModal();m.onclick=e=>{if(e.target===m)m.close()}}
function fail(e){console.error(e);toast(e.message||'Something went wrong. Please try again.')}
async function readRecord(key){const data=await window.CitelyAPI.read(key);storageVersions.set(key,data.revision);return data.value}
// Writes to one record go one after another, each with the revision the previous one returned: an answer saved
// while the notes save never races it into a conflict.
const writeQueues=new Map();
function writeRecord(key,value){const run=async()=>{const data=await window.CitelyAPI.write(key,value,storageVersions.get(key)||0);storageVersions.set(key,data.revision);return data};
 const next=(writeQueues.get(key)||Promise.resolve()).catch(()=>{}).then(run);writeQueues.set(key,next);return next}
// The conversation record, saved; when another tab (or an earlier save) moved it on, its messages and these are
// merged by id and written once more, instead of the same conflict repeating until a reload.
// Saves the conversation as it is when the write runs (not as it was when a slower save began, which would write an
// older conversation over a newer answer), and works out what is still unsaved from what differs.
async function saveChat(){const saved=await writeChat(chatSnapshot());chatBase=JSON.stringify(saved);dirty=unsaved()}
function unsaved(){return JSON.stringify(chatSnapshot())!==chatBase||dirtyAnn.size>0||work.notes!==noteBase.content}
async function writeChat(snapshot){const key=workKey();try{await writeRecord(key,snapshot);return snapshot}catch(e){if(e.status!==409)throw e}
 // Another tab saved this record meanwhile (it holds no chat history to lose): take its revision and write again.
 // Deleted or cleared elsewhere: never written back from this tab's copy.
 if(!await readRecord(key))throw Error('This conversation was cleared or deleted in another tab. Reload to continue.');
 await writeRecord(key,snapshot);return snapshot}
// Where the folder catalog lives, set once in boot() and never by anything else except a refused write:
//   legacy  the browser-written `catalog` record is the truth (an older server, or this person's folders have not moved)
//   server  the server's catalog is the truth: every change is its own call, saveCatalog() writes nothing, and the legacy record is never read or written
//   moved   a legacy save was answered "your folders moved" (423): this page stops saving the catalog until it is reloaded
let catalogMode='legacy',profileRevision=0;
const CATALOG_MOVED='Your folders moved to the new version of Citely. Reload this page.';
let catalogWrites=Promise.resolve();
function saveCatalog(){
 if(catalogMode==='server')return Promise.resolve();
 if(catalogMode==='moved')return Promise.reject(Error(CATALOG_MOVED));
 const save=catalogWrites.catch(()=>{}).then(()=>writeRecord('catalog',clone(catalog)).catch(e=>{if(e?.status===423)catalogMode='moved';throw e}));catalogWrites=save;return save}
// A dialog that changes the catalog. One submission at a time, with the button
// saying what is happening. A failed save may still have landed (the response
// was lost while the server woke), so the server copy is checked before an
// error is shown: if the change is there, the dialog completes normally.
// In server mode `server(snapshot)` makes the change's own call (apply() has already changed the local copy, which
// is kept after a success: uploads still under way live only there); the check reads the server catalog again.
async function catalogChange(form,{busyLabel,apply,landed,done,showError,server,payload,target}){
 if(form.dataset.busy)return;form.dataset.busy='1';
 const button=form.querySelector('button.primary,button[type=submit],button:not([type])'),label=button?.textContent;
 if(button){button.disabled=true;button.textContent=busyLabel}
 if(ORG.active){
  const id=ORG.id,ui=ORG.ui,key=[id,form.id,target||payload?.id].join(':');
  try{
   await orgOnce(key,async()=>{
    let error;
    try{await server(payload,id)}catch(e){error=e}
    const read=await orgLoadLibrary({loading:false});
    if(ORG.ui!==ui)return;
    if(read&&(!error||landed(ORG.catalog,payload))){if(form.isConnected)done();else render();return}
    const message=error?.message||'The library could not be refreshed. Try again.';
    if(form.isConnected)showError(message);else{render();toast(message)}
   });
  }finally{delete form.dataset.busy;if(button&&button.isConnected){button.disabled=false;button.textContent=label}}
  return;
 }
 const before=clone(catalog),snapshot=apply();
 try{if(catalogMode==='server'){if(!server)throw Error('This change cannot be saved in the new version of Citely yet.');await server(snapshot)}else await saveCatalog();done()}
 catch(e){
  let onServer=false;
  try{
   if(catalogMode==='server'){const fresh=await window.CitelyAPI.catalog();onServer=fresh.mode==='server'&&landed(fresh.catalog,snapshot);if(onServer)profileRevision=fresh.revision}
   else{const fresh=await window.CitelyAPI.read('catalog');onServer=!!fresh.value&&landed(fresh.value,snapshot);if(onServer)storageVersions.set('catalog',fresh.revision)}
  }catch{}
  if(onServer){done();return}
  catalog=before;showError(e.message);
 }finally{delete form.dataset.busy;if(button&&button.isConnected){button.disabled=false;button.textContent=label}}
}
const spaceIn=(c,id)=>c.orgs.flatMap(o=>o.spaces).find(w=>w.id===id);
function annotations(id){return {...(annotationRecords[id]||{layout:'portrait',zoom:100}),marks:savedAnnotations.filter(a=>a.document_id===id).map(a=>({...a,page:a.page_number}))}}
function newWork(){return {notes:'',members:[directory[0]],invites:[],access:'private',messages:[]}}
// The loader (studio-api.ts) plays until the workspace, and the conversation in the
// address if any, is on screen underneath; a failure is shown in it, with Retry.
async function boot(){const loading=window.CitelyAPI.loader?.boot;try{const user=await window.CitelyAPI.init();directory=[{id:user.id,name:user.name,email:user.email,hasName:user.hasName}];const documentsPending=window.CitelyAPI.documents(null);documentsPending.catch(()=>{});const reply=window.CitelyAPI.catalog?await window.CitelyAPI.catalog():{mode:'legacy'};if(reply.mode==='migrating')throw Error('Your folders are being moved to the new version. Reload this page in a moment.');if(reply.mode==='server'){catalogMode='server';catalog=reply.catalog;profileRevision=reply.revision}else{catalog=await readRecord('catalog');if(!catalog){catalog=clone(initialCatalog);try{await saveCatalog()}catch(e){catalog=await readRecord('catalog');if(!catalog)throw e}}}if(window.CitelyAPI.orgs&&!user.hasName&&catalog.profile?.name)directory[0].name=catalog.profile.name;   // an older profile name stands in until the person saves one
 if(!allSpaces().some(w=>w.id===currentSpace))currentSpace=allSpaces()[0].id;await syncDocuments(documentsPending);void refreshUsage();if(deskId)await loadDesk();const wantsOrg=params.get('org');if(wantsOrg)await orgBoot();else restoreLibraryLocation();workspaceLoaded=true;render();loading?.ready();if(!wantsOrg)void orgBoot().then(orgShown).then(inviteArrival);else inviteArrival()}catch(e){if(loading){loading.error(e.message,()=>location.reload());return}$('#root').innerHTML=`<div class="boot">${logo()}<span>${esc(e.message)}</span><button class="button" onclick="location.reload()">Retry</button></div>`}}
// Keep reading position in this browser tab. Only a reload of the same authorized
// workspace and document consumes it. Chat, notes and document contents stay out.
const deskPositionKey='citely.reading-position';
window.addEventListener('pagehide',()=>{
 try{
  const shared=OrgDesk.active()?OrgDesk.state:null;
  if(!shared&&!(deskId&&work)){sessionStorage.removeItem(deskPositionKey);return}
  sessionStorage.setItem(deskPositionKey,JSON.stringify({user:directory[0].id,space:libraryId(),org:ORG.active,
   desk:shared?.id||deskId,source:shared?.id||activeDocId,page:shared?.page||currentPage,pane:shared?.pane||deskPane,tab:shared?.tab||dxTab}));
 }catch{/* Storage may be disabled. */}
});
function takeDeskPosition(id){
 if(workspaceLoaded||performance.getEntriesByType('navigation')[0]?.type!=='reload')return null;
 try{
  const saved=JSON.parse(sessionStorage.getItem(deskPositionKey));
  sessionStorage.removeItem(deskPositionKey);
  return saved?.user===directory[0].id&&saved.space===libraryId()&&saved.org===ORG.active&&saved.desk===id
   &&Number.isSafeInteger(saved.page)&&saved.page>0&&['chat','doc','notes'].includes(saved.pane)?saved:null;
 }catch{return null}
}
async function loadDesk(){
 // Opening another conversation while this one is still loading must not let
 // this load finish into it: every continuation checks it is still current.
 const epoch=deskEpoch,stale=()=>epoch!==deskEpoch;
 const f=space().folders.find(f=>f.id===deskId)||collections().find(c=>c.id===deskId),d=doc(deskId);
 if(!f&&!d){deskId=null;history.replaceState(null,'',window.CitelyAPI.asset('/studio.html'));toast('This item is no longer available.');return}
 desk={type:f?(space().folders.some(x=>x.id===deskId)?'folder':'collection'):'file',id:deskId,name:f?.name||d.name};
 // The conversation's messages are the server's turns, its only writer. Messages a record kept from before that
 // (or, for a file never opened, its document's turns from before) are shown first, read-only, and never rewritten.
 const record=await readRecord(workKey());if(stale())return;work=record||newWork();
 const older=record?(record.messages||[]):desk.type==='file'?turnMessages(await window.CitelyAPI.history(desk.id)):[];if(stale())return;
 const turns=turnMessages(await window.CitelyAPI.turns(conversationId()));if(stale())return;
 legacyMessages=record?.messages||[];
 const seen=new Set();work.messages=[...older,...turns].filter(m=>!seen.has(m.id)&&seen.add(m.id));
 work.notes ||= '';work.messages.forEach(m=>{m.id ||= uid();m.citations=mapCitations(m.citations||[],desk.id)});
 chatBase=JSON.stringify(chatSnapshot());annotationRecords={};
 const last=work.messages.filter(m=>m.role==='assistant').at(-1);tempCitations=last?.citations||[];activeMessageId=last?.id||null;
 activeDocId=tempCitations[0]?.docId||scopeDocs()[0]?.id;currentPage=tempCitations[0]?.page||1;setActiveView();docFilter=tempCitations.length?'cited':'all';
 const saved=takeDeskPosition(deskId);
 if(saved&&scopeDocs().some(d=>d.id===saved.source)){
  activeDocId=saved.source;currentPage=saved.page;setActiveView();
  deskPane=saved.pane;mobilePane='';if(['notes','hls','cites'].includes(saved.tab))dxTab=saved.tab;
 }
 render();
 await Promise.allSettled([loadNotes(),loadAnnotations(),...[...new Set([...scopeDocs().map(d=>d.id),...tempCitations.map(c=>c.docId)])].map(async id=>{const d={id};try{const view=await readRecord('view:'+d.id);if(stale())return;annotationRecords[d.id]=view||{layout:'portrait',zoom:100}}catch(e){if(!stale())notifyStatus(e.message)}await loadPageText(d.id)})]);if(stale())return;setActiveView();render();
}
function setActiveView(){const a=annotations(activeDocId);landscape=a.layout==='landscape';zoom=a.zoom||100;currentPage=Math.min(currentPage,activeDoc()?.pages||1)}
function modeButton(){return `<button class="icon-button appearance" data-mode title="Switch to ${dark?'light':'dark'} mode" aria-label="Switch to ${dark?'light':'dark'} mode">${ico('sun')}</button>`}
function background(){return '<div class="art-background" aria-hidden="true"><i></i><i></i><i></i><div class="grid-lines"></div></div>'}
// A conversation still loading (desk chosen, its record not read yet) is not drawn: loadDesk renders once it is.
function render(){if(!catalog||(deskId&&desk&&!work))return;
 // Re-rendering replaces the whole workspace, which used to drop keyboard
 // focus: typing in the notes or question box while something loaded in the
 // background lost keystrokes. Remember the focused field and caret, restore
 // them below.
 const focused=document.activeElement,focusId=focused?.id&&$('#root')?.contains(focused)?focused.id:null;
 const caret=focusId&&typeof focused.selectionStart==='number'?[focused.selectionStart,focused.selectionEnd,focused.scrollTop]:null;
 const viewerFocus=focused?.closest?.('[data-original-host]')?.dataset.documentId;
 if(workspaceLoaded&&!deskId&&!guest)writeLibraryLocation();
 renderNow();hydrateLogos();
 if(viewerFocus&&document.activeElement===document.body)viewerModule(viewerFocus)?.restoreFocus?.(viewerRoots.get(viewerFocus));
 if(focusId){const el=document.getElementById(focusId);if(el&&el!==document.activeElement&&!el.disabled){el.focus({preventScroll:true});if(caret&&el.setSelectionRange){try{el.setSelectionRange(caret[0],caret[1]);el.scrollTop=caret[2]}catch{}}}}
}
// A redraw replaces the whole workspace, including the document pane, which used to snap
// back to its first page while the page counter still said otherwise (every saved highlight,
// answer or tool toggle did it). The pane's scroll position is kept across a redraw, but only
// for the same document on the same page: opening another page or citation scrolls on its own.
// The page saved with the position is the page the pane is showing, not the one just asked for: a page click has already
// changed currentPage when the redraw starts, and restoring then would undo the move (#39).
function paperScrollState(){const v=$('#paper-viewport'),id=activeDoc()?.id;return v&&deskId&&desk?{doc:id,page:viewerPage.get(id)??currentPage,top:v.scrollTop}:null}
function restorePaperScroll(keep){
 if(!keep||!keep.top||!deskId||!desk||activeDoc()?.id!==keep.doc||currentPage!==keep.page)return;
 const put=()=>{const v=$('#paper-viewport');if(!v)return;const before=v.style.scrollBehavior;v.style.scrollBehavior='auto';v.scrollTop=keep.top;ownScroll(v);v.style.scrollBehavior=before};
 put();requestAnimationFrame(put);   // again once the original has laid itself out
}
// Scrolls the document pane only. scrollIntoView also scrolls every ancestor, the window included,
// which pushed the top of the app out of view whenever the page had any spare height.
// Where the app itself last scrolled the original (a citation, a page arrow, zoom, a restored place): a scroll that lands there is
// the app's, and the page control already names the page it went to.
let ownScrollTop=-1;
const ownScroll=v=>{ownScrollTop=v.scrollTop};
const isOwnScroll=v=>Math.abs(v.scrollTop-ownScrollTop)<2;
function scrollPaperTo(target,block='start',behavior='auto'){
 const v=$('#paper-viewport');if(!v||!target||!v.contains(target))return;
 const t=target.getBoundingClientRect(),r=v.getBoundingClientRect();
 let top=v.scrollTop+(t.top-r.top);if(block==='center')top-=(v.clientHeight-t.height)/2;
 v.scrollTo({top:Math.max(0,top),behavior});ownScroll(v)}
function renderNow(){queueMicrotask(()=>document.querySelectorAll('[data-once]').forEach(e=>playedOnce.add(e.dataset.once)));syncUploadScope();if(!deskId&&!guest&&(!ORG.active||!orgSuspended()&&!ORG.reading))syncLibraryHistory();if(deskId)workspacePassages.clear();const oldFiles=$('#file-items');if(oldFiles)fileScrollPositions.set(oldFiles.dataset.scrollKey,oldFiles.scrollTop);const old=$('#messages');if(old)chatScroll=old.scrollTop;const paperKeep=paperScrollState();document.body.dataset.theme=theme;document.body.dataset.mode=dark?'dark':'light';document.documentElement.dataset.mode=document.body.dataset.mode;const orgDesk=!deskId&&OrgDesk.active();document.body.className=deskId||orgDesk?'desk-body':!guest?'library-files':'';const markup=orgDesk?'':background()+(deskId&&desk?deskHTML():libraryHTML()),rootEl=$('#root');if(orgDesk){OrgDesk.mounted()?OrgDesk.refresh():rootEl.innerHTML=OrgDesk.html()}else if(!(deskId&&desk)&&rootEl.querySelector(':scope>.lx-shell'))morph(rootEl,markup);else rootEl.innerHTML=markup;if(deskId&&desk){paintPageText();mountOriginal();restorePaperScroll(paperKeep);const ne=$('#notes-editor');if(ne)ne.value=work.notes;}bindCommon();if(orgDesk)OrgDesk.bind();else if(deskId&&desk)bindDesk();else{bindLibrary();paintThumbs()}OrgExports.bind();const files=$('#file-items');if(files)files.scrollTop=fileScrollPositions.get(files.dataset.scrollKey)||0}
// ---- Original+ library ---------------------------------------------------
// Collections use existing folder records, preserving their conversation IDs.
// Library changes are morphed in place to retain focus and upload state.
let menu=null;
let sideCollapsed=(()=>{try{return (localStorage.getItem('citely-side-collapsed')??(matchMedia('(max-width:760px)').matches?'1':'0'))==='1'}catch{return false}})();
function toggleSide(){sideCollapsed=!sideCollapsed;try{localStorage.setItem('citely-side-collapsed',sideCollapsed?'1':'0')}catch{}render()}
const recentKey=()=>'citely-recent:'+(ORG.active?'organization:'+ORG.id:currentSpace);
function recentMap(){try{return JSON.parse(localStorage.getItem(recentKey())||'{}')}catch{return {}}}
function noteOpened(id){if(!doc(id))return;try{const m=recentMap();m[id]=Date.now();localStorage.setItem(recentKey(),JSON.stringify(m))}catch{}}
function recentDocs(){const m=recentMap();return librarySpace().docs.filter(d=>m[d.id]).sort((a,b)=>m[b.id]-m[a.id])}
function themeChoice(){try{return localStorage.getItem('citely-'+theme+'-mode')||'system'}catch{return 'system'}}
function setThemeChoice(choice){try{localStorage.setItem('citely-'+theme+'-mode',choice)}catch{}dark=choice==='system'?matchMedia('(prefers-color-scheme: dark)').matches:choice==='dark';render()}
try{matchMedia('(prefers-color-scheme: dark)').addEventListener('change',e=>{if(themeChoice()==='system'){dark=e.matches;render()}})}catch{}
const fileKinds={pdf:['PDF','#B42318'],doc:['DOC','#2F62C9'],docx:['DOCX','#2F62C9'],ppt:['PPT','#C05A14'],pptx:['PPTX','#C05A14'],xls:['XLS','#1E7A45'],xlsx:['XLSX','#1E7A45'],csv:['CSV','#1E7A45']};
function kindOf(name){const ext=(String(name).split('.').pop()||'').toLowerCase();return fileKinds[ext]||[(ext||'file').toUpperCase().slice(0,4),'#5F646C']}
const chevron=`<svg class="lx-chev" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><path d="m6 9 6 6 6-6"/></svg>`;
const docsIn=id=>librarySpace().docs.filter(d=>d.folder===id);
function wsMenuHTML(){return `<button class="pop-scrim lx-scrim" data-key="scrim-ws" data-close-menus aria-label="Close workspace menu"></button><div class="pop lx-menu lx-ws-menu" data-key="menu-ws" role="menu" aria-label="Workspaces" style="left:14px;top:118px">${catalog.orgs.map(o=>`<div class="lx-menu-group"><div class="lbl lx-menu-label"><span>${esc(o.name)}</span><button class="text-button" data-newspace="${o.id}">+ Workspace</button></div>${o.spaces.map(w=>`<button class="mi lx-mi" role="menuitem" data-switch="${w.id}"><span class="wav lx-ws-avatar small" style="width:30px;height:30px">${esc(initials(w.name))}</span><span class="t lx-mi-text"><strong>${esc(w.name)}</strong><small>${w.docs.length} ${w.docs.length===1?'file':'files'}</small></span>${w.id===currentSpace&&!ORG.active?`<span class="lx-current" aria-label="Current">${RD.ico('check','i i-sm')}</span>`:''}</button>`).join('')}</div>`).join('')}${orgMenuHTML()}<hr class="lx-menu-rule">${ORG.active?'':`<button class="mi lx-mi" role="menuitem" data-rename>${RD.ico('pen')}<span class="t"><strong>Rename this workspace</strong></span></button>`}<button class="mi lx-mi" role="menuitem" data-create-org>${RD.ico('plus')}<span class="t"><strong>Create organization</strong></span></button></div>`}
function avatarMenuHTML(org=false){const me={...directory[0],name:displayName()};return `<button class="pop-scrim lx-scrim" data-key="scrim-avatar" data-close-menus aria-label="Close account menu"></button><div class="pop up lx-menu lx-account-menu" data-key="menu-avatar" role="menu" aria-label="Account" style="left:14px;bottom:76px"><div class="mi static lx-account-card">${RDAV.avatarHTML(catalog.profile?.avatar,48,me.name)}<span class="t"><strong>${esc(me.name)}</strong><small>${esc(me.email)}</small></span></div><hr><button class="mi lx-mi" role="menuitem" data-view="settings" ${org?'data-org-tab="settings"':''}>${RD.ico('settings')}<span class="t"><strong>Settings</strong></span></button>${org?'':`<button class="mi lx-mi" role="menuitem" data-manage>${RD.ico('download')}<span class="t"><strong>Copy or export workspace</strong></span></button>`}<button class="mi lx-mi" role="menuitem" data-tour>${RD.ico('spark')}<span class="t"><strong>How it works</strong></span></button>${window.CitelyAPI.demo?'':`<button class="mi lx-mi" role="menuitem" data-trusted>${RD.ico('shield')}<span class="t"><strong>Trusted browsers</strong></span></button>`}${window.CitelyAPI.demo?`<button class="mi lx-mi" role="menuitem" data-demo-reset>${RD.ico('clock')}<span class="t"><strong>Reset demo</strong></span></button><a class="mi lx-mi" href="${esc(window.CitelyAPI.asset('/'))}" target="_top">${RD.ico('back')}<span class="t"><strong>Back to Citely</strong></span></a>`:`<hr><button class="mi danger lx-mi lx-danger" role="menuitem" data-logout>${RD.ico('logout')}<span class="t"><strong>Sign out</strong></span></button>`}</div>`}
function orgHistoryHTML(ui){return `<div class="org-library-history" role="group" aria-label="Library history"><button class="icon-button" data-history="-1" aria-label="Previous library view" ${ui.libraryHistoryIndex>0?'':'disabled'}>${ico('back')}</button><button class="icon-button org-forward" data-history="1" aria-label="Next library view" ${ui.libraryHistoryIndex<ui.libraryHistory.length-1?'':'disabled'}>${ico('back')}</button></div>`}
/* Views already in the redesign are drawn straight into the page; the others are wrapped as legacy until they are ported. */
const RD_PORTED=['overview','home','folders','collections','settings','team','citations'];
function rdWrap(html){const org=ORG.active,view=org?ORG.ui.view:libraryUI().view,ported=RD_PORTED.includes(view)&&!(org&&(orgSuspended()||ORG.reading||ORG.libState==='failed'||ORG.libState==='loading'));return ported?html:`<div class="rd-legacy">${html}</div>`}
function libraryHTML(){const org=ORG.active,o=curOrg()||{name:'Organization',role:'reader'},ui=libraryUI(),w=librarySpace(),me={...directory[0],name:displayName()};
 const nav=[['overview','Overview','home'],['home','Library','doc'],['folders','Folders','folder'],['collections','Collections','grid'],['citations','Citations','quote'],['team','Team','users'],['settings','Settings','settings']].filter(([v])=>v!=='team'||ORG.active);   // Team belongs to organizations only
 // Team is where the people are: in an organization it opens the Team page.
 const tabOn=v=>ui.view===v;
 const showNav=!org||!orgSuspended(),inPageNav=org&&sideCollapsed&&showNav;
 const tabs=`<nav class="nav lx-tabs${org?" org-tabs":""}" aria-label="Sections">${nav.filter(([v])=>v!=='settings').map(([v,n,i])=>`<button data-view="${v}" ${org?`data-org-tab="${v==='home'?'library':v}"`:''} class="lx-tab ${tabOn(v)?'active':''}" ${tabOn(v)?'aria-current="page"':''}>${RD.ico(i)}<span>${n}</span>${v==='home'?`<span class="n">${org?(ORG.lib||[]).length:w.docs.length}</span>`:''}</button>`).join('')}</nav>`;
 const folderLinks=`<div class="lx-folders" data-key="folders"><span class="side-label lx-side-head">Folders</span>${w.folders.length?[...w.folders].sort((a,b)=>a.name.localeCompare(b.name)).map(f=>`<button class="folder lx-place ${ui.folderId===f.id?'active':''}" data-folder="${f.id}" title="${esc(f.name)}" ${ui.folderId===f.id?'aria-current="true"':''}>${RD.ico('folder','i i-sm')}<span class="ell">${esc(f.name)}</span></button>`).join(''):'<small class="side-empty lx-hint">No folders yet</small>'}</div>`;
 const wsIcon=org?RD.orgIcon(o.icon,30,o.name,o.id):`<span class="wav lx-ws-avatar">${esc(initials("My workspace"))}</span>`;
 const crumb=org&&ORG.reading?'File':nav.find(n=>n[0]===ui.view)?.[1]||'Workspace';
 // Inside a folder or collection its name follows the page name, as the title (the big heading is gone, #1, #57).
 const place=ui.view==='home'&&!(org&&ORG.reading)?(ui.folderId&&ui.filePlace==='all'?w.folders.find(f=>f.id===ui.folderId)?.name:ui.collectionId?collections().find(c=>c.id===ui.collectionId)?.name:''):'';
 // Library, Overview, Folders and Collections have no hero: the breadcrumb is their title. The org library keeps its heading (Issue 27).
 const titled=!(org&&ORG.reading)&&(['overview','folders','collections','home'].includes(ui.view)||ui.view==='citations'||ui.view==='team'&&org);
 const searchBtn=`<button class="qs original-quick-search" data-quick-search>${RD.ico('search')}<span>Quick search</span><kbd>⌘ K</kbd></button>`;
 return `<div class="rd ws shell lx-shell${org?" org-mode":""}${menu?' menu-open':''}${sideCollapsed?' side-collapsed':''}${catalog.profile?.compact?' compact-library compact':''}"><aside class="side lx-side" data-key="side" aria-label="Library">
 <div class="lx-brand-row"><a class="brand lx-brand" href="${window.CitelyAPI.asset('/')}" aria-label="Citely website">${logo()}</a>${showNav&&org?orgHistoryHTML(ui):''}</div>
 <button class="ws-btn lx-ws-btn" data-menu="ws" aria-haspopup="true" aria-expanded="${menu==='ws'}"${ORG.invites?.length?` aria-label="${esc(org?o.name:w.name)}. ${ORG.invites.length} invitation${ORG.invites.length===1?'':'s'} waiting"`:''}>${wsIcon}${ORG.invites?.length?`<span class="lx-badge" aria-hidden="true">${ORG.invites.length}</span>`:''}<span class="t lx-ws-text"><strong>${esc(org?o.name:w.name)}</strong><small>${org?`Organization · ${esc(orgKit().roleWord(o.role))}`:`${esc(organization().name)} workspace`}</small></span>${RD.ico('chev','i i-sm')}</button>
 ${showNav?searchBtn:''}
 ${showNav&&!inPageNav?tabs:""}
 ${showNav?folderLinks:""}
 <div class="side-foot lx-side-foot"><button type="button" class="folder lx-place" data-field-guide>${RD.ico('doc','i i-sm')}<span>Field guide</span></button><button class="acct lx-avatar-btn" data-menu="avatar" aria-haspopup="true" aria-expanded="${menu==='avatar'}" aria-label="Account and appearance"><span class="lx-avatar" data-avatar-peek>${RDAV.avatarHTML(catalog.profile?.avatar,44,me.name)}</span><span class="t"><strong>${esc(me.name)}</strong></span></button></div></aside>\n <div class="side-edge" data-key="edge"><button class="side-handle" type="button" data-toggle-side aria-label="${sideCollapsed?'Show':'Hide'} the sidebar" aria-expanded="${!sideCollapsed}">${RD.ico('panel','i i-sm')}</button></div>\n <div class="wmain original-main-shell"><header class="wtop lx-top" data-key="top"><button class="ibtn icon-button lx-side-toggle original-mobile-toggle" data-toggle-side aria-label="${sideCollapsed?'Show':'Hide'} the sidebar" aria-expanded="${!sideCollapsed}">${RD.ico('panel')}</button><a class="brand original-compact-brand" href="${window.CitelyAPI.asset('/')}" aria-label="Citely website">${logo()}</a>${titled?`<h1 class="crumb original-breadcrumb lx-title">${esc(org?o.name:w.name)} <span>/ ${esc(crumb)}${place?' / '+esc(place):''}</span></h1>`:`<span class="crumb original-breadcrumb">${esc(org?o.name:w.name)} <span>/ ${esc(crumb)}</span></span>`}${titled&&['folders','collections'].includes(ui.view)?`<div class="end lx-top-actions">${headActionsHTML()}</div>`:''}</header><main class="wbody lx-main" data-key="${org?`org-${ui.view}-${ORG.view}-${ORG.reading||""}`:`view-${ui.view}`}">${inPageNav?tabs:""}${inPageNav?searchBtn.replace('class="qs original-quick-search"','class="qs original-quick-search org-collapsed-search"'):""}${rdWrap(org?orgMainHTML():ui.view==='overview'?overviewHTML():ui.view==='collections'?collectionsHTML():ui.view==='folders'?foldersHTML():ui.view==='citations'?citationsPageHTML():ui.view==='settings'?settingsHTML():filesHTML())}</main></div>${menu==='ws'?wsMenuHTML():''}${menu==='avatar'?avatarMenuHTML(org):''}</div>`}
// New folder (or collection) and Upload: in the org library heading, in the quick-action bar, or in the top bar of Folders and Collections.
function headActionsHTML(){const coll=libraryUI().view==='collections';return `<button class="btn" ${coll?'data-new-collection':'data-new-folder'} ${orgArrangeAttrs()}>${RD.ico('plus')}New ${coll?'collection':'folder'}</button>${ORG.active?orgUploadHTML():`<button class="btn primary" data-upload ${outOf('uploads')?'data-exhausted':''} ${uploadBlock()?'aria-disabled="true" aria-describedby="upload-why"':''}>${RD.ico('upload')}Upload files</button>${uploadBlock()?`<p class="blocked-note" id="upload-why" role="status">${RD.ico('lock')}<span>${esc(uploadBlock().text)}</span></p>`:''}`}${orgArrangeNote()}`}
// The avatar picker (citely-avatar.js) edits catalog.profile.avatar; each pick redraws at once and is saved one at a time (the profile has a revision).
RDAV.initialsOf=n=>initials(n||'');RDAV.current=()=>catalog.profile?.avatar;RDAV.rerender=()=>render();
let avatarSaves=Promise.resolve();
// Your profile (name, avatar) is one record on the server; this page holds a copy. A save in another tab of this browser says so
// over a BroadcastChannel, and coming back to the page reads it at once; the organization's 10-second clock reads it at most every
// 30 seconds, so a change made on another device shows too. The copy is replaced only when the server's revision moved, never while
// your own save is on its way or a field is being typed in.
const profileTabs=typeof BroadcastChannel==='function'?new BroadcastChannel('citely-profile'):null;
let profileReading=false,profileReadAt=0;
async function refreshProfile(force=true){
  if(catalogMode!=='server'||profileReading||document.visibilityState!=='visible'||(!force&&Date.now()-profileReadAt<30000))return;
  profileReading=true;profileReadAt=Date.now();
  try{
    await avatarSaves;
    const fresh=await window.CitelyAPI.catalog();
    if(fresh.mode!=='server'||fresh.revision===profileRevision||document.activeElement?.matches?.('input,textarea,select'))return;
    const had=JSON.stringify(catalog.profile);
    catalog.profile=fresh.catalog.profile;profileRevision=fresh.revision;
    if(JSON.stringify(catalog.profile)!==had)render();
  }catch{}finally{profileReading=false}
}
window.refreshProfile=refreshProfile;
if(profileTabs)profileTabs.onmessage=()=>void refreshProfile();
window.addEventListener('focus',()=>void refreshProfile());
document.addEventListener('visibilitychange',()=>void refreshProfile());
RDAV.onChange=cfg=>{catalog.profile={...catalog.profile,avatar:cfg};render();avatarSaves=avatarSaves.then(()=>catalogMode==='server'?window.CitelyAPI.saveProfile({...catalog.profile,avatar:cfg},profileRevision).then(r=>{profileRevision=r.revision;profileTabs?.postMessage('saved')},async e=>{toast(e?.message||'The avatar could not be saved. Try again.');try{const fresh=await window.CitelyAPI.catalog();if(fresh.mode==='server'){catalog.profile=fresh.catalog.profile;profileRevision=fresh.revision}}catch(err){toast(err?.message||'Your profile could not be read again. Reload the page.')}render()}):catalogChange(document.createElement('div'),{busyLabel:'Saving…',apply:()=>{},landed:fresh=>JSON.stringify(fresh.profile?.avatar)===JSON.stringify(cfg),server:async()=>{},done:()=>{},showError:m=>toast(m)}))};
const personalSettingsTabs=['Profile','Appearance','Notifications','Data & privacy','Your exports','Billing'];
let settingsTab=params.get('export')?'Your exports':'Profile';   // the export email opens Your exports
if(params.get('export'))personalLibraryUI.view='settings';
const collections=()=>librarySpace().collections||[];
const collectionDocs=c=>librarySpace().docs.filter(d=>(c.documentIds||[]).includes(d.id));
// With the organization API the account's own name is the one copy (directory[0].name, set in boot); the demo keeps the profile name.
const displayName=()=>window.CitelyAPI.orgs?directory[0].name:catalog.profile?.name||directory[0].name;
const sourceCategory=d=>String(d.category||'Uncategorized');
// Automatic tags read "Category › Subcategory"; the filter offers each category on its own too.
function workspaceCategories(){const all=new Set(librarySpace().docs.map(sourceCategory));for(const c of [...all])if(c.includes(' › '))all.add(c.split(' › ')[0]);return [...all].sort((a,b)=>a.localeCompare(b))}
// Shown while the server has not tagged an upload yet; a Ready or hand-cleared row never waits.
const categorizing=d=>!d.category&&d.categorySource!=='user'&&['Queued','Processing','Reading'].includes(d.status);
function categoryHTML(d){const label=`Set category for ${esc(d.name)}`;if(categorizing(d))return `<button class="text-button category-cell loading" data-category-doc="${esc(d.id)}" ${orgArrangeAttrs()} aria-label="Categorizing… ${label}" title="Categorizing…"><i class="cat-skel" aria-hidden="true"></i><i class="cat-skel short" aria-hidden="true"></i></button>`;const failed=!d.category&&d.categorySource!=='user'&&categoryStates.get(d.id)==='failed';const [main,...rest]=(failed?'Categorization failed › Retry available':sourceCategory(d)).split(' › '),sub=rest.join(' › ');return `<button class="text-button category-cell" data-category-doc="${esc(d.id)}" ${orgArrangeAttrs()} aria-label="${label}"><strong class="cat-main">${esc(main)}</strong>${sub?`<small class="cat-sub">${esc(sub)}</small>`:''}</button>`}
const inCategory=(d,c)=>{const own=sourceCategory(d);return own===c||own.startsWith(c+' › ')};
// The server's automatic tag fills an empty category, or replaces an earlier automatic one;
// a category a person set (or cleared) is theirs and is never changed.
function autoCategory(d,label){if(!label||d.category===label||d.categorySource==='user'||(d.category&&d.categorySource!=='auto'))return false;d.category=label;d.categorySource='auto';return true}
function filterSources(docs){
 const filtered=docs.filter(d=>(!libraryUI().categoryFilter||inCategory(d,libraryUI().categoryFilter))&&(!libraryUI().typeFilter||kindOf(d.name)[0]===libraryUI().typeFilter));
 const order=new Map(librarySpace().docs.map((d,i)=>[d.id,i]));
 const chronological=(a,b)=>{const at=Date.parse(a.ingestedAt||a.ingested_at),bt=Date.parse(b.ingestedAt||b.ingested_at);return Number.isFinite(at)&&Number.isFinite(bt)&&at!==bt?at-bt:order.get(a.id)-order.get(b.id)};
 return [...filtered].sort((a,b)=>libraryUI().sourceSort==='title'?a.name.localeCompare(b.name):libraryUI().sourceSort==='category'?sourceCategory(a).localeCompare(sourceCategory(b))||a.name.localeCompare(b.name):libraryUI().sourceSort==='oldest'?chronological(a,b):chronological(b,a));
}
// Folders and collections: the saved design's card grid (preview fcards). data-folder / data-collection stay on the card button so the existing binders open it.
function cardGridHTML(kind,items,docsOf){const folder=kind==='folder';
 if(!items.length)return `<div class="panel"><div class="empty"><span class="eglyph">${RD.ico(folder?'folder':'grid')}</span><h3>No ${folder?'folders':'collections'} yet</h3><p>${folder?'Give each line of inquiry a place to grow.':'Group sources across folders.'}</p><button class="btn primary" ${folder?'data-new-folder':'data-new-collection'} ${orgArrangeAttrs()}>${RD.ico('plus')}New ${folder?'folder':'collection'}</button></div></div>`;
 return `<div class="fgrid">${items.map((f,i)=>{const docs=docsOf(f);return `<div class="fcard" style="--i:${i}"><button class="fmain" ${folder?'data-folder':'data-collection'}="${esc(f.id)}" aria-label="Open ${esc(f.name)}"><span class="fi">${RD.ico(folder?'folder':'grid')}</span><div><strong>${esc(f.name)}</strong><br><small>${docs.length} ${folder?'files':'sources'}</small></div><span class="stack">${docs.slice(0,3).map(thumbHTML).join('')}</span></button><button class="ibtn sm fdel" ${folder?'data-delete-folder':'data-delete-collection'}="${esc(f.id)}" ${orgArrangeAttrs()} aria-label="Delete ${esc(f.name)}">${RD.ico('trash')}</button></div>`}).join('')}</div>`}
function collectionsHTML(){return `<div class="original-content">${cardGridHTML('collection',collections(),collectionDocs)}</div>`}
function foldersHTML(){return `<div class="original-content">${cardGridHTML('folder',librarySpace().folders,f=>docsIn(f.id))}</div>`}
function settingsHTML(){const profile=catalog.profile||{},tabs=personalSettingsTabs,name=displayName();
 const row=(label,hint,inner)=>`<div class="form-row"><div class="l"><strong>${label}</strong><small>${hint}</small></div>${inner}</div>`;
 const sw=(on,attr,label)=>`<button type="button" class="switch" role="switch" aria-checked="${!!on}" ${attr} aria-label="${label}"></button>`;
 const content=settingsTab==='Profile'?`<div class="panel" style="padding:4px 20px">${row('Avatar','Pick a suggestion or make your own.',RDAV.pickerHTML(profile.avatar,name))}<form id="profile-form" novalidate>${row('Display name','Shown to people in your organizations.',`<div class="field"><div class="inline"><div class="input"><input id="profile-name" maxlength="70" required aria-label="Display name" value="${esc(name)}"></div></div></div>`)}${row('Workspace name','The name of your personal workspace.',`<div class="field"><div class="inline"><div class="input"><input id="profile-workspace" maxlength="70" required aria-label="Workspace name" value="${esc(space().name)}"></div><button class="btn primary" type="submit">Save changes</button></div><p class="form-error" id="profile-error" role="status"></p></div>`)}</form>${row('Email','From how you sign in.',`<div class="inline"><div class="input" style="background:var(--hover)"><input type="email" aria-label="Email" value="${esc(directory[0].email)}" disabled aria-describedby="profile-email-note"></div><span class="ro" id="profile-email-note">${RD.ico('lock','i i-sm')}Can’t be changed here</span></div>`)}</div>`:
 settingsTab==='Appearance'?`<div class="panel" style="padding:4px 20px">${row('Theme','Follow your device or pick one. Saved on this device.',`<div class="themes">${[['light','l','Light'],['dark','d','Dark'],['system','s','System']].map(([v,k,n])=>`<button type="button" class="tcard" aria-pressed="${themeChoice()===v}" data-theme-choice="${v}"><span class="sw ${k}"><i></i></span><strong>${n}</strong></button>`).join('')}</div>`)}<form id="appearance-form">${row('Compact rows','Fit more files on screen.',`<div>${sw(profile.compact,'data-compact-switch','Compact rows')}<p class="form-error" id="appearance-error" role="status"></p></div>`)}</form>${row('Reduce motion','Also follows your device setting.',sw(motionReduced(),'data-motion-switch','Reduce motion'))}</div>`:
 settingsTab==='Notifications'?`<div class="panel" style="padding:4px 20px">${row('Stay in the loop','Notification preferences are coming soon.',`<div class="limits">${['Processing complete','Research reminders','Product updates'].map(n=>`<div class="lrow"><span>${n}</span><span class="tag grey">Coming soon</span></div>`).join('')}</div>`)}</div>`:
 settingsTab==='Your exports'?OrgExports.pageHTML():
 settingsTab==='Billing'?`<div class="panel" style="padding:4px 20px">${allow.phase==='legacy'?`<div class="rd-legacy">${allowancePanelHTML()}</div>`:billingHTML()}</div>`:
 `<div class="panel" style="padding:4px 20px">${row('Your data & privacy','Export your workspace, including its sources, folders, collections and saved work.',`<div class="privacy-acts"><button class="btn" data-manage>${RD.ico('export')}Copy or export workspace</button>${window.CitelyAPI.demo?'':`<button class="btn" data-trusted>${RD.ico('shield')}Trusted browsers</button>`}<a class="btn" href="${window.CitelyAPI.asset('/privacy/')}">${RD.ico('doc')}Privacy policy</a></div>`)}</div>`;
 const head=`<header class="whead"><div><span class="eyebrow">MAKE IT YOURS</span><h1>Settings</h1><p>The details that make your workspace feel right.</p></div></header>`;
 return `<div class="original-content settings-page">${head}<div class="tabs" role="tablist">${tabs.map(t=>`<button role="tab" aria-selected="${settingsTab===t}" data-settings-tab="${esc(t)}" ${settingsTab===t?'aria-current="page"':''}>${t}</button>`).join('')}</div>${content}</div>`}
const motionReduced=()=>{try{return localStorage.getItem('citely-motion')==='reduced'}catch{return false}};
function applyMotion(){document.documentElement.dataset.motion=motionReduced()?'reduced':'full'}applyMotion();
// ---- The allowance panel (overview and Billing tab) ----
const nf=v=>Number(v).toLocaleString('en-GB'),mbText=v=>v>=1024?(Math.round(v/102.4)/10)+' GB':nf(v)+' MB';
function allowRows(d){const rows=[],q=d.questions||{};
 // sub and hint are HTML: the reset time counts down in place. Before the first question the five hours have not started.
 const pctRow=(k,label,noun)=>{const m=q[k];if(!m)return;const pct=meterPct(m.used_percent),st=pct>=100?'full':pct>=80?'warn':'ok',when=resetPhrase(m.resets_at)?resetHTML(m.resets_at):'';
  const idle=!when&&k!=='week'?' · Your 5 hours start with your next question':'';
  rows.push({label,st,pct,html:true,num:pctText(pct),sub:pct===null?'Questions · no limit':`Questions${when?' · resets '+when:idle}`,
   hint:st==='full'?questionFull(k,m):st==='warn'?`Close to ${esc(noun)} question limit.${when?' It resets '+when+'.':''}`:''})};
 if(q.five_hour)pctRow('five_hour','5-hour limit','your 5-hour');
 else pctRow('day','Today',"today's");
 pctRow('week','This week',"this week's");
 const held=(label,used,limit,fmt,note,warn,full)=>{if(limit==null)return;const pct=limit<=0?100:Math.min(100,Math.floor(used/limit*100)),st=pct>=100?'full':pct>=80?'warn':'ok',left=Math.max(0,limit-used);
  rows.push({label,st,pct,num:`${fmt(used)}<small> of ${fmt(limit)}</small>`,sub:`${fmt(left)} left · ${note}`,hint:st==='full'?full:st==='warn'?warn(left):''})};
 held('Documents',d.documents.used,d.documents.limit,nf,'Delete one to free a place',l=>`${l} more ${l===1?'document':'documents'} allowed on ${d.plan.name}.`,docsFull(d));
 held('Pages held',d.pages.used,d.pages.limit,nf,'Across all your documents',l=>`${nf(l)} pages left. Delete a document to make room.`,'No pages left. Delete a document to make room.');
 held('Storage',d.storage.used_mb,d.storage.limit_mb,mbText,'Original files you uploaded',l=>`${mbText(l)} left. Delete a document to free space.`,'Storage is full. Delete a document to free space.');
 return rows}
// A percentage, or "Unlimited" when the plan sets no limit (the API sends null then). Never prints "null".
// A meter's value from the API, read in one place: a real number is clamped to 0 to 100 and rounded; null means the plan has
// no limit; anything else (text, NaN, an object) is unknown. Only what this returns is ever drawn, so no raw value reaches the page.
const meterPct=v=>typeof v==='number'&&Number.isFinite(v)?Math.max(0,Math.min(100,Math.round(v))):v===null?null:undefined;
const pctText=v=>v===null?'Unlimited':v===undefined?'Unknown':v+'%';
const allowRowHTML=(r,i)=>`<li class="allow-row meter is-${r.st}" style="--i:${i}"><div class="meter-head"><span class="allow-label">${esc(r.label)}</span><strong class="allow-num">${r.num}</strong></div>${r.pct==null?'':`<div class="bar" aria-hidden="true"><i style="--p:${r.pct/100}"></i></div>`}<small>${r.html?r.sub:esc(r.sub)}</small>${r.hint?`<p class="allow-hint">${ico(r.st==='full'?'lock':'warn')}<span>${r.html?r.hint:esc(r.hint)}</span></p>`:''}</li>`;
function allowPanelHTML(labelId){const d=allow.data,ph=allow.phase,retry=`<button class="btn" type="button" data-allow-retry>${ico('refresh')}Try again</button>`;
 const body=ph==='loading'?`<p class="sr-only" role="status">Loading your allowance…</p><ul class="allow-rows meters" aria-hidden="true">${[0,1].map(()=>'<li class="meter allow-skel"><span class="skel" style="--sw:60%"></span><span class="skel big"></span></li>').join('')}</ul>`
  :!d?`<div class="allow-banner callout" role="status">${ico('warn')}<span>${esc(USAGE_UNKNOWN)}</span>${retry}</div>`
  :`${ph==='stale'?`<div class="allow-banner callout" role="status">${ico('warn')}<span>Couldn't refresh, showing last known numbers. Limits still apply.</span>${retry}</div><span class="tag grey tag-last">Last known numbers</span>`:''}<ul class="allow-rows meters">${allowRows(d).map(allowRowHTML).join('')}</ul>`;
 return `<section class="allow" aria-labelledby="${labelId}"${ph==='loading'?' aria-busy="true"':''}>${body}</section>`}
function billingHTML(){const d=allow.data,lim=v=>v==null?'No limit':nf(v);
 const asked=d&&Object.values(d.questions||{}).some(m=>m&&meterPct(m.used_percent)!==null);
 const items=d?[['Questions',asked?'A 5-hour and a weekly limit':'No limit'],['Documents',lim(d.documents.limit)],['Pages held',lim(d.pages.limit)],['Storage',d.storage.limit_mb==null?'No limit':mbText(d.storage.limit_mb)],['Questions per document',lim(d.questions_per_document?.limit)],['Members',lim(d.members?.limit)]]:[];
 const row=(label,hint,inner,id)=>`<div class="form-row"><div class="l"><strong${id?` id="${id}" role="heading" aria-level="2"`:''}>${label}</strong><small>${hint}</small></div>${inner}</div>`;
 return row('Plan','Paid plans are on their way.',`<div class="plan-line">${d?`<span class="tag free plan-chip">${esc(d.plan.name)} plan</span>`:''}<span class="tag grey">Paid plans · Coming soon</span><button class="btn primary" type="button" id="billing-upgrade" data-upgrade="billing">Upgrade</button></div>`)
  +row('Your allowance','Longer questions and answers use more of your limit.',allowPanelHTML('allow-bill-h'),'allow-bill-h')
  +(d?row('What your plan includes','The limits on your plan.',`<div class="limits plan-limits">${items.map(([k,v])=>`<div class="lrow"><span>${k}</span><strong>${esc(v)}</strong></div>`).join('')}</div>`):'')}
// The Plus interest form (docs/previews/3.2-ui-preview.html): what they found useful, what they would pay for, and whether to email them.
// The server mails each new submission to the admin address once; here a retry of the same words keeps the same submission id.
const UPGRADE_CHOICES=[['documents','More documents and pages'],['questions','Higher question limits'],['files','Bigger files'],['team','A shared team workspace']];
function upgradeModal(origin){
 const email=directory[0]?.email||'';
 modal('Paid plans are coming soon',
  '<p class="modal-description">We aren\'t taking payments yet. Tell us what would make a paid plan worth it, and we\'ll use your answers to shape Plus.</p>' +
  '<div class="int-plus"><strong>Plus is planned to include</strong><ul><li>50 documents and 3,000 pages held</li><li>1 GB storage, files up to 25 MB and 100 pages</li><li>Higher daily and weekly question limits</li></ul></div>' +
  '<form id="upgrade-feedback" novalidate><label class="field">What have you found useful in Citely?' +
  '<textarea name="feedback" rows="3" maxlength="1000" aria-describedby="upgrade-feedback-error"></textarea></label>' +
  '<fieldset class="int-pay"><legend>What would you pay for?</legend>'+UPGRADE_CHOICES.map(([k,t])=>`<label class="int-check"><input type="checkbox" name="pay" value="${k}">${esc(t)}</label>`).join('')+'</fieldset>' +
  (email?`<label class="int-check"><input type="checkbox" name="notify">Email me at ${esc(email)} when Plus is ready</label>`:'') +
  '<p class="form-error" id="upgrade-feedback-error" role="alert"></p>' +
  '<div class="inline-actions"><button class="button" type="button" id="upgrade-not-now">Not now</button><button class="button primary" type="submit">Send</button></div></form>',
  'PLUS · COMING SOON');
 const dialog=$('#modal'),form=$('#upgrade-feedback'),field=form.elements.feedback,send=form.querySelector('[type=submit]'),error=$('#upgrade-feedback-error');
 const controller=new AbortController(),workspace=workspaceHeader();
 let phase='editing',previous='',submissionId='';
 // While one send is in flight nothing in the form can change, so a retry after a failure is the same words, choices and answer.
 const lock=on=>{form.querySelectorAll('textarea,input,[type=submit]').forEach(el=>{el.disabled=on})};
 dialog.addEventListener('close',()=>{controller.abort();$('[data-upgrade="'+origin+'"]')?.focus()},{once:true});
 $('#upgrade-not-now').onclick=()=>dialog.close();
 form.onsubmit=async e=>{
  e.preventDefault();if(phase!=='editing')return;
  const feedback=field.value.trim(),pay=UPGRADE_CHOICES.map(c=>c[0]).filter(k=>form.querySelector(`[name=pay][value=${k}]`).checked),notify=!!form.elements.notify?.checked;
  if(!feedback&&!pay.length){error.textContent='Tell us at least one thing, or choose Not now.';field.focus();return}
  const key=JSON.stringify([feedback,pay,notify]);
  if(key!==previous){previous=key;submissionId=crypto.randomUUID()}
  phase='saving';lock(true);send.textContent='Sending…';error.textContent='';
  try{
   const result=await window.CitelyAPI.sendUpgradeFeedback(submissionId,{feedback,pay,notify},workspace,controller.signal);
   if(!dialog.open||!form.isConnected||controller.signal.aborted)return;
   if(!result?.saved)throw Error('not saved');
   phase='saved';
   form.outerHTML=`<p class="int-thanks" id="upgrade-feedback-saved" role="status" tabindex="-1">${ico('check')}<span>Thank you. We'll use this to shape Plus.${notify&&email?` We'll email ${esc(email)} when it's ready.`:''}</span></p><div class="inline-actions"><button class="button primary" type="button" id="upgrade-close">Close</button></div>`;
   $('#upgrade-close').onclick=()=>dialog.close();$('#upgrade-feedback-saved').focus();
  }catch(err){
   if(!dialog.open||!form.isConnected||controller.signal.aborted)return;
   phase='editing';lock(false);send.textContent='Send';
   error.textContent=err?.status===429?"You've sent a lot of feedback recently. Please try again later.":err?.status>=400&&err.status<500&&err.status!==401?'That could not be accepted. Check what you wrote and try again.':'Your feedback could not be sent. Please try again.';
  }
 };
 field.focus();
}
function allowancePanelHTML(){if(allow.phase!=='legacy')return allowPanelHTML();const storage=usageInfo.storage;
 const meter=(a,noun)=>a?`<div class="ov-meter"><span>${noun[0].toUpperCase()+noun.slice(1)}</span><div><strong>${a.remaining}</strong><span>of ${a.limit} ${noun} left</span></div><small>${a.used??(a.limit-a.remaining)} used${dailyAllowance()?' today':''}</small>${heldBack(a)?`<small class="ov-held">${heldBack(a)} held back by the live demo's shared daily limit (it resets at midnight, India time)</small>`:''}</div>`:'';
 return `<section class="allowance-panel"><h2>${usageInfo.limited?'Demo allowance':'Workspace usage'}</h2>${usageInfo.unknown?`<p class="usage-note" role="status">${esc(USAGE_UNKNOWN)}</p>`:''}<div class="allowance-grid">${meter(allowance('uploads'),'uploads')}${meter(allowance('questions'),'questions')}<div class="ov-meter"><span>Storage</span><div><strong>${storage?sizeText(storage.used_bytes):'—'}</strong><span>${storage?'of '+sizeText(storage.limit_bytes):'Usage unavailable'}</span></div>${storage?`<small>${sizeText(storage.remaining_bytes)} available${storage.reserved_bytes?' · '+sizeText(storage.reserved_bytes)+' uploading':''}</small><progress max="${Math.max(1,storage.limit_bytes)}" value="${Math.min(storage.limit_bytes,storage.used_bytes+storage.reserved_bytes)}" aria-label="Storage used"></progress><small>Stored source files${storage.enabled===false?' · file retention is off':''}</small>`:''}</div><div class="ov-meter"><span>Library</span><div><strong>${space().docs.length}</strong><span>sources</span></div><small>${space().folders.length} folders · ${collections().length} collections</small>${usageInfo.max_upload_mb?`<small>Up to ${usageInfo.max_upload_mb} MB / ${usageInfo.max_pages} pages per file</small>`:''}</div></div></section>`}

function placeDocs(){return filterSources(libraryUI().filePlace==='recent'&&!libraryUI().query?recentDocs():visibleDocs())}
function filesHTML(embedded=false){const org=ORG.active,ui=libraryUI(),w=librarySpace(),f=w.folders.find(f=>f.id===ui.folderId),inFolder=f&&ui.filePlace==='all',c=collections().find(c=>c.id===ui.collectionId);
 return `<div class="lx-files" data-key="files">${embedded||!org?'':orgNameAskHTML()}${c?`<div class="chips lx-folder-head"><button class="text-button" data-view="collections">← Collections</button><span class="muted">Sources stay in their folders</span><div class="lx-folder-actions"><button class="btn sm" data-edit-collection="${esc(c.id)}" ${orgArrangeAttrs()}>Manage sources</button><button class="btn sm danger" data-delete-collection="${esc(c.id)}" ${orgArrangeAttrs()}>Remove collection</button></div></div>`:''}${inFolder?`<div class="chips lx-folder-head"><button class="text-button" data-root-folder>← All sources</button><span class="muted">${docsIn(f.id).length} sources</span></div>`:''}
 <section role="region" class="panel lx-panel${org?" org-panel":""}" data-key="panel" id="file-panel" aria-label="Sources"><div class="lx-drop" data-key="drop" aria-hidden="true">${RD.ico('upload')}<strong>Drop to add to ${esc(c?c.name:inFolder?f.name:w.name)}</strong><span>PDF, Word, PowerPoint, Excel or images</span></div>
 <div class="tools lx-toolbar" data-key="toolbar"><label class="search lx-search">${RD.ico('search')}<input id="file-search" value="${esc(ui.query)}" placeholder="Search titles, authors, DOI…" aria-label="Search files"></label><label class="select"><span class="sr">File type</span><select class="bare" id="source-type" aria-label="File type"><option value="">All types</option>${[...new Set(['PDF','DOCX','XLSX','PPTX',...w.docs.map(d=>kindOf(d.name)[0])])].sort().map(t=>`<option ${ui.typeFilter===t?'selected':''} value="${esc(t)}">${esc(t)}</option>`).join('')}</select>${RD.ico('chev','i i-sm')}</label><label class="select"><span class="sr">Category</span><select class="bare" id="source-category" aria-label="Category"><option value="">All categories</option>${workspaceCategories().map(c=>`<option value="${esc(c)}" ${ui.categoryFilter===c?'selected':''}>${esc(c)}</option>`).join('')}</select>${RD.ico('chev','i i-sm')}</label><label class="select"><span class="sr">Sort sources</span><select class="bare" id="source-sort" aria-label="Sort sources">${[['newest','Newest first'],['oldest','Oldest first'],['title','Title A–Z'],['category','Category A–Z']].map(([v,l])=>`<option value="${v}" ${ui.sourceSort===v?'selected':''}>${l}</option>`).join('')}</select>${RD.ico('chev','i i-sm')}</label><button class="text-button" data-clear-filters ${ui.query||ui.categoryFilter||ui.typeFilter||ui.sourceSort!=='newest'?'':'aria-disabled="true"'}>Clear filters</button><div class="vtoggle view-switch" role="group" aria-label="File view"><button data-fileview="list" class="${ui.fileView==='list'?'active':''}" aria-pressed="${ui.fileView==='list'}" aria-label="List view">${RD.ico('list')}</button><button data-fileview="grid" class="${ui.fileView==='grid'?'active':''}" aria-pressed="${ui.fileView==='grid'}" aria-label="Grid view">${RD.ico('grid')}</button></div>${`<div class="lx-bar-actions">${inFolder?`${org?'':`<button class="btn" data-open="${f.id}" ${docsIn(f.id).length?'':'disabled'}>${RD.ico('chat')}Chat with folder</button>`}<button class="btn danger" data-delete-folder="${esc(f.id)}" ${orgArrangeAttrs()}>${RD.ico('trash')}Delete folder</button>`:''}${c&&!org?`<button class="btn" data-open="${esc(c.id)}" ${(c.documentIds||[]).length?'':'disabled'}>${RD.ico('chat')}Chat with collection</button>`:''}${headActionsHTML()}</div>`}</div>
 <div class="results-line original-results"><span>${placeDocs().length} sources</span>${org?'<button class="text-button org-recent" data-recent>Recent files</button>':''}${org&&!c&&!inFolder&&!embedded?`<span class="org-facts">${orgFactsHTML()}</span>`:`<span>${c?esc(c.name):inFolder?esc(f.name):org?esc(w.name):embedded?'Your library':''}</span>`}</div>
 ${org?'':uploadSummaryHTML()}
 ${ui.selection.size?`<div class="bulk lx-bulk" data-key="bulk" role="toolbar" aria-label="Selected files"><strong>${ui.selection.size} selected</strong>${org?'':`<button class="btn sm ghost" data-chat-selected>${RD.ico('chat','i i-sm')}Chat with selected</button>`}<button class="btn sm ghost" data-group ${orgArrangeAttrs()}>${RD.ico('folder','i i-sm')}New folder with selection</button><button class="btn sm ghost" data-move ${orgArrangeAttrs()}>${RD.ico('folder','i i-sm')}Move to folder</button><button class="btn sm ghost" data-add-collection ${orgArrangeAttrs()}>${RD.ico('grid','i i-sm')}Add to collection</button><button class="btn sm ghost" data-category ${orgArrangeAttrs()}>${RD.ico('tune','i i-sm')}Set category</button>${org?'':`<button class="btn sm ghost" data-export-selected>${RD.ico('export','i i-sm')}Export</button>`}<button class="btn sm danger" data-bulk-delete ${orgBulkDeleteAttrs(ui.selection)}>${RD.ico('trash','i i-sm')}Delete</button><button class="btn sm ghost lx-bulk-clear" data-clear>Clear</button></div>`:''}
 <div id="file-items" role="region" aria-label="Files and folders" tabindex="0" data-scroll-key="${esc(libraryId()+':'+(ui.collectionId?'collection:'+ui.collectionId:ui.folderId||'root')+':'+ui.filePlace)}">${itemsHTML()}</div></section></div>`}
function visibleDocs(){return librarySpace().docs.filter(d=>(!libraryUI().folderId||d.folder===libraryUI().folderId)&&(!libraryUI().collectionId||(collections().find(c=>c.id===libraryUI().collectionId)?.documentIds||[]).includes(d.id))&&[d.name,d.authors,d.doi].filter(Boolean).join(' ').toLowerCase().includes(libraryUI().query.toLowerCase()))}
function visibleFolders(){const ui=libraryUI();return !ORG.active&&!ui.folderId&&!ui.collectionId&&ui.filePlace==='all'&&!ui.query&&!ui.categoryFilter&&!ui.typeFilter?[...librarySpace().folders].sort((a,b)=>a.name.localeCompare(b.name)):[]}
function statusHTML(d){const bad=d.status==='Failed'||d.status==='Not added';return `<span class="st ${d.status==='Ready'?'':bad?'fail':'proc'} status ${d.status==='Ready'?'ready':bad?'failed':'processing'}"><i class="lx-dot" aria-hidden="true"></i>${esc(d.status)}${d.uploadError?`<small role="status">${esc(d.uploadError)}</small>`:d.uploadNote?`<small role="status">${esc(d.uploadNote)}</small>`:''}</span>`}
function docActionHTML(d){const retry=d.status==='Failed'||d.uploadError||d.status==='Not added';return `<button class="btn sm ${retry?'':'ghost'} row-action" ${d.status==='Failed'||d.uploadError?`data-retry="${d.id}"`:`data-open="${d.id}"`} ${!['Ready','Failed'].includes(d.status)&&!d.uploadError?'disabled':''}>${retry?RD.ico('refresh','i i-sm'):''}${d.status==='Not added'?'Try again':d.orgId&&d.status==='Failed'?'Retry upload':d.uploadError?'Retry status':d.status==='Ready'?'Open':d.status==='Failed'?'Retry upload':'Preparing…'}${d.status==='Ready'&&!d.uploadError?RD.ico('arrow','i i-sm'):''}</button>`}
function thumbHTML(d){const [label,color]=kindOf(d.name);return `<span class="thumb lx-thumb" data-thumb="${esc(d.id)}" data-keep style="--kind:${color}"><span class="ext lx-thumb-badge" style="background:${RD.EXT[label]||color}">${esc(label)}</span></span>`}
function emptyMark(){const src=window.CitelyAPI.asset('/branding/citely-04-app-tile.svg');return `<span class="lx-empty-mark" aria-hidden="true"><img class="lx-empty-glow" src="${src}" alt=""><img class="lx-empty-logo" src="${src}" alt=""></span>`}
let newFolderId=null;   // the folder just made: its row glows once (#53)
function folderThumbHTML(f){const ds=docsIn(f.id).slice(0,3);return `<span class="lx-thumb lx-folder-thumb" aria-hidden="true">${ico('folder')}${ds.length?`<span class="lx-folder-kinds">${ds.map(d=>{const [l,c]=kindOf(d.name);return `<i style="--kind:${c}">${esc(l)}</i>`}).join('')}</span>`:''}</span>`}
function itemsHTML(){const org=ORG.active,ui=libraryUI(),ds=placeDocs(),fs=visibleFolders();const recent=ui.filePlace==='recent'&&!ui.query,filtered=!!(ui.query||ui.categoryFilter||ui.typeFilter);
 if(!ds.length&&!fs.length&&org&&!filtered&&!recent&&!ui.folderId&&!ui.collectionId)return orgEmptyHTML();
 if(!ds.length&&!fs.length)return `<div class="empty lx-empty" data-key="empty"><span class="eglyph lx-empty-icon">${RD.ico(filtered?'search':recent?'chat':'doc')}</span><h3>${filtered?'No matches':recent?'Nothing opened yet':'A little room to think.'}</h3><p>${filtered?'Try another search or clear your filters.':recent?(org?'Files show up here once you open them.':'Files show up here once you open a chat with them.'):'Upload documents or move files into this folder.'}</p>${filtered||recent?'':org?(orgUploadBlock()?'':'<button class="btn primary" data-org-upload>Add a document</button>'):'<button class="btn primary" data-upload>Add a document</button>'}</div>`;
 const all=ds.some(d=>!org||d.status==='Ready')&&ds.every(d=>(org&&d.status!=='Ready')||ui.selection.has(d.id)),where=d=>ui.query&&d.folder?' · in '+esc(librarySpace().folders.find(f=>f.id===d.folder)?.name||''):'';
 const owner=org&&orgCan('view_activity').allowed;
 const head=ui.fileView==='list'?`<div class="thead lx-head${org?' org-head':''}" data-key="head"><label class="lx-check"><input class="cbx" type="checkbox" id="select-all" ${all?'checked':''} aria-label="Select all files"></label><span>Name</span>${org?orgColumnsHTML():'<span>Category</span><span>Status</span><span></span>'}<span class="lx-head-actions" style="text-align:right">Actions</span></div>`:`<div class="lx-grid-head" data-key="ghead"><label class="lx-check"><input class="cbx" type="checkbox" id="select-all" ${all?'checked':''}><span>Select all</span></label></div>`;
 const meta=d=>`${d.pages?d.pages+(d.pages==1?' page · ':' pages · '):''}${esc(d.added||'Today')}${where(d)}`;
 const docs=ui.fileView==='list'?ds.map((d,i)=>`<div ${org?'':`draggable="true" data-drag-doc="${esc(d.id)}"`} class="trow lx-item ${org?`org-row${d.status==='Reading'?' uploading':''} `:''}${ui.selection.has(d.id)?'selected':''}" data-key="d:${esc(d.id)}" data-file-id="${esc(d.id)}" ${org?`data-doc-id="${esc(d.id)}"`:''} style="--i:${Math.min(fs.length+i,8)}"><label class="lx-check"><input class="cbx" type="checkbox" aria-label="Select ${esc(d.name)}" data-select="${esc(d.id)}" ${d.status!=='Ready'&&org?'disabled':''} ${ui.selection.has(d.id)?'checked':''}></label><button class="fcell lx-name" ${org?`data-org-open="${esc(d.id)}" ${d.status==='Ready'?'':'disabled'}`:`data-open="${d.id}"`}>${thumbHTML(d)}<span class="t lx-name-text"><strong>${esc(d.name)}</strong><small>${meta(d)}</small></span></button>${org?orgColumnsHTML(d):`<span class="cat lx-type original-source-labels">${categoryHTML(d)}</span>`}${statusHTML(d)}${org?'':'<span></span>'}<span class="racts row-actions">${docActionHTML(d)}${org?orgRowDeleteHTML(d):`<button class="ibtn sm icon-button row-delete" data-delete-doc="${d.id}" aria-label="Delete ${esc(d.name)}" title="Delete ${esc(d.name)}">${RD.ico('trash')}</button>`}</span></div>`).join('')
  :ds.map((d,i)=>`<div ${org?'':`draggable="true" data-drag-doc="${esc(d.id)}"`} class="gcard lx-item ${org?`org-row${d.status==='Reading'?' uploading':''} `:''}${ui.selection.has(d.id)?'selected':''}" data-key="d:${esc(d.id)}" data-file-id="${esc(d.id)}" ${org?`data-doc-id="${esc(d.id)}"`:''} style="--i:${Math.min(fs.length+i,8)}"><label class="lx-check gsel"><input class="cbx" type="checkbox" aria-label="Select ${esc(d.name)}" data-select="${esc(d.id)}" ${d.status!=='Ready'&&org?'disabled':''} ${ui.selection.has(d.id)?'checked':''}></label><button class="gopen lx-name" ${org?`data-org-open="${esc(d.id)}" ${d.status==='Ready'?'':'disabled'}`:`data-open="${d.id}"`}><span class="gthumb">${thumbHTML(d)}</span><span class="gb lx-name-text"><strong>${esc(d.name)}</strong><small>${meta(d)}</small></span></button><span class="gfoot">${statusHTML(d)}<span class="racts row-actions">${docActionHTML(d)}${org?orgRowDeleteHTML(d):`<button class="ibtn sm icon-button row-delete" data-delete-doc="${d.id}" aria-label="Delete ${esc(d.name)}" title="Delete ${esc(d.name)}">${RD.ico('trash')}</button>`}</span></span></div>`).join('');
 return `<div class="lx-collection ${ui.fileView}${org?' org-sources'+(orgCan('view_activity').allowed?' org-with-activity':''):''}" data-key="collection-${ui.fileView}">${head}${ui.fileView==='grid'?`<div class="gridv">${folderItemsHTML(fs,'grid')}${docs}</div>`:folderItemsHTML(fs,'list')+docs}</div>`}
// Folder rows and cards in the library (#52): open on click, and accept files dropped from the computer or dragged from the list.
function folderItemsHTML(fs,view){return fs.map((f,i)=>{const n=docsIn(f.id).length,count=`${n} ${n===1?'file':'files'}`,arrive=newFolderId===f.id?' lx-arrive':'';
 return view==='list'?`<div class="trow lx-item lx-folder-row${arrive}" data-key="f:${esc(f.id)}" data-drop-folder="${esc(f.id)}" style="--i:${Math.min(i,8)}"><span class="lx-check"></span><button class="fcell lx-name" data-folder="${esc(f.id)}">${folderThumbHTML(f)}<span class="t lx-name-text"><strong>${esc(f.name)}</strong><small>${count}</small></span></button><span class="cat lx-type">Folder</span><span></span><span></span><span class="racts row-actions"><button class="btn sm ghost row-action" data-folder="${esc(f.id)}" aria-label="Open ${esc(f.name)}">Open ${RD.ico('arrow','i i-sm')}</button></span></div>`
  :`<div class="gcard lx-item lx-folder-card${arrive}" data-key="f:${esc(f.id)}" data-drop-folder="${esc(f.id)}" style="--i:${Math.min(i,8)}"><button class="gopen lx-name" data-folder="${esc(f.id)}"><span class="gthumb">${folderThumbHTML(f)}</span><span class="gb lx-name-text"><strong>${esc(f.name)}</strong><small>${count}</small></span></button><span class="gfoot"><span class="st">Folder</span><span class="racts row-actions"></span></span></div>`}).join('')}

// ---- In-place updates ---------------------------------------------------
// Patches the live DOM to match freshly built HTML: same elements are kept
// (matched by data-key, else by position and tag), only differences are
// written. An element marked data-keep keeps its children (thumbnails).
function morph(target,html){const t=document.createElement('template');t.innerHTML=html;morphChildren(target,t.content)}
const nodeKey=n=>n.nodeType===1?(n.getAttribute('data-key')||(n.id?'#'+n.id:null)):null;
function sameNode(a,b){return a.nodeType===b.nodeType&&(a.nodeType!==1||(a.tagName===b.tagName&&nodeKey(a)===nodeKey(b)))}
function morphChildren(from,to){
 const keyed=new Map();for(const n of from.childNodes){const k=nodeKey(n);if(k)keyed.set(k,n)}
 const fresh=[...to.childNodes];
 fresh.forEach((n,i)=>{const k=nodeKey(n),here=from.childNodes[i]||null;let match=k?keyed.get(k):here&&!nodeKey(here)&&sameNode(here,n)?here:null;
  if(match&&!sameNode(match,n))match=null;
  if(match){if(k)keyed.delete(k);if(match!==here)from.insertBefore(match,here);patchNode(match,n)}
  else from.insertBefore(n,here)});
 while(from.childNodes.length>fresh.length)from.lastChild.remove();
}
function patchNode(a,b){
 if(a.nodeType!==1){if(a.nodeValue!==b.nodeValue)a.nodeValue=b.nodeValue;return}
 if(a.hasAttribute('data-keep'))return;   // owns its own content and state (a drawn thumbnail)
 for(const {name,value} of [...b.attributes])if(a.getAttribute(name)!==value&&!(name==='value'&&a===document.activeElement))a.setAttribute(name,value);
 for(const {name} of [...a.attributes])if(!b.hasAttribute(name)&&!(a.tagName==='DETAILS'&&name==='open'))a.removeAttribute(name);
 if(a.tagName==='INPUT'){if(a.type==='checkbox'||a.type==='radio')a.checked=b.hasAttribute('checked');else if(a!==document.activeElement&&a.value!==(b.getAttribute('value')??''))a.value=b.getAttribute('value')??''}
 morphChildren(a,b);
 // A select's choice is a property, not an attribute: once set by code or a person, a changed `selected` attribute no longer moves
 // it, so a redraw left the old choice showing (#75: the role select kept the old role after the change was confirmed).
 if(a.tagName==='SELECT'&&a!==document.activeElement){const want=b.querySelector('option[selected]');if(want&&a.value!==want.value)a.value=want.value}
}

// ---- Thumbnails ---------------------------------------------------------
// The first page, slide or sheet of each file, drawn once per session and
// only when its row scrolls into view. Word, Excel and PowerPoint come from
// the original file through the same viewers the reader uses; other files
// show the start of their first page's text.
const thumbs=new Map(),thumbJobs=new Map();let thumbQueue=[],thumbActive=0,thumbObserver=null,thumbResize=null;
function thumbSource(d){const ext=(d.name.split('.').pop()||'').toLowerCase(),v=window.CitelyAPI.viewers||{};if(['docx','xlsx','pptx','pdf'].includes(ext)&&v[ext]&&originalInfo.get(d.id)?.has)return ext;return 'text'}
const officeThumb=d=>{const ext=(d.name.split('.').pop()||'').toLowerCase();return ['docx','xlsx','pptx','pdf'].includes(ext)&&!!(window.CitelyAPI.viewers||{})[ext]};
async function buildThumb(d){if(!d.orgId&&officeThumb(d)&&!originalInfo.has(d.id))await refreshOriginalInfo();const kind=thumbSource(d);
 if(kind!=='text'){const [mod,bytes]=await Promise.all([window.CitelyAPI.loadViewer(kind),window.CitelyAPI.originalFile(d.id,undefined,d.orgId)]);if(!mod.thumbnail)throw Error('No thumbnail');const t=await mod.thumbnail(bytes);return {...t,kind}}
 let pages=pageCache.get(d.id);
 if(!pages){if(d.orgId)pages=await window.CitelyAPI.previewPage(d.id,d.orgId);else{await window.CitelyAPI.loadPages(d.id);pages=pageCache.get(d.id)}}
 const page=pages?.find(p=>p.page===1)||pages?.[0];const text=String(page?.text||'').trim();if(!text)throw Error('No text');
 const el=document.createElement('div');el.className='thumb-text';const h=document.createElement('strong');h.textContent=d.name.replace(/\.[^.]+$/,'');const p=document.createElement('p');p.textContent=text.slice(0,900);el.append(h,p);return {element:el,width:420,height:560,kind}}
function placeThumb(host,t){const stage=document.createElement('span');stage.className='lx-thumb-stage kind-'+t.kind;stage.style.width=t.width+'px';stage.style.height=t.height+'px';stage.append(t.element);const badge=host.querySelector('.lx-thumb-badge');host.replaceChildren(stage);if(badge)host.append(badge);host.classList.add('has-thumb');host.dataset.ratio=t.width/t.height>1.15?'wide':'tall';fitThumb(host)}
function fitThumb(host){const stage=host.firstElementChild;if(!stage?.classList.contains('lx-thumb-stage'))return;const w=parseFloat(stage.style.width),h=parseFloat(stage.style.height),bw=host.clientWidth,bh=host.clientHeight;if(!bw||!bh)return;
 // Fit the width; a page runs off the bottom like paper in a tray, a slide sits centred.
 const s=bw/w,y=Math.max(0,(bh-h*s)/2);stage.style.transform=`translate(0,${y}px) scale(${s})`}
function pumpThumbs(){while(thumbActive<2&&thumbQueue.length){const id=thumbQueue.shift(),d=doc(id);if(!d||thumbs.has(id)||thumbJobs.has(id))continue;thumbActive++;const job=buildThumb(d).then(t=>{thumbs.set(id,t);for(const host of $$(`[data-thumb="${CSS.escape(id)}"]`))placeThumb(host,t)}).catch(()=>{thumbs.set(id,null)}).finally(()=>{thumbActive--;thumbJobs.delete(id);pumpThumbs()});thumbJobs.set(id,job)}}
// A thumbnail drawn from text before the original was known is replaced once it is.
function redrawFallbackThumbs(){for(const [id,t] of thumbs){const d=doc(id);if(!d||(t&&t.kind!=='text')||thumbSource(d)==='text')continue;thumbs.delete(id);for(const host of $$(`[data-thumb="${CSS.escape(id)}"]`)){host.classList.remove('has-thumb');delete host.dataset.watched}}}
function paintThumbs(){
 if(!thumbObserver&&'IntersectionObserver' in window)thumbObserver=new IntersectionObserver(es=>{for(const e of es){if(!e.isIntersecting)continue;thumbObserver.unobserve(e.target);const id=e.target.dataset.thumb;if(!thumbs.has(id)&&!thumbQueue.includes(id)){thumbQueue.push(id);pumpThumbs()}}},{rootMargin:'200px'});
 if(!thumbResize&&'ResizeObserver' in window)thumbResize=new ResizeObserver(es=>es.forEach(e=>fitThumb(e.target)));
 for(const host of $$('[data-thumb]')){const id=host.dataset.thumb,d=doc(id),t=thumbs.get(id);
  if(t&&!host.classList.contains('has-thumb'))placeThumb(host,t);
  if(!host.dataset.watched){host.dataset.watched='1';thumbResize?.observe(host);if(!t&&d?.status==='Ready')thumbObserver?.observe(host)}
  else if(!t&&d?.status==='Ready'&&!thumbJobs.has(id)&&!thumbQueue.includes(id))thumbObserver?.observe(host)}
}

// ---- Folders: delete ------------------------------------------------------
function confirmDeleteFolder(id){
 const f=librarySpace().folders.find(x=>x.id===id);if(!f)return;const docs=docsIn(id),n=docs.length,org=ORG.active,selected=libraryUI().selection,canDeleteDocs=!org||docs.every(d=>orgDeleteLock(d.activity).allowed);
 modal(`Delete folder "${f.name}"?`,`<form id="folder-delete-form">${n&&canDeleteDocs?`<p class="modal-description">It holds ${n} ${n===1?'document':'documents'}. Choose what happens to ${n===1?'it':'them'}.</p><div class="lx-choices"><label class="lx-choice"><input type="radio" name="folder-docs" value="keep" checked><span><strong>Keep the ${n===1?'document':'documents'}</strong><small>${n===1?'It moves':'They move'} to All files. Conversations and highlights stay.</small></span></label><label class="lx-choice danger"><input type="radio" name="folder-docs" value="delete"><span><strong>Delete the ${n===1?'document':'documents'} too</strong><small>Permanently deletes ${n===1?'it':'them'}, with extracted text, highlights and conversations. This cannot be undone.</small></span></label></div>`:'<p class="modal-description">The folder is empty. Deleting it removes only the folder.</p>'}<p class="form-error" id="delete-error"></p><div class="inline-actions"><button type="button" class="button" id="delete-cancel">Cancel</button><button class="button primary destructive" id="delete-confirm">Delete folder</button></div></form>`);
 $('#delete-cancel').onclick=()=>$('#modal').close();
 $('#folder-delete-form').onsubmit=async e=>{e.preventDefault();if(e.target.dataset.busy)return;const withDocs=n&&canDeleteDocs&&e.target.elements['folder-docs'].value==='delete',spaceId=librarySpace().id,scope=libraryUI();
  if(withDocs){e.target.dataset.busy='1';const b=$('#delete-confirm');b.disabled=true;b.textContent='Deleting documents…';const failed=[];
   const workspace=org?ORG.id:undefined;for(const d of docs){try{await window.CitelyAPI.deleteDocument(d.id,workspace);if(!org)for(const w of catalog.orgs.flatMap(o=>o.spaces))w.docs=w.docs.filter(x=>x.id!==d.id);selected.delete(d.id)}catch(err){failed.push(d.name+': '+err.message)}}
   if(scope!==libraryUI())return;delete e.target.dataset.busy;b.disabled=false;b.textContent='Delete folder';
   if(failed.length){if(org)await orgLoadLibrary({loading:false});else try{await saveCatalog()}catch{}render();$('#delete-error').textContent='Some documents could not be deleted, so the folder was kept: '+failed.join('; ');return}}
  await catalogChange(e.target,{busyLabel:'Deleting…',target:id,
   apply:()=>{const w=spaceIn(catalog,spaceId);w.folders=w.folders.filter(x=>x.id!==id);w.docs.forEach(d=>{if(d.folder===id)d.folder=null});},
   landed:fresh=>!spaceIn(fresh,spaceId)?.folders.some(x=>x.id===id),
   done:()=>{if(libraryUI().folderId===id)libraryUI().folderId=null;$('#modal').close();render();toast(withDocs?'Folder and its documents deleted.':n?'Folder deleted. Its documents moved to All files.':'Folder deleted.')},
   server:(_,workspace)=>window.CitelyAPI.deleteFolder(id,workspace),
   showError:m=>{$('#delete-error').textContent=m}})}}

// ---- Export selected files ----------------------------------------------
async function exportSelected(){const w=space(),ids=new Set(personalLibraryUI.selection),docs=w.docs.filter(d=>ids.has(d.id));if(!docs.length)return;
 toast('Preparing your export…');try{const folders=w.folders.filter(f=>docs.some(d=>d.folder===f.id));const bundle=await bundleFor({...w,docs,folders});download('citely-selection.json',JSON.stringify(bundle,null,2),'application/json');toast(`Exported ${docs.length} ${docs.length===1?'document':'documents'}.`)}catch(e){fail(e)}}

// ---- Drag and drop onto the file panel ----------------------------------
const UPLOAD_TYPES=/\.(pdf|txt|md|csv|json|docx|pptx|xlsx|png|jpe?g|webp)$/i;
function bindDrop(){const panel=$('#file-panel');if(!panel||panel.dataset.dropBound)return;panel.dataset.dropBound='1';let depth=0;
 panel.addEventListener('dragenter',e=>{if(ORG.active&&orgUploadBlock())return;if(![...(e.dataTransfer?.types||[])].includes('Files'))return;e.preventDefault();depth++;panel.classList.add('dragging')});
 panel.addEventListener('dragover',e=>{if(![...(e.dataTransfer?.types||[])].includes('Files'))return;e.preventDefault();e.dataTransfer.dropEffect='copy'});
 panel.addEventListener('dragleave',()=>{depth=Math.max(0,depth-1);if(!depth)panel.classList.remove('dragging')});
 panel.addEventListener('drop',e=>{e.preventDefault();depth=0;panel.classList.remove('dragging');const files=[...(e.dataTransfer?.files||[])];if(!files.length)return;
  if(ORG.active&&orgUploadBlock()){toast(orgUploadBlock());return}
  if(window.CitelyAPI.demo){toast('In the demo, add sample files with Upload.');return}if(!ORG.active&&outOf('uploads')){notifyLimit('uploads');return}
  dropUpload(files)})}
function dropUpload(files,folderId){
 if(ORG.active&&orgUploadBlock()){toast(orgUploadBlock());return}
 if(window.CitelyAPI.demo){toast('In the demo, add sample files with Upload.');return}if(!ORG.active&&outOf('uploads')){notifyLimit('uploads');return}
 const ok=files.filter(f=>UPLOAD_TYPES.test(f.name)),skipped=files.length-ok.length;if(skipped)toast(`${skipped} ${skipped===1?'file is':'files are'} not a supported type and ${skipped===1?'was':'were'} skipped.`);if(ok.length)void (ORG.active?orgUpload(ok):addDocuments(ok,folderId))}
// The dragged rows glide toward their folder and fade (one short movement; none with reduced motion).
function glideRows(ids,folderId){
 const to=(folderId&&document.querySelector(`[data-drop-folder="${CSS.escape(folderId)}"], .lx-folders [data-folder="${CSS.escape(folderId)}"]`))||document.querySelector('#file-items, .lx-collection');
 if(!to||matchMedia('(prefers-reduced-motion: reduce)').matches)return Promise.resolve();
 const t=to.getBoundingClientRect(),runs=ids.map(id=>document.querySelector(`[data-file-id="${CSS.escape(id)}"]`)).filter(Boolean).map(el=>{const r=el.getBoundingClientRect();
  return el.animate([{transform:'none',opacity:1},{transform:`translate(${t.left+16-r.left}px,${t.top+8-r.top}px) scale(.35)`,opacity:0}],{duration:260,easing:'cubic-bezier(.23,1,.32,1)',fill:'forwards'}).finished.catch(()=>{})});
 return Promise.all(runs);
}
async function moveInto(ids,folderId){
 const w=librarySpace(),f=w.folders.find(x=>x.id===folderId);if(!f)return;
 ids=ids.filter(id=>w.docs.some(d=>d.id===id&&(d.folder??null)!==folderId));if(!ids.length){toast(`Already in ${f.name}.`);return}
 const spaceId=w.id,form=document.createElement('form');await glideRows(ids,folderId);
 await catalogChange(form,{busyLabel:'',target:ids.join(','),
  apply:()=>{librarySpace().docs.forEach(d=>{if(ids.includes(d.id))d.folder=folderId})},
  landed:fresh=>ids.every(id=>(spaceIn(fresh,spaceId)?.docs.find(d=>d.id===id)?.folder??null)===folderId),
  server:(_,workspace)=>window.CitelyAPI.moveDocuments(spaceId,folderId,ids,workspace),
  done:()=>{},showError:m=>toast(m)});
 if(ids.every(id=>(doc(id)?.folder??null)===folderId)){ids.forEach(id=>libraryUI().selection.delete(id));render();toast(`${ids.length} ${ids.length===1?'file':'files'} moved to ${f.name}.`)}else render();
}
let dragDocs=null;
const dropFolderAt=e=>e.target.closest?.('[data-drop-folder], .lx-folders [data-folder]');
document.addEventListener('dragstart',e=>{const row=e.target.closest?.('[data-drag-doc]');if(!row)return;const id=row.dataset.dragDoc,sel=libraryUI().selection;
 dragDocs=sel.has(id)?[...sel]:[id];e.dataTransfer.setData('application/x-citely-docs',JSON.stringify(dragDocs));e.dataTransfer.effectAllowed='move';document.body.classList.add('lx-dragging-docs')});
document.addEventListener('dragend',()=>{dragDocs=null;document.body.classList.remove('lx-dragging-docs');document.querySelectorAll('.drop-on').forEach(x=>x.classList.remove('drop-on'))});
document.addEventListener('dragover',e=>{const t=dropFolderAt(e);if(!t||ORG.active)return;const types=[...(e.dataTransfer?.types||[])],files=types.includes('Files');if(!files&&!types.includes('application/x-citely-docs'))return;
 e.preventDefault();e.stopPropagation();e.dataTransfer.dropEffect=files?'copy':'move';document.querySelectorAll('.drop-on').forEach(x=>x!==t&&x.classList.remove('drop-on'));t.classList.add('drop-on')},true);
document.addEventListener('dragenter',e=>{if(dropFolderAt(e)&&!ORG.active){e.preventDefault();e.stopPropagation()}},true);
document.addEventListener('dragleave',e=>{const t=dropFolderAt(e);if(t&&!t.contains(e.relatedTarget))t.classList.remove('drop-on')},true);
document.addEventListener('drop',e=>{const t=dropFolderAt(e);if(!t||ORG.active)return;e.preventDefault();e.stopPropagation();t.classList.remove('drop-on');$('#file-panel')?.classList.remove('dragging');
 const folderId=t.dataset.dropFolder||t.dataset.folder,files=[...(e.dataTransfer?.files||[])];
 if(files.length){dropUpload(files,folderId);return}
 let ids=dragDocs;if(!ids){try{ids=JSON.parse(e.dataTransfer.getData('application/x-citely-docs')||'null')}catch{ids=null}}
 if(Array.isArray(ids)&&ids.length)void moveInto(ids.filter(x=>typeof x==='string'),folderId)},true);
// Overview: the workspace at a glance, built only from its own documents,
// folders, statuses and what this device opened recently.
function sizeText(b){return b>=1073741824?(b/1073741824).toFixed(1)+' GB':b>=1048576?(b/1048576).toFixed(1)+' MB':Math.max(b>0?1:0,Math.round(b/1024))+' KB'}
const workspacePassages=new Map();
function refreshWorkspacePassages(){const id=currentSpace,w=space(),key=id+':'+[...w.docs,...w.folders].map(d=>d.id).join(',');if(workspacePassages.has(key))return;workspacePassages.set(key,null);Promise.all([...w.docs,...w.folders].map(d=>window.CitelyAPI.annotations(id+':'+d.id))).then(lists=>{workspacePassages.set(key,new Set(lists.flat().map(a=>a.id)).size);if(!deskId&&currentSpace===id)render()}).catch(()=>{workspacePassages.set(key,null)})}
function meterRows(){const org=ORG.active,q=org?ORG.allow?.organization?.questions:allow.data?.questions;if(!q)return [];
 const n=ORG.allow?.organization?.members,who=org?'Organization':'My';
 // note is HTML (the reset time counts down in place). An organization's five hours are each member's own: no one reset time.
 return [[`${who} 5-hour limit`,q.five_hour||q.day,org&&n?`Shared by ${n} active members`:'',org?'Each member’s 5 hours start at their first question':'Your 5 hours start with your next question'],[`${who} weekly limit`,q.week,'','']].filter(r=>r[1]).map(([title,m,note,idle])=>{const when=resetPhrase(m.resets_at)?resetHTML(m.resets_at):'';return {title,pct:meterPct(m.used_percent),note:[esc(note),when?'Resets '+when:esc(idle)].filter(Boolean).join(' · ')}})}
function metersHTML2(){const rows=meterRows();if(!rows.length)return '';return `<div class="meters two lx-meters" data-key="meters">${rows.map((r,i)=>`<div class="meter" style="--i:${i}"><div class="meter-head"><span>${esc(r.title)}</span><strong>${pctText(r.pct)}</strong></div>${r.pct==null?'':`<div class="bar" role="meter" aria-label="${esc(r.title)}" aria-valuenow="${r.pct}" aria-valuemin="0" aria-valuemax="100"><i style="--p:${r.pct/100}"></i></div>`}<small>${r.note}</small></div>`).join('')}</div>`}
function overviewHTML(){const w=librarySpace(),recent=recentDocs()[0]||w.docs.find(d=>d.status==='Ready'),key=currentSpace+':'+[...w.docs,...w.folders].map(d=>d.id).join(',');if(!ORG.active)refreshWorkspacePassages();
 const legacy=!ORG.active&&allow.phase==='legacy';
 return `<div class="ovw lx-ov" data-key="ov"><div class="ov original-dashboard-top"><button class="cont original-continue-card" ${recent?`data-open="${esc(recent.id)}"`:ORG.active&&orgUploadBlock()?'disabled aria-describedby="org-upload-why"':'data-upload'}><span class="pill original-badge">${recent?'Continue your thinking':'Start with a source'}</span><h3>${recent?esc(recent.name):'A place for your next question.'}</h3><p class="muted">${recent?(ORG.active?'Open file':'Open research conversation'):'Upload a source to begin'}</p><span class="go">${RD.ico('arrow')}</span></button><section class="stats original-stats"><span class="eyebrow">${ORG.active?'THIS ORGANIZATION':'YOUR WORKSPACE'}</span><div><strong>${w.docs.length}</strong><small>sources collected</small></div>${ORG.active?'':`<div><strong>${workspacePassages.get(key)??'—'}</strong><small>passages kept</small></div>`}</section></div>${legacy?`<div class="rd-legacy">${allowancePanelHTML()}</div>`:metersHTML2()}${filesHTML(true)}</div>`}
function workKey(){return 'chat:'+currentSpace+':'+desk.id}
// ---- Conversation desk ----------------------------------------------------
// Three flat columns divided by 1px rules: chat | document | notes, under one
// top bar, with a narrow icon rail. Chat and notes collapse (top-bar buttons,
// the headers' own buttons, Ctrl/Cmd + [ and ]); on narrow screens they become
// drawers. Menus hold the rarely used actions. Everything the old desk could
// do is still here, behind the same ids and handlers.
const dxStore=k=>{try{return localStorage.getItem('citely-dx-'+k)==='1'}catch{return false}};
let dxCollapsed={left:dxStore('left'),right:dxStore('right')},dxDrawer=null,dxTab='notes',dxPop=null,dxNote=null,dxComposing=false;
// Material Symbols Outlined (weight 300, Apache-2.0) as inline paths: the desk
// matches its design without an icon font, which the page's CSP does not allow.
const msPaths={"tune":"M440-120v-240h80v80h320v80H520v80h-80Zm-320-80v-80h240v80H120Zm160-160v-80H120v-80h160v-80h80v240h-80Zm160-80v-80h400v80H440Zm160-160v-240h80v80h160v80H680v80h-80Zm-480-80v-80h400v80H120Z","add":"M457.31-457.31H220v-45.38h237.31V-740h45.38v237.31H740v45.38H502.69V-220h-45.38v-237.31Z","arrow_back":"M266.31-457.31 512-212l-32 32-300-300 300-300 32 32-245.69 245.31H780v45.38H266.31Z","arrow_upward":"M457.31-180v-513.69L212-448.39 180-480l300-300 300 300-32 31.61-245.31-245.3V-180h-45.38Z","article":"M287.77-289.39h256.54v-45.38H287.77v45.38Zm0-167.92h384.46v-45.38H287.77v45.38Zm0-167.92h384.46v-45.38H287.77v45.38ZM197.69-140q-23.53 0-40.61-17.08T140-197.69v-564.62q0-23.53 17.08-40.61T197.69-820h564.62q23.53 0 40.61 17.08T820-762.31v564.62q0 23.53-17.08 40.61T762.31-140H197.69Zm0-45.39h564.62q4.61 0 8.46-3.84 3.84-3.85 3.84-8.46v-564.62q0-4.61-3.84-8.46-3.85-3.84-8.46-3.84H197.69q-4.61 0-8.46 3.84-3.84 3.85-3.84 8.46v564.62q0 4.61 3.84 8.46 3.85 3.84 8.46 3.84Zm-12.3-589.22v589.22-589.22Z","bookmark_add":"M220-150v-616.15q0-23.23 17.08-40.46t40.61-17.23h264.23v45.38H277.69q-4.61 0-8.46 3.85-3.84 3.84-3.84 8.46v546.69L480-310.54l214.61 91.08v-319H740V-150L480-261.54 220-150Zm45.39-628.46h276.53-276.53Zm429.22 174.61v-87.3h-87.3v-45.39h87.3v-87.3H740v87.3h87.31v45.39H740v87.3h-45.39Z","check_circle":"M421-311.46 690.54-581l-34.85-34.23L421-380.15 302.54-498.61l-33.85 34.23L421-311.46ZM480.07-100q-78.22 0-147.4-29.92t-120.99-81.71q-51.81-51.79-81.75-120.94Q100-401.71 100-479.93q0-78.84 29.92-148.21t81.71-120.68q51.79-51.31 120.94-81.25Q401.71-860 479.93-860q78.84 0 148.21 29.92t120.68 81.21q51.31 51.29 81.25 120.63Q860-558.9 860-480.07q0 78.22-29.92 147.4t-81.21 120.99q-51.29 51.81-120.63 81.75Q558.9-100 480.07-100Zm-.07-45.39q139.69 0 237.15-97.76 97.46-97.77 97.46-236.85 0-139.69-97.46-237.15-97.46-97.46-237.15-97.46-139.08 0-236.85 97.46-97.76 97.46-97.76 237.15 0 139.08 97.76 236.85 97.77 97.76 236.85 97.76ZM480-480Z","chevron_left":"M560.62-253.85 333.85-480.62l226.77-227.15 32.61 32.62-194.15 194.53 194.15 194.16-32.61 32.61Z","chevron_right":"M536.92-480.62 342.77-675.15l32.61-32.62 226.77 227.15-226.77 226.77-32.61-32.61 194.15-194.16Z","close":"m250.92-218.92-32-32L448-480 218.92-709.08l32-32L480-512l229.08-229.08 32 32L512-480l229.08 229.08-32 32L480-448 250.92-218.92Z","close_fullscreen":"M131.62-100 100-131.62l303-303H180V-480h300v300h-45.38v-223l-303 303ZM480-480v-300h45.38v223l303-303L860-828.38l-303 303h223V-480H480Z","computer":"M55.39-150.77v-45.39h849.22v45.39H55.39Zm102.3-100q-23.53 0-40.61-17.08T100-308.46v-444.61q0-23.53 17.08-40.62 17.08-17.08 40.61-17.08h644.62q23.53 0 40.61 17.08Q860-776.6 860-753.07v444.61q0 23.53-17.08 40.61t-40.61 17.08H157.69Zm0-45.38h644.62q4.61 0 8.46-3.85 3.84-3.85 3.84-8.46v-444.61q0-4.62-3.84-8.47-3.85-3.84-8.46-3.84H157.69q-4.61 0-8.46 3.84-3.84 3.85-3.84 8.47v444.61q0 4.61 3.84 8.46 3.85 3.85 8.46 3.85Zm-12.3 0v-469.23 469.23Z","content_copy":"M318.46-230.77q-23.53 0-40.61-17.08t-17.08-40.61v-513.85q0-23.53 17.08-40.61T318.46-860h393.85q23.52 0 40.61 17.08Q770-825.84 770-802.31v513.85q0 23.53-17.08 40.61-17.09 17.08-40.61 17.08H318.46Zm0-45.39h393.85q4.61 0 8.46-3.84 3.84-3.85 3.84-8.46v-513.85q0-4.61-3.84-8.46-3.85-3.84-8.46-3.84H318.46q-4.61 0-8.46 3.84-3.85 3.85-3.85 8.46v513.85q0 4.61 3.85 8.46 3.85 3.84 8.46 3.84ZM207.69-120q-23.52 0-40.61-17.08Q150-154.17 150-177.7v-559.22h45.39v559.22q0 4.62 3.84 8.47 3.85 3.84 8.46 3.84h439.23V-120H207.69Zm98.46-156.16v-538.45 538.45Z","crop_landscape":"M157.69-180q-23.53 0-40.61-17.08T100-237.69v-484.62q0-23.53 17.08-40.61T157.69-780h644.62q23.53 0 40.61 17.08T860-722.31v484.62q0 23.53-17.08 40.61T802.31-180H157.69Zm0-45.39h644.62q4.61 0 8.46-3.84 3.84-3.85 3.84-8.46v-484.62q0-4.61-3.84-8.46-3.85-3.84-8.46-3.84H157.69q-4.61 0-8.46 3.84-3.84 3.85-3.84 8.46v484.62q0 4.61 3.84 8.46 3.85 3.84 8.46 3.84Zm-12.3 0v-509.22 509.22Z","crop_portrait":"M722.31-100H237.69q-23.53 0-40.61-17.08T180-157.69v-644.62q0-23.53 17.08-40.61T237.69-860h484.62q23.53 0 40.61 17.08T780-802.31v644.62q0 23.53-17.08 40.61T722.31-100Zm-484.62-45.39h484.62q5.38 0 8.84-3.46t3.46-8.84v-644.62q0-5.38-3.46-8.84t-8.84-3.46H237.69q-5.38 0-8.84 3.46t-3.46 8.84v644.62q0 5.38 3.46 8.84t8.84 3.46Zm-12.3 0v-669.22 669.22Z","dark_mode":"M481.15-140q-141.66 0-240.83-99.17-99.16-99.16-99.16-240.83 0-135.77 92.11-232.88 92.11-97.12 225.57-105.2 4.16 0 9.12.31 4.96.31 13.96.49-27.15 30.9-41.96 71.74-14.81 40.85-14.81 85.54 0 98.33 68.84 167.17Q562.82-424 661.15-424q44.31 0 85.35-13.69 41.04-13.69 71.5-38.61.23 7.38.54 11.23.3 3.84.3 7.38-7.69 133.46-104.8 225.57Q616.92-140 481.15-140Zm0-45.39q103.23 0 181.35-62.49 78.11-62.5 101.19-149.66-23.46 9.46-49.82 14.19-26.36 4.74-52.72 4.74-116.92 0-199.15-82.23T379.77-660q0-23.23 4.42-48.62 4.42-25.38 15.5-56.15-92.61 28.16-152.88 107.47-60.27 79.31-60.27 177.3 0 122.77 85.92 208.69t208.69 85.92Zm-5.53-289.69Z","data_object":"M578.08-180v-45.39h98.84q24.08 0 40.89-16.29 16.8-16.3 16.8-40.24v-96.93q0-34.69 21.54-61.77 21.54-27.07 55-36.53v-5.7q-33.46-8.84-55-36.23-21.54-27.38-21.54-62.07v-96.93q0-23.94-16.67-40.24-16.68-16.29-41.02-16.29h-98.84V-780h98.84q43.31 0 73.19 29.79Q780-720.42 780-678.08v96.93q0 24.33 17.06 40.82 17.06 16.49 41.79 16.49H860v87.68h-21.15q-24.73 0-41.79 16.49T780-378.85v96.93q0 42.34-29.99 72.13Q720.03-180 676.92-180h-98.84Zm-295 0q-42.89 0-72.99-29.79Q180-239.58 180-281.92v-96.93q0-24.33-17.06-40.82-17.06-16.49-41.79-16.49H100v-87.68h21.15q24.73 0 41.79-16.49T180-581.15v-96.93q0-42.34 30.18-72.13Q240.35-780 283.08-780h99.23v45.39h-99.23q-24.08 0-40.89 16.29-16.8 16.3-16.8 40.24v96.93q0 34.69-21.54 62.07-21.54 27.39-55 36.23v5.7q33.46 9.41 55 36.51 21.54 27.1 21.54 61.79v96.93q0 23.94 16.68 40.24 16.68 16.29 41.01 16.29h99.23V-180h-99.23Z","delete":"M278.31-140q-23.6 0-40.65-17.05-17.04-17.05-17.04-40.64v-544.23H180v-45.39h171.08v-28.07h257.84v28.07H780v45.39h-40.62v544.23q0 23.53-17.08 40.61T681.69-140H278.31ZM694-741.92H266v544.23q0 5.38 3.65 8.84 3.66 3.46 8.66 3.46h403.38q4.62 0 8.46-3.84 3.85-3.85 3.85-8.46v-544.23ZM381.23-269.85h45.39v-388.61h-45.39v388.61Zm152.15 0h45.39v-388.61h-45.39v388.61ZM266-741.92v556.53-556.53Z","delete_sweep":"M597.69-242.69v-45.39h129.23v45.39H597.69Zm0-354.93V-643h260v45.38h-260Zm0 177.47v-45.39h216.54v45.39H597.69ZM146.16-665.77h-43.85v-45.27h161.92v-36.65h112.69v36.54h161.92v45.38H495v388.08q0 23.53-17.08 40.61T437.31-220H203.85q-23.53 0-40.61-17.08t-17.08-40.61v-388.08Zm45.38 0v388.08q0 4.61 3.65 8.46 3.66 3.84 8.66 3.84h233.46q4.61 0 8.46-3.84 3.85-3.85 3.85-8.46v-388.08H191.54Zm0 0v400.38-400.38Z","description":"M329.39-257.31h301.22v-45.38H329.39v45.38Zm0-167.31h301.22V-470H329.39v45.38ZM237.69-100q-23.53 0-40.61-17.08T180-157.69v-644.62q0-23.53 17.08-40.61T237.69-860h347.54L780-665.23v507.54q0 23.53-17.08 40.61T722.31-100H237.69Zm324.85-544.77v-169.84H237.69q-4.61 0-8.46 3.84-3.84 3.85-3.84 8.46v644.62q0 4.61 3.84 8.46 3.85 3.84 8.46 3.84h484.62q4.61 0 8.46-3.84 3.84-3.85 3.84-8.46v-487.08H562.54ZM225.39-814.61v169.84-169.84 669.22-669.22Z","download":"M480-323.39 314.31-489.08l32.61-32.23 110.39 110V-780h45.38v368.69l110.39-110 32.61 32.23L480-323.39ZM237.69-180q-23.53 0-40.61-17.08T180-237.69V-363h45.39v125.31q0 4.61 3.84 8.46 3.85 3.84 8.46 3.84h484.62q4.61 0 8.46-3.84 3.84-3.85 3.84-8.46V-363H780v125.31q0 23.53-17.08 40.61T722.31-180H237.69Z","expand_more":"M480-357.85 253.85-584l32.61-32.61L480-423.08l193.54-193.53L706.15-584 480-357.85Z","fit_screen":"M814.61-607.31v-115q0-4.61-3.84-8.46-3.85-3.84-8.46-3.84h-115V-780h115q23.53 0 40.61 17.08T860-722.31v115h-45.39Zm-714.61 0v-115q0-23.53 17.08-40.61T157.69-780h115v45.39h-115q-4.61 0-8.46 3.84-3.84 3.85-3.84 8.46v115H100ZM687.31-180v-45.39h115q4.61 0 8.46-3.84 3.84-3.85 3.84-8.46v-115H860v115q0 23.53-17.08 40.61T802.31-180h-115Zm-529.62 0q-23.53 0-40.61-17.08T100-237.69v-115h45.39v115q0 4.61 3.84 8.46 3.85 3.84 8.46 3.84h115V-180h-115Zm70-127.69v-344.62h504.62v344.62H227.69Zm45.39-45.39h413.84v-253.84H273.08v253.84Zm0 0v-253.84 253.84Z","folder":"M157.69-180q-23.53 0-40.61-17.35Q100-214.69 100-237.69v-484.62q0-23 17.08-40.34Q134.16-780 157.69-780h249.46l65.39 65.39h329.77q23 0 40.34 17.34Q860-679.92 860-656.92v419.23q0 23-17.35 40.34Q825.31-180 802.31-180H157.69Zm0-45.39h644.62q5.38 0 8.84-3.46t3.46-8.84v-419.23q0-5.39-3.46-8.85t-8.84-3.46H454.08l-65.39-65.38h-231q-5.38 0-8.84 3.46t-3.46 8.84v484.62q0 5.38 3.46 8.84t8.84 3.46Zm-12.3 0v-509.22 509.22Z","folder_open":"M155.39-180q-21.85 0-38.62-16.77Q100-213.54 100-235.39v-486.92q0-21.84 17.92-39.77Q135.85-780 157.69-780h249.46l65.39 65.39h329.77q19.53 0 35.34 13.69 15.81 13.69 18.89 31.69H453.08l-65.39-65.38h-230q-5.38 0-8.84 3.46t-3.46 8.84v484.62q0 4.23 2.11 6.92 2.12 2.69 5.58 4.62l97.77-370h676.46l-99.7 374.38q-5.61 21.31-20.26 31.54Q792.69-180 770.38-180H155.39Zm45.3-45.39h581.23l84-325.38H284.69l-84 325.38Zm0 0 84-325.38-84 325.38Zm-55.3-443.84v-65.38 65.38Z","format_quote":"m260.31-253.85 95.54-165.07q-7.31 2.53-16.39 3.8-9.07 1.27-17.15 1.27-61 0-103.58-42.93-42.57-42.93-42.57-103.22 0-61 42.57-103.58 42.58-42.57 103.58-42.57 60.29 0 103.22 42.57 42.93 42.58 42.93 103.45 0 19.98-5.11 38.55-5.12 18.58-14.97 35.43l-133.77 232.3h-54.3Zm355.38 0 95.54-165.07q-7.31 2.53-16.38 3.8-9.08 1.27-17.16 1.27-61 0-103.57-42.93-42.58-42.93-42.58-103.22 0-61.38 42.58-103.77 42.57-42.38 103.57-42.38 60.29 0 103.22 42.57 42.93 42.58 42.93 103.45 0 19.98-5.11 38.55-5.12 18.58-14.96 35.43L670-253.85h-54.31ZM322.03-471.54q36.74 0 62.74-25.72t26-62.46q0-36.74-25.72-62.74t-62.46-26q-36.74 0-62.74 25.72t-26 62.46q0 36.74 25.72 62.74 25.71 26 62.46 26Zm355.38 0q36.74 0 62.74-25.72t26-62.46q0-36.74-25.72-62.74-25.71-26-62.46-26-36.74 0-62.74 25.72t-26 62.46q0 36.74 25.72 62.74t62.46 26Zm.28-88.46Zm-355.38 0Z","forum":"M852.31-134.47 711.38-275.39H305.39q-23.17 0-39.66-16.49-16.5-16.5-16.5-39.66v-53.85h435.39q23.5 0 40.59-17.09 17.1-17.1 17.1-40.6V-720h53.84q23.17 0 39.66 16.5 16.5 16.49 16.5 39.65v529.38ZM153.08-419.23 230-496.15h389.23q5.39 0 8.85-3.47 3.46-3.46 3.46-8.84v-293.85q0-5.38-3.46-8.84t-8.85-3.46H165.39q-5.39 0-8.85 3.46t-3.46 8.84v383.08Zm-45.39 110v-493.08q0-23.5 17.1-40.59 17.1-17.1 40.6-17.1h453.84q23.5 0 40.6 17.1 17.09 17.09 17.09 40.59v293.85q0 23.5-17.09 40.59-17.1 17.1-40.6 17.1h-370L107.69-309.23Zm45.39-199.23v-306.15 306.15Z","forward_10":"M368.46-318.85v-203.53h-53.23v-39.39h93.62v242.92h-40.39Zm140.46 0q-17.93 0-30.39-12.45-12.45-12.46-12.45-30.39v-157.23q0-17.93 12.45-30.39 12.46-12.46 30.39-12.46h77.62q17.93 0 30.39 12.46 12.45 12.46 12.45 30.39v157.23q0 17.93-12.45 30.39-12.46 12.45-30.39 12.45h-77.62Zm2.16-40.38h73.3q2.31 0 3.47-1.15 1.15-1.16 1.15-3.47v-153.92q0-2.31-1.15-3.46-1.16-1.15-3.47-1.15h-73.3q-2.31 0-3.47 1.15-1.15 1.15-1.15 3.46v153.92q0 2.31 1.15 3.47 1.16 1.15 3.47 1.15ZM480-100q-70.77 0-132.61-26.46-61.85-26.46-108.16-72.77-46.31-46.31-72.77-108.16Q140-369.23 140-440q0-70.77 26.46-132.61 26.46-61.85 72.77-108.16 46.31-46.31 108.16-72.77Q409.23-780 480-780h21.77l-76.08-76.08 31-30.99 128.15 127.76-127.38 127.77-31-30.61 72.08-72.46H480q-123.11 0-208.86 85.74-85.75 85.74-85.75 208.83 0 123.09 85.74 208.87t208.83 85.78q123.09 0 208.87-85.75T774.61-440H820q0 70.77-26.46 132.61-26.46 61.85-72.77 108.16-46.31 46.31-108.16 72.77Q550.77-100 480-100Z","graphic_eq":"M298.85-257.69v-444.62h45.38v444.62h-45.38ZM457.31-100v-760h45.38v760h-45.38ZM140-413.85v-132.3h45.39v132.3H140Zm476.15 156.16v-444.62h45.39v444.62h-45.39Zm158.46-156.16v-132.3H820v132.3h-45.39Z","group_add":"M484.77-497.15q23.31-27.77 33.5-58.7 10.19-30.92 10.19-69.96 0-39.04-10.19-69.77-10.19-30.73-33.5-58.5 64.46-12.38 112.15 23.58 47.69 35.96 47.69 104.89 0 68.92-47.69 104.69-47.69 35.76-112.15 23.77Zm207.15 309.46v-74.77q0-44.01-20.61-81.7-20.62-37.69-72.69-62.68 135.3 18.15 188.42 53.99 53.11 35.85 53.11 90.39v74.77H691.92Zm94.23-269v-94.62h-94.61v-45.38h94.61v-94.62h45.39v94.62h94.61v45.38h-94.61v94.62h-45.39Zm-455.96-36.23q-57.94 0-95.22-37.47-37.28-37.48-37.28-95.42 0-57.94 37.28-95.22t95.22-37.28q57.95 0 95.42 37.28t37.47 95.22q0 57.94-37.47 95.42-37.47 37.47-95.42 37.47ZM33.85-187.69v-75.93q0-30 16.58-55.03Q67-343.69 95.31-356.54q66.61-29.31 121.58-42.92 54.96-13.62 113.3-13.62 58.35 0 112.81 13.62 54.46 13.61 121.46 42.92 27.92 12.85 45 37.89 17.08 25.03 17.08 55.03v75.93H33.85Zm296.54-350.62q37.46 0 62.38-24.92t24.92-62.38q0-37.47-24.92-62.39t-62.58-24.92q-37.65 0-62.38 24.92-24.73 24.92-24.73 62.39 0 37.46 24.71 62.38t62.6 24.92ZM79.23-233.08h501.92v-30.54q0-15.55-8.76-29.58-8.77-14.03-26.93-22.8-62.46-29.31-111.11-40.5-48.65-11.19-104.16-11.19T226.34-356.5Q178-345.31 114.31-316q-16.92 8.15-26 22.46-9.08 14.31-9.08 29.92v30.54Zm251.16-392.53Zm0 392.53Z","groups":"M20-248.46v-41.46q0-36.65 39.77-60.29t103.68-23.64q10.25 0 21.09.7 10.85.69 21.85 2.34-6.85 16.2-10.47 32.47-3.61 16.28-3.61 33.34v56.54H20Zm240 0v-55q0-28.09 15.77-51.35 15.77-23.27 45.46-40.57 29.69-17.31 70.16-25.96 40.46-8.66 88.46-8.66 48.92 0 89.38 8.66 40.46 8.65 70.15 25.96 29.7 17.3 45.16 40.57Q700-331.55 700-303.46v55H260Zm507.69 0v-56.42q0-17.97-3.11-34.24-3.12-16.26-10.35-31.61 11.77-1.73 22.36-2.42 10.6-.7 20.72-.7 64.03 0 103.36 23.2Q940-327.46 940-289.92v41.46H767.69ZM305-293.85h350v-8.69q1.15-36.61-47.23-59.34-48.39-22.73-127.77-22.73-79 0-127.58 22.73-48.57 22.73-47.42 59.96v8.07ZM162.54-405.38q-25 0-42.81-17.95-17.81-17.94-17.81-43.21 0-25.15 17.95-42.96 17.94-17.81 43.21-17.81 25.15 0 43.15 17.81t18 43.51q0 24.61-17.79 42.61t-43.9 18Zm634.33 0q-24.72 0-42.72-18.07-18-18.06-18-42.97 0-25.27 18.07-43.08 18.06-17.81 43.16-17.81 25.46 0 43.27 17.81 17.81 17.81 17.81 43.4 0 24.96-17.76 42.84-17.76 17.88-43.83 17.88ZM480.14-460q-43.22 0-73.6-30.29-30.38-30.28-30.38-73.55 0-44.14 30.28-73.99 30.29-29.86 73.56-29.86 44.13 0 73.99 29.82 29.85 29.81 29.85 73.89 0 43.21-29.81 73.6Q524.21-460 480.14-460Zm.4-45.38q24.69 0 41.31-16.97 16.61-16.96 16.61-42.04 0-24.68-16.72-41.3-16.71-16.61-41.39-16.61-24.58 0-41.7 16.71-17.11 16.72-17.11 41.4 0 24.58 16.96 41.69 16.97 17.12 42.04 17.12ZM480-293.85Zm0-269.99Z","handyman":"M753.56-100.39q-5.95 0-10.75-2-4.81-2-9.43-6.61l-229.3-229.31q-4.62-4.61-6.81-9.38-2.19-4.77-2.19-10.62 0-5.84 2.19-10.65 2.19-4.81 6.81-9.43l75.77-75.76q4.61-4.62 9.45-6.81 4.85-2.19 10.78-2.19 5.79 0 10.51 2.19t9.72 6.81l229.3 229.3q4.62 4.62 6.62 9.48t2 10.81q0 5.94-2 10.75t-6.62 9.42L773.85-109q-4.62 4.61-9.48 6.61t-10.81 2Zm.05-51.61 52.62-52.62-206.54-206.54-52.61 52.62L753.61-152Zm-548.28 51.61q-5.94 0-11.06-2t-9.73-6.61l-75.15-74.77q-4.62-4.62-6.62-9.81-2-5.18-2-11.11t2-10.93q2-5 6.52-9.52l218.56-218.55h84.23L447.39-479 272.77-653.62h-57L101.92-767.46l89-89 113.85 113.85v57L479.38-511l128.47-128.46L532-715.31l50.61-50.61H480.77l-14.92-14.54 117.61-117.62L598-883.54v102.23l50.61-50.61 170.16 169.38q14.22 14.01 21.95 32.47 7.74 18.46 7.74 39.11 0 15.96-4.96 31.58-4.96 15.61-13.89 28.69l-83.46-83.46-56.38 56.38-49.69-49.69-196.39 196.38v84.39L225.52-108.91q-4.52 4.52-9.38 6.52-4.86 2-10.81 2Zm.06-51.99 205.38-205.39v-52.62h-52.62L152.77-205l52.62 52.62Zm0 0L152.77-205l26.55 26.07 26.07 26.55Zm548.22.38 52.62-52.62L753.61-152Z","help":"M484.02-260.46q13.29 0 22.56-9.49 9.27-9.48 9.27-22.76 0-12.91-9.3-22.37-9.29-9.46-22.57-9.46-13.29 0-22.75 9.48-9.46 9.49-9.46 22.39 0 13.28 9.48 22.75 9.49 9.46 22.77 9.46ZM456.31-398h45.54q.38-24.46 7.65-44.04 7.27-19.58 37.04-44.88 29.84-26.39 42.46-49.85 12.61-23.46 12.61-51.66 0-49.42-32.34-79.88-32.35-30.46-83.65-30.46-44.39 0-78.62 22.77-34.23 22.77-50.46 59.62l41.84 16.15q11.39-26.85 32.43-41.77 21.04-14.92 51.81-14.92 36.69 0 57.3 20.04 20.62 20.03 20.62 49.42 0 21.61-12.23 40.15T513-508.92q-29.23 26-42.96 51.3-13.73 25.31-13.73 59.62Zm23.76 298q-78.22 0-147.4-29.92t-120.99-81.71q-51.81-51.79-81.75-120.94Q100-401.71 100-479.93q0-78.84 29.92-148.21t81.71-120.68q51.79-51.31 120.94-81.25Q401.71-860 479.93-860q78.84 0 148.21 29.92t120.68 81.21q51.31 51.29 81.25 120.63Q860-558.9 860-480.07q0 78.22-29.92 147.4t-81.21 120.99q-51.29 51.81-120.63 81.75Q558.9-100 480.07-100Zm-.07-45.39q139.69 0 237.15-97.76 97.46-97.77 97.46-236.85 0-139.69-97.46-237.15-97.46-97.46-237.15-97.46-139.08 0-236.85 97.46-97.76 97.46-97.76 237.15 0 139.08 97.76 236.85 97.77 97.76 236.85 97.76ZM480-480Z","history":"M477-140q-137.85 0-235.5-95.69T140-469.85h45.39Q190-351 273.69-268.19q83.7 82.8 203.31 82.8 124.31 0 210.58-87.07 86.27-87.08 86.27-211.39 0-122.07-86.89-206.42-86.88-84.34-209.96-84.34-64.54 0-121.73 28.3-57.19 28.31-100.42 75.85h100.77v45.38H175.46V-805h45.39v103.69q49.31-55.23 115.8-86.96Q403.15-820 477-820q70.77 0 132.92 26.46 62.16 26.46 108.77 72.46 46.62 46 73.58 107.54 26.96 61.54 26.96 131.92 0 70.77-26.96 133.12-26.96 62.35-73.58 108.46-46.61 46.12-108.77 73.08Q547.77-140 477-140Zm131.85-182.77L458.31-471.69v-210.54h45.38v191.69l137.77 135.16-32.61 32.61Z","home":"M225.39-185.39h155.76v-244.99h197.7v244.99h155.76v-381.92L480-759.23 225.39-567.44v382.05ZM180-140v-450l300-225.77L780-590v450H533.46v-245H426.54v245H180Zm300-332.62Z","ink_highlighter":"M551.31-411.23 439.38-523.15 225.46-309.62q-3.46 3.47-3.46 8.47t3.46 8.46l95 95q3.46 3.84 8.46 3.84 5 0 8.47-3.84l213.92-213.54ZM472-555.77l111.92 111.92 208.39-208.38q3.46-3.46 3.46-8.85 0-5.38-3.46-8.84l-94.23-94.23q-3.46-3.46-8.85-3.46-5.38 0-8.85 3.46L472-555.77Zm-48.61-16 176.53 176.54L376.69-172q-17.84 17.84-47.88 17.84-30.04 0-48.27-17.84l-11.39-11.77-48.38 48.38H98.08l109.23-109.23-5.54-5.92q-20.46-20.08-20.15-50.11.3-30.04 20.77-50.5l221-220.62Zm0 0 226.99-227q16.62-16.61 41.08-16.61 24.46 0 41.08 16.61L825.31-706q16.61 16.62 16.3 43-.3 26.38-16.92 43L599.92-395.23 423.39-571.77Z","ios_share":"M237.69-60q-23.53 0-40.61-17.08T180-117.69v-465.92q0-23.53 17.08-40.61 17.08-17.09 40.61-17.09h138.23v45.39H237.69q-4.61 0-8.46 3.84-3.84 3.85-3.84 8.47v465.92q0 4.61 3.84 8.46 3.85 3.84 8.46 3.84h484.62q4.61 0 8.46-3.84 3.84-3.85 3.84-8.46v-465.92q0-4.62-3.84-8.47-3.85-3.84-8.46-3.84H582.85v-45.39h139.46q23.53 0 40.61 17.09Q780-607.14 780-583.61v465.92q0 23.53-17.08 40.61T722.31-60H237.69Zm219-289.69v-448.54l-91.46 91.46-33-32.61 147.15-146.77 146.77 146.77-32.61 32.61-91.46-91.46v448.54h-45.39Z","left_panel_close":"M644.15-354v-252L517.77-480l126.38 126ZM197.69-140q-23.59 0-40.64-17.05T140-197.69v-564.62q0-23.59 17.05-40.64T197.69-820h564.62q23.59 0 40.64 17.05T820-762.31v564.62q0 23.59-17.05 40.64T762.31-140H197.69Zm127.39-45.39v-589.22H197.69q-4.61 0-8.46 3.84-3.84 3.85-3.84 8.46v564.62q0 4.61 3.84 8.46 3.85 3.84 8.46 3.84h127.39Zm45.38 0h391.85q4.61 0 8.46-3.84 3.84-3.85 3.84-8.46v-564.62q0-4.61-3.84-8.46-3.85-3.84-8.46-3.84H370.46v589.22Zm-45.38 0H185.39h139.69Z","left_panel_open":"M517.77-606v252l126.38-126-126.38-126ZM197.69-140q-23.59 0-40.64-17.05T140-197.69v-564.62q0-23.59 17.05-40.64T197.69-820h564.62q23.59 0 40.64 17.05T820-762.31v564.62q0 23.59-17.05 40.64T762.31-140H197.69Zm127.39-45.39v-589.22H197.69q-4.61 0-8.46 3.84-3.84 3.85-3.84 8.46v564.62q0 4.61 3.84 8.46 3.85 3.84 8.46 3.84h127.39Zm45.38 0h391.85q4.61 0 8.46-3.84 3.84-3.85 3.84-8.46v-564.62q0-4.61-3.84-8.46-3.85-3.84-8.46-3.84H370.46v589.22Zm-45.38 0H185.39h139.69Z","light_mode":"M480-345.39q55.69 0 95.15-39.46 39.46-39.46 39.46-95.15 0-55.69-39.46-95.15-39.46-39.46-95.15-39.46-55.69 0-95.15 39.46-39.46 39.46-39.46 95.15 0 55.69 39.46 95.15 39.46 39.46 95.15 39.46Zm0 45.39q-74.92 0-127.46-52.54Q300-405.08 300-480q0-74.92 52.54-127.46Q405.08-660 480-660q74.92 0 127.46 52.54Q660-554.92 660-480q0 74.92-52.54 127.46Q554.92-300 480-300ZM200-457.31H50v-45.38h150v45.38Zm710 0H760v-45.38h150v45.38ZM457.31-760v-150h45.38v150h-45.38Zm0 710v-150h45.38v150h-45.38ZM267.39-662.62l-93.08-90.46 32.23-33.61L296.77-694l-29.38 31.38Zm486.69 488.7-91.46-92.7L693.61-298l92.08 91.08-31.61 33ZM662-693.61l91.08-92.08 33.61 31.61-92.08 91.46L662-693.61ZM173.92-206.54 266-298l31.23 31.23-90.69 92.85-32.62-32.62ZM480-480Z","logout":"M197.69-140q-23.53 0-40.61-17.08T140-197.69v-564.62q0-23.53 17.08-40.61T197.69-820h282.08v45.39H197.69q-4.61 0-8.46 3.84-3.84 3.85-3.84 8.46v564.62q0 4.61 3.84 8.46 3.85 3.84 8.46 3.84h282.08V-140H197.69Zm470.62-187.69-33-32.23 97.38-97.39H363.85v-45.38h367.61l-97.38-97.39 32.61-32.61L820-479.19l-151.69 151.5Z","more_horiz":"M225.55-443.54q-15.1 0-25.71-10.75-10.61-10.74-10.61-25.83 0-15.09 10.75-25.72 10.74-10.62 25.83-10.62 15.09 0 25.91 10.75 10.82 10.74 10.82 25.83 0 15.09-10.87 25.72-10.86 10.62-26.12 10.62Zm254.33 0q-15.09 0-25.72-10.75-10.62-10.74-10.62-25.83 0-15.09 10.75-25.72 10.74-10.62 25.83-10.62 15.09 0 25.72 10.75 10.62 10.74 10.62 25.83 0 15.09-10.75 25.72-10.74 10.62-25.83 10.62Zm254.31 0q-15.09 0-25.91-10.75-10.82-10.74-10.82-25.83 0-15.09 10.87-25.72 10.86-10.62 26.12-10.62 15.1 0 25.71 10.75 10.61 10.74 10.61 25.83 0 15.09-10.75 25.72-10.74 10.62-25.83 10.62Z","note_add":"M457.31-245.54h45.38v-126.69H630v-45.38H502.69v-127.31h-45.38v127.31H330v45.38h127.31v126.69ZM237.69-100q-23.53 0-40.61-17.08T180-157.69v-644.62q0-23.53 17.08-40.61T237.69-860h347.54L780-665.23v507.54q0 23.53-17.08 40.61T722.31-100H237.69Zm324.85-544.77v-169.84H237.69q-4.61 0-8.46 3.84-3.84 3.85-3.84 8.46v644.62q0 4.61 3.84 8.46 3.85 3.84 8.46 3.84h484.62q4.61 0 8.46-3.84 3.84-3.85 3.84-8.46v-487.08H562.54ZM225.39-814.61v169.84-169.84 669.22-669.22Z","pause":"M533.85-220v-520H740v520H533.85ZM220-220v-520h206.54v520H220Zm359.23-45.39h115.38v-429.22H579.23v429.22Zm-313.84 0h115.76v-429.22H265.39v429.22Zm0-429.22v429.22-429.22Zm313.84 0v429.22-429.22Z","pause_fill":"M556.54-220v-520h160.77v520H556.54Zm-313.85 0v-520h161.16v520H242.69Z","play_arrow":"M340-238.39v-487.68l383.07 243.84L340-238.39Zm45.39-243.84Zm0 161 253.99-161-253.99-161v322Z","play_arrow_fill":"M340-238.39v-487.68l383.07 243.84L340-238.39Z","remove":"M220-457.31v-45.38h520v45.38H220Z","replay_10":"M480-100q-70.77 0-132.61-26.46-61.85-26.46-108.16-72.77-46.31-46.31-72.77-108.16Q140-369.23 140-440h45.39q0 122.69 85.78 208.65 85.78 85.96 208.83 85.96 123.05 0 208.83-85.78 85.78-85.78 85.78-208.83 0-123.05-84.03-208.83-84.04-85.78-206.73-85.78h-22.39l71.46 71.46-32 31.61-127.38-127.77 128.15-127.76 31.39 30.99L457-780h23q70.77 0 132.61 26.46 61.85 26.46 108.16 72.77 46.31 46.31 72.77 108.16Q820-510.77 820-440q0 70.77-26.46 132.61-26.46 61.85-72.77 108.16-46.31 46.31-108.16 72.77Q550.77-100 480-100ZM368.46-318.85v-203.53h-53.23v-39.39h93.62v242.92h-40.39Zm140.46 0q-17.93 0-30.39-12.45-12.45-12.46-12.45-30.39v-157.23q0-17.93 12.45-30.39 12.46-12.46 30.39-12.46h77.62q17.93 0 30.39 12.46 12.45 12.46 12.45 30.39v157.23q0 17.93-12.45 30.39-12.46 12.45-30.39 12.45h-77.62Zm2.16-40.38h73.3q2.31 0 3.47-1.15 1.15-1.16 1.15-3.47v-153.92q0-2.31-1.15-3.46-1.16-1.15-3.47-1.15h-73.3q-2.31 0-3.47 1.15-1.15 1.15-1.15 3.46v153.92q0 2.31 1.15 3.47 1.16 1.15 3.47 1.15Z","restart_alt":"M447.92-142.77q-113.77-11.15-190.84-96Q180-323.62 180-439.38q0-68.93 31.08-130.2 31.07-61.26 86.23-102.34l32.23 32.61q-49.85 33-77 86.46-27.15 53.47-27.15 113.47 0 96.92 63.49 167.99 63.5 71.08 159.04 83.24v45.38Zm65.39.77v-45.39q96.15-14.3 159.04-84.88 62.88-70.58 62.88-167.11 0-106.7-73.96-180.66T480.62-694h-26.54l65.77 65.77-32.62 32.61-121.07-121.07 121.07-121.08 32.62 32.62-65.77 65.77h26.54q125.53 0 212.76 87.73 87.23 87.73 87.23 212.27 0 115.76-76.76 200.42-76.77 84.65-190.54 96.96Z","right_panel_close":"M315.85-606v252l126.38-126-126.38-126ZM197.69-140q-23.59 0-40.64-17.05T140-197.69v-564.62q0-23.59 17.05-40.64T197.69-820h564.62q23.59 0 40.64 17.05T820-762.31v564.62q0 23.59-17.05 40.64T762.31-140H197.69Zm437.23-45.39h139.69v-576.92q0-4.61-3.84-8.46-3.85-3.84-8.46-3.84H634.92v589.22Zm-45.38 0v-589.22H197.69q-4.61 0-8.46 3.84-3.84 3.85-3.84 8.46v564.62q0 4.61 3.84 8.46 3.85 3.84 8.46 3.84h391.85Zm45.38 0h139.69-139.69Z","right_panel_open":"M442.23-354v-252L315.85-480l126.38 126ZM197.69-140q-23.59 0-40.64-17.05T140-197.69v-564.62q0-23.59 17.05-40.64T197.69-820h564.62q23.59 0 40.64 17.05T820-762.31v564.62q0 23.59-17.05 40.64T762.31-140H197.69Zm437.23-45.39h139.69v-576.92q0-4.61-3.84-8.46-3.85-3.84-8.46-3.84H634.92v589.22Zm-45.38 0v-589.22H197.69q-4.61 0-8.46 3.84-3.84 3.85-3.84 8.46v564.62q0 4.61 3.84 8.46 3.85 3.84 8.46 3.84h391.85Zm45.38 0h139.69-139.69Z","schedule":"m630.08-295.46 33.84-33.85-159-160.01v-200.22h-45.38v218.85l170.54 175.23ZM480.07-100q-78.22 0-147.4-29.92t-120.99-81.71q-51.81-51.79-81.75-120.94Q100-401.71 100-479.93q0-78.22 29.92-147.4t81.71-120.99q51.79-51.81 120.94-81.75Q401.71-860 479.93-860q78.22 0 147.4 29.92t120.99 81.71q51.81 51.79 81.75 120.94Q860-558.29 860-480.07q0 78.22-29.92 147.4t-81.71 120.99q-51.79 51.81-120.94 81.75Q558.29-100 480.07-100ZM480-480Zm0 334.61q138.08 0 236.35-98.26 98.26-98.27 98.26-236.35 0-138.08-98.26-236.35-98.27-98.26-236.35-98.26-138.08 0-236.35 98.26-98.26 98.27-98.26 236.35 0 138.08 98.26 236.35 98.27 98.26 236.35 98.26Z","stop":"M240-240v-480h480v480H240Z","settings":"m400.69-100-18.07-120.23q-20.54-7-44.23-20.35-23.7-13.34-40.85-28.27l-111.85 50.93-79.92-141.31 101.08-74.38q-2-10.54-2.89-23.01-.88-12.46-.88-23 0-10.15.88-22.61.89-12.46 2.89-24.16l-101.08-74.76 79.92-140.16 111.46 50.16q18.31-14.93 41.24-28.08 22.92-13.15 43.84-19.54L400.69-860h158.62l18.07 120.62q22.08 8.15 44.16 20.23 22.07 12.07 39.77 28l113.38-50.16 79.54 140.16-102.62 74.3q2.77 11.93 3.47 24 .69 12.08.69 22.85 0 10.38-.89 22.15-.88 11.77-3.27 24.47l102.23 74.15-79.92 141.31-112.61-51.31q-18.7 15.69-40.35 28.96-21.65 13.27-43.58 19.65L559.31-100H400.69Zm36.46-45.39h85.31L536.85-257q31.84-8 59.42-23.85 27.58-15.84 52.73-40.23l104.46 45.23 40-70.84L701-414.92q4-17.77 6.31-33.5 2.3-15.73 2.3-31.58 0-16.62-2-31.96-2-15.35-6.61-32.35l93.23-69-40-70.84-105.62 45.23q-21.07-23.69-50.84-41.77Q568-698.77 536.46-703l-13.61-111.61h-85.7l-13.23 111.23q-33.23 6.61-61.19 22.65t-52.11 41.42l-104.85-44.84-40 70.84 92.46 67.85q-4.38 15.84-6.69 32.15-2.31 16.31-2.31 33.69 0 16.62 2.31 32.54 2.31 15.93 6.31 32.16l-92.08 68.23 40 70.84 104.46-44.84q24 24.38 52.15 40.23 28.16 15.84 61.16 23.84l13.61 111.23Zm41.7-221.92q47.07 0 79.88-32.81 32.81-32.8 32.81-79.88t-32.81-79.88q-32.81-32.81-79.88-32.81-46.7 0-79.7 32.81-32.99 32.8-32.99 79.88t32.99 79.88q33 32.81 79.7 32.81ZM480-480Z","table_rows":"M774.61-197.69v-148.16H185.39v148.16q0 5.38 3.46 8.84t8.84 3.46h564.62q5.38 0 8.84-3.46t3.46-8.84Zm0-193.54v-177.54H185.39v177.54h589.22Zm0-222.92v-148.16q0-5.38-3.46-8.84t-8.84-3.46H197.69q-5.38 0-8.84 3.46t-3.46 8.84v148.16h589.22ZM197.69-140q-23.53 0-40.61-17.08T140-197.69v-564.62q0-23.53 17.08-40.61T197.69-820h564.62q23.53 0 40.61 17.08T820-762.31v564.62q0 23.53-17.08 40.61T762.31-140H197.69Z","tune":"M440.46-130v-209.23h45.39V-257H830v45.38H485.85V-130h-45.39ZM130-211.62V-257h225.08v45.38H130Zm179.69-164.07v-81.62H130v-45.38h179.69v-82.85h45.39v209.85h-45.39Zm130.77-81.62v-45.38H830v45.38H440.46Zm164.46-163.84V-830h45.39v81.62H830V-703H650.31v81.85h-45.39ZM130-703v-45.38h389.54V-703H130Z"};
function ms(n,size=20){return `<svg class="ms" viewBox="0 -960 960 960" width="${size}" height="${size}" fill="currentColor" aria-hidden="true"><path d="${msPaths[n]||''}"/></svg>`}
const dxNarrow=side=>side==='left'?innerWidth<=860:innerWidth<=1200;
const dxShown=side=>dxNarrow(side)?dxDrawer===(side==='left'?'chat':'notes'):!dxCollapsed[side];
function dxClasses(){return 'dx-shell'+(dxCollapsed.left?' dx-cl':'')+(dxCollapsed.right?' dx-cr':'')+(dxDrawer==='chat'?' dx-sc':'')+(dxDrawer==='notes'?' dx-sn':'')}
function dxSyncPanels(){const root=$('.dx-shell');if(!root)return;root.querySelectorAll('.dx-edge').forEach(e=>{const side=e.dataset.edge,b=e.querySelector('button'),l=`${dxCollapsed[side]?'Show':'Hide'} the ${PANE_SIZE[side].name}`;b.setAttribute('aria-label',l);b.title=l});root.classList.toggle('dx-cl',dxCollapsed.left);root.classList.toggle('dx-cr',dxCollapsed.right);root.classList.toggle('dx-sc',dxDrawer==='chat');root.classList.toggle('dx-sn',dxDrawer==='notes');
 for(const [side,id,name] of [['left','dx-tgl-left','chat'],['right','dx-tgl-right','notes']]){const b=document.getElementById(id);if(!b)continue;const v=dxShown(side);b.setAttribute('aria-expanded',String(v));b.setAttribute('aria-label',(v?'Hide ':'Show ')+name);b.dataset.tip=(v?'Hide ':'Show ')+name+(side==='left'?'  (Ctrl [)':'  (Ctrl ])');b.innerHTML=ms(side+'_panel_'+(v?'close':'open'))}}
// Pane edges (#23, #24). One splitter for each side of the document: a 12 px edge you can drag, with a pill that appears on
// hover and collapses or reopens the pane. Widths are a per-device preference; the document never gets under 360 px.
const PANE_SIZE={left:{min:300,max:640,def:400,name:'chat'},right:{min:260,max:520,def:320,name:'notes'}},DOC_MIN=360;
const paneWidth=side=>{try{const v=Number(localStorage.getItem('citely-dx-w-'+side));return v>0?v:PANE_SIZE[side].def}catch{return PANE_SIZE[side].def}};
function attachPanes(cols,isCollapsed,toggle){
 if(!cols||cols.dataset.panes)return;cols.dataset.panes='1';
 const pane={left:cols.querySelector(':scope>.chat'),right:cols.querySelector(':scope>.notes')};
 const room=side=>cols.clientWidth-DOC_MIN-(isCollapsed(side==='left'?'right':'left')?0:paneWidth(side==='left'?'right':'left'))-24;
 const apply=(side,w)=>{const z=PANE_SIZE[side],v=Math.round(Math.max(z.min,Math.min(z.max,room(side),w)));cols.style.setProperty(side==='left'?'--chat-w':'--notes-w',v+'px');edge[side].setAttribute('aria-valuenow',String(v));return v};
 const edge={};
 for(const side of ['left','right']){if(!pane[side])continue;const z=PANE_SIZE[side],e=document.createElement('div');edge[side]=e;
  e.className='dx-edge';e.dataset.edge=side;e.tabIndex=0;e.setAttribute('role','separator');e.setAttribute('aria-orientation','vertical');
  e.setAttribute('aria-label',`Resize the ${z.name}. Arrow keys resize, Enter hides or shows it.`);e.setAttribute('aria-valuemin',String(z.min));e.setAttribute('aria-valuemax',String(z.max));
  const label=()=>`${isCollapsed(side)?'Show':'Hide'} the ${z.name}`;
  e.innerHTML=`<button type="button" class="dx-edge-pill" aria-label="${label()}" title="${label()}">${RD.ico(side==='left'?'chevl':'chevr','i i-sm')}</button>`;
  e.querySelector('button').onclick=ev=>{ev.stopPropagation();toggle(side)};
  e.addEventListener('pointerdown',ev=>{if(ev.button!==0||ev.target.closest('button')||isCollapsed(side))return;ev.preventDefault();e.setPointerCapture(ev.pointerId);
   const x0=ev.clientX,w0=paneWidth(side);let w=w0;cols.classList.add('dx-resizing');
   const move=m=>{w=apply(side,w0+(side==='left'?1:-1)*(m.clientX-x0))};
   const up=()=>{e.removeEventListener('pointermove',move);e.removeEventListener('pointerup',up);e.removeEventListener('pointercancel',up);cols.classList.remove('dx-resizing');try{localStorage.setItem('citely-dx-w-'+side,String(w))}catch{}};
   e.addEventListener('pointermove',move);e.addEventListener('pointerup',up);e.addEventListener('pointercancel',up)});
  e.addEventListener('keydown',ev=>{if(ev.key==='Enter'||ev.key===' '){ev.preventDefault();toggle(side);return}
   const step={ArrowLeft:-16,ArrowRight:16}[ev.key];if(!step||isCollapsed(side))return;ev.preventDefault();
   const w=apply(side,paneWidth(side)+(side==='left'?step:-step));try{localStorage.setItem('citely-dx-w-'+side,String(w))}catch{}});
  if(side==='left')pane.left.after(e);else pane.right.before(e);
  apply(side,paneWidth(side));
 }
}
function dxTogglePanel(side){if(dxNarrow(side)){const want=side==='left'?'chat':'notes';dxDrawer=dxDrawer===want?null:want}else{dxCollapsed[side]=!dxCollapsed[side];try{localStorage.setItem('citely-dx-'+side,dxCollapsed[side]?'1':'0')}catch{}}dxSyncPanels()}
function dxShowNotes(){if(dxNarrow('right'))dxDrawer='notes';else if(dxCollapsed.right){dxCollapsed.right=false;try{localStorage.setItem('citely-dx-right','0')}catch{}}}
function dxClosePop(){document.querySelectorAll('.dx-pop').forEach(p=>p.hidden=true);document.querySelectorAll('[data-dx-pop][aria-expanded=true],#notes-history[aria-expanded=true]').forEach(b=>b.setAttribute('aria-expanded','false'));dxPop=null}
function dxPlace(p,anchor){const r=anchor.getBoundingClientRect(),w=p.offsetWidth,h=p.offsetHeight;let left=r.right-w,top=r.bottom+6;
 if(anchor.closest('.dx-rail')){left=r.right+10;top=Math.min(r.top,innerHeight-h-10)}else if(anchor.classList.contains('dx-file'))left=r.left;
 left=Math.max(10,Math.min(left,innerWidth-w-10));if(top+h>innerHeight-10)top=Math.max(10,r.top-h-6);p.style.left=left+'px';p.style.top=top+'px'}
function dxOpenPop(name,anchor,{keepFocus=false}={}){const p=document.getElementById('dx-pop-'+name);if(!p)return;if(dxPop===name&&!keepFocus){dxClosePop();return}dxClosePop();p.hidden=false;anchor.setAttribute('aria-expanded','true');dxPlace(p,anchor);dxPop=name;if(!keepFocus&&!(name==='tools'&&window.getSelection()?.toString()))p.querySelector('button:not([disabled]),a')?.focus({preventScroll:true})}
// Saved notes live in the conversation record next to the messages, so Save
// keeps them with everything else and Delete conversation removes them.
const savedNotes=()=>(work.saved ||= []);
const plainAnswer=m=>m.text.replace(/\s*\[\d+\]/g,'').trim();
function citeLong(c){return anchorLabel(c.anchor)||'Page '+c.page}
function pageWord(d){return viewerKind(d)==='pptx'?'Slide':'Page'}
function dxAgo(t){const s=(Date.now()-t)/1000;return s<60?'Just now':s<3600?Math.floor(s/60)+' min ago':s<86400?Math.floor(s/3600)+' h ago':Math.floor(s/86400)+' d ago'}
function dxChatText(){return work.messages.map(m=>`${m.name}: ${m.role==='assistant'?plainAnswer(m):m.text}`).join('\n\n')}
// ---- Coming soon --------------------------------------------------------------
const SOON={share:['Share this conversation','Sharing a conversation by link or email is coming soon. For now, export a copy and send it yourself.'],notes:['Share notes','Sharing notes with other people is coming soon. For now, export them as Markdown.'],collab:['Collaborate','Inviting people to ask, highlight and take notes in one conversation is coming soon.'],audio:['Audio overview','Turn your sources into a short episode to listen to, with formats, languages and lengths to choose from. Coming soon to your workspace. You can try it now in the interactive demo.']};
function comingSoon(kind){const [title,text]=SOON[kind];if(typeof dxClosePop==='function')dxClosePop();modal(title,`<p class="modal-description">${text}</p>${(kind==='share'||kind==='notes')&&deskId?'<button class="button primary" id="soon-export">Export instead</button>':''}`,'COMING SOON');$('#soon-export')?.addEventListener('click',exportChatModal)}
const soonTag='<span class="dx-soon">Soon</span>';
// ---- Audio overview -------------------------------------------------------------
// Live in the demo: a short episode scripted from the prepared sample answers and
// read aloud by the browser's own voice (nothing is sent anywhere). Coming soon in
// the real workspace. The timeline runs on a clock, so it also works without a voice.
const AU_FMTS=[['deep','Deep Dive','Two hosts unpack and connect the topics in your sources.'],['brief','Brief','A short overview of the core ideas.'],['critique','Critique','An expert review with constructive feedback on the material.'],['debate','Debate','Two hosts argue different perspectives on your sources.']];
const AU_LENS={short:'Short',default:'Default',long:'Long'};
const AU_LANGS=[['English','en'],['Hindi','hi'],['Hinglish','en-IN'],['Spanish','es'],['French','fr'],['German','de']];
const AU_BARS=Array.from({length:64},(_,i)=>16+Math.round(Math.abs(Math.sin(i*1.7)*.6+Math.sin(i*.43)*.4)*80));
let dxAudio=null,auTimer=null,auUtter=null,auLineNow=-1,auHold=0,auGen=null;
const au=()=>(dxAudio ||= {state:'none',visible:false,playing:false,t:0,dur:0,fmt:'deep',len:'default',lang:'English',src:'all',focus:'',speed:1,lines:[]});
const mmss=s=>{s=Math.max(0,Math.round(s));return String(Math.floor(s/60)).padStart(2,'0')+':'+String(s%60).padStart(2,'0')};
const auIndex=a=>{const i=a.lines.findIndex(l=>a.t<l.start+l.dur);return i<0?a.lines.length-1:i};
function auScript(a){
 const docs=scopeDocs().filter(d=>a.src==='all'||d.id===a.src),ep=window.CitelyAPI.demo.episode(docs.map(d=>d.id));
 let items=ep.flatMap(f=>f.answers.map(x=>({...x,file:f.name})));items=a.len==='short'?items.slice(0,2):a.len==='default'?items.slice(0,4):items;
 const title=desk.name,focus=a.focus.trim(),L=[],say=(who,text)=>L.push({who,text}),A='Host 1',B='Host 2';
 if(a.fmt==='deep'){say(A,`Welcome to the deep dive. Today we're looking at ${title}.`);say(B,`${docs.length===1?'One file':docs.length+' files'}, and everything we say comes straight from ${docs.length===1?'it':'them'}.`);if(focus)say(A,`You asked us to focus on ${focus}. Let's keep that in mind.`);items.forEach((x,i)=>{say(A,(i?'Next question. ':'')+x.question);say(B,x.answer);if(a.len==='long'&&x.quotes[0])say(A,`The source puts it like this: ${x.quotes[0]}`)});say(B,'That is the picture. Open the citations in Citely to check each point.')}
 else if(a.fmt==='brief'){say('Narrator',`A brief on ${title}.`);if(focus)say('Narrator',`Focus: ${focus}.`);items.forEach(x=>say('Narrator',x.answer));if(a.len==='long')items.forEach(x=>{if(x.quotes[0])say('Narrator',`In the source's words: ${x.quotes[0]}`)});say('Narrator','That is the brief.')}
 else if(a.fmt==='critique'){say('Reviewer',`A review of ${title}.`);if(focus)say('Reviewer',`With a focus on ${focus}.`);items.forEach(x=>{say('Reviewer',`On ${x.label.toLowerCase()}: ${x.answer}`);say('Reviewer',`What works: the point is specific and traceable to ${x.file}. What to check: whether it gives enough context to act on.`)});say('Reviewer','Overall the material is clear. Check each citation before relying on it.')}
 else{say(A,`Today's debate: what does ${title} really tell us?`);if(focus)say(B,`And we'll keep coming back to ${focus}.`);items.forEach((x,i)=>{say(A,`Here's my case. ${x.answer}`);say(B,i<items.length-1?`Maybe, but don't stop there. ${items[i+1].answer}`:'Fair, but the sources alone cannot tell us what happens next.')});say(A,"Let's leave it there. Every point is cited in the chat, so you can decide.")}
 let t=0;return L.map(l=>{const dur=Math.max(2,l.text.split(/\s+/).length/2.6);const o={...l,start:t,dur};t+=dur;return o})}
function auVoice(a,who){if(!('speechSynthesis' in window))return null;const vs=speechSynthesis.getVoices(),code=(AU_LANGS.find(l=>l[0]===a.lang)?.[1]||'en').toLowerCase(),base=code.split('-')[0];let pool=vs.filter(v=>v.lang.toLowerCase().startsWith(code));if(!pool.length)pool=vs.filter(v=>v.lang.toLowerCase().startsWith(base));if(!pool.length)pool=vs.filter(v=>/^en/i.test(v.lang));const hosts=[...new Set(a.lines.map(l=>l.who))];return {voice:pool[hosts.indexOf(who)%Math.max(1,pool.length)]||null,second:hosts.indexOf(who)===1&&pool.length<2}}
function auSpeak(i){const a=au(),l=a.lines[i];auLineNow=i;auHold=0;if(!('speechSynthesis' in window)||!l)return;speechSynthesis.cancel();const u=new SpeechSynthesisUtterance(l.text),v=auVoice(a,l.who);if(v?.voice){u.voice=v.voice;u.lang=v.voice.lang}if(v?.second)u.pitch=.8;u.rate=a.speed;
 u.onstart=()=>{u.started=true};u.onend=u.onerror=()=>{if(auUtter!==u)return;auUtter=null;const a=au();if(a.playing&&u.started&&a.t<l.start+l.dur)a.t=l.start+l.dur};auUtter=u;speechSynthesis.speak(u)}
function auHush(){clearInterval(auTimer);auTimer=null;auUtter=null;if('speechSynthesis' in window)speechSynthesis.cancel()}
function auPlay(){const a=au();if(a.t>=a.dur)a.t=0;a.t=a.lines[auIndex(a)].start;a.playing=true;auSpeak(auIndex(a));clearInterval(auTimer);
 auTimer=setInterval(()=>{const a=au(),l=a.lines[auLineNow],end=l?l.start+l.dur:a.dur;let t=a.t+.25*a.speed;
  if(auUtter?.started&&t>=end-.05&&auHold<4){auHold+=.25;a.t=end-.05;auPaint();return}   // the voice is still talking: let it finish
  a.t=Math.min(t,a.dur);if(a.t>=a.dur){auPause();auRender();return}const i=auIndex(a);if(i!==auLineNow)auSpeak(i);auPaint()},250);auRender()}
function auPause(){au().playing=false;auHush();auRender()}
function auSeek(t){const a=au();a.t=Math.max(0,Math.min(a.dur,t));if(a.playing){a.t=a.lines[auIndex(a)].start;auSpeak(auIndex(a))}auRender()}
function auStopAll(){auHush();clearTimeout(auGen);auGen=null;dxAudio=null}
function auPlayerHTML(){const a=au();if(!a.visible||!window.CitelyAPI.demo)return '';const f=AU_FMTS.find(x=>x[0]===a.fmt),past=a.dur?Math.floor(a.t/a.dur*AU_BARS.length):0,l=a.state==='ready'&&a.lines[auIndex(a)];
 return `<div class="dx-player${a.playing?' playing':''}" id="dx-player" role="region" aria-label="Audio overview">
  <div class="dx-prow"><div class="dx-pmeta"><span class="dx-label">${f[1].toUpperCase()}</span><b>${esc(desk.name)} · ${esc(a.lang)} · ${AU_LENS[a.len].toLowerCase()}</b></div><button class="dx-i" data-au-custom data-tip="Customize" aria-label="Customize audio">${ms('tune')}</button><button class="dx-i" data-au-close aria-label="Close player">${ms('close')}</button></div>
  ${a.state!=='ready'?'<div class="dx-prow"><div class="dx-gen"><i></i></div><span class="dx-ptime">Generating…</span></div>':`<div class="dx-prow"><button class="dx-i" data-au-seek="-10" aria-label="Back 10 seconds">${ms('replay_10')}</button><button class="dx-play" data-au-play aria-label="${a.playing?'Pause':'Play'}">${ms(a.playing?'pause_fill':'play_arrow_fill',24)}</button><button class="dx-i" data-au-seek="10" aria-label="Forward 10 seconds">${ms('forward_10')}</button><div class="dx-wave" role="slider" tabindex="0" aria-label="Seek" aria-valuemin="0" aria-valuemax="${Math.round(a.dur)}" aria-valuenow="${Math.round(a.t)}" aria-valuetext="${mmss(a.t)}">${AU_BARS.map((h,i)=>`<i class="${i<past?'past':''}" style="--h:${h}%;--d:${(i%7)*-.12}s"></i>`).join('')}</div><span class="dx-ptime">${mmss(a.t)} / ${mmss(a.dur)}</span><button class="dx-b quiet dx-speed" data-au-speed aria-label="Playback speed">${a.speed}x</button></div>
  <p class="dx-caption"><b>${esc(l?.who||'')}</b> ${esc(l?.text||'')}</p>`}</div>`}
function auPaint(){const a=au(),p=$('#dx-player');if(!p)return;const past=a.dur?Math.floor(a.t/a.dur*AU_BARS.length):0,l=a.lines[auIndex(a)];p.querySelectorAll('.dx-wave i').forEach((b,i)=>b.classList.toggle('past',i<past));const w=p.querySelector('.dx-wave');w?.setAttribute('aria-valuenow',String(Math.round(a.t)));w?.setAttribute('aria-valuetext',mmss(a.t));const tm=p.querySelector('.dx-ptime');if(tm&&a.state==='ready')tm.textContent=`${mmss(a.t)} / ${mmss(a.dur)}`;const c=p.querySelector('.dx-caption');if(c&&l)c.innerHTML=`<b>${esc(l.who)}</b> ${esc(l.text)}`}
function auRender(){const p=$('#dx-player');if(!p){render();return}const focus=document.activeElement?.closest?.('#dx-player [data-au-play],#dx-player [data-au-speed],#dx-player .dx-wave');const sel=focus&&(focus.matches('[data-au-play]')?'[data-au-play]':focus.matches('[data-au-speed]')?'[data-au-speed]':'.dx-wave');p.outerHTML=auPlayerHTML();bindAudio();if(sel)$('#dx-player '+sel)?.focus();$$('[data-au-toggle]').forEach(b=>b.classList.toggle('on',au().visible))}
function bindAudio(){
 $$('[data-au-play]').forEach(b=>b.onclick=()=>au().playing?auPause():auPlay());
 $$('[data-au-seek]').forEach(b=>b.onclick=()=>auSeek(au().t+Number(b.dataset.auSeek)));
 $$('[data-au-speed]').forEach(b=>b.onclick=()=>{const a=au(),s=[1,1.25,1.5,2,.75];a.speed=s[(s.indexOf(a.speed)+1)%s.length];if(a.playing)auSpeak(auIndex(a));auRender()});
 $$('#dx-player .dx-wave').forEach(w=>{w.onclick=e=>{const r=w.getBoundingClientRect();auSeek((e.clientX-r.left)/r.width*au().dur)};w.onkeydown=e=>{if(e.key==='ArrowRight'||e.key==='ArrowLeft'){e.preventDefault();auSeek(au().t+(e.key==='ArrowRight'?5:-5))}else if(e.key===' '||e.key==='Enter'){e.preventDefault();au().playing?auPause():auPlay()}}});
 $$('[data-au-custom]').forEach(b=>b.onclick=auDialog);
 $$('[data-au-close]').forEach(b=>b.onclick=()=>{const a=au();a.visible=false;a.playing=false;auHush();render()});
}
function auGenerate(show){const a=au(),epoch=deskEpoch;auHush();a.playing=false;a.lines=auScript(a);a.dur=a.lines.at(-1).start+a.lines.at(-1).dur;a.t=0;a.state='generating';if(show)a.visible=true;render();clearTimeout(auGen);
 auGen=setTimeout(()=>{if(epoch!==deskEpoch)return;a.state='ready';if(a.visible)render();toast(a.visible?'Audio overview ready.':'Audio overview ready. Open it from Tools.')},2400)}
function auDialog(){const a=au(),docs=scopeDocs();if(!window.CitelyAPI.demo){comingSoon('audio');return}dxClosePop();
 modal('Customize the episode',`<div class="dx-au"><div><span class="dx-flabel">FORMAT</span><div class="dx-fmts" role="radiogroup" aria-label="Format">${AU_FMTS.map(f=>`<button type="button" class="dx-fmt${a.fmt===f[0]?' on':''}" role="radio" aria-checked="${a.fmt===f[0]}" data-au-fmt="${f[0]}">${ms('check_circle',18)}<b>${f[1]}</b><span>${f[2]}</span></button>`).join('')}</div></div>
  <div class="dx-g3"><label><span class="dx-flabel">LANGUAGE</span><select class="dx-field" id="au-lang">${AU_LANGS.map(([l])=>`<option ${a.lang===l?'selected':''}>${l}</option>`).join('')}</select></label><div><span class="dx-flabel">LENGTH</span><div class="dx-segs" role="group" aria-label="Length">${Object.entries(AU_LENS).map(([k,n])=>`<button type="button" class="${a.len===k?'on':''}" aria-pressed="${a.len===k}" data-au-len="${k}">${n}</button>`).join('')}</div></div><label><span class="dx-flabel">SOURCES</span><select class="dx-field" id="au-src"><option value="all">${docs.length===1?'1 source':'All '+docs.length+' sources'}</option>${docs.length>1?docs.map(d=>`<option value="${esc(d.id)}" ${a.src===d.id?'selected':''}>${esc(d.name)}</option>`).join(''):''}</select></label></div>
  <label><span class="dx-flabel">FOCUS</span><textarea class="dx-area" id="au-focus" placeholder="What should the hosts focus on? e.g. the main risks">${esc(a.focus)}</textarea></label><div class="dx-sugs">${['Key numbers','Main risks','Next steps'].map(s=>`<button type="button" data-au-focus="${s}">${s}</button>`).join('')}</div>
  <p class="fine-print">Demo: the episode is scripted from the prepared sample answers in English and read aloud by your browser's voice. Nothing is sent to an AI service.</p></div>
  <div class="dx-mf"><button class="dx-b quiet" id="au-later">Generate later</button><button class="dx-b primary" id="au-now">Generate now</button></div>`,'AUDIO OVERVIEW');
 const m=$('#modal');m.classList.add('wide');
 $$('[data-au-fmt]').forEach(b=>b.onclick=()=>{a.fmt=b.dataset.auFmt;$$('[data-au-fmt]').forEach(x=>{x.classList.toggle('on',x===b);x.setAttribute('aria-checked',String(x===b))})});
 $$('[data-au-len]').forEach(b=>b.onclick=()=>{a.len=b.dataset.auLen;$$('[data-au-len]').forEach(x=>{x.classList.toggle('on',x===b);x.setAttribute('aria-pressed',String(x===b))})});
 $$('[data-au-focus]').forEach(b=>b.onclick=()=>{const f=$('#au-focus');f.value=(f.value.trim()?f.value.trim()+' ':'')+b.dataset.auFocus+'.';f.focus()});
 const read=()=>{a.lang=$('#au-lang').value;a.src=$('#au-src').value;a.focus=$('#au-focus').value};
 $('#au-later').onclick=()=>{read();m.close();auGenerate(false);toast('Audio overview queued.')};
 $('#au-now').onclick=()=>{read();m.close();auGenerate(true)};
}
function auToggle(){if(!window.CitelyAPI.demo){comingSoon('audio');return}const a=au();if(a.state==='none'){auDialog();return}a.visible=!a.visible;if(!a.visible){a.playing=false;auHush()}render()}
function keepButtonHTML(){return `<button class="btn sm" id="keep-citations" ${!tempCitations.length||annotationBusy||!annotationsReady?'disabled':''}>${RD.ico('quote','i i-sm')}${annotationBusy?'Saving…':'Keep citations'}</button>`}
function dxNotesHTML(){
 const list=savedNotes(),open=dxNote&&list.find(n=>n.id===dxNote);
 if(open)return `<div class="dx-full"><div class="dx-crumb"><button data-close-note>Notes</button>${ms('chevron_right',15)}<span>Note</span><span class="dx-grow"></span><button class="dx-i" data-delete-note="${esc(open.id)}" data-tip="Delete" aria-label="Delete note">${ms('delete')}</button><button class="dx-i" data-close-note data-tip="Collapse" aria-label="Collapse note">${ms('close_fullscreen')}</button></div>
  <input class="dx-ftitle" data-note-field="title" aria-label="Title" value="${esc(open.title)}"><div class="dx-mt dx-mt-open"><span>${esc(new Date(open.at).toLocaleTimeString([],{hour:'numeric',minute:'2-digit'}))}</span>${open.cite?`<button class="dx-cite" data-note-cite="${esc(open.id)}">${esc(open.cite.label)}</button>`:''}</div>
  <textarea class="dx-fbody" data-note-field="body" aria-label="Note">${esc(open.body)}</textarea></div>`;
 const ad=activeDoc();
 return `<div class="note-ed"><label class="sr" for="notes-editor">Working notes</label><textarea id="notes-editor" class="dx-wn" aria-label="Working notes" ${!notesReady?'disabled':''} placeholder="What matters? Capture your thinking here...">${esc(work.notes)}</textarea>
  <div class="note-row dx-rev" role="status"><span class="saved"><span class="status-dot${noteError?' red':''}"></span>${notesReady?'Revision '+noteBase.revision+(noteBase.created_at?', saved '+esc(new Date(noteBase.created_at).toLocaleTimeString([],{hour:'numeric',minute:'2-digit'})):''):esc(noteError||'Loading notes…')}${noteError?' <button class="link" id="retry-notes">Retry</button>':''}</span><span class="grow"></span><button class="ibtn sm" id="notes-history" aria-haspopup="true" aria-expanded="false" data-tip="History" aria-label="Revision history">${RD.ico('history')}</button></div></div>
  <div class="row" style="display:flex;gap:8px;flex-wrap:wrap"><button class="btn sm" data-new-note>${RD.ico('plus','i i-sm')}New note</button></div>
  ${dxComposing?`<div class="card dx-composer"><div class="input"><input id="dx-new-title" aria-label="Title" placeholder="Title"></div><textarea id="dx-new-body" class="dx-wn" aria-label="Note" placeholder="Write a note.${ad?` It will cite ${pageWord(ad).toLowerCase()} ${currentPage}.`:''}"></textarea><div class="row" style="display:flex;gap:8px;justify-content:flex-end"><button class="btn sm ghost" data-cancel-note>Cancel</button><button class="btn sm primary" data-add-note>Save note</button></div></div>`:''}
  ${list.map((n,i)=>`<article class="ncard dx-row" style="--i:${i};cursor:pointer" role="button" tabindex="0" data-open-note="${esc(n.id)}"><div class="ncard-head"><span class="av citely sm" aria-hidden="true">${CITELY_MARK_SVG}</span><div class="nm"><strong>${esc(n.title)}</strong><small>${dxAgo(n.at)}${n.cite?' · '+esc(n.cite.label):''}</small></div></div><p>${esc(n.body)}</p></article>`).join('')}
  ${!list.length&&!dxComposing?'<p class="pop-empty dx-empty"><b>No saved notes</b> Add one above, or save an answer from the chat.</p>':''}`}
// What the composer's note says (the one place a question's allowance is explained), by the same sources the box is locked by.
function qWhyHTML(){const wrap=(c,i,t)=>`<p class="q-why${c?' exhausted':''}" id="q-why" role="status">${i?ico(i):''}<span>${t}</span></p>`;
 if(gate.state==='cooldown')return wrap(1,'clock',`${esc(WAIT_TEXT[gate.key]||'Too many requests.')} Try again in <b role="timer" id="cd">${clockText(Math.max(1,Math.ceil((gate.until-Date.now())/1000)))}</b>.<span class="sub">Your question stays in the box.</span>`);
 const b=questionBlock();if(b)return wrap(1,'lock',esc(b.text));
 const quota=paidQuestionLimit();if(quota)return wrap(1,'lock',quota+' Repeat a question to check for a saved answer.');
 if(ask.name==='idle'&&ask.notice)return wrap(0,'info',esc(ask.notice));
 const d=allow.data,q=d?.questions;
 const used=(label,m)=>{if(!m)return;const p=meterPct(m.used_percent);return typeof p==='number'?`${label} ${p}% used`:`${label} ${pctText(p)}`};
 if(d)return wrap(0,'',[q?.five_hour?used('5-hour limit',q.five_hour):used('Today',q?.day),used('This week',q?.week)].filter(Boolean).map(esc).join(' · '));
 return wrap(0,'',allow.phase==='unknown'?esc(USAGE_UNKNOWN):'')}
// An answer that a limit cut short: the text so far, marked incomplete, and one line saying what happened. Nothing is saved.
function stoppedHTML(){const stopped=ask.name==='idle'&&ask.cut;if(!stopped||stopped.where!==workKey())return '';
 return `<div class="m citely message assistant">${CitelyChatBuddy.html('sad')}<div class="body"><div class="who dx-who">Citely <span class="role">Assistant</span></div><div class="bubble md message-body">${mdBlocks(esc(stopped.text))}</div><div class="meta"><span class="tag amber partial-tag">Incomplete answer</span></div><div class="notice warn limit-line" role="alert">${RD.ico('alert')}<div><strong>The answer stopped.</strong> ${esc(stopped.detail)} The text above is incomplete.</div></div></div></div>`}
let deskPane='chat';   // the phone's panels: chat, doc or notes (the design's tabs)
const tico=n=>{const f=((window.RD_ORG_ICONS||{}).Tools||[]).find(x=>x[0]===n);return `<svg class="i" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${f?f[1]:''}</svg>`};
const CITELY_MARK_SVG='<svg viewBox="0 0 256 256" aria-hidden="true"><path fill="currentColor" d="M208 32H108A76 76 0 0 0 32 108V148A76 76 0 0 0 108 224H208V188H112A44 44 0 0 1 68 144V112A44 44 0 0 1 112 68H208Z"/><rect x="172" y="108" width="48" height="40" fill="#EB503D"/></svg>';
const COMING_SOON={whiteboard:['Whiteboard','Draw beside your document, sketch an idea next to the page you are reading, and keep the drawing with your notes. It is not available yet; it will appear here, in this menu, when it is ready.'],
 audio:['Audio overview','Listen to a spoken summary of your document or folder, as a short briefing or a deep dive, while you do something else. It is not available yet; it will appear here, in this menu, when it is ready.']};
function deskFileLabel(name){
 const [extension,color]=kindOf(name);
 return `<span class="ext" style="background:${color}">${esc(extension)}</span><span class="dx-fn">${esc(name)}</span>`;
}
function deskFileChip(name){return `<span class="chip dx-file dx-file-static">${deskFileLabel(name)}</span>`}
function deskToolsButton(attrs){return `<button type="button" class="ibtn sm" ${attrs} aria-expanded="false" aria-label="Tools">${tico('grip')}</button>`}
function deskHTML(){
 if(mobilePane==='document'){deskPane='doc';mobilePane=''}   // opening a citation brings the document forward
 const docs=scopeDocs(),n=docs.length,folderDesk=desk.type!=='file',me=directory[0],ad=activeDoc(),total=ad?.pages||1,lim=outOf('questions'),demo=window.CitelyAPI.demo;
 const kind=ad?kindOf(ad.name):['FILE','#5F646C'],home=window.CitelyAPI.asset('/studio.html')+'?space='+encodeURIComponent(currentSpace);
 const pop=(name,html)=>`<div class="pop dx-pop" id="dx-pop-${name}" role="menu" hidden>${html}</div>`;
 const mi=(attrs,icon,label,hint='',extra='')=>`<button class="mi dx-mi${extra?' '+extra:''}" role="menuitem" ${attrs}>${icon}<span class="t"><strong>${label}</strong>${hint?`<small>${hint}</small>`:''}</span></button>`;
 const cited=tempCitations.length>0,q=allow.data?.questions,m5=q?.five_hour||q?.day;
 const leave=demo?mi('data-demo-reset',RD.ico('refresh'),'Reset demo')+`<a class="mi dx-mi" href="${esc(window.CitelyAPI.asset('/'))}" target="_top">${RD.ico('logout')}<span class="t"><strong>Back to Citely</strong></span></a>`:mi('data-logout',RD.ico('logout'),'Sign out','','dx-danger');
 const hint=statusMessage?esc(statusMessage):highlightTool?(viewerKind(ad)==='xlsx'?'Select cells to highlight':'Select text to highlight'):'';
 const soon=(k,icon)=>mi(`data-tool-soon="${k}"`,icon,COMING_SOON[k][0],k==='audio'?'Listen to a summary of this document':'Draw beside the document','')+'';
 const soonTagRow=(k,icon)=>`<button class="mi dx-mi" role="menuitem" data-tool-soon="${k}">${icon}<span class="t"><strong>${COMING_SOON[k][0]}</strong><small>${k==='audio'?'Listen to a summary of this document':'Draw beside the document'}</small></span><span class="tag grey">Soon</span></button>`;
 const tab=dxTab;
 return `<div class="rd desk pdesk dx-shell" data-pane="${deskPane}">
 <nav class="rail dx-rail" aria-label="Workspace"><span class="rail-brand" role="img" aria-label="Citely">${CITELY_MARK_SVG}</span>
  <a class="ibtn" href="${home}" data-dx-home="overview" aria-label="Overview">${RD.ico('home')}</a>
  <button class="ibtn on" aria-label="Conversation" aria-current="page">${RD.ico('chat')}</button>
  <span class="rail-grow"></span>
  <button class="ibtn" type="button" data-field-guide aria-label="Field guide" title="Field guide">${RD.ico('info')}</button>
  <button class="ibtn" type="button" data-quick-settings aria-label="Quick settings" title="Quick settings">${RD.ico('settings')}</button>
  <button class="dx-avatar ibtn" data-dx-pop="account" aria-haspopup="true" aria-expanded="false" aria-label="Account"><span class="lx-avatar" data-avatar-peek>${RDAV.avatarHTML(catalog.profile?.avatar,30,me.name)}</span></button></nav>
 <header class="topbar"><a class="ibtn desk-back-home" href="${home}" aria-label="Back to Home">${RD.ico('back')}</a><span class="doc-title"><span class="ext" style="background:${kind[1]}">${esc(kind[0])}</span><span>${esc(desk.name)}</span></span><span class="crumb-sep">/</span><small class="crumb" style="color:var(--muted);font-size:12.5px;white-space:nowrap">${esc(space().name)} · ${folderDesk?'Folder conversation':'Document conversation'}</small>
  <div class="top-end"><span class="saved-pill save-state${dirty?' dirty':''}" id="save-state" role="status" aria-live="polite"><i></i><span>${busy?'Saving…':dirty?'Unsaved changes':'All changes saved'}</span></span>
   <button class="btn sm primary" id="save-changes" aria-label="Save changes" ${busy?'disabled':''}>${busy?'Saving…':'Save'}</button>
   <button class="btn sm ghost" data-share>${RD.ico('export')}Share</button></div></header>
 <div class="dwrap" style="display:flex;flex-direction:column;min-height:0;min-width:0">
 <div class="ptabs" role="tablist" aria-label="Panels"><button role="tab" data-pane-tab="chat" aria-selected="${deskPane==='chat'}">${RD.ico('chat','i i-sm')}Ask</button><button role="tab" data-pane-tab="doc" aria-selected="${deskPane==='doc'}">${RD.ico('doc','i i-sm')}Document</button><button role="tab" data-pane-tab="notes" aria-selected="${deskPane==='notes'}">${RD.ico('note','i i-sm')}Notes</button></div>
 <div class="cols" data-pane="${deskPane}" style="flex:1;min-height:0">
  <section class="chat dx-chat conversation-pane" aria-label="${folderDesk?'Ask the collection':'Ask this document'}">
   <div class="chat-head"><div><span class="label">01 / Conversation</span><h2>${folderDesk?'Ask the collection':'Ask this document'}</h2></div>${work.members.length>1?`<span class="av-group" title="${work.members.map(u=>esc(u.name)).join(', ')}">${work.members.map(u=>RD.personAv('#6b6b66',initials(u.name),'sm')).join('')}</span>`:''}</div>
   <div class="message-region" style="display:contents"><div class="msgs messages" id="messages" role="log" aria-label="Chat messages" aria-live="polite"><div class="m citely dx-welcome">${CitelyChatBuddy.html('idle')}<div class="body"><div class="who">Citely <span class="role">Assistant</span></div><div class="bubble">Ask anything about <b>${esc(desk.name)}</b>. Answers come only from your files, and each claim links to the ${n===1&&ad&&viewerKind(ad)==='pptx'?'slide':'passage'} it came from.</div></div></div>${work.messages.map(messageHTML).join('')}${stoppedHTML()}</div></div>
   <button class="new-pill" id="new-messages" ${unreadMessages?'':'hidden'}>${RD.ico('down','i i-sm')}<span>New messages</span></button>
   <form id="chat-form" class="composer"><div class="cbox"><textarea id="message-input" aria-label="Message Citely" ${allow.phase!=='legacy'?'aria-describedby="q-why"':''} ${lim||isAsking()?'disabled':''} placeholder="${lim?esc(limitText('questions')):`Ask about ${folderDesk?'these files':'this document'}...`}" rows="2">${esc(draft)}</textarea><div class="crow"><span class="tag grey">${RD.ico('doc','i i-sm')}${n} ${n===1?'source':'sources'}</span>${m5&&meterPct(m5.used_percent)!==null?`<span class="count show">${q.five_hour?'My 5-hour limit':'My daily limit'} ${pctText(meterPct(m5.used_percent))}</span>`:''}${sendButtonHTML(lim)}</div></div>
    ${demo?`<div class="sugg prompt-suggestions">${demo.prompts(docs.map(d=>d.id)).map(p=>`<button type="button" data-prompt="${esc(p.question)}">${esc(p.label)}</button>`).join('')}</div>`:''}
    ${allow.phase!=='legacy'?qWhyHTML():usageInfo.limited||usageInfo.unknown?`<small class="usage-note${lim?' exhausted':''}" role="status">${esc(usageNote('questions'))}</small>`:''}</form></section>
  <section class="doc dx-doc document-pane" aria-label="Document"><div class="dbar">
   ${highlightTool?`<button class="chip hl-chip" data-dx-hl aria-label="Turn the highlighter off">${RD.ico('pen','i i-sm')}Highlighting · select text${RD.ico('close','i i-sm')}</button>`:n>1||docFilter==='cited'?`<button class="chip dx-file" data-dx-pop="sources" aria-haspopup="true" aria-expanded="false" aria-label="Sources">${ad?`<span class="ext" style="background:${kind[1]}">${esc(kind[0])}</span><span class="dx-fn">${esc(ad.name)}</span>`:'<span class="dx-fn">No source</span>'}${RD.ico('chev','i i-sm')}</button>`:ad?deskFileChip(ad.name):'<span></span>'}
   <span class="pager page-control"><button class="ibtn sm" data-page="-1" aria-label="Previous ${ad?pageWord(ad).toLowerCase():'page'}">${RD.ico('chevl')}</button> <span>${currentPage} <em>/ ${total}</em></span> <button class="ibtn sm" data-page="1" aria-label="Next ${ad?pageWord(ad).toLowerCase():'page'}">${RD.ico('chevr')}</button></span>
   <span class="tools-wrap">${ad&&window.CitelyAPI.outline?`<button class="ibtn sm" data-dx-pop="outline" aria-haspopup="menu" aria-expanded="false" aria-label="Outline" data-tip="Outline">${RD.ico('list')}</button>`:''}${deskToolsButton('data-dx-pop="tools" aria-haspopup="menu"')}</span></div>
   <div class="canvas dx-stage${highlightTool?' hlmode':''}"><div class="highlight-hint dx-hlnote" id="highlight-hint" role="status">${hint}</div><div class="paper-viewport rd-legacy" id="paper-viewport" tabindex="0" aria-label="Document">${paperHTML()}</div></div></section>
  <aside class="notes dx-notes notes-pane" aria-label="Notes and highlights"><div class="notes-tabs" role="tablist"><button role="tab" class="dx-tab${tab==='notes'?' on':''}" data-dx-tab="notes" aria-selected="${tab==='notes'}">Notes <span class="n">${savedNotes().length}</span></button><button role="tab" class="dx-tab${tab==='hls'?' on':''}" data-dx-tab="hls" aria-selected="${tab==='hls'}">Highlights <span class="n">${ownHighlights().length}</span></button><button role="tab" class="dx-tab${tab==='cites'?' on':''}" data-dx-tab="cites" aria-selected="${tab==='cites'}">Citations <span class="n">${keptCitations().length}</span></button></div>
   <div class="notes-body">${tab==='notes'?`<div class="dx-npane">${dxNotesHTML()}</div>`:''}${tab==='hls'?`<div class="dx-npane saved-highlights"><div id="highlight-list">${highlightsHTML('hls')}</div></div>`:''}${tab==='cites'?`<div class="dx-npane saved-citations">${keepButtonHTML()}<div id="citation-list">${highlightsHTML('cites')}</div></div>`:''}</div></aside>
 </div></div>
 ${pop('account',`<div class="mi" style="cursor:default"><span class="lx-avatar">${RDAV.avatarHTML(catalog.profile?.avatar,48,me.name)}</span><span class="t"><strong>${esc(me.name)}</strong><small>${esc(me.email)}</small></span></div><hr>${mi('data-quick-settings',RD.ico('settings'),'Settings')}${mi('data-dx-howto',RD.ico('info'),'How it works')}${demo?'':mi('data-trusted',RD.ico('lock'),'Trusted browsers')}${leave}`)}
 ${pop('sources',`<div class="source-filter"><button class="mi dx-mi${docFilter!=='cited'?' on':''}" role="menuitem" data-source-filter="all">${RD.ico('folder')}<span class="t"><strong>All files</strong></span></button><button class="mi dx-mi${docFilter==='cited'?' on':''}" role="menuitem" data-source-filter="cited" ${!cited?'disabled':''}>${RD.ico('quote')}<span class="t"><strong>Cited in this chat</strong></span></button></div><hr><div class="rd-legacy"><div class="source-tabs dx-sources">${sourceTabs()}</div></div>`)}
 ${ad&&window.CitelyAPI.outline?(loadOutline(ad.id),pop('outline',outlineMenuHTML(ad))):''}
 ${pop('tools',`<button class="mi dx-mi${highlightTool?' on':''}" role="menuitemcheckbox" id="highlight-tool" aria-pressed="${highlightTool}" aria-checked="${highlightTool}">${tico('highlighter')}<span class="t"><strong>Highlighter</strong><small>${highlightTool?'On · select text to highlight':'Select text to highlight it'}</small></span>${highlightTool?RD.ico('check','i i-sm'):''}</button>
  <div class="mi zoom-control dx-zrow" style="cursor:default">${tico('zoom-in')}<span class="t"><strong>Zoom</strong></span><button class="ibtn sm" data-zoom="-10" aria-label="Zoom out">${tico('zoom-out')}</button><output>${zoom}%</output><button class="ibtn sm" data-zoom="10" aria-label="Zoom in">${tico('zoom-in')}</button><button class="ibtn sm" id="zoom-reset" aria-label="Reset zoom">${RD.ico('refresh')}</button></div>
  <button class="mi dx-mi${landscape?' on':''}" role="menuitem" data-layout="landscape">${RD.ico('doc')}<span class="t"><strong>Landscape page</strong></span>${landscape?RD.ico('check','i i-sm'):''}</button><button class="mi dx-mi${!landscape?' on':''}" role="menuitem" data-layout="portrait">${RD.ico('doc')}<span class="t"><strong>Portrait page</strong></span>${!landscape?RD.ico('check','i i-sm'):''}</button><hr>
  ${mi('data-dx-copy-chat',RD.ico('doc'),'Copy conversation')}${mi('data-dx-clear-chat',RD.ico('trash'),'Clear conversation','Notes and highlights stay')}
  ${mi('data-export-notes',RD.ico('download'),'Export notes','.md')}${mi('data-export-csv',RD.ico('download'),'Export highlights','.csv')}${mi('data-export-chat',RD.ico('download'),'Export conversation','.md')}${mi('data-export-json',RD.ico('download'),'Export full session','.json')}
  ${mi('data-delete-conversation',RD.ico('trash'),'Delete conversation','','dx-danger')}<hr>${soonTagRow('whiteboard',tico('presentation'))}${soonTagRow('audio',tico('audio-lines'))}`)}
 ${pop('history','')}
 </div>`}
function dxHowto(){modal('Start with a source. Leave with an answer.',`<div class="dx-howto">${[['Ask.','Answers come only from the files in this conversation.'],['Check the citation.','Click a citation tag to open the passage. It flashes blue.'],['Keep what matters.','Highlight text, keep citations, or save an answer to a note.']].map(([b,t],i)=>`<div class="dx-hrow"><b>0${i+1}</b><span><b>${b}</b> ${t}</span></div>`).join('')}</div>`,'HOW IT WORKS')}
async function dxHistory(anchor){
 const p=document.getElementById('dx-pop-history');if(!p||!anchor)return noteHistory();if(dxPop==='history'){dxClosePop();return}
 p.innerHTML='<div class="dx-pmsg">Loading revisions…</div>';dxOpenPop('history',anchor);const epoch=deskEpoch;
 try{const versions=(await window.CitelyAPI.noteHistory(conversationId())).sort((a,b)=>b.revision-a.revision);if(epoch!==deskEpoch||dxPop!=='history')return;
  p.innerHTML=versions.length?'<span class="dx-label dx-pad">REVISIONS</span>'+versions.map(v=>`<button class="dx-mi" role="menuitem" data-note-revision="${v.revision}" title="${esc(new Date(v.created_at).toLocaleString())}${v.created_by?' · '+esc(v.created_by):''}">${ms('history',18)}<span>Revision ${v.revision}</span><span class="dx-k">${esc(new Date(v.created_at).toLocaleTimeString([],{hour:'numeric',minute:'2-digit'}))}</span></button>`).join(''):'<div class="dx-pmsg">No revisions yet. Save to create one.</div>';
  p.querySelectorAll('[data-note-revision]').forEach(b=>b.onclick=()=>{dxClosePop();previewNoteRevision(versions.find(v=>v.revision===Number(b.dataset.noteRevision)))});
 }catch(e){if(epoch!==deskEpoch||dxPop!=='history')return;p.innerHTML=`<div class="dx-pmsg">${esc(e.message)} <button class="text-button" data-history-retry>Retry</button></div>`;p.querySelector('[data-history-retry]').onclick=()=>{dxClosePop();dxHistory(anchor)}}
 if(dxPop==='history')dxPlace(p,anchor);
}
function highlightsCsv(){const q=s=>'"'+String(s).replace(/"/g,'""')+'"';return 'document,location,text\n'+savedAnnotations.map(a=>[q(doc(a.document_id)?.name||'Document'),q(anchorLabel(a.anchor)||'Page '+a.page_number),q(a.quote)].join(',')).join('\n')}
function transcript(){return '# '+desk.name+'\n\n'+work.messages.map(m=>'## '+m.name+' · '+m.time+'\n'+m.text+'\n'+(m.citations||[]).map((c,i)=>'['+(i+1)+'] '+(doc(c.docId)?.name||'Source')+' · '+citeLong(c)).join('\n')).join('\n\n')}
function sessionJson(){return JSON.stringify({title:desk.name,work,annotations:savedAnnotations,sources:scopeDocs(),notice:'Original PDF bytes are not retained by the backend.'},null,2)}
function bindDx(){
 // A redraw (background data arriving) rebuilds the menus closed. Reopen the
 // one that was open, in place and without moving focus, so a menu never
 // vanishes under the pointer. History fills in on demand, so it just closes.
 const reopen=dxPop;
 dxPop=null;
 const go=(b,next)=>b.addEventListener('click',e=>{if(e.button!==0||e.metaKey||e.ctrlKey||e.shiftKey||e.altKey)return;e.preventDefault();leaveDesk(true,()=>{if(next!=='home'){personalLibraryUI.view=next;render()}})});
 $$('[data-dx-home]').forEach(a=>go(a,a.dataset.dxHome));
 $$('[data-dx-panel]').forEach(b=>b.onclick=()=>dxTogglePanel(b.dataset.dxPanel));
 $$('[data-dx-pop]').forEach(b=>b.onclick=e=>{e.stopPropagation();dxOpenPop(b.dataset.dxPop,b)});
 $$('[data-dx-tab]').forEach(b=>b.onclick=()=>{dxTab=b.dataset.dxTab;render()});
 $$('[data-dx-hl]').forEach(b=>b.onclick=()=>$('#highlight-tool').click());
 $$('[data-dx-howto]').forEach(b=>b.onclick=dxHowto);
 $$('[data-dx-copy-chat]').forEach(b=>b.onclick=()=>{dxClosePop();(navigator.clipboard?navigator.clipboard.writeText(dxChatText()):Promise.reject()).then(()=>toast('Conversation copied.'),()=>toast('Copy was blocked by the browser.'))});
 $$('[data-dx-clear-chat]').forEach(b=>b.onclick=async()=>{dxClosePop();if(!work.messages.length){toast('The conversation is already empty.');return}if(!confirm('Clear every message in this conversation? Notes and highlights stay. This cannot be undone.'))return;
  // The messages are the server's: cleared there (and any a record kept from before), at once.
  try{await Promise.all([window.CitelyAPI.deleteTurns(conversationId()),desk.type==='file'?window.CitelyAPI.deleteHistory(desk.id):null]);legacyMessages=[];work.messages=[];await saveChat()}catch(e){fail(e);return}
  tempCitations=[];activeMessageId=null;activeCitationId=null;docFilter='all';chatScroll=null;render();toast('Conversation cleared.')});
 $$('[data-copy-answer]').forEach(b=>b.onclick=()=>{const m=work.messages[Number(b.dataset.copyAnswer)];(navigator.clipboard?navigator.clipboard.writeText(plainAnswer(m)):Promise.reject()).then(()=>toast('Answer copied.'),()=>toast('Copy was blocked by the browser.'))});
 $$('[data-dx-theme-flip]').forEach(b=>b.onclick=()=>setThemeChoice(dark?'light':'dark'));
 $$('[data-theme-choice]').forEach(b=>b.onclick=()=>setThemeChoice(b.dataset.themeChoice));
 $$('[data-export-notes]').forEach(b=>b.onclick=()=>{download('citely-notes.md',notesText(),'text/markdown');toast('Notes exported.')});
 $$('[data-export-csv]').forEach(b=>b.onclick=()=>{download('citely-highlights.csv',highlightsCsv(),'text/csv');toast('Highlights exported.')});
 $$('[data-export-chat]').forEach(b=>b.onclick=()=>{download('citely-chat.md',transcript(),'text/markdown');toast('Conversation exported.')});
 $$('[data-export-json]').forEach(b=>b.onclick=()=>{download('citely-session.json',sessionJson(),'application/json');toast('Session exported.')});
 // Saved notes
 $$('[data-new-note]').forEach(b=>b.onclick=()=>{dxTab='notes';dxNote=null;dxComposing=true;dxShowNotes();render();setTimeout(()=>$('#dx-new-title')?.focus(),30)});
 $$('[data-cancel-note]').forEach(b=>b.onclick=()=>{dxComposing=false;render()});
 $$('[data-add-note]').forEach(b=>b.onclick=()=>{const t=$('#dx-new-title').value.trim(),body=$('#dx-new-body').value.trim();if(!t&&!body){$('#dx-new-title').focus();return}const ad=activeDoc();savedNotes().unshift({id:uid(),title:t||body.slice(0,48),body,at:Date.now(),cite:ad?{docId:ad.id,page:currentPage,label:pageWord(ad)+' '+currentPage}:null});dxComposing=false;markDirty();render();toast('Note added. Save to keep it.')});
 $$('[data-open-note]').forEach(b=>b.onclick=()=>{dxNote=b.dataset.openNote;render()});
 $$('[data-close-note]').forEach(b=>b.onclick=()=>{dxNote=null;render()});
 $$('[data-delete-note]').forEach(b=>b.onclick=()=>{work.saved=savedNotes().filter(x=>x.id!==b.dataset.deleteNote);dxNote=null;markDirty();render();toast('Note deleted. Save to keep this change.')});
 $$('[data-note-field]').forEach(f=>f.oninput=()=>{const note=savedNotes().find(x=>x.id===dxNote);if(note){note[f.dataset.noteField]=f.value;markDirty()}});
 $$('[data-note-cite]').forEach(b=>b.onclick=()=>{const c=savedNotes().find(x=>x.id===b.dataset.noteCite)?.cite;if(!c||!doc(c.docId)){toast('That source is no longer in this conversation.');return}activeDocId=c.docId;docFilter='all';setActiveView();currentPage=c.page;mobilePane='document';render()});
 $$('[data-note-answer]').forEach(b=>b.onclick=()=>{const i=Number(b.dataset.noteAnswer),m=work.messages[i],q=work.messages.slice(0,i).reverse().find(x=>x.role!=='assistant'),c=m.citations?.[0];savedNotes().unshift({id:uid(),title:(q?.text||'Saved answer').slice(0,80),body:plainAnswer(m),at:Date.now(),cite:c?{docId:c.docId,page:c.page,label:citeLong(c)}:null});dxTab='notes';dxNote=null;dxShowNotes();markDirty();render();toast('Saved to notes.')});
 const input=$('#message-input'),send=$('.dx-send'),fit=()=>{input.style.height='auto';input.style.height=Math.min(input.scrollHeight,140)+'px'};
 if(input){fit();input.addEventListener('input',()=>{fit();if(send&&!outOf('questions'))send.disabled=!input.value.trim()})}
 $('#notes-history')?.addEventListener('click',e=>{e.stopPropagation();dxHistory(e.currentTarget)});
 $$('.dx-pop button,.dx-pop a').forEach(b=>b.addEventListener('click',()=>{if(!b.matches('[data-zoom],[data-layout],[data-theme-choice],#zoom-reset,[data-source-filter],[data-history-retry],[data-outline-retry]'))dxClosePop()}));
 $$('[data-tool-soon]').forEach(b=>b.onclick=()=>{dxClosePop();const [t,d]=COMING_SOON[b.dataset.toolSoon];modal(t,`<p class="modal-description">${esc(d)}</p>`,'COMING SOON')});
 $$('[data-pane-tab]').forEach(b=>b.onclick=()=>{deskPane=b.dataset.paneTab;$$('.pdesk .cols').forEach(c=>c.dataset.pane=deskPane);$$('.ptabs [role=tab]').forEach(x=>x.setAttribute('aria-selected',String(x===b)))});
 $$('[data-dx-pop="tools"],#dx-pop-tools button').forEach(b=>b.addEventListener('pointerdown',e=>e.preventDefault()));
 bindAudio();
 dxSyncPanels();
 if(reopen&&reopen!=='history'){const anchor=$(`[data-dx-pop="${reopen}"]`);if(anchor)dxOpenPop(reopen,anchor,{keepFocus:true})}
}
document.addEventListener('click',e=>{if(dxPop&&!e.target.closest('.dx-pop')&&!e.target.closest('[data-dx-pop]')&&!e.target.closest('#notes-history'))dxClosePop()});
document.addEventListener('keydown',e=>{if(!deskId)return;
 if(e.key==='Escape'&&!$('#modal')?.open){if(dxPop){const was=dxPop;dxClosePop();(was==='history'?$('#notes-history'):$(`[data-dx-pop="${was}"]`))?.focus()}else if(dxDrawer){dxDrawer=null;dxSyncPanels()}}
 if((e.ctrlKey||e.metaKey)&&(e.key==='['||e.key===']')){e.preventDefault();dxTogglePanel(e.key==='['?'left':'right')}});
addEventListener('resize',()=>{if(deskId)dxSyncPanels()});
// Answers are written in whatever shape the question asked for: paragraphs,
// headings, bullet lists of any kind (nested too), numbered or lettered lists,
// tables. The text is HTML-escaped BEFORE this runs and only these shapes are
// rebuilt, so nothing a model or a document says can add markup. Citation
// chips are carried through as tokens so a "|" or a line break inside one
// can never split a table cell or a list item.
function mdInline(t){return t.replace(/&lt;br\s*\/?\s*&gt;/gi,'<br>').replace(/\*\*([^*\n]+?)\*\*/g,'<strong>$1</strong>').replace(/(^|[\s(])\*(?!\s)([^*\n]+?)(?<!\s)\*(?=[\s).,;:!?]|$)/g,'$1<em>$2</em>')}
function mdTable(rows){
 // A citation written after a row's last pipe belongs to that row's last cell.
 const cells=r=>{const [,line,after]=r.trim().match(MD_ROW)||[,r.trim(),''];const out=line.replace(/^\||\|$/g,'').split('|').map(c=>c.trim());if(after)out[out.length-1]+=after;return out};
 if(rows.length<2||!/^\s*\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)*\|?\s*$/.test(rows[1]))return null;
 const head=cells(rows[0]),body=rows.slice(2).map(cells);
 const cut=body.length>MD_MAX_ROWS?`<p class="md-cut">Table cut: showing the first ${MD_MAX_ROWS} of ${body.length} rows.</p>`:'';
 return `<div class="md-table" tabindex="0" role="region" aria-label="Table. Scrolls sideways when it is wider than the chat."><table><thead><tr>${head.map(c=>`<th>${mdInline(c)}</th>`).join('')}</tr></thead><tbody>${body.slice(0,MD_MAX_ROWS).map(r=>`<tr>${head.map((_,i)=>`<td>${mdInline(r[i]??'')}</td>`).join('')}</tr>`).join('')}</tbody></table></div>${cut}`}
const MD_ROW=/^(\|.*\|)((?:\s*(?:\u0001\d+\u0002|\[[A-Z]?\d{1,3}\]))*)$/,MD_MAX_ROWS=200;
const MD_BULLET=/^([-*+•●▪◦‣–])\s+/,MD_NUMBER=/^(\d+)[.)]\s+/,MD_LETTER=/^([a-z]|[ivx]+)[.)]\s+/i;
function mdItemKind(t){return MD_BULLET.test(t)?'ul':MD_NUMBER.test(t)?'ol':MD_LETTER.test(t)?'ol-a':''}
// One list from consecutive item lines; deeper-indented items nest under the one before.
function mdList(items){
 const build=(start,depth)=>{const first=items[start],kind=first.kind,tag=kind==='ul'?'ul':'ol';
  const attrs=kind==='ol'?((n=>n>1?` start="${n}"`:'')(parseInt(first.text,10))):kind==='ol-a'?` type="${/^[ivx]+[.)]/i.test(first.text)&&!/^[a-h][.)]/i.test(first.text)?'i':'a'}"`:'';
  let html=`<${tag}${attrs}>`,i=start;
  while(i<items.length&&items[i].depth>=depth){
   if(items[i].depth>depth){const [inner,next]=build(i,items[i].depth);html=html.replace(/<\/li>$/,inner+'</li>');i=next;continue}
   if(items[i].kind!==kind&&i>start)break;
   html+=`<li>${mdInline(items[i].text.replace(MD_BULLET,'').replace(MD_NUMBER,'').replace(MD_LETTER,''))}</li>`;i++}
  return [html+`</${tag}>`,i]};
 let out='',i=0;while(i<items.length){const [html,next]=build(i,items[i].depth);out+=html;i=next}return out}
function mdBlocks(text){
 const out=[];let kind='',buf=[];
 const flush=()=>{if(!buf.length)return;
  if(kind==='list')out.push(mdList(buf));
  else{const table=kind==='table'?mdTable(buf):null;out.push(table||`<p>${buf.map(mdInline).join('<br>')}</p>`)}
  buf=[];kind=''};
 for(const raw of text.split('\n')){const t=raw.trim();if(!t){if(kind!=='list')flush();continue}
  const heading=t.match(/^(#{1,4})\s+(.+)$/);
  if(heading){flush();out.push(`<h4 class="md-h">${mdInline(heading[2].replace(/\s*#+$/,''))}</h4>`);continue}
  if(/^(\*{3,}|-{3,}|_{3,})$/.test(t)){flush();continue}
  const item=mdItemKind(t),k=item?'list':MD_ROW.test(t)?'table':'p';
  if(k!==kind){flush();kind=k}
  buf.push(k==='list'?{kind:item,text:t,depth:Math.floor((raw.match(/^\s*/)[0].replace(/\t/g,'    ').length)/2)}:t)}
 flush();return out.join('')}
// Epic 04 T4.2.1: citations whose passages overlap in the same document version are one reference (one number); a
// passage that only sits next to them stays its own, so a nearby qualification is never hidden. Returns, per citation, the
// reference it belongs to (the first citation of the group) and the references' numbers in order of first appearance.
function citationReferences(cs){
 const parent=cs.map((_,i)=>i),root=i=>parent[i]===i?i:(parent[i]=root(parent[i]));
 const span=c=>Number.isInteger(c.page_char_start)&&Number.isInteger(c.page_char_end)&&c.page_char_end>c.page_char_start;
 for(let i=0;i<cs.length;i++)for(let j=0;j<i;j++){const a=cs[i],b=cs[j];
  const same=(a.citation_id&&a.citation_id===b.citation_id)||((a.docId??a.document_id)===(b.docId??b.document_id)&&a.page===b.page&&(a.extraction_version||'')===(b.extraction_version||'')&&span(a)&&span(b)&&a.page_char_start<b.page_char_end&&b.page_char_start<a.page_char_end);
  if(same)parent[root(i)]=root(j)}
 const refOf=new Map(),number=new Map();
 cs.forEach((c,i)=>{const r=cs[root(i)];refOf.set(c,r);if(!number.has(r))number.set(r,number.size+1)});
 return {refOf,number};
}
// Epic 04 T4.1.6.10: every answer says how it was made, and can be asked the other way. [how, button, mode asked for]
const HOW={passages:['Answered from the passages found','Read the whole document instead','whole_document'],
 multi_part:['Searched the passages for each question','Read the whole document instead','whole_document'],
 overview:['Summary of the whole document','Calculate from every page instead','whole_document'],
 whole_document:['Read the whole document','Answer from passages instead','passages'],
 combined:['Read the whole document, and answered your other question from passages','Answer from passages instead','passages']};
function howHTML(m,i){const how=HOW[m.strategy];if(!how||window.CitelyAPI.demo)return '';
 const table=m.strategy==='whole_document'||m.strategy==='combined';
 return `<div class="dx-how"><span>${RD.ico(table?'doc':'search','i i-sm')}${how[0]}</span>${m.question?`<button type="button" class="link" data-answer-other="${i}" data-answer-as="${how[2]}">${how[1]}</button>`:''}${table?`<button type="button" class="link" data-copy-analysis="${i}">Copy table and method</button>`:''}</div>`}
// The copy keeps where each value came from: a citation number means nothing outside the app, a file and page does.
function analysisMarkdown(m){const cs=m.citations||[];
 const body=m.text.replace(/\[(\d+)\]/g,(all,n)=>{const c=cs[Number(n)-1];return c?`(${doc(c.docId)?.name||c.source||'Source'} p.${c.page})`:all});
 return `**${m.question||'Calculation'}**\n\n${body}\n`}
document.addEventListener('click',e=>{const t=e.target.closest?.('[data-answer-other],[data-copy-analysis]');if(!t||!deskId)return;
 const m=work.messages[Number(t.dataset.answerOther??t.dataset.copyAnalysis)];if(!m)return;
 if(t.hasAttribute('data-copy-analysis'))return void navigator.clipboard.writeText(analysisMarkdown(m)).then(()=>toast('Table and method copied.'),()=>toast('Copy did not work here. Select the answer and copy it.'));
 if(isAsking())return void toast('Wait for the current answer first.');
 void sendMessage({text:m.question,mode:t.dataset.answerAs})});
function messageHTML(m,i){
 if(m.role!=='assistant'){const own=m.name===directory[0].name,txt=esc(m.text).replace(/\n/g,'<br>');return own?`<div class="m own message own" title="${esc(m.name)} · ${esc(m.time)}"><div class="body"><div class="bubble message-body">${txt}</div></div></div>`:`<div class="m other message peer" title="${esc(m.name)} · ${esc(m.time)}">${RD.personAv('#6b6b66',initials(m.name),'sm')}<div class="body"><div class="who">${esc(m.name)} <time>${esc(m.time)}</time></div><div class="bubble message-body">${txt}</div></div></div>`}
 const cs=m.citations||[],used=new Set(),{refOf,number:refNumber}=citationReferences(cs);
 const chip=c=>{c=refOf.get(c)||c;const name=doc(c.docId)?.name||'Source',number=refNumber.get(c)||cs.indexOf(c)+1,label=esc(name)+' · '+esc(citeLong(c));return `<span class="dx-evidence"><button class="cite dx-cite" data-citation="${esc(c.citation_id)}" data-turn="${esc(m.id)}" aria-pressed="${activeMessageId===m.id&&activeCitationId===c.citation_id}" aria-label="Open source ${number}: ${label}" title="${label}">${number}</button><span class="dx-evidence-preview"><strong>${label}</strong><span>${esc(c.quote||'Open source for context.')}</span></span></span>`};
 const tokens=[],token=h=>{tokens.push(h);return '\u0001'+(tokens.length-1)+'\u0002'};
 // Deduplicate only within one citation group. Later claims must retain
 // their references, even when they draw on the same source sentence.
 const body=esc(m.text).replace(/\[\d+\](?:[ \t]*\[\d+\])*/g,group=>{
  const seen=new Set();return [...group.matchAll(/\[(\d+)\]/g)].map((match)=>{
   const c=refOf.get(cs[Number(match[1])-1]);if(!c)return match[0];
   used.add(c);if(seen.has(c))return '';seen.add(c);return token(chip(c));
  }).join(' ');
 });
 const rest=[...refNumber.keys()].filter(c=>!used.has(c));
 let blocks=mdBlocks(body).replace(/\u0001(\d+)\u0002/g,(_,n)=>tokens[Number(n)]);
 if(rest.length){const links=`<span class="citation-links">${rest.map(chip).join('')}</span>`;blocks+=used.size?`<details class="dx-answer-sources"><summary>More sources · ${rest.length}</summary>${links}</details>`:`<p class="citation-links-row">${links}</p>`;}
 const notes=[cs.some(c=>c.evidence_role==='legacy-context')?'Retrieved sources for this older answer; passage usage was not recorded.':'',...cs.filter(c=>citationUnavailable(c)).map(c=>`${citeLong(c)}: precise passage location unavailable.`)].filter(Boolean);
 return `<div data-once="m:${esc(m.id)}"${playedOnce.has('m:'+m.id)?' data-played':''} class="m citely message assistant">${CitelyChatBuddy.html(CitelyChatBuddy.look({latest:i===work.messages.length-1}))}<div class="body"><div class="who dx-who">Citely <span class="role">Assistant</span></div><div class="bubble md message-body">${blocks}</div>${notes.map(t=>`<small class="dx-cnote">${esc(t)}</small>`).join('')}${howHTML(m,i)}<div class="meta dx-acts"><button class="ibtn sm" data-note-answer="${i}" data-tip="Save to note" aria-label="Save to note">${RD.ico('note','i i-sm')}</button><button class="ibtn sm" data-copy-answer="${i}" data-tip="Copy" aria-label="Copy answer">${RD.ico('doc','i i-sm')}</button></div></div></div>`}

// "Regions A3:F3" or "Slide 4" reads better than a page number.
function anchorLabel(a){return a?.format==='xlsx'?esc(a.sheet_name+' '+a.range):a?.format==='pptx'?'Slide '+(a.slide_index+1):''}
function sourceTabs(){let ds=[...new Map([...scopeDocs(),...tempCitations.map(c=>doc(c.docId)).filter(Boolean)].map(d=>[d.id,d])).values()];if(docFilter==='cited'&&tempCitations.length)ds=ds.filter(d=>tempCitations.some(c=>c.docId===d.id));return ds.map(d=>{const k=kindOf(d.name),on=activeDocId===d.id;return `<button class="dx-mi${on?' on active':''}" role="menuitem" data-source="${d.id}"><span class="dx-ext" style="background:${k[1]}">${esc(k[0])}</span><span>${esc(d.name)}</span><span class="dx-k">${tempCitations.some(c=>c.docId===d.id)?'<i class="dx-citedot" title="Cited in this chat"></i>':''}</span></button>`}).join('')}
// Which viewer a file's original would open in, if that viewer is enabled.
function viewerFor(d){
 const v=window.CitelyAPI.viewers||{},name=d?.name||'';
 return v.docx&&/\.docx$/i.test(name)?'docx':v.pdf&&/\.pdf$/i.test(name)?'pdf':v.xlsx&&/\.xlsx$/i.test(name)?'xlsx':v.pptx&&/\.pptx$/i.test(name)?'pptx':null;
}
function viewerKind(d){
 if(!d||viewerFailed.has(d.id)||!originalInfo.get(d.id)?.has)return null;
 return viewerFor(d);
}
const viewerModule=id=>viewerModules[viewerKinds.get(id)];
// Spreadsheets and decks address their own units (cells, shapes) and scroll
// themselves; documents are text ranges inside the paper.
const pagedViewer=kind=>kind==='xlsx'||kind==='pptx';
// Epic 04 T4.1.6.1: a document's outline (sections, tables, attached files), read from the server once per document and kept
// for this page only; the server works it out from the page text, so there is nothing here to keep in step.
const outlines=new Map();     // document id -> {state: 'loading'|'ready'|'failed', data}
// Asked once per document; a failure stays failed (and said) until the person chooses Try again, so a redraw never asks again.
// Only where an outline can be had (the guided demo has no server to work one out).
function loadOutline(id,done){if(!window.CitelyAPI.outline||outlines.has(id))return;outlines.set(id,{state:'loading'});
 window.CitelyAPI.outline(id).then(data=>outlines.set(id,{state:'ready',data}),()=>outlines.set(id,{state:'failed'})).finally(()=>{if(done)done();else if(activeDoc()?.id===id)render()})}
const OUTLINE_REASON={unsupported:'this kind of file cannot be read',too_large:'it is larger than 25 MB',too_many:'only the first 20 attached files are read',
 no_text:'it has no readable text',unreadable:'it could not be opened'};
function outlineMenuHTML(d){if(!d)return '';const o=outlines.get(d.id);
 if(!o||o.state==='loading')return '<div class="dx-pmsg" role="status">Loading the outline…</div>';
 if(o.state==='failed')return `<div class="dx-pmsg" role="alert">The outline could not be loaded. <button type="button" class="text-button" data-outline-retry="${esc(d.id)}">Try again</button></div>`;
 const items=o.data.sections.map(s=>`<button class="mi dx-mi" role="menuitem" data-outline-page="${Number(s.page)}">${RD.ico(s.kind==='attachment'?'ext':s.kind==='table'?'grid':'list','i i-sm')}<span class="t"><strong>${esc(s.title)}</strong><small>${s.kind==='attachment'?'Attached file · page ':'Page '}${Number(s.page)}</small></span></button>`).join('');
 return (items||'<div class="dx-pmsg">No sections were found in this document.</div>')
  +o.data.attachments.filter(a=>!a.read).map(a=>`<div class="dx-pmsg dx-unread">Not read: ${esc(a.name)} — ${OUTLINE_REASON[a.reason]||'it could not be read'}.</div>`).join('')}
// The organization desk uses the same menu and handles its own clicks (public/citely-org-desk.js).
document.addEventListener('click',e=>{const t=e.target.closest?.('[data-outline-page],[data-outline-retry]');if(!t||t.closest('.org-desk'))return;
 // Try again keeps the menu open: nothing is replaced while this click is still being handled (the menu's own outside-click
 // check would then find the button gone and close it); the menu says it is loading next, and the outline's arrival redraws it.
 if(t.dataset.outlineRetry){const id=t.dataset.outlineRetry;outlines.delete(id);loadOutline(id);
  setTimeout(()=>{const pop=document.getElementById('dx-pop-outline');if(pop&&outlines.get(id)?.state==='loading')pop.innerHTML=outlineMenuHTML(doc(id))});return}
 currentPage=Math.max(1,Math.min(activeDoc()?.pages||1,Number(t.dataset.outlinePage)));dxClosePop();render()});
function paperHTML(){
 const d=activeDoc();if(!d)return '<div class="empty"><h3>No source files yet.</h3><p>Add ready files to this folder to begin.</p></div>';
 // A page from a file attached inside the PDF is not in the original: it is shown as its text, labelled (T4.1.6.1). The page
 // text (read for every file when the desk opens) says which pages those are.
 const attached=pageFor(d.id,currentPage)?.attachment,kind=attached?null:viewerKind(d);
 // Spreadsheets and decks scale themselves (CSS zoom would skew their geometry).
 if(kind)return `<div class="original-paper${kind==='xlsx'?' original-sheet':kind==='pptx'?' original-slides':''}${flashClass()}" id="paper"${flashAttrs().replace('style="',pagedViewer(kind)?'style="':`style="--zoom:${zoom/100};`)}><div class="original-host" data-original-host data-viewer-kind="${kind}" data-document-id="${esc(d.id)}">${viewerRoots.has(d.id)?'':'<p role="status" class="original-status">Opening the original document…</p>'}</div></div>`;
 const page=pageFor(d.id,currentPage);
 let text=page?`<p class="page-text" data-page-text data-document-id="${esc(d.id)}" data-page-number="${currentPage}"></p>`:`<p role="status">${pageLoading.has(d.id)?'Loading page text…':esc(pageErrors.get(d.id)||'Page text unavailable.')} ${pageLoading.has(d.id)?'':`<button class="text-button" data-retry-page="${esc(d.id)}">Retry</button>`}</p>`;
 return `<article class="paper ${landscape?'landscape':''} ${highlightTool?'highlight-enabled':''}${flashClass()}" id="paper"${flashAttrs().replace('style="',`style="--zoom:${zoom/100};`)}><header class="paper-brand"><strong>Citely</strong><span>${esc(d.name.replace('.pdf','').toUpperCase())}</span></header><div class="paper-kicker">${attached?`ATTACHED FILE · PAGE ${Number(attached.page)} OF ${Number(attached.pages)}`:`${String(currentPage).padStart(2,'0')} / EXTRACTED DOCUMENT TEXT`}</div><h1>${esc(attached?attached.name:d.name)}</h1><div class="paper-rule"></div>${attached?`<p class="paper-attached" role="note">${RD.ico('ext','i i-sm')}Attached inside ${esc(d.name)}. Its pages follow the document’s own pages${viewerKind(d)?`; the other pages show ${esc(d.name)} itself`:''}.</p>`:''}${viewerFor(d)&&originalInfo.get(d.id)?.has&&viewerFailed.has(d.id)?`<p role="status" class="original-failed">The original could not be displayed, so the extracted text is shown. <button class="text-button" data-retry-viewer="${esc(d.id)}">Try the original again</button></p>`:''}<h3>Extracted document text</h3>${text}<div class="paper-foot"><span>EXTRACTED SOURCE TEXT</span><b>${currentPage}</b></div></article>`;
}
const ownHighlights=()=>savedAnnotations.filter(a=>a.kind!=='citation'),keptCitations=()=>savedAnnotations.filter(a=>a.kind==='citation');
let annotationPick=new Set(),deletingAnnotations=new Set();   // screen state only: which cards are ticked, which are being removed
function highlightsHTML(which='hls'){if(!annotationsReady)return `<p role="status" class="pop-empty empty-highlights">${esc(annotationError||'Loading annotations…')}${annotationError?' <button class="link" id="retry-annotations">Retry</button>':''}</p>`;
 const cites=which==='cites',list=cites?keptCitations():ownHighlights(),many=scopeDocs().length>1,picked=list.filter(a=>annotationPick.has(a.id));
 if(!list.length)return cites?'<p class="pop-empty empty-highlights"><b>No kept citations yet.</b> Open an answer\'s citation and choose Keep citations to save the ones you want.</p>':'<p class="pop-empty empty-highlights"><b>A good passage is worth keeping.</b> Turn on the highlighter and select text, or open a citation and choose Keep citations.</p>';
 const bar=`<div class="dx-bulk" role="toolbar" aria-label="${cites?'Kept citations':'Highlights'}"><label class="dx-bulk-all"><input type="checkbox" data-pick-all="${which}" ${picked.length===list.length?'checked':''} aria-label="Select all"><span>${picked.length?picked.length+' selected':'Select'}</span></label>${picked.length?`<button class="btn sm danger" type="button" data-delete-picked="${which}">${RD.ico('trash','i i-sm')}Delete ${picked.length}</button>`:''}</div>`;
 return bar+list.map((a,i)=>{const name=doc(a.document_id)?.name||'Document',where=anchorLabel(a.anchor)||'Page '+a.page_number,busy=deletingAnnotations.has(a.id);
  return `<article class="ncard highlight-card${cites?' kept-citation':''}${busy?' deleting':''}" style="--i:${i}" data-once="a:${esc(a.id)}"${playedOnce.has('a:'+a.id)?' data-played':''}><div class="ncard-head"><input type="checkbox" class="dx-pick" data-pick-annotation="${esc(a.id)}" ${annotationPick.has(a.id)?'checked':''} aria-label="Select ${cites?'citation':'highlight'} from ${esc(name)}, ${where}">${cites?`<span class="av sm kept-mark" aria-hidden="true">${RD.ico('quote','i i-sm')}</span>`:RD.personAv('#2459c4',initials(directory[0].name),'sm')}<div class="nm"><strong>${cites?'Kept citation':'Your highlight'}</strong><small>${many||cites?esc(name.replace(/\.[a-z]+$/i,''))+' · ':''}${where}</small></div><button class="ibtn sm dx-pg" data-annotation="${esc(a.id)}" title="${esc(name)} · ${where}" aria-label="Go to ${where}">${RD.ico('arrow','i i-sm')}</button><button class="ibtn sm remove-highlight" data-delete-annotation="${esc(a.id)}" aria-label="Delete ${cites?'citation':'highlight'} from ${esc(name)}, page ${a.page_number}" ${busy?'disabled':''}>${RD.ico('trash','i i-sm')}</button></div><p>“${esc(a.quote)}”</p>${cites?citeTagsHTML(a,true):''}${annotationUnavailable(a)?'<small class="dx-cnote">Belongs to an older extraction or has no precise location.</small>':''}</article>`}).join('')}

function markDirty(){editRevision++;dirty=true;const s=$('#save-state');if(s){s.classList.add('dirty');(s.querySelector('span')||s).textContent='Unsaved changes'}}
async function saveChanges(){
 if(busy)return;busy=true;const pending=[...dirtyAnn].map(id=>[id,{layout:annotations(id).layout,zoom:annotations(id).zoom}]);render();
 try{
  if(!notesReady)throw Error(noteError||'Wait for notes to finish loading.');
  if(work.notes!==noteBase.content){const saved=await window.CitelyAPI.saveNote(conversationId(),work.notes,noteBase.revision,currentSpace);noteBase=saved;}
  for(const [id,value] of pending){await writeRecord('view:'+id,value);if(annotations(id).layout===value.layout&&annotations(id).zoom===value.zoom)dirtyAnn.delete(id)}
  await saveChat();notifyStatus(dirty?'Saved. Newer edits are still unsaved.':'All changes saved');
 }catch(e){dirty=true;if(e.status===409&&work.notes!==noteBase.content)await noteConflict();else notifyStatus(e.message)}finally{busy=false;render()}
}


function bindCommon(){if(window.CitelyAPI.demo)$$('a.brand').forEach(a=>a.target='_top');$$('[data-logout]').forEach(b=>b.onclick=()=>window.CitelyAPI.logout());$$('[data-demo-reset]').forEach(b=>b.onclick=()=>window.CitelyAPI.demo?.reset());$$('[data-trusted]').forEach(b=>b.onclick=()=>{if(menu){menu=null;render()}if(typeof dxClosePop==='function')dxClosePop();trustedBrowsersModal()});$$('button[data-mode]').forEach(b=>b.onclick=()=>setThemeChoice(dark?'light':'dark'));$$('[data-view]').forEach(b=>b.onclick=()=>selectLibraryView(b.dataset.view));$$('[data-open]').forEach(b=>b.onclick=()=>ORG.active?orgOpen(b.dataset.open):openDesk(b.dataset.open));$$('[data-tour]').forEach(b=>b.onclick=()=>{if(menu){menu=null;render()}tourModal(0)});$$('[data-workspaces]').forEach(b=>b.onclick=workspacePicker);$$('[data-upload]').forEach(b=>b.onclick=uploadModal)}
// Opening a menu item that leads to a dialog closes the menu first.
function focusLibrarySearch(){
 const ui=libraryUI();
 if(ORG.active&&OrgDesk.active())OrgDesk.leave(true);
 Object.assign(ui,{view:'home',folderId:null,collectionId:null});
 if(ORG.active){ui.filePlace='all';ORG.reading=null;ORG.readText=null}
 if(matchMedia('(max-width:760px)').matches)sideCollapsed=true;
 render();$('#file-search')?.focus();
}
// #76 A refresh stays on the same page: the library view is kept in the address (replaced, never pushed; Back is the in-page history).
const URL_VIEWS=['home','overview','folders','collections','citations','team','settings'];
function restoreLibraryLocation(){
 const ui=libraryUI(),v=params.get('view'),section=params.get('section');
 if(URL_VIEWS.includes(v)&&(v!=='team'||ORG.active))ui.view=v;
 if(ui.view==='settings'){
  if(ORG.active&&['general','documents','profile','limits'].includes(section))ORG.view=section;
  if(!ORG.active&&personalSettingsTabs.includes(section))settingsTab=section;
 }
 const w=librarySpace();
 if(w.folders.some(f=>f.id===params.get('folder')))ui.folderId=params.get('folder');
 if(collections().some(c=>c.id===params.get('collection')))ui.collectionId=params.get('collection');
 if(params.get('place')==='recent')ui.filePlace='recent';
 if(params.get('layout')==='grid')ui.fileView='grid';
}
function writeLibraryLocation(){
 const ui=libraryUI(),u=new URL(location.href);
 const route={space:currentSpace,org:ORG.active?ORG.id:null,view:ui.view,section:ui.view==='settings'?(ORG.active?ORG.view:settingsTab):null,
  folder:ui.folderId,collection:ui.collectionId,place:ui.filePlace==='recent'?'recent':null,layout:ui.fileView==='grid'?'grid':null,file:ORG.active?ORG.reading:null};
 for(const [key,value] of Object.entries(route)){if(value)u.searchParams.set(key,value);else u.searchParams.delete(key)}
 if(u.href!==location.href)history.replaceState(history.state,'',u);
}
function selectLibraryView(view){
 const ui=libraryUI();
 if(view==='team'&&!ORG.active)view='overview';                       // an old way back to a personal Team page
 Object.assign(ui,{view,collectionId:null,folderId:null,query:''});
 ui.selection.clear();menu=null;
 if(ORG.active){
  ORG.reading=null;ORG.readText=null;
  if(view==='team'){ORG.teamSeen=new Set();const had=JSON.stringify(ORG.members);   // read on every visit (an invitation may have been accepted); the cards greet again
   void orgLoadMembers().then(()=>{if(JSON.stringify(ORG.members)!==had||ORG.memState!=='ready')render()})}                // an unchanged list is not redrawn: a redraw would cut the entrance short
 }
 if(matchMedia('(max-width:760px)').matches)sideCollapsed=true;
 render();
}
const fromMenu=fn=>()=>{if(menu){menu=null;render()}fn()};
function bindLibrary(){bindOrg();$$('[data-history]').forEach(b=>b.onclick=()=>travelLibrary(Number(b.dataset.history)));if(ORG.active){if(!orgSuspended()&&!ORG.reading&&ORG.libState==='ready')bindSharedLibrary();return;}$$('[data-manage]').forEach(b=>b.onclick=fromMenu(manageWorkspace));$$('[data-toggle-side]').forEach(b=>b.onclick=toggleSide);$$('[data-menu]').forEach(b=>b.onclick=()=>{menu=menu===b.dataset.menu?null:b.dataset.menu;render()});$$('[data-close-menus]').forEach(b=>b.onclick=()=>{menu=null;render()});$$('[data-theme-choice]').forEach(b=>b.onclick=()=>setThemeChoice(b.dataset.themeChoice));$$('[data-switch]').forEach(b=>b.onclick=()=>{if(b.dataset.switch!==currentSpace){setGate({state:'open'});askTo({t:'clear'});uploadBatch=null;setAllow({type:'switch'});queueMicrotask(()=>void refreshUsage())}currentSpace=b.dataset.switch;personalLibraryUI.collectionId=null;personalLibraryUI.categoryFilter='';personalLibraryUI.typeFilter='';personalLibraryUI.folderId=null;personalLibraryUI.filePlace='all';personalLibraryUI.selection.clear();personalLibraryUI.query='';menu=null;render()});$$('[data-newspace]').forEach(b=>b.onclick=fromMenu(()=>workspaceForm('create',b.dataset.newspace)));$$('[data-create-org]').forEach(b=>b.onclick=fromMenu(()=>workspaceForm('org')));$$('[data-rename]').forEach(b=>b.onclick=fromMenu(()=>workspaceForm('rename')));bindWorkspacePreferences();bindSharedLibrary()}
function bindSharedLibrary(){
 const ui=libraryUI();
 $$('[data-root-folder]').forEach(b=>b.onclick=()=>{ui.view='home';ui.collectionId=null;ui.folderId=null;ui.filePlace='all';ui.selection.clear();ui.query='';render()});
 $$('[data-recent]').forEach(b=>b.onclick=()=>{ui.view='home';ui.collectionId=null;ui.folderId=null;ui.filePlace='recent';ui.selection.clear();ui.query='';render()});
 $$('[data-new-folder],[data-group]').forEach(b=>b.onclick=()=>folderModal());
 $$('[data-folder]').forEach(b=>b.onclick=()=>{ui.view='home';ui.folderId=b.dataset.folder;ui.collectionId=null;ui.categoryFilter='';ui.typeFilter='';if(matchMedia('(max-width:760px)').matches)sideCollapsed=true;ui.filePlace='all';ui.query='';ui.selection.clear();render()});
 $$('[data-delete-folder]').forEach(b=>b.onclick=e=>{e.stopPropagation();confirmDeleteFolder(b.dataset.deleteFolder)});
 bindOriginalLibrary();
 const search=$('#file-search');
 if(!search)return;
 search.oninput=e=>{ui.query=e.target.value;ui.selection.clear();render();$('#file-items').scrollTop=0};
 $$('[data-fileview]').forEach(b=>b.onclick=()=>{ui.fileView=b.dataset.fileview;render()});
 const all=$('#select-all');
 if(all)all.onchange=e=>{ui.selection=e.target.checked?new Set(placeDocs().filter(d=>!ORG.active||d.status==='Ready').map(d=>d.id)):new Set();render()};
 $$('[data-clear]').forEach(b=>b.onclick=()=>{ui.selection.clear();render()});
 $$('[data-move]').forEach(b=>b.onclick=moveModal);
 $$('[data-bulk-delete]').forEach(b=>b.onclick=()=>ORG.active?orgDeleteDocsModal([...ui.selection]):confirmDeleteDocuments([...ui.selection]));
 $$('[data-export-selected]').forEach(b=>b.onclick=()=>void exportSelected());
 bindFileItems();bindDrop();
}
function collectionModal(chatArg){const chat=chatArg===true,ids=[...libraryUI().selection],id=uid();modal(chat?'Chat with selected files':'Create collection',`<form id="collection-form"><label class="field">Collection name<input id="collection-name" required maxlength="70" placeholder="What are you researching?"></label><p class="modal-description">${ids.length?ids.length+' selected sources will be added. ':''}Sources stay in their folders and can belong to multiple collections.</p><p class="form-error" id="collection-error"></p><button class="button primary">${chat?'Create and chat':'Create collection'}</button></form>`);if(chat)$('#collection-name').value=ids.length?`${doc(ids[0])?.name.replace(/\.[a-z0-9]+$/i,'')||'Selected files'}${ids.length>1?' + '+(ids.length-1):''}`:'';$('#collection-form').onsubmit=async e=>{e.preventDefault();const name=$('#collection-name').value.trim(),spaceId=librarySpace().id;if(!name)return;if(collections().some(c=>c.name.toLowerCase()===name.toLowerCase())){$('#collection-error').textContent='A collection with that name already exists.';return}const c={id,name,documentIds:ids.filter(id=>librarySpace().docs.some(d=>d.id===id))};await catalogChange(e.target,{busyLabel:'Creating…',payload:c,apply:()=>{(spaceIn(catalog,spaceId).collections||=[]).push(c);return c},landed:(fresh,c)=>spaceIn(fresh,spaceId)?.collections?.some(x=>x.id===c.id),server:(c,workspace)=>window.CitelyAPI.createCollection(c.id,spaceId,c.name,c.documentIds,workspace),done:()=>{libraryUI().selection.clear();$('#modal').close();render();toast('Collection created.');if(chat)void openDesk(c.id)},showError:m=>$('#collection-error').textContent=m})}}
function collectionSourcesModal(id){const c=collections().find(c=>c.id===id);if(!c)return;modal('Manage collection sources',`<form id="collection-sources-form"><p>${esc(c.name)} · Sources stay in their folders.</p><div class="collection-source-picker">${librarySpace().docs.map(d=>`<label class="settings-check"><input type="checkbox" value="${esc(d.id)}" name="collection-source" ${(c.documentIds||[]).includes(d.id)?'checked':''}><span>${esc(d.name)}<small>${esc(librarySpace().folders.find(f=>f.id===d.folder)?.name||'Unfiled')}</small></span></label>`).join('')||'<p>Upload a source to your library first.</p>'}</div><p class="form-error" id="collection-error"></p><button class="button primary">Save sources</button></form>`);$('#collection-sources-form').onsubmit=async e=>{e.preventDefault();const ids=[...e.target.querySelectorAll('input:checked')].map(i=>i.value),spaceId=librarySpace().id;await catalogChange(e.target,{busyLabel:'Saving…',target:id,apply:()=>{collections().find(c=>c.id===id).documentIds=ids},landed:fresh=>JSON.stringify(spaceIn(fresh,spaceId)?.collections?.find(c=>c.id===id)?.documentIds)===JSON.stringify(ids),server:(_,workspace)=>window.CitelyAPI.updateCollection(id,{documentIds:ids},workspace),done:()=>{$('#modal').close();render();toast('Collection sources saved.')},showError:m=>$('#collection-error').textContent=m})}}
function addToCollectionModal(){if(!collections().length){collectionModal();return}const ids=[...libraryUI().selection];modal('Add to collection',`<form id="add-collection-form"><label class="field">Collection<select id="collection-target">${collections().map(c=>`<option value="${esc(c.id)}">${esc(c.name)}</option>`).join('')}</select></label><p>${ids.length} sources. Their folders will not change.</p><p class="form-error" id="collection-error"></p><button class="button primary">Add sources</button><button type="button" class="text-button" id="create-another-collection">New collection</button></form>`);$('#create-another-collection').onclick=collectionModal;$('#add-collection-form').onsubmit=async e=>{e.preventDefault();const id=$('#collection-target').value,spaceId=librarySpace().id;await catalogChange(e.target,{busyLabel:'Adding…',target:id,apply:()=>{const c=collections().find(c=>c.id===id);c.documentIds=[...new Set([...(c.documentIds||[]),...ids])]},landed:fresh=>ids.every(docId=>spaceIn(fresh,spaceId)?.collections?.find(c=>c.id===id)?.documentIds.includes(docId)),server:(_,workspace)=>window.CitelyAPI.addToCollection(id,ids,workspace),done:()=>{libraryUI().selection.clear();$('#modal').close();render();toast('Sources added to collection.')},showError:m=>$('#collection-error').textContent=m})}}
function deleteCollectionModal(id){const c=collections().find(c=>c.id===id);if(!c)return;modal('Remove collection?',`<form id="remove-collection-form"><p>Remove “${esc(c.name)}”? ${ORG.active?'All sources and folders will be kept.':'All sources, folders and chats will be kept.'}</p><p class="form-error" id="collection-error"></p><button class="button primary">Remove collection</button></form>`);$('#remove-collection-form').onsubmit=async e=>{e.preventDefault();const spaceId=librarySpace().id;await catalogChange(e.target,{busyLabel:'Removing…',target:id,apply:()=>{spaceIn(catalog,spaceId).collections=collections().filter(c=>c.id!==id)},landed:fresh=>!spaceIn(fresh,spaceId)?.collections?.some(c=>c.id===id),server:(_,workspace)=>window.CitelyAPI.deleteCollection(id,workspace),done:()=>{libraryUI().collectionId=null;libraryUI().view='collections';$('#modal').close();render();toast('Collection removed. Sources kept.')},showError:m=>$('#collection-error').textContent=m})}}
function bindWorkspacePreferences(){
 $$('[data-settings-tab]').forEach(b=>b.onclick=()=>{settingsTab=b.dataset.settingsTab;render()});
 const save=async(form,changes,name,errorId)=>{const spaceId=currentSpace;await catalogChange(form,{busyLabel:'Saving…',apply:()=>{catalog.profile={...catalog.profile,...changes};if(name)space().name=name},landed:fresh=>Object.entries(changes).every(([k,v])=>fresh.profile?.[k]===v)&&(!name||spaceIn(fresh,spaceId)?.name===name),server:async()=>{if(Object.keys(changes).length)profileRevision=(await window.CitelyAPI.saveProfile(catalog.profile,profileRevision)).revision;if(name)await window.CitelyAPI.renameSpace(spaceId,name)},done:()=>{render();toast('Settings saved.')},showError:m=>{$('#'+errorId).textContent=m}})};
 const profile=$('#profile-form');if(profile)profile.onsubmit=e=>{e.preventDefault();const name=$('#profile-name').value.trim(),workspace=$('#profile-workspace').value.trim();if(!name||!workspace)return;if(organization().spaces.some(w=>w.id!==currentSpace&&w.name.toLowerCase()===workspace.toLowerCase())){$('#profile-error').textContent='A workspace with that name already exists.';return}
  // The name is the account's, saved once on the server; only the workspace name goes through the folder catalog.
  if(window.CitelyAPI.orgs){void (async()=>{try{orgApplyName(await window.CitelyAPI.orgs.setMyName(name))}catch(err){$('#profile-error').textContent=err.message;return}void save(e.target,{},workspace,'profile-error')})();return}
  void save(e.target,{name},workspace,'profile-error')};
 $$('[data-compact-switch]').forEach(b=>b.onclick=()=>void save($('#appearance-form'),{compact:!catalog.profile?.compact},null,'appearance-error'));
 $$('[data-motion-switch]').forEach(b=>b.onclick=()=>{try{localStorage.setItem('citely-motion',motionReduced()?'full':'reduced')}catch{}applyMotion();render()});

}
document.addEventListener('keydown',e=>{if(!deskId&&!$('#modal')?.open&&(e.metaKey||e.ctrlKey)&&e.key==='\\'){e.preventDefault();toggleSide()}});

function bindOriginalLibrary(){
 const ui=libraryUI();
 $$('[data-delete-collection]').forEach(b=>b.onclick=()=>deleteCollectionModal(b.dataset.deleteCollection));
 $$('[data-edit-collection]').forEach(b=>b.onclick=()=>collectionSourcesModal(b.dataset.editCollection));
 $$('[data-add-collection]').forEach(b=>b.onclick=addToCollectionModal);
 $$('[data-new-collection]').forEach(b=>b.onclick=collectionModal);
 $$('[data-quick-search]').forEach(b=>b.onclick=focusLibrarySearch);
 $$('[data-clear-filters]').forEach(b=>b.onclick=()=>{ui.query='';ui.categoryFilter='';ui.typeFilter='';ui.sourceSort='newest';ui.selection.clear();render()});
 for(const [id,set] of [['source-category',v=>ui.categoryFilter=v],['source-type',v=>ui.typeFilter=v],['source-sort',v=>ui.sourceSort=v]]){const el=$('#'+id);if(el)el.onchange=()=>{set(el.value);ui.selection.clear();render()}}
 $$('[data-category]').forEach(b=>b.onclick=()=>categoryModal([...ui.selection]));
 $$('[data-category-doc]').forEach(b=>b.onclick=()=>categoryModal([b.dataset.categoryDoc]));
 $$('[data-collection]').forEach(b=>b.onclick=()=>{ui.view='home';ui.collectionId=b.dataset.collection;ui.folderId=null;ui.categoryFilter='';ui.typeFilter='';ui.query='';if(ORG.active)ui.filePlace='all';ui.selection.clear();if(matchMedia('(max-width:760px)').matches)sideCollapsed=true;render()});
}
function categoryModal(ids){const w=librarySpace(),spaceId=w.id,current=ids.length===1?w.docs.find(d=>d.id===ids[0])?.category||'':'';modal('Set category',`<form id="category-form"><label class="field">Category name<input id="category-name" maxlength="70" list="category-options" value="${esc(current)}" placeholder="Category name"></label><datalist id="category-options">${workspaceCategories().filter(c=>c!=='Uncategorized').map(c=>`<option value="${esc(c)}">`).join('')}</datalist><p class="modal-description">Leave blank to remove the category.</p><p class="form-error" id="category-error"></p><button class="button primary">Save category</button></form>`);$('#category-form').onsubmit=async e=>{e.preventDefault();const category=$('#category-name').value.trim();await catalogChange(e.target,{busyLabel:'Saving…',target:ids.join(','),apply:()=>{spaceIn(catalog,spaceId).docs.forEach(d=>{if(ids.includes(d.id)){d.category=category;d.categorySource='user'}})},landed:fresh=>ids.every(id=>spaceIn(fresh,spaceId)?.docs.find(d=>d.id===id)?.category===category),server:async(_,workspace)=>{for(const id of ids)await window.CitelyAPI.setCategory(id,category,workspace)},done:()=>{libraryUI().selection.clear();$('#modal').close();render();toast('Category saved.')},showError:m=>{render();$('#category-error').textContent=m}})}}
document.addEventListener('keydown',e=>{if(!deskId&&!OrgDesk.active()&&!$('#modal')?.open&&(!ORG.active||!orgSuspended())&&(e.metaKey||e.ctrlKey)&&e.key.toLowerCase()==='k'){e.preventDefault();focusLibrarySearch()}});
function bindFileItems(){$$('[data-select]').forEach(b=>b.onchange=()=>{b.checked?libraryUI().selection.add(b.dataset.select):libraryUI().selection.delete(b.dataset.select);render()});$$('[data-open]').forEach(b=>b.onclick=()=>ORG.active?orgOpen(b.dataset.open):openDesk(b.dataset.open));$$('[data-upload]').forEach(b=>b.onclick=uploadModal);$$('[data-retry]').forEach(b=>b.onclick=()=>ORG.active?orgRetryUpload(b.dataset.retry):retryUpload(b.dataset.retry));$$('[data-delete-doc]').forEach(b=>b.onclick=e=>{e.stopPropagation();confirmDeleteDocuments([b.dataset.deleteDoc])})}
document.addEventListener('keydown',e=>{if(e.key==='Escape'&&menu&&!$('#modal')?.open){const was=menu;menu=null;render();$(`[data-menu="${was}"]`)?.focus()}});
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
// The loader shown while a conversation opens in-page (enterDesk).
let deskLoader=null;
const studioUrl=q=>window.CitelyAPI.asset('/studio.html')+q;
const deskUrl=id=>studioUrl('?desk='+encodeURIComponent(id)+'&space='+encodeURIComponent(currentSpace));
function deskIdle(){return window.CitelyAPI.inflightWrites()===0&&!busy&&!annotationBusy}
function resetDeskState(){
 askController?.abort();askController=null;askTo({t:'leave'});deskEpoch++;deskLoader?.cancel();deskLoader=null;
 savedAnnotations=[];annotationsReady=false;annotationError='';annotationBusy=false;
 noteBase={revision:0,content:''};notesReady=false;noteError='';activeCitationId=null;activeMessageId=null;
 statusMessage='';citationNavigation++;chatBase='';warnedCitations.clear();
 desk=null;work=null;annotationRecords={};activeDocId=null;currentPage=4;zoom=100;landscape=false;
 dirty=false;dirtyAnn=new Set();busy=false;mobilePane='document';highlightTool=false;tempCitations=[];
 docFilter='all';tabScroll=0;chatScroll=null;draft='';dxNote=null;dxComposing=false;auStopAll();
}
function closeModal(){const m=$('#modal');if(m?.open)m.close()}
async function enterDesk(id){
 closeModal();resetDeskState();deskId=id;
 // The loader covers the conversation until it and its document are loaded
 // (held back a moment, so one that opens at once never flashes it).
 const loading=deskLoader=window.CitelyAPI.loader?.open('document');let failed=false;
 try{await loadDesk()}catch(e){failed=true;if(deskId===id){notifyStatus(e.message);toast(e.message)}}
 // Render unless a newer navigation has taken over (deskId is null when the
 // item turned out to be gone and loadDesk fell back to Home).
 if(deskId===id||deskId===null)render();
 if(deskLoader!==loading)return;deskLoader=null;
 if(deskId===id&&!failed)loading?.ready();else loading?.cancel();
}
/** Leaves the desk. With unsaved changes it asks inside the app first (never the browser's dialog) and returns false;
    `after` runs once the desk has really been left. Closing the tab keeps the browser's own warning: no page can replace it. */
function leaveDesk(push=true,after){
 if(dirty){askLeave(()=>{dirty=false;leaveDesk(push,after)});return false}
 const url=studioUrl('?space='+encodeURIComponent(currentSpace));
 if(!deskIdle()){leavingConfirmed=true;location.assign(url);return true}
 if(push)history.pushState({space:currentSpace},'',url);
 closeModal();resetDeskState();deskId=null;personalLibraryUI.view='home';render();after?.();return true;
}
function askLeave(leave){
 modal('Leave without saving?',`<p class="modal-description">You have unsaved changes in this conversation. If you leave now, they are lost.</p><div class="leave-acts"><button type="button" class="btn" data-leave-stay>Stay</button><button type="button" class="btn primary" data-leave-go>Leave without saving</button></div>`);
 $('[data-leave-stay]').onclick=()=>closeModal();
 $('[data-leave-go]').onclick=()=>{closeModal();leave()};
}
// Settings from the chat: the quick changes happen here, over the conversation (#45).
function quickSettings(){
 if(typeof dxClosePop==='function')dxClosePop();
 const draw=()=>{const now=(()=>{try{return localStorage.getItem('citely-'+theme+'-mode')||'system'}catch{return 'system'}})();
  modal('Quick settings',`<div class="quick-set"><div class="quick-row"><span>Theme</span><div class="seg" role="group" aria-label="Theme">${[['light','Light'],['dark','Dark'],['system','Device']].map(([v,l])=>`<button type="button" data-quick-theme="${v}" aria-pressed="${now===v}">${l}</button>`).join('')}</div></div><div class="quick-row"><span>Sign-in</span><button type="button" class="btn sm" data-quick-trusted>Trusted browsers</button></div><div class="quick-row"><span>Everything else</span><button type="button" class="btn sm" data-quick-all>All settings</button></div></div>`);
  $$('[data-quick-theme]').forEach(b=>b.onclick=()=>{setThemeChoice(b.dataset.quickTheme);draw()});
  $('[data-quick-trusted]').onclick=()=>{closeModal();trustedBrowsersModal()};
  $('[data-quick-all]').onclick=()=>{closeModal();if(window.OrgDesk?.mounted())window.OrgDesk.goTo('settings');else leaveDesk(true,()=>{personalLibraryUI.view='settings';render()})};};   // #68: the organization desk opens its own settings
 draw();
}
// Press and hold a profile picture to see it large (#12, decision 9). One timer; a release or a move cancels it, and the
// click that ends a hold is swallowed, so the menu does not open underneath.
let peekTimer=0,peekShown=false;
function avatarPeek(){
 if(menu){menu=null;render()}if(typeof dxClosePop==='function')dxClosePop();
 modal('Profile picture',`<div class="avatar-peek">${RDAV.avatarHTML(catalog.profile?.avatar,272,displayName())}</div><div class="leave-acts"><button type="button" class="btn" data-peek-edit>Edit avatar</button></div>`);
 $('[data-peek-edit]').onclick=()=>{closeModal();settingsTab='Profile';if(ORG.active){ORG.view='profile';if(window.OrgDesk?.mounted())window.OrgDesk.goTo('settings','profile');else selectLibraryView('settings');return}if(deskId)leaveDesk(true,()=>{personalLibraryUI.view='settings';render()});else selectLibraryView('settings')};
}
const peekCancel=()=>{clearTimeout(peekTimer);peekTimer=0};
document.addEventListener('pointerdown',e=>{peekShown=false;if(e.button!==0||!e.target.closest?.('[data-avatar-peek]'))return;peekCancel();peekTimer=setTimeout(()=>{peekTimer=0;peekShown=true;avatarPeek()},450)},true);
for(const type of ['pointerup','pointercancel','dragstart'])document.addEventListener(type,peekCancel,true);
document.addEventListener('click',e=>{if(peekShown){peekShown=false;e.preventDefault();e.stopImmediatePropagation()}},true);
function fieldGuide(){
 modal('Field guide',`<p class="modal-description"><span class="tag grey">Coming soon</span></p><p>A short, in-app tour of this workspace: asking questions, checking citations, highlighting and notes.</p>`);
}
document.addEventListener('click',e=>{const t=e.target.closest?.('[data-quick-settings],[data-field-guide]');if(!t)return;e.preventDefault();if(t.hasAttribute('data-quick-settings'))quickSettings();else{if(menu){menu=null;render()}fieldGuide()}});
window.addEventListener('popstate',()=>{
 const p=new URLSearchParams(location.search),target=p.get('desk');
 if(p.get('org')){void orgFollowUrl().catch(orgFail);return}           // an organization's address: citely-org.js
 if(ORG.active){orgNav++;orgLeaveView();personalLibraryUI.view='home'}    // Back out of an organization to Personal
 if(deskId&&target!==deskId){
  if(dirty){history.pushState({desk:deskId,space:currentSpace},'',deskUrl(deskId));askLeave(()=>{dirty=false;leaveDesk()});return}
  if(!deskIdle()){leavingConfirmed=true;location.reload();return}
  closeModal();resetDeskState();deskId=null;
 }
 currentSpace=p.get('space')||currentSpace;
 if(target&&target!==deskId)void enterDesk(target);else{personalLibraryUI.view='home';render()}
});
async function openDesk(id){if(!id){toast('Upload a document first.');return}noteOpened(id);const d=doc(id);if(d&&d.status!=='Ready'){toast('Wait until this document is ready.');return}const f=space().folders.find(f=>f.id===id),col=collections().find(c=>c.id===id);if(f&&!space().docs.some(d=>d.folder===id&&d.status==='Ready')){toast('Add a ready document to this folder first.');return}if(col&&!space().docs.some(d=>(col.documentIds||[]).includes(d.id)&&d.status==='Ready')){toast('Add a ready document to this collection first.');return}history.pushState({desk:id,space:currentSpace},'',deskUrl(id));void enterDesk(id)}
// A selection dragged to the edge of the document pane makes the browser scroll it, about a page a second, so a highlight could run
// to the last page. While the highlighter is held down that scroll is kept to a reading pace; the wheel still scrolls freely.
// Shared by the organization desk (citely-org-desk.js).
const DRAG_SCROLL_PX_PER_S=200;
let dragHold=null;
function holdSelectionScroll(v,isOn){
 if(!v||v.dataset.dragHold)return;v.dataset.dragHold='1';
 v.addEventListener('pointerdown',e=>{if(e.button===0&&isOn())dragHold={v,top:v.scrollTop,at:performance.now(),wheel:0}});
 v.addEventListener('wheel',()=>{if(dragHold?.v===v)dragHold.wheel=performance.now()},{passive:true});
 v.addEventListener('scroll',()=>{const h=dragHold;if(!h||h.v!==v)return;const now=performance.now();
  if(now-h.wheel<200){h.top=v.scrollTop;h.at=now;return}
  const room=DRAG_SCROLL_PX_PER_S*(now-h.at)/1000,delta=v.scrollTop-h.top;
  if(Math.abs(delta)>room)v.scrollTop=h.top+Math.sign(delta)*room;
  h.top=v.scrollTop;h.at=now});
}
addEventListener('pointerup',()=>{dragHold=null});addEventListener('pointercancel',()=>{dragHold=null});
// The page of a scrolled original: the page under a line a third of the way down the pane, or at the very end, the last page that
// shows. Shared by the organization desk.
function pageInView(v,pages){
 const r=v.getBoundingClientRect(),end=v.scrollTop>=v.scrollHeight-v.clientHeight-2,line=r.top+v.clientHeight*.3;let n=1;
 pages.forEach((p,i)=>{const t=p.getBoundingClientRect().top;if(end?t<r.bottom:t<=line)n=i+1});
 return n;
}
// The page control follows the scroll, as in Acrobat. Only the number and arrows change: no redraw while scrolling.
function followPaperScroll(){
 const v=$('#paper-viewport'),d=activeDoc();if(!v||!d||pagedViewer(viewerKinds.get(d.id))||isOwnScroll(v))return;
 const root=viewerRoots.get(d.id),pages=root&&v.contains(root)?viewerModule(d.id)?.pages?.(root):null;if(!pages?.length)return;
 const n=pageInView(v,pages);if(n===currentPage)return;
 currentPage=n;viewerPage.set(d.id,n);
 const label=$('.page-control span');if(label)label.innerHTML=`${n} <em>/ ${d.pages||pages.length}</em>`;
}
let followFrame=0;
function bindDesk(){attachPanes($('.dx-shell .cols'),side=>dxCollapsed[side],dxTogglePanel);{const v=$('#paper-viewport');if(v){holdSelectionScroll(v,()=>highlightTool);v.onscroll=()=>{if(!followFrame)followFrame=requestAnimationFrame(()=>{followFrame=0;followPaperScroll()})}}}$('.desk-back-home')?.addEventListener('click',e=>{if(e.button!==0||e.metaKey||e.ctrlKey||e.shiftKey||e.altKey)return;e.preventDefault();leaveDesk()});const m=$('#messages');m.scrollTop=chatScroll===null?m.scrollHeight:chatScroll;m.onscroll=()=>{chatScroll=m.scrollTop;if(m.scrollHeight-m.scrollTop-m.clientHeight<60){unreadMessages=false;$('#new-messages').hidden=true}};$('#new-messages').onclick=()=>{m.scrollTop=m.scrollHeight};$('#chat-form').onsubmit=e=>{e.preventDefault();sendMessage()};$('#message-input').oninput=e=>draft=e.target.value;$('#message-input').onkeydown=e=>{if(e.key==='Enter'&&!e.shiftKey&&!e.isComposing){e.preventDefault();sendMessage()}};$$('[data-prompt]').forEach(b=>b.onclick=()=>{draft=b.dataset.prompt;sendMessage()});$('#notes-editor')?.addEventListener('input',e=>{work.notes=e.target.value;markDirty()});$('#retry-notes')?.addEventListener('click',loadNotes);$('#retry-annotations')?.addEventListener('click',loadAnnotations);$$('[data-retry-page]').forEach(b=>b.onclick=()=>loadPageText(b.dataset.retryPage));$$('[data-retry-viewer]').forEach(b=>b.onclick=()=>{viewerFailed.delete(b.dataset.retryViewer);render()});$('#save-changes').onclick=saveChanges;$$('[data-citation]').forEach(b=>b.onclick=()=>showCitation(b.dataset.turn,b.dataset.citation));$$('[data-source-filter]').forEach(b=>b.onclick=()=>{docFilter=b.dataset.sourceFilter;if(docFilter==='cited'&&!tempCitations.some(c=>c.docId===activeDocId)&&tempCitations.length){activeDocId=tempCitations[0].docId;setActiveView()}render()});$$('[data-source]').forEach(b=>b.onclick=()=>{activeDocId=b.dataset.source;currentPage=tempCitations.find(c=>c.docId===activeDocId)?.page||1;setActiveView();render()});$$('[data-zoom]').forEach(b=>b.onclick=()=>applyZoom(zoom+Number(b.dataset.zoom)));$('#zoom-reset').onclick=()=>applyZoom(100);bindZoomGestures();$$('[data-layout]').forEach(b=>b.onclick=()=>{landscape=b.dataset.layout==='landscape';updatePreviewSettings()});$$('[data-page]').forEach(b=>b.onclick=()=>{currentPage=Math.max(1,Math.min(activeDoc()?.pages||1,currentPage+Number(b.dataset.page)));render()});$$('button[data-pane]').forEach(b=>b.onclick=()=>{mobilePane=b.dataset.pane;render()});$('#highlight-tool').onpointerdown=e=>e.preventDefault();$('#highlight-tool').onclick=()=>{highlightTool=!highlightTool;if(highlightTool)statusMessage='';if(highlightTool&&window.getSelection()?.toString()){$('#highlight-tool').classList.add('active');captureHighlight();return}render()};if($('#keep-citations'))$('#keep-citations').onclick=keepPicker;$('#paper')?.addEventListener('pointerup',captureHighlight);$('#paper')?.addEventListener('keyup',e=>{if(e.key==='Shift')captureHighlight()});$$('[data-delete-annotation]').forEach(b=>b.onclick=()=>deleteHighlight(b.dataset.deleteAnnotation));$$('[data-annotation]').forEach(b=>b.onclick=()=>openAnnotation(b.dataset.annotation));$$('[data-share-notes]').forEach(b=>b.onclick=()=>shareModal('notes'));$$('[data-share]').forEach(b=>b.onclick=()=>shareModal('chat'));$$('[data-collaborate]').forEach(b=>b.onclick=collaborateModal);$$('[data-delete-conversation]').forEach(b=>b.onclick=()=>{dxClosePop();confirmDeleteConversation()});bindDx();}
// `other` is set only by "answer the other way": the same words again, as a new question; the composer's draft is left alone.
async function sendMessage(other){const again=other&&typeof other.text==='string'?other:null,mode=again?.mode,held=draft,text=(again?again.text:draft).trim();if(!text||isAsking())return;if(outOf('questions')){notifyLimit('questions');return}
 // One id per question, kept until it is answered here: asking the same question again in this conversation (after a failure,
 // a Stop, or leaving) reuses it (the ask machine's retry key), so the server answers and charges it once.
 const where=workKey(),epoch=deskEpoch;
 if(!askTo({t:'send',text,where,mode,id:'q-'+uid().replace(/-/g,'')}))return;
 const id=ask.question.id;askController=new AbortController();draft=again?held:'';
 const question={role:'user',name:directory[0].name,text,time:clock(),citations:[]};appendMessage(question);
 const input=$('#message-input');input.value=draft;input.disabled=true;showSend();showThinking();let result;
 // Only the question still being asked may draw: a late piece from a conversation already left changes nothing.
 const ended=()=>{if(askingNow(id)){hideThinking();askController=null;return true}return false};
 try{result=await window.CitelyAPI.ask(scopeDocs().filter(d=>d.status==='Ready').map(d=>d.id),text,{onDelta:t=>{if(askTo({t:'delta',id,text:t}))showDraft(t)},onReset:()=>{if(askingNow(id))draftReset()},questionId:id,signal:askController.signal,conversationId:conversationId(),mode,onStoppable:()=>{if(askTo({t:'stoppable',id}))showSend()}})}
 catch(e){
  // Not answered: the question goes back to the box (not left in the conversation to be sent twice).
  const partial=askingNow(id)?ask.partial:'',stoppedRun=askingNow(id)&&ask.stop==='stopping';
  if(epoch===deskEpoch){work.messages=work.messages.filter(m=>m!==question);if(!again)draft=text}
  let outcome={t:'failed',id};
  if(e?.isCancelled){outcome={t:'cancelled',id};notifyStatus(stoppedRun?'Stopped. The pages already read are counted; asking again starts the calculation over.':'Stopped. Asking the same question again shows its answer without counting it twice.')}
  else if(e?.refusal){outcome={t:'refused',id,...refuseQuestion(e,epoch===deskEpoch?partial:'')};void refreshUsage()}
  // Too large to run (a calculation over the page, size or plan limit): said at once, and the reason stays under the box until
  // the next question (where an older server sends no allowance, there is no note under the box: the toast is all there is).
  else if(e?.status===413){toast(e.detail||e.message);outcome={t:'refused',id,notice:e.detail||e.message,cut:null}}
  else if(e?.limit){await refreshUsage();notifyLimit(e.limit.startsWith('question')?'questions':'uploads',e.message)}else fail(e);
  // The question settles only after its effects, as it always has: the working indicator stays until then.
  if(ended())askTo(outcome);
  render();return}
 if(ended())askTo({t:'answered',id});
 render();
 if(epoch!==deskEpoch){toast('The answer arrived after you left that conversation. Ask it there again to see it; it is not counted twice.');return}
 // The server saved the answer as a turn of this conversation: nothing to save here. Ids follow that turn, as on reload.
 if(result.turn_id)question.id=result.turn_id+'-question';
 const c=mapCitations(result.sources,desk.id);appendMessage({id:result.turn_id||undefined,role:'assistant',name:'Citely',text:result.answer,time:clock(),citations:c,strategy:result.strategy||'',question:text});tempCitations=c;activeMessageId=work.messages.at(-1).id;activeCitationId=null;docFilter=c.length?'cited':'all';if(c.length){activeDocId=c[0].docId;currentPage=c[0].page;setActiveView()}void refreshUsage();
 toast('Answer saved.');render()}
// While a question is being answered, the send button is Stop.
function sendButtonHTML(lim){return isAsking()?`<button class="send dx-send" type="button" data-stop-question ${ask.stop==='stopping'?'disabled aria-label="Stopping"':'aria-label="Stop answering"'}>${ms('stop')}</button>`:`<button class="send dx-send" aria-label="Send message" type="submit" ${lim||!draft.trim()?'disabled':''}>${ms('arrow_upward')}</button>`}
function showSend(){const b=$('.dx-send');if(b)b.outerHTML=sendButtonHTML(outOf('questions'))}
document.addEventListener('click',e=>{if(e.target.closest?.('[data-stop-question]'))void stopQuestion()});
// Stop: a whole-document run the server can stop is asked to stop (the work done is charged, the stream then ends); any other answer
// only stops being waited for, as before. A stop that did not go through can be pressed again; the run goes on meanwhile.
async function stopQuestion(){
 if(!isAsking())return;const id=ask.question.id;
 if(ask.stop==='none'){askController?.abort();return}
 if(!askTo({t:'stop',id}))return;showSend();
 try{await window.CitelyAPI.stopQuestion(id)}
 catch{if(askTo({t:'stop-failed',id})){showSend();toast('Stopping did not go through. Try again.')}}
}
// A Citely message that stays until the answer arrives, so a slow answer (the
// documents are long, or the answer is checked against the sources) never
// looks like nothing is happening. The wording moves on as time passes.
const THINKING=[[0,'Finding evidence in your sources…'],[7,'Reading the passages…'],[16,'Checking the answer against the sources…'],[40,'Still working. Long documents take a little longer…']];
let thinkingTimer=0;
function showThinking(){hideThinking();const region=$('#messages');if(!region)return;
 region.insertAdjacentHTML('beforeend',`<article class="m citely message assistant message-thinking" id="thinking" role="status" aria-live="polite">${CitelyChatBuddy.html('thinking')}<div class="body"><div class="who message-meta dx-who">Citely <span class="role">Assistant</span></div><div class="bubble md message-body"><span class="thinking-dots" aria-hidden="true"><i></i><i></i><i></i></span><span class="thinking-text">${THINKING[0][1]}</span>${CitelyChatBuddy.quips('thinking')}</div></div></article>`);
 region.scrollTop=region.scrollHeight;const t0=Date.now();
 thinkingTimer=setInterval(()=>{const el=$('#thinking .thinking-text');if(!el){hideThinking();return}const s=(Date.now()-t0)/1000;const line=[...THINKING].reverse().find(([from])=>s>=from)[1];if(el.textContent!==line)el.textContent=line},1000)}
function hideThinking(){clearInterval(thinkingTimer);thinkingTimer=0;$('#thinking')?.remove()}
// The answer as it is being written (checked, whole sentences, from the
// server's stream) shown in the same bubble. The final answer, with its
// citations, replaces it when it arrives.
// Where to scroll when an answer appears. One taller than the chat area starts at the TOP of the
// view, so the reader begins at its beginning (scrolling to the bottom left the first part, and
// the question, cut off above). One that fits follows the bottom, as before.
function followMessage(region,el){
 if(!region||!el)return;
 if(el.offsetHeight>region.clientHeight-24){region.scrollTop=Math.max(0,el.getBoundingClientRect().top-region.getBoundingClientRect().top+region.scrollTop-12);return}
 region.scrollTop=region.scrollHeight}
function showDraft(text){if(!$('#thinking'))showThinking();clearInterval(thinkingTimer);thinkingTimer=0;const box=$('#thinking'),body=box?.querySelector('.message-body');if(!body)return;
 const region=$('#messages'),atEnd=region&&region.scrollHeight-region.scrollTop-region.clientHeight<80;
 box.classList.add('message-drafting');box.setAttribute('aria-busy','true');
 body.innerHTML=`<div class="draft-text">${mdBlocks(esc(text))}</div><span class="thinking-dots" aria-hidden="true"><i></i><i></i><i></i></span><span class="sr-only">Citely is writing the answer.</span>`;
 if(atEnd)followMessage(region,box)}
function draftReset(){showThinking();const el=$('#thinking .thinking-text');if(el)el.textContent='Checking the answer against the sources…';clearInterval(thinkingTimer);thinkingTimer=0}
function appendMessage(m){m.id ||= uid();const region=$('#messages'),near=region.scrollHeight-region.scrollTop-region.clientHeight<100;work.messages.push(m);region.insertAdjacentHTML('beforeend',messageHTML(m,work.messages.length-1));if(near){followMessage(region,region.lastElementChild);chatScroll=region.scrollTop}else{unreadMessages=true;$('#new-messages').hidden=false}}
async function showCitation(turnId,citationId){
 const m=work.messages.find(m=>m.id===turnId),c=m?.citations.find(c=>c.citation_id===citationId);if(!c)return;
 const navigation=++citationNavigation;flashCitation();activeMessageId=m.id;activeCitationId=c.citation_id;tempCitations=m.citations;docFilter='cited';activeDocId=c.docId;currentPage=c.page;mobilePane='document';setActiveView();currentPage=c.page;statusMessage='';render();
 if(!pageCache.has(c.docId))await loadPageText(c.docId);
 if(navigation!==citationNavigation)return;
 if(pageGone.has(c.docId)){warnCitation(c);notifyStatus(SOURCE_GONE);render();return}
 // A spreadsheet or slide viewer places the citation by its cells or shape
 // (and says so itself if it can't); the text-offset check is for text views.
 const placedByAnchor=c.anchor?.format&&viewerKind(doc(c.docId))===c.anchor.format;
 if(!placedByAnchor&&!R.locatable(pageFor(c.docId,c.page),c)){warnCitation(c);notifyStatus('Precise passage location unavailable.');render();return}
 render();requestAnimationFrame(()=>{if(navigation!==citationNavigation)return;const target=document.getElementById('citation-'+encodeURIComponent(c.citation_id));scrollPaperTo(target,'center',matchMedia('(prefers-reduced-motion: reduce)').matches?'auto':'smooth');target?.focus({preventScroll:true})});
}

// Zoom (P4) changes what is already on screen: the desk is not redrawn and nothing is fetched. The point under the pointer
// (or the middle of the view) stays where it is.
function applyZoom(value,point){
 const next=Math.max(50,Math.min(180,Math.round(value))),paper=$('#paper'),view=$('#paper-viewport'),d=activeDoc();
 if(!d||!paper||!view||next===zoom)return;
 const box=view.getBoundingClientRect(),x=point?.x??box.left+box.width/2,y=point?.y??box.top+box.height/2,was=paper.getBoundingClientRect();
 const fx=was.width?(x-was.left)/was.width:0,fy=was.height?(y-was.top)/was.height:0;
 zoom=next;
 const kind=viewerKind(d),root=viewerRoots.get(d.id),scales=pagedViewer(kind);          // sheets and slides scale themselves
 if(!scales)paper.style.setProperty('--zoom',zoom/100);
 if(root&&paper.contains(root))viewerModule(d.id)?.setZoom?.(root,zoom/100);
 if(!scales){const now=paper.getBoundingClientRect();view.scrollLeft+=now.left+fx*now.width-x;view.scrollTop+=now.top+fy*now.height-y;ownScroll(view)}
 $$('.zoom-control output').forEach(o=>o.textContent=zoom+'%');
 annotationRecords[activeDocId]={...annotations(activeDocId),zoom};dirtyAnn.add(activeDocId);markDirty();
}
let pinchZoom=null,pinchTimer=0;
function bindZoomGestures(){
 // A trackpad pinch reaches the page as a wheel turn with Ctrl held.
 $('#paper-viewport')?.addEventListener('wheel',e=>{if(!e.ctrlKey&&!e.metaKey)return;e.preventDefault();
  pinchZoom=Math.max(50,Math.min(180,(pinchZoom??zoom)*Math.exp(-Math.max(-60,Math.min(60,e.deltaY))/200)));
  clearTimeout(pinchTimer);pinchTimer=setTimeout(()=>{pinchZoom=null},300);
  applyZoom(pinchZoom,{x:e.clientX,y:e.clientY})},{passive:false});
}
// The zoom keys are the document's only while you are on it: focus inside the document pane, or the pointer over it while you are
// not typing somewhere. Anywhere else they stay the browser's page zoom, which people who enlarge the page to read rely on.
const typingIn=el=>!!el?.matches?.('input,textarea,select,[contenteditable=""],[contenteditable="true"]');
const onDocument=e=>!!e.target.closest?.('#paper-viewport')||(!!$('#paper-viewport:hover')&&!typingIn(document.activeElement));
document.addEventListener('keydown',e=>{if(!deskId||$('#modal')?.open||!(e.metaKey||e.ctrlKey)||e.altKey||!$('#paper')||!onDocument(e))return;
 const step=e.key==='='||e.key==='+'?10:e.key==='-'?-10:e.key==='0'?0:null;if(step===null)return;
 e.preventDefault();applyZoom(step?zoom+step:100)});
function updatePreviewSettings(){if(!activeDoc())return;annotationRecords[activeDocId]={...annotations(activeDocId),layout:landscape?'landscape':'portrait',zoom};dirtyAnn.add(activeDocId);markDirty();render()}
async function addHighlight(value){if(savedAnnotations.some(a=>R.annotationKey(a)===R.annotationKey(value)))return false;const a=await window.CitelyAPI.createAnnotation(conversationId(),value);if(!savedAnnotations.some(x=>x.id===a.id))savedAnnotations.push(a);return true}

// The part of a citation's anchor an annotation stores; a slide citation must
// be narrowed to one shape or cell (it then has a quote) to be kept as one.
function keptAnchor(a){
 if(a?.format==='xlsx')return {format:'xlsx',sheet_name:a.sheet_name,sheet_index:a.sheet_index,range:a.range};
 if(a?.format==='pptx'&&a.quote)return {format:'pptx',slide_index:a.slide_index,shape_id:a.shape_id,row:a.row??null,col:a.col??null,quote:a.quote,...(Number.isInteger(a.offset)?{offset:a.offset}:{})};
 return null;
}
function keepPicker(){
 if(annotationBusy||!annotationsReady)return;
 const seen=new Set(),items=tempCitations.filter(c=>!seen.has(c.citation_id)&&seen.add(c.citation_id));
 const kept=c=>savedAnnotations.some(a=>a.kind==='citation'&&a.citation_id===c.citation_id);
 modal('Keep citations',`<form id="keep-form"><p class="modal-description">Choose the passages to keep. Kept citations stay in the Citations tab and on the Citations page.</p><label class="keep-all"><input type="checkbox" id="keep-all" checked> Select all</label><div class="keep-list">${items.map((c,i)=>{const done=kept(c),name=doc(c.docId)?.name||'Source';return `<label class="keep-item${done?' done':''}"><input type="checkbox" name="keep" value="${esc(c.citation_id)}" ${done?'disabled':'checked'}><span class="keep-n">${i+1}</span><span class="keep-t"><strong>${esc(name)} · ${esc(citeLong(c))}</strong><span>${esc((c.quote||c.content||'').slice(0,220))}</span>${done?'<small>Already kept</small>':''}</span></label>`}).join('')}</div><div class="leave-acts"><button type="button" class="btn" data-close>Cancel</button><button class="btn primary" id="keep-go">Keep</button></div></form>`);
 const boxes=()=>[...document.querySelectorAll('#keep-form input[name=keep]:not(:disabled)')],sync=()=>{const n=boxes().filter(b=>b.checked).length;$('#keep-go').textContent=n?`Keep ${n} ${n===1?'citation':'citations'}`:'Keep';$('#keep-go').disabled=!n;$('#keep-all').checked=n===boxes().length};
 boxes().forEach(b=>b.onchange=sync);$('#keep-all').onchange=e=>{boxes().forEach(b=>b.checked=e.target.checked);sync()};sync();
 $('#keep-form').onsubmit=e=>{e.preventDefault();const ids=new Set(boxes().filter(b=>b.checked).map(b=>b.value));closeModal();if(ids.size){dxTab='cites';void keepCitations(ids)}};
}
async function keepCitations(only){
 if(annotationBusy||!annotationsReady)return;annotationBusy=true;render();let added=0,existing=0,skipped=0,failed=0;
 try{for(const original of tempCitations.filter(c=>!only||only.has(c.citation_id))){const page=pageFor(original.docId,original.page),c=R.browserCitation(page,original);if(!R.locatable(page,c)){warnCitation(c);skipped++;continue}try{const made=await addHighlight({document_id:c.docId,workspace_id:currentSpace,kind:'citation',citation_id:c.citation_id,page_number:c.page,quote:page.text.slice(c.page_char_start,c.page_char_end),page_char_start:c.page_char_start,page_char_end:c.page_char_end,extraction_version:page.extraction_version,...(keptAnchor(c.anchor)?{anchor:keptAnchor(c.anchor)}:{})});made?added++:existing++}catch(e){failed++;annotationError=e.message}}
 notifyStatus(`${added} citations saved${existing?'; '+existing+' already saved':''}${skipped?'; '+skipped+' unavailable (no precise range)':''}${failed?'; '+failed+' failed: '+annotationError:''}.`);
 }finally{annotationBusy=false;render()}
}

async function captureHighlight(event){
 if(!highlightTool||annotationBusy||!annotationsReady)return;
 const selection=window.getSelection();
 if(!selection||selection.isCollapsed||!selection.rangeCount)return;
 const range=selection.getRangeAt(0);
 const node=range.startContainer.nodeType===1?range.startContainer:range.startContainer.parentElement;
 const originalHost=node.closest('[data-original-host]');
 const container=node.closest('[data-page-text]');
 if(event instanceof PointerEvent && !(originalHost||container)?.contains(event.target))return;
 if(originalHost)return captureOriginalHighlight(originalHost.dataset.documentId,range,selection);
 if(!container||!$('#paper-viewport').contains(container)){
  notifyStatus('Select text within one page.');
  return;
 }
 const offsets=R.rangeToPageOffsets(container,range);
 const id=container.dataset.documentId, pageNumber=Number(container.dataset.pageNumber);
 const page=pageFor(id,pageNumber);
 if(!page?.extraction_version){
  notifyStatus('This page has no stable extraction version. Reload the reader before highlighting.');
  return;
 }
 if(!offsets||page.text.slice(offsets.start,offsets.end)!==offsets.quote){
  notifyStatus('Select a continuous range within one page. Cross-page selections cannot be saved.');
  return;
 }
 if([...offsets.quote.trim()].length<2)return;

 // Extraction uses blank lines between paragraphs and single line breaks within a paragraph.
 const paragraphs=[];
 const separator=/\r?\n[ \t]*\r?\n(?:[ \t]*\r?\n)*/g;
 let start=offsets.start;
 for(const match of page.text.matchAll(separator)){
  if(match.index>=offsets.end)break;
  const end=match.index+match[0].length;
  if(end<=start)continue;
  if(start<match.index)paragraphs.push([start,match.index]);
  start=end;
 }
 if(start<offsets.end)paragraphs.push([start,offsets.end]);

 const workspace=currentSpace;
 let saved=0;
 annotationBusy=true;
 notifyStatus('Saving highlight…');
 try{
  for(const [from,to] of paragraphs){
   const quote=page.text.slice(from,to);
   if(!quote.trim())continue;
   const added=await addHighlight({
    document_id:id,workspace_id:workspace,kind:'manual-highlight',
    page_number:pageNumber,quote,page_char_start:from,page_char_end:to,
    extraction_version:page.extraction_version,
   });
   if(added)saved++;
  }
  selection.removeAllRanges();
  notifyStatus('Highlight saved.');
 }catch(e){
  const message=saved?'Some highlights were saved. The rest could not be saved: ':'Highlight not saved: ';
  notifyStatus(message+e.message+' Select the passage again to retry.');
 }finally{
  annotationBusy=false;
  if(saved)render();
  $$('[data-delete-annotation]').forEach(button=>button.disabled=false);
 }
}

function workspacePicker(){modal('Organizations & workspaces',`<p class="modal-description">A separate place for each kind of work.</p><div class="workspace-list">${catalog.orgs.map(o=>`<section><header><strong>${esc(o.name)}</strong><button class="text-button" data-newspace="${o.id}">+ Workspace</button></header>${o.spaces.map(w=>`<button class="workspace-option ${w.id===currentSpace?'chosen':''}" data-switch="${w.id}"><span>${ico('folder')}${esc(w.name)}</span><small>${w.docs.length} files ${w.id===currentSpace?'✓':''}</small></button>`).join('')}</section>`).join('')}</div><button class="button" id="create-org">+ Create organization</button><button class="button" id="account-signout">Sign out</button>`);$$('[data-switch]').forEach(b=>b.onclick=()=>{if(b.dataset.switch!==currentSpace){setGate({state:'open'});askTo({t:'clear'});uploadBatch=null;setAllow({type:'switch'});queueMicrotask(()=>void refreshUsage())}currentSpace=b.dataset.switch;personalLibraryUI.folderId=null;personalLibraryUI.selection.clear();personalLibraryUI.query='';$('#modal').close();render()});$$('[data-newspace]').forEach(b=>b.onclick=()=>workspaceForm('create',b.dataset.newspace));$('#create-org').onclick=()=>workspaceForm('org');$('#account-signout').onclick=()=>window.CitelyAPI.logout()}
function workspaceForm(type,orgId=organization().id){if(type==='org'&&window.CitelyAPI.orgs){orgCreateModal();return}const o=catalog.orgs.find(o=>o.id===orgId);modal(type==='rename'?'Rename workspace':type==='org'?'Create organization':'Create workspace',`<form id="name-form"><label class="field">${type==='org'?'Organization name':'Workspace name'}<input id="new-name" required maxlength="70" value="${type==='rename'?esc(space().name):''}" placeholder="${type==='org'?'Citely Labs':'Research, Product, or Personal'}"></label><p class="form-error" id="form-error"></p><button class="button primary">${type==='rename'?'Save name':'Create'}</button></form>`);$('#name-form').onsubmit=async e=>{e.preventDefault();if(e.target.dataset.busy)return;const name=$('#new-name').value.trim();if(!name)return;const duplicate=type==='org'?catalog.orgs.some(o=>o.name.toLowerCase()===name.toLowerCase()):o.spaces.some(w=>w.name.toLowerCase()===name.toLowerCase()&&(type!=='rename'||w.id!==currentSpace));if(duplicate){$('#form-error').textContent='That name is already used. Choose another.';return}const old=currentSpace;await catalogChange(e.target,{busyLabel:'Saving…',
  apply:()=>{if(type==='rename'){space().name=name;return {id:currentSpace}}const w={id:uid(),name:type==='org'?'Organization workspace':name,docs:[],folders:[]};if(type==='org')catalog.orgs.push({id:uid(),name,spaces:[w]});else o.spaces.push(w);currentSpace=w.id;personalLibraryUI.folderId=null;personalLibraryUI.selection.clear();return w},
  landed:(fresh,w)=>type==='rename'?spaceIn(fresh,w.id)?.name===name:!!spaceIn(fresh,w.id),
  server:w=>type==='rename'?window.CitelyAPI.renameSpace(w.id,name):window.CitelyAPI.createSpace(w.id,name),
  done:()=>{$('#modal').close();render();toast('Workspace saved.')},
  showError:m=>{currentSpace=old;$('#form-error').textContent=m}})}}
function folderModal(){const count=libraryUI().selection.size,id=uid();modal(count?'New folder with selection':'Create folder',`<form id="folder-form"><label class="field">Folder name<input id="folder-name" required maxlength="70" placeholder="What are you researching?"></label><p class="modal-description">${count?`${count} selected files will move into this folder.`:(ORG.active?'Group related documents to share with the organization.':'Group related documents so you can ask questions across them.')}</p><p class="form-error" id="folder-error"></p><button class="button primary">Create folder</button></form>`);$('#folder-form').onsubmit=async e=>{e.preventDefault();if(e.target.dataset.busy)return;const name=$('#folder-name').value.trim();if(!name)return;if(librarySpace().folders.some(f=>f.name.toLowerCase()===name.toLowerCase())){$('#folder-error').textContent='A folder with that name already exists.';return}const spaceId=librarySpace().id,chosen=librarySpace().docs.filter(d=>libraryUI().selection.has(d.id)).map(d=>d.id),folder={id,name};await catalogChange(e.target,{busyLabel:'Creating…',payload:folder,
  apply:()=>{librarySpace().folders.push(folder);librarySpace().docs.forEach(d=>{if(chosen.includes(d.id))d.folder=folder.id});return folder},
  landed:(fresh,f)=>!!spaceIn(fresh,spaceId)?.folders.some(x=>x.id===f.id),
  server:(f,workspace)=>window.CitelyAPI.createFolder(f.id,spaceId,name,chosen,workspace),
  done:()=>{libraryUI().selection.clear();libraryUI().folderId=null;$('#modal').close();newFolderId=folder.id;glideRows(chosen,null).then(()=>{render();setTimeout(()=>{newFolderId=null},1200)});toast('Folder created.')},
  showError:m=>{$('#folder-error').textContent=m}})}}
function moveModal(){modal('Move selected files',`<form id="move-form"><label class="field">Destination<select id="move-target"><option value="">All files (outside folders)</option>${librarySpace().folders.map(f=>`<option value="${f.id}">${esc(f.name)}</option>`).join('')}</select></label><p>${libraryUI().selection.size} documents selected.</p><p class="form-error" id="move-error"></p><button class="button primary">Move files</button></form>`);$('#move-form').onsubmit=async e=>{e.preventDefault();if(e.target.dataset.busy)return;const spaceId=librarySpace().id,f=$('#move-target').value||null,ids=[...libraryUI().selection];await catalogChange(e.target,{busyLabel:'Moving…',target:ids.join(','),
  apply:()=>{librarySpace().docs.forEach(d=>{if(libraryUI().selection.has(d.id))d.folder=f})},
  landed:fresh=>ids.every(id=>(spaceIn(fresh,spaceId)?.docs.find(d=>d.id===id)?.folder??null)===f),
  server:(_,workspace)=>window.CitelyAPI.moveDocuments(spaceId,f,ids,workspace),
  done:()=>{libraryUI().selection.clear();$('#modal').close();render();toast('Files moved.')},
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
  for(const w of catalog.orgs.flatMap(o=>o.spaces)){w.docs=w.docs.filter(d=>!succeeded.includes(d.id));for(const c of w.collections||[])c.documentIds=(c.documentIds||[]).filter(id=>!succeeded.includes(id))}
  for(const id of succeeded)personalLibraryUI.selection.delete(id);
  try{await saveCatalog()}catch(e){failed.push(['catalog',e.message])}
 }
 if(failed.length&&!succeeded.length){confirmButton.disabled=false;cancelButton.disabled=false;confirmButton.textContent=ids.length>1?'Delete documents':'Delete document';$('#delete-error').textContent=failed.map(([id,msg])=>(doc(id)?.name||id)+': '+msg).join('; ');return}
 $('#modal').close();render();void refreshUsage();
 if(failed.length)toast(`${succeeded.length} deleted. ${failed.length} could not be deleted: `+failed.map(([id,msg])=>(doc(id)?.name||id)+' — '+msg).join('; '));
 else toast(succeeded.length>1?`${succeeded.length} documents deleted.`:'Document deleted.');
}
function uploadModal(){
 const org=ORG.active;
 if(!org&&window.CitelyAPI.demo)return demoUploadModal();
 if(org&&orgUploadBlock()){toast(orgUploadBlock());return}
 if(!org&&outOf('uploads')){notifyLimit('uploads');return}
 const id=org?'org-upload-input':'upload-input';
 const extensions=org?'.pdf,.doc,.docx,.ppt,.pptx,.xls,.xlsx,.csv,.txt,.md,.json,.png,.jpg,.jpeg,.webp':'.pdf,.txt,.md,.csv,.json,.docx,.pptx,.xlsx,.png,.jpg,.jpeg,.webp';
 const add=org?files=>{if(files.length){$('#modal').close();void orgUpload(files)}}:addDocuments;
 modal('Add documents',`<p class="modal-description">${org?`Upload your sources to ${esc(curOrg().name)}.`:'Upload your sources to index them for grounded answers.'}</p>${org?(ORG.allow?allowUploadMeter(ORG.allow):'<p class="org-muted" role="status">The organization allowance could not be read.</p>'):uploadMeter()}<div class="rd"><div class="dz" id="dz"><span class="dzi">${RD.ico('upload')}</span><strong>Drop files here</strong><small>PDF, Word, PowerPoint, Excel, text or images</small><label class="btn sm primary">${RD.ico('plus')}Choose files<input type="file" multiple accept="${extensions}" id="${id}" hidden></label></div></div>${window.CitelyAPI.samples?'<section class="sample-picker" id="sample-picker" aria-labelledby="sample-title"><h3 id="sample-title">No file to hand? Try a sample</h3><div id="sample-list" role="status">Loading samples…</div></section>':''}<p class="form-error" id="upload-error"></p>`);
 $('#'+id).onchange=e=>add([...e.target.files]);
 const dz=$('#dz');
 dz.ondragover=e=>{e.preventDefault();dz.classList.add('over')};dz.ondragleave=()=>dz.classList.remove('over');
 dz.ondrop=e=>{e.preventDefault();dz.classList.remove('over');const files=[...(e.dataTransfer?.files||[])];if(files.length)add(files)};
 if(window.CitelyAPI.samples)void loadSamples(add);
}
// Samples the admin offers, grouped by type. Using one is an upload: it
// counts toward the upload limit and appears as a row like any file.
const SAMPLE_KINDS={PDF:'PDF',DOCX:'Word',PPTX:'PowerPoint',XLSX:'Excel'};
async function loadSamples(add){const list=$('#sample-list');try{const groups=await window.CitelyAPI.samples();if(!list.isConnected)return;if(!groups.length){$('#sample-picker')?.remove();return}const have=new Set(librarySpace().docs.map(d=>d.name));list.removeAttribute('role');list.innerHTML=groups.map(g=>`<div class="sample-group"><span class="sample-kind">${esc(SAMPLE_KINDS[g.kind]||g.kind)}</span>${g.items.map(x=>`<button class="sample-choice" data-sample="${esc(x.id)}">${ico('file')}<span class="sample-name">${esc(x.name)}<small>${esc(x.filename)} · ${sizeText(x.bytes)}${have.has(x.filename)?' · already in this workspace':''}</small></span>${ico('plus')}</button>`).join('')}</div>`).join('');const all=groups.flatMap(g=>g.items);$$('[data-sample]').forEach(b=>b.onclick=()=>{const x=all.find(i=>i.id===b.dataset.sample);if(x)add([{sampleId:x.id,name:x.filename,size:x.bytes}])})}catch(e){if(list.isConnected)list.textContent='Samples couldn’t load: '+e.message}}
function demoUploadModal(){
 const choices=window.CitelyAPI.demo.choices();
 modal('Add documents',`<p class="modal-description">Try the upload workflow with a prepared original file. Processing is simulated locally; no personal files are uploaded.</p><div class="demo-upload-list">${choices.map(d=>`<button class="button" data-sample-file="${esc(d.id)}">${ico('file')}<span>${esc(d.name)}</span>${ico('plus')}</button>`).join('')||'<p>All sample files are in your library. Delete one or reset the demo to try again.</p>'}</div><p id="upload-error" class="form-error" role="status"></p>`);
 $$('[data-sample-file]').forEach(b=>b.onclick=async()=>{b.disabled=true;try{const file=await window.CitelyAPI.demo.file(b.dataset.sampleFile);await addDocuments([file])}catch(e){$('#upload-error').textContent=e.message;b.disabled=false}});
}
function notifyLimit(kind,message){const text=message||limitText(kind);toast(text);statusMessage=text;const hint=$('#highlight-hint');if(hint)hint.textContent=text}
async function addDocuments(files,intoFolder){const left=allowance('uploads');if(left){if(left.remaining<=0){notifyLimit('uploads');return}if(files.length>left.remaining){toast(`You can upload ${left.remaining} more ${left.remaining===1?'document':'documents'} in this demo, so only the first ${left.remaining===1?'one':left.remaining} will be added.`);files=[...files].slice(0,left.remaining)}}const target=space(),folder=intoFolder!==undefined?intoFolder:personalLibraryUI.folderId,collection=collections().find(c=>c.id===personalLibraryUI.collectionId);$('#modal').close();const rows=[];uploadBatch=files.length>1?rows:null;for(const file of files){const d={id:uid(),name:file.name,size:sizeText(file.size),pages:0,kind:'document',folder,status:'Queued',added:'Just now'};target.docs.push(d);rows.push(d);if(collection)(collection.documentIds??=[]).push(d.id);window.CitelyAPI.pendingFiles.set(d.id,file);patchUploadRow(d,target.id);void processUpload(d,file,target.id);}}
async function bundleFor(w){const records={};const ids=[...w.docs.map(d=>d.id),...w.folders.map(f=>f.id)];await Promise.all(ids.map(async id=>{const v=await readRecord('chat:'+w.id+':'+id);if(v){const note=await window.CitelyAPI.note(w.id+':'+id);records['chat:'+id]={...v,notes:note.content,annotations:await window.CitelyAPI.annotations(w.id+':'+id)}}}));await Promise.all(w.docs.map(async d=>{const v=await readRecord('annotation:'+d.id);if(v)records['annotation:'+d.id]=v}));return {format:'citely-workspace-v1',exportedAt:new Date().toISOString(),workspace:{...clone(w),collections:(w.collections||[]).map(c=>({...clone(c),documentIds:(c.documentIds||[]).filter(id=>w.docs.some(d=>d.id===id))}))},records,notice:'Contains document metadata, notes, conversations, and annotations. Original PDF bytes are not included.'}}
function download(name,text,type='text/plain'){const u=URL.createObjectURL(new Blob([text],{type})),a=document.createElement('a');a.href=u;a.download=name;a.click();setTimeout(()=>URL.revokeObjectURL(u),1000)}
function manageWorkspace(){modal('Copy or export workspace',`<p class="modal-description">Keep your folder structure, conversations, notes, and saved highlights. Exports remain private until you share them.</p><div class="action-menu"><button id="copy-workspace">${ico('copy')}Copy to another workspace</button><button id="export-workspace">${ico('download')}Download workspace bundle (.json)</button><label class="import-action">${ico('upload')}Import a workspace bundle<input type="file" id="import-workspace" accept="application/json,.json"></label></div><p class="fine-print">The bundle contains document metadata, not original PDF files. Team membership and sharing access are not copied.</p><p id="bundle-status" class="modal-description" role="status"></p>`);$('#copy-workspace').onclick=()=>copyModal();$('#export-workspace').onclick=async()=>{const b=$('#export-workspace');b.disabled=true;$('#bundle-status').textContent='Preparing your workspace…';try{const bundle=await bundleFor(space());download('citely-workspace.json',JSON.stringify(bundle,null,2),'application/json');$('#bundle-status').textContent='Workspace exported.'}catch(e){$('#bundle-status').textContent=e.message}finally{b.disabled=false}};$('#import-workspace').onchange=async e=>{const f=e.target.files[0];if(!f)return;try{if(f.size>5000000)throw Error('This bundle is too large. Maximum 5 MB.');const bundle=JSON.parse(await f.text());validateBundle(bundle);copyModal(bundle)}catch(e){$('#bundle-status').textContent=e.message}}}
function validateBundle(b){if(b?.workspace?.collections!==undefined&&(!Array.isArray(b.workspace.collections)||b.workspace.collections.length>200||!b.workspace.collections.every(c=>c&&typeof c.id==='string'&&typeof c.name==='string'&&Array.isArray(c.documentIds)&&c.documentIds.every(id=>typeof id==='string'))))throw Error('The bundle contains invalid collections.');if(b?.format!=='citely-workspace-v1'||!b.workspace||!Array.isArray(b.workspace.docs)||!Array.isArray(b.workspace.folders)||b.workspace.docs.length>200||b.workspace.folders.length>100||typeof b.workspace.name!=='string'||typeof b.records!=='object')throw Error('This is not a supported Citely workspace bundle.');if(!b.workspace.docs.every(d=>typeof d.id==='string'&&typeof d.name==='string'&&Number.isInteger(d.pages)&&d.pages>0)||!b.workspace.folders.every(f=>typeof f.id==='string'&&typeof f.name==='string'))throw Error('The bundle contains invalid files or folders.');for(const [key,v] of Object.entries(b.records)){if(key.startsWith('chat:')&&(!Array.isArray(v.messages)||typeof v.notes!=='string'||!v.messages.every(m=>typeof m.text==='string'&&typeof m.name==='string'&&Array.isArray(m.citations))))throw Error('The bundle contains invalid conversations.');if(key.startsWith('annotation:')&&(!Array.isArray(v.marks)||!v.marks.every(m=>typeof m.quote==='string'&&typeof m.passage==='string'&&Number.isInteger(m.page))))throw Error('The bundle contains invalid annotations.')}}
function copyModal(imported=null){modal(imported?'Import workspace':'Copy workspace',`<form id="copy-form"><label class="field">Destination<select id="copy-destination"><option value="new">Create a new workspace</option>${allSpaces().filter(w=>w.id!==currentSpace||imported).map(w=>`<option value="${w.id}">${esc(w.orgName)} / ${esc(w.name)}</option>`).join('')}</select></label><label class="field" id="copy-name-field">New workspace name<input id="copy-name" maxlength="70" value="${esc((imported?.workspace.name||space().name)+' — copy')}"></label><p class="modal-description">${imported?'Import':'Copy'} files and folders with new identities. Source highlights remain shared across your workspaces.</p><p id="copy-status" role="status" class="form-error"></p><button class="button primary" id="copy-submit">${imported?'Import':'Copy'} workspace</button></form>`);$('#copy-destination').onchange=e=>$('#copy-name-field').hidden=e.target.value!=='new';$('#copy-form').onsubmit=async e=>{e.preventDefault();const target=$('#copy-destination').value,name=$('#copy-name').value.trim();if(target==='new'&&!name)return;$('#copy-submit').disabled=true;$('#copy-status').textContent='Preparing the copy…';try{const bundle=imported||await bundleFor(space());validateBundle(bundle);const w=await copyBundle(bundle,target,name);$('#modal').close();currentSpace=w.id;personalLibraryUI.folderId=null;personalLibraryUI.selection.clear();personalLibraryUI.query='';render();toast('Workspace copied. Source highlights remain shared.')}catch(e){$('#copy-status').textContent=e.message;$('#copy-submit').disabled=false}}}
async function copyBundle(bundle,target,name){const before=clone(catalog);if(catalogMode!=='server'){const fresh=await readRecord('catalog');if(fresh)catalog=fresh}let destination=target==='new'?{id:uid(),name,docs:[],folders:[]}:allSpaces().find(w=>w.id===target);if(!destination)throw Error('The destination workspace no longer exists.');if(target==='new'){if(organization().spaces.some(w=>w.name.toLowerCase()===name.toLowerCase()))throw Error('A workspace with that name already exists.');organization().spaces.push(destination)}else destination=catalog.orgs.flatMap(o=>o.spaces).find(w=>w.id===target);const owned=new Set((await window.CitelyAPI.documents()).map(d=>d.id));if(bundle.workspace.docs.some(d=>!owned.has(d.id)))throw Error('Upload the original documents to this account before importing their workspace.');const map=new Map([...bundle.workspace.docs.map(x=>[x.id,x.id]),...bundle.workspace.folders.map(x=>[x.id,uid()])]);const newFolders=bundle.workspace.folders.map(f=>({...clone(f),id:map.get(f.id),name:destination.folders.some(a=>a.name===f.name)?f.name+' — copy':f.name}));const newDocs=bundle.workspace.docs.map(d=>({...clone(d),id:map.get(d.id),folder:map.get(d.folder)||null}));try{for(const [key,v] of Object.entries(bundle.records)){const id=key.slice(key.indexOf(':')+1),newId=map.get(id);if(!newId)continue;const value=clone(v);if(key.startsWith('chat:')){value.members=[directory[0]];value.invites=[];value.access='private';value.messages.forEach(m=>{m.citations=(m.citations||[]).map(c=>({...c,docId:map.get(c.docId)})).filter(c=>c.docId)});await writeRecord('chat:'+destination.id+':'+newId,value)}else if(key.startsWith('annotation:')){if(await readRecord('annotation:'+newId))continue;value.marks.forEach(m=>m.id=uid());await writeRecord('annotation:'+newId,value)}}const newCollections=(bundle.workspace.collections||[]).map(c=>({...clone(c),id:uid(),documentIds:(c.documentIds||[]).filter(id=>newDocs.some(d=>d.id===id))}));destination.folders.push(...newFolders);destination.docs.push(...newDocs);(destination.collections||=[]).push(...newCollections);
  if(catalogMode==='server')await window.CitelyAPI.importBundle({new_space:target==='new'?{id:destination.id,name:destination.name}:null,target_space_id:target==='new'?null:destination.id,folders:newFolders.map(f=>({id:f.id,name:f.name})),collections:newCollections.map(c=>({id:c.id,name:c.name,document_ids:c.documentIds})),placements:newDocs.map(d=>({document_id:d.id,folder_id:d.folder}))});else await saveCatalog();return destination}catch(e){catalog=before;throw e}}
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
function collaborateModal(){comingSoon('collab')}
function exportChatModal(){modal('Export this working session',`<p class="modal-description">Take your conversation and notes with you.</p><div class="action-menu"><button id="export-transcript">${ico('chat')}Chat transcript (.md)</button><button id="export-notes">${ico('note')}Notes & highlights (.md)</button><button id="export-session">${ico('download')}Full session (.json)</button></div><p class="fine-print">Exports include unsaved edits. PDF bytes are not included.</p>`,'EXPORT');$('#export-transcript').onclick=()=>download('citely-chat.md',transcript());$('#export-notes').onclick=()=>download('citely-notes.md',notesText());$('#export-session').onclick=()=>download('citely-session.json',sessionJson(),'application/json')}
function notesText(){return '# '+desk.name+' — Notes\n\n## Working notes\n\n'+(work.notes||'_Empty_')+'\n\n## Saved notes\n'+(savedNotes().map(n=>'\n### '+n.title+'\n\n'+n.body+(n.cite?'\n\n_'+(doc(n.cite.docId)?.name||'Source')+' · '+n.cite.label+'_':'')).join('\n')||'\n_None_')+'\n\n## Saved passages\n'+scopeDocs().map(d=>[d.id,annotations(d.id)]).flatMap(([id,a])=>a.marks.map(m=>'\n> '+m.quote+'\n\n'+(doc(id)?.name||'Source')+' · page '+m.page)).join('\n')}
let sharingType='chat',sharingAccess='private';
function shareModal(type){comingSoon(type==='notes'?'notes':'share')}
// Browsers this account trusted to skip the emailed sign-in code, with
// "Sign out everywhere" (every device signed out, every trust forgotten).
async function trustedBrowsersModal(){
 const day=d=>new Date(d).toLocaleDateString([],{day:'numeric',month:'short',year:'numeric'});
 modal('Trusted browsers','<p role="status">Loading…</p>','ACCOUNT');
 let items;try{items=await window.CitelyAPI.trustedBrowsers()}catch(e){modal('Trusted browsers',`<p role="alert">${esc(e.message)}</p>`,'ACCOUNT');return}
 modal('Trusted browsers',`<p class="modal-description">These browsers skip the emailed sign-in code until the date shown.</p>${items.length?`<div class="trusted-list">${items.map(b=>`<div class="trusted-row"><span><strong>${esc(b.label||'Browser')}</strong><small>Trusted ${day(b.created_at)} · until ${day(b.expires_at)}${b.last_used_at?' · last used '+day(b.last_used_at):''}</small></span><button class="text-button" data-untrust="${esc(b.id)}">Remove</button></div>`).join('')}</div>`:'<p class="modal-description">No browser is trusted. You’ll get a code each time you sign in.</p>'}<div class="inline-actions"><button class="button primary destructive" id="signout-all">Sign out everywhere</button></div><p class="fine-print">Signs you out on every device, including this one, and forgets every trusted browser.</p>`,'ACCOUNT');
 $$('[data-untrust]').forEach(b=>b.onclick=async()=>{b.disabled=true;try{await window.CitelyAPI.removeTrustedBrowser(b.dataset.untrust);toast('Browser removed.');trustedBrowsersModal()}catch(e){b.disabled=false;toast(e.message)}});
 $('#signout-all').onclick=async()=>{if(!confirm('Sign out on every device and forget every trusted browser?'))return;$('#signout-all').disabled=true;try{await window.CitelyAPI.signOutEverywhere()}catch(e){$('#signout-all').disabled=false;toast(e.message)}};
}
function tourModal(step){const steps=[['Collect your sources','Select related documents and choose New folder with selection.'],['Ask across the folder','Open the folder’s chat workspace. Only cited files appear in the source strip.'],['Keep the good parts','Add an answer to notes, keep a highlighted passage, and save changes.']];modal('From files to understanding',`<div class="tour-slide"><span>0${step+1} / 03</span><h2>${steps[step][0]}</h2><p>${steps[step][1]}</p><div class="tour-progress">${steps.map((_,i)=>`<i class="${i===step?'active':''}"></i>`).join('')}</div></div><button class="button primary" id="tour-next">${step===2?'Explore your files':'Next step →'}</button><p class="fine-print">Collect sources, ask questions, and save the evidence.</p>`);$('#tour-next').onclick=()=>{if(step<2)tourModal(step+1);else{$('#modal').close();personalLibraryUI.view='home';render()}}}
window.addEventListener('beforeunload',e=>{if(dirty&&!leavingConfirmed){e.preventDefault();e.returnValue=''}});
window.addEventListener('keydown',e=>{if((e.metaKey||e.ctrlKey)&&e.key.toLowerCase()==='s'&&deskId&&!guest){e.preventDefault();saveChanges()}if((e.metaKey||e.ctrlKey)&&e.key.toLowerCase()==='a'&&!deskId&&!ORG.reading&&['home','overview'].includes(libraryUI().view)&&!['INPUT','TEXTAREA'].includes(document.activeElement?.tagName)&&!$('#modal').open){e.preventDefault();libraryUI().selection=new Set(placeDocs().filter(d=>!ORG.active||d.status==='Ready').map(d=>d.id));render()}});
function mapCitations(sources,fallback){return R.uniqueCitations(sources.map((c,i)=>({...c,evidence_role:c.evidence_role||'legacy-context',offset_unit:c.offset_unit||'codepoint',docId:c.document_id||c.docId||fallback,page:Number(c.page)||Number(c.page_number)||1,citation_id:c.citation_id||'legacy-'+(c.document_id||c.docId||fallback)+'-'+(c.page||1)+'-'+(c.chunk_id??i)})));}

// A row that still holds a job asks the server how that job ended (the server keeps jobs): finished means the row
// becomes that document, so it is never listed twice; failed shows why. A job the server no longer knows is failed.
async function resolvePendingUploads(){for(const w of catalog.orgs.flatMap(o=>o.spaces))for(const d of w.docs){if(!d.jobId)continue;let job;try{job=await window.CitelyAPI.job(d.jobId,w.workspace_id||null)}catch(e){if(e?.status===404){d.status='Failed';d.uploadError='The server no longer knows this upload. Upload it again.'}continue}if(job.status==='succeeded'&&job.result?.document_id){const key=d.id;Object.assign(d,{id:job.result.document_id,pages:job.result.pages||d.pages,status:'Ready',uploadError:''});delete d.jobId;delete d.uploadNote;for(const c of w.collections||[])c.documentIds=(c.documentIds||[]).map(id=>id===key?d.id:id)}else if(job.status==='failed'){d.status='Failed';d.uploadError=job.error||'The upload failed.'}}}
// Every space is listed in its own workspace once the catalog is known: the personal list (no header) and one list per team
// workspace the catalog shows. `personal` is the personal list when it was already asked for.
async function listAllDocuments(personal){const teams=[...new Set(allSpaces().map(w=>w.workspace_id).filter(Boolean))];return (await Promise.all([personal||window.CitelyAPI.documents(null),...teams.map(t=>window.CitelyAPI.documents(t))])).flat()}
async function syncDocuments(pending){await resolvePendingUploads();const documents=await listAllDocuments(pending),owned=new Map(documents.map(d=>[d.id,d])),seen=new Set();for(const d of documents){originalInfo.set(d.id,{has:!!d.has_original,compatible:d.original_compatible!==false});categoryStates.set(d.id,d.category_state)}for(const w of catalog.orgs.flatMap(o=>o.spaces)){if(catalogMode!=='server')w.docs=w.docs.filter(d=>owned.has(d.id)||d.jobId);for(const d of w.docs){const real=owned.get(d.id);if(!real)continue;Object.assign(d,{name:real.filename,pages:real.pages||1,status:'Ready',ingestedAt:real.ingested_at});categoryStates.set(d.id,real.category_state);autoCategory(d,real.category_label);seen.add(d.id)}}const target=space();for(const d of documents){if(!seen.has(d.id)&&catalogMode!=='server'){const entry={id:d.id,name:d.filename,ingestedAt:d.ingested_at,pages:d.pages||1,size:'—',kind:'document',status:'Ready',folder:null,added:new Date(d.ingested_at).toLocaleDateString()};autoCategory(entry,d.category_label);target.docs.push(entry)}}await saveCatalog();}
// The rows of the last multi-file pick: if a limit refused some of them, one line says which were added and which not, and why.
let uploadBatch=null;
function uploadSummaryHTML(){
 if(!uploadBatch||uploadBatch.some(d=>['Queued','Processing'].includes(d.status)))return '';
 const added=uploadBatch.filter(d=>d.status==='Ready');
 const refused=uploadBatch.filter(d=>d.status==='Not added'||d.status==='Failed');
 if(!refused.length)return '';
 return `<div class="upload-summary" data-key="upload-summary" role="status">${ico('info')}<div><strong>${added.length} ${added.length===1?'file':'files'} added. ${refused.length} not added.</strong>${added.length?`<p>Added: ${added.map(d=>esc(d.name)).join(', ')}</p>`:''}<ul>${refused.map(d=>`<li><b>${esc(d.name)}</b>: ${esc(d.uploadError)}</li>`).join('')}</ul><p>Files refused by limits do not count toward your allowance.</p></div><button class="icon-button" type="button" data-dismiss-summary aria-label="Dismiss this summary">${ico('close')}</button></div>`}
const uploadControllers=new Map();let uploadSpace=null,uploadsStopped=false;
function stopUploadChecks(){uploadsStopped=true;for(const c of uploadControllers.values())c.abort();uploadControllers.clear()}
window.addEventListener('pagehide',stopUploadChecks);window.addEventListener('rag:signed-out',stopUploadChecks);
// Restored by Back (the back-forward cache): the checks stopped by pagehide start again for every upload still under way.
window.addEventListener('pageshow',e=>{if(!e.persisted)return;uploadsStopped=false;uploadSpace=null;syncUploadScope()});
function syncUploadScope(){
 if(uploadSpace===currentSpace||uploadsStopped)return;
 for(const c of uploadControllers.values())c.abort();uploadControllers.clear();uploadSpace=currentSpace;
 // A row under way either has its job (check on it) or still holds its file because the first request was cut off before
 // the server answered (send it again: the row's own id makes the resend find a job that was made meanwhile).
 queueMicrotask(()=>{if(uploadsStopped)return;for(const d of space().docs){if(!['Queued','Processing'].includes(d.status))continue;const file=window.CitelyAPI.pendingFiles.get(d.id);if(d.jobId||file)void processUpload(d,d.jobId?null:file,currentSpace)}});
}
function patchUploadRow(d,spaceId,previousId=d.id){
 if(previousId!==d.id&&personalLibraryUI.selection.delete(previousId))personalLibraryUI.selection.add(d.id);
 if(previousId!==d.id&&thumbs.has(previousId)){thumbs.set(d.id,thumbs.get(previousId));thumbs.delete(previousId)}
 if(uploadsStopped||currentSpace!==spaceId||deskId||!['home','overview'].includes(personalLibraryUI.view))return;
 render();
 let live=$('#upload-status-live');if(!live){live=document.createElement('span');live.id='upload-status-live';live.setAttribute('role','status');live.setAttribute('aria-live','polite');live.className='upload-announcement';document.body.append(live);}
 live.textContent=d.name+': '+(d.uploadError||d.uploadNote||d.status);
}
async function processUpload(d,file,spaceId=currentSpace){
 if(uploadControllers.has(d.id)||uploadsStopped||spaceId!==currentSpace)return;
 const key=d.id,controller=new AbortController(),teamId=spaceIn(catalog,spaceId)?.workspace_id||null;uploadControllers.set(key,controller);   // the workspace this upload belongs to, for its job too, if the person switches meanwhile
 d.uploadError='';if(d.status==='Not added')d.status='Queued';
 const active=()=>!controller.signal.aborted&&!uploadsStopped&&currentSpace===spaceId;
 // The collections this row is in are named with the upload: the server adds the document to them in the step that makes it ready.
 let collectionIds=catalogMode==='server'?(spaceIn(catalog,spaceId)?.collections||[]).filter(c=>(c.documentIds||[]).includes(key)).map(c=>c.id):[];
 let ready=false;   // once the server has the document, a later failure (saving this list) never makes it Failed
 try{
  // The row's own id doubles as the upload's id, so a resend after a timeout
  // finds the job the server already has instead of ingesting twice.
  let job=d.jobId?{job_id:d.jobId,status:d.status==='Processing'?'running':'queued'}:await (file?.sampleId?window.CitelyAPI.startSample(file.sampleId,controller.signal,d.id,note=>{if(active()){d.uploadNote=note;patchUploadRow(d,spaceId)}},teamId,collectionIds):window.CitelyAPI.startUpload(file,controller.signal,d.id,note=>{if(active()){d.uploadNote=note;patchUploadRow(d,spaceId)}},catalogMode==='server'?{spaceId,folderId:d.folder??null,collectionIds}:undefined,teamId));
  delete d.uploadNote;
  if(!active())return;
  // Saving the job id only lets a reload find the job again: if that save fails, the upload goes on (the next save
  // carries the id) rather than stopping while the server keeps working on it.
  d.jobId=job.job_id;if(allow.phase!=='legacy')void refreshUsage();
  try{await saveCatalog()}catch(saveError){d.uploadNote='Uploading. This list will be saved again shortly ('+saveError.message+').';patchUploadRow(d,spaceId)}
  const result=await window.CitelyAPI.pollUpload(job,{signal:controller.signal,workspace:teamId,
   onStatus:job=>{if(!active())return;d.status=job.status==='queued'?'Queued':job.status==='failed'?'Failed':job.status==='succeeded'?'Ready':'Processing';patchUploadRow(d,spaceId);},
   onError:message=>{if(active()){d.uploadError=message;patchUploadRow(d,spaceId);}}});
  if(!active())return;
  window.CitelyAPI.pendingFiles.delete(key);Object.assign(d,{id:result.document_id,pages:result.pages,status:'Ready',uploadError:''});autoCategory(d,result.category_label);delete d.jobId;ready=true;
  for(const c of spaceIn(catalog,spaceId)?.collections||[])c.documentIds=(c.documentIds||[]).map(id=>id===key?d.id:id);
  patchUploadRow(d,spaceId,key);await saveCatalog();
  void refreshUsage();if(viewerFor(d))void refreshOriginalInfo();if(active())toast('Document ready to chat.');
 }catch(e){void refreshUsage();if(active()){delete d.uploadNote;const refused=!!e?.refusal&&!d.jobId&&!ready;if(refused)d.status='Not added';else if(!d.jobId&&!ready)d.status='Failed';d.uploadError=refused?uploadReason(e):ready?'Ready, but this list could not be saved: '+e.message:e.message;patchUploadRow(d,spaceId);try{await saveCatalog()}catch(saveError){d.uploadError+=' '+saveError.message;patchUploadRow(d,spaceId)}}}
 finally{if(uploadControllers.get(key)===controller)uploadControllers.delete(key);}
}
async function retryUpload(id){const d=doc(id),file=window.CitelyAPI.pendingFiles.get(id);if(!d)return;if(d.status==='Failed')delete d.jobId;
 // The file is gone (the page was reloaded): this row can't be sent again, so it makes way for the file, picked again.
 if(!d.jobId&&!file){const w=space();w.docs=w.docs.filter(x=>x!==d);render();void saveCatalog().catch(()=>{});uploadModal();return}
 await processUpload(d,file)}
function conversationId(){return currentSpace+':'+desk.id}
// What this browser writes to the conversation record: everything but the notes (their own API) and the messages
// (the server's turns); messages the record kept from before stay as they were.
function chatSnapshot(){const {notes,messages,...chat}=work;return {...chat,messages:legacyMessages}}
function turnMessages(turns){return turns.flatMap(t=>[{id:t.id+'-question',role:'user',name:directory[0].name,text:t.question,time:new Date(t.created_at).toLocaleTimeString(),citations:[]},{id:t.id,role:'assistant',name:'Citely',text:t.answer,time:new Date(t.created_at).toLocaleTimeString(),citations:mapCitations(t.sources,desk.id),strategy:t.strategy||'',question:t.question}])}
function paintPageText(){const container=$('[data-page-text]'),d=activeDoc(),page=d&&pageFor(d.id,currentPage);if(container&&page)R.paintRanges(container,page,tempCitations.filter(c=>c.docId===d.id&&c.page===currentPage&&(c.evidence_role==='cited'||c.citation_id===activeCitationId)),savedAnnotations.filter(a=>a.document_id===d.id&&a.page_number===currentPage),activeCitationId)}
function mountOriginal(){
 const shown=deskId&&activeDoc();
 if(shown&&viewerFor(shown)&&!originalInfo.has(shown.id)&&!originalInfoAsked.has(shown.id)){originalInfoAsked.add(shown.id);void refreshOriginalInfo()}
 const host=$('[data-original-host]');if(!host)return;
 const id=host.dataset.documentId,kind=host.dataset.viewerKind,root=viewerRoots.get(id);
 if(root){
  viewerRoots.delete(id);viewerRoots.set(id,root);      // least recently used goes first when more than three are open
  if(root.parentNode!==host){host.replaceChildren(root);viewerModule(id)?.attached?.(root)}
  viewerModule(id)?.setZoom?.(root,zoom/100);
  syncOriginalTools(id,root);
  paintOriginal(id);scrollOriginalToPage(id,root);return;
 }
 if(viewerLoads.has(id))return;
 const epoch=deskEpoch;
 viewerLoads.set(id,(async()=>{
  let late=false;      // set when the time ran out: a result that arrives afterwards is thrown away, never shown
  const open=async()=>{
   const [mod,data]=await Promise.all([window.CitelyAPI.loadViewer(kind),window.CitelyAPI.originalFile(id)]);
   viewerModules[kind]=mod;viewerKinds.set(id,kind);
   const made=await mod.render(data,kind==='pdf'?{pages:pageCache.get(id)||[],landscape}:undefined);
   if(late){mod.destroy?.(made);return}
   viewerRoots.set(id,made);
   if(pagedViewer(kind))bindPagedViewer(id,made);
   // Keep a few rendered originals for quick switching; drop the least recently used.
   while(viewerRoots.size>3){const oldest=viewerRoots.keys().next().value;viewerModule(oldest)?.destroy?.(viewerRoots.get(oldest));viewerRoots.delete(oldest);viewerPage.delete(oldest);viewerRevealed.delete(oldest)}
  };
  try{
   // A render that never settles ends as a visible failure with a retry, not a spinner forever.
   await new Promise((resolve,reject)=>{const t=setTimeout(()=>{late=true;reject(new Error('The original took too long to open.'))},VIEWER_TIMEOUT_MS);open().then(v=>{clearTimeout(t);resolve(v)},e=>{clearTimeout(t);reject(e)})});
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
// The original's own tools follow the desk's state. Each is applied only when it changes, so a redraw never cancels a
// drag in progress or rebuilds a text layer the reader is selecting in.
const originalTools=new WeakMap();
const playedOnce=new Set();   // answers and cards already shown once: a redraw must not replay their entrance
function syncOriginalTools(id,root){
 const mod=viewerModule(id);if(!mod)return;
 const t=originalTools.get(root)||{};originalTools.set(root,t);
 if(t.landscape!==landscape){t.landscape=landscape;void mod.setOrientation?.(root,landscape)}
 const pages=pageCache.get(id);
 if(mod.setOcrLayout&&pages&&t.pages!==pages){t.pages=pages;mod.setOcrLayout(root,pages)}
 if(mod.setRegionSelect&&t.regions!==highlightTool){t.regions=highlightTool;mod.setRegionSelect(root,highlightTool?{enabled:true,mode:'auto',onSelect:sel=>void captureRegionHighlight(id,sel)}:null)}
}
// A highlight drawn as an area of a page (a scanned page, or a picture): saved with its box, and with the OCR words
// inside it as its text when there are any (#30, decision 17).
async function captureRegionHighlight(id,sel){
 if(annotationBusy)return;
 const page=pageFor(id,sel.page),[x,y,w,h]=sel.box||[];
 if(![x,y,w,h].every(Number.isFinite)||w<=0||h<=0){notifyStatus('Drag across the part of the page to highlight.');return}
 const inside=(page?.ocr_words||[]).filter(o=>{const [ox,oy,ow,oh]=o.box||[];return ox+ow/2>=x&&ox+ow/2<=x+w&&oy+oh/2>=y&&oy+oh/2<=y+h}).map(o=>o.text).join(' ').trim();
 annotationBusy=true;notifyStatus('Saving highlight…');
 try{await addHighlight({document_id:id,workspace_id:currentSpace,kind:'manual-highlight',page_number:sel.page,quote:(inside||`Area on page ${sel.page}`).slice(0,20000),bounding_boxes:[{page_number:sel.page,x,y,width:w,height:h}],extraction_version:page?.extraction_version||''});annotationBusy=false;notifyStatus('Highlight saved.');render()}
 catch(e){notifyStatus('Highlight not saved: '+e.message+' Drag across the area again to retry.')}
 finally{annotationBusy=false}
}
// A passage is looked for on its own page of a PDF, never across the whole file: an invoice repeats its header on every page,
// and a search of the whole file could not tell those apart (the citation was then not marked at all). Other formats are one scope.
// Used by both desks. Returns the element whose text is searched and painted for a page.
function originalScope(kind,root,pageNo){return kind==='pdf'&&root.querySelector(`section.pdf-page[data-page="${Number(pageNo)}"]`)||root}
function scopedMarks(mod,kind,root){
 const scopes=new Map();
 return {find(pageNo,anchor){const el=originalScope(kind,root,pageNo);let s=scopes.get(el);if(!s)scopes.set(el,s={collected:mod.collectText(el),targets:[]});return {hit:mod.locate(s.collected,anchor),s}},
  paint(){for(const [el,s] of scopes)if(s.targets.length)mod.paintMarks(el,s.collected,s.targets)}};
}
function paintOriginal(id){
 const root=viewerRoots.get(id),mod=viewerModule(id);if(!root||!mod)return;
 if(pagedViewer(viewerKinds.get(id))){
  if(!originalInfo.get(id)?.compatible){mod.setTargets(root,[]);setHint('Highlights from the extracted text are not shown on this original because it differs from it.');return}
  return paintPaged(id,root,mod);
 }
 mod.clearMarks(root);mod.clearRegions?.(root);
 // An original attached despite not matching the stored extraction: its
 // offsets describe other text. Never move highlights onto it.
 if(!originalInfo.get(id)?.compatible){setHint('Highlights from the extracted text are not shown on this original because it differs from it.');return}
 syncOriginalTools(id,root);
 const marks=scopedMarks(mod,viewerKinds.get(id),root),regions=[];let activeMissing=false;
 const place=(item,classes,active)=>{
  // Text read from a picture or a scanned page has no text in the original to find:
  // it is shown as a marked region of its page.
  if(item.anchor?.evidence_region&&mod.paintRegions){if(active)regions.push({page:Number(item.anchor.page??item.page??item.page_number),box:item.anchor.box,classes:['pdf-region-citation','current-citation'],id:'citation-'+encodeURIComponent(activeCitationId)});return}
  const page=pageFor(id,item.page??item.page_number);if(!page)return;
  const c=R.browserCitation(page,item);
  if(!R.locatable(page,c)){if(active)activeMissing=true;return}
  const anchor=mod.anchorFromRaw(page.text,c.page_char_start,c.page_char_end),found=anchor&&marks.find(page.page,anchor),hit=found?.hit;
  if(hit?.status==='resolved')found.s.targets.push({start:hit.start,end:hit.end,classes,id:active?'citation-'+encodeURIComponent(activeCitationId):undefined});
  else if(active)activeMissing=true;
 };
 for(const c of tempCitations.filter(c=>c.docId===id&&(c.evidence_role==='cited'||c.citation_id===activeCitationId))){const active=c.citation_id===activeCitationId;place(c,active?['citation-range','current-citation']:['citation-range'],active)}
 for(const a of savedAnnotations.filter(a=>a.document_id===id)){const active=activeCitationId==='saved:'+a.id,cls=active?['permanent-mark','current-citation']:['permanent-mark'];
  if(a.bounding_boxes?.length&&!Number.isInteger(a.page_char_start)&&mod.paintRegions){regions.push({page:a.page_number,boxes:a.bounding_boxes.map(b=>[b.x,b.y,b.width,b.height]),classes:cls,id:active?'citation-'+encodeURIComponent(activeCitationId):undefined});continue}
  place(a,cls,active)}
 marks.paint();mod.paintRegions?.(root,regions);
 if(activeMissing)setHint('This passage could not be placed precisely in the original. It is highlighted in the extracted text.');
}
function setHint(message){statusMessage=message;const hint=$('#highlight-hint');if(hint)hint.textContent=message}
function scrollOriginalToPage(id,root){
 // Follows the page control only when the page actually changes.
 if(viewerPage.get(id)===currentPage)return;viewerPage.set(id,currentPage);
 const mod=viewerModule(id);
 if(viewerKinds.get(id)==='xlsx'){mod.showSheet(root,currentPage-1);return}
 if(viewerKinds.get(id)==='pptx'){mod.showSlide(root,currentPage-1);return}
 const pages=mod?.pages?.(root)||[];scrollPaperTo(pages[currentPage-1],'start');
}
async function captureOriginalHighlight(id,range,selection){
 // Spreadsheet highlights come from cell selection (viewer-select), not text;
 // a slide selection becomes a shape anchor.
 if(viewerKinds.get(id)==='xlsx')return;
 if(viewerKinds.get(id)==='pptx')return captureSlideHighlight(id,range,selection);
 const root=viewerRoots.get(id),mod=viewerModule(id);if(!root||!mod)return;
 if(!originalInfo.get(id)?.compatible){notifyStatus('Highlights can only be saved in the extracted text for this document.');return}
 const anchor=mod.selectionAnchor(root,mod.collectText(root),range);
 if(!anchor||!anchor.quote.trim()){notifyStatus('Select some text to highlight.');return}
 const pages=(pageCache.get(id)||[]).filter(p=>p.extraction_version);
 const spot=mod.locateOnPages(anchor,pages.map(p=>({page:p.page,text:p.text})));
 if(spot.status!=='resolved'){notifyStatus(spot.status==='ambiguous'?'That text appears more than once and its place could not be told apart. Select a little more around it.':'That passage could not be matched to the document text, so it was not saved.');return}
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
// Epic 04 T4.2.2: the server answered that this document cannot be read by this person (removed, or access changed).
const pageGone=new Set(),SOURCE_GONE='This source is no longer available to you. It may have been removed, or your access changed.';
// The request is recorded before the page is redrawn, so a redraw that asks for the same text joins it instead of starting another.
function loadPageText(id){
 if(pageRequests.has(id))return pageRequests.get(id);
 pageLoading.add(id);pageErrors.delete(id);pageGone.delete(id);
 const pending=(async()=>{try{await window.CitelyAPI.loadPages(id)}catch(e){pageErrors.set(id,e.message);if(e?.status===404||e?.status===403)pageGone.add(id);notifyStatus('Page text could not be loaded. Retry in the reader.')}finally{pageLoading.delete(id);pageRequests.delete(id);render()}})();
 pageRequests.set(id,pending);render();return pending;
}
async function loadAnnotations(){
 const epoch=deskEpoch;annotationsReady=false;annotationError='';render();
 try{const list=await window.CitelyAPI.annotations(conversationId());if(epoch!==deskEpoch)return;savedAnnotations=list;annotationsReady=true}catch(e){if(epoch===deskEpoch)annotationError=e.message}finally{if(epoch===deskEpoch){render();const want=openAfterLoad;openAfterLoad=null;if(want&&savedAnnotations.some(a=>a.id===want))void openAnnotation(want)}}
}
async function loadNotes(){
 const epoch=deskEpoch;notesReady=false;noteError='';render();
 try{const latest=await window.CitelyAPI.note(conversationId());if(epoch!==deskEpoch)return;noteBase=latest;
 // Preserve legacy notes as a visible, unsaved draft until the user explicitly saves them.
 if(latest.revision||!work.notes)work.notes=latest.content;else dirty=true;
 notesReady=true;
 }catch(e){if(epoch===deskEpoch)noteError=e.message}finally{if(epoch===deskEpoch)render()}
}
async function deleteHighlight(id){return deleteHighlights([id])}
// Removes highlights or kept citations one by one. Each card waits on its own; a failure keeps that card and says why.
async function deleteHighlights(ids){
 ids=ids.filter(id=>!deletingAnnotations.has(id));if(!ids.length)return;
 ids.forEach(id=>deletingAnnotations.add(id));render();
 let done=0;const failed=[];
 for(const id of ids){try{await window.CitelyAPI.deleteAnnotation(id);savedAnnotations=savedAnnotations.filter(a=>a.id!==id);annotationPick.delete(id);done++;if(activeCitationId==='saved:'+id){activeCitationId=null;tempCitations=[]}}catch(e){failed.push(e.message)}finally{deletingAnnotations.delete(id)}}
 notifyStatus(failed.length?`${done} deleted; ${failed.length} not deleted: ${failed[0]}`:done===1?'Deleted.':`${done} deleted.`);render();
}
async function openAnnotation(id){
 const a=savedAnnotations.find(a=>a.id===id);if(!a)return;
 flashCitation();activeDocId=a.document_id;currentPage=a.page_number;docFilter='all';mobilePane='document';activeMessageId=null;activeCitationId='saved:'+a.id;
 tempCitations=[{...a,docId:a.document_id,page:a.page_number,citation_id:activeCitationId}];setActiveView();currentPage=a.page_number;render();
 const epoch=deskEpoch;
 if(!pageCache.has(a.document_id))await loadPageText(a.document_id);
 if(epoch!==deskEpoch)return;
 if(annotationUnavailable(a)||(!a.anchor&&!R.locatable(pageFor(a.document_id,a.page_number),a))){notifyStatus('This highlight belongs to an older extraction or its precise passage location is unavailable.');render();return}
 render();requestAnimationFrame(()=>{const target=document.getElementById('citation-'+encodeURIComponent(activeCitationId));scrollPaperTo(target,'center');target?.focus({preventScroll:true})});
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
 $('#back-history').onclick=()=>{const h=$('#notes-history');if(h){$('#modal').close();dxHistory(h)}else noteHistory()};$('#copy-draft')?.addEventListener('click',()=>copyNote(work.notes,'#notes-editor'));
 $('#confirm-restore')?.addEventListener('change',e=>$('#restore-revision').disabled=!e.target.checked);
 $('#restore-revision').onclick=async()=>{const b=$('#restore-revision'),draftAtRestore=work.notes;b.disabled=true;$('#restore-status').textContent='Restoring revision…';try{const saved=await window.CitelyAPI.restoreNote(conversationId(),version.revision);noteBase=saved;if(work.notes===draftAtRestore)work.notes=saved.content;dirty=work.notes!==noteBase.content||dirtyAnn.size>0||JSON.stringify(chatSnapshot())!==chatBase;$('#modal').close();notifyStatus('Restored as revision '+saved.revision);render()}catch(e){if(e.status===409)await noteConflict();else{$('#restore-status').textContent=e.message;b.disabled=false}}};
}

boot();

document.addEventListener('change',e=>{const t=e.target;if(!t?.closest?.('.dx-notes'))return;
 if(t.matches('[data-pick-annotation]')){t.checked?annotationPick.add(t.dataset.pickAnnotation):annotationPick.delete(t.dataset.pickAnnotation);render()}
 else if(t.matches('[data-pick-all]')){const list=t.dataset.pickAll==='cites'?keptCitations():ownHighlights();list.forEach(a=>t.checked?annotationPick.add(a.id):annotationPick.delete(a.id));render()}});
document.addEventListener('click',e=>{const b=e.target.closest?.('[data-delete-picked]');if(!b)return;
 const which=b.dataset.deletePicked,ids=(which==='cites'?keptCitations():ownHighlights()).filter(a=>annotationPick.has(a.id)).map(a=>a.id);if(!ids.length)return;
 modal(`Delete ${ids.length} ${which==='cites'?(ids.length===1?'citation':'citations'):(ids.length===1?'highlight':'highlights')}?`,`<p class="modal-description">They are removed from this conversation. This cannot be undone.</p><div class="leave-acts"><button type="button" class="btn" data-close>Cancel</button><button type="button" class="btn primary danger" id="delete-picked-go">Delete</button></div>`);
 $('#delete-picked-go').onclick=()=>{closeModal();void deleteHighlights(ids)}});

// ---- Saved citations (#14, #37; Epic 04 T4.2.2, T4.2.3) ----
// Owner of the citations: the server (annotations of kind "citation", one list per document conversation). This page only
// reads them; nothing is stored twice. Bibliographic details are the person's own, kept per document in their record store.
let citesView={space:null,status:'idle',items:[],sel:null,q:'',tag:null,fmt:'ieee',bib:{},bibSaving:false},openAfterLoad=null;
// Owner, 2026-12-01: a kept citation's folder and file, shown as tags; one tag (or the filter) shows only its citations. Both come
// from the library the page already holds (the catalog owns folders and files), so nothing is stored for them. tag: 'kind:id'.
function citeTags(a){const d=doc(a.document_id),f=d?.folder&&librarySpace().folders.find(x=>x.id===d.folder);
 return [f&&{kind:'folder',id:f.id,name:f.name},{kind:'file',id:a.document_id,name:d?.name||'Document'}].filter(Boolean)}
const citeTagKey=t=>t.kind+':'+t.id,citeTagWord=t=>t.kind==='folder'?'Folder':'File';
// Inside a list item (itself a button) a tag is a plain span the click handler reads; on a card it is its own button.
const citeTagHTML=(t,asButton)=>asButton
 ?`<button type="button" class="tag cite-tag ${t.kind}" data-cite-goto="${esc(citeTagKey(t))}" aria-label="Show kept citations from ${t.kind} ${esc(t.name)}">${esc(t.name)}</button>`
 :`<span class="tag cite-tag ${t.kind}" data-cite-tag="${esc(citeTagKey(t))}" title="Show only this ${t.kind}'s kept citations">${esc(t.name)}</span>`;
const citeTagsHTML=(a,asButton)=>`<span class="cite-tags">${citeTags(a).map(t=>citeTagHTML(t,asButton)).join('')}</span>`;
// `pick`: the citation whose own tag was clicked. It is selected, so the panel and "Open in document" follow the click.
function filterCitations(key,pick){citesView.tag=key||null;const shown=citesView.items.filter(citeShown);
 if(pick&&shown.some(a=>a.id===pick))citesView.sel=pick;else if(!shown.some(a=>a.id===citesView.sel))citesView.sel=shown[0]?.id||null;render();if(citesView.sel)void selectCitation(citesView.sel)}
const citeShown=a=>!citesView.tag||citeTags(a).some(t=>citeTagKey(t)===citesView.tag);
function loadCitationsPage(force=false){
 const orgId=ORG.active?ORG.id:null,id=orgId?'org:'+orgId:currentSpace,w=orgId?null:space();if(!force&&citesView.space===id&&citesView.status!=='idle')return;
 citesView={...citesView,space:id,status:'loading',items:[],error:'',bib:{},bibRev:{}};
 // #66 an organization keeps each member's citations behind its own routes; the personal ones are per conversation
 (orgId?orgApi().citations.list(orgId).then(r=>[r.citations]):Promise.all(w.docs.map(d=>window.CitelyAPI.annotations(id+':'+d.id)))).then(lists=>{if(citesView.space!==id)return;
  citesView.items=lists.flat().filter(a=>a.kind==='citation').sort((a,b)=>String(b.created_at||'').localeCompare(String(a.created_at||'')));
  citesView.status='ready';if(!citesView.items.some(a=>a.id===citesView.sel))citesView.sel=citesView.items[0]?.id||null;render();if(citesView.sel)selectCitation(citesView.sel)})
 .catch(e=>{if(citesView.space!==id)return;citesView.status='failed';citesView.error=e.message||'The citations could not be loaded.';render()});
}
async function selectCitation(id){
 const a=citesView.items.find(x=>x.id===id);if(!a)return;citesView.sel=id;citesView.flash=Date.now();render();
 if(!pageCache.has(a.document_id)){try{await window.CitelyAPI.loadPages(a.document_id)}catch{}}
 if(!citesView.bib[a.document_id]){try{if(ORG.active){const r=await orgApi().citations.reference(ORG.id,a.document_id);citesView.bibRev[a.document_id]=r.revision;citesView.bib[a.document_id]={...r.reference}}else citesView.bib[a.document_id]={...(await readRecord('bib:'+a.document_id)||{})}}catch{citesView.bib[a.document_id]={}}}
 if(citesView.sel===id)render();
}
const bibName=n=>String(n||'').replace(/\.[a-z0-9]+$/i,'');
const bibAuthors=b=>String(b?.authors||'').split(/;|\n/).map(x=>x.trim()).filter(Boolean);
const ieeeName=n=>{const parts=n.split(/\s+/),last=parts.pop();return [...parts.map(p=>p[0].toUpperCase()+'.'),last].join(' ')};
const apaName=n=>{const parts=n.split(/\s+/),last=parts.pop();return last+(parts.length?', '+parts.map(p=>p[0].toUpperCase()+'.').join(' '):'')};
const joinList=(l,and)=>l.length<=1?l.join(''):l.length===2?l.join(` ${and} `):l.slice(0,-1).join(', ')+`, ${and} `+l[l.length-1];
// One reference in a chosen style. Missing details stay missing ("n.d.", no author): nothing is invented (T4.2.3).
function bibEntry(fmt,b,docName,page){
 const title=(b?.title||bibName(docName)).trim(),au=bibAuthors(b),year=String(b?.year||'').trim(),pub=String(b?.publisher||'').trim(),url=String(b?.url||'').trim();
 if(fmt==='bibtex'){const key=((au[0]||title).split(/\s+/).pop()+(year||'nd')).toLowerCase().replace(/[^a-z0-9]/g,'');
  return `@misc{${key},\n  title = {${title}},${au.length?`\n  author = {${au.join(' and ')}},`:''}${year?`\n  year = {${year}},`:''}${pub?`\n  publisher = {${pub}},`:''}${url?`\n  url = {${url}},`:''}\n  note = {p. ${page}}\n}`}
 if(fmt==='apa')return `${au.length?joinList(au.map(apaName),'&')+' ':''}(${year||'n.d.'}). ${title}.${pub?' '+pub+'.':''}${url?' '+url:''}`;
 if(fmt==='mla')return `${au.length?au.length>2?au[0].split(/\s+/).reverse().join(', ')+', et al. ':joinList(au.map((n,i)=>i?n:n.split(/\s+/).reverse().join(', ')),'and')+'. ':''}${title}.${pub?' '+pub+',':''} ${year||'n.d.'}, p. ${page}.`;
 return `${au.length?joinList(au.map(ieeeName),'and')+', ':''}"${title}," ${pub?pub+', ':''}${year||'n.d.'}, p. ${page}.${url?' [Online]. Available: '+url:''}`;
}
function citationsPageHTML(){
 loadCitationsPage();
 const v=citesView,q=v.q.toLowerCase(),items=v.items.filter(a=>(!q||[a.quote,doc(a.document_id)?.name].join(' ').toLowerCase().includes(q))&&citeShown(a));
 if(v.status==='loading'||v.status==='idle')return `<div class="cites"><p class="cites-empty" role="status">Loading your kept citations…</p></div>`;
 if(v.status==='failed')return `<div class="cites"><div class="cites-empty" role="alert"><p>${esc(v.error)}</p><button class="btn" data-cites-retry>Try again</button></div></div>`;
 if(!v.items.length)return `<div class="cites"><div class="cites-empty"><span class="eglyph">${RD.ico('quote')}</span><h3>No kept citations yet</h3><p>In a conversation, open an answer's citations and choose <b>Keep citations</b>. Every passage you keep appears here with its file and page.</p></div></div>`;
 const sel=v.items.find(a=>a.id===v.sel);
 const folderOf=a=>{const d=doc(a.document_id),f=d?.folder&&librarySpace().folders.find(f=>f.id===d.folder);return f?f.name:''};
 const list=`<aside class="cites-list" aria-label="Kept citations"><label class="search lx-search">${RD.ico('search')}<input id="cites-search" value="${esc(v.q)}" placeholder="Search kept citations" aria-label="Search kept citations"></label>${citeFilterHTML()}<small class="cites-count">${items.length} of ${v.items.length}</small><div class="cites-items" role="listbox" aria-label="Kept citations">${items.map(a=>{const name=doc(a.document_id)?.name||'Document',f=folderOf(a);return `<button type="button" class="cite-item${a.id===v.sel?' on':''}" role="option" aria-selected="${a.id===v.sel}" data-cite-item="${esc(a.id)}"><span class="cite-q">“${esc(a.quote)}”</span>${citeTagsHTML(a,false)}<small>${f?esc(f)+' › ':''}${esc(name)} · Page ${a.page_number}</small></button>`}).join('')||'<p class="cites-empty">No kept citation matches.</p>'}</div></aside>`;
 let source='<section class="cites-source"></section>';
 if(sel){const name=doc(sel.document_id)?.name||'Document',page=pageFor(sel.document_id,sel.page_number),f=folderOf(sel),b=v.bib[sel.document_id];
  const stale=page&&sel.extraction_version&&page.extraction_version!==sel.extraction_version,ok=page&&!stale&&Number.isInteger(sel.page_char_start)&&page.text.slice(sel.page_char_start,sel.page_char_end)===sel.quote;
  const text=!page?'<p class="cites-wait" role="status">Loading the page…</p>':ok?`<div class="cites-page">${esc(page.text.slice(Math.max(0,sel.page_char_start-400),sel.page_char_start))}<mark class="cite-flash" data-flash="${v.flash}">${esc(sel.quote)}</mark>${esc(page.text.slice(sel.page_char_end,sel.page_char_end+400))}</div>`:`<div class="notice">${RD.ico('info')}<div>${stale?'This document was processed again since you kept this citation, so its exact place may have moved.':'The exact place of this passage is not available.'} The kept text is shown below.</div></div><blockquote class="cites-page">${esc(sel.quote)}</blockquote>`;
  const missing=b?[!bibAuthors(b).length&&'Author',!String(b.year||'').trim()&&'Year'].filter(Boolean):[];
  const bib=!b?'<p class="cites-wait" role="status">Loading details…</p>':`<form class="cites-bib" id="bib-form"><div class="bib-head"><h3>Reference details</h3>${missing.map(m=>`<span class="tag amber bib-missing">${m} missing</span>`).join('')}</div><div class="bib-grid">${[['title','Title',bibName(name)],['authors','Authors','Separate names with ;'],['year','Year','e.g. 2024'],['publisher','Publisher or source',''],['url','Link or DOI','']].map(([k,l,ph])=>`<label class="field"><span>${l}</span><input name="${k}" aria-label="${l}" value="${esc(b[k]||'')}" placeholder="${esc(ph)}"></label>`).join('')}</div><div class="bib-row"><label class="select"><span class="sr">Format</span><select class="bare" id="bib-fmt" aria-label="Format">${[['ieee','IEEE'],['apa','APA'],['mla','MLA'],['bibtex','BibTeX']].map(([k,l])=>`<option value="${k}" ${v.fmt===k?'selected':''}>${l}</option>`).join('')}</select>${RD.ico('chev','i i-sm')}</label><button type="button" class="btn sm" data-bib-copy>${RD.ico('note','i i-sm')}Copy</button><button type="button" class="btn sm" data-bib-download>${RD.ico('download','i i-sm')}Download</button><span class="grow"></span><button class="btn sm primary" ${v.bibSaving?'disabled':''}>${v.bibSaving?'Saving…':'Save details'}</button></div><pre class="bib-preview" aria-label="Reference preview">${esc(bibEntry(v.fmt,b,name,sel.page_number))}</pre></form>`;
  source=`<section class="cites-source" aria-label="Source"><header class="cites-src-head"><div><small>${f?esc(f)+' › ':''}${esc(name)} · Page ${sel.page_number}</small><h2>${esc(bibName(name))}</h2></div><button type="button" class="btn sm primary" data-cite-open="${esc(sel.id)}">${RD.ico('arrow','i i-sm')}Open in document</button></header>${text}${bib}</section>`}
 return `<div class="cites">${list}${source}</div>`;
}
function citeFilterHTML(){const v=citesView,all=new Map();v.items.forEach(a=>citeTags(a).forEach(t=>all.set(citeTagKey(t),t)));
 const on=v.tag&&all.get(v.tag),list=[...all.values()].sort((a,b)=>a.kind.localeCompare(b.kind)*-1||a.name.localeCompare(b.name));
 return `<div class="cites-filter">${on?`<span class="tag cite-tag ${on.kind} on">${citeTagWord(on)}: ${esc(on.name)}</span><button type="button" class="link" data-cite-tag-clear aria-label="Show all kept citations">Show all</button>`:''}<select class="bare" id="cites-filter" aria-label="Show kept citations from"><option value="">All files and folders</option>${list.map(t=>`<option value="${esc(citeTagKey(t))}" ${citeTagKey(t)===v.tag?'selected':''}>${citeTagWord(t)}: ${esc(t.name)}</option>`).join('')}</select></div>`}
function bibFromForm(){const f=$('#bib-form');if(!f)return null;return Object.fromEntries(['title','authors','year','publisher','url'].map(k=>[k,f.elements[k].value.trim()]))}
document.addEventListener('click',e=>{const tag=e.target.closest?.('[data-cite-tag],[data-cite-tag-clear],[data-cite-goto]');if(!tag)return;e.preventDefault();e.stopPropagation();
 if(tag.dataset.citeGoto){citesView.tag=tag.dataset.citeGoto;citesView.sel=null;     // from a document's Citations tab: to the page, filtered
  if(ORG.active)return void OrgDesk.goTo('citations');return void leaveDesk(true,()=>selectLibraryView('citations'))}
 filterCitations(tag.hasAttribute('data-cite-tag-clear')?null:tag.dataset.citeTag,tag.closest('[data-cite-item]')?.dataset.citeItem)},true);
document.addEventListener('change',e=>{if(e.target.id==='cites-filter')filterCitations(e.target.value)});
document.addEventListener('click',e=>{const t=e.target.closest?.('[data-cite-item],[data-cite-open],[data-cites-retry],[data-bib-copy],[data-bib-download]');if(!t)return;
 if(t.dataset.citeItem)return void selectCitation(t.dataset.citeItem);
 if(t.hasAttribute('data-cites-retry'))return loadCitationsPage(true);
 const a=citesView.items.find(x=>x.id===citesView.sel);if(!a)return;const name=doc(a.document_id)?.name||'Document';
 if(t.dataset.citeOpen&&ORG.active){OrgDesk.state.openAt={doc:a.document_id,page:a.page_number,start:a.page_char_start,end:a.page_char_end};return void orgOpen(a.document_id)}
 if(t.dataset.citeOpen){openAfterLoad=t.dataset.citeOpen;return void openDesk(a.document_id)}
 const text=bibEntry(citesView.fmt,{...citesView.bib[a.document_id],...bibFromForm()},name,a.page_number);
 if(t.hasAttribute('data-bib-copy'))return void navigator.clipboard?.writeText(text).then(()=>toast('Reference copied.'),()=>toast('Copy did not work here. Select the reference and copy it.'));
 download(bibName(name)+(citesView.fmt==='bibtex'?'.bib':'.txt'),text);
});
document.addEventListener('input',e=>{const t=e.target;
 if(t.id==='cites-search'){citesView.q=t.value;render();const i=$('#cites-search');i?.focus();i?.setSelectionRange(t.value.length,t.value.length);return}
 if(t.closest?.('#bib-form')){const a=citesView.items.find(x=>x.id===citesView.sel);if(!a)return;const b={...citesView.bib[a.document_id],...bibFromForm()};const pre=$('.bib-preview');if(pre)pre.textContent=bibEntry(citesView.fmt,b,doc(a.document_id)?.name||'Document',a.page_number)}});
document.addEventListener('change',e=>{if(e.target.id!=='bib-fmt')return;citesView.fmt=e.target.value;const a=citesView.items.find(x=>x.id===citesView.sel);if(a)citesView.bib[a.document_id]={...citesView.bib[a.document_id],...bibFromForm()};render()});
document.addEventListener('submit',async e=>{if(e.target.id!=='bib-form')return;e.preventDefault();const a=citesView.items.find(x=>x.id===citesView.sel);if(!a||citesView.bibSaving)return;
 const value=bibFromForm();citesView.bib[a.document_id]={...citesView.bib[a.document_id],...value};citesView.bibSaving=true;render();
 try{if(ORG.active){const r=await orgApi().citations.saveReference(ORG.id,a.document_id,value,citesView.bibRev[a.document_id]||0);citesView.bibRev[a.document_id]=r.revision}else await writeRecord('bib:'+a.document_id,value);toast('Reference details saved.')}catch(err){toast('Details not saved: '+(err.message||'try again.'))}finally{citesView.bibSaving=false;render()}});

window.CitelyPanes={attach:attachPanes};   // the organization desk uses the same edges
document.addEventListener('click',e=>{if(e.target.closest?.('[data-chat-selected]')){e.preventDefault();collectionModal(true)}});   // chat with chosen files (#55)

// #86 #89 Arriving from an invitation email (/home/?invited=1, kept through sign-in by the home page): say where to answer, once.
// The mark only asks; the invitations themselves are the server's (no pending invitation, no pop-up).
function inviteArrival(){
 let marked=false;
 try{marked=new URLSearchParams(location.search).get('invited')==='1'||sessionStorage.getItem('citely.invited')==='1';sessionStorage.removeItem('citely.invited')}catch{}
 if(marked){try{const u=new URL(location.href);u.searchParams.delete('invited');history.replaceState(history.state,'',u)}catch{}}
 if(!marked||!ORG.invites?.length)return;
 // Not over the loading screen: the pop-up opens once the loader has lifted.
 if(document.querySelector('[data-citely-loader]')){const o=new MutationObserver(()=>{if(!document.querySelector('[data-citely-loader]')){o.disconnect();showInviteArrival()}});o.observe(document.body,{childList:true,subtree:true});return}
 showInviteArrival();
}
function showInviteArrival(){
 const names=[...new Set(ORG.invites.map(i=>i.org_name))],list=names.length>2?names.slice(0,-1).join(', ')+' and '+names.at(-1):names.join(' and ');
 modal('You have an invitation',`<p class="modal-description">You have been invited to ${esc(list)}. Go to Workspace to accept or decline.</p><div class="leave-acts"><button type="button" class="btn" data-close>Later</button><button type="button" class="btn primary" id="inv-show">Show invitation</button></div>`);
 $('#modal [data-close]')?.addEventListener('click',()=>$('#modal').close());
 $('#inv-show')?.addEventListener('click',()=>{$('#modal').close();menu='ws';render()});
}
