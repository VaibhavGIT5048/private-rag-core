import {asset} from "@/lib/config";
import React, {useEffect, useState, useRef} from 'react';
import {ArrowUpRight, ArrowRight, Play, Pause, ChevronLeft, ChevronRight, FileText, FolderOpen, Presentation, MessageCircle, Highlighter, Users, ArrowUp, FileType2, FileSpreadsheet, FileChartColumn, Calculator, Building2, UserRound, GraduationCap, ShieldCheck, Sparkles} from "lucide-react";
import {Link, Modal, FAQ} from './ui';
import {faqs, tour, useCases, launchVideo, articles} from './data.mjs';
import {scenes} from './Scenes';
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

function Example({paused, onPause}) {
  return <section className="hero-window" aria-label="Example of a cited answer">
    <div className="window-bar" aria-hidden="true"><i/><i/><i/><span>Citely · Riverside Garden</span></div>
    <div className="demo-stack">
      <div className="demo-chat">
        <p className="prompt">What’s the budget for Riverside?</p>
        <div className="answer">
          <strong><img src={asset('/branding/citely-04-app-tile.svg')} alt="" width="28" height="28"/> Citely</strong>
          <p>The team requested <b>$2,050</b> for seeds, rain barrels, and signs. <a href="#budget-slide" aria-label="Open slide 4">1</a></p>
          <a className="citation-link" href="#budget-slide"><Presentation size={18}/> Riverside.pptx &nbsp;·&nbsp; Slide 4 <ArrowUpRight size={17}/></a>
        </div>
      </div>
      <div id="budget-slide" tabIndex={-1}>
        <div><small>RIVERSIDE GARDEN · SLIDE 4</small><b>Project budget</b><mark>$2,050</mark></div>
        <dl className="expenses">
          <dt>Seeds</dt><dd>$1,200</dd>
          <dt>Barrels</dt><dd>$540</dd>
          <dt>Signs</dt><dd>$310</dd>
        </dl>
      </div>
    </div>
    <button className="motion-toggle" onClick={onPause} aria-pressed={paused} aria-label={paused ? 'Resume motion' : 'Pause motion'}>
      {paused ? <Play size={18}/> : <Pause size={18}/>}
    </button>
  </section>;
}

// The Citely mark (public/branding/citely-02-evidence-accent.svg), drawn by the landing page's intro.
const MARK = 'M208 32H108A76 76 0 0 0 32 108V148A76 76 0 0 0 108 224H208V188H112A44 44 0 0 1 68 144V112A44 44 0 0 1 112 68H208Z';
export const icons = {FolderOpen, MessageCircle, Highlighter, Calculator, Users, Building2, UserRound, GraduationCap, ShieldCheck};

/** The launch film, from YouTube, only once the visitor asks for it. */
function LaunchVideo({onClose}) {
  return <Modal title="Citely launch video" onClose={onClose} wide>
    <div className="launch-video">
      <iframe src={launchVideo} title="Citely launch video" allow="autoplay; encrypted-media; picture-in-picture; fullscreen" allowFullScreen referrerPolicy="strict-origin-when-cross-origin"/>
    </div>
    <p className="launch-video-note">Plays from YouTube in privacy-enhanced mode.</p>
  </Modal>;
}

/** Words that light up one by one as the reader scrolls past (CSS scroll timeline; plain text without it). */
function Statement({text}) {
  return <section className="statement" data-tone="plain"><p>{text}</p></section>;
}

function UseWheel() {
  return <section className="use-cases" id="use-cases" data-tone="plain">
    <div className="use-copy">
      <span className="section-kicker"><Sparkles size={18}/> Made for how you work</span>
      <h2 className="reveal-words">One workspace. Every kind of question.</h2>
      <p>On your own, in a team chat or across an organization: the same answers, traced to the same sources.</p>
    </div>
    <div className="use-wheel">
      <div className="wheel-ring">
        {useCases.map(({icon, label, href}, i) => { const Icon = icons[icon];
          return <Link key={label} to={href} className="spoke" style={{'--i': i}}><span className="spoke-icon"><Icon size={26}/></span><strong>{label}</strong></Link>; })}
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
function Story({paused, onPause, step, setStep}) {
  const active = tour[step];
  return <section className="story" id="workflow" data-steps={tour.length} data-tone="warm" style={{'--progress': (step + 1) / tour.length}}>
    <div className="story-copy">
      <span className="section-kicker"><Sparkles size={18}/> How Citely works</span>
      <h2>From a folder of files to answers you can check.</h2>
      <Link to="/workspace" className="preview-open">Explore the workspace <ArrowUpRight size={18}/></Link>
      <div className="story-steps" role="tablist" aria-label="How Citely works" aria-orientation="vertical">
        <span className="story-rail" aria-hidden="true"><i/></span>
        {tour.map(({key, icon, label, title, copy, href, link}, i) => { const Icon = icons[icon];
          return <div key={key} className={'story-step' + (i === step ? ' is-active' : '')}>
            <button role="tab" id={'step-' + key} data-key={key} aria-selected={i === step} aria-controls="story-panel" tabIndex={i === step ? 0 : -1}
              onClick={() => setStep(i)}
              onKeyDown={e => { const n = e.key === 'ArrowDown' ? 1 : e.key === 'ArrowUp' ? -1 : 0; if (n) { e.preventDefault(); const k = (i + n + tour.length) % tour.length; setStep(k); e.currentTarget.parentElement.parentElement.querySelectorAll('[role=tab]')[k].focus(); } }}>
              <span className="step-no">0{i + 1}</span><span className="step-icon"><Icon size={18}/></span>{label}
            </button>
            <div className="step-body"><h3>{title}</h3><p>{copy}</p><Link to={href}>{link} <ArrowRight size={18}/></Link></div>
          </div>; })}
      </div>
    </div>
    <div className={'story-stage' + (paused ? ' is-paused' : '')} role="tabpanel" id="story-panel" aria-labelledby={'step-' + active.key}>
      <div className="story-window">
        <div className="window-bar"><i aria-hidden="true"/><i aria-hidden="true"/><i aria-hidden="true"/><span>Riverside Garden · {active.label}</span><em>0{step + 1} / 0{tour.length}</em>
          <button type="button" className="story-pause" onClick={onPause} aria-label={paused ? 'Resume animations' : 'Pause animations'}>{paused ? <Play size={14}/> : <Pause size={14}/>}</button></div>
        {tour.map(({key}, i) => { const Scene = scenes[key];
          return <div key={key} className={'story-scene' + (i === step ? ' is-active' : '')} data-scene={key} aria-hidden={i !== step}><Scene/></div>; })}
      </div>
    </div>
  </section>;
}

// Facts about the product, read from the code and the file formats it opens. Never invented customer figures.
const proof = [
  ['4', 'file formats', 'PDF, Word, Excel and PowerPoint, each opened in its own viewer.', 4],
  ['30', 'kinds of calculation', 'Totals to interest and what-ifs, every figure read from a page.', 30],
  ['1', 'click to the source', 'From any answer to the page, slide or cell behind it.', 1],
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
    <div className="journal-track" ref={track}>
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
  const [paused, setPaused] = useState(false), [video, setVideo] = useState(false), [intro] = useState(() => !introPlayed);
  const [reduced, setReduced] = useState(false), [step, setStep] = useState(0);
  const root = useRef(), motionApi = useRef(null);
  // While the story is pinned the scroll owns the step: a chosen step is scrolled to. Otherwise the choice sets it.
  const pickStep = i => { if (!motionApi.current?.goTo(i)) setStep(i); };
  useEffect(() => {
    introPlayed = true;
    setReduced(matchMedia('(prefers-reduced-motion: reduce)').matches);
    const run = new AbortController();
    import('./landingMotion').then(m => m.startLandingMotion(root.current, {introDelay: intro ? 1.05 : 0, onStep: setStep, signal: run.signal}))
      .then(api => { if (run.signal.aborted) api.stop(); else motionApi.current = api; })
      .catch(e => console.error('Landing motion could not start; the page stays still.', e));
    return () => { run.abort(); motionApi.current?.stop(); motionApi.current = null; };
  }, []);
  return <div ref={root} className={'launch' + (paused ? ' motion-paused' : '') + (intro ? ' with-intro' : '')} data-tone="plain" style={{'--paper':'url("'+asset('/branding/paper-field.svg')+'")',
    '--logo-light':'url("'+asset('/branding/citely-02-evidence-accent.svg')+'")','--logo-dark':'url("'+asset('/branding/citely-03-night.svg')+'")'}}>
    {intro && <div className="brand-intro" aria-hidden="true">
      <div className="intro-sun"/>
      <div className="intro-logo">
        <svg viewBox="0 0 256 256" className="intro-mark"><path className="intro-c" d={MARK} pathLength="1"/><rect className="intro-dot" x="172" y="108" width="48" height="40"/></svg>
        <span className="intro-word"/>
      </div>
      <div className="intro-foot"><span>Grounded answers, cited.</span><span className="intro-count"/></div>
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
      <Example paused={paused} onPause={()=>setPaused(!paused)}/>
      <div className="hero-float" aria-hidden="true">
        <small># riverside-team</small>
        <p><b>Maya</b> <span>@Citely</span> can we afford the signs?</p>
        <p><b>Citely</b> Yes: $310 is set aside. <em>Materials.xlsx · C12</em></p>
      </div>
    </div>
    {video && <LaunchVideo onClose={()=>setVideo(false)}/>}
    <Proof/>
    <Statement text="Every answer points to the page, slide or cell it came from, so you can check it in one click."/>
    <Story paused={paused} onPause={() => setPaused(!paused)} step={step} setStep={pickStep}/>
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
    <a href="#" className="to-top" aria-label="Back to top"><ArrowUp/></a>
  </div>;
}
