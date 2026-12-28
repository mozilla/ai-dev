# How an agent works

## A run, from the agent's side

```mermaid
flowchart LR
  inputs["Inputs"]
  prepare["The platform<br/>prepares what<br/>you declared"]
  code["Your code<br/>investigates and<br/>records actions"]
  save["The platform<br/>saves findings,<br/>logs and changes"]
  actions["Actions<br/>are applied after<br/>the run succeeds"]

  inputs --> prepare --> code --> save --> actions
```

An agent is a container that starts, does one piece of work and exits. **Nothing survives
the run** except what is saved as a result: not the checkout, the build, or anything the
agent learned. If a later run needs to know something, it has to be somewhere it can read,
such as the bug.

## The contract

Your code is a Python package with one entry point:

```python
class AgentInputs(BaseSettings):        # this run's inputs
    bug_id: int


async def main(ctx: HackbotContext) -> MyResult:
    inputs = AgentInputs()
    ...                                 # your agent
    return MyResult(...)                # a HackbotAgentResult


run_async(main)
```

- **To succeed, return** a `HackbotAgentResult` with your own fields. They become the run's
  findings.
- **To fail, raise.** Use `AgentError` for a failure you can explain, and let anything
  unexpected propagate. Actions from a failed run are never applied.
- **`ctx` is your window to the platform**: the source checkout, credentials for the model,
  the action recorder, and a place to publish files.

"I looked, and there is nothing to do" is a **success** with findings that say so, not a
failure.

The library behind this is [hackbot-runtime](../platform/runtime.md). Its
page lists what `ctx` offers.

## Declaring what you need

Anything the platform has to prepare is declared in the agent's `hackbot.toml`: a source
checkout, Firefox build paths, model providers, and the machine it runs on. Declare only
what you use. An agent that only reads bugs doesn't need a checkout of Firefox.

The rest has its own place:

| What                                            | Where it goes                        |
| ----------------------------------------------- | ------------------------------------ |
| What changes on every run, such as a bug number | Inputs                               |
| Models, tools, limits                           | Code                                 |
| Instructions for the model                      | Markdown files: `prompts/`, `rules/` |
| Secrets                                         | Never in the agent. See below        |

## Tools read, actions write

This is the rule that makes Hackbot safe to run unattended:

- A **tool** gives the model information, or works inside the run's own workspace: search
  for bugs, read a revision, build Firefox. It takes effect immediately.
- An **action** is a change to the outside world: comment on a bug, submit a patch, post to
  Slack. Calling it only **records the intent**. Hackbot carries it out after the run
  succeeds.

This has consequences for how you write an agent:

- The agent never sees the outcome of its own actions. It can't submit a patch and
  then read the review in the same run.
- A run that fails halfway leaves nothing half done.
- Everything it proposes can be reviewed first, along with the reason it gave.
- When a later action needs something from an earlier one, such as the link to a revision
  that doesn't exist yet, it uses a placeholder that is filled in when they are applied.

Nothing is available by default. Your agent lists each tool and each action it may use. The
shared ones are in [agent-tools](../platform/agent-tools.md) and in the
[runtime's actions](../platform/runtime.md#recording-actions).

There is one exception: `build-repair` can push to try during its run, when the person who
starts it asks for that. Don't take it as a model for a new agent.

**Source changes** work the same way. The agent edits its checkout as you would, and the
runtime saves the difference as a patch. An action then says what to do with it.

## Agents don't hold credentials

An agent reads text written by strangers and runs code a model chose, so assume it can be
tricked. It is never handed a service's API keys. When it needs to read from a service that
requires one, a small companion process, the **broker**, holds the key and offers only the
read operations your agent needs. Access to models uses short-lived credentials that the
runtime sets up.

You decide which reads the broker offers. The reasons and limits are in
[trust boundaries](../platform/security.md).

## One agent or several?

Agents can be **chained**: one records that another should start. Split the work when the
first part is useful on its own, or when most runs end there. `test-repair`, for example,
gives sheriffs a verdict right away, and only then does `test-repair-fix` start on a patch.

To chain two agents:

- The first declares which agents it may start, and records the action that starts one.
- Its action policy has to let that action apply by itself. Otherwise the second agent waits for
  a person.
- The second accepts a parent run as an input if it needs the first one's results. Without
  that, it gets only the bug.

[test-repair](../../../agents/test-repair/) and
[test-repair-fix](../../../agents/test-repair-fix/) show both sides.

If nobody needs the intermediate result, use stages inside one agent instead. A cheap stage
that decides whether to continue often pays for itself.
