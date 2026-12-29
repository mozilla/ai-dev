from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory


def test_single_alembic_head():
    config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    heads = ScriptDirectory.from_config(config).get_heads()

    assert len(heads) == 1, (
        f"Expected exactly one Alembic head, found {heads}. "
        "Check the down_revision of your migration against the base branch."
    )
