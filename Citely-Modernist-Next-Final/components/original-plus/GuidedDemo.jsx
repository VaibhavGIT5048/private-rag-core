// The hero's guided demo: the real Citely demo, one captured screen per step, with the real button to press marked
// where it is on the screen. Each step waits for the visitor; if nothing happens for STEP_MS while the demo is on screen,
// it does itself. Steps and moves: guide.mjs. Pictures and button places: scripts/capture/landing.capture.ts.
import React, {useEffect, useReducer, useRef, useState} from "react";
import {ArrowRight, RotateCcw} from "lucide-react";
import {asset} from "@/lib/config";
import {Link} from "./ui";
import {STEPS, STEP_MS, guide} from "./guide.mjs";
import spots from "../../public/original/assets/product-screenshots/demo-steps.json";

const hints = {
  upload: 'Add a document: press Upload files.', pick: 'Choose the sample customer research memo.',
  open: 'The memo is ready. Open it.', ask: 'Ask Citely a question about it.',
  cite: 'Open the citation to see the exact passage.', done: 'That’s Citely. Try it with your own files.',
};
const shot = (step, theme) => asset(`/original/assets/product-screenshots/demo-${step}-${theme}.jpg`);

export default function GuidedDemo() {
  const [step, dispatch] = useReducer(guide, 'upload');
  const root = useRef(), spotRef = useRef(), [seen, setSeen] = useState(false), moved = useRef(false);
  // The countdown runs only while the demo is on screen.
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
  // A keyboard user who just pressed a spot keeps their place: the focus moves to the next one.
  useEffect(() => {
    if (moved.current) { moved.current = false; (spotRef.current || root.current.querySelector('.gd-restart'))?.focus(); }
    const next = STEPS[STEPS.indexOf(step) + 1];           // the next screen is fetched ahead, so it shows at once
    if (next) for (const t of ['light', 'dark']) { const img = new Image(); img.src = shot(next, t); }
  }, [step]);
  const press = () => { moved.current = root.current.contains(document.activeElement); dispatch({type: 'do', step}); };
  const spot = spots[step];
  return <section ref={root} className="hero-window guided-demo" data-step={step} data-seen={seen} aria-label="Try Citely with sample files">
    <div className="window-bar" aria-hidden="true"><i/><i/><i/><span>Citely demo · sample files</span>
      <em>{step === 'done' ? 'Done' : `Step ${STEPS.indexOf(step) + 1} of 5`}</em></div>
    <div className="gd-shot">
      <img className="theme-light" src={shot(step, 'light')} alt={`The Citely workspace: ${hints[step]}`} width="1440" height="860" fetchPriority="high"/>
      <img className="theme-dark" src={shot(step, 'dark')} alt="" width="1440" height="860"/>
      {spot && <button ref={spotRef} type="button" className="gd-spot" onClick={press} aria-label={spot.label}
        style={{left: spot.x * 100 + '%', top: spot.y * 100 + '%', width: spot.w * 100 + '%', height: spot.h * 100 + '%'}}/>}
    </div>
    <div className="gd-hint">
      {step !== 'done' && <svg key={step} className="gd-ring" viewBox="0 0 20 20" aria-hidden="true"><circle cx="10" cy="10" r="8"/><circle className="gd-ring-run" cx="10" cy="10" r="8" pathLength="1" style={{animationDuration: STEP_MS + 'ms'}}/></svg>}
      <span role="status">{hints[step]}</span>
      {step === 'done' && <><Link to="/signin/?mode=signup" className="join gd-signup">Sign up <ArrowRight size={16}/></Link>
        <button type="button" className="gd-restart" onClick={() => { moved.current = true; dispatch({type: 'restart'}); }}><RotateCcw size={14}/>Start again</button></>}
    </div>
  </section>;
}
