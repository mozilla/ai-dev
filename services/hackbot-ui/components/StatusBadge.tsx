import { Badge, type BadgeTone } from "./ui";

const TONES: Record<string, BadgeTone> = {
  pending: "warning",
  running: "info",
  succeeded: "success",
  failed: "danger",
  timed_out: "danger",
};

// The status of a run, or of an action it proposed.
export function StatusBadge({ status }: { status: string }) {
  return <Badge tone={TONES[status]}>{status.replaceAll("_", " ")}</Badge>;
}
