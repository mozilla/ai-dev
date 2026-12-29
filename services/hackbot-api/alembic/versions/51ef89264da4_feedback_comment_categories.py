"""Let feedback comments carry categories, with or without text.

Revision ID: 51ef89264da4
Revises: bc7e40e85c18
Create Date: 2026-12-23 00:00:00.000000

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "51ef89264da4"
down_revision: Union[str, Sequence[str], None] = "bc7e40e85c18"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column(
        "run_feedback_comments",
        sa.Column(
            "categories",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default="[]",
            nullable=False,
        ),
    )
    op.alter_column("run_feedback_comments", "text", nullable=True)


def downgrade() -> None:
    """Downgrade schema."""
    # Without their categories, comments that have no text are empty.
    op.execute("DELETE FROM run_feedback_comments WHERE text IS NULL")
    op.alter_column("run_feedback_comments", "text", nullable=False)
    op.drop_column("run_feedback_comments", "categories")
