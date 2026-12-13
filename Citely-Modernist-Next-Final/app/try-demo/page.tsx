import { TryDemo } from '@/components/OpenSignup';
import { pageMetadata } from '@/lib/seo';
export const metadata = pageMetadata({route:'/try-demo/',title:'Sign up | Citely',privatePage:true});
export default function Page() { return <TryDemo />; }
