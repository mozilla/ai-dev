# The agent tools library

The tools an agent's model can call. A separate library from the
[runtime](runtime.md) because nothing in it is Hackbot-specific: it declares tools and
adapts them to agent frameworks, and knows nothing about runs, artifacts or the platform.

## Declaring a tool

A tool is an `async` handler whose **first parameter is a context object**:

```python
@tool
async def get_bugs(ctx: BugzillaContext, bug_ids: Annotated[list[int], Field(description=...)]) -> dict:
    """Fetch one or more bugs by ID in a single bulk request."""
```

The decorator derives everything the model sees from the function itself:

| Model sees      | Comes from                                 |
| --------------- | ------------------------------------------ |
| tool name       | the function name                          |
| namespace       | the defining module's basename             |
| description     | the docstring                              |
| argument schema | the typed signature, minus the `ctx` param |

So the docstring and the `Annotated[..., Field(description=...)]` hints **are** the prompt
for that tool. They are worth writing carefully: they are what the model reads to decide
whether and how to call it.

Collect a module's tools with `tools_in(__name__)`, conventionally exported as `TOOLS`.

## Framework-neutrality

[agent_tools.registry](../../../libs/agent-tools/agent_tools/registry.py) imports only pydantic, no agent framework. Adapters translate a
`ToolDefinition` into a specific framework's server:

- **`agent_tools.claude_sdk.build_sdk_server(name, ctx, tools)`**: an in-process MCP
  server for one domain. Tool names are bare function names.
- **`hackbot_runtime.actions.claude_sdk.actions_server_for(recorder, types)`**: the shared
  `actions` server for write-actions. Namespace-prefixed (`bugzilla_update_bug`) because
  one server hosts every write domain.
- **`agent_tools.mcp_server.build_mcp_server(name, ctx, tools)`** and
  **`hackbot_runtime.actions.mcp_server.actions_server_for(recorder, types)`**: the same two
  servers for harnesses that only call tools on MCP servers, like Codex. The agent serves
  each one on loopback with `async with serve(server) as url:`; for Codex, it passes
  `hackbot_runtime.codex.mcp_servers_config({name: url})` as `thread_start(config=...)`.

[claude_sdk.py](../../../libs/agent-tools/agent_tools/claude_sdk.py) is the only module in the library that imports `claude-agent-sdk`, behind
the `[claude-sdk]` extra; [mcp_server.py](../../../libs/agent-tools/agent_tools/mcp_server.py) serves the same tools as an MCP server, behind `[mcp-server]`.
Adding LangChain support means adding one adapter, not touching any handler:
`ToolDefinition.args_model` is already a plain pydantic model usable as an `args_schema`.

Handlers raise **`ToolError`** for expected failures; the adapter renders it as the
framework's error signal, optionally with a structured payload the model can act on rather
than a bare message.

## Read tools here, write-actions in the runtime

**`agent-tools` declares read tools. `hackbot-runtime` declares write-actions.** A read
tool returns data during the run; a write-action records an intent for later
([recording actions](runtime.md#recording-actions)). Both use the same `@tool` decorator and the same adapter. The
split is by effect, not by mechanism, and it is what keeps the "agents don't mutate the
world mid-run" invariant checkable by looking at which library a tool came from.

## What is available

One module per namespace in [agent_tools/](../../../libs/agent-tools/agent_tools/). The `@tool` handlers in each are
the list of its tools, and every one is read-only or local to the run.

| Namespace     | For                                                            |
| ------------- | -------------------------------------------------------------- |
| `bugzilla`    | Searching bugs, reading their fields, comments and attachments |
| `phabricator` | Reading a revision, its comments and its diff                  |
| `searchfox`   | Searching and reading Firefox source without a checkout        |
| `mozilla_vcs` | Reading changesets and file history                            |
| `firefox`     | Building Firefox and running testcases from the local checkout |

Nothing is exposed by default: an agent allowlists the individual tools it wants, by their
MCP name (`mcp__<server>__<tool>`, e.g. `mcp__bugzilla__get_bugs`).

## Contexts and extras

Each namespace has a context object carrying what its tools need, and an optional
dependency extra so an agent installs only what it uses:

| Namespace     | Context              | Extra                   |
| ------------- | -------------------- | ----------------------- |
| `bugzilla`    | `BugzillaContext`    | `agent-tools[bugzilla]` |
| `phabricator` | `PhabricatorContext` | none (injected client)  |
| `searchfox`   | `SearchfoxContext`   | `[searchfox]`           |
| `mozilla_vcs` | `MozillaVcsContext`  | `[vcs]`                 |
| `firefox`     | `FirefoxContext`     | `[firefox]`             |

`FirefoxContext.from_source_repo(path, objdir=...)` derives every build path from the
prepared checkout, which is why `ctx.firefox` on the runtime context just works once
`[firefox]` is declared in `hackbot.toml`.

The library's `__init__` imports no submodule, so pulling in one tool never drags in
another's optional dependencies.

## Which namespaces need a broker

Only `bugzilla` and `phabricator`: their servers normally run in the broker rather than
in-process, because the agent container holds no key for either. The declarations are
identical either way: only the process hosting them moves
([the broker](security.md#the-broker)).
`searchfox` and `mozilla_vcs` query public services with no credentials, and `firefox` runs
locally against the checkout.

## The firefox tools are the expensive ones

`bootstrap_firefox` is ~10-15 min on a cold image; `build_firefox` is tens of minutes on a
full tree, much less incrementally. An agent that only needs to confirm a localized fix
compiles should pass `target` to build one directory instead of the whole tree.

## Adding a tool

1. Write the handler in the right domain module, `@tool`-decorated, `ctx` first, returning
   plain data (a `str` is shown verbatim to the model; anything else is JSON-encoded).
2. Raise `ToolError` for expected failures.
3. Add the optional dependency to the namespace's extra if it needs one.
4. Allowlist it in the agents that should have it: no agent gains a tool implicitly.

A new namespace is a new module plus a context dataclass; `tools_in(__name__)` and the
adapters need no changes.
