"""Track what private data a run may have accessed.

A run's scope is saved when it starts, since its output may contain private
data. It comes from the private grants of its agent's `bugzilla_scope`. It's
split by source, such as Bugzilla (the only one so far), and is stored as JSON
in `runs.scope`. A public run's scope is `{}`.
"""

from dataclasses import dataclass, field
from typing import Any

from app.bugzilla_proxy_token import BUG_ID_PLACEHOLDER, BugzillaScope
from app.database.models import Run


@dataclass(frozen=True)
class BugzillaRunScope:
    """The private Bugzilla data a run may read, on top of public bugs."""

    # Private groups whose bugs the run may read.
    groups: frozenset[str] = frozenset()
    # Private bugs the run may read, as named by its agent's grants.
    bug_ids: frozenset[int] = frozenset()

    @property
    def is_empty(self) -> bool:
        """Whether the run may read public bugs only."""
        return not self.groups and not self.bug_ids

    @classmethod
    def from_json(cls, data: dict) -> BugzillaRunScope:
        """Return the scope saved as ``data`` by ``to_json``."""
        return cls(
            groups=frozenset(data.get("groups", ())),
            bug_ids=frozenset(data.get("bug_ids", ())),
        )

    def to_json(self) -> dict:
        """Return this scope as JSON."""
        return {"groups": sorted(self.groups), "bug_ids": sorted(self.bug_ids)}

    def union(self, other: BugzillaRunScope) -> BugzillaRunScope:
        """Return a scope covering everything this one and ``other`` cover."""
        return BugzillaRunScope(
            groups=self.groups | other.groups, bug_ids=self.bug_ids | other.bug_ids
        )


@dataclass(frozen=True)
class RunScope:
    """The private data a run may read, split by source."""

    bugzilla: BugzillaRunScope = field(default_factory=BugzillaRunScope)

    @classmethod
    def for_agent(
        cls, agent_scope: BugzillaScope | None, inputs: dict[str, Any]
    ) -> RunScope:
        """Return the scope a run gets from its agent's private Bugzilla grants."""
        if agent_scope is None:
            return cls()
        bug_id = inputs.get("bug_id")
        groups = set()
        bug_ids = set()
        for grant in agent_scope.grants:
            if not grant.is_private:
                continue
            groups.update(grant.anchor.groups)
            # `related_to` reaches bugs only the proxy finds out, so like a
            # product it adds its groups and no bug.
            for bug in grant.anchor.static_bugs:
                if bug == BUG_ID_PLACEHOLDER:
                    bug = bug_id
                if bug is not None:
                    bug_ids.add(bug)
        return cls(
            bugzilla=BugzillaRunScope(
                groups=frozenset(groups), bug_ids=frozenset(bug_ids)
            )
        )

    @classmethod
    def from_run(cls, run: Run) -> RunScope:
        """Return the scope saved with ``run`` when it started."""
        return cls(bugzilla=BugzillaRunScope.from_json(run.scope.get("bugzilla", {})))

    def to_json(self) -> dict:
        """Return this scope as saved in ``runs.scope``, leaving out empty parts."""
        data = {}
        if not self.bugzilla.is_empty:
            data["bugzilla"] = self.bugzilla.to_json()
        return data

    def union(self, other: RunScope) -> RunScope:
        """Return a scope covering everything this one and ``other`` cover."""
        return RunScope(bugzilla=self.bugzilla.union(other.bugzilla))
