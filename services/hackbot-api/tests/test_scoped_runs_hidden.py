"""Tests that a run with a scope is hidden from every run route.

A scoped run may have read private data, so for now nobody may see it. Each
route answers 404, as for a run that doesn't exist.
"""

import uuid
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from app import gcs
from app.routers import runs as runs_router
from fastapi import HTTPException

_SCOPES = {
    "groups": {"bugzilla": {"groups": ["core-security"], "bug_ids": []}},
    "bug_ids": {"bugzilla": {"groups": [], "bug_ids": [1846789]}},
    "unknown_source": {"slack": {"channels": ["C0PRIVATE"]}},
    "empty_parts": {"bugzilla": {"groups": [], "bug_ids": []}},
}


class _FakeDB:
    def __init__(self, run):
        self.run = run

    async def get(self, model, run_id):
        return self.run


def _fake_run(scope=None):
    return SimpleNamespace(
        run_id=uuid.uuid4(),
        agent="bug-fix",
        status="succeeded",
        inputs={"bug_id": 1846789},
        requested_by=None,
        dedupe_key=None,
        execution_name=None,
        results_prefix="results/abc/",
        summary=None,
        artifacts=[{"name": "report.md", "size": 10}],
        error=None,
        created_at=datetime(2026, 12, 22, tzinfo=UTC),
        updated_at=datetime(2026, 12, 22, tzinfo=UTC),
        scope=scope or {},
    )


@pytest.fixture
def stubbed_calls(monkeypatch):
    """Stub artifact downloads and action handlers, recording each call."""
    calls = []

    async def fake_url(run_id, path):
        calls.append(("artifact", path))
        return f"https://get.example/{run_id}/{path}"

    async def fake_apply(db, run, hackbot_client):
        calls.append(("apply", run.run_id))

    async def fake_list(db, run_id):
        calls.append(("list", run_id))
        return []

    monkeypatch.setattr(gcs, "generate_artifact_download_url", fake_url)
    monkeypatch.setattr(runs_router, "apply_all_pending", fake_apply)
    monkeypatch.setattr(runs_router, "_list_actions", fake_list)
    return calls


async def _expect_404(call):
    with pytest.raises(HTTPException) as exc:
        await call
    assert exc.value.status_code == 404
    assert exc.value.detail == "Run not found"


@pytest.mark.parametrize("scope", _SCOPES.values(), ids=_SCOPES.keys())
async def test_a_scoped_run_is_not_found(scope, stubbed_calls):
    db = _FakeDB(_fake_run(scope))
    run_id = db.run.run_id

    await _expect_404(runs_router.get_run(run_id, db))
    await _expect_404(runs_router.get_artifact_download_url(run_id, "report.md", db))
    await _expect_404(runs_router.list_run_actions(run_id, db))
    await _expect_404(runs_router.apply_run_actions(run_id, db, object()))

    assert stubbed_calls == []


async def test_a_run_without_a_scope_is_shown(stubbed_calls):
    db = _FakeDB(_fake_run())
    run_id = db.run.run_id

    assert (await runs_router.get_run(run_id, db)).run_id == run_id
    url = await runs_router.get_artifact_download_url(run_id, "report.md", db)
    assert url == {"url": f"https://get.example/{run_id}/report.md"}
    assert await runs_router.list_run_actions(run_id, db) == []
    await runs_router.apply_run_actions(run_id, db, object())

    assert ("apply", run_id) in stubbed_calls
