import { useId } from "react";
import { useSnapshot } from "valtio";

import type { EtpChoice, Effort, RunOptions } from "../api";
import {
  baselineConfig,
  configLabel,
  defaultExceptions,
  EFFORTS,
} from "../format";
import { store } from "../store";

interface Props {
  /** The store's options proxy to edit in place. */
  options: RunOptions;
  buildLabel?: string;
  compact?: boolean;
  /** The target configuration and retest fields, which only the etp agent understands. */
  showMode?: boolean;
}

const ETP_LEVELS: [EtpChoice, string][] = [
  ["auto", "Auto: the level the bug's summary names, else Strict"],
  ["off", "ETP Off"],
  ["standard", "ETP Standard"],
  ["strict", "ETP Strict"],
];

/** Target configuration, then model / effort / max turns / headless / build, shared by both start flows. */
export function RunOptionsFields({
  options,
  buildLabel = "Rebuild image first",
  compact = false,
  showMode = true,
}: Props) {
  const snap = useSnapshot(options, { sync: true });
  const { config, models } = useSnapshot(store);
  const modelName = models?.models.find((m) => m.id === snap.model);
  const etpName = useId();
  // Unchanged checkboxes follow Firefox's default for the level; convenience
  // needs baseline.
  const [defaultBaseline, defaultConvenience] = defaultExceptions(snap.etp);
  const baselineExceptions = snap.exceptions_baseline ?? defaultBaseline;
  const convenienceExceptions =
    baselineExceptions && (snap.exceptions_convenience ?? defaultConvenience);

  const limit = (
    label: string,
    key: "max_turns" | "timeout_minutes",
    fallback: number | null | undefined
  ) => (
    <div>
      <label>{label}</label>
      <input
        type="number"
        min={1}
        placeholder={fallback ? String(fallback) : "no limit"}
        value={snap[key] ?? ""}
        onChange={(e) =>
          (options[key] = e.target.value ? Number(e.target.value) : null)
        }
      />
    </div>
  );
  const maxTurns = limit("Max turns", "max_turns", config?.default_max_turns);
  const timeout = limit(
    "Timeout (min)",
    "timeout_minutes",
    config?.run_timeout_minutes
  );

  return (
    <>
      <h3>Config</h3>
      {showMode && (
        <>
          <label>Target configuration</label>
          {ETP_LEVELS.map(([level, label]) => (
            <label key={level} className="check">
              <input
                type="radio"
                name={etpName}
                checked={snap.etp === level}
                onChange={() => {
                  options.etp = level;
                  // Without ETP there is nothing to except.
                  if (level === "off") {
                    options.exceptions_baseline = null;
                    options.exceptions_convenience = null;
                  }
                }}
              />
              {label}
            </label>
          ))}
          <label className="check">
            <input
              type="checkbox"
              checked={snap.easylist}
              onChange={(e) => (options.easylist = e.target.checked)}
            />
            EasyList
          </label>
          <label className="check">
            <input
              type="checkbox"
              checked={snap.easyprivacy}
              onChange={(e) => (options.easyprivacy = e.target.checked)}
            />
            EasyPrivacy
          </label>
          <label className="check">
            <input
              type="checkbox"
              checked={snap.private}
              onChange={(e) => (options.private = e.target.checked)}
            />
            Private Browsing Mode
          </label>
          <label className="check">
            <input
              type="checkbox"
              disabled={snap.etp === "off"}
              checked={baselineExceptions}
              onChange={(e) => (options.exceptions_baseline = e.target.checked)}
            />
            Retest with baseline ETP exceptions
          </label>
          <label className="check">
            <input
              type="checkbox"
              disabled={snap.etp === "off" || !baselineExceptions}
              checked={convenienceExceptions}
              onChange={(e) =>
                (options.exceptions_convenience = e.target.checked)
              }
            />
            Retest with convenience ETP exceptions
          </label>
          {snap.etp !== "off" && !baselineExceptions && (
            <div className="note">
              Baseline exceptions off: this tests as if no ETP exceptions
              existed (use it to check whether an exception is still needed).
            </div>
          )}
          {snap.etp === "strict" && convenienceExceptions && (
            <div className="note">
              Convenience exceptions normally only apply in Strict when a user
              opts in.
            </div>
          )}
          <div className="meta">
            Baseline (should work):{" "}
            {snap.etp === "auto"
              ? "ETP Standard for a Strict pick, else ETP Off"
              : configLabel(baselineConfig(snap))}
          </div>
          {snap.etp === "standard" && !snap.private && (
            <div className="note">
              Standard blocks trackers only in Private Browsing Mode.
            </div>
          )}
          {snap.etp === "off" && !snap.easylist && !snap.easyprivacy && (
            <div className="note">
              Control run: no protections, so no fix is proposed.
            </div>
          )}
        </>
      )}
      <div className="row">
        <div>
          <label>Model</label>
          <select
            value={snap.model ?? ""}
            onChange={(e) => (options.model = e.target.value || null)}
          >
            <option value="">default</option>
            {snap.model && !modelName && (
              <option value={snap.model}>{snap.model}</option>
            )}
            {models?.models.map((m) => (
              <option key={m.id} value={m.id}>
                {m.display_name} ({m.id})
              </option>
            ))}
          </select>
          {models?.fallback && (
            <div className="meta" title={models.error}>
              Couldn't list models; showing a fixed list.
            </div>
          )}
        </div>
        <div>
          <label>Effort</label>
          <select
            value={snap.effort ?? ""}
            onChange={(e) =>
              (options.effort = (e.target.value || null) as Effort | null)
            }
          >
            <option value="">default</option>
            {EFFORTS.map((effort) => (
              <option key={effort}>{effort}</option>
            ))}
          </select>
        </div>
        {compact && maxTurns}
        {compact && timeout}
      </div>
      {!compact && (
        <div className="row">
          {maxTurns}
          {timeout}
        </div>
      )}
      <label className="check">
        <input
          type="checkbox"
          checked={snap.headless}
          onChange={(e) => (options.headless = e.target.checked)}
        />
        Headless Firefox
      </label>
      <label className="check">
        <input
          type="checkbox"
          checked={snap.build}
          onChange={(e) => (options.build = e.target.checked)}
        />
        {buildLabel}
      </label>
    </>
  );
}
