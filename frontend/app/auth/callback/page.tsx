import { Suspense } from "react";
import { SignIn, AccountPage } from "@/components/Auth";
export default function Page() {
  return (
    <Suspense fallback={<div className="status-page">Loading…</div>}>
      <AccountPage kind="callback" />
    </Suspense>
  );
}
