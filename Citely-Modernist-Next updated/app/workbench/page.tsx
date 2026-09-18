import { Suspense } from "react";
import { RequireAuth } from "@/components/Shell";
import { Workbench } from "@/components/Workspace";
export default function Page() {
  return (
    <RequireAuth>
      <Suspense fallback={<div>Loading…</div>}>
        <Workbench />
      </Suspense>
    </RequireAuth>
  );
}
