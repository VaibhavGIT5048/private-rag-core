import {asset} from "@/lib/config";
import React, {useEffect, useState, useRef} from 'react';
import {ArrowUpRight, ArrowRight, Play, Pause, ChevronLeft, ChevronRight, FileText, FolderOpen, Presentation, MessageCircle, Highlighter, Users, ArrowUp, MessagesSquare, FileType2, FileSpreadsheet, FileChartColumn} from "lucide-react";
import {Link, Modal, FAQ} from './ui';
import {faqs} from './data.mjs';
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

const filmUrl = process.env.NEXT_PUBLIC_FILM_URL || asset('/citely-product-demo.mp4');

function Film() {
  const ref = useRef();
  const [error, setError] = useState(false), [playing, setPlaying] = useState(false);
  useEffect(() => {
    // A metadata request can fail before React attaches the error listener.
    if (ref.current?.error) setError(true);
  }, []);
  return <section id="film" className="launch-film reveal">
    <h2>Citely in 90 seconds</h2>
    <div className="film-screen">
      <video ref={ref} src={filmUrl} onPlay={()=>setPlaying(true)} onLoadedMetadata={()=>setError(false)} onPause={()=>setPlaying(false)}
        controls playsInline preload="metadata" poster={asset("/original/citely-demo-poster.jpg")}
        aria-label="Citely product tour" onError={()=>setError(true)} crossOrigin="anonymous">
        <track kind="captions" src={asset("/original/citely-captions.vtt")} srcLang="en" label="English" default/>
      </video>
      {error && <p>Playback failed. <a href={filmUrl}>Open the film</a></p>}
    </div>
    <div className="film-meta">
      <button onClick={()=>playing ? ref.current.pause() : ref.current.play().catch(()=>setError(true))}>
        {playing ? <Pause/> : <Play/>}{playing ? "Pause film" : "Play film"}
      </button>
      <details className="film-transcript">
        <summary>Read the visual description</summary>
        <p>Three versions of a document drift past. In Citely, a reader gathers project files and asks for the Riverside budget. The answer links $2,050 to a slide. The reader opens citations in slides, a PDF, a spreadsheet and a Word file, then highlights volunteer hours and saves a note. A team checks costs together in chat.</p>
      </details>
    </div>
  </section>;
}

function Example({paused, onPause}) {
  return <section className="sample-desk" aria-label="Example of a cited answer">
    <div className="landscape" aria-hidden="true"/>
    <div className="demo-stack">
      <p className="prompt">What’s the budget for Riverside?</p>
      <div className="answer">
        <strong><img src={asset('/branding/citely-04-app-tile.svg')} alt="" width="28" height="28"/> Citely</strong>
        <p>The team requested <b>$2,050</b> for seeds, rain barrels, and signs. <a href="#budget-slide" aria-label="Open slide 4">1</a></p>
        <a className="citation-link" href="#budget-slide"><Presentation size={18}/> Riverside.pptx &nbsp;·&nbsp; Slide 4 <ArrowUpRight size={17}/></a>
      </div>
      <div id="budget-slide" tabIndex={-1}>
        <div><small>RIVERSIDE GARDEN</small><b>Project budget</b><mark>$2,050</mark></div>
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

const tour = [
  [FolderOpen, 'library', 'Personal workspace', 'One folder for the whole project.', 'Put the garden proposal, budget, and kickoff slides in one folder. Ask across all three or pick a single file.', '/blog/personal-workspace', 'Organize your workspace', 'Three files finish uploading to a personal project folder.'],
  [MessageCircle, 'citation', 'Document chat', 'How many rain barrels?', 'Citely says six. Open the citation to check the exact wording on page three of the garden proposal.', '/features/document-chat', 'Explore document chat', 'A citation opens the highlighted sentence on page three of the proposal.'],
  [Highlighter, 'notes', 'Highlights and notes', 'From a highlight to a note.', 'Twelve volunteers, four hours each. Highlight the commitment and save your estimate of 48 hours a month beside the proposal.', '/features/source-citations', 'See how citations work', 'Four hours per volunteer becomes a note about 48 hours a month.'],
  [Users, 'team', 'Team chat', 'Can we afford the signs?', 'Ask @Citely in team chat. Your teammates can open cell C12 and see the $310 budget before they ask for a quote.', '/blog/team-chat', 'Read the team chat guide', 'Ari checks the $310 allowance for signs in cell C12 and offers to get a quote.'],
];

export function NewLanding() {
  const [paused, setPaused] = useState(false);
  return <div className={'launch'+(paused ? ' motion-paused' : '')} style={{'--dusk':'url("'+asset('/tour/dusk.webp')+'")'}}>
    <div className="brand-intro" aria-hidden="true">
      <img src={asset('/branding/citely-03-night.svg')} alt=""/>
    </div>
    <section className="original-hero" id="product">
      <div className="hero-copy">
        <Link className="original-topline" to="/blog/team-chat"><MessagesSquare size={20}/> Introducing team chat <ArrowRight size={16}/></Link>
        <h1><span>Chat with your</span> <span>documents.</span></h1>
        <p>Ask a question across your files. Follow the citation to the original passage, slide, or spreadsheet cell.</p>
        <div className="hero-actions">
          <Link to="/signin/?mode=signup" className="join">Sign up <ArrowRight size={20}/></Link>
          <a href="#film"><Play size={16} fill="currentColor"/> Watch film <span>1:30</span></a>
        </div>
      </div>
      <Example paused={paused} onPause={()=>setPaused(!paused)}/>
    </section>
    <div className="formats" aria-label="Supported document types">
      {[[FileText,'PDF'],[FileType2,'Word'],[FileSpreadsheet,'Excel'],[FileChartColumn,'PowerPoint']].map(([Icon,name])=>
        <span key={name}><Icon size={28}/>{name}</span>)}
    </div>
    <div id="workflow" className="workflow">
      <div className="tour-heading"><h2>How Citely works</h2>
        <Link to="/workspace" className="preview-open">Explore the workspace <ArrowUpRight size={20}/></Link>
      </div>
      <div className="project-story">
      {tour.map(([Icon, key, label, title, copy, href, link, alt],i) =>
        <section key={key} id={key} className="tour-row">
          <div className="chapter">
            <span><Icon/> {label}</span>
            <h3>{title}</h3><p>{copy}</p>
            <Link to={href}>{link} <ArrowRight size={20}/></Link>
          </div>
          <div className="tour-stage">
            <picture className="tour-loop">
              {!paused && <source media="(prefers-reduced-motion: no-preference)" srcSet={asset('/tour/'+key+'.gif')}/>}
              <img loading="lazy" src={asset('/tour/'+key+'.webp')} alt={alt} width="960" height="630"/>
            </picture>
            <div className="folio">
              Riverside Garden <i/> 0{i+1} / 04
              <button onClick={()=>setPaused(!paused)} aria-label={paused ? 'Resume animations' : 'Pause animations'}>
                {paused ? <Play size={17}/> : <Pause size={17}/>}
              </button>
            </div>
          </div>
        </section>
      )}
      </div>
    </div>
    <Film/>
    <section className="reading-list reveal">
      <h2>From the journal</h2>
      {[['how-citely-works','How Citely finds an answer'],['organizations','Set up an organization'],['team-chat','Review a budget in team chat']].map(([slug, label]) =>
        <Link key={slug} to={'/blog/'+slug}><div className="print" aria-hidden="true">
            <svg viewBox="0 0 320 175">
              {Array.from({length:15},(_,i)=>
                <rect key={i} x="91" y="19" width="138" height="138" rx={slug==='team-chat'?69:10}
                  transform={slug==='how-citely-works' ? 'rotate('+i*6+' 160 88) scale('+ (1-i*.045)+') translate('+i*9+' '+i*5+')'
                    : 'translate('+(i-7)*8+' 0) rotate('+(slug==='organizations'?i*2:0)+' 160 88)'}/>
              )}
            </svg>
          </div>
          <span>{label}<ArrowUpRight/></span></Link>
      )}
    </section>
    <section className="experience-faq reveal" id="faq">
      <div><h2>Questions?</h2><Link to="/faq">All frequently asked questions <ArrowRight size={20}/></Link></div>
      <FAQ items={faqs.slice(0,5)}/>
    </section>
    <section className="last-word reveal"><h2>Ask your first question.</h2><Link to="/signin/?mode=signup" className="join">Sign up <ArrowRight/></Link></section>
    <a href="#" className="to-top" aria-label="Back to top"><ArrowUp/></a>
  </div>;
}
