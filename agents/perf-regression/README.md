# perf-regression agent

Investigates a public Firefox performance-test Perfherder regression bug, on desktop or
Android, proposes a source fix, and pushes it to Firefox try hardware to measure it.
It makes at most **one candidate push** and never submits unchanged baselines. Results and patches appear in the
existing Hackbot run dashboard. It does not comment on Bugzilla, upload to
Phabricator, or land changes.
Each investigation focuses on up to three unique regression metrics with
the largest reported percentage changes. Metrics can share a workload and CI job;
other alert metrics remain unverified.

It is a helper for the regression's author: it gathers the evidence, proposes
one candidate fix, pushes it to try, and reports the suspected root cause, the
candidate and suggested next steps. Deployed runs end once the Try action is
recorded. Local runs end once Lando accepts submission. Use the Try link to
review the measurements when they are available.

## Android

Android alerts are handled like desktop ones: the candidate is measured with the
alert's own Fenix task, for example
`test-android-hw-a55-14-0-aarch64-shippable/opt-browsertime-benchmark-speedometer3-mobile-fenix`.
Autoland runs Simpleperf native-profiling copies of Speedometer 3 only on the A55
phones (`sp3-p`, `profile_speedometer3.zip` with one profile per workload), so
emulator (`android-em-*`) alerts are investigated without profiles. Five
repetitions on the A55 pool take longer to schedule than desktop jobs, and
emulator results are noisier, which can make the results harder to interpret.

## Workflow

1. Read the Bugzilla report, comments, `regressed_by` bugs and attachment metadata.
   Discover the alert ID from the Perfherder link or `mach try perf --alert` command;
   require an explicit `alert_id` if ambiguous. Check that the alert belongs to the bug.
2. Select up to three regression metrics by percentage, deduplicating
   identical platform/build/options/subtest signatures. Metrics that no CI task
   produces, or that lack enough historical jobs for comparison, are skipped in
   favour of the next-largest and listed in `excluded_metrics`; if none remain,
   the run stops before any model or Try time is spent. Save their measurements,
   historical per-job data points. Resolve both alert revisions from Mercurial
   to Git through Lando.
3. Download before/after profiles per affected suite/platform/build combination,
   using **autoland only**. For Speedometer3, only dedicated native-profiling
   `sp3-p` jobs are eligible. Other suites prefer a native before/after pair, then fall back to Gecko
   profiles from the alert's exact measurement tasks or nearby profiling jobs
   with the suite in their task name. Never mix native and Gecko in one pair.
   Profiling labels must match the measurement task after removing profiling
   modifiers, preserving application and runtime variants such as `no-nv`.
   Each side records its actual and expected revision. Related-alert profiles
   are marked nearby when their source revisions differ from the target pair;
   task profiles with unverifiable provenance are skipped.
   The manifest records profile type and the reason for fallback. Search the 30
   autoland pushes before the culprit push and the culprit push plus the 29
   after it, nearest first. Skip expired artifacts and record task/run IDs and
   push distances (in autoland pushes). If no pair is available,
   continue with source/patch/alert evidence and explicitly report missing profiles.
   Discover public Firefox profile artifacts (`.json`, `.json.gz`, `.jslb.gz`,
   `.zip`) through the Taskcluster artifact listing for non-Speedometer suites.
   Unsupported formats, absent profiles, and suites whose task names cannot be
   matched are reported explicitly; no cross-platform substitutes are used.
   The model downloads Browsertime results for the relevant before/after tasks
   and uses FFmpeg to inspect video frames when available.
4. Pin the source checkout to the **regressing revision**, including when the change
   has since been backed out. Claude reads the evidence, always uses `profiler-cli`, prioritizing regressing subtests and counting only
   samples within `sync,async` markers for Speedometer3 (including full-profile
   analysis). Other tests use their own measured intervals, established from the
   harness and profile markers. Before analysis, the agent reads the test and
   measurement/reporting code, identifies units, aggregation, warmups, measured
   intervals and relevant threads, and relates the culprit patch to the alert.
   It records source paths, marker names and limitations in its profile evidence.
   The culprit push's patches and changed files are read from this checkout's
   full history (changesets from `json-pushes`, mapped to Git through Lando),
   capped at 2 MB each. Pushes with more than 50 changesets (typically
   mozilla-central merges) are investigated without culprit patches.
   The agent edits an isolated worktree. Harness/infrastructure changes are
   allowed only when every commit in
   the culprit push changes files exclusively under `testing/`, `python/mozperftest/`,
   `tools/tryselect/`, `taskcluster/`, or `.taskcluster.yml`. The manifest records `culprit_files` and
   `harness_changes_allowed`; mixed source/infrastructure pushes or unavailable
   file metadata do not qualify. The prompt and candidate validator use that
   same decision. Any harness correction must preserve the intended workload
   and measurement, rather than hide a browser regression. It can stop with
   `no_solution` without spending any CI time. The candidate starts from the
   bad revision and is a complete standalone patch.
5. Derive historical baselines from Perfherder data around the alert push. No
   baseline pushes are permitted. Good data comes from the newest pushes before
   the alert push until there are five jobs (at most five pushes); bad data from
   the alert push, extended to at most two following pushes only while it has
   fewer than two jobs, so a later backout is unlikely to be included. Resolve
   the selected metrics' original CI task labels from Taskcluster metadata,
   falling back to the exact signature's nearest historical Perfherder
   observations and their Treeherder jobs when metadata is missing. Labels must
   also appear in Treeherder's `alertsummary-tasks` response and match the
   metric's platform (`test-<platform>/…` for raptor and talos,
   `…-<platform>/opt` for mozperftest). Select one non-profiling job per metric and
   deduplicate shared jobs: at most three task labels, each with rebuild 5.
   Task selection is checked before profile collection. Profile search covers the 30 autoland
   pushes before the alert push and the alert push plus the 29 after it, found by
   push time (Treeherder push IDs are shared across repositories). Only alerts
   attributed to this summary count: downstream, reassigned-away, invalid and
   infra alerts are skipped, and related alerts only when reassigned here. At
   most three task labels are pushed (15 test runs with rebuild 5).
   Source patches use Hackbot's `changes.commit_all` and `changes.collect`.
   Inaccessible regressor bugs are recorded as unavailable.
   The Bugzilla broker uses the shared async client to read public bug records,
   comments and attachment metadata.
   The candidate is pushed with Hackbot's ordinary `try_server.push` action
   (see [Try push](#try-push)). Selection requires at least two historical jobs
   per baseline group for comparison with the resulting Try measurements.
6. Before submission, run local whitespace, clang-format and lint checks on the
   changed files. Save output in `attempts/<n>/preflight.log`; failures or unavailable
   tooling block the push. The model is instructed to fix lint/format findings first.
   Both use `python -m hackbot_agents.perf_regression.preflight` as a wrapper for
   `./mach lint`. Both callers share the same checker and the Firefox tools’
   toolchain environment (`agent_tools.firefox_env`). It bootstraps the checkout's clang tools without configuring a
   Firefox build. Lint setup must succeed with the revision's original dependency
   pins; skipped checks and setup failures block submission even with exit code 0.
7. Record or submit the single Try push and publish the investigation report.
   The report describes the affected source paths, the suspected cause,
   observations and limitations, the candidate, and the checks performed.
   Use the historical baselines and the Try link to compare measurements.
   The model is instructed to preserve the culprit's intended behavior, add
   appropriate tests, and report the checks it actually ran. Patches need
   engineering review.

Harness/CI edits require the exception above. Protected paths are
`testing/raptor/`, `testing/talos/`, `testing/mozharness/`, `testing/performance/`,
`python/mozperftest/`, `tools/tryselect/`, `taskcluster/` and `.taskcluster.yml`.
Benchmark-input and generated try-configuration edits remain forbidden. The
orchestrator checks the paths of the exact patch it pushes, after committing it.

### Try push

The candidate is pushed once, by the orchestrator rather than the model, through
the same `try_server.push` recorded action other agents use. The orchestrator
applies the candidate to the main checkout (so `changes/` holds the pushed
candidate) and records the action with the alert's tasks and `rebuild: 5`. The
run then ends with structured result status `try_push_recorded` and the selected
tasks in `try_push`. See the run's actions for the submission status and Try link.
The Hackbot API applies the action with its own Lando
credentials through the ordinary try-server handler, where it is audited like any
other action and held for a manual apply when the run requires review. The agent
job holds no Lando token. The model's shell sees neither the run's artifact upload
grant (`RESULTS_POLICY_*`) nor, locally, the developer's Lando token. The model
runs as the same user as the orchestrator, so this keeps out prompt-injected
commands, not a model determined to tamper with the orchestrator.

## Local run

Requires Docker, an Anthropic API key, a Bugzilla API key for an account with
public-bug access, and a Lando token with permission to push to `try`. The
broker holds the Bugzilla key and the agent submits directly to Try with the
Lando token. Export the credentials or put them in the repository-root `.env`
and add `--env-file .env` to the command.

```sh
export ANTHROPIC_API_KEY=... BUGZILLA_API_KEY=... LANDO_ACCESS_TOKEN=...
```

From the repository root, build and run just this compose project (avoids required
environment variables belonging to unrelated agents in the root compose file):

```sh
RUN_ID=perf-2075214 BUG_ID=2075214 docker compose \
  -f agents/perf-regression/compose.yml \
  up --build --abort-on-container-exit --exit-code-from perf-regression-agent
```

This command performs real, billable model calls and real try pushes. The example
resolves to alert 53155; it was backed out, so the pinned historical base matters.
The first source checkout is large. The local run exits when Lando accepts the
push and records the Treeherder link in its report.

Optional agent inputs: `ALERT_ID`, `MAX_ATTEMPTS` (fixed at 1), `MODEL`, `MAX_TURNS`
(per candidate; default 500, range 1–500), `EFFORT` (default high), and `RUN_ID`.
Candidate pushes use `rebuild: 5`, with at most three task labels (15 test runs per push).

Artifacts live in `~/hackbot/artifacts/<run_id>/`:

- `summary.json`: the runtime's success/error state. Completed investigations
  include the outcome, description, attempts, and submission details.
- `investigation/`: bug/alert/history/culprit evidence, profile provenance,
  submission receipts and progress snapshots.
- `investigation/report.md`: readable investigation report, also stored in the
  `result` finding; updated on progress and retained if the investigation stops.
- `investigation/candidate-<n>-analysis.json`: the model's structured analysis,
  published before local preflight so its findings survive later failures.
- `attempts/<n>/`: candidate patch, model log (`agent.log`) and local check output
  (`preflight.log`), retained for review.
- The runtime's `changes/`: the candidate patch used for the Try submission.

Lint/setup and submission errors follow the normal runtime failure path.
`summary.json` reports an error, and `investigation/progress.json` retains
the stopping reason. Finding no candidate is a completed investigation.

Model sessions do not resume after termination. Disable automatic job retries.

## Automatic bug-creation trigger

The existing authenticated `POST /webhooks/bugzilla` endpoint recognizes `create`
events targeting a bug with explicit `is_private: false`, both `perf-alert` and
`regression` keywords, filed by an account in `BUGZILLA_WEBHOOK_PERF_REGRESSION_REPORTERS`
(default `["performance-sheriff-bot@mozilla.tld"]`, which files every Perfherder
regression bug). It submits `perf-regression` with the bug ID, the suites in
`BUGZILLA_WEBHOOK_PERF_REGRESSION_SUITES` (default `["speedometer3"]`; `[]` for every
suite) and the database dedupe key `perf-regression-created:<bug-id>`. Duplicate
deliveries resolve to the same run even across API instances. Modification events
retain the existing needinfo behavior. The agent never comments on the bug; results
stay in the Hackbot dashboard.

If Bugzilla delivers the creation event before Perfherder links the alert, the
agent allows up to five minutes for the link to appear and checks it every
30 seconds. If the wait expires, rerun the investigation once the alert is linked.

The run reads the alert itself and considers only regression rows of those
suites, even when another suite's regression is larger or names the bug. If there are
none, it finishes at once with an `out_of_scope` report, before any history or
profile download, checkout, model session or try push. Manual runs investigate every
suite unless given `suites`.

The route is **on by default** (`BUGZILLA_WEBHOOK_PERF_REGRESSION_ENABLED=false`
turns it off), so finish these steps before deploying a hackbot-api that receives
BMO creation events:

1. Deploy the Job and its Bugzilla broker from `hackbot.toml` (see
   [tools/hackbot-deploy](../../tools/hackbot-deploy/README.md)). Configure the
   broker with the standard Bugzilla credential. The Hackbot API uses its
   existing Lando credential to submit to Try.
2. Set Cloud Run task retries to **zero**. The investigation uses an 8-hour
   execution limit and exits after recording its push.
3. Keep `BUGZILLA_WEBHOOK_PERF_REGRESSION_ENABLED` unset (or `true`) on hackbot-api,
   and widen `BUGZILLA_WEBHOOK_PERF_REGRESSION_SUITES` when ready.
4. Configure BMO to deliver matching **bug creation** events to that endpoint using
   the configured `X-Bugzilla-Webhook-Secret`. Merely deploying the code does not
   create a BMO webhook subscription. All later classification/modification events
   are excluded; use the dashboard for bugs that acquire the keywords afterwards.

Manual API/UI runs work independently of the creation-event flag. Choose
`perf-regression` in the dashboard and supply the bug ID, or call
`POST /agents/perf-regression/runs` with `{"bug_id":2075214}`.

## Tests

```sh
uv run --package hackbot-agent-perf-regression --with pytest \
  --with pytest-asyncio pytest agents/perf-regression/tests
uv run --package hackbot-api --extra dev pytest services/hackbot-api/tests
```

Tests use recorded-shaped data and mocked network/model/try clients. They cover
signature identity, historical measurements, local preflight, recorded and
standalone Try submission, event filtering, and durable API dedupe. Real model/try execution and
Cloud Run deployment require the credentials above and are separate integration
checks.

If a candidate session ends normally without submitting a result (for example,
while waiting for background lint), the orchestrator continues the same session
with up to three wrap-up prompts, bounded by a shared 30-minute recovery timeout.
SDK errors before a result is recorded stop the investigation and include their
error type in the failure summary. A recorded proposal survives a late SDK error.
