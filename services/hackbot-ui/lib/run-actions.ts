import type { RunAction, RunDoc } from "./types";

const TRY_PUSH = "try_server.push";

export function isTrySubmissionPending(
  run: Pick<RunDoc, "agent" | "status" | "summary" | "inputs">,
  actions: RunAction[]
): boolean {
  if (
    run.agent !== "perf-regression" ||
    run.status !== "succeeded" ||
    !run.summary?.actions?.some((action) => action.type === TRY_PUSH)
  ) {
    return false;
  }
  const submission = actions.find((action) => action.type === TRY_PUSH);
  return (
    !submission ||
    submission.status === "applying" ||
    (submission.status === "pending" && run.inputs.require_review !== true)
  );
}
