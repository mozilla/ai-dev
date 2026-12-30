"""Tests for a run's scope."""

from types import SimpleNamespace

from app.bugzilla_proxy_token import Anchor, BugzillaScope, Grant
from app.run_scope import BugzillaRunScope, RunScope


def _bugzilla(groups=(), bug_ids=()):
    return RunScope(
        bugzilla=BugzillaRunScope(groups=frozenset(groups), bug_ids=frozenset(bug_ids))
    )


def _agent_scope(*anchors):
    grants = []

    for anchor in anchors:
        grant = Grant(
            tier="full",
            anchor=anchor,
            endpoints=("bug",),
        )
        grants.append(grant)

    return BugzillaScope(
        grants=tuple(grants),
        confidential=True,
    )


def test_an_agents_private_grants_give_their_groups_and_bugs():
    scope = _agent_scope(
        Anchor(product=("Core",), groups=("core-security",)),
        Anchor(static_bugs=(3, "$bug_id"), groups=("a-group",)),
        Anchor(product=("Firefox",)),
    )

    assert RunScope.for_agent(scope, SimpleNamespace(bug_id=7)) == _bugzilla(
        groups={"core-security", "a-group"}, bug_ids={3, 7}
    )


def test_related_bugs_count_as_their_groups():
    # Naming the run's bug would read as access to that bug alone.
    scope = _agent_scope(Anchor(related_to=("$bug_id",), groups=("a-group",)))

    assert RunScope.for_agent(scope, SimpleNamespace(bug_id=7)) == _bugzilla(
        groups={"a-group"}
    )


def test_a_run_without_a_bug_leaves_out_the_runs_bug():
    scope = _agent_scope(Anchor(static_bugs=("$bug_id",), groups=("a-group",)))

    assert RunScope.for_agent(scope, SimpleNamespace()) == _bugzilla(groups={"a-group"})
