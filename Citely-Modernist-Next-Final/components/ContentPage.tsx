import Link from 'next/link';
import { Footer } from './Marketing';
import { StructuredData } from './StructuredData';
import { absolute } from '@/lib/seo';
export function ContentPage({title, intro, sections, route}: {title:string; intro:string; sections:{heading:string;body:string}[];route:string}) {
  return <>{route.startsWith('/features/') && <StructuredData data={{'@context':'https://schema.org','@type':'BreadcrumbList',itemListElement:[{'@type':'ListItem',position:1,name:'Citely',item:absolute('/')},{'@type':'ListItem',position:2,name:title,item:absolute(route)}]}} />}
    <article className="workflow-section" style={{paddingTop:64,paddingBottom:64}}>
      <div className="section-label"><span>CITELY / IN PRACTICE</span><span>BETA</span></div>
      <div className="workflow-intro" style={{maxWidth:880,marginTop:40}}>
        <h1 style={{fontSize:'clamp(2.5rem,6vw,5rem)',lineHeight:1.05,letterSpacing:'-.04em'}}>{title}</h1>
        <p>{intro}</p>
        {sections.map(s=><section key={s.heading} style={{marginTop:40}}><h2 style={{fontSize:'clamp(1.5rem,3vw,2rem)'}}>{s.heading}</h2><p>{s.body}</p></section>)}
        <p><Link className="text-link" href="/signin/">Open Citely ↗</Link></p>
      </div>
    </article><Footer /></>;
}
