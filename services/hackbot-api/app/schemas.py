from datetime import datetime
from enum import Enum
from typing import Annotated, Any
from uuid import UUID

from pydantic import (
    BaseModel,
    ConfigDict,
    StringConstraints,
    model_validator,
)


class RunStatus(str, Enum):
    pending = "pending"
    running = "running"
    succeeded = "succeeded"
    failed = "failed"
    timed_out = "timed_out"


class Source(str, Enum):
    """Where a run was triggered from."""

    ui = "ui"
    bugzilla = "bugzilla"
    phabricator = "phabricator"
    github = "github"
    slack = "slack"
    bugbot = "bugbot"


class IdentityProvider(str, Enum):
    """The service an account's identity belongs to."""

    google = "google"
    bugzilla = "bugzilla"
    phabricator = "phabricator"
    github = "github"
    slack = "slack"


class Identity(BaseModel):
    """A person on an identity provider, as sent in the `Hackbot-Requester` header.

    `id` is their stable ID there. The others are what the provider reports
    about them, when the caller has it.
    """

    provider: IdentityProvider
    id: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
    nick: str | None = None
    name: str | None = None
    email: str | None = None


class FeedbackRating(str, Enum):
    helpful = "helpful"
    not_helpful = "not_helpful"


class FeedbackRequest(BaseModel):
    """A person's feedback on a run, or on one of its actions."""

    run_id: UUID
    action_id: int | None = None
    identity: Identity


class RatingRequest(FeedbackRequest):
    rating: FeedbackRating


class CommentRequest(FeedbackRequest):
    text: (
        Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)] | None
    ) = None
    categories: list[str] = []

    @model_validator(mode="after")
    def _require_text_or_categories(self) -> CommentRequest:
        if not self.text and not self.categories:
            raise ValueError("provide text or at least one category")
        return self


class ArtifactRef(BaseModel):
    name: str
    size: int
    content_type: str | None = None


class RunSummary(BaseModel):
    status: str
    error: str | None = None
    agent_version: str | None = None
    findings: dict[str, Any] = {}
    actions: list[dict[str, Any]] = []


class RunActionDoc(BaseModel):
    """A recorded action and its apply state, as shown/driven by the UI."""

    model_config = ConfigDict(from_attributes=True)

    idx: int
    type: str
    params: dict[str, Any]
    ref: str | None = None
    status: str
    result: dict[str, Any] | None = None
    error: str | None = None
    applied_at: datetime | None = None


class AgentDescriptor(BaseModel):
    name: str
    description: str
    input_schema: dict[str, Any]


class RunRef(BaseModel):
    """The API's answer to "start this run": which run is doing the work."""

    model_config = ConfigDict(from_attributes=True)

    run_id: UUID
    agent: str
    status: RunStatus


class RunDoc(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    run_id: UUID
    agent: str
    status: RunStatus
    inputs: dict[str, Any]
    requested_by: str | None = None
    requested_via: str | None = None
    source: Source | None = None
    dedupe_key: str | None = None
    created_at: datetime
    updated_at: datetime
    execution_name: str | None = None
    results_prefix: str
    summary: RunSummary | None = None
    artifacts: list[ArtifactRef] = []
    error: str | None = None


class BugRun(BaseModel):
    run_id: UUID
    agent: str
    status: RunStatus
    source: Source | None = None
    origin_note: str
    bug_id: int
    created_at: datetime
    updated_at: datetime


class BugRuns(BaseModel):
    runs: list[BugRun]
