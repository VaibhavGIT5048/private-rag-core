import OriginalPage from "@/components/original-plus/Page";
import { pageMetadata } from '@/lib/seo';
export const metadata = pageMetadata({route:"/about/",title:"About Citely | Citely",description:"Citely is an AI document chat workspace that helps people ask questions about their files and inspect the source excerpts behind each answer."});
export default function Page(){return <OriginalPage page="about"/>;}
