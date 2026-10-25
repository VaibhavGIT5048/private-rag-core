import { ReviewStatus } from "@/components/Auth";
import { pageMetadata } from '@/lib/seo';
// No Suspense boundary: ReviewStatus reads no search params. A boundary made the prerendered page
// hold the loader twice (a hidden copy in React's streaming scaffold plus the visible one) until
// hydration cleared it, and flashed a "Loading…" fallback before the loader.
export default function Page() {
  return <ReviewStatus />;
}
export const metadata = pageMetadata({route:'/review/',title:'Account review | Citely',privatePage:true});
