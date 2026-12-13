import {asset} from "@/lib/config";
import React, {useEffect, useState, useRef} from 'react';
import {ArrowUpRight, ArrowRight, Play, ChevronLeft, ChevronRight, Presentation, ArrowUp} from "lucide-react";
import {Link, Modal, FAQ} from './ui';
import {faqs, tour, useCases, launchVideo, articles} from './data.mjs';
import {scenes} from './Scenes';
import GuidedDemo from './GuidedDemo';
import {ArrowRight as StepArrow} from '@neaticons/react/rounded-stroke';
import {LibraryIcon, ChatIcon, NotesIcon, CalculationIcon, TeamIcon, OrganizationIcon, PersonIcon, StudentIcon, VerifiedIcon, SparkleIcon, PdfIcon as PdfMark, SlidesIcon as SlideMark, SheetIcon as SheetMark} from './icons';
export const original=asset('/original/assets/');
export const posters=[
 ['D1-Intro','Your documents. Answers you can trace.',1,'Introduction'],
 ['D2-1-Problem','A file is not yet searchable evidence.',2,'Problem'],['D2-2-Mechanism','Split the content. Keep its address.',2,'Mechanism'],['D2-3-Takeaway','Prepare the source before the answer.',2,'Takeaway'],
 ['D3-1-Problem','The right answer starts with the right context.',3,'Problem'],['D3-2-Mechanism','Retrieve. Then generate.',3,'Mechanism'],['D3-3-Takeaway','Let the evidence set the boundary.',3,'Takeaway'],
 ['D4-1-Problem','A source label is not the whole story.',4,'Problem'],['D4-2-Mechanism','From answer to exact passage.',4,'Mechanism'],['D4-3-Takeaway','Check the context behind the claim.',4,'Takeaway'],
 ['D5-1-Problem','Different files need different readers.',5,'Problem'],['D5-2-Mechanism','Keep the original in view.',5,'Mechanism'],['D5-3-Takeaway','Read the evidence in its own format.',5,'Takeaway'],
 ['D6-1-Problem','Good thinking deserves to be kept.',6,'Problem'],['D6-2-Mechanism','Edits need history.',6,'Mechanism'],['D6-3-Takeaway','Keep the evidence. Keep your thinking.',6,'Takeaway'],
].map(([id,title,day,step])=>({id,title,day,step,src:original+'posters-web/Citely-'+id+'.webp'}));
export function ProductImage({name='workspace',alt='Citely conversation, source reader and notes',className=''}){return <div className={'original-product '+className}><img className="theme-light" src={original+'product-screenshots/'+name+'-light.jpg'} alt={alt} loading="lazy"/><img className="theme-dark" src={original+'product-screenshots/'+name+'-dark.jpg'} alt={alt} loading="lazy"/></div>}
export function PosterGallery({compact=false,day:fixedDay}){
 const [day,setDay]=useState(fixedDay||0),[selected,setSelected]=useState(null);
 const list=posters.filter(p=>!day||p.day===Number(day));
 const move=n=>setSelected(posters[(posters.findIndex(p=>p.id===selected.id)+n+posters.length)%posters.length]);
 return <section className={'poster-exhibition '+(compact?'compact':'')} id="poster-series">
  <div className="exhibition-heading"><div><span className="section-caption">BUILDING IN PUBLIC · THE COMPLETE SERIES</span><h2>Six chapters.<br/><em>One connected story.</em></h2></div><p>From upload to durable notes. Every original poster, with the problem, mechanism and takeaway kept together.</p></div>
  {!fixedDay&&<div className="poster-filters" aria-label="Filter posters by chapter">{['All 16',...Array.from({length:6},(_,i)=>'Day '+(i+1))].map((t,i)=><button key={t} aria-pressed={day===i} onClick={()=>setDay(i)}>{t}</button>)}</div>}
  <div className="poster-wall">{list.map(p=><button className="poster-piece" key={p.id} onClick={()=>setSelected(p)}><img src={p.src} alt={p.title+' — original Citely Day '+p.day+' '+p.step+' poster'} width="1080" height="1350" loading="lazy"/><span><small>DAY {p.day} / {p.step}</small><ArrowUpRight size={18}/></span><strong>{p.title}</strong></button>)}</div>
  {selected&&<Modal title={'Day '+selected.day+' · '+selected.step} onClose={()=>setSelected(null)} wide><div className="poster-lightbox"><img src={selected.src} alt={selected.title}/><div><h2>{selected.title}</h2><p>Original artwork from Citely’s Building in Public series.</p><div className="row"><button className="button" onClick={()=>move(-1)} aria-label="Previous poster"><ChevronLeft/></button><button className="button" onClick={()=>move(1)} aria-label="Next poster"><ChevronRight/></button></div><a href={selected.src} download className="button primary">Download original <ArrowUpRight size={16}/></a></div></div></Modal>}
 </section>
}

// The Citely mark (public/branding/citely-02-evidence-accent.svg), drawn by the landing page's intro.
const MARK = 'M208 32H108A76 76 0 0 0 32 108V148A76 76 0 0 0 108 224H208V188H112A44 44 0 0 1 68 144V112A44 44 0 0 1 112 68H208Z';
// The names in data.mjs (tour and useCases), drawn with Neat Icons duotone (icons.js).
export const icons = {FolderOpen: LibraryIcon, MessageCircle: ChatIcon, Highlighter: NotesIcon, Calculator: CalculationIcon, Users: TeamIcon,
  Building2: OrganizationIcon, UserRound: PersonIcon, GraduationCap: StudentIcon, ShieldCheck: VerifiedIcon};

/** The launch film, from this site, only once the visitor asks for it: nothing loads with the page. */
function LaunchVideo({onClose}) {
  return <Modal title="Citely launch video" onClose={onClose} wide>
    <div className="launch-video">
      <video src={asset(launchVideo.src)} poster={asset(launchVideo.poster)} controls autoPlay playsInline preload="auto" aria-label="Citely launch film"/>
    </div>
  </Modal>;
}

/** Words that light up one by one as the reader scrolls past (CSS scroll timeline; plain text without it). */
// The statement, and its proof beside it: the workspace from the launch film. A question is typed, Citely answers, and
// the citation opens the report on the cited page with the passage boxed; a line joins the answer to it. Loops in CSS.
function Statement({text}) {
  const ws = useRef();
  const [line, setLine] = useState('');
  useEffect(() => {
    const el = ws.current;
    const draw = () => {
      const box = el.getBoundingClientRect(), from = el.querySelector('.ws-cite').getBoundingClientRect(), to = el.querySelector('.ws-box').getBoundingClientRect();
      const x1 = from.right - box.left, y1 = from.top + from.height / 2 - box.top, x2 = to.left - box.left - 6, y2 = to.top + to.height / 2 - box.top;
      setLine(x2 > x1 + 20 ? `M${x1} ${y1} C${(x1 + x2) / 2} ${y1}, ${(x1 + x2) / 2} ${y2}, ${x2} ${y2}` : '');
    };
    draw();
    const watch = new ResizeObserver(draw); watch.observe(el);
    return () => watch.disconnect();
  }, []);
  const files = [['pdf', 'Annual-Report-2026.pdf'], ['doc', 'Lecture-Notes-Week-4.docx'], ['xls', 'Team-Budget-2027.xlsx'], ['ppt', 'Product-Roadmap.pptx']];
  return <section className="statement" data-tone="plain">
    <p>{text}</p>
    <div className="ws-demo" ref={ws} aria-label="Citely workspace: a question, its answer and the cited page">
      <div className="window-bar" aria-hidden="true"><i/><i/><i/><span>Citely · My workspace</span></div>
      <div className="ws-body">
        <ul className="ws-files">{files.map(([kind, name], i) => <li key={name} className={i === 0 ? 'on' : ''}><span className={'ws-kind ' + kind}>{kind.toUpperCase()}</span><span className="ws-name">{name}</span></li>)}</ul>
        <div className="ws-chat">
          <p className="ws-question"><span>What did revenue grow by last year?</span></p>
          <div className="ws-answer"><b className="gd-tile">C</b><p>Revenue grew <strong>24%</strong> last year, led by new customers in Europe.</p>
            <span className="ws-cite"><PdfMark size={13}/>Page 4 · Financial highlights</span></div>
        </div>
        <div className="ws-viewer">
          <div className="ws-thumbs">{Array.from({length: 6}, (_, i) => <i key={i} className={i === 3 ? 'hit' : ''}/>)}</div>
          <div className="ws-page"><small>ANNUAL REPORT 2026 · PAGE 4</small><b>Financial highlights</b>
            <span className="ws-box">Revenue grew 24% last year, led by new customers in Europe.</span>
            <i/><i/><dl><dt>Revenue</dt><dd>$12.4M</dd><dt>Growth</dt><dd>24%</dd></dl></div>
        </div>
      </div>
      <svg className="ws-link" aria-hidden="true">{line && <path d={line} pathLength="1"/>}</svg>
    </div>
  </section>;
}

function UseWheel() {
  return <section className="use-cases" id="use-cases" data-tone="plain">
    <div className="use-copy">
      <span className="section-kicker"><SparkleIcon size={18}/> Made for how you work</span>
      <h2 className="reveal-words">One workspace. Every kind of question.</h2>
      <p>On your own, in a team chat or across an organization: the same answers, traced to the same sources.</p>
    </div>
    <div className="use-wheel">
      <div className="wheel-ring">
        {useCases.map(({icon, label, href}, i) => { const Icon = icons[icon];
          return <Link key={label} to={href} className="spoke" style={{'--i': i}}><span className="spoke-icon"><Icon size={30}/></span><strong>{label}</strong></Link>; })}
      </div>
      <div className="wheel-core" aria-hidden="true">
        {useCases.map(({label, copy}) => <p key={label} className="core-copy"><strong>{label}</strong>{copy}</p>)}
      </div>
    </div>
  </section>;
}

// The feature story: one window, six scenes; a numbered list of steps beside it. Pinned and walked by scrolling on wide
// screens with motion (landingMotion.js); a set of tabs everywhere else. The active step is NewLanding's state, set by a
// tab or by the scroll position.
function Story({step, setStep}) {
  const active = tour[step];
  return <section className="story" id="workflow" data-steps={tour.length} data-tone="warm" style={{'--progress': (step + 1) / tour.length}}>
    <div className="story-copy">
      <span className="section-kicker"><SparkleIcon size={18}/> How Citely works</span>
      <h2>From a folder of files to answers you can check.</h2>
      <Link to="/workspace" className="preview-open">Explore the workspace <ArrowUpRight size={18}/></Link>
      <div className="story-steps" role="tablist" aria-label="How Citely works" aria-orientation="vertical">
        <span className="story-rail" aria-hidden="true"><i/></span>
        {tour.map(({key, icon, label, title, copy, href, link}, i) => { const Icon = icons[icon];
          return <div key={key} className={'story-step' + (i === step ? ' is-active' : '')}>
            <button role="tab" id={'step-' + key} data-key={key} aria-selected={i === step} aria-controls="story-panel" tabIndex={i === step ? 0 : -1}
              onClick={() => setStep(i)}
              onKeyDown={e => { const n = e.key === 'ArrowDown' ? 1 : e.key === 'ArrowUp' ? -1 : 0; if (n) { e.preventDefault(); const k = (i + n + tour.length) % tour.length; setStep(k); e.currentTarget.parentElement.parentElement.querySelectorAll('[role=tab]')[k].focus(); } }}>
              <span className="step-no">0{i + 1}</span><span className="step-icon"><Icon size={20}/></span>{label}
            </button>
            <div className="step-body"><h3>{title}</h3><p>{copy}</p><Link to={href}>{link} <StepArrow size={18}/></Link></div>
          </div>; })}
      </div>
    </div>
    <div className="story-stage" role="tabpanel" id="story-panel" aria-labelledby={'step-' + active.key}>
      <div className="story-window">
        <div className="window-bar" aria-hidden="true"><i/><i/><i/><span>Riverside Garden · {active.label}</span></div>
        {tour.map(({key}, i) => { const Scene = scenes[key];
          return <div key={key} className={'story-scene' + (i === step ? ' is-active' : '')} data-scene={key} aria-hidden={i !== step}><Scene/></div>; })}
      </div>
    </div>
  </section>;
}

// Facts about the product, read from the code and the file formats it opens. Never invented customer figures.
const proof = [
  ['4', 'file formats', 'PDF, Word, Excel and PowerPoint, each opened in its own viewer.', 4],
  ['1', 'click to the source', 'From any answer to the page, slide or cell behind it.', 1],
  ['3', 'roles', 'Owner, editor and reader: who can change a shared library and who can only read it.', 3],
];
function Proof() {
  return <section className="proof" data-tone="plain">
    <h2 className="reveal-words">Proof, not promises.</h2>
    <div className="proof-grid reveal">
      {proof.map(([n, label, copy, lit]) => <div key={label} className="proof-card spot" onPointerMove={spot}>
        <div className="proof-dots" aria-hidden="true">{Array.from({length: 40}, (_, i) => <i key={i} className={i < lit ? 'on' : ''}/>)}</div>
        <p><span className="proof-number">{n}</span><b>{label}</b></p>
        <small>{copy}</small>
      </div>)}
    </div>
  </section>;
}

// The pointer's position on a card, for its soft light (styles/launch.css .spot).
function spot(e) {
  const r = e.currentTarget.getBoundingClientRect();
  e.currentTarget.style.setProperty('--mx', (e.clientX - r.left) + 'px');
  e.currentTarget.style.setProperty('--my', (e.clientY - r.top) + 'px');
}

const journal = [['how-citely-works', 'citation'], ['calculations-in-chat', 'calculations'], ['highlights-and-notes', 'notes'],
  ['team-chat', 'team'], ['organizations', 'organizations'], ['personal-workspace', 'library']];
function Journal() {
  const track = useRef();
  const move = n => track.current.scrollBy({left: n * track.current.clientWidth * .66, behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth'});
  return <section className="journal" data-tone="plain">
    <div className="journal-head"><h2 className="reveal-words">From the journal</h2>
      <div><button type="button" onClick={() => move(-1)} aria-label="Previous guides"><ChevronLeft/></button>
        <button type="button" onClick={() => move(1)} aria-label="Next guides"><ChevronRight/></button></div></div>
    <div className="journal-track reveal" ref={track}>
      {journal.map(([slug, cover]) => { const a = articles.find(x => x.slug === slug);
        return <Link key={slug} to={'/blog/' + slug} className="spot" onPointerMove={spot}
          onPointerEnter={e => { const img = e.currentTarget.querySelector('img'); if (!matchMedia('(prefers-reduced-motion: reduce)').matches) img.src = asset('/tour/' + cover + '.gif'); }}
          onPointerLeave={e => { e.currentTarget.querySelector('img').src = asset('/tour/' + cover + '.webp'); }}>
          <div className="print"><img src={asset('/tour/' + cover + '.webp')} alt="" loading="lazy" width="960" height="630"/></div>
          <small>{a.category} · {a.read} min read</small>
          <span>{a.title}<ArrowUpRight/></span></Link>; })}
    </div>
  </section>;
}

// The intro plays once per visit: coming back to the home page inside the site does not replay it.
let introPlayed = false;

export function NewLanding() {
  const [video, setVideo] = useState(false), [intro] = useState(() => !introPlayed), [scrolled, setScrolled] = useState(false);
  const [reduced, setReduced] = useState(false), [step, setStep] = useState(0);
  const root = useRef(), motionApi = useRef(null);
  // While the story is pinned the scroll owns the step: a chosen step is scrolled to. Otherwise the choice sets it.
  const pickStep = i => { if (!motionApi.current?.goTo(i)) setStep(i); };
  useEffect(() => {
    introPlayed = true;
    const away = () => setScrolled(scrollY > 900);
    away(); addEventListener('scroll', away, {passive: true});
    setReduced(matchMedia('(prefers-reduced-motion: reduce)').matches);
    const run = new AbortController();
    import('./landingMotion').then(m => m.startLandingMotion(root.current, {introDelay: intro ? 1.05 : 0, onStep: setStep, signal: run.signal}))
      .then(api => { if (run.signal.aborted) api.stop(); else motionApi.current = api; })
      .catch(e => console.error('Landing motion could not start; the page stays still.', e));
    return () => { run.abort(); motionApi.current?.stop(); motionApi.current = null; removeEventListener('scroll', away); };
  }, []);
  return <div ref={root} className={'launch' + (intro ? ' with-intro' : '')} data-tone="plain" style={{'--paper':'url("'+asset('/branding/paper-field.svg')+'")',
    '--logo-light':'url("'+asset('/branding/citely-02-evidence-accent.svg')+'")','--logo-dark':'url("'+asset('/branding/citely-03-night.svg')+'")'}}>
    {intro && <div className="brand-intro" aria-hidden="true">
      <div className="intro-sun"/>
      <div className="intro-logo">
        <svg viewBox="0 0 256 256" className="intro-mark"><path className="intro-c" d={MARK} pathLength="1"/><rect className="intro-dot" x="172" y="108" width="48" height="40"/></svg>
        <span className="intro-word"/>
      </div>
      <div className="intro-foot"><span>Grounded answers, cited.</span></div>
    </div>}
    {reduced && process.env.NODE_ENV === 'development' && <p className="motion-note">Reduce motion is on in this device’s settings, so the landing page is shown still.</p>}
    <section className="original-hero" id="product">
      <canvas className="dot-field" aria-hidden="true"/>
      <div className="hero-copy">
        <Link className="original-topline" to="/blog/calculations-in-chat"><span className="pill">New</span> Calculations with every figure cited <ArrowRight size={16}/></Link>
        <h1 aria-label="Chat with your documents.">{['Chat','with','your','documents.'].map((w, i) => <React.Fragment key={w}>{i > 0 && ' '}<span className="word" aria-hidden="true"><span>{w}</span></span></React.Fragment>)}</h1>
        <p>Ask a question across your files. Follow the citation to the original passage, slide or spreadsheet cell.</p>
        <div className="hero-actions">
          <Link to="/signin/?mode=signup" className="join">Sign up <ArrowRight size={20}/></Link>
          <Link to="/signin" className="hero-signin">Sign in</Link>
        </div>
        <button type="button" className="video-link" onClick={()=>setVideo(true)}><span><Play size={14} fill="currentColor"/></span>View the launch video</button>
      </div>
    </section>
    <div className="hero-stage">
      <div className="hero-glow" aria-hidden="true"><i/><i/><i/></div>
      <GuidedDemo/>
    </div>
    {video && <LaunchVideo onClose={()=>setVideo(false)}/>}
    <Proof/>
    <Statement text="Every answer comes with its receipt: the exact page, slide or cell it was read from."/>
    <Story step={step} setStep={pickStep}/>
    <UseWheel/>
    <Journal/>
    <section className="experience-faq" id="faq" data-tone="plain">
      <div><h2 className="reveal-words">Questions?</h2><Link to="/faq">All frequently asked questions <ArrowRight size={20}/></Link></div>
      <FAQ items={faqs.slice(0,5)}/>
    </section>
    <section className="last-word" data-tone="warm">
      <div className="sunrise" aria-hidden="true"/>
      <h2 className="reveal-words">Ask your first question.</h2>
      <div className="last-actions"><Link to="/signin/?mode=signup" className="join">Sign up <ArrowRight/></Link><Link to="/signin" className="hero-signin">Sign in</Link></div>
      <span className="giant" aria-hidden="true"/>
    </section>
    <a href="#" className="to-top" data-show={scrolled} aria-label="Back to top"><ArrowUp size={20}/></a>
  </div>;
}
