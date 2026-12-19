"""Store the ratings and comments people give on runs.

Revision ID: bc7e40e85c18
Revises: 6e5c602b58bc
Create Date: 2026-12-08 00:00:00.000000

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "bc7e40e85c18"
down_revision: Union[str, Sequence[str], None] = "6e5c602b58bc"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# Already created for runs.source.
source = postgresql.ENUM(name="source", create_type=False)
feedback_rating = sa.Enum("helpful", "not_helpful", name="feedback_rating")


def upgrade() -> None:
    """Upgrade schema."""
    op.create_unique_constraint(
        "uq_run_actions_run_id_id", "run_actions", ["run_id", "id"]
    )
    op.create_table(
        "run_feedback_ratings",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("run_id", sa.UUID(), nullable=False),
        sa.Column("action_id", sa.Integer(), nullable=True),
        sa.Column("source", source, nullable=False),
        sa.Column("account_id", sa.Integer(), nullable=False),
        sa.Column("rating", feedback_rating, nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["run_id"], ["runs.run_id"]),
        sa.ForeignKeyConstraint(
            ["run_id", "action_id"], ["run_actions.run_id", "run_actions.id"]
        ),
        sa.ForeignKeyConstraint(["account_id"], ["accounts.id"]),
        sa.UniqueConstraint(
            "run_id",
            "action_id",
            "source",
            "account_id",
            name="uq_run_feedback_ratings_run_id_action_id_source_account_id",
            postgresql_nulls_not_distinct=True,
        ),
    )
    op.create_table(
        "run_feedback_comments",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("run_id", sa.UUID(), nullable=False),
        sa.Column("action_id", sa.Integer(), nullable=True),
        sa.Column("source", source, nullable=False),
        sa.Column("account_id", sa.Integer(), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["run_id"], ["runs.run_id"]),
        sa.ForeignKeyConstraint(
            ["run_id", "action_id"], ["run_actions.run_id", "run_actions.id"]
        ),
        sa.ForeignKeyConstraint(["account_id"], ["accounts.id"]),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_table("run_feedback_comments")
    op.drop_table("run_feedback_ratings")
    feedback_rating.drop(op.get_bind())
    op.drop_constraint("uq_run_actions_run_id_id", "run_actions", type_="unique")
