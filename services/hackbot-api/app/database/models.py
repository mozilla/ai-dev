from datetime import datetime
from uuid import UUID

from sqlalchemy import (
    DateTime,
    Enum,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.ext.asyncio import AsyncAttrs
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column
from sqlalchemy.sql import func

from app.schemas import FeedbackRating, IdentityProvider, Source


class Base(AsyncAttrs, DeclarativeBase):
    pass


class Run(Base):
    __tablename__ = "runs"
    __table_args__ = (Index("uq_runs_dedupe_key", "dedupe_key", "agent", unique=True),)

    run_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True)
    agent: Mapped[str] = mapped_column(String, nullable=False, index=True)
    status: Mapped[str] = mapped_column(String, nullable=False, index=True)
    inputs: Mapped[dict] = mapped_column(JSONB, nullable=False)
    bug_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    requested_by: Mapped[str | None] = mapped_column(String, nullable=True, index=True)
    requested_via: Mapped[str | None] = mapped_column(String, nullable=True)
    source: Mapped[Source | None] = mapped_column(
        Enum(Source, name="source"), nullable=True
    )
    account_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("accounts.id"), nullable=True
    )
    dedupe_key: Mapped[str | None] = mapped_column(String, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        index=True,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
    )
    execution_name: Mapped[str | None] = mapped_column(String, nullable=True)
    results_prefix: Mapped[str] = mapped_column(String, nullable=False)
    summary: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    artifacts: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    finalized_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class RunAction(Base):
    """A single agent-recorded action from a run's summary.json, and its apply state.

    One row per entry in `summary.json["actions"]`, upserted by the action-applier
    the first time it sees a run so replays (Pub/Sub at-least-once delivery) can
    skip actions already `applied` and only retry `pending`/`failed` ones.
    """

    __tablename__ = "run_actions"
    __table_args__ = (
        UniqueConstraint("run_id", "idx", name="uq_run_actions_run_idx"),
        UniqueConstraint("run_id", "id", name="uq_run_actions_run_id_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("runs.run_id"), nullable=False, index=True
    )
    idx: Mapped[int] = mapped_column(Integer, nullable=False)
    type: Mapped[str] = mapped_column(String, nullable=False)
    params: Mapped[dict] = mapped_column(JSONB, nullable=False)
    ref: Mapped[str | None] = mapped_column(String, nullable=True)
    status: Mapped[str] = mapped_column(String, nullable=False, default="pending")
    result: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    applied_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
    )


class RunAttachment(Base):
    """A file a run was started with, stored in the inputs bucket."""

    __tablename__ = "run_attachments"
    __table_args__ = (
        UniqueConstraint("run_id", "name", name="uq_run_attachments_run_id_name"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("runs.run_id"), nullable=False
    )
    name: Mapped[str] = mapped_column(String, nullable=False)
    bucket: Mapped[str] = mapped_column(String, nullable=False)
    key: Mapped[str] = mapped_column(String, nullable=False)
    content_type: Mapped[str] = mapped_column(String, nullable=False)
    size: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class Account(Base):
    """A person's identity on one identity provider.

    One row per person per provider, keyed on the provider's stable ID rather
    than the username, which a person can change.
    """

    __tablename__ = "accounts"
    __table_args__ = (
        UniqueConstraint(
            "identity_provider",
            "external_id",
            name="uq_accounts_identity_provider_external_id",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    identity_provider: Mapped[IdentityProvider] = mapped_column(
        Enum(IdentityProvider, name="identity_provider"), nullable=False
    )
    external_id: Mapped[str] = mapped_column(String, nullable=False)
    nickname: Mapped[str | None] = mapped_column(String, nullable=True)
    real_name: Mapped[str | None] = mapped_column(String, nullable=True)
    email: Mapped[str | None] = mapped_column(String, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
    )


class RunFeedbackRating(Base):
    """A person's rating of a run, or of one of its actions.

    One per person per source: a new rating replaces the old one.
    """

    __tablename__ = "run_feedback_ratings"
    __table_args__ = (
        UniqueConstraint(
            "run_id",
            "action_id",
            "source",
            "account_id",
            name="uq_run_feedback_ratings_run_id_action_id_source_account_id",
            postgresql_nulls_not_distinct=True,
        ),
        ForeignKeyConstraint(
            ["run_id", "action_id"], ["run_actions.run_id", "run_actions.id"]
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("runs.run_id"), nullable=False
    )
    action_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    source: Mapped[Source] = mapped_column(Enum(Source, name="source"), nullable=False)
    account_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("accounts.id"), nullable=False
    )
    rating: Mapped[FeedbackRating] = mapped_column(
        Enum(FeedbackRating, name="feedback_rating"), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
    )


class RunFeedbackComment(Base):
    """A person's text and/or categories on a run, or on one of its actions."""

    __tablename__ = "run_feedback_comments"
    __table_args__ = (
        ForeignKeyConstraint(
            ["run_id", "action_id"], ["run_actions.run_id", "run_actions.id"]
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("runs.run_id"), nullable=False
    )
    action_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    source: Mapped[Source] = mapped_column(Enum(Source, name="source"), nullable=False)
    account_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("accounts.id"), nullable=False
    )
    text: Mapped[str | None] = mapped_column(Text, nullable=True)
    categories: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, server_default="[]"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
