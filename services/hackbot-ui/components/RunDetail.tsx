"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useRef, useState } from "react";

import { updateRunStatus } from "@/lib/store";
import {
  isFailed,
  isTerminal,
  type RunAction,
  type RunDoc,
  type RunRef,
} from "@/lib/types";
import { FindingsView } from "./FindingsView";
import { Markdown } from "./Markdown";
import { PATCH_ARTIFACT, PatchView } from "./PatchView";
import { StatusBadge } from "./StatusBadge";
import { parseTestPlan, TestPlanView } from "./TestPlanView";
import {
  Button,
  ErrorBanner,
  Key,
  KeyValues,
  linkClass,
  LogBlock,
  Panel,
  Value,
} from "./ui";

// What a proposed action would write, rendered under its row so the reviewer
// approves the actual text and not just an action type. Each entry lists the
// params whose text is shown. A Phabricator update carries a title and summary
// only when it rewords the existing revision's; the patch itself is previewed
// by PatchView.
const ACTION_PREVIEWS: Record<string, { label: string; fields: string[] }> = {
  "bugzilla.add_comment": {
    label: "Comment preview",
    fields: ["text"],
  },
  "phabricator.submit_patch": {
    label: "Revision preview",
    fields: ["title", "summary"],
  },
  "phabricator.update_patch": {
    label: "Revision preview",
    fields: ["title", "summary"],
  },
  "github.submit_patch": {
    label: "Pull request preview",
    fields: ["title", "body"],
  },
  "feedback.report_problem": {
    label: "Feedback preview",
    fields: ["title", "message"],
  },
};

function actionPreview(
  action: RunAction
): { label: string; text: string } | null {
  const preview = ACTION_PREVIEWS[action.type];
  if (!preview) return null;
  const text = (v: unknown): string =>
    typeof v === "string" && v.trim() ? v : "";
  const body = preview.fields
    .map((field) => text(action.params?.[field]))
    .filter(Boolean)
    .join("\n\n");
  return body ? { label: preview.label, text: body } : null;
}

const POLL_MS = 4000;

function formatBytes(n: number): string {
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
  return `${(n / (1024 * 1024)).toFixed(1)} MB`;
}

// Link to the proxy route, which redirects to a signed download URL. Each path
// segment is encoded individually so subfolders survive the catch-all route.
function artifactHref(runId: string, name: string): string {
  const encoded = name.split("/").map(encodeURIComponent).join("/");
  return `/api/runs/${encodeURIComponent(runId)}/artifacts/${encoded}`;
}

// The agent's completion output lives in summary.findings. We surface a
// free-text "log"/"output" field as a log pane when present, and always show
// the full structured findings as JSON.
function extractLog(run: RunDoc): string | null {
  const f = run.summary?.findings;
  if (!f) return null;
  for (const key of ["log", "output", "transcript", "stdout", "message"]) {
    const v = (f as Record<string, unknown>)[key];
    if (typeof v === "string" && v.trim()) return v;
  }
  return null;
}

export function RunDetail({
  runId,
  tracesUrl,
}: {
  runId: string;
  tracesUrl: string;
}) {
  const router = useRouter();
  const [run, setRun] = useState<RunDoc | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [polling, setPolling] = useState(true);
  const [actions, setActions] = useState<RunAction[] | null>(null);
  const [applying, setApplying] = useState(false);
  const [applyError, setApplyError] = useState<string | null>(null);
  const [retriggering, setRetriggering] = useState(false);
  const [retriggerError, setRetriggerError] = useState<string | null>(null);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);

  const fetchRun = useCallback(async () => {
    try {
      const res = await fetch(`/api/runs/${runId}`);
      const body = await res.json();
      if (!res.ok)
        throw new Error(body?.error ?? `Request failed (${res.status})`);
      const doc = body as RunDoc;
      setRun(doc);
      setError(null);
      updateRunStatus(runId, doc.status);
      if (isTerminal(doc.status)) {
        setPolling(false);
        return false;
      }
      return true;
    } catch (err) {
      setError((err as Error).message);
      return true; // keep retrying transient errors
    }
  }, [runId]);

  useEffect(() => {
    let cancelled = false;
    async function loop() {
      const keepGoing = await fetchRun();
      if (!cancelled && keepGoing) {
        timer.current = setTimeout(loop, POLL_MS);
      }
    }
    loop();
    return () => {
      cancelled = true;
      if (timer.current) clearTimeout(timer.current);
    };
  }, [fetchRun]);

  const fetchActions = useCallback(async () => {
    try {
      const res = await fetch(`/api/runs/${runId}/actions`);
      const body = await res.json();
      if (!res.ok)
        throw new Error(body?.error ?? `Request failed (${res.status})`);
      setActions(body as RunAction[]);
    } catch (err) {
      // Non-fatal: the actions section just stays hidden.
      setApplyError((err as Error).message);
    }
  }, [runId]);

  // Actions are recorded once the run completes; fetch them then.
  useEffect(() => {
    if (run && isTerminal(run.status)) fetchActions();
  }, [run, fetchActions]);

  const applyActions = useCallback(async () => {
    setApplying(true);
    setApplyError(null);
    try {
      const res = await fetch(`/api/runs/${runId}/actions`, { method: "POST" });
      const body = await res.json();
      if (!res.ok)
        throw new Error(body?.error ?? `Request failed (${res.status})`);
      setActions(body as RunAction[]);
    } catch (err) {
      setApplyError((err as Error).message);
    } finally {
      setApplying(false);
    }
  }, [runId]);

  const retrigger = useCallback(async () => {
    setRetriggering(true);
    setRetriggerError(null);
    try {
      const res = await fetch(`/api/runs/${runId}/retrigger`, {
        method: "POST",
      });
      const body = await res.json();
      if (!res.ok)
        throw new Error(body?.error ?? `Request failed (${res.status})`);
      // Left disabled through the navigation; the remount clears it.
      router.push(`/runs/${(body as RunRef).run_id}`);
    } catch (err) {
      setRetriggerError((err as Error).message);
      setRetriggering(false);
    }
  }, [runId, router]);

  if (!run && error) {
    return <ErrorBanner>{error}</ErrorBanner>;
  }
  if (!run) {
    return <p className="text-muted">Loading run…</p>;
  }

  const log = extractLog(run);
  const findings = run.summary?.findings ?? {};
  const hasFindings = Object.keys(findings).length > 0;
  // The QA agent gets its own purpose-built view; its plan lives on the
  // TestRail action, so findings are usually empty (raw data is in summary.json).
  const testPlan =
    run.agent === "test-plan-generator"
      ? parseTestPlan(findings, actions)
      : null;

  // Both pending and failed actions are (re)applied by the apply endpoint — it
  // skips only already-applied ones — so one button covers applying and retry.
  const pendingActions =
    actions?.filter((action) => action.status === "pending").length ?? 0;
  const failedActions =
    actions?.filter((action) => action.status === "failed").length ?? 0;
  const applyLabel =
    pendingActions && failedActions
      ? "Apply pending & retry failed actions"
      : failedActions
        ? "Retry failed actions"
        : "Apply pending actions";

  const hasPatch = run.artifacts.some((a) => a.name === PATCH_ARTIFACT);

  const canRetrigger = isFailed(run.status);
  const retriggerLabel = retriggering
    ? "Currently retriggering"
    : canRetrigger
      ? "Retrigger with same inputs"
      : run.status === "succeeded"
        ? "Run succeeded, cannot retrigger"
        : "Run in progress, cannot retrigger";

  return (
    <>
      <div className="mb-4 flex items-center justify-between">
        <div className="flex items-center gap-3">
          <StatusBadge status={run.status} />
          {polling && (
            <span className="inline-flex items-center gap-2 text-[13px] text-muted">
              <span className="size-2 animate-pulse rounded-full bg-info" />{" "}
              live — refreshing every {POLL_MS / 1000}s
            </span>
          )}
        </div>
        <Link href="/" className="text-muted hover:underline">
          ← all runs
        </Link>
      </div>

      {error && <ErrorBanner>Refresh error: {error}</ErrorBanner>}
      {retriggerError && (
        <ErrorBanner>Retrigger failed: {retriggerError}</ErrorBanner>
      )}

      <Panel title="Run">
        <KeyValues>
          <Key>Run ID</Key>
          <Value>{run.run_id}</Value>
          <Key>Agent</Key>
          <Value>{run.agent}</Value>
          <Key>Inputs</Key>
          <Value>{JSON.stringify(run.inputs)}</Value>
          <Key>Created</Key>
          <Value>{new Date(run.created_at).toLocaleString()}</Value>
          <Key>Updated</Key>
          <Value>{new Date(run.updated_at).toLocaleString()}</Value>
          {run.execution_name && (
            <>
              <Key>Execution</Key>
              <Value>{run.execution_name}</Value>
            </>
          )}
          <Key>Traces</Key>
          <Value>
            <a
              className={linkClass}
              href={tracesUrl}
              target="_blank"
              rel="noreferrer"
            >
              Weave
            </a>
          </Value>
        </KeyValues>
        <Button
          variant="secondary"
          className="mt-3"
          onClick={retrigger}
          disabled={retriggering || !canRetrigger}
        >
          {retriggerLabel}
        </Button>
      </Panel>

      {run.error && (
        <Panel title="Error">
          <LogBlock>{run.error}</LogBlock>
        </Panel>
      )}

      {log && (
        <Panel title="Agent log">
          <LogBlock>{log}</LogBlock>
        </Panel>
      )}

      {testPlan ? (
        <TestPlanView testPlan={testPlan} />
      ) : (
        hasFindings && <FindingsView findings={findings} />
      )}

      {actions && actions.length > 0 && (
        <Panel title={`Actions (${actions.length})`}>
          {applyError && <ErrorBanner>{applyError}</ErrorBanner>}
          <ul className="mb-3 divide-y divide-line">
            {actions.map((action) => {
              const preview = actionPreview(action);
              const url =
                typeof action.result?.url === "string"
                  ? action.result.url
                  : null;
              return (
                <li key={action.idx} className="py-2.5">
                  <div className="flex items-center gap-2 text-[13px]">
                    <StatusBadge status={action.status} />
                    <code>{action.type}</code>
                    {url && (
                      <a
                        className={linkClass}
                        href={url}
                        target="_blank"
                        rel="noreferrer"
                      >
                        Open
                      </a>
                    )}
                    {action.error && (
                      <span className="text-muted">{action.error}</span>
                    )}
                  </div>
                  {preview && (
                    <div className="mt-2 pl-1">
                      <div className="mb-1 text-xs text-muted">
                        {preview.label}
                      </div>
                      <Markdown text={preview.text} />
                    </div>
                  )}
                </li>
              );
            })}
          </ul>
          {pendingActions + failedActions > 0 && (
            <Button onClick={applyActions} disabled={applying}>
              {applying ? "Applying…" : applyLabel}
            </Button>
          )}
        </Panel>
      )}

      <Panel title={`Artifacts (${run.artifacts.length})`}>
        {run.artifacts.length === 0 ? (
          <p className="text-muted">
            {isTerminal(run.status)
              ? "No artifacts were produced."
              : "Artifacts appear once the run completes."}
          </p>
        ) : (
          <ul className="divide-y divide-line font-mono text-[13px]">
            {run.artifacts.map((a) => (
              <li key={a.name} className="flex justify-between py-2">
                <a
                  className={linkClass}
                  href={artifactHref(run.run_id, a.name)}
                  target="_blank"
                  rel="noreferrer"
                >
                  {a.name}
                </a>
                <span className="text-muted">{formatBytes(a.size)}</span>
              </li>
            ))}
          </ul>
        )}
      </Panel>

      {hasPatch && <PatchView runId={run.run_id} />}
    </>
  );
}
