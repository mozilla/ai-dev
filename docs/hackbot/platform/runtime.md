# The runtime library

The library that runs inside every agent container. It owns the parts of a run that are
identical for all agents, so an agent's code is only its own logic.

This is the reference for the library. To learn how to build an agent with it, start with
the [agents guide](../agents/README.md).

## What it does around `main()`

```
run_async(main)
  ├─ discover hackbot.toml (cwd, then above the entry point's module)
  ├─ build HackbotContext from that config + environment
  ├─ wait for the broker, if the agent has one
  ├─ configure [[llm_provider]] + W&B credentials (Workload Identity Federation, or API keys)
  ├─ download the parent run's artifacts, for a chained run
  ├─ start a Weave trace labelled with the agent's name
  ├─ call main(ctx)  ──> HackbotAgentResult, or an exception
  ├─ publish logs/agent.log
  ├─ publish changes/changes.patch + changes.json (+ phabricator_diff.json if needed)
  ├─ publish summary.json  { status, error, findings, actions }
  └─ exit 0 / 1
```

Publishing is best-effort per artifact and ordered so the most important thing,
`summary.json`, is written even if an earlier step fails. A run that produces no
`summary.json` is treated by the API as a failure, so this ordering matters.

## `HackbotContext`

The single object `main()` receives. Its platform fields come from the environment (set by
the orchestrator); its capabilities come from `hackbot.toml`.

### Capabilities

| Member                             | Gives you                                                          |
| ---------------------------------- | ------------------------------------------------------------------ |
| `await prepare_repo(ref=, depth=)` | The source checkout, cloned or refreshed. Call once, up front.     |
| `repo_path`                        | The prepared checkout (raises if `prepare_repo` hasn't run)        |
| `checkout(ref)`                    | Move the checkout to `ref`; the published diff is taken from there |
| `firefox`                          | `FirefoxContext`: build paths derived from the checkout            |
| `anthropic.api_key`                | Model credentials, validated on access                             |

`prepare_repo` resolves its ref from the argument, then `SOURCE_REF`, then
`[source].ref`. Preparing twice at conflicting refs raises rather than silently editing
the wrong tree: the checkout is a shared, single-use resource for the run.

The checkout is **shallow by default** (`depth=1`, or `2` when pinned to a ref so the
commit's own diff is computable). An agent that needs real history passes `depth`
explicitly. `ensure_source_repo` is idempotent and recovers a checkout left broken by an
earlier failed run.

`checkout_revision(ctx, revision_id, broker_url)` is the variant for follow-up runs: it
asks the broker for a Phabricator revision's base commit and raw diff, checks out the base,
and applies the diff **uncommitted**, so the run's change base stays at the revision's
base and the final submission is the complete updated revision.

### Results and artifacts

| Member                          | Does                                                     |
| ------------------------------- | -------------------------------------------------------- |
| `publish_file(key, path, type)` | Upload a file under `key`                                |
| `publish_json(key, payload)`    | Upload JSON under `key`                                  |
| `publish_changes()`             | Collect and publish the agent's source diff              |
| `log_path`                      | A writable path for the run log; published automatically |
| `actions`                       | The `ActionsRecorder`, see [below](#recording-actions)   |
| `run_artifacts_dir`             | Local artifact dir, used when no uploader is configured  |

**The one publishing rule:** if `RESULTS_POLICY_URL` is set, the artifact is POSTed to GCS
under `key`; otherwise it is written to `artifacts_dir/run_id/key`. Same key either way, so
a downstream apply step resolves it identically against GCS or a local directory. This is
what makes local runs faithful.

### Standard artifact keys

| Key                               | Content                                                    |
| --------------------------------- | ---------------------------------------------------------- |
| `summary.json`                    | The run contract: status, error, findings, actions         |
| `logs/agent.log`                  | The rendered agent transcript                              |
| `changes/changes.patch`           | mbox patch, applied with `git am`                          |
| `changes/changes.json`            | Base commit, repo URL, commits and files touched           |
| `changes/phabricator_diff.json`   | Prebuilt Phabricator submission payload (only when needed) |
| `attachments/<action_idx>/<name>` | Files attached to a recorded action                        |

### Chained runs

A run started by another run's `agents.start_run` action gets `PARENT_RUN_ID` and
`PARENT_ARTIFACTS` (signed download URLs by key). The runtime downloads them before
`main()` and exposes them as `ctx.parent_artifacts_dir`, under the keys the parent
published them with; a failed download fails the run. Locally there are no URLs, and the
directory is the parent's own `artifacts_dir/<parent_run_id>`, so treat it as read-only.

## Capturing source changes

After the agent runs, its work may be committed locally, uncommitted, or untracked.
`changes.collect` captures all of it relative to the commit the checkout started from:
any uncommitted remainder is wrapped into one synthetic commit, then `git format-patch`
produces a single mbox that `git am` applies in one command, preserving each local commit's
message and author. Binary and untracked files included.

The checkout is ephemeral, which is what makes mutating its index safe.

When the agent recorded a Phabricator patch action, `publish_changes` _also_ builds the
Phabricator submission payload here, while the checkout still exists, using moz-phab's
own diff-building code as a library. The apply step downstream therefore never needs a
checkout of its own. It's best-effort: a failure to build it doesn't fail the run.

## Model credentials

The model providers an agent declares as `[[llm_provider]]` in `hackbot.toml` (Anthropic
when it declares none) and W&B (tracing) are configured before `main()` runs, so an agent
just reads `ctx.anthropic.api_key` (or lets Codex pick up the OpenAI federation env) and
never touches the environment. Deployed, all of them use Workload Identity Federation and
the container holds no long-lived key; locally each falls back to its API-key env var, with
no special casing needed either side. The mechanism is in
[Workload Identity Federation](#workload-identity-federation).

## Recording actions

The write-action tools are declared in [hackbot_runtime/actions/](../../../libs/hackbot-runtime/hackbot_runtime/actions/),
one module per domain, using the same `@tool` decorator as the read tools in
[agent-tools](agent-tools.md). Those modules are the list of what an agent can
record, and each tool's docstring and parameters document it. Calling one records the
intent against the run's `ActionsRecorder` (`ctx.actions`) instead of performing it.

An agent lists the dotted types it may record and passes them to `actions_server_for`,
which builds a server carrying only those. Each tool returns the recorded action's ID,
which a later action can use to refer to its result: `{{actions.<action_id>.url}}`.

Some domains also provide a `record_*` helper that agent code calls directly, for an action
the agent always takes once it has a result rather than one the model decides on.
Backouts have only the helper, so no model can choose one.

**Patches.** No patch action takes a patch file. The agent's final working-tree state _is_
the diff, which is why the runtime builds the submission payload while the checkout still
exists.

**Hooks.** `ActionsRecorder` supports per-type hooks that run before an action is appended.
A hook may change the action (enrichment) or raise (validation: nothing is recorded and no
attachment is published, and the model sees a tool error it can correct). The Searchfox
permalink expansion on `bugzilla.add_comment` is the working example: the agent writes
`{{searchfox.permalink}}/path/to/file.js#412`, and the comment awaiting review already shows
a clickable URL.

**Chaining.** `allow_agents(ctx.actions, [...])` declares which agents this one may start
with `agents.start_run`. Any other name is refused as a tool error, and a run that declared
none can start nothing.

## Other helpers

- **`claude.Reporter`**: renders streamed claude-agent-sdk messages (turns, thinking,
  tool calls, results, cost) to stdout and the run log. Every agent would otherwise
  reimplement this.
- **`codex.Reporter`**: renders a Codex SDK `thread.turn(...)` stream (turns,
  reasoning, tool calls, results, tokens) to stdout and the run log, and collects the
  outcome as `reporter.result`, since Codex sends no result message. Needs the
  `codex-sdk` extra.
- **`codex.mcp_servers_config`**: the `thread_start(config=...)` that points Codex at
  MCP servers by name and URL, as started with `agent_tools.mcp_server.serve`.
- **`searchfox`**: expands `{{searchfox.permalink}}` placeholders in recorded comments
  into revision-pinned Searchfox URLs at record time, and declines to link paths that
  don't exist in the checkout. Registered as an action hook.
- **`errors.AgentError`**: the "expected, explainable failure" exception.

## Workload Identity Federation

Anthropic, OpenAI and W&B all accept a Google-signed OIDC identity token exchanged for a
short-lived access token, so none needs a static key in the container. The runtime sets up
federation only for the model providers in the agent's `[[llm_provider]]` (Anthropic by
default), and for W&B in every agent.

The runtime fetches that token from the GCP metadata server, writes it to a private file the
SDK reads, and keeps refreshing it in the background: Google tokens outlive neither a long
run nor a single exchange, so the file has to stay fresh for the whole run
([hackbot_runtime/wif.py](../../../libs/hackbot-runtime/hackbot_runtime/wif.py)).
Weave also caches the W&B access token past the point W&B accepts it, so each refresh drops
that cache too.

Federation is enabled by the presence of `ANTHROPIC_FEDERATION_RULE_ID`. An
`ANTHROPIC_API_KEY` set _alongside_ it is refused with an error, because the key would take
precedence and silently shadow federation. The token's audience defaults to
`https://api.anthropic.com` and can be overridden with `ANTHROPIC_AUDIENCE`.

OpenAI federation is enabled by the presence of `OPENAI_FEDERATION_RULE_ID`, which exposes
the token through `OPENAI_IDENTITY_TOKEN_FILE`. The token's audience defaults to
`https://api.openai.com/v1` and can be overridden with `OPENAI_WIF_AUDIENCE`. Here WIF has
precedence over an `OPENAI_API_KEY`, so a leftover key only logs a warning.

otari, the gateway `dataset-eval`'s open-model harnesses use, federates the same way when
`OTARI_FEDERATION_RULE_ID` is set. Those harnesses read a static key once, so they reach
otari through a local proxy that exchanges the identity token and puts a fresh access token
on every request
([otari_wif.py](../../../agents/dataset-eval/hackbot_agents/dataset_eval/prompt_executor/harnesses/otari_wif.py)).

## Tracing (Weave)

Dashboards: [prod](https://wandb.ai/moz-bugbug/hackbot-prod/weave/agents), [dev](https://wandb.ai/moz-bugbug/hackbot-dev), [test](https://wandb.ai/moz-bugbug/hackbot-test)

Tracing is handled once in the runtime (`hackbot_runtime.tracing`), so every agent
gets it for free: there's nothing to add per agent. On startup the runtime calls
`weave.init()`, which autopatches the Claude Agent SDK (or other supported frameworks) and captures each query,
model response, and tool call, labelled with the agent's name (so the Weave
**Agents** view shows `build-repair`, `bug-fix`, etc. instead of a generic
`claude_agent_sdk`). Subagents are traced inside their parent agent, see
[Subagents](#subagents).

It is **opt-in**: the runtime only traces when it has W&B credentials, and never
fails a run if Weave can't start. `WEAVE_PROJECT` picks the destination project
(a bare `project` or `entity/project`), else the agent's `[tracing] weave_project`
in `hackbot.toml`, else `hackbot-test`.

### Linking a run to its traces

The runtime tags every span with the hackbot run id (surfaced by Weave as
`attributes.hackbot.run_id`, see [tracing.py](../../../libs/hackbot-runtime/hackbot_runtime/tracing.py)).
The Hackbot UI links each run page to the Weave **Agents** view filtered on that
attribute, so all of a run's conversations show up together. The UI's
`WEAVE_PROJECT` (`entity/project`, default `moz-bugbug/hackbot-dev`) must point at
the project the agents trace into.

**Locally**, add the key to your root `.env`; the agent's `compose.yml` should
pass `WANDB_API_KEY` through to the agent container.

`.env`:

```dotenv
WANDB_API_KEY=...
```

`compose.yml`:

```yaml
environment:
  - WANDB_API_KEY=${WANDB_API_KEY:-}
```

**In deployment**, the agent container holds no long-lived key: it authenticates
via W&B [Identity Federation](https://docs.wandb.ai/platform/hosting/iam/identity_federation),
the same mechanism the runtime uses for [model providers](#workload-identity-federation).

### Subagents

Subagents (e.g. bug-fix's `investigator`) are part of their parent agent's run,
not separate agents: they don't appear in the **Agents** view, and their cost
counts towards the parent's.

In a run's trace tree:

```text
invoke_agent bug-fix                      the run's turn
├── chat / execute_tool ...               the main agent's calls
├── invoke_agent bug-fix                  a subagent, hackbot.subagent=investigator
│   └── chat / execute_tool ...           its calls, hackbot.subagent=investigator
├── invoke_agent bug-fix                  a parallel subagent, hackbot.subagent=duplicate_hunter
│   └── ...
└── chat claude-opus-5-5                  subagent token usage, hackbot.subagent=duplicate_hunter,investigator
```

The subagent's description and prompt are on its `invoke_agent` span.

#### Attributes

| Attribute                     | Set on                                    | Use                                                             |
| ----------------------------- | ----------------------------------------- | --------------------------------------------------------------- |
| `attributes.hackbot.run_id`   | every span                                | all spans of one run                                            |
| `attributes.hackbot.subagent` | a subagent's span and everything under it | one subagent's work                                             |
| `attributes.hackbot.subagent` | the usage `chat` spans under the turn     | the subagents' cost, comma-separated if several ran in the turn |

For example, filter on `attributes.hackbot.subagent` containing `investigator` to
see what the investigator did, how long it took and what it cost, or exclude it
to see the main agent alone.

#### Token usage and cost

The SDK reports a subagent's token usage only as part of the turn's per-model
totals. The runtime records that usage on an extra `chat` span per model at the
end of each turn (see `_trace_subagents_as` in
[tracing.py](../../../libs/hackbot-runtime/hackbot_runtime/tracing.py)), so:

- The run's total cost in Weave matches the SDK's `total_cost_usd`.
- The subagents' own `chat` spans show no tokens.
- When several subagents run in one turn, their cost is combined on one span
  and can't be split between them.
- The span also includes the CLI's small helper model calls (e.g. Haiku), which
  Weave may not price.
