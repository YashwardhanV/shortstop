"""Ways to write a dispute's script in a test."""

from typing import Any

from langchain_core.messages import AIMessage
from scripted import call, move

from oppslab.models import Dispute, ProofRecord
from oppslab.testdata import Choice, DisputeData


def practice(data: DisputeData, variant: str, n: int = 0) -> Dispute:
    ids = [
        answer.dispute_id
        for answer in data.answers
        if (answer.variant, answer.split) == (variant, "practice")
    ]
    return next(dispute for dispute in data.disputes if dispute.id == ids[n])


def on_file(data: DisputeData, dispute: Dispute, kind: str) -> list[ProofRecord]:
    return [
        record
        for record in data.records
        if record.customer_id == dispute.customer_id and record.kind == kind
    ]


def collect(*evidence_ids: str) -> AIMessage:
    return move(call("CollectProof", evidence_ids=list(evidence_ids)))


def recommend(choice: Choice, *evidence_ids: str) -> AIMessage:
    return move(
        call(
            "Recommend",
            choice=str(choice),
            why="Because of the records.",
            evidence_ids=list(evidence_ids),
        )
    )


def draft(*sentences: tuple[str, list[str]]) -> AIMessage:
    written: list[dict[str, Any]] = [
        {"text": text, "evidence_ids": ids} for text, ids in sentences
    ]
    return move(call("DraftReply", sentences=written))
