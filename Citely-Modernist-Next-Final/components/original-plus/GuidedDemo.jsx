// The hero's guided demo: Citely with three sample files, in five steps. Each step waits for the visitor's click; if
// nothing happens for STEP_MS, it does itself, so nobody is left stuck. Nothing leaves the browser. Steps and moves: guide.mjs.
import React, {useEffect, useReducer, useRef, useState} from "react";
import {Check, ArrowRight, RotateCcw, Highlighter} from "lucide-react";
import {Link} from "./ui";
import {UploadIcon, PdfIcon, SheetIcon, SlidesIcon} from "./icons";
import {STEPS, STEP_MS, guide} from "./guide.mjs";

const at = s => STEPS.indexOf(s);
const hints = {
  upload: 'Upload the sample files to start.', ask: 'Ask a question about them.', open: 'Open the citation to see where the answer came from.',
  highlight: 'Highlight the sentence and add a note.', calculate: 'Now ask Citely to do the math.', done: 'That’s Citely. Try it with your own files.',
};
const files = [[PdfIcon, 'pdf', 'Garden proposal.pdf'], [SheetIcon, 'xls', 'Materials.xlsx'], [SlidesIcon, 'ppt', 'Riverside.pptx']];

export default function GuidedDemo() {
  const [step, dispatch] = useReducer(guide, 'upload');
  const act = s => () => dispatch({type: 'do', step: s});
  // The countdown runs only while the demo is on screen, so nobody comes back to steps they never saw.
  const root = useRef(), [seen, setSeen] = useState(false);
  useEffect(() => {
    const watch = new IntersectionObserver(([entry]) => setSeen(entry.isIntersecting), {threshold: .35});
    watch.observe(root.current);
    return () => watch.disconnect();
  }, []);
  useEffect(() => {
    if (step === 'done' || !seen) return;
    const timer = setTimeout(() => dispatch({type: 'do', step}), STEP_MS);
    return () => clearTimeout(timer);
  }, [step, seen]);
  const past = s => at(step) > at(s);
  return <section ref={root} className="hero-window guided-demo" data-step={step} data-seen={seen} aria-label="Try Citely with sample files">
    <div className="window-bar"><i aria-hidden="true"/><i aria-hidden="true"/><i aria-hidden="true"/><span>Try Citely · sample files</span>
      <em>{step === 'done' ? 'Done' : `Step ${at(step) + 1} of 5`}</em></div>
    <div className="gd-body">
      <aside className="gd-library">
        <small>MY LIBRARY</small>
        {past('upload') ? <ul className="gd-files">
          {files.map(([Icon, kind, name], i) => <li key={name} style={{'--d': i * .15 + 's'}}><span className={'gd-kind ' + kind}><Icon size={15}/></span>{name}<em><Check size={13}/></em></li>)}
        </ul> : <div className="gd-drop">
          <UploadIcon size={24}/>
          <p>Three sample files: a proposal, a materials sheet and kickoff slides.</p>
          <button type="button" className="gd-action" onClick={act('upload')}>Upload sample files</button>
        </div>}
      </aside>
      <div className="gd-chat">
        {!past('upload') && <p className="gd-empty">Your questions and Citely’s answers appear here.</p>}
        {past('ask') && <><p className="gd-q">How many rain barrels do we need?</p>
          <div className="gd-answer"><b className="gd-tile">C</b><p>The garden needs <strong>six rain barrels</strong>.</p>
            <button type="button" className={'gd-cite' + (step === 'open' ? ' gd-target' : '')} onClick={act('open')} disabled={step !== 'open'}><PdfIcon size={14}/>Garden proposal.pdf · p. 3</button></div></>}
        {past('calculate') && <><p className="gd-q">What’s left for seeds after barrels and signs?</p>
          <div className="gd-answer"><b className="gd-tile">C</b><div className="gd-calc">
            <span>Requested <b>$2,050</b></span><span>Barrels <b>− $540</b></span><span>Signs <b>− $310</b></span><span className="total">Left for seeds <b>$1,200</b></span>
          </div></div></>}
        {step === 'ask' && <button type="button" className="gd-suggest gd-target" onClick={act('ask')}>How many rain barrels do we need?</button>}
        {step === 'calculate' && <button type="button" className="gd-suggest gd-target" onClick={act('calculate')}>What’s left for seeds after barrels and signs?</button>}
      </div>
      <div className="gd-viewer">
        {past('open') ? <>
          <div className="gd-viewer-bar"><span><PdfIcon size={14}/>Garden proposal.pdf</span><span>Page 3</span></div>
          <div className="gd-page">
            <small>VOLUNTEER PLAN</small><i/><i/>
            <p className={past('highlight') ? 'gd-marked' : 'gd-cited'}>Install six rain barrels by the shed.</p><i/><i/><i/>
            {step === 'highlight' && <button type="button" className="gd-action gd-target" onClick={act('highlight')}><Highlighter size={14}/>Highlight and add a note</button>}
            {past('highlight') && <div className="gd-note"><small>MY NOTE</small>Six barrels, by the shed. Check the price list.</div>}
          </div>
        </> : <p className="gd-empty">Open a citation to see its source here.</p>}
      </div>
    </div>
    <div className="gd-hint" key={step} role="status">
      {step !== 'done' && <svg className="gd-ring" viewBox="0 0 20 20" aria-hidden="true"><circle cx="10" cy="10" r="8"/><circle className="gd-ring-run" cx="10" cy="10" r="8" pathLength="1" style={{animationDuration: STEP_MS + 'ms'}}/></svg>}
      <span>{hints[step]}</span>
      {step === 'done' && <><Link to="/signin/?mode=signup" className="join gd-signup">Sign up <ArrowRight size={16}/></Link>
        <button type="button" className="gd-restart" onClick={() => dispatch({type: 'restart'})}><RotateCcw size={14}/>Start again</button></>}
    </div>
  </section>;
}
