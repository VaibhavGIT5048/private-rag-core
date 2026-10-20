import OriginalPage from '@/components/original-plus/Page';
import {articles} from '@/components/original-plus/data.mjs';
import {pageMetadata} from '@/lib/seo';
const article=articles.find(a=>a.slug==='ai-document-question-answering')!;
export const metadata=pageMetadata({route:'/blog/ai-document-question-answering/',title:article.title+' | Citely',description:article.summary});
export default function Page(){return <OriginalPage page="article" slug="ai-document-question-answering"/>;}
