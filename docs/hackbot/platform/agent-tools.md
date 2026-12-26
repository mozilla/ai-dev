# The agent tools library

[agent-tools](../../../libs/agent-tools/) holds the tools an agent's model can call to read
Bugzilla, Phabricator, Searchfox and the history of Firefox, and to build Firefox. It knows
nothing about Hackbot, so other projects can use it too.

## A tool is a function

```python
@tool
async def get_bugs(ctx: BugzillaContext, bug_ids: Annotated[list[int], Field(description=...)]) -> dict:
    """Fetch one or more bugs by ID in a single bulk request."""
```

The model sees the function's name, its docstring and its parameters. **They are the prompt
for that tool**, so write them with the same care. The first parameter isn't shown to the
model: it carries what the tool needs to work, such as a client.

To report a failure the model can do something about, raise `ToolError` and say what to do
differently.

## Tools here, actions in the runtime

This library only has tools that read, or that work inside the run. Anything that changes the
outside world is an action, and belongs in the [runtime](runtime.md#recording-actions). The
split lets you tell what a tool can do from where it lives.

## Independent of the AI framework

A tool is declared once, and an adapter presents it to each framework. Supporting another
framework means writing one adapter, without touching any tool.

## Where a tool runs

Tools for services that need a key normally run in [the broker](security.md#the-broker), so
the agent never holds the key. The others run inside the agent. The declaration is the same
either way.

## Good to know

- An agent gets no tool by default. It lists each one it uses.
- Each group of tools has its own optional dependencies, so an agent installs only what it
  needs.
- Building Firefox is slow. An agent that only checks a small fix should build the folder it
  changed, not the whole tree.

To add a tool, see [making common changes](making-changes.md#adding-a-tool).
