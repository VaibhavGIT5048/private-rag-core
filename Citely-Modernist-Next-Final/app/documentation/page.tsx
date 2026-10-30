import OriginalPage from "@/components/original-plus/Page";
import { pageMetadata } from '@/lib/seo';
export const metadata=pageMetadata({route:'/documentation/',title:'Citely Documentation',description:'A structured guide to Citely’s product, architecture, ingestion, retrieval, grounded answers, source viewers and evidence workflow.'});
export default function Page(){return <OriginalPage page="docs"/>;}
