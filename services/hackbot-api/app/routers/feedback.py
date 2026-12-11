from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql import func

from app.accounts import find_or_create_account
from app.auth import require_api_key
from app.database.connection import get_db
from app.database.models import Run, RunAction, RunFeedbackComment, RunFeedbackRating
from app.schemas import FeedbackRequest, Identity, Source

router = APIRouter(dependencies=[Depends(require_api_key)])


@router.post("/feedback/{source}", status_code=status.HTTP_204_NO_CONTENT)
async def submit_feedback(
    source: Source,
    feedback: FeedbackRequest,
    db: Annotated[AsyncSession, Depends(get_db)],
) -> None:
    """Store a person's rating and/or comment on a run, or on one of its actions.

    A new rating from the same person replaces their old one.
    """
    if await db.get(Run, feedback.run_id) is None:
        raise HTTPException(status_code=422, detail=f"Unknown run {feedback.run_id}")
    if feedback.action_id is not None:
        action = await db.get(RunAction, feedback.action_id)
        if action is None or action.run_id != feedback.run_id:
            raise HTTPException(
                status_code=422,
                detail=f"Unknown action {feedback.action_id} on run {feedback.run_id}",
            )

    account_id = await find_or_create_account(
        db,
        Identity(
            provider=feedback.identity_provider,
            id=feedback.user_id,
            nick=feedback.username,
        ),
    )

    if feedback.rating:
        await db.execute(
            pg_insert(RunFeedbackRating)
            .values(
                run_id=feedback.run_id,
                action_id=feedback.action_id,
                source=source,
                account_id=account_id,
                rating=feedback.rating,
            )
            .on_conflict_do_update(
                index_elements=["run_id", "action_id", "source", "account_id"],
                set_={"rating": feedback.rating, "updated_at": func.now()},
            )
        )
    if feedback.text:
        db.add(
            RunFeedbackComment(
                run_id=feedback.run_id,
                action_id=feedback.action_id,
                source=source,
                account_id=account_id,
                text=feedback.text,
            )
        )
    await db.commit()
