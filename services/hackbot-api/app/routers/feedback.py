from typing import Annotated

from fastapi import APIRouter, Depends, status
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql import func

from app.accounts import find_or_create_account
from app.auth import require_api_key
from app.database.connection import get_db
from app.database.models import RunFeedbackComment, RunFeedbackRating
from app.schemas import CommentRequest, RatingRequest, Source

router = APIRouter(dependencies=[Depends(require_api_key)])


@router.post("/feedback/{source}/rating", status_code=status.HTTP_204_NO_CONTENT)
async def submit_rating(
    source: Source,
    rating: RatingRequest,
    db: Annotated[AsyncSession, Depends(get_db)],
) -> None:
    """Store a person's rating of a run, or of one of its actions.

    A new rating from the same person replaces their old one.
    """
    account_id = await find_or_create_account(db, rating.identity)
    stmt = (
        pg_insert(RunFeedbackRating)
        .values(
            run_id=rating.run_id,
            action_id=rating.action_id,
            source=source,
            account_id=account_id,
            rating=rating.rating,
        )
        .on_conflict_do_update(
            index_elements=["run_id", "action_id", "source", "account_id"],
            set_={"rating": rating.rating, "updated_at": func.now()},
        )
    )
    await db.execute(stmt)
    await db.commit()


@router.post("/feedback/{source}/comment", status_code=status.HTTP_204_NO_CONTENT)
async def submit_comment(
    source: Source,
    comment: CommentRequest,
    db: Annotated[AsyncSession, Depends(get_db)],
) -> None:
    """Store a person's text and/or categories on a run, or on one of its actions."""
    account_id = await find_or_create_account(db, comment.identity)
    feedback_comment = RunFeedbackComment(
        run_id=comment.run_id,
        action_id=comment.action_id,
        source=source,
        account_id=account_id,
        text=comment.text,
        categories=comment.categories,
    )
    db.add(feedback_comment)
    await db.commit()
