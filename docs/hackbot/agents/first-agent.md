# Your first agent

By the end of this page you will have run an existing agent on your machine, and turned a
copy of it into your own. Nothing you do here can change a real bug or revision: **local
runs record actions but never apply them**.

## 1. Set up

You need Docker with Compose, [uv](https://docs.astral.sh/uv/), a clone of
[mozilla/ai-dev](https://github.com/mozilla/ai-dev), and a `.env` file at its root:

```dotenv
# Never commit this file.
ANTHROPIC_API_KEY=...
BUGZILLA_API_URL=https://bugzilla.mozilla.org/rest
BUGZILLA_API_KEY=...
```

Use a Bugzilla key from an account that **can't see private bugs**. Whatever the agent reads
goes to a model and into local files. Agents that use other services need more variables,
which their READMEs list.

On Linux, run `mkdir -p ~/hackbot/artifacts` first, or Docker creates it as root and the
agent can't write its results.

## 2. Run an existing agent

`perf-fix-scout` is a good first one. It is small, and needs no checkout or build. From the
root of the repository, with the number of a public, open bug that has no patch and no
comment from Hackbot (it skips the others without calling the model):

```sh
BUG_ID=1234567 docker compose --env-file .env \
  -f agents/perf-fix-scout/compose.yml up perf-fix-scout-agent --build
```

This calls a real model, so it costs a little. When it ends, look in
`~/hackbot/artifacts/<run_id>/`:

- `summary.json` is the whole result: its status, findings and recorded actions.
- `logs/agent.log` shows what the agent did, step by step.
- `changes/` holds a patch, for agents that edit source.

## 3. Read its code

Now read [agents/perf-fix-scout/](../../../agents/perf-fix-scout/), in this order: its
README, `hackbot.toml`, the prompt, `__main__.py`, then `agent.py`. Match each part to what
you saw in the log. Every agent has the same layout, described in
[agents/README.md](../../../agents/README.md).

## 4. Copy the closest one

| Your agent...                           | Start from                                                  |
| --------------------------------------- | ----------------------------------------------------------- |
| Reads something and decides or comments | [perf-fix-scout](../../../agents/perf-fix-scout/)           |
| Investigates source and changes it      | [bug-fix](../../../agents/bug-fix/), the reference agent    |
| Drives a browser                        | [test-plan-generator](../../../agents/test-plan-generator/) |
| Continues the work of another agent     | [test-repair-fix](../../../agents/test-repair-fix/)         |

Then make it yours:

1. Rename the folder, the package, and every mention of the old name in `pyproject.toml`,
   the `Dockerfile` and `compose.yml`. Run `uv lock`.
2. Cut `hackbot.toml` down to what you need.
3. Define your inputs and your result. Each input is an environment variable: `bug_id` is
   `BUG_ID`. List it in `compose.yml` too, or it never reaches the container. Decide on the
   findings before the prompt: they are what you will judge the agent by. Your inputs, the
   description in `pyproject.toml` and the `[actions]` table in `hackbot.toml` are also what Hackbot [knows about your
   agent](shipping.md#1-describe-it).
4. Write the prompt. Then allow the tools it needs, and only those.
5. Leave actions out at first. Read the findings until you agree with them, then add
   actions one at a time.

**Don't create `hackbot_agents/__init__.py`.** Its absence is what lets several agents be
installed side by side. With it, they overwrite each other in confusing ways.

## 5. Try it on real cases

Run it on ten or so real examples before you polish anything. Include easy ones, ones a
person found hard, ones where the right answer is to do nothing, and ones outside its scope.
Keep the list, since you will rerun it each time you change the prompt or the model.

When a result is wrong, find out why in the log. Usually the agent didn't have some
information, had it and wasn't told what mattered, or wasn't told when to stop. Each has a
different fix.

Test your own code, such as input handling, checks on actions and message formatting, with
ordinary unit tests in the agent's `tests/`. They shouldn't call a model:

```sh
cd agents/<name>
uv run --extra dev pytest
```

Next: [designing a good agent](designing.md).
