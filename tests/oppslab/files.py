"""Ways to find a test dispute's records and to write its script."""

from typing import Any

from langchain_core.messages import AIMessage
from scripted import call, move

from oppslab.casefile import CaseFile
from oppslab.models import Dispute, DisputeAnswer
from oppslab.records import Record
from oppslab.rulebook import Choice
from oppslab.testdata import DisputeData
from oppslab.tools import DisputeRow


def practice(data: DisputeData, variant: str) -> Dispute:
    """The practice dispute of this kind. Never a locked one."""
    (found,) = [
        answer.dispute_id
        for answer in data.answers
        if (answer.variant, answer.split) == (variant, "practice")
    ]
    return next(dispute for dispute in data.disputes if dispute.id == found)


def answer_to(data: DisputeData, dispute: Dispute) -> DisputeAnswer:
    return next(a for a in data.answers if a.dispute_id == dispute.id)


def case_of(data: DisputeData, dispute: Dispute) -> CaseFile:
    row = DisputeRow.model_validate(dispute, from_attributes=True)
    mine = [r for r in data.records if r.customer_id in (dispute.customer_id, None)]
    return CaseFile(row, mine)


def on_file(data: DisputeData, dispute: Dispute, kind: str) -> list[Record]:
    """What the agent may cite of this kind, in the order it happened."""
    return [r for r in case_of(data, dispute).records.values() if r.kind == kind]


def words_behind(file: CaseFile, choice: str, evidence_ids: list[str]) -> str | None:
    """The cited message or note by the side that it speaks against."""
    side = {"FIGHT": "customer", "ACCEPT": "shop"}.get(choice)
    said = [ref for ref in evidence_ids if side and file.side_of(ref) == side]
    return said[-1] if said else None


def collect(*evidence_ids: str) -> AIMessage:
    return move(call("CollectProof", evidence_ids=list(evidence_ids)))


def recommend(
    choice: Choice, *evidence_ids: str, explained_by: str | None = None
) -> AIMessage:
    return move(
        call(
            "Recommend",
            choice=str(choice),
            why="Because of the records.",
            evidence_ids=list(evidence_ids),
            explained_by=explained_by,
        )
    )


def draft(*sentences: tuple[str, list[str]]) -> AIMessage:
    written: list[dict[str, Any]] = [
        {"text": text, "evidence_ids": ids} for text, ids in sentences
    ]
    return move(call("DraftReply", sentences=written))
