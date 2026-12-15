"""Filesystem and shell tools registered with pydantic-ai agents.

Mirrors Claude Code's built-in tool surface so any provider/model works with
a consistent set of tools. Each tool takes a single Pydantic
args model; pydantic-ai unwraps it into a flat JSON schema. The tools share
a per-session ``ToolSession`` (cwd + mtime-stamped seen-file map) closure-bound at
``build_filesystem_tools`` time.
"""

from __future__ import annotations

import asyncio
import codecs
import contextlib
import dataclasses
import fnmatch
import os
import shutil
import signal
import sys
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING, Literal

from pydantic import BaseModel, ConfigDict, Field

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

_MAX_TOOL_OUTPUT_CHARS = 30_000
# read_file refuses files past this size or containing a NUL byte in the
# first chunk; keeps the model from inhaling generated artifacts or binaries.
_MAX_READ_BYTES = 5 * 1024 * 1024
_BINARY_PROBE_BYTES = 8192
# Per-line truncation for read_file; matches Claude Code's long-line behavior.
_READ_LINE_MAX = 2000
# Bash timeout bounds; the model can ask for any value in this range. Tests
# patch ``_BASH_TIMEOUT_MIN`` down to keep timeout-path assertions snappy.
_BASH_TIMEOUT_MIN: float = 1
_BASH_TIMEOUT_MAX: float = 1800
# Sentinel emitted by the bash wrapper subshell so the parent can capture the
# command's final cwd. Random-looking enough that legitimate stdout won't
# collide; versioned so the marker can change without confusing old captures.
_BASH_CWD_MARKER = "__AGENTBACKEND_CWD_MARKER_v1__:"

# Heuristic skip-list for recursive walks — mirrors what ripgrep skips by
# default. Shared between glob_files and ls so a ``**/*`` glob on a large
# tree doesn't descend into vendored or VCS dirs.
_SKIP_DIRS = frozenset(
    {".git", ".hg", ".svn", "node_modules", "__pycache__", ".venv", ".tox"}
)

# Pattern denylist for parent-process env vars forwarded to ``bash``. The
# parent holds API keys and other secrets the model must not see; everything
# else passes through so cross-platform shell utilities and build tooling
# (mach, cargo, rustup, …) just work without per-platform allowlist patching.
# Match is case-insensitive on the variable name only.
_SECRET_SUFFIXES = (
    "_API_KEY",
    "_TOKEN",
    "_SECRET",
    "_PASSWORD",
    "_PASS",
    "_CREDENTIALS",
)
_SECRET_PREFIXES = ("AWS_", "GCP_", "GOOGLE_APPLICATION_")


def _looks_like_secret(name: str) -> bool:
    """Return True if ``name`` matches a known-secret prefix or suffix."""
    upper = name.upper()
    return upper.endswith(_SECRET_SUFFIXES) or upper.startswith(_SECRET_PREFIXES)


TodoStatus = Literal["pending", "in_progress", "completed"]
TodoPriority = Literal["low", "medium", "high"]


class TodoItem(BaseModel):
    """One entry in the todo list."""

    id: str = Field(
        description=(
            "Stable identifier for this item (e.g. '1', '2'). Carry the same"
            " id forward across calls to track individual items."
        ),
    )
    content: str = Field(description="The task in imperative form.")
    status: TodoStatus = Field(
        description="'pending', 'in_progress', or 'completed'.",
    )
    priority: TodoPriority = Field(
        description="'low', 'medium', or 'high'.",
    )


@dataclasses.dataclass
class ToolSession:
    """Mutable per-agent-run state shared across tool calls.

    Tracks the working directory (mutated by bash on each directory change)
    and a map of resolved file paths to their mtime at read time, which gates
    write and edit operations: both are refused if the file has not been read,
    or if its mtime has changed since the last read. Per-agent todo items are
    kept here so each agent's checklist remains isolated from its parent and
    any subagents.
    """

    base_cwd: Path
    cwd: Path
    seen_files: dict[Path, int] = dataclasses.field(default_factory=dict)
    todos: list[TodoItem] = dataclasses.field(default_factory=list)

    def mark_read(self, path: Path) -> None:
        """Record the current mtime of path as the version the model has seen."""
        resolved = path.resolve()
        self.seen_files[resolved] = resolved.stat().st_mtime_ns

    def reread_message(self, path: Path) -> str | None:
        """Return why path must be re-read before writing, or None if fresh.

        Args:
            path: Path to the file (resolved or relative; resolved internally).
        """
        resolved = path.resolve()
        recorded = self.seen_files.get(resolved)
        if recorded is None:
            return "File has not been read this session; read it before writing to it."
        if resolved.stat().st_mtime_ns != recorded:
            return (
                "File changed on disk since it was read; read it again before editing."
            )
        return None


class ToolModel(BaseModel):
    """Base Tool Model.

    Disables model "extras" to ensure the resulting JSON schema has
    "additionalProperties": False.
    """

    model_config = ConfigDict(extra="forbid")


class ReadFileArgs(ToolModel):
    """Inputs for ``read_file``."""

    path: str = Field(
        description="Path to the file to read, absolute or relative to cwd."
    )
    offset: int = Field(
        default=1, description="One-based line number to start reading from."
    )
    limit: int = Field(default=2000, description="Maximum number of lines to return.")


class WriteFileArgs(ToolModel):
    """Inputs for ``write_file``."""

    path: str = Field(
        description=(
            "Path to the file to write, absolute or relative to cwd. Parent"
            " directories are created if they do not exist."
        )
    )
    content: str = Field(
        description="UTF-8 content to write. Overwrites any existing file."
    )


class EditFileArgs(ToolModel):
    """Inputs for ``edit_file``."""

    path: str = Field(
        description="Path to the file to edit, absolute or relative to cwd."
    )
    old_string: str = Field(
        description=(
            "Exact substring to replace. Must appear exactly once in the"
            " file unless replace_all is true. Do NOT include the"
            " ``<spaces><n><tab>`` line-number prefix emitted by read_file."
        )
    )
    new_string: str = Field(description="Replacement text.")
    replace_all: bool = Field(
        default=False,
        description="Replace every occurrence instead of requiring one.",
    )


class EditOp(ToolModel):
    """One edit within a ``multi_edit`` operation."""

    old_string: str = Field(description="Exact substring to replace.")
    new_string: str = Field(description="Replacement text.")
    replace_all: bool = Field(
        default=False,
        description="Replace every occurrence instead of requiring one.",
    )


class MultiEditFileArgs(ToolModel):
    """Inputs for ``multi_edit``."""

    path: str = Field(
        description="Path to the file to edit, absolute or relative to cwd."
    )
    edits: list[EditOp] = Field(
        description=(
            "Edits applied in sequence. All-or-nothing: if any edit fails,"
            " the file is left untouched."
        )
    )


class GlobFilesArgs(ToolModel):
    """Inputs for ``glob_files``."""

    pattern: str = Field(
        description="Glob pattern to match, such as '**/*.cpp'. Must be relative."
    )
    root: str | None = Field(
        default=None,
        description="Directory to search, absolute or relative to cwd.",
    )
    max_results: int = Field(
        default=200, description="Maximum number of paths to return."
    )


class LsArgs(ToolModel):
    """Inputs for ``ls``."""

    path: str = Field(description="Directory to list, absolute or relative to cwd.")
    ignore: list[str] | None = Field(
        default=None,
        description="Optional list of filename glob patterns to omit.",
    )


class GrepFilesArgs(ToolModel):
    """Inputs for ``grep_files``."""

    pattern: str = Field(description="Regular expression (ripgrep syntax).")
    root: str | None = Field(
        default=None,
        description="Directory or file to search, absolute or relative to cwd.",
    )
    glob: str | None = Field(
        default=None,
        description="Optional filename glob filter, such as '*.cpp'.",
    )
    type: str | None = Field(
        default=None,
        description="Optional ripgrep file-type filter, such as 'py' or 'cpp'.",
    )
    case_sensitive: bool = Field(
        default=True, description="Whether the search is case-sensitive."
    )
    output_mode: Literal["content", "files_with_matches", "count"] = Field(
        default="files_with_matches",
        description=(
            "'content' → matching lines; 'files_with_matches' → paths only;"
            " 'count' → ``path:count`` per file."
        ),
    )
    line_numbers: bool = Field(
        default=False,
        description="Prefix content matches with line numbers (-n).",
    )
    before_context: int = Field(
        default=0, description="Lines of context before each content match (-B)."
    )
    after_context: int = Field(
        default=0, description="Lines of context after each content match (-A)."
    )
    context: int = Field(
        default=0,
        description="Lines of context on both sides of each content match (-C).",
    )
    multiline: bool = Field(
        default=False,
        description="Allow patterns to match across line boundaries (-U).",
    )
    head_limit: int | None = Field(
        default=None,
        description="Truncate the result to the first N output rows.",
    )
    max_results: int = Field(
        default=200,
        description="Legacy alias for head_limit when head_limit is unset.",
    )


class BashArgs(ToolModel):
    """Inputs for ``bash``."""

    command: str = Field(description="Shell command to execute.")
    cwd: str | None = Field(
        default=None,
        description=(
            "One-off cwd for this call. If omitted, the session cwd is used"
            " (which persists across calls — bash is cwd-stateful)."
        ),
    )
    timeout: int = Field(default=120, description="Timeout in seconds.")


class TodoWriteArgs(BaseModel):
    """Inputs for ``todo_write``."""

    todos: list[TodoItem] = Field(
        description=(
            "Complete replacement list. Pass the full desired state on every"
            " call: include an item to keep it, omit it to remove it, change"
            " its status to update it, or pass an empty list to clear all todos."
        ),
    )


def _resolve_path(path: str | Path, cwd: Path) -> Path:
    """Resolve *path* against *cwd*, expanding ``~`` and symlinks."""
    candidate = Path(path).expanduser()
    if not candidate.is_absolute():
        candidate = cwd / candidate
    return candidate.resolve()


def _atomic_write_text(path: Path, content: str) -> None:
    """Write *content* to *path* atomically via a tempfile + ``os.replace``.

    A crash, parallel writer, or reader between the truncation and final
    write of a plain ``write_text`` would otherwise observe a partial file.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        prefix=f".{path.name}.", suffix=".tmp", dir=path.parent
    )
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(content)
        tmp_path.replace(path)
    except BaseException:
        tmp_path.unlink(missing_ok=True)
        raise


def _truncate_output(text: str, limit: int = _MAX_TOOL_OUTPUT_CHARS) -> str:
    """Return *text* or ``text[:limit] + truncation marker`` if oversized."""
    if len(text) <= limit:
        return text
    omitted = len(text) - limit
    return f"{text[:limit]}\n\n[truncated {omitted} characters]"


def _format_read_line(line_no: int, line: str) -> str:
    """Format one read_file row as ``cat -n``: right-justified n + tab + line.

    Lines past ``_READ_LINE_MAX`` chars are truncated with a trailing marker
    so the model doesn't get a single multi-megabyte minified-JS line.
    """
    body = line.rstrip("\n")
    if len(body) > _READ_LINE_MAX:
        body = body[:_READ_LINE_MAX] + "[... line truncated]"
    return f"{line_no:>6}\t{body}"


_TODO_GLYPHS: dict[TodoStatus, str] = {
    "pending": " ",
    "in_progress": ">",
    "completed": "x",
}


def build_filesystem_tools(
    cwd: Path | None = None,
    env: Mapping[str, str] | None = None,
    *,
    session: ToolSession | None = None,
) -> list[Callable[..., object]]:
    """Return filesystem + shell tools bound to *cwd* and shell *env*.

    Each tool takes a single Pydantic args model; pydantic-ai detects the
    single-BaseModel argument and unwraps it, so the JSON schema the model
    sees is flat (one property per field on the args model). All tools
    share one ``ToolSession`` so ``bash`` cwd persists and the read-first
    invariant on Write/Edit works.

    Pass an existing *session* to reuse state (cwd, seen-file set, todos)
    across separate ``build_filesystem_tools`` calls — e.g. to keep the
    todo list alive across verifier-rejection retries in the same analysis.

    Raises ``RuntimeError`` if ripgrep (``rg``) is not on PATH — grep_files
    shells out to it and a missing binary should fail loudly at setup time.
    """
    rg_path = shutil.which("rg")
    if rg_path is None:
        raise RuntimeError(
            "ripgrep (rg) is required for grep_files; install it via your"
            " package manager (e.g. ``apt install ripgrep`` or ``brew install"
            " ripgrep``)."
        )

    if session is None:
        base_cwd = (cwd or Path.cwd()).resolve()
        session = ToolSession(base_cwd=base_cwd, cwd=base_cwd)
    bash_env: dict[str, str] = {
        k: v for k, v in os.environ.items() if not _looks_like_secret(k)
    }
    if env:
        bash_env.update(dict(env))

    async def read_file(args: ReadFileArgs) -> str:
        """Read a text file and return ``cat -n``-style numbered lines.

        Records the file in the session so a later write_file / edit_file /
        multi_edit on the same path is permitted (the read-first invariant).
        Refuses binaries (NUL probe) and files past 5 MB.
        """
        if args.offset < 1:
            return f"offset must be >= 1, got {args.offset}"
        file_path = _resolve_path(args.path, session.cwd)
        if not file_path.is_file():
            return f"File not found: {file_path}"

        size = file_path.stat().st_size
        if size == 0:
            session.mark_read(file_path)
            return f"File exists but is empty: {file_path}"
        if size > _MAX_READ_BYTES:
            return (
                f"File too large ({size:,} bytes; cap is"
                f" {_MAX_READ_BYTES:,}): {file_path}"
            )
        with file_path.open("rb") as probe:
            if b"\x00" in probe.read(_BINARY_PROBE_BYTES):
                return f"Binary file refused: {file_path}"

        start = args.offset
        end = start + max(args.limit, 1) - 1
        lines: list[str] = []
        with file_path.open(encoding="utf-8", errors="replace") as handle:
            for line_no, line in enumerate(handle, 1):
                if line_no < start:
                    continue
                if line_no > end:
                    break
                lines.append(_format_read_line(line_no, line))
        session.mark_read(file_path)
        return _truncate_output("\n".join(lines))

    async def write_file(args: WriteFileArgs) -> str:
        """Write a UTF-8 text file, creating parent directories as needed.

        If the target file already exists, the model must Read it earlier
        in this session — otherwise the write is refused so the model
        can't blindly overwrite something it hasn't inspected.
        """
        file_path = _resolve_path(args.path, session.cwd)
        if file_path.exists() and (msg := session.reread_message(file_path)):
            return msg
        _atomic_write_text(file_path, args.content)
        session.mark_read(file_path)
        return f"Wrote {len(args.content)} chars to {file_path}"

    async def edit_file(args: EditFileArgs) -> str:
        """Replace exact text inside an existing file.

        Requires the file to have been Read earlier in this session. Use
        replace_all=true for ambiguous matches; otherwise old_string must
        appear exactly once.
        """
        file_path = _resolve_path(args.path, session.cwd)
        if not file_path.is_file():
            return f"File not found: {file_path}"
        if msg := session.reread_message(file_path):
            return msg
        original = file_path.read_text(encoding="utf-8")
        updated, message = _apply_edit(
            original, args.old_string, args.new_string, args.replace_all, file_path
        )
        if updated is None:
            return message
        _atomic_write_text(file_path, updated)
        session.mark_read(file_path)
        return message

    async def multi_edit(args: MultiEditFileArgs) -> str:
        """Apply a sequence of exact-string edits to one file atomically.

        Same read-first rule as edit_file. If any edit fails (no match,
        ambiguous match), the file is left untouched and the failure is
        reported with the index of the failing edit.
        """
        file_path = _resolve_path(args.path, session.cwd)
        if not file_path.is_file():
            return f"File not found: {file_path}"
        if msg := session.reread_message(file_path):
            return msg
        if not args.edits:
            return "multi_edit requires at least one edit"
        current = file_path.read_text(encoding="utf-8")
        for index, op in enumerate(args.edits):
            updated, message = _apply_edit(
                current, op.old_string, op.new_string, op.replace_all, file_path
            )
            if updated is None:
                return f"Edit #{index + 1} failed: {message}"
            current = updated
        _atomic_write_text(file_path, current)
        session.mark_read(file_path)
        return f"Applied {len(args.edits)} edits to {file_path}"

    async def glob_files(args: GlobFilesArgs) -> str:
        """List files matching a relative glob, newest-modified first.

        The pattern must be relative; give an absolute directory via ``root``,
        not in the pattern. ``**`` recurses; common VCS / build dirs (``.git``,
        ``node_modules``, …) are pruned. Sorted by mtime descending.
        """
        root_path = _resolve_path(args.root or ".", session.cwd)
        if not root_path.is_dir():
            return f"Directory not found: {root_path}"
        # Path.glob raises on an absolute pattern; steer the model to 'root'.
        if Path(args.pattern).is_absolute():
            return (
                "pattern must be relative; pass the directory via 'root' and"
                " keep 'pattern' relative (e.g. root='/abs/dir',"
                f" pattern='**/*.cpp'). Got: {args.pattern!r}"
            )

        limit = max(args.max_results, 1)
        matches: list[tuple[float, Path]] = []
        for path in root_path.glob(args.pattern):
            # Only inspect parts under root_path; otherwise an ancestor
            # named e.g. ``.git`` would skip every match in the tree.
            relative = path.relative_to(root_path)
            if any(part in _SKIP_DIRS for part in relative.parts):
                continue
            try:
                mtime = path.stat().st_mtime
            except OSError:
                # Race: file disappeared between glob and stat. Skip.
                continue
            matches.append((mtime, path))
        matches.sort(key=lambda item: item[0], reverse=True)
        return _truncate_output("\n".join(str(p) for _, p in matches[:limit]))

    async def ls(args: LsArgs) -> str:
        """List the immediate entries of a directory, alphabetically.

        Directories are suffixed with ``/``. ``_SKIP_DIRS`` are always
        omitted; the ``ignore`` arg adds extra fnmatch-style filters.
        """
        dir_path = _resolve_path(args.path, session.cwd)
        if not dir_path.is_dir():
            return f"Directory not found: {dir_path}"
        ignore = tuple(args.ignore or ())
        rows: list[str] = []
        try:
            entries = sorted(dir_path.iterdir(), key=lambda p: p.name)
        except OSError as exc:
            return f"Cannot list {dir_path}: {exc}"
        for entry in entries:
            if entry.name in _SKIP_DIRS:
                continue
            if any(fnmatch.fnmatch(entry.name, pat) for pat in ignore):
                continue
            rows.append(f"{entry.name}/" if entry.is_dir() else entry.name)
        return _truncate_output("\n".join(rows))

    async def grep_files(args: GrepFilesArgs) -> str:
        """Search files via ripgrep; supports content/file/count modes.

        ``output_mode='files_with_matches'`` (the default) returns paths
        only; ``'content'`` returns matching lines; ``'count'`` returns
        ``path:count`` per file. Context (-A/-B/-C), line numbers (-n),
        glob/type filters, and multiline (-U) all map onto ripgrep flags.
        """
        root_path = _resolve_path(args.root or ".", session.cwd)
        if not root_path.exists():
            return f"Path not found: {root_path}"

        cmd: list[str] = [
            rg_path,
            "--no-config",
            "--color",
            "never",
        ]
        if args.output_mode == "files_with_matches":
            cmd.append("-l")
        elif args.output_mode == "count":
            cmd.append("-c")
        else:
            cmd.extend(["--no-heading", "--with-filename"])
            if args.line_numbers:
                cmd.append("-n")
            if args.context:
                cmd.extend(["-C", str(args.context)])
            else:
                if args.before_context:
                    cmd.extend(["-B", str(args.before_context)])
                if args.after_context:
                    cmd.extend(["-A", str(args.after_context)])
        if not args.case_sensitive:
            cmd.append("-i")
        if args.multiline:
            cmd.extend(["-U", "--multiline-dotall"])
        if args.glob:
            cmd.extend(["-g", args.glob])
        if args.type:
            cmd.extend(["-t", args.type])
        cmd.extend(["--", args.pattern, str(root_path)])

        process = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout_bytes, stderr_bytes = await process.communicate()
        # rg exit codes: 0 = matches, 1 = no matches, 2 = error.
        if process.returncode == 2:
            err = stderr_bytes.decode("utf-8", errors="replace").rstrip()
            return f"ripgrep error: {err}"

        text = stdout_bytes.decode("utf-8", errors="replace")
        head_limit = (
            args.head_limit if args.head_limit is not None else args.max_results
        )
        if head_limit > 0:
            lines = text.splitlines()
            if len(lines) > head_limit:
                text = "\n".join(lines[:head_limit])
            else:
                text = "\n".join(lines)
        return _truncate_output(text)

    async def bash(args: BashArgs) -> str:
        """Run a shell command in the session cwd.

        cwd PERSISTS across calls: ``cd foo`` in one call affects the next.
        Env and shell-vars do NOT persist (each call is a fresh shell). If
        the command's cwd escapes the agent's base cwd, it is reset and a
        notice is appended.
        """
        if args.cwd is not None:
            run_cwd = _resolve_path(args.cwd, session.cwd)
            persist_cwd = False
        else:
            run_cwd = session.cwd
            persist_cwd = True
        timeout = min(max(args.timeout, _BASH_TIMEOUT_MIN), _BASH_TIMEOUT_MAX)

        # Wrap the user command so the final cwd is emitted after it runs.
        # ``;`` between statements (not ``&&``) so we still capture cwd even
        # when the command fails. ``__rc`` saves the user-command exit code so
        # the marker emission doesn't clobber it.
        wrapped = (
            f"{args.command}\n__rc=$?; printf '\\n%s%s\\n' "
            f"'{_BASH_CWD_MARKER}' \"$(pwd)\"; exit $__rc"
        )

        # ``start_new_session`` puts the shell in its own process group so we can
        # SIGKILL the whole tree on timeout. Without it, ``process.kill()`` only
        # reaps the wrapper shell — orphaned children keep the stdout/stderr pipes
        # open and ``process.wait()`` blocks until they exit naturally.
        process = await asyncio.create_subprocess_shell(
            wrapped,
            cwd=run_cwd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            env=dict(bash_env),
            start_new_session=sys.platform != "win32",
        )
        assert process.stdout is not None
        assert process.stderr is not None
        stdout_pipe = process.stdout
        stderr_pipe = process.stderr

        # Drain each stream into a bounded buffer; once the cap is hit, keep
        # reading-and-discarding so the writer doesn't block on a full pipe.
        # Without this, a runaway command (``yes``, ``cat /dev/zero``) would
        # buffer everything in memory before truncation. Decode incrementally
        # so the cap counts characters (matching ``_MAX_TOOL_OUTPUT_CHARS``)
        # and chunk boundaries never split a UTF-8 codepoint.
        stdout_chunks: list[str] = []
        stderr_chunks: list[str] = []

        async def _drain(stream: asyncio.StreamReader, chunks: list[str]) -> None:
            decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
            total = 0
            while True:
                if total >= _MAX_TOOL_OUTPUT_CHARS:
                    while await stream.read(8192):
                        pass
                    return
                raw = await stream.read(8192)
                if not raw:
                    tail = decoder.decode(b"", final=True)
                    if tail:
                        chunks.append(tail[: _MAX_TOOL_OUTPUT_CHARS - total])
                    return
                text = decoder.decode(raw)
                if not text:
                    continue
                remaining = _MAX_TOOL_OUTPUT_CHARS - total
                if len(text) > remaining:
                    chunks.append(text[:remaining])
                    total = _MAX_TOOL_OUTPUT_CHARS
                else:
                    chunks.append(text)
                    total += len(text)

        try:
            await asyncio.wait_for(
                asyncio.gather(
                    _drain(stdout_pipe, stdout_chunks),
                    _drain(stderr_pipe, stderr_chunks),
                    process.wait(),
                ),
                timeout=timeout,
            )
        except TimeoutError:
            # Kill the entire process group so children spawned by the shell (the
            # whole pipeline / backgrounded jobs) die too. ``killpg`` is POSIX-only;
            # on Windows fall back to ``process.kill`` (only the shell itself).
            if sys.platform != "win32":
                with contextlib.suppress(ProcessLookupError):
                    os.killpg(process.pid, signal.SIGKILL)
            else:
                process.kill()
            await process.wait()
            return f"Timed out after {timeout}s"

        stdout_text = "".join(stdout_chunks)
        stderr_text = "".join(stderr_chunks)
        index = stdout_text.rfind(_BASH_CWD_MARKER)
        if index < 0:
            marker_cwd = None
        else:
            marker_cwd = stdout_text[index + len(_BASH_CWD_MARKER) :].rstrip("\r\n")
            stdout_text = stdout_text[:index].removesuffix("\n")

        cwd_note = ""
        if persist_cwd and marker_cwd is not None:
            new_cwd = Path(marker_cwd)
            try:
                new_cwd.relative_to(session.base_cwd)
                session.cwd = new_cwd
            except ValueError:
                session.cwd = session.base_cwd
                cwd_note = (
                    f"\n\n[cwd escaped base directory ({new_cwd}); reset to"
                    f" {session.base_cwd}]"
                )

        output = (
            f"exit_code={process.returncode}\n\n"
            f"stdout:\n{stdout_text}\n\n"
            f"stderr:\n{stderr_text}{cwd_note}"
        )
        return _truncate_output(output)

    async def todo_write(args: TodoWriteArgs) -> str:
        """Maintain a per-agent todo checklist via full-list replacement.

        Pass the complete desired state every call. The prior list is replaced
        wholesale, so include an item to keep it, omit it to remove it, change
        its ``status`` or ``priority`` to update it, or pass an empty list to
        clear. Carry the same ``id`` forward across calls to keep stable identity.

        Use this for multi-phase investigations, not trivial single-step actions,
        and prefer concrete next actions over vague goals. Keep at most one item
        ``in_progress``, and close out stale items before pivoting to unrelated
        work. The list is private to this agent, and every call returns the new
        list so the latest state is visible in the log.
        """
        session.todos = list(args.todos)
        n = len(session.todos)
        return (
            f"Todos updated ({n} item{'s' if n != 1 else ''})."
            if n
            else "Todos cleared."
        )

    async def todo_read() -> str:
        """Return the current todo list without modifying it."""
        todos = session.todos
        if not todos:
            return "Todos: (none)"
        done = sum(1 for t in todos if t.status == "completed")
        rows = []
        for t in todos:
            priority_tag = f" ({t.priority})" if t.priority != "medium" else ""
            rows.append(f"[{_TODO_GLYPHS[t.status]}] {t.content}{priority_tag}")
        return f"Todos ({done}/{len(todos)} done):\n" + "\n".join(rows)

    return [
        read_file,
        write_file,
        edit_file,
        multi_edit,
        glob_files,
        ls,
        grep_files,
        bash,
        todo_write,
        todo_read,
    ]


def _apply_edit(
    original: str,
    old_string: str,
    new_string: str,
    replace_all: bool,
    file_path: Path,
) -> tuple[str | None, str]:
    """Compute the edited text or a failure message.

    Returns ``(new_text, message)`` on success and ``(None, message)`` on
    failure; the caller decides whether to write.
    """
    count = original.count(old_string)
    if count == 0:
        return None, f"old_string not found in {file_path}"
    if replace_all:
        return (
            original.replace(old_string, new_string),
            f"Replaced {count} occurrence(s) in {file_path}",
        )
    if count > 1:
        return (
            None,
            f"old_string is not unique in {file_path} ({count} occurrences) —"
            f" provide more context or set replace_all=true",
        )
    return original.replace(old_string, new_string, 1), f"Edited {file_path}"
