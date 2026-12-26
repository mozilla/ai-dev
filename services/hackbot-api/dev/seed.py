"""Load the sample runs in ``sample_runs/`` into the local database.

Each directory there is one run: ``run.json`` describes it, and the files under
``artifacts/``, if any, are its artifacts.

Run by compose.yml on every start, and safe to repeat: runs already in the
database are left alone. To start over, run ``docker compose down -v``.
"""

import asyncio
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from uuid import UUID

from app import gcs
from app.agents import AGENT_REGISTRY
from app.database import connection
from app.database.models import Run, RunAction

SAMPLE_RUNS = Path(__file__).parent / "sample_runs"


def load_samples() -> list[tuple[dict[str, Any], dict[str, Path]]]:
    """Every sample run, with its artifacts' files by artifact name."""
    samples = []
    for run_file in sorted(SAMPLE_RUNS.glob("*/run.json")):
        root = run_file.parent / "artifacts"
        artifacts = {
            path.relative_to(root).as_posix(): path
            for path in sorted(root.rglob("*"))
            if path.is_file()
        }
        samples.append((json.loads(run_file.read_text()), artifacts))
    return samples


def build_run(sample: dict[str, Any], artifacts: dict[str, Path]) -> Run:
    schema = AGENT_REGISTRY[sample["agent"]].input_schema
    inputs = schema.model_validate(sample["inputs"]).model_dump(mode="json")
    created_at = datetime.now(timezone.utc) - timedelta(minutes=sample["minutes_ago"])

    summary = None
    if "findings" in sample:
        summary = {
            "status": "ok",
            "findings": sample["findings"],
            # Applying a run's actions starts from this list.
            "actions": [
                {"type": action["type"], "params": action["params"]}
                for action in sample.get("actions", [])
            ],
        }

    return Run(
        run_id=UUID(sample["run_id"]),
        agent=sample["agent"],
        status=sample["status"],
        inputs=inputs,
        bug_id=inputs.get("bug_id"),
        requested_by=sample.get("requested_by"),
        created_at=created_at,
        updated_at=created_at + timedelta(minutes=4),
        results_prefix=gcs.run_prefix(sample["run_id"]),
        summary=summary,
        artifacts=[
            {"name": name, "size": path.stat().st_size}
            for name, path in artifacts.items()
        ],
        error=sample.get("error"),
    )


async def seed() -> None:
    samples = load_samples()
    await connection.init_db()
    assert connection.async_session_maker is not None
    added = 0
    try:
        async with connection.async_session_maker() as db:
            for sample, artifacts in samples:
                run = build_run(sample, artifacts)
                if await db.get(Run, run.run_id) is not None:
                    continue
                db.add(run)
                # The actions below refer to the run, so it has to go in first.
                await db.flush()
                db.add_all(
                    RunAction(run_id=run.run_id, idx=idx, **action)
                    for idx, action in enumerate(sample.get("actions", []))
                )
                added += 1
            await db.commit()
    finally:
        await connection.close_db()
    print(f"Added {added} of {len(samples)} sample runs")


if __name__ == "__main__":
    asyncio.run(seed())
