"use client";

import { html, parse } from "diff2html";
import { ColorSchemeType } from "diff2html/lib/types";
import { useEffect, useState } from "react";

import "diff2html/bundles/css/diff2html.min.css";

import { ErrorBanner, Panel } from "./ui";

// The artifact every agent that edits source publishes (see
// HackbotContext.publish_changes).
export const PATCH_ARTIFACT = "changes/changes.patch";

// Enough for any patch worth reading inline; past it, the artifact is a
// download rather than something to render in a panel.
const MAX_RENDERED_CHARS = 1024 * 1024;

export function PatchPanel({
  diff,
  truncated = false,
}: {
  diff: string;
  truncated?: boolean;
}) {
  const files = parse(diff);

  return (
    <Panel
      title={`Patch (${files.length} ${files.length === 1 ? "file" : "files"})`}
    >
      {files.length === 0 ? (
        <p className="text-muted">The patch contains no file changes.</p>
      ) : (
        <>
          {truncated && (
            <p className="mb-4 text-muted">
              Only the first part of the patch is shown; download the artifact
              from the Artifacts list for the rest.
            </p>
          )}
          {/* diff2html only emits markup for the diff it was given and escapes
              its content, so this does not render arbitrary agent HTML. */}
          <div
            dangerouslySetInnerHTML={{
              __html: html(files, {
                drawFileList: files.length > 1,
                matching: "lines",
                colorScheme: ColorSchemeType.DARK,
              }),
            }}
          />
        </>
      )}
    </Panel>
  );
}

// Enough of a preview for a developer to decide whether to submit the patch for
// review; the review itself happens on the Phabricator revision, so this is
// deliberately read-only rendering with no diff options or commenting.
export function PatchView({ runId }: { runId: string }) {
  const [diff, setDiff] = useState<string | null>(null);
  const [truncated, setTruncated] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    async function load() {
      try {
        const encoded = PATCH_ARTIFACT.split("/")
          .map(encodeURIComponent)
          .join("/");
        // The artifact route 302s to a signed GCS URL; the bucket's CORS config
        // is what lets this cross-origin read follow the redirect.
        const res = await fetch(
          `/api/runs/${encodeURIComponent(runId)}/artifacts/${encoded}`
        );
        if (!res.ok) throw new Error(`Could not download it (${res.status})`);
        const text = await res.text();
        if (cancelled) return;
        setDiff(text.slice(0, MAX_RENDERED_CHARS));
        setTruncated(text.length > MAX_RENDERED_CHARS);
      } catch (err) {
        if (!cancelled) setError((err as Error).message);
      }
    }
    load();
    return () => {
      cancelled = true;
    };
  }, [runId]);

  if (error) {
    return (
      <Panel title="Patch">
        <ErrorBanner>Could not load patch: {error}</ErrorBanner>
      </Panel>
    );
  }
  if (diff === null) {
    return (
      <Panel title="Patch">
        <p className="text-muted">Loading patch…</p>
      </Panel>
    );
  }
  return <PatchPanel diff={diff} truncated={truncated} />;
}
