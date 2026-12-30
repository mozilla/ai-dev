# Shipping your agent

## Before you ask for a deployment

- It gives results you would be happy to receive, on a set of real examples.
- It does nothing, cleanly, when there is nothing to do.
- Its limits are enforced in code and covered by tests.
- Its README is written, and someone has agreed to own it.

## 1. Describe it

Your agent tells Hackbot about itself, so the API needs no change. Three things in its folder
make up its **definition**:

- **`AgentInputs`**, in `__main__.py`, is its public interface. The API validates requests
  against it and passes each field to your agent. It inherits from hackbot-runtime's
  `BaseAgentInputs`, which has the inputs of every agent: `require_review`, which holds the
  run's actions for a person, and `runner`, which picks where it runs. The API handles both,
  so your agent has nothing to do for them. Every field is
  an input that callers can set. What the deployment sets isn't one: get it from the runtime, such
  as the broker with `ctx.broker_endpoint("/mcp")`. Keep any other setting, such as an option for
  local runs, in a separate settings class.
- **The description** in `pyproject.toml` says what it does, in a sentence.
- **`hackbot.toml`** has, among others, an `[actions]` table with its [action
  policy](designing.md#choose-what-happens-to-its-actions):

  ```toml
  [actions]
  auto_apply = true
  requires_consent = true
  ```

  The settings are listed in [agents.py](../../../services/hackbot-api/app/agents.py)
  (`AgentConfig`). The table
  is required. If every action should wait for a person, say so with `auto_apply = false`.

A release turns `AgentInputs` into a JSON Schema and stores it with the other two, so there is
nothing to generate or commit. To see what callers will be able to set, run this in the
agent's folder:

```sh
uv run python ../../tools/hackbot-deploy/scripts/input_schema.py <name>
```

An input can't take the name of a variable that the platform sets, such as `BROKER_URL`. CI
checks every agent, so you find out before your release does.

The API checks what a JSON Schema can express: types, required fields, choices, patterns. A
rule in a pydantic validator, such as "one of these two", only runs in your agent, so
breaking it fails the run instead of the request. To have the API check it too, write it as
JSON Schema in `model_config`, with `json_schema_extra`.

The UI in [services/hackbot-ui/](../../../services/hackbot-ui/) has its own list of agents
and a form for their inputs, so add it there too. Add the agent's tests to the CI
configuration, and a row to the [catalog](../usage/catalog.md).

## 2. Deploy it

Hackbot has three environments:

| Environment | For                                                   | How an agent gets there                          |
| ----------- | ----------------------------------------------------- | ------------------------------------------------ |
| Development | Trying a branch. Shared, and the last deployment wins | Pushing to a branch reserved for your agent      |
| Staging     | What is about to ship                                 | Merging a change to the agent's `VERSION`        |
| Production  | Real use                                              | Automatically, once its staging release succeeds |

So for an agent, **a merged version bump reaches production without another approval**. Try
a risky change in development first, and bump the version only when you mean to release.
Merging without a bump releases nothing.

The machine your agent needs is declared in its `hackbot.toml`, and a change to it ships with a
release, like code. So does its definition. The first deployment is also an ordinary release, and
Hackbot can start your agent as soon as it is done. It only shows in the UI once a UI that knows
about it is released, and **a maintainer has to approve that**.

The commands are in [operating Hackbot](../platform/operations.md#releasing), and the rules for
`hackbot.toml` in [deployment](../platform/deployment.md#an-agents-shape).

## 3. Introduce it gradually

1. Start runs yourself from the UI, with a person applying every action.
2. Let the team it serves do the same. Watch what they apply, change and ignore.
3. Connect the automatic trigger, still with a person applying the results. For bugs, this
   is usually a rule in [BugBot](https://github.com/mozilla/bugbot).
4. Let confident results through, if the numbers support it.

Tell the people who will see its output before it starts posting. A surprise comment from a
bot gets a worse reception than an expected one.

## 4. Look after it

**When a run looks wrong**, start from its page in the UI:

| Look at                        | To learn                                                   |
| ------------------------------ | ---------------------------------------------------------- |
| Error                          | Why it failed                                              |
| Findings                       | What it concluded                                          |
| Actions                        | What it proposed, and whether applying it worked           |
| `logs/agent.log`, in Artifacts | What it did, in order                                      |
| Traces (Weave)                 | Every model call and tool call, with its duration and cost |

To reproduce a run, use the same inputs locally. The world may have moved on: the bug can
have new comments, and the source can have changed.

**Traces** are the best way to see patterns across many runs, such as where time and money
go or which tool keeps failing. Access is by invitation to the W&B team, so ask a
maintainer. You can also [query them with an AI
assistant](#querying-traces-with-an-ai-assistant).

**Keep evaluating.** Rerun your examples when you change the prompt, the tools or the model.
A newer model isn't automatically better at your task. Turn each interesting failure into a
new example.

**Retire it** when nobody uses its results. An agent that posts what nobody reads costs
money and attention.

### Querying traces with an AI assistant

Claude Code, or another assistant, can read the traces through the W&B MCP server.

1. Get an invite to the `moz-bugbug` W&B team (Weave access is invite-only).
2. Create an API key, following the [W&B AI assistants guide](https://docs.coreweave.com/products/wandb/platform/ai-assistants).
3. Install the skills and the MCP server:

```bash
export WANDB_API_KEY="<key>"
export WANDB_PROJECT=hackbot-dev
npx skills add wandb/skills --skill '*' --yes
claude mcp add --transport http wandb https://mcp.withwandb.com/mcp --header "Authorization: Bearer <key>"
```

Example query:

```bash
claude "analyze the Weave traces of the test-repair agent for the last week. Find where the time goes and how to make the runs shorter"
```
