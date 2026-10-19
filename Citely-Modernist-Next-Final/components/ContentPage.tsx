import Link from 'next/link';
import { OPEN_SIGNUP } from '@/config';
import { Footer } from './Marketing';
import { StructuredData } from './StructuredData';
import { absolute, faqSchema } from '@/lib/seo';
import { ProductScreenshot } from './ProductScreenshot';
const screenshots: Record<string, {name:string;alt:string;caption:string}> = {
  '/how-it-works/': {name:'library',alt:'Citely file library with a garden plan, volunteer checklist and planting schedule ready to open.',caption:'Start with your documents, organised in one workspace.'},
  '/features/document-chat/': {name:'document-chat',alt:'A question about a community garden answered beside the original document, with a page-one citation.',caption:'Ask a question and inspect the source beside the answer.'},
  '/features/source-citations/': {name:'source-citation',alt:'The selected citation highlights only the garden opening date and volunteer schedule in the source reader.',caption:'Follow a citation to its exact passage.'},
  '/about/': {name:'workspace',alt:'Citely workspace showing a source document, a cited conversation and working notes together.',caption:'Your sources, conversation and working notes, together.'},
};
// Question-led guides, cross-linked so each one is reachable from the others.
export const GUIDES = [
  {route:'/ai-document-question-answering/',label:'AI document question answering'},
  {route:'/document-chat-source-citations/',label:'Document chat with source citations'},
  {route:'/evidence-grounded-research-assistant/',label:'Evidence-grounded research assistant'},
  {route:'/verify-ai-answers/',label:'How to verify AI answers'},
  {route:'/rag-vs-chatbot/',label:'RAG document chat versus a chatbot'},
];
export function ContentPage({title, intro, sections, route, faq}: {title:string; intro:string; sections:{heading:string;body:string}[];route:string;faq?:{q:string;a:string}[]}) {
  const related = GUIDES.filter(g => g.route !== route);
  return <><StructuredData data={{'@context':'https://schema.org','@type':'WebPage',name:title,description:intro,url:absolute(route),isPartOf:{'@type':'WebSite','@id':absolute('/')+'#website',name:'Citely',url:absolute('/')},publisher:{'@id':absolute('/')+'#organization'}}} />
    <StructuredData data={{'@context':'https://schema.org','@type':'BreadcrumbList',itemListElement:[{'@type':'ListItem',position:1,name:'Citely',item:absolute('/')},{'@type':'ListItem',position:2,name:title,item:absolute(route)}]}} />
    {faq && <StructuredData data={faqSchema(faq)} />}
    <article className="workflow-section content-page">
      <div className="section-label"><span>CITELY / IN PRACTICE</span><span>BETA</span></div>
      <div className="workflow-intro">
        <h1>{title}</h1>
        <p>{intro}</p>
        {screenshots[route] && <ProductScreenshot {...screenshots[route]} />}
        {sections.map((s,index)=><section key={s.heading} style={{marginTop:40}}><h2 style={{fontSize:'clamp(1.5rem,3vw,2rem)'}}>{s.heading}</h2><p>{s.body}</p>{route==='/how-it-works/' && index===2 && <ProductScreenshot {...screenshots['/features/source-citations/']} />}</section>)}
        {faq && <section style={{marginTop:40}}><h2 style={{fontSize:'clamp(1.5rem,3vw,2rem)'}}>Frequently asked questions</h2>{faq.map(f=><div key={f.q}><h3>{f.q}</h3><p>{f.a}</p></div>)}</section>}
        {GUIDES.some(g => g.route === route) && <nav aria-label="Related guides" style={{marginTop:40}}><h2 style={{fontSize:'clamp(1.25rem,2.5vw,1.5rem)'}}>Related guides</h2><ul>{related.map(g=><li key={g.route}><Link className="text-link" href={g.route}>{g.label}</Link></li>)}</ul></nav>}
        <p>{OPEN_SIGNUP ? <Link className="text-link" href="/signin/?mode=signup">Create an account ↗</Link> : <Link className="text-link" href="/try-demo/">Try demo ↗</Link>}</p>
      </div>
    </article><Footer /></>;
}
