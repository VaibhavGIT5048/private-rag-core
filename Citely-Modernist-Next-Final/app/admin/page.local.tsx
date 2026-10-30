// /admin exists only in builds made with CITELY_LOCAL_ADMIN=1 (the CI test build, or a local
// run). The real admin console is the separate admin.citelyapp.tech build, whose home page it is;
// citelyapp.tech, dev and hack have no /admin page. See pageExtensions in next.config.ts.
import AdminApp from "@/components/Admin";
import { pageMetadata } from '@/lib/seo';
export const metadata = pageMetadata({route:'/admin/',title:'Admin | Citely',privatePage:true});
export default function Page() {
  return <AdminApp />;
}
