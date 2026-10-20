import { test } from 'node:test';
import assert from 'node:assert/strict';
import { deployment } from '../deploy.config.mjs';
import { absoluteFor, PUBLIC_ROUTES, faqSchema } from '../lib/seo-data.mjs';
import { readFileSync } from 'node:fs';
test('deployment defaults and normalized production/dev shapes',()=>{
  assert.deepEqual(deployment({}),{BASE_PATH:'',SITE_URL:'https://citelyapp.tech',NOINDEX:false});
  for(const BASE_PATH of ['/dev',' /dev/ ','/dev///']) {
    const d=deployment({BASE_PATH});
    assert.equal(d.SITE_URL,'https://citelyapp.tech/dev');assert.equal(d.NOINDEX,true);
    assert.equal(absoluteFor(d.SITE_URL,'/about/'),'https://citelyapp.tech/dev/about/');
    assert.equal(absoluteFor(d.SITE_URL,'/og-default.png'),'https://citelyapp.tech/dev/og-default.png');
  }
  assert.equal(deployment({BASE_PATH:'/',SITE_URL:'https://citelyapp.tech/'}).BASE_PATH,'');
  assert.equal(deployment({NEXT_PUBLIC_BASE_PATH:'/dev',SITE_URL:'http://localhost:8000/dev/'}).SITE_URL,'http://localhost:8000/dev');
  assert.equal(deployment({NEXT_PUBLIC_NOINDEX:'true'}).NOINDEX,true);
});
test('invalid and conflicting deployment settings fail explicitly',()=>{
  for(const env of [
    {SITE_URL:''},{SITE_URL:'citelyapp.tech'},{SITE_URL:'ftp://example.com'},{SITE_URL:'https://user:pass@example.com'},
    {SITE_URL:'https://example.com?q=x'},{SITE_URL:'https://example.com/#a'},
    {BASE_PATH:'dev'},{BASE_PATH:'//dev'},{BASE_PATH:'/a/../dev'},{BASE_PATH:'/dev?x'},
    {BASE_PATH:'/dev',NEXT_PUBLIC_BASE_PATH:''},{BASE_PATH:'',NEXT_PUBLIC_SITE_URL:'https://citelyapp.tech/dev'},
    {BASE_PATH:'/dev',SITE_URL:'https://citelyapp.tech'}, {SITE_URL:'https://a.com',NEXT_PUBLIC_SITE_URL:'https://b.com'},
    {BASE_PATH:'/dev',NEXT_PUBLIC_NOINDEX:'false'},{NEXT_PUBLIC_NOINDEX:'yes'}
  ]) assert.throws(()=>deployment(env),JSON.stringify(env));
});
test('sitemap allowlist excludes privacy and all private routes',()=>{
  const documentationRoutes=['/documentation/','/documentation/architecture/','/documentation/ingestion-pipeline/','/documentation/retrieval/','/documentation/answer-generation/','/documentation/source-viewers/','/documentation/citations-annotations/','/documentation/security-privacy/','/documentation/interactive-demo/'];
  assert.deepEqual(PUBLIC_ROUTES,['/blog/', '/faq/', '/documentation/getting-started/', '/blog/verify-ai-answers/', '/blog/rag-vs-chatbot/', '/blog/build-a-research-library/', '/blog/ai-document-question-answering/', '/blog/document-chat-source-citations/', '/blog/evidence-grounded-research-assistant/','/','/how-it-works/','/features/document-chat/','/features/source-citations/','/about/','/ai-document-question-answering/','/document-chat-source-citations/','/evidence-grounded-research-assistant/','/verify-ai-answers/','/rag-vs-chatbot/',...documentationRoutes]);
  for(const route of PUBLIC_ROUTES.filter(route=>!route.startsWith('/documentation/') && !route.startsWith('/blog/'))) assert.ok(readFileSync(new URL(`../app${route}page.tsx`,import.meta.url),'utf8'));
  assert.match(readFileSync(new URL('../app/documentation/[slug]/page.tsx',import.meta.url),'utf8'),/generateStaticParams/);
  assert.ok(!PUBLIC_ROUTES.some(route=>['/privacy/','/signin/','/home/','/workbench/'].includes(route)));
});
test('public demo entry requires an explicit synthetic-data notice',()=>{
  const demo=readFileSync(new URL('../components/ProductDemo.tsx',import.meta.url),'utf8');
  assert.match(demo,/synthetic documents/);
  assert.match(demo,/does not upload your files/);
  assert.match(demo,/Continue to full demo/);
  assert.doesNotMatch(demo,/<iframe/);
});
test('FAQ schema has the same questions and answers as the shared visible data',()=>{
  const src=readFileSync(new URL('../lib/faq.ts',import.meta.url),'utf8');
  const faq=Function(src.replace('export const FAQ_CONTENT =','return'))();
  assert.deepEqual(faqSchema(faq).mainEntity.map(q=>({q:q.name,a:q.acceptedAnswer.text})),faq);
  assert.match(readFileSync(new URL('../components/Marketing.tsx',import.meta.url),'utf8'),/import \{ FAQ_CONTENT \} from '@\/lib\/faq'/);
});
test('GEO knowledge surface is explicit and public-only',()=>{
  const llms=readFileSync(new URL('../app/llms.txt/route.ts',import.meta.url),'utf8');
  assert.match(llms,/## Core capabilities/);
  assert.match(llms,/## Important limitations/);
  assert.match(llms,/\/documentation\/security-privacy\//);
  for(const route of ['/signin/','/home/','/workbench/','/privacy/'])
    assert.doesNotMatch(llms,new RegExp(route.replaceAll('/','\\/')));
});
test('public content pages expose WebPage and breadcrumb relationships',()=>{
  const src=readFileSync(new URL('../components/ContentPage.tsx',import.meta.url),'utf8');
  assert.match(src,/'@type':'WebPage'/);
  assert.match(src,/'@type':'BreadcrumbList'/);
  assert.match(src,/isPartOf/);
});
test('legacy GEO guides retain public routes and canonical journal articles with FAQ markup',()=>{
  const wrapper=readFileSync(new URL('../components/original-plus/Page.jsx',import.meta.url),'utf8');
  assert.match(wrapper,/faqSchema/);
  assert.match(wrapper,/faqs.slice\(1,3\)/);
  for (const route of ['/ai-document-question-answering/','/document-chat-source-citations/','/evidence-grounded-research-assistant/','/verify-ai-answers/','/rag-vs-chatbot/']) {
    assert.ok(PUBLIC_ROUTES.includes(route));
    assert.ok(PUBLIC_ROUTES.includes('/blog'+route));
    const source=readFileSync(new URL(`../app${route}page.tsx`,import.meta.url),'utf8');
    assert.ok(source.includes(`route:'/blog${route}'`));
    assert.match(source,/page="article"/);
  }
});
test('the organization entity names its official profiles',()=>{
  assert.match(readFileSync(new URL('../app/page.tsx',import.meta.url),'utf8'),/sameAs:SOCIAL_PROFILES/);
  assert.match(readFileSync(new URL('../app/llms.txt/route.ts',import.meta.url),'utf8'),/## Official identity/);
});
