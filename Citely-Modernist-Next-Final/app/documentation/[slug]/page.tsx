import OriginalPage from '@/components/original-plus/Page';
import {docTopics} from '@/components/original-plus/data.mjs';
import {pageMetadata} from '@/lib/seo';
import {notFound} from 'next/navigation';
export const dynamicParams=false;
export function generateStaticParams(){return docTopics.map(([slug])=>({slug}));}
export async function generateMetadata({params}:{params:Promise<{slug:string}>}){const {slug}=await params;const topic=docTopics.find(t=>t[0]===slug);return topic?pageMetadata({route:`/documentation/${slug}/`,title:topic[1]+' | Citely',description:topic[2]}):{};}
export default async function Page({params}:{params:Promise<{slug:string}>}){const {slug}=await params;if(!docTopics.some(t=>t[0]===slug))notFound();return <OriginalPage page="docs" slug={slug}/>;}
