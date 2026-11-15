import { Suspense } from "react";
import { SignupLinkPage } from "@/components/Auth";
export default function Page() {
  return (
    <Suspense fallback={<div className="status-page">Loading…</div>}>
      <SignupLinkPage />
    </Suspense>
  );
}
import { pageMetadata } from '@/lib/seo';
export const metadata = pageMetadata({route:'/complete-signup/',title:'Finish sign-up | Citely',privatePage:true});
