"""Puts payments and disputes in one list, sorted by what a person has to do."""

from collections import Counter
from collections.abc import Mapping, Sequence
from enum import StrEnum
from typing import NamedTuple

from shortstop.app.views import (
    ACTIONS,
    DISPUTE_STATUSES,
    STATUSES,
    ApprovalView,
    CaseView,
    DisputeView,
    cause_names,
    complaint_name,
)
from shortstop.causes import Action, Cause

ARRIVED = "ARRIVED"


class Group(StrEnum):
    APPROVE = "Approve"
    LOOK = "Look into"
    DONE = "Done"
    NEW = "Not looked at yet"


class Piece(NamedTuple):
    kind: str
    paise: int


class Item(NamedTuple):
    id: str
    group: Group
    title: str
    todo: str
    amount_paise: int
    pieces: list[Piece]
    # Whether what waits here can't be undone.
    final: bool
    dispute: bool


# Nobody has to do anything about a fix in one of these.
SETTLED = {"allowed", "approved", "rejected", "sending", "done"}


def split(case: CaseView) -> list[Piece]:
    """A payment as what arrived and a piece for each cause. The pieces add up.

    What nobody has explained is a piece as well. If the causes can't be drawn
    honestly there is no bar.
    """
    causes = [(part.cause, part.amount_paise) for part in case.parts]
    rest = case.difference_paise - sum(amount for _, amount in causes)
    arrived = case.gateway_paise or 0
    pieces = []
    for cause, amount in [*causes, (str(Cause.UNKNOWN), rest)]:
        if amount < 0:
            # The books had this payment after all, under another ID.
            if cause == Cause.WRONG_REFERENCE:
                continue
            arrived += amount
        if amount:
            pieces.append(Piece(cause, abs(amount)))
    if arrived < 0:
        return []
    return [Piece(ARRIVED, arrived), *pieces] if arrived else pieces


def worklist(
    cases: Sequence[CaseView],
    disputes: Sequence[DisputeView],
    waiting: Sequence[ApprovalView],
    decided: Mapping[str, str] | None = None,
) -> list[Item]:
    """Everything, with what can't be undone first and then the largest amounts.

    `decided` holds what this visit approved or rejected in a recording.
    """
    held: dict[str, list[ApprovalView]] = {}
    for view in waiting:
        held.setdefault(view.about_id, []).append(view)
    items = [
        *(dispute_item(dispute, held.get(dispute.id, [])) for dispute in disputes),
        *(case_item(case, held.get(case.id, []), decided or {}) for case in cases),
    ]
    # Disputes keep their own order, because the first has the nearest deadline.
    return sorted(
        items,
        key=lambda i: (not i.final, not i.dispute, 0 if i.dispute else -i.amount_paise),
    )


def case_item(
    case: CaseView, held: Sequence[ApprovalView], decided: Mapping[str, str]
) -> Item:
    group, todo = case_todo(case, held, decided)
    amount = abs(case.difference_paise)
    if len(held) == 1:
        amount = held[0].amount_paise
    return Item(
        id=case.id,
        group=group,
        title=cause_names(case.causes) if case.causes else STATUSES[case.status],
        todo=todo,
        amount_paise=amount,
        pieces=split(case),
        final=any(view.final for view in held),
        dispute=False,
    )


def case_todo(
    case: CaseView, held: Sequence[ApprovalView], decided: Mapping[str, str]
) -> tuple[Group, str]:
    if held:
        return Group.APPROVE, listed([view.action for view in held])
    if case.causes is None:
        return Group.NEW, "The agent hasn't looked at it"
    states = [(fix.action, decided.get(fix.id, fix.state)) for fix in case.fixes]
    for action, state in states:
        if state == "blocked":
            return Group.LOOK, f"The guard blocked this: {listed([action]).lower()}"
        if state == "failed":
            return Group.LOOK, f"This failed: {listed([action]).lower()}"
        if state not in SETTLED:
            return Group.LOOK, "Nobody knows yet how this ended"
    if not states or any(action == Action.SEND_TO_PERSON for action, _ in states):
        return Group.LOOK, "No cause found"
    return Group.DONE, ". ".join(dict.fromkeys(settled(*each) for each in states))


def settled(action: str, state: str) -> str:
    if state == "allowed":
        return {
            Action.WAIT_AND_RECHECK: "Wait for the money",
            Action.REFUND_ONE_PAYMENT: "Refund allowed",
        }.get(Action(action), "Fix allowed")
    return {
        "approved": "You approved it",
        "rejected": "You rejected it",
        "sending": "Being sent",
    }.get(state, "Refund sent")


def dispute_item(dispute: DisputeView, held: Sequence[ApprovalView]) -> Item:
    group, todo = dispute_todo(dispute, held)
    return Item(
        id=dispute.id,
        group=group,
        title=f"Dispute: {complaint_name(dispute).lower()}",
        todo=todo,
        amount_paise=dispute.amount_paise,
        pieces=[],
        final=any(view.final for view in held),
        dispute=True,
    )


def dispute_todo(
    dispute: DisputeView, held: Sequence[ApprovalView]
) -> tuple[Group, str]:
    run = dispute.run
    if held:
        what = listed([view.action for view in held])
        return Group.APPROVE, f"{what}, by {dispute.answer_by}"
    if dispute.status != "open":
        return Group.DONE, DISPUTE_STATUSES.get(dispute.status, "Unknown status")
    if run is None:
        return Group.NEW, "The agent hasn't looked at it"
    if run.stop_reason == "deadline_passed":
        return Group.DONE, "Too late to answer"
    if run.choice == "MORE_PROOF":
        return Group.LOOK, f"Find more proof, by {dispute.answer_by}"
    return Group.LOOK, f"Answer it yourself, by {dispute.answer_by}"


def listed(actions: Sequence[str]) -> str:
    """“Link the refund (2), record the fee”."""
    words = [
        f"{ACTIONS.get(action, 'Unknown action')}{f' ({times})' if times > 1 else ''}"
        for action, times in Counter(actions).items()
    ]
    return ", ".join([words[0], *(word[0].lower() + word[1:] for word in words[1:])])
