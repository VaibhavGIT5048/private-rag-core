"use client";
import React from 'react';
import {PublicNav, Footer, Landing, Blog, Article, Docs, Info} from './Public';
import {FAQ} from './ui';
import {StructuredData} from '../StructuredData';
import {faqSchema} from '@/lib/seo-data.mjs';
import {faqs} from './data.mjs';
export default function OriginalPage({page='landing', slug=''}) {
 let content;
 if(page==='landing') content=<Landing design="d"/>;
 else if(page==='blog') content=<Blog/>;
 else if(page==='article') content=<Article slug={slug}/>;
 else if(page==='docs') content=<Docs slug={slug}/>;
 else if(page==='faq') content=<><main className="public-content faq-page"><header className="page-intro"><h1>A little clarity<br/>goes a long way.</h1><p>What Citely does, how it works, and what to expect.</p></header><FAQ items={faqs}/></main><Footer/></>;
 else content=<Info page={page}/>;
 const questions=page==='faq'?faqs:['article','docs'].includes(page)?faqs.slice(1,3):[];
 return <div className="original-plus" data-design="d">{questions.length>0&&<StructuredData data={faqSchema(questions.map(([q,a])=>({q,a})))}/>}<PublicNav/>{content}</div>;
}
