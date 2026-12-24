"""Store the private data each run may have accessed.

Revision ID: b8e3d1f6a2c4
Revises: 51ef89264da4
Create Date: 2026-12-22 00:00:00.000000

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "b8e3d1f6a2c4"
down_revision: Union[str, Sequence[str], None] = "51ef89264da4"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    # Past runs read public bugs only, so their scopes start empty.
    op.add_column(
        "runs",
        sa.Column(
            "scope",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default="{}",
            nullable=False,
        ),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column("runs", "scope")
