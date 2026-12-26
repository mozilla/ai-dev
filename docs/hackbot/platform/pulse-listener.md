# The pulse listener

The [pulse listener](../../../services/hackbot-pulse-listener/) watches the results of
Firefox's CI and asks for a run when a failure deserves one: `build-repair` for builds,
`test-repair` for tests. It decides only **whether** to investigate. The agents do the
investigating and the reporting.

## What deserves a run

Most failures don't. In order, it leaves out:

1. **Failures that aren't from this push**: old pushes, and tasks that someone started by hand
   or that ran again.
2. **Failures already being handled.** A push gets one run for each agent, because the agent
   looks at the push's other failures itself. A test that stays broken isn't investigated
   again on every later push.
3. **Known problems.** For tests, it waits a while for a sheriff to classify the failure, and
   drops it if it is intermittent or already fixed.
4. **Inherited failures.** It looks at earlier pushes to see whether the failure was already
   there.

Test runs also have a daily limit.

## Decisions to know

**When a check can't be made, it starts the run.** An unnecessary run costs some money. A
missed regression costs more. This is the opposite of the rule for
[permissions](security.md#the-rules).

**It skips the wait for reliable tests.** Waiting for a sheriff delays the failures that
matter most, since real regressions take the longest to classify. If the history of a test
shows that it almost never fails, the failure is probably real, so there is nothing to wait
for.

**Builds and tests are compared differently.** A build has the same name on every push, so it
can be compared by name. Tests are split into numbered chunks whose content changes from push
to push, so they are compared by test manifest, on the same platform.

**Builds wait for earlier pushes to finish, and tests usually don't.** A test failure can be
compared with an older push instead. For a build, that could start two runs for the same problem.

**Its memory is only in the process.** A restart forgets what was handled, and resets the daily
limit.

The timings and limits are settings, with the reasons for their values in
[config.py](../../../services/hackbot-pulse-listener/app/config.py).
