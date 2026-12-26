import { Suspense } from "react";

import { RecentRuns } from "@/components/RecentRuns";
import { TriggerForm } from "@/components/TriggerForm";
import { Panel } from "@/components/ui";

export default function HomePage() {
  return (
    <>
      <Panel title="Trigger a run">
        <Suspense fallback={null}>
          <TriggerForm />
        </Suspense>
      </Panel>

      <Suspense
        fallback={
          <Panel title="Recent runs">
            <p className="text-muted">Loading…</p>
          </Panel>
        }
      >
        <RecentRuns />
      </Suspense>
    </>
  );
}
