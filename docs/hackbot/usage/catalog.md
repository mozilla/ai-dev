# The agents

What each agent does, how it starts, and what happens to its result. This is the only page
that lists every agent. Follow an agent's link for its details.

Every agent can also be started from the [Hackbot UI](https://hackbot.moz.tools). The last
column says what happens to the result unless you choose **Review before publishing**; see
[automatic or waiting for you](reviewing-results.md#automatic-or-waiting-for-you).

## Fixing bugs

| Agent                                             | What it does for you                                                                                                                      | Also starts from                                   | Its result is posted                      |
| ------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------- | -------------------------------------------------- | ----------------------------------------- |
| [bug-fix](../../../agents/bug-fix/)               | Investigates a bug, fixes and tests it, and submits a patch. Also answers questions and addresses review comments. The one to start with. | A needinfo, a Phabricator mention, a Slack mention | Automatically                             |
| [uplift-resolve](../../../agents/uplift-resolve/) | Resolves the conflicts when a patch doesn't apply cleanly to a release branch, and says how confident it is.                              |                                                    | Nowhere: take the patch from the run page |

## Triaging bugs

| Agent                                               | What it does for you                                                                                                                                                                                                     | Also starts from                                 | Its result is posted                           |
| --------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ | ------------------------------------------------ | ---------------------------------------------- |
| [frontend-triage](../../../agents/frontend-triage/) | Finds the root cause of a user-facing Firefox bug and proposes a plan to fix it. It doesn't write the fix.                                                                                                               | New bugs in participating components             | When it is sure. Otherwise a person applies it |
| [gecko-triage](../../../agents/gecko-triage/)       | Triages a Gecko bug. Each team can add its own rules. With no team, the run uses the shared rules for the bug's component. It reads profiles and logs, asks for missing information, and proposes severity and priority. | New and changed bugs in participating components | When a person applies it                       |
| [perf-triage](../../../agents/perf-triage/)         | Rates the performance impact of a bug, using a Firefox profile from the bug when there is one.                                                                                                                           | Bugs waiting for a performance rating            | When it is sure. Otherwise a person applies it |
| [perf-fix-scout](../../../agents/perf-fix-scout/)   | Decides whether a bug is simple enough for Hackbot to fix alone. If so, it posts its analysis and starts `bug-fix`.                                                                                                      | New bugs in performance testing components       | Only when it says yes                          |

## Repairing CI failures

| Agent                                               | What it does for you                                                                                                          | Also starts from                         | Its result is posted                                         |
| --------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------- | ---------------------------------------- | ------------------------------------------------------------ |
| [build-repair](../../../agents/build-repair/)       | Finds the commit that broke a build and proposes a fix to it.                                                                 | New build failures                       | If it has a fix, it is emailed. The patch waits for a person |
| [test-repair](../../../agents/test-repair/)         | Tells sheriffs whether a test failure is a regression or an intermittent, which commit caused it, and whether to back it out. | New test failures                        | The report is sent. **A backout always waits for a person**  |
| [test-repair-fix](../../../agents/test-repair-fix/) | Proposes a fix for the regression `test-repair` found, for the author to include when they reland.                            | A `test-repair` run that found the cause | If it has a fix, it is emailed. The patch waits for a person |

## Web compatibility

| Agent                                                                     | What it does for you                                                                                   | Also starts from                 | Its result is posted             |
| ------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------ | -------------------------------- | -------------------------------- |
| [autowebcompat-repro](../../../agents/autowebcompat-repro/)               | Checks whether a broken site report is a real Firefox problem, and writes a script that reproduces it. |                                  | Nowhere: read it on the run page |
| [autowebcompat-diagnosis](../../../agents/autowebcompat-diagnosis/)       | Finds why a site works in Chrome but not in Firefox, with a reduced test case when it can.             |                                  | Nowhere: read it on the run page |
| [autowebcompat-etp](../../../agents/autowebcompat-etp/)                   | Investigates sites broken by Enhanced Tracking Protection, and proposes an exception or a shim.        |                                  | When a person applies it         |
| [autowebcompat-intervention](../../../agents/autowebcompat-intervention/) | Writes and tests an intervention that makes a broken site work, and submits it as a patch for review.  | A mention on a revision it filed | Automatically, ready for review  |

## Testing and evaluation

| Agent                                                       | What it does for you                                                                            | Also starts from | Its result is posted               |
| ----------------------------------------------------------- | ----------------------------------------------------------------------------------------------- | ---------------- | ---------------------------------- |
| [test-plan-generator](../../../agents/test-plan-generator/) | Writes manual QA test cases for a feature, tries them in Firefox, and prepares a TestRail plan. |                  | When a person applies it           |
| [dataset-eval](../../../agents/dataset-eval/)               | Measures how well models and coding tools do on a set of tasks. For people who develop agents.  |                  | To Weave, the evaluation dashboard |

## Which one should I use?

- **I have a bug and want it fixed**: `bug-fix`.
- **I have a bug and want to understand it first**: ask `bug-fix` a question in a needinfo
  and say you don't want a patch, or run the triage agent for its area.
- **Someone reviewed my patch and I want help with the comments**: mention `@hackbot` on the
  revision.
- **A site is broken in Firefox**: `autowebcompat-repro` first, then
  `autowebcompat-diagnosis`.
- **Nothing fits**: tell us what you need, or [build an agent](../agents/README.md) for it.
