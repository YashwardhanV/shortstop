"""Saves reviews, plays them back, and runs them from the command line."""

import argparse
from collections.abc import Sequence
from dataclasses import replace
from uuid import UUID, uuid4

from anthropic.types import MessageParam
from pydantic import BaseModel
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from oppslab.casefile import open_records, read_case
from oppslab.claude import ClaudeModel
from oppslab.config import Settings
from oppslab.models import DisputeAnswer, ReviewRecord, ReviewReply
from oppslab.reviewer import ModelBusyError, Price, Reply, Review, review


class LockedCaseError(Exception):
    pass


def refuse_locked(owner: Session, dispute_id: str) -> None:
    """Locked cases may only be scored all together, once per release."""
    answer = owner.get(DisputeAnswer, dispute_id)
    if answer is not None and answer.split == "locked":
        raise LockedCaseError(f"{dispute_id} is locked for final scoring")


def save(session: Session, result: Review) -> UUID:
    """Save a review with every reply. The caller commits."""
    review_id = uuid4()
    session.add(
        ReviewRecord(
            id=review_id,
            dispute_id=result.dispute_id,
            as_of=result.as_of,
            model=result.model,
            prompt_version=result.prompt_version,
            rulebook_version=result.rulebook_version,
            rule_id=result.rule_id,
            stop_reason=result.stop_reason,
            detail=result.detail,
            recommendation=result.recommendation,
            evidence_ids=list(result.evidence_ids),
            missing_proof=list(result.missing_proof),
            explanation=result.explanation,
            draft=result.draft.model_dump(mode="json") if result.draft else None,
            draft_problem=result.draft_problem,
            corrections=result.corrections,
            input_tokens=result.input_tokens,
            output_tokens=result.output_tokens,
            cost_microusd=result.cost_microusd,
            duration_ms=result.duration_ms,
        )
    )
    session.flush()
    session.add_all(
        ReviewReply(
            review_id=review_id,
            position=position,
            text=reply.text,
            stop_reason=reply.stop_reason,
            input_tokens=reply.input_tokens,
            output_tokens=reply.output_tokens,
        )
        for position, reply in enumerate(result.replies, start=1)
    )
    session.flush()
    return review_id


def replay(session: Session, review_id: UUID) -> Review:
    """Run a saved review again from its replies, without a model.

    Today's checks are applied to the old replies, so this also shows whether a change
    to the checks would have changed the answer.
    """
    record = session.get_one(ReviewRecord, review_id)
    replies = session.scalars(
        select(ReviewReply)
        .where(ReviewReply.review_id == review_id)
        .order_by(ReviewReply.position)
    ).all()
    result = review(
        read_case(session, record.dispute_id),
        record.as_of,
        SavedModel(record.model, replies),
        clock=lambda: 0,
    )
    # Where the saved replies ran out, time, money or the service did too.
    if result.stop_reason == "model_error":
        result = replace(result, stop_reason=record.stop_reason, detail=record.detail)
    if (result.draft_problem or "").startswith("model_error"):
        result = replace(result, draft_problem=record.draft_problem)
    return replace(
        result, cost_microusd=record.cost_microusd, duration_ms=record.duration_ms
    )


class SavedModel:
    price = Price("0", "0")  # The original cost is already saved.

    def __init__(self, name: str, replies: Sequence[ReviewReply]) -> None:
        self.name = name
        self.replies = iter(replies)

    def ask(
        self,
        system: str,
        messages: Sequence[MessageParam],
        answer: type[BaseModel],
        seconds: float,
    ) -> Reply:
        saved = next(self.replies, None)
        if saved is None:
            raise ModelBusyError("there are no more saved replies")
        return Reply(
            saved.text,
            saved.text,
            saved.stop_reason,
            saved.input_tokens,
            saved.output_tokens,
        )


# --- Command line -------------------------------------------------------------------


def describe(result: Review, right: str | None) -> str:
    said = result.recommendation or f"no answer ({result.stop_reason})"
    if right is None:
        verdict = "no answer key"
    else:
        verdict = "RIGHT" if result.recommendation == right else f"WRONG, it is {right}"
    lines = [f"{verdict}: {result.dispute_id} -> {said}"]
    lines += [f"    {text}" for text in (result.explanation, result.detail) if text]
    if result.draft:
        lines.append("    Draft reply:")
        lines += [
            f"      {sentence.text} [{', '.join(sentence.evidence_ids)}]"
            for sentence in result.draft.sentences
        ]
    if result.draft_problem:
        lines.append(f"    No usable draft: {result.draft_problem}")
    lines.append(
        f"    {len(result.replies)} replies, {result.duration_ms / 1000:.1f} s, "
        f"${result.cost_microusd / 1_000_000:.4f}"
    )
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description="Review payment disputes.")
    parser.add_argument("dispute_ids", nargs="*")
    parser.add_argument(
        "--practice", type=int, default=0, help="review this many practice cases"
    )
    options = parser.parse_args()
    settings = Settings()
    if settings.anthropic_api_key is None:
        parser.error("set ANTHROPIC_API_KEY first")
    engine = create_engine(settings.database_url)
    with (
        ClaudeModel(settings) as model,
        open_records(settings) as records,
        Session(engine) as owner,
    ):
        for dispute_id in options.dispute_ids:
            refuse_locked(owner, dispute_id)
        chosen = (
            options.dispute_ids
            or owner.scalars(
                select(DisputeAnswer.dispute_id)
                .where(DisputeAnswer.split == "practice")
                .order_by(DisputeAnswer.dispute_id)
                .limit(options.practice)
            ).all()
        )
        if not chosen:
            parser.error("give a dispute ID, or --practice 5 after `make data`")
        for dispute_id in chosen:
            file = read_case(records, dispute_id)
            # As if each dispute were answered the moment it was raised.
            result = review(file, file.dispute.created_at, model)
            save(owner, result)
            owner.commit()
            answer = owner.get(DisputeAnswer, dispute_id)
            print(
                describe(result, answer.recommendation if answer else None), flush=True
            )
