import { Suspense } from "react";
import { RequireAuth } from "@/components/Shell";
import { Home } from "@/components/Workspace";
export default function Page() {
  return (
    <RequireAuth>
      <Suspense fallback={<div>Loading…</div>}>
        <Home />
      </Suspense>
    </RequireAuth>
  );
}
