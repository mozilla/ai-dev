"use client";

import { useState, type ReactNode } from "react";

import { bugUrl } from "@/lib/bugzilla";
import {
  dropHoistedDuplicates,
  isPlainObject,
  isScalar,
  isStringArray,
  titleize,
} from "@/lib/findings-format";
import { useEnvironment } from "@/lib/use-environment";
import { Markdown } from "./Markdown";
import {
  Badge,
  type BadgeTone,
  Key,
  KeyValues,
  linkClass,
  LogBlock,
  Panel,
  Value,
} from "./ui";

type ViewMode = "friendly" | "raw";

const MAX_DEPTH = 6;
// Strings shorter than this and without newlines render inline; longer ones get
// their own text block.
const INLINE_STRING_MAX = 80;

function BoolBadge({ value }: { value: boolean }) {
  return (
    <Badge tone={value ? "success" : "danger"}>{value ? "yes" : "no"}</Badge>
  );
}

const CONFIDENCE_TONES: Record<string, BadgeTone> = {
  high: "success",
  medium: "warning",
  low: "danger",
};

function ConfidenceBadge({ value }: { value: string }) {
  return <Badge tone={CONFIDENCE_TONES[value.toLowerCase()]}>{value}</Badge>;
}

function StringValue({ value }: { value: string }) {
  const trimmed = value.trim();
  if (!trimmed) return <span className="text-muted">—</span>;
  if (!trimmed.includes("\n") && trimmed.length <= INLINE_STRING_MAX) {
    return <span>{trimmed}</span>;
  }
  return <Markdown text={value} dropJsonBlocks />;
}

function StringChips({ items }: { items: string[] }) {
  return (
    <ul className="flex flex-wrap gap-1.5">
      {items.map((item, i) => (
        <li
          className="rounded-md border border-line bg-raised px-2 py-0.5 font-mono text-xs break-all"
          key={i}
        >
          {item}
        </li>
      ))}
    </ul>
  );
}

// A `[label, details]` pair (e.g. reproductions' `["nightly", {...}]`) reads
// better as a card headed by the label than as a nested #1/#2 pair. Returns the
// unpacked pair when `value` matches that shape, otherwise null.
function asLabeledTuple(
  value: unknown
): { label: string; body: Record<string, unknown> } | null {
  if (
    Array.isArray(value) &&
    value.length === 2 &&
    typeof value[0] === "string" &&
    isPlainObject(value[1])
  ) {
    return { label: value[0], body: value[1] as Record<string, unknown> };
  }
  return null;
}

function BugLink({ bugId }: { bugId: number }) {
  const environment = useEnvironment();
  return (
    <a
      className={linkClass}
      href={bugUrl(bugId, environment)}
      target="_blank"
      rel="noreferrer"
    >
      {bugId}
    </a>
  );
}

// Recursive dispatcher: narrows `unknown` at runtime and renders each value
// type in a friendly way. Handles arbitrary/unknown keys generically; a few
// keys (bug_id, confidence) get extra polish.
function FindingValue({
  value,
  fieldKey,
  depth,
}: {
  value: unknown;
  fieldKey?: string;
  depth: number;
}) {
  if (value === null || value === undefined) {
    return <span className="text-muted">—</span>;
  }
  if (typeof value === "boolean") {
    return <BoolBadge value={value} />;
  }
  if (typeof value === "number") {
    if (fieldKey === "bug_id") {
      return <BugLink bugId={value} />;
    }
    return <span>{value}</span>;
  }
  if (typeof value === "string") {
    if (fieldKey === "confidence" && value.trim()) {
      return <ConfidenceBadge value={value} />;
    }
    return <StringValue value={value} />;
  }
  if (Array.isArray(value)) {
    if (value.length === 0) return <span className="text-muted">—</span>;
    if (isStringArray(value)) return <StringChips items={value} />;
    if (value.every(isScalar)) {
      return <StringChips items={value.map((v) => String(v))} />;
    }
    return (
      <div className="flex flex-col gap-2">
        {value.map((item, i) => {
          const tuple = asLabeledTuple(item);
          return (
            // Cards inside cards are tighter, and a shade off their parent.
            <div
              data-card=""
              className="rounded-lg border border-line bg-raised px-3.5 py-3 in-data-card:bg-panel in-data-card:px-3 in-data-card:py-2.5"
              key={i}
            >
              <div className="mb-2 text-[11px] tracking-[0.04em] text-muted uppercase">
                {tuple ? tuple.label : `#${i + 1}`}
              </div>
              <FindingValue
                value={tuple ? tuple.body : item}
                depth={depth + 1}
              />
            </div>
          );
        })}
      </div>
    );
  }
  if (isPlainObject(value)) {
    const entries = Object.entries(value);
    if (entries.length === 0) return <span className="text-muted">—</span>;
    if (depth >= MAX_DEPTH) {
      return <LogBlock>{JSON.stringify(value, null, 2)}</LogBlock>;
    }
    return (
      <KeyValues nested>
        {entries.map(([k, v]) => (
          <FindingRow key={k} fieldKey={k} value={v} depth={depth + 1} />
        ))}
      </KeyValues>
    );
  }
  return <span>{String(value)}</span>;
}

// A value that renders as a large block (a nested object, or an array of
// objects → cards) reads better as a full-width titled section than as a
// label|value row. Scalars, text, and scalar/string arrays (chips) stay rows.
function rendersAsBlock(value: unknown): boolean {
  if (isPlainObject(value)) return Object.keys(value).length > 0;
  if (Array.isArray(value)) {
    return value.length > 0 && !isStringArray(value) && !value.every(isScalar);
  }
  return false;
}

function FindingRow({
  fieldKey,
  value,
  depth,
}: {
  fieldKey: string;
  value: unknown;
  depth: number;
}) {
  const section = rendersAsBlock(value);
  return (
    <>
      <Key section={section}>{titleize(fieldKey)}</Key>
      <Value section={section}>
        <FindingValue value={value} fieldKey={fieldKey} depth={depth} />
      </Value>
    </>
  );
}

function FriendlyFindings({ findings }: { findings: Record<string, unknown> }) {
  // Drop hoisted duplicate text (e.g. autowebcompat-repro copies a
  // reproduction's steps/summary onto `result`); the in-context copy is kept.
  const deduped = dropHoistedDuplicates(findings);
  let entries = Object.entries(deduped);
  // When the agent emits a full `result` narrative (e.g. frontend-triage), it
  // already leads with the summary, so the separate top-level `summary` field
  // just repeats it — drop it. (Still visible via the JSON toggle.)
  const hasNarrativeResult =
    typeof deduped.result === "string" && deduped.result.trim().length > 0;
  if (hasNarrativeResult) {
    entries = entries.filter(([k]) => k !== "summary");
  }
  if (entries.length === 0) {
    return <p className="text-muted">No findings.</p>;
  }
  return (
    <KeyValues>
      {entries.map(([k, v]) => (
        <FindingRow key={k} fieldKey={k} value={v} depth={0} />
      ))}
    </KeyValues>
  );
}

function ViewTab({
  selected,
  onSelect,
  children,
}: {
  selected: boolean;
  onSelect: () => void;
  children: ReactNode;
}) {
  return (
    <button
      type="button"
      role="tab"
      aria-selected={selected}
      className={`cursor-pointer px-3 py-1 ${
        selected
          ? "bg-accent text-white hover:bg-accent-hover"
          : "text-muted hover:bg-raised hover:text-fg"
      }`}
      onClick={onSelect}
    >
      {children}
    </button>
  );
}

export function FindingsView({
  findings,
}: {
  findings: Record<string, unknown>;
}) {
  // Default to the friendly, readable view; raw JSON is opt-in.
  const [mode, setMode] = useState<ViewMode>("friendly");
  return (
    <Panel
      title="Findings"
      actions={
        <div
          className="inline-flex divide-x divide-line overflow-hidden rounded-md border border-line text-xs font-semibold"
          role="tablist"
          aria-label="Findings view"
        >
          <ViewTab selected={mode === "raw"} onSelect={() => setMode("raw")}>
            JSON
          </ViewTab>
          <ViewTab
            selected={mode === "friendly"}
            onSelect={() => setMode("friendly")}
          >
            Friendly
          </ViewTab>
        </div>
      }
    >
      {mode === "friendly" ? (
        <FriendlyFindings findings={findings} />
      ) : (
        <LogBlock>{JSON.stringify(findings, null, 2)}</LogBlock>
      )}
    </Panel>
  );
}
