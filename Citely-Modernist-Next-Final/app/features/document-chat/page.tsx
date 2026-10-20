import OriginalPage from "@/components/original-plus/Page";
import { pageMetadata } from '@/lib/seo';
export const metadata = pageMetadata({route:"/features/document-chat/",title:"Chat with your documents | Citely",description:"Ask focused questions about uploaded material and inspect the passages used in the response."});
export default function Page(){return <OriginalPage page="features/document-chat"/>;}
