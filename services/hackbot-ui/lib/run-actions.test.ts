import assert from "node:assert/strict";
import test from "node:test";
import { isTrySubmissionPending } from "./run-actions.ts";
import type { RunAction, RunDoc } from "./types.ts";

const run = {
  agent: "perf-regression",
  status: "succeeded",
  inputs: {},
  summary: {
    status: "ok",
    error: null,
    findings: {},
    actions: [{ type: "try_server.push" }],
  },
} satisfies Pick<RunDoc, "agent" | "status" | "summary" | "inputs">;

function submission(status: RunAction["status"]): RunAction {
  return {
    idx: 0,
    type: "try_server.push",
    params: {},
    ref: null,
    status,
    result: null,
    error: null,
    applied_at: null,
  };
}

test("refreshes until the recorded Try action is applied or fails", () => {
  assert.equal(isTrySubmissionPending(run, []), true);
  assert.equal(isTrySubmissionPending(run, [submission("pending")]), true);
  assert.equal(isTrySubmissionPending(run, [submission("applying")]), true);
  assert.equal(isTrySubmissionPending(run, [submission("applied")]), false);
  assert.equal(isTrySubmissionPending(run, [submission("failed")]), false);
});

test("waits for review only until the pending action can be shown", () => {
  const reviewedRun = { ...run, inputs: { require_review: true } };
  assert.equal(isTrySubmissionPending(reviewedRun, []), true);
  assert.equal(isTrySubmissionPending(reviewedRun, [submission("pending")]), false);
  assert.equal(isTrySubmissionPending(reviewedRun, [submission("applying")]), true);
});

test("leaves runs without a submitted perf-regression action alone", () => {
  assert.equal(isTrySubmissionPending({ ...run, summary: null }, []), false);
  assert.equal(isTrySubmissionPending({ ...run, agent: "bug-fix" }, []), false);
  assert.equal(isTrySubmissionPending({ ...run, status: "failed" }, []), false);
});
