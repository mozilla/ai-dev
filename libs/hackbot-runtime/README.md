# hackbot-runtime

The library that runs inside every agent container. It does what is the same for all
agents: preparing the source, setting up model credentials and tracing, recording actions,
and publishing results. An agent's code is only its own logic.

- To build an agent with it, start with
  [how agents work](../../docs/hackbot/agents/how-agents-work.md).
- For what it does and offers, see [the runtime library](../../docs/hackbot/platform/runtime.md).

## Test it

```sh
cd libs/hackbot-runtime
uv run --all-extras pytest
```
