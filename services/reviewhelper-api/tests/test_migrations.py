import importlib.util
from pathlib import Path

from app.enums import CommentDisposition

VERSIONS_PATH = Path(__file__).parent.parent / "alembic" / "versions"


def load_migration(filename: str):
    spec = importlib.util.spec_from_file_location(
        filename.removesuffix(".py"), VERSIONS_PATH / filename
    )
    assert spec is not None and spec.loader is not None, f"`{filename}` should exist."
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    return migration


def test_disposition_migration_matches_the_enum():
    migration = load_migration("d7a3f9c1e5b2_add_generated_comment_disposition.py")

    assert migration.comment_disposition_enum.enums == [
        disposition.name for disposition in CommentDisposition
    ], "The migration should create a value for every `CommentDisposition`."
