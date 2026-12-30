"""Reads the hidden answer key. Only the owner's login can, never the agent's."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from shortstop.causes import Cause
from shortstop.models import AnswerComponent, AnswerKey


class LockedCaseError(Exception):
    pass


def refuse_locked(session: Session, case_id: str) -> None:
    split = session.scalar(select(AnswerKey.split).where(AnswerKey.case_id == case_id))
    if split == "locked":
        raise LockedCaseError(
            f"{case_id} is locked for final scoring, so it can't be used for practice"
        )


def right_causes(session: Session, case_id: str) -> set[Cause] | None:
    """The answer key's causes, or None for a real case that has no answer key."""
    if session.get(AnswerKey, case_id) is None:
        return None
    causes = session.scalars(
        select(AnswerComponent.cause).where(AnswerComponent.case_id == case_id)
    )
    return {Cause(cause) for cause in causes} or {Cause.UNKNOWN}
