"""Track what private data a run may have accessed.

A run's scope is saved when it starts, since its output may contain private
data. It's split by source, such as Bugzilla (the only one so far), and is
stored as JSON in `runs.scope`. A public run's scope is `{}`.
"""

from dataclasses import dataclass, field

from app.database.models import Run


@dataclass(frozen=True)
class BugzillaScope:
    """The private Bugzilla data a run may read, on top of public bugs."""

    # Private groups whose bugs the run may read.
    groups: frozenset[str] = frozenset()
    # Private bugs the run may read although their groups are not all above.
    bug_ids: frozenset[int] = frozenset()

    @property
    def is_empty(self) -> bool:
        """Whether the run may read public bugs only."""
        return not self.groups and not self.bug_ids

    @classmethod
    def from_json(cls, data: dict) -> BugzillaScope:
        """Return the scope saved as ``data`` by ``to_json``."""
        return cls(
            groups=frozenset(data.get("groups", ())),
            bug_ids=frozenset(data.get("bug_ids", ())),
        )

    def to_json(self) -> dict:
        """Return this scope as JSON."""
        return {"groups": sorted(self.groups), "bug_ids": sorted(self.bug_ids)}

    def union(self, other: BugzillaScope) -> BugzillaScope:
        """Return a scope covering everything this one and ``other`` cover."""
        return BugzillaScope(
            groups=self.groups | other.groups, bug_ids=self.bug_ids | other.bug_ids
        )


@dataclass(frozen=True)
class RunScope:
    """The private data a run may read, split by source."""

    bugzilla: BugzillaScope = field(default_factory=BugzillaScope)

    @classmethod
    def from_run(cls, run: Run) -> RunScope:
        """Return the scope saved with ``run`` when it started."""
        return cls(bugzilla=BugzillaScope.from_json(run.scope.get("bugzilla", {})))

    def to_json(self) -> dict:
        """Return this scope as saved in ``runs.scope``, leaving out empty parts."""
        data = {}
        if not self.bugzilla.is_empty:
            data["bugzilla"] = self.bugzilla.to_json()
        return data

    def union(self, other: RunScope) -> RunScope:
        """Return a scope covering everything this one and ``other`` cover."""
        return RunScope(bugzilla=self.bugzilla.union(other.bugzilla))
