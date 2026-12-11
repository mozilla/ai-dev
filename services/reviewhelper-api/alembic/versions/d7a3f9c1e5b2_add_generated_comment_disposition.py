"""Add disposition and duplicate_of_id to generated comments.

Revision ID: d7a3f9c1e5b2
Revises: c4d8e2f1a7b3
Create Date: 2026-12-07 12:00:00.000000

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "d7a3f9c1e5b2"
down_revision: Union[str, Sequence[str], None] = "c4d8e2f1a7b3"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

comment_disposition_enum = sa.Enum(
    "POSTED",
    "DROPPED_DUPLICATE",
    name="comment_disposition_enum",
)


def upgrade() -> None:
    """Upgrade schema."""
    comment_disposition_enum.create(op.get_bind(), checkfirst=True)

    # Every existing comment was posted.
    op.add_column(
        "generated_comments",
        sa.Column(
            "disposition",
            comment_disposition_enum,
            nullable=False,
            server_default="POSTED",
        ),
    )
    op.add_column(
        "generated_comments",
        sa.Column("duplicate_of_id", sa.BigInteger(), nullable=True),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column("generated_comments", "duplicate_of_id")
    op.drop_column("generated_comments", "disposition")

    comment_disposition_enum.drop(op.get_bind(), checkfirst=True)
