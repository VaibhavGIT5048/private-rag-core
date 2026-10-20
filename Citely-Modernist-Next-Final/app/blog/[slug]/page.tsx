import OriginalPage from '@/components/original-plus/Page';
import {articles} from '@/components/original-plus/data.mjs';
import {pageMetadata} from '@/lib/seo';
import {notFound} from 'next/navigation';
export const dynamicParams=false;
export function generateStaticParams(){return articles.map(a=>({slug:a.slug}));}
export async function generateMetadata({params}:{params:Promise<{slug:string}>}){const {slug}=await params;const a=articles.find(a=>a.slug===slug);return a?pageMetadata({route:`/blog/${slug}/`,title:a.title+' | Citely',description:a.summary}):{};}
export default async function Page({params}:{params:Promise<{slug:string}>}){const {slug}=await params;if(!articles.some(a=>a.slug===slug))notFound();return <OriginalPage page="article" slug={slug}/>;}
