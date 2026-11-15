import { Suspense } from "react";
import { LinkPage } from "@/components/Auth";
export default function Page() {
  return (
    <Suspense fallback={<div className="status-page">Loading…</div>}>
      <LinkPage kind="signin" />
    </Suspense>
  );
}
import { pageMetadata } from '@/lib/seo';
export const metadata = pageMetadata({route:'/confirm-signin/',title:'Confirm sign-in | Citely',privatePage:true});
