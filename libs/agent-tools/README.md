# agent-tools

The tools an agent's model can call to read Bugzilla, Phabricator, Searchfox and Firefox's
history, and to build Firefox. Nothing in it is specific to Hackbot, and it works with more
than one agent framework.

Every tool is read-only, or local to the run. The tools that record actions are in
[hackbot-runtime](../hackbot-runtime/).

How tools work, and how to add one: [the agent tools library](../../docs/hackbot/platform/agent-tools.md).

## Test it

```sh
cd libs/agent-tools
uv run --all-extras pytest
```
