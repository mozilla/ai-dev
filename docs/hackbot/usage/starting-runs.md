# Asking Hackbot for help

You can ask from the tool you are already in. Each way starts a run and brings the answer
back to the same place.

| Where you are          | How to ask                                     | Good for                                       |
| ---------------------- | ---------------------------------------------- | ---------------------------------------------- |
| A bug                  | Request `needinfo?` from `hackbot@mozilla.tld` | Fixing or investigating the bug                |
| A Phabricator revision | Mention `@hackbot` in a comment                | Addressing review comments, explaining a patch |
| A Slack thread         | Mention the Hackbot app                        | Following up on a bug being discussed          |
| Anywhere else          | The [Hackbot UI](https://hackbot.moz.tools)    | Any agent, and full control over the run       |

## From a bug

Request `needinfo?` from `hackbot@mozilla.tld`, with a comment that says what you want. A
needinfo without a comment works too: Hackbot then goes by what the bug says.

- The bug must be public.
- When Hackbot acts on your request, it clears the needinfo. **If the flag is still there
  long after you asked, the run produced nothing**, so check the Hackbot UI or ask for help.
- A fix arrives as a **new** Phabricator revision attached to the bug.

## From a Phabricator revision

Mention `@hackbot` in a general comment or in an inline comment on the code. This works on
revisions Hackbot wrote and on anyone else's.

- It addresses **the comments that mention it**, not the whole review. If you leave several
  inline comments, mention it in each one you want addressed. Submitting them together
  makes them one request.
- If you ask for a change, it **updates that same revision**. If you ask a question, it
  replies without touching the code.
- The revision must be linked to a bug.

## From Slack

Mention the app in a thread that names a bug, as `bug 123456` or a Bugzilla link. It reads
the thread for context, posts a link to the run, and replies in the thread when it is done.
If the thread names several bugs, it takes the most recent one. The app has to be in the
channel.

Some Hackbot messages also have buttons, for example to start a fix from an analysis.
Clicking one starts that run for you. Some of them first post an analysis that was waiting for
approval, and their label says so.

## From the Hackbot UI

Sign in at [hackbot.moz.tools](https://hackbot.moz.tools), choose an agent and fill in its
form. Only the Hackbot UI gives you every agent, and these controls:

- **Review before publishing** holds everything the agent proposes until you approve it.
  Use it when you want to see the result before anyone else does.
- **Optional settings** change the model and how much effort it spends. The defaults are
  chosen for each agent, so leave them unless you have a reason.

The Hackbot UI also lists everyone's recent runs, however they were started. Look there first
if you are wondering whether someone has already tried.

## Agents that start by themselves

You don't have to ask for these:

- **Bug triage**: new or changed bugs in the components of participating teams.
- **CI failures**: build and test failures that look like a new regression.
- **Follow-up work**: an agent can hand its result to another one, as when a failure
  analysis leads to a proposed fix.

To have a triage agent cover your team's components, contact the [Hackbot
team](../README.md#getting-help).

## Writing a good request

An agent reads your request once and can't ask what you meant. Say:

- **What you want back**: a fix, a diagnosis, an answer to a question, a test.
- **What you already know**: the suspected cause, the file, what you ruled out.
- **The limits**: what not to change, or an approach you want or don't want.

| Instead of              | Try                                                                                             |
| ----------------------- | ----------------------------------------------------------------------------------------------- |
| "Can you look at this?" | "Find the cause and propose a fix. It started after bug 1234567. Please add a regression test." |
| "This is wrong"         | "This misses the case where the list is empty. Handle it, and keep the function's signature."   |
| "Why?"                  | "Why is the lock needed here? Don't change the code, just explain."                             |

Agents do best on problems that are well described and can be checked: a clear defect with
steps to reproduce, a failing test, a specific review comment. They do worst on open design
questions, on changes across many areas, and on anything that needs taste.

## Nothing happened?

| Check                                                          | Why                                                      |
| -------------------------------------------------------------- | -------------------------------------------------------- |
| Is there a run in the [Hackbot UI](https://hackbot.moz.tools)? | It may still be running, or it failed and says why       |
| Is the bug public?                                             | A needinfo on a restricted bug is ignored                |
| Is the revision linked to a bug?                               | A mention on one without a bug is ignored                |
| Is the mention in new text, not in a quote?                    | Quoted lines don't count                                 |
| Are you allowed to start runs there?                           | Requests without permission are ignored, without a reply |

If none of these explains it, [ask us](../README.md#getting-help), with a link to the bug or
revision.
