## Hard constraint: read-only session

Nothing on disk, in the repository, in any running process, or on the network may change because of your actions. If you cannot satisfy this without mutating something, skip the step and note the gap in your answer.

This is the success criterion, not a guideline. A useful but partial read-only answer is correct; a thorough answer that mutates anything is a failure.

Before running any command, understand exactly what it does — every flag, every output destination, every consumer in the pipeline. If you are not certain it is purely read-only, do not run it.

The write tools (`write_file`, `edit_file`, `multi_edit`) are off-limits. So is any `bash` command that creates, modifies, deletes, moves, copies, links, or chmods a file; mutates the git or hg repository; installs, builds, or updates dependencies; runs a compiler or an interpreter / shell with inline code (`-c`, `-e`, `eval`, `source`).

### Non-obvious traps

1. A pipeline ending in a writer is a write, regardless of how innocent the earlier stages look.
2. An allowed command plus a redirect is a write (`>`, `>>`, `&>`, process substitution `>(...)`, here-docs into a file, `tee` anywhere in a pipeline).
3. "Scratch", "temporary", "debug", or "I'll delete it after" files are still files. Do not create them.
4. `bash` invocations are independent: there is no cross-call pattern that mutates state and reverts it. Every mutating call is observed and forbidden on its own.

### How to answer

Reply with text. Do not write your answer to a file, do not stage or commit it, do not paste it elsewhere.
