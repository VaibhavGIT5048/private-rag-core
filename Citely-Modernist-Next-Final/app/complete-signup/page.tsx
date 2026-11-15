import { Suspense } from "react";
import { LinkPage } from "@/components/Auth";
export default function Page() {
  return (
    <Suspense fallback={<div className="status-page">Loading…</div>}>
      <LinkPage kind="signup" />
    </Suspense>
  );
}
import { pageMetadata } from '@/lib/seo';
export const metadata = pageMetadata({route:'/complete-signup/',title:'Finish sign-up | Citely',privatePage:true});
