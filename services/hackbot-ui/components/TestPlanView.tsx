import { isPlainObject } from "@/lib/findings-format";
import type { RunAction } from "@/lib/types";
import { Badge, type BadgeTone, linkClass, Panel } from "./ui";

type TestCaseStatus = "passed" | "failed" | "unsuitable";

const RESULT_TONES: Record<TestCaseStatus, BadgeTone> = {
  passed: "success",
  failed: "danger",
  unsuitable: "warning",
};

const CHANNEL_TONES: Record<string, BadgeTone> = {
  nightly: "nightly",
  beta: "info",
  release: "success",
  esr: "warning",
};

const labelClass =
  "mb-2.5 text-xs font-semibold tracking-[0.04em] text-muted uppercase";

interface GeneratedTestCase {
  id: number;
  title: string;
  preconditions: string | null;
  steps: TestStep[];
  result: TestCaseResult | null;
}

interface TestedBuild {
  channel: string;
  version: string;
  buildId: string | null;
  repository: string | null;
  revision: string | null;
}

interface TestStep {
  action: string;
  expectation: string | null;
}

interface TestCaseResult {
  id: number;
  status: TestCaseStatus;
  summary: string;
  failureReason: string | null;
}

export interface TestPlan {
  feature: string;
  generatedTestCases: GeneratedTestCase[];
  summary: string;
  build: TestedBuild | null;
}

function isStatus(value: unknown): value is TestCaseStatus {
  return value === "passed" || value === "failed" || value === "unsuitable";
}

function optionalString(value: unknown): string | null {
  return typeof value === "string" && value.trim() ? value : null;
}

function parseBuild(value: unknown): TestedBuild | null {
  if (
    !isPlainObject(value) ||
    typeof value.channel !== "string" ||
    typeof value.version !== "string"
  ) {
    return null;
  }
  return {
    channel: value.channel,
    version: value.version,
    buildId: optionalString(value.build_id),
    repository: optionalString(value.repository),
    revision: optionalString(value.revision),
  };
}

function parseStep(value: unknown): TestStep | null {
  // Accept legacy string only steps for old run summaries while normalizing new
  // step objects to the action/expectation shape rendered by this view.
  if (typeof value === "string") {
    return { action: value, expectation: null };
  }
  if (!isPlainObject(value) || typeof value.action !== "string") {
    return null;
  }
  return {
    action: value.action,
    expectation:
      typeof value.expectation === "string" ? value.expectation : null,
  };
}

function isTestStep(value: TestStep | null): value is TestStep {
  return value !== null;
}

function parseCaseResult(value: unknown, id: number): TestCaseResult | null {
  if (!isPlainObject(value) || !isStatus(value.status)) {
    return null;
  }
  return {
    id,
    status: value.status,
    summary: typeof value.summary === "string" ? value.summary : "",
    failureReason:
      typeof value.failure_reason === "string" ? value.failure_reason : null,
  };
}

export function parseTestPlan(
  findings: Record<string, unknown>,
  actions: RunAction[] | null = null
): TestPlan | null {
  const testRailAction = actions?.find(
    (action) =>
      action.type === "testrail.submit_test_plan" &&
      isPlainObject(action.params) &&
      Array.isArray(action.params.generated_test_cases)
  );
  const result = testRailAction?.params ?? findings.result;
  if (!isPlainObject(result) || !Array.isArray(result.generated_test_cases)) {
    return null;
  }

  // Runs that predate per-case results keep them in a sibling `results` array,
  // and only ever on findings — the action never carried one. So read it from
  // findings rather than from `result`, which is the action once one exists.
  const findingsResult = isPlainObject(findings.result)
    ? findings.result
    : null;
  const legacyResultsById = new Map<number, TestCaseResult>();
  if (Array.isArray(findingsResult?.results)) {
    for (const value of findingsResult.results) {
      if (isPlainObject(value) && typeof value.id === "number") {
        const parsed = parseCaseResult(value, value.id);
        if (parsed) {
          legacyResultsById.set(value.id, parsed);
        }
      }
    }
  }

  const generatedTestCases: GeneratedTestCase[] = [];
  for (const value of result.generated_test_cases) {
    if (
      !isPlainObject(value) ||
      typeof value.id !== "number" ||
      typeof value.title !== "string" ||
      !Array.isArray(value.steps)
    ) {
      return null;
    }
    const steps = value.steps.map(parseStep);
    if (!steps.every(isTestStep)) {
      return null;
    }
    generatedTestCases.push({
      id: value.id,
      title: value.title,
      preconditions:
        typeof value.preconditions === "string" ? value.preconditions : null,
      steps,
      result:
        parseCaseResult(value.result, value.id) ??
        legacyResultsById.get(value.id) ??
        null,
    });
  }

  return {
    feature: typeof result.feature === "string" ? result.feature : "",
    generatedTestCases,
    summary: typeof result.summary === "string" ? result.summary : "",
    build: parseBuild(result.build),
  };
}

function channelLabel(channel: string): string {
  if (channel === "esr") return "ESR";
  return channel.charAt(0).toUpperCase() + channel.slice(1);
}

function TestedBuildView({ build }: { build: TestedBuild }) {
  const revisionUrl =
    build.repository && build.revision
      ? `${build.repository}/rev/${build.revision}`
      : null;
  return (
    <section className="mb-6">
      <h3 className={labelClass}>Tested on</h3>
      <p className="mb-1 flex items-center gap-2.5 text-base font-semibold">
        <Badge tone={CHANNEL_TONES[build.channel]}>
          {channelLabel(build.channel)}
        </Badge>
        {build.channel === "release"
          ? `Firefox ${build.version}`
          : `Firefox ${channelLabel(build.channel)} ${build.version}`}
      </p>
      {(build.buildId || build.revision) && (
        <p className="font-mono text-[13px] text-muted">
          {build.buildId && <>Build ID {build.buildId}</>}
          {build.buildId && build.revision && " · "}
          {build.revision && (
            <>
              Revision{" "}
              {revisionUrl ? (
                <a
                  className={linkClass}
                  href={revisionUrl}
                  target="_blank"
                  rel="noreferrer"
                >
                  {build.revision.slice(0, 12)}
                </a>
              ) : (
                build.revision.slice(0, 12)
              )}
            </>
          )}
        </p>
      )}
    </section>
  );
}

export function TestPlanView({ testPlan }: { testPlan: TestPlan }) {
  return (
    <Panel title="Test plan">
      {testPlan.feature && (
        <section className="mb-6">
          <h3 className={labelClass}>Feature name</h3>
          <p className="text-lg font-semibold">{testPlan.feature}</p>
        </section>
      )}
      {testPlan.build && <TestedBuildView build={testPlan.build} />}
      <h3 className={labelClass}>Test cases</h3>
      <ol className="list-decimal pl-8">
        {testPlan.generatedTestCases.map((testCase) => {
          const result = testCase.result;
          const failureReason =
            result && result.status !== "passed"
              ? result.failureReason || result.summary
              : null;
          return (
            <li
              className="mb-6 border-b border-line pt-1 pb-6 pl-2 last:mb-0 [&::marker]:text-lg [&::marker]:font-bold"
              key={testCase.id}
              value={testCase.id}
            >
              <div className="mb-6 flex items-start justify-between gap-4">
                <h3 className="text-lg leading-[1.35] font-bold">
                  {testCase.title}
                </h3>
                {result && (
                  <Badge tone={RESULT_TONES[result.status]}>
                    {result.status}
                  </Badge>
                )}
              </div>
              {failureReason && (
                <div
                  className={`-mt-2 mb-5 rounded border-l-3 px-3 py-2.5 text-[13px] ${
                    result?.status === "failed"
                      ? "border-danger bg-danger/10"
                      : "border-warning bg-warning/10"
                  }`}
                >
                  <strong className="mb-1 block">Reason</strong>
                  <p>{failureReason}</p>
                </div>
              )}
              {testCase.preconditions && (
                <div className="mb-5">
                  <h4 className="mb-2.5 text-sm font-bold">Preconditions</h4>
                  <p>{testCase.preconditions}</p>
                </div>
              )}
              <h4 className="mb-2.5 text-sm font-bold">Test steps</h4>
              <ol className="list-decimal space-y-2.5 pl-7">
                {testCase.steps.map((step, index) => (
                  <li key={index} className="pl-1.5">
                    <p>{step.action}</p>
                    {step.expectation && (
                      <div className="mt-1.5 rounded border-l-3 border-line bg-muted/8 px-2.5 py-2 text-[13px]">
                        <strong className="mb-0.5 block text-muted">
                          Expected
                        </strong>
                        <p>{step.expectation}</p>
                      </div>
                    )}
                  </li>
                ))}
              </ol>
            </li>
          );
        })}
      </ol>
      {testPlan.summary && (
        <div className="mt-6">
          <h4 className="mb-2.5 text-sm font-bold">Summary</h4>
          <p>{testPlan.summary}</p>
        </div>
      )}
    </Panel>
  );
}
