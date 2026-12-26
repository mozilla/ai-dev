# Reviewing what Hackbot did

## Where the result is

What you see on Bugzilla, Phabricator or Slack is the outcome. The full story is on the
**run page** in the [Hackbot UI](https://hackbot.moz.tools), which Hackbot's messages usually
link to. It has:

- **Status**: whether the run is waiting, running, succeeded, failed or timed out.
- **Findings**: what the agent concluded.
- **Actions**: what it proposed to do, and whether each one has been applied.
- **Artifacts**: the files it produced, including its log and any patch.

"Succeeded" means the agent finished its work. It doesn't mean its conclusion is right, or
that the bug is fixed.

## Automatic or waiting for you

Each agent has a policy for its actions:

- **Applied automatically.** The result is posted as soon as the run succeeds. Agents you
  talk to directly work this way.
- **Applied when the agent is sure.** The agent judges each result. Confident ones are
  posted, and the rest wait for a person.
- **Applied by a person.** Everything waits. This is common for new agents, and for actions
  with a large effect, such as backing out a commit.

The [catalog](catalog.md) says which one each agent follows. Choosing **Review before
publishing** makes any run wait for a person.

### Approving waiting actions

Open the run page, read the proposed actions and their previews, look at the patch if there
is one, then choose **Apply pending actions**.

- It applies **all** of the run's waiting actions. You can't pick some of them.
- They are posted from Hackbot's account, where others will see them.
- If you don't agree with them, leave them. Actions that nobody applies never happen.
- If one fails, the page shows why, and the button changes to **Retry failed actions**. What already
  succeeded isn't repeated.

Nothing from a failed run is posted.

## Reviewing a patch

A patch from Hackbot usually arrives as a **draft revision**, so it doesn't ask for anyone's
review until a person decides it is worth it. To take it further:

1. Read the bug and the patch together. Does it fix the cause, or hide the symptom?
2. Check the test plan for what the agent ran, and what it couldn't.
3. Look for a test that would fail without the fix.
4. Ask for changes with an `@hackbot` comment, or take over the revision and finish it
   yourself.
5. Send it through normal review.

If a link to a try push is included, the push usually started **after** the agent
finished. The agent hasn't seen those results, so look at them yourself.

## Reviewing a comment or an analysis

- Follow its links to the code. Do they show what it says they show?
- Separate what it observed (a log line, a failing test) from what it inferred.
- Read a stated confidence as confidence in the diagnosis, not as proof that a fix works.
- If it changed a field you disagree with, change it back. You have the last word.

## When a run fails

The run page shows the error. Failures are often temporary, such as a service that was down,
and **Retrigger with same inputs** starts the work again. If it fails the same way twice,
the request may be missing something, or you have found a problem in the agent, so
[tell us](../README.md#getting-help) and include the link to the run.

## Giving feedback

Feedback is how the agents get better, and it takes a few seconds:

- **React with 👍 or 👎** to a Hackbot comment on Bugzilla. Some comments also list tags you
  can add to say what was wrong.
- **Correct it in a reply.** The correction stays with the bug, where people and later runs
  will see it.
- **Report a pattern**, such as an agent that keeps making the same mistake or posts where
  it shouldn't, to the [Hackbot team](../README.md#getting-help) with links to a few runs.
