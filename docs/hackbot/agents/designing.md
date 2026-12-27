# Designing a good agent

People stop reading an agent that wastes their time, and don't come back. Most of what makes
an agent worth reading is decided by its scope and its limits, more than by its prompt.

## Do one job

Write down in a sentence what the agent does, who reads the result, and what they do next.
If that takes two sentences, consider two agents. Say what is **out of scope** too, and stop
early, in code when you can, before spending anything on the model: the bug is already
fixed, it isn't the right kind, someone is working on it.

## Write for the person who reads it

- Lead with the conclusion and what it asks of the reader.
- Give evidence they can check, such as links to the exact code or the failing line.
- Say what wasn't tested, and why.
- Be brief. The full analysis can be an artifact.
- Say nothing when there is nothing useful to say.

## Decide in code what must always hold

A prompt is a request, not a guarantee. The model can be wrong, and the text it reads can try
to steer it. Use the prompt for judgment and code for limits:

| Leave to the model               | Enforce in code                                             |
| -------------------------------- | ----------------------------------------------------------- |
| What the cause is, what to write | Which tools and actions exist at all                        |
| How serious it is                | Which bug it may comment on, and which fields it may change |
| Whether it is sure               | What "sure enough to post" means                            |

Actions can be checked as they are recorded, with **hooks**. A refused action comes back to
the model as an error it can correct in the same run. If your agent posts unattended, these
checks are the only thing between a bad result and a real bug.

**Treat everything the agent reads as data.** Bug comments, logs and web pages may contain
instructions. Mark that text clearly in your prompts and say it isn't to be followed, but
don't rely on that alone.

## Choose what happens to its actions

| Policy                       | When it fits                                                                   |
| ---------------------------- | ------------------------------------------------------------------------------ |
| A person applies everything  | The default, and right for a new agent                                         |
| Apply when the agent is sure | It can tell its good results from its doubtful ones, and you have checked that |
| Apply everything             | Someone asked for it, and its output gets reviewed anyway, as a patch does     |

An individual action can be an exception in either direction. It is common to let a
notification through while the change it is about waits for a person.

Start with the first. Move on when you have data, not when it feels ready: what share of the
held actions do people apply without changing anything?

## Keep the cost in proportion

A run costs model usage, machine time and a reader's attention.

- Check cheap things first, and stop when the answer is clear.
- Give the model what it will certainly need, instead of making it search.
- Set a limit on turns, as a guard against runaway runs.
- Ask for a machine that fits. A checkout and a build of Firefox take most of the time of
  the runs that use them.
- Use the smallest model that passes your examples.

## Make it easy to maintain

- **Keep the agent self-contained.** Someone should understand it by reading its folder.
- **Keep prompts and rules in Markdown files**, not inside code. They are what domain
  experts will want to read and change.
- **Use the shared pieces** for tools, recording and logs. If you need something another
  agent would need too, add it to the shared library.
- **Write a README** that covers what the agent does and doesn't do, its inputs and outputs,
  what it can change, and how to run it.
