import OriginalPage from '@/components/original-plus/Page';
import {pageMetadata} from '@/lib/seo';
export const metadata=pageMetadata({route:'/blog/',title:'The Citely Journal | Citely'});
export default function Page(){return <OriginalPage page="blog"/>;}
