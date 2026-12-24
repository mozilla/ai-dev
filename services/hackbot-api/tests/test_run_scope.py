"""Tests for a run's scope."""

from app.database.models import Run
from app.run_scope import BugzillaScope, RunScope


def _bugzilla(groups=(), bug_ids=()):
    return RunScope(
        bugzilla=BugzillaScope(groups=frozenset(groups), bug_ids=frozenset(bug_ids))
    )


def test_a_public_scope_is_saved_as_empty_json():
    assert RunScope().to_json() == {}
    assert _bugzilla(groups={"core-security"}).to_json() != {}
    assert _bugzilla(bug_ids={1}).to_json() != {}


def test_a_union_covers_both_scopes():
    parent = _bugzilla(groups={"core-security"}, bug_ids={1})
    child = _bugzilla(groups={"mozilla-employee-confidential"}, bug_ids={2})

    assert parent.union(child) == _bugzilla(
        groups={"core-security", "mozilla-employee-confidential"}, bug_ids={1, 2}
    )


def test_a_union_with_a_public_scope_changes_nothing():
    scope = _bugzilla(groups={"core-security"}, bug_ids={1})

    assert scope.union(RunScope()) == scope
    assert RunScope().union(scope) == scope
    assert RunScope().union(RunScope()) == RunScope()


def test_a_scope_is_saved_with_sorted_lists():
    scope = _bugzilla(groups={"core-security", "a-group"}, bug_ids={7, 3})

    assert scope.to_json() == {
        "bugzilla": {"groups": ["a-group", "core-security"], "bug_ids": [3, 7]}
    }


def test_a_runs_saved_scope_is_read_back():
    scope = _bugzilla(groups={"core-security"}, bug_ids={1, 2})
    run = Run(scope=scope.to_json())

    assert RunScope.from_run(run) == scope


def test_a_run_saved_without_a_scope_has_an_empty_scope():
    assert RunScope.from_run(Run(scope={})) == RunScope()
