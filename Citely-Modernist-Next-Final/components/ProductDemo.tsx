"use client";
import {useEffect,useRef} from 'react';
import {asset} from '@/config';
export function ProductDemo(){
 const frame=useRef<HTMLIFrameElement>(null);
 useEffect(()=>{const node=frame.current;const sync=()=>node?.contentWindow?.postMessage({type:'citely-demo-theme',theme:document.documentElement.dataset.theme||'light'},location.origin);const observer=new MutationObserver(sync);observer.observe(document.documentElement,{attributes:true,attributeFilter:['data-theme']});node?.addEventListener('load',sync);return()=>{observer.disconnect();node?.removeEventListener('load',sync);};},[]);
 return <div className="product-demo" data-testid="sample-demo"><div className="product-demo-heading"><div><span className="tiny-label">TAKE A LOOK AROUND</span><p>Your files. Your workspace. Try the whole flow.</p></div><a className="btn" href={asset('/demo.html')} target="_blank" rel="noopener">Open full demo ↗</a></div><iframe ref={frame} src={asset('/demo.html')} title="Citely interactive sample workspace" loading="lazy" allow="clipboard-write"/><p className="product-demo-caption">Start with a file, or try Upload to add a prepared sample. Everything stays in this demo.</p></div>;
}
